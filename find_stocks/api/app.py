"""FastAPI-App für den Server (Mehrbenutzer-Umbau, Phase C; docs/mehrbenutzer-umbau.md).

Übergang ohne Umschreiben: Alle bisherigen Endpunkte laufen weiter über web/server.py. Die Brücke (`Bridge`)
reicht jede Anfrage an die alte Handler-Klasse durch und fängt deren Antwort ab, Byte für Byte gleich. FastAPI
liefert drumherum, was der Server zusätzlich braucht: den Kunden der Anfrage (db.CURRENT_USER, damit Postgres
nur dessen Zeilen zeigt), dazu Login und Sitzungen (Phase D, api/auth.py). Endpunkte ziehen einzeln in eigene Router um,
wenn sie angefasst werden; der Vertrags-Test vergleicht beide Wege.

Start (Server):  uvicorn find_stocks.api.app:app --workers 2
Auf dem Mac bleibt `find-stocks web` (http.server) wie bisher.
"""
from __future__ import annotations

import io
import json
import os
from email.message import Message

from fastapi import FastAPI, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from .. import db
from ..web import server
from . import auth

MODE_SINGLE = "single"   # ein Kunde 'local' (Noahs Mac, Tests)
# Ohne Sitzung und ohne CSRF erreichbar: Stripe ruft hier selbst an (kein Browser, kein Login). Schutz ist die
# Signaturprüfung im Handler (billing/webhook.pruefe); der Handler arbeitet ohne Kunden.
PUBLIC_POST = {"/api/billing/webhook"}


def mode() -> str:
    return os.environ.get("FIND_STOCKS_MODE", MODE_SINGLE)


class Bridge(server.Handler):
    """Alte Handler-Klasse ohne Socket: Anfrage hinein, (Status, Kopfzeilen, Inhalt) heraus."""

    def __init__(self, method: str, path: str, headers: dict, body: bytes):  # noqa: D107  (kein super().__init__)
        self.command, self.path, self.request_version = method, path, "HTTP/1.1"
        msg = Message()
        for k, v in headers.items():
            msg[k] = v
        self.headers = msg
        self.rfile, self.wfile = io.BytesIO(body), io.BytesIO()
        self.client_address = ("127.0.0.1", 0)
        self._status, self._headers = 500, []

    def send_response(self, code, message=None):  # noqa: D102
        self._status = code

    def send_header(self, keyword, value):  # noqa: D102
        self._headers.append((keyword, value))

    def end_headers(self):  # noqa: D102
        pass

    def run(self) -> tuple[int, list, bytes]:
        (self.do_POST if self.command == "POST" else self.do_GET)()
        return self._status, self._headers, self.wfile.getvalue()


def _user_for(request: Request) -> str | None:
    """Kunde der Anfrage: im Einzelbenutzer-Modus immer 'local', sonst aus der Sitzung (auth.resolve_session)."""
    if mode() == MODE_SINGLE:
        return "local"
    return getattr(request.state, "user_id", None)


_ROLE_OK: dict[str, str] = {}   # je Datenbank-Adresse: "" = sicher, sonst Grund


def _unsafe_role() -> str:
    """Mehrbenutzer-Betrieb nie als Superuser/BYPASSRLS (sonst sähe jeder Kunde alles). Einmal je Prozess prüfen."""
    url = db.database_url() or ""
    if url not in _ROLE_OK:
        from .. import betrieb
        conn = db.connect()
        try:
            betrieb.check_app_role(conn)
            _ROLE_OK[url] = ""
        except betrieb.UnsichereRolle as exc:
            _ROLE_OK[url] = str(exc)
        finally:
            conn.close()
    return _ROLE_OK[url]


def _call(user: str | None, method: str, path: str, headers: dict, body: bytes):
    token = db.CURRENT_USER.set(user)
    try:
        return Bridge(method, path, headers, body).run()
    finally:
        db.CURRENT_USER.reset(token)


def create_app() -> FastAPI:
    app = FastAPI(title="find-stocks", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def session(request: Request, call_next):
        request.state.user_id = request.state.session = request.state.sid = None
        if mode() != MODE_SINGLE:
            await run_in_threadpool(auth.resolve_session, request)
        response = await call_next(request)
        # Sicherheits-Header auch für Seiten, die nicht über die Brücke laufen (/auth/…); vorhandene bleiben
        for k, v in server.SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        return response

    app.include_router(auth.router())

    @app.api_route("/{rest:path}", methods=["GET", "POST"])
    async def bridge(request: Request, rest: str):
        public = request.method == "POST" and request.url.path in PUBLIC_POST
        user = None if public else _user_for(request)
        if user is None and request.url.path.startswith("/api/") and not public:
            return Response('{"error": "Bitte anmelden"}', status_code=401, media_type="application/json")
        if user is not None and mode() != MODE_SINGLE and not db.database_url():
            # Getrennte Kunden gibt es nur mit Postgres (Zeilen-Sperre); SQLite hätte eine Datei für alle.
            return Response('{"error": "Mehrbenutzer-Modus braucht Postgres (FIND_STOCKS_DATABASE_URL)."}',
                            status_code=503, media_type="application/json")
        if user is not None and mode() != MODE_SINGLE and (why := await run_in_threadpool(_unsafe_role)):
            return Response(json.dumps({"error": why}), status_code=503, media_type="application/json")
        if request.method == "POST" and mode() != MODE_SINGLE and not public and not auth.csrf_ok(request):
            return Response('{"error": "Sicherheits-Token fehlt. Bitte die Seite neu laden."}', status_code=403,
                            media_type="application/json")
        path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        try:
            body = await request.body()
        except ClientDisconnect:   # Browser hat die Seite schon verlassen (z. B. nach dem Abmelden)
            return Response(status_code=499)
        status, headers, content = await run_in_threadpool(_call, user, request.method, path,
                                                           dict(request.headers), body)
        out = Response(content, status_code=status)
        for k, v in headers:
            if k.lower() != "content-length":
                out.headers.append(k, v)
        return out

    return app


app = create_app()
