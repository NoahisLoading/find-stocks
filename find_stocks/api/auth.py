"""Login-Endpunkte unter /auth/ (Phase D): Anmelde-Link, Passkey, Sitzungen, CSRF.

Ablauf Anmelde-Link: POST /auth/link {email} → Mail mit /auth/anmelden?t=… → die Seite zeigt nur einen Knopf,
der per POST /auth/verify einlöst. So lösen Link-Vorschauen von Mail-Programmen den Code nicht vorher ein.

Cookies: `__Host-sid` (Sitzung, HttpOnly, Secure, SameSite=Lax) und `fs_csrf` (lesbar für app.js, das ihn bei
jedem POST als Kopfzeile X-CSRF-Token mitschickt). Der Server vergleicht die Kopfzeile mit der Sitzung.
Für lokale Tests ohne HTTPS: FIND_STOCKS_COOKIE_SECURE=0 (Cookie heißt dann `sid`).
"""
from __future__ import annotations

import html
import json
import os
import secrets
from urllib.parse import parse_qs, urlparse

import webauthn
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from .. import datenschutz, db, konten, mail

CSRF_COOKIE = "fs_csrf"
CSRF_HEADER = "x-csrf-token"


def cookie_secure() -> bool:
    return os.environ.get("FIND_STOCKS_COOKIE_SECURE", "1") != "0"


def session_cookie() -> str:
    return "__Host-sid" if cookie_secure() else "sid"


def base_url(request: Request) -> str:
    """Öffentliche Adresse der App (für Links in Mails und Passkeys). Auf dem Server fest einstellen."""
    return (os.environ.get("FIND_STOCKS_BASE_URL") or f"{request.url.scheme}://{request.url.netloc}").rstrip("/")


def client_ip(request: Request) -> str | None:
    if os.environ.get("FIND_STOCKS_TRUST_PROXY") == "1":   # hinter Caddy: erste Adresse aus X-Forwarded-For
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else None


def _conn():
    conn = db.connect()
    konten.ensure(conn)
    return conn


def resolve_session(request: Request) -> None:
    """Setzt request.state.user_id und .session aus dem Cookie (oder None)."""
    request.state.user_id, request.state.session, request.state.sid = None, None, None
    sid = request.cookies.get(session_cookie())
    if not sid:
        return
    conn = _conn()
    try:
        row = konten.session_user(conn, sid)
    finally:
        conn.close()
    if row:
        request.state.user_id, request.state.session, request.state.sid = row["account_id"], row, sid


def csrf_ok(request: Request) -> bool:
    s = getattr(request.state, "session", None)
    sent = request.headers.get(CSRF_HEADER, "")
    return bool(s and sent and secrets.compare_digest(sent, s["csrf"]))


def _set_login_cookies(resp: Response, sid: str, csrf: str) -> None:
    age = konten.SESSION_DAYS * 86400
    resp.set_cookie(session_cookie(), sid, max_age=age, path="/", secure=cookie_secure(), httponly=True,
                    samesite="lax")
    resp.set_cookie(CSRF_COOKIE, csrf, max_age=age, path="/", secure=cookie_secure(), httponly=False,
                    samesite="lax")


def _clear_cookies(resp: Response) -> None:
    resp.delete_cookie(session_cookie(), path="/", secure=cookie_secure(), httponly=True, samesite="lax")
    resp.delete_cookie(CSRF_COOKIE, path="/", secure=cookie_secure(), samesite="lax")


def _err(msg: str, status: int) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=status)


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        f'<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" '
        f'content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>'
        f'<link rel="stylesheet" href="/vendor/fonts/outfit.css"><link rel="stylesheet" href="/app.css"></head>'
        f'<body class="login-seite"><main class="login-box card">'
        f'<h1>{html.escape(title)}</h1>{body}</main></body></html>', status_code=status)


async def _json_body(request: Request) -> dict | None:
    """Nur echte JSON-Anfragen (fremde Seiten können ohne CORS-Freigabe kein JSON schicken)."""
    if (request.headers.get("content-type") or "").split(";")[0].strip().lower() != "application/json":
        return None
    try:
        data = json.loads(await request.body() or b"{}")
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _origin_of(url: str) -> tuple[str, str, int | None]:
    u = urlparse(url)
    return (u.scheme or "").lower(), (u.hostname or "").lower(), u.port or {"https": 443, "http": 80}.get(u.scheme)


def same_origin(request: Request) -> bool:
    """Formular-POST nur von der eigenen Seite (gegen Login-CSRF: fremde Seite meldet mich mit ihrem Konto an).
    Browser schicken bei POST die Kopfzeile Origin; fehlt sie, zählt Referer. Ohne beides (kein Browser) erlaubt."""
    own = _origin_of(base_url(request))
    if request.headers.get("sec-fetch-site", "").lower() == "cross-site":
        return False
    origin = request.headers.get("origin")
    if origin is not None:
        return origin.strip().lower() != "null" and _origin_of(origin.strip()) == own
    ref = request.headers.get("referer")
    return ref is None or _origin_of(ref) == own


def _rp(request: Request) -> tuple[str, str]:
    origin = base_url(request)
    return urlparse(origin).hostname or "localhost", origin


def _new_device_mail(email: str, request: Request) -> None:
    mail.send(email, "Neue Anmeldung bei find-stocks",
              "Gerade hat sich ein neues Gerät bei deinem find-stocks-Konto angemeldet.\n\n"
              f"Gerät: {request.headers.get('user-agent', 'unbekannt')[:200]}\n\n"
              "Warst du das nicht? Öffne die App, Bereich Konto, und tippe auf „Überall abmelden“.\n")


def router() -> APIRouter:
    r = APIRouter(prefix="/auth")

    @r.post("/link")
    async def link(request: Request):
        data = await _json_body(request)
        if data is None:
            return _err("Nur JSON-Anfragen der App erlaubt.", 415)
        email = konten.normalize_email(str(data.get("email", "")))
        if not email:
            return _err("Bitte eine gültige E-Mail-Adresse eingeben.", 400)
        return await run_in_threadpool(_link, request, email)   # Datenbank und SMTP blockieren

    def _link(request: Request, email: str):
        conn = _conn()
        try:
            token = konten.create_login_link(conn, email, client_ip(request))
        except konten.Zuviel:
            return _err("Zu viele Anmelde-Links. Bitte in einer Stunde noch einmal versuchen.", 429)
        finally:
            conn.close()
        url = f"{base_url(request)}/auth/anmelden?t={token}"
        mail.send(email, "Dein Anmelde-Link für find-stocks",
                  f"Hier ist dein Anmelde-Link. Er gilt {konten.LINK_MINUTES} Minuten und nur einmal:\n\n{url}\n\n"
                  "Hast du keinen Link angefordert? Dann ignoriere diese Mail einfach.\n")
        # Gleiche Antwort für bekannte und neue Adressen: verrät nicht, wer ein Konto hat.
        return {"ok": True, "hinweis": "Wenn die Adresse stimmt, kommt gleich eine E-Mail mit dem Link."}

    @r.get("/anmelden")
    def confirm(t: str = ""):
        return _page("Anmelden",
                     '<p>Tippe auf den Knopf, um dich auf diesem Gerät anzumelden.</p>'
                     '<form method="post" action="/auth/verify">'
                     f'<input type="hidden" name="t" value="{html.escape(t)}">'
                     '<button type="submit">Jetzt anmelden</button></form>')

    @r.post("/verify")
    async def verify(request: Request):
        if not same_origin(request):
            return _page("Anmeldung abgelehnt", "<p>Die Anmeldung kam nicht von dieser Seite.</p>"
                         '<p><a href="/anmelden.html">Neuen Link anfordern</a></p>', 403)
        form = parse_qs((await request.body()).decode("utf-8", "replace"))
        token = (form.get("t") or [""])[0]
        return await run_in_threadpool(_verify, request, token)

    def _verify(request: Request, token: str):
        conn = _conn()
        try:
            email = konten.use_login_link(conn, token)
            if not email:
                return _page("Link abgelaufen",
                             '<p>Dieser Link ist abgelaufen oder wurde schon benutzt.</p>'
                             '<p><a href="/anmelden.html">Neuen Link anfordern</a></p>', 400)
            uid, new = konten.get_or_create_user(conn, email)
            known = not new and konten.has_other_logins(conn, uid)
            sid, csrf = konten.create_session(conn, uid, request.headers.get("user-agent"))
        finally:
            conn.close()
        if known:
            _new_device_mail(email, request)
        resp = RedirectResponse("/", status_code=303)
        _set_login_cookies(resp, sid, csrf)
        return resp

    @r.get("/me")
    def me(request: Request):
        from .app import MODE_SINGLE, mode
        if mode() == MODE_SINGLE:
            return {"mode": MODE_SINGLE, "user": "local"}
        uid = request.state.user_id
        if not uid:
            return _err("Bitte anmelden", 401)
        conn = _conn()
        try:
            u = konten.user_by_id(conn, uid)
        finally:
            conn.close()
        return {"mode": mode(), "user": uid, "email": u["email"], "plan": u["plan"],
                "plan_until": u["plan_until"], "csrf": request.state.session["csrf"]}

    def _logged_in_post(request: Request) -> JSONResponse | None:
        if not request.state.user_id:
            return _err("Bitte anmelden", 401)
        if not csrf_ok(request):
            return _err("Sicherheits-Token fehlt. Bitte die Seite neu laden.", 403)
        return None

    @r.post("/logout")
    def logout(request: Request):
        if (e := _logged_in_post(request)):
            return e
        conn = _conn()
        try:
            konten.end_session(conn, request.state.sid)
        finally:
            conn.close()
        resp = JSONResponse({"ok": True})
        _clear_cookies(resp)
        return resp

    @r.post("/logout-all")
    def logout_all(request: Request):
        if (e := _logged_in_post(request)):
            return e
        conn = _conn()
        try:
            n = konten.end_all_sessions(conn, request.state.user_id)
        finally:
            conn.close()
        resp = JSONResponse({"ok": True, "beendet": n})
        _clear_cookies(resp)
        return resp

    @r.get("/sessions")
    def sessions(request: Request):
        if not request.state.user_id:
            return _err("Bitte anmelden", 401)
        conn = _conn()
        try:
            return {"sessions": konten.list_sessions(conn, request.state.user_id, request.state.sid),
                    "passkeys": [dict(p) for p in konten.passkeys_of(conn, request.state.user_id)]}
        finally:
            conn.close()

    @r.post("/sessions/end")
    async def end_one(request: Request):
        if (e := _logged_in_post(request)):
            return e
        data = await _json_body(request) or {}
        return await run_in_threadpool(_end_one, request, data)

    def _end_one(request: Request, data: dict):
        conn = _conn()
        try:
            ok = konten.end_session_by_short_id(conn, request.state.user_id, str(data.get("id", "")))
        finally:
            conn.close()
        return {"ok": ok}

    # ---------- Datenschutz (Phase H) ----------

    @r.get("/export")
    def export(request: Request):
        """Meine Daten herunterladen: ZIP mit daten.json und einer CSV je Tabelle."""
        from .app import MODE_SINGLE, mode
        uid = request.state.user_id
        if mode() != MODE_SINGLE and not uid:
            return _err("Bitte anmelden", 401)
        token = db.CURRENT_USER.set(uid or "local")
        try:
            conn = _conn()
            try:
                body = datenschutz.export_zip(conn, uid)
            finally:
                conn.close()
        finally:
            db.CURRENT_USER.reset(token)
        return Response(body, media_type="application/zip",
                        headers={"Content-Disposition": 'attachment; filename="find-stocks-daten.zip"',
                                 "Cache-Control": "no-store"})

    @r.post("/delete")
    async def delete(request: Request):
        """Konto löschen: E-Mail-Adresse zur Bestätigung. Sofort gesperrt, nach 30 Tagen endgültig gelöscht."""
        if (e := _logged_in_post(request)):
            return e
        data = await _json_body(request) or {}
        return await run_in_threadpool(_delete, request, data)

    def _delete(request: Request, data: dict):
        uid = request.state.user_id
        conn = _conn()
        try:
            u = konten.user_by_id(conn, uid)
            if konten.normalize_email(str(data.get("confirm", ""))) != u["email"]:
                return _err("Zum Löschen bitte die eigene E-Mail-Adresse genau eintippen.", 400)
            datenschutz.request_delete(conn, uid)
        finally:
            conn.close()
        mail.send(u["email"], "Dein find-stocks-Konto wird gelöscht",
                  f"Dein Konto ist gesperrt und wird in {datenschutz.PURGE_DAYS} Tagen mit allen Daten endgültig "
                  "gelöscht. Sicherungen laufen danach innerhalb von 30 Tagen aus.\n\n"
                  "Versehen? Fordere bis dahin auf der Anmeldeseite einen Anmelde-Link an und melde dich damit an, "
                  "dann bleibt alles erhalten. Mit dem Passkey geht die Anmeldung bis dahin nicht.\n")
        resp = JSONResponse({"ok": True, "endgueltig_in_tagen": datenschutz.PURGE_DAYS})
        _clear_cookies(resp)
        return resp

    # ---------- Passkey ----------

    @r.post("/passkey/register/options")
    def reg_options(request: Request):
        if (e := _logged_in_post(request)):
            return e
        rp_id, _ = _rp(request)
        uid = request.state.user_id
        conn = _conn()
        try:
            u = konten.user_by_id(conn, uid)
            existing = [PublicKeyCredentialDescriptor(id=konten.unb64(p["id"])) for p in konten.passkeys_of(conn, uid)]
            opts = webauthn.generate_registration_options(
                rp_id=rp_id, rp_name="find-stocks", user_id=bytes.fromhex(uid), user_name=u["email"],
                exclude_credentials=existing,
                authenticator_selection=AuthenticatorSelectionCriteria(
                    resident_key=ResidentKeyRequirement.REQUIRED,
                    user_verification=UserVerificationRequirement.PREFERRED))
            flow = konten.store_challenge(conn, opts.challenge, uid)
        finally:
            conn.close()
        return {"flow": flow, "options": json.loads(webauthn.options_to_json(opts))}

    @r.post("/passkey/register/verify")
    async def reg_verify(request: Request):
        if (e := _logged_in_post(request)):
            return e
        data = await _json_body(request) or {}
        return await run_in_threadpool(_reg_verify, request, data)

    def _reg_verify(request: Request, data: dict):
        rp_id, origin = _rp(request)
        uid = request.state.user_id
        conn = _conn()
        try:
            challenge = konten.take_challenge(conn, str(data.get("flow", "")), uid)
            if not challenge:
                return _err("Zeit abgelaufen, bitte noch einmal versuchen.", 400)
            try:
                v = webauthn.verify_registration_response(credential=data.get("credential") or {},
                                                          expected_challenge=challenge, expected_rp_id=rp_id,
                                                          expected_origin=origin)
            except Exception:  # noqa: BLE001  (jede Prüf-Ausnahme heißt: nicht anerkannt)
                return _err("Passkey konnte nicht geprüft werden.", 400)
            konten.add_passkey(conn, uid, v.credential_id, v.credential_public_key, v.sign_count,
                               str(data.get("name") or "Passkey"))
        finally:
            conn.close()
        return {"ok": True}

    @r.post("/passkey/login/options")
    def login_options(request: Request):
        rp_id, _ = _rp(request)
        opts = webauthn.generate_authentication_options(rp_id=rp_id,
                                                        user_verification=UserVerificationRequirement.PREFERRED)
        conn = _conn()
        try:
            flow = konten.store_challenge(conn, opts.challenge)
        finally:
            conn.close()
        return {"flow": flow, "options": json.loads(webauthn.options_to_json(opts))}

    @r.post("/passkey/login/verify")
    async def login_verify(request: Request):
        data = await _json_body(request)
        if data is None:
            return _err("Nur JSON-Anfragen der App erlaubt.", 415)
        return await run_in_threadpool(_login_verify, request, data)

    def _login_verify(request: Request, data: dict):
        cred = data.get("credential") or {}
        rp_id, origin = _rp(request)
        conn = _conn()
        try:
            challenge = konten.take_challenge(conn, str(data.get("flow", "")))
            key = konten.passkey(conn, str(cred.get("id", ""))) if isinstance(cred, dict) else None
            if not challenge or not key or not konten.user_by_id(conn, key["account_id"]):
                return _err("Passkey unbekannt oder Zeit abgelaufen.", 400)
            try:
                v = webauthn.verify_authentication_response(
                    credential=cred, expected_challenge=challenge, expected_rp_id=rp_id, expected_origin=origin,
                    credential_public_key=konten.unb64(key["public_key"]),
                    credential_current_sign_count=key["sign_count"])
            except Exception:  # noqa: BLE001
                return _err("Passkey konnte nicht geprüft werden.", 400)
            konten.touch_passkey(conn, key["id"], v.new_sign_count)
            sid, csrf = konten.create_session(conn, key["account_id"], request.headers.get("user-agent"))
        finally:
            conn.close()
        resp = JSONResponse({"ok": True})
        _set_login_cookies(resp, sid, csrf)
        return resp

    @r.post("/passkey/delete")
    async def passkey_delete(request: Request):
        if (e := _logged_in_post(request)):
            return e
        data = await _json_body(request) or {}
        return await run_in_threadpool(_passkey_delete, request, data)

    def _passkey_delete(request: Request, data: dict):
        conn = _conn()
        try:
            ok = konten.delete_passkey(conn, request.state.user_id, str(data.get("id", "")))
        finally:
            conn.close()
        return {"ok": ok}

    return r
