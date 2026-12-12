"""Login (Mehrbenutzer-Umbau, Phase D): Anmelde-Link, Sitzungen, CSRF, Passkey, getrennte Kunden."""
import hashlib
import json
import re
import struct
from datetime import timedelta

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("webauthn")
import cbor2  # noqa: E402
from cryptography.hazmat.primitives import hashes  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from find_stocks import db, konten, mail  # noqa: E402
from find_stocks.api import app as api_app  # noqa: E402
from tests.test_api_contract import GET_CASES, PROFILE, TICKER, api, case_url, offline  # noqa: E402,F401

BASE = "https://testserver"


@pytest.fixture
def multi(home, monkeypatch):
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    monkeypatch.setenv("FIND_STOCKS_BASE_URL", BASE)
    mail.SENT.clear()
    return home


def _client():
    return TestClient(api_app.create_app(), base_url=BASE, follow_redirects=False)


def _last_link(to: str) -> str:
    msg = next(m for m in reversed(mail.SENT) if m["To"] == to.strip().lower())
    return re.search(r"t=([\w-]+)", msg.get_content()).group(1)


def _login(c: TestClient, email: str) -> str:
    """Meldet per Anmelde-Link an, gibt den CSRF-Token zurück."""
    assert c.post("/auth/link", json={"email": email}).status_code == 200
    token = _last_link(email)
    page = c.get(f"/auth/anmelden?t={token}")
    assert page.status_code == 200 and token in page.text and "<form" in page.text
    r = c.post("/auth/verify", data={"t": token})
    assert r.status_code == 303 and r.headers["location"] == "/"
    return c.cookies.get("fs_csrf")


# ---------- Anmelde-Link ----------

def test_login_link_creates_account_and_session(multi):
    c = _client()
    assert c.get("/auth/me").status_code == 401
    csrf = _login(c, " Anna@Example.org ")
    me = c.get("/auth/me").json()
    assert me["email"] == "anna@example.org" and me["plan"] == "free" and me["csrf"] == csrf
    assert c.cookies.get("__Host-sid")
    # In der Datenbank liegt nur der Hash, nie das Geheimnis selbst.
    conn = db.connect()
    row = conn.execute("SELECT id_hash FROM sessions").fetchone()
    assert row["id_hash"] == hashlib.sha256(c.cookies.get("__Host-sid").encode()).hexdigest()
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1
    conn.close()


def test_link_works_once_and_expires(multi):
    c = _client()
    c.post("/auth/link", json={"email": "b@example.org"})
    token = _last_link("b@example.org")
    assert c.post("/auth/verify", data={"t": token}).status_code == 303
    again = _client().post("/auth/verify", data={"t": token})
    assert again.status_code == 400 and "abgelaufen" in again.text
    c.post("/auth/link", json={"email": "b@example.org"})
    old = _last_link("b@example.org")
    conn = db.connect()
    with conn:
        conn.execute("UPDATE login_links SET expires=? WHERE token_hash=?",
                     (konten._iso(konten._now() - timedelta(seconds=1)), konten._hash(old)))
    conn.close()
    assert _client().post("/auth/verify", data={"t": old}).status_code == 400
    assert _client().post("/auth/verify", data={"t": "erfunden"}).status_code == 400


def test_link_request_rules(multi):
    c = _client()
    assert c.post("/auth/link", json={"email": "kein-mail"}).status_code == 400
    assert c.post("/auth/link", content=b"email=a@b.de",
                  headers={"Content-Type": "application/x-www-form-urlencoded"}).status_code == 415
    for _ in range(konten.LINKS_PER_EMAIL_HOUR):
        assert c.post("/auth/link", json={"email": "c@example.org"}).status_code == 200
    assert c.post("/auth/link", json={"email": "c@example.org"}).status_code == 429
    # Die Antwort verrät nicht, ob es die Adresse schon gibt.
    assert c.post("/auth/link", json={"email": "neu@example.org"}).json()["hinweis"]


def test_new_device_mail_only_for_known_accounts(multi):
    _login(_client(), "d@example.org")
    assert not any(m["Subject"].startswith("Neue Anmeldung") for m in mail.SENT)
    _login(_client(), "d@example.org")
    assert any(m["Subject"].startswith("Neue Anmeldung") and m["To"] == "d@example.org" for m in mail.SENT)


# ---------- Sitzungen und CSRF ----------

def test_csrf_and_logout(multi):
    c = _client()
    csrf = _login(c, "e@example.org")
    assert c.post("/auth/logout").status_code == 403                       # ohne Token
    assert c.post("/auth/logout", headers={"X-CSRF-Token": "falsch"}).status_code == 403
    assert c.post("/auth/logout", headers={"X-CSRF-Token": csrf}).json()["ok"]
    assert c.get("/auth/me").status_code == 401


def test_sessions_list_and_logout_everywhere(multi):
    phone, laptop = _client(), _client()
    _login(phone, "f@example.org")
    csrf = _login(laptop, "f@example.org")
    s = laptop.get("/auth/sessions").json()["sessions"]
    assert len(s) == 2 and sum(x["current"] for x in s) == 1
    other = next(x["id"] for x in s if not x["current"])
    assert laptop.post("/auth/sessions/end", json={"id": other}, headers={"X-CSRF-Token": csrf}).json()["ok"]
    assert phone.get("/auth/me").status_code == 401
    assert laptop.post("/auth/logout-all", headers={"X-CSRF-Token": csrf}).json()["beendet"] == 1
    assert laptop.get("/auth/me").status_code == 401


def test_session_expires_after_30_days_idle(multi):
    c = _client()
    _login(c, "g@example.org")
    conn = db.connect()
    with conn:
        conn.execute("UPDATE sessions SET last_seen=?", (konten._iso(konten._now() - timedelta(days=31)),))
    conn.close()
    assert c.get("/auth/me").status_code == 401


def test_single_mode_needs_no_login(home, monkeypatch):
    monkeypatch.delenv("FIND_STOCKS_MODE", raising=False)
    c = TestClient(api_app.create_app(), base_url="http://127.0.0.1")
    assert c.get("/auth/me").json() == {"mode": "single", "user": "local"}


def test_multi_mode_api_refuses_sqlite(multi, monkeypatch):
    if db.database_url():
        pytest.skip("nur ohne Postgres")
    c = _client()
    _login(c, "h@example.org")
    assert c.get("/api/profiles").status_code == 503


# ---------- Passkey (Software-Authenticator nach WebAuthn Level 2) ----------

class SoftKey:
    """Ein Passkey in Software: ES256, Attestation 'none'. Reicht, um Server-Prüfung echt zu testen."""

    def __init__(self, cred_id: bytes = b"testkey-0001"):
        self.key, self.cred_id, self.count = ec.generate_private_key(ec.SECP256R1()), cred_id, 0

    def _client_data(self, typ, options):
        return json.dumps({"type": typ, "challenge": options["challenge"], "origin": BASE,
                           "crossOrigin": False}).encode()

    def create(self, options, user_handle=None):
        nums = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: nums.x.to_bytes(32, "big"), -3: nums.y.to_bytes(32, "big")})
        rp_hash = hashlib.sha256(options["rp"]["id"].encode()).digest()
        auth_data = (rp_hash + bytes([0x45]) + struct.pack(">I", self.count) + bytes(16)
                     + struct.pack(">H", len(self.cred_id)) + self.cred_id + cose)
        att = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        cid = konten.b64(self.cred_id)
        return {"id": cid, "rawId": cid, "type": "public-key",
                "response": {"clientDataJSON": konten.b64(self._client_data("webauthn.create", options)),
                             "attestationObject": konten.b64(att)}}

    def get(self, options, rp_id="testserver"):
        self.count += 1
        auth_data = hashlib.sha256(rp_id.encode()).digest() + bytes([0x05]) + struct.pack(">I", self.count)
        cd = self._client_data("webauthn.get", options)
        sig = self.key.sign(auth_data + hashlib.sha256(cd).digest(), ec.ECDSA(hashes.SHA256()))
        cid = konten.b64(self.cred_id)
        return {"id": cid, "rawId": cid, "type": "public-key",
                "response": {"clientDataJSON": konten.b64(cd), "authenticatorData": konten.b64(auth_data),
                             "signature": konten.b64(sig)}}


def _register(c, csrf, key):
    o = c.post("/auth/passkey/register/options", headers={"X-CSRF-Token": csrf}).json()
    assert o["options"]["authenticatorSelection"]["residentKey"] == "required"
    return c.post("/auth/passkey/register/verify", headers={"X-CSRF-Token": csrf},
                  json={"flow": o["flow"], "credential": key.create(o["options"]), "name": "iPhone"})


def _passkey_login(c, key, **kw):
    o = c.post("/auth/passkey/login/options").json()
    return c.post("/auth/passkey/login/verify", json={"flow": o["flow"], "credential": key.get(o["options"], **kw)})


def test_passkey_register_and_login(multi):
    c = _client()
    csrf = _login(c, "p@example.org")
    key = SoftKey()
    assert _register(c, csrf, key).json() == {"ok": True}
    keys = c.get("/auth/sessions").json()["passkeys"]
    assert [k["name"] for k in keys] == ["iPhone"] and "user_id" not in keys[0] and "account_id" not in keys[0]

    fresh = _client()
    r = _passkey_login(fresh, key)
    assert r.status_code == 200, r.text
    assert fresh.get("/auth/me").json()["email"] == "p@example.org"
    conn = db.connect()
    assert conn.execute("SELECT sign_count FROM passkeys").fetchone()[0] == 1
    conn.close()


def test_passkey_refusals(multi):
    c = _client()
    csrf = _login(c, "q@example.org")
    key = SoftKey()
    assert c.post("/auth/passkey/register/options").status_code == 403          # ohne CSRF
    _register(c, csrf, key)
    assert _passkey_login(_client(), key, rp_id="evil.example").status_code == 400   # falsche Seite
    assert _passkey_login(_client(), SoftKey(b"unbekannt")).status_code == 400
    o = c.post("/auth/passkey/login/options").json()
    cred = key.get(o["options"])
    ok = _client().post("/auth/passkey/login/verify", json={"flow": o["flow"], "credential": cred})
    assert ok.status_code == 200
    replay = _client().post("/auth/passkey/login/verify", json={"flow": o["flow"], "credential": cred})
    assert replay.status_code == 400                                              # Challenge nur einmal


# ---------- Getrennte Kunden über die ganze App (Phase E2, nur Postgres) ----------

def _as_app_role(monkeypatch):
    """Ab jetzt verbindet sich die App wie auf dem Server als normale Rolle (Superuser umgehen die Zeilen-Sperre).
    Tabellen legt vorher der Besitzer an, wie später die Migration."""
    from find_stocks import regeln
    from tests.test_mandanten import APP_ROLE, _as_app

    conn = db.connect()
    konten.ensure(conn)
    regeln.ensure(conn)
    _as_app(conn, None)
    conn.close()
    url = db.database_url().replace("-capp.user_id=local", f"-capp.user_id=local -crole={APP_ROLE}")
    monkeypatch.setenv("FIND_STOCKS_DATABASE_URL", url)
    monkeypatch.setattr(db, "_PG_READY", db._PG_READY | {url})


def test_two_customers_never_see_each_other(api, multi, monkeypatch):  # noqa: F811  api: Markt + Profil von 'local'
    """Zwei Kunden mit gleich benanntem Profil: Jeder GET-Endpunkt zeigt nur die eigenen Zahlen."""
    if not db.database_url():
        pytest.skip("Kunden-Trennung gibt es nur mit Postgres")
    _as_app_role(monkeypatch)
    marks = {}
    clients = {}
    for name, cash, qty, price in (("a", 11111, 7, 101.11), ("b", 22222, 5, 202.22)):
        c = _client()
        csrf = _login(c, f"kunde-{name}@example.org")
        h = {"X-CSRF-Token": csrf}
        r = c.post("/api/profile", json={"name": PROFILE, "capital": cash}, headers=h)
        assert r.status_code == 200, r.text
        r = c.post("/api/buy", json={"profil": PROFILE, "ticker": TICKER, "shares": qty, "price": price, "stop": 90},
                   headers=h)
        assert r.status_code == 200, r.text
        clients[name], marks[name] = c, (str(cash), str(price))
    assert clients["a"].post("/api/profile", json={"name": "X", "capital": 1}).status_code == 403  # ohne CSRF
    leaks = []
    for path, query in GET_CASES:
        url = case_url(path, query)
        for me, other in (("a", "b"), ("b", "a")):
            body = clients[me].get(url).text
            leaks += [(path, me, m) for m in marks[other] if m in body]
    assert not leaks, leaks
    assert marks["a"][0] in clients["a"].get(f"/api/overview?profil={PROFILE}").text


def test_push_and_calendar_belong_to_one_customer(api, multi, monkeypatch):  # noqa: F811
    if not db.database_url():
        pytest.skip("Kunden-Trennung gibt es nur mit Postgres")
    _as_app_role(monkeypatch)
    a, b = _client(), _client()
    ha, hb = {"X-CSRF-Token": _login(a, "push-a@example.org")}, {"X-CSRF-Token": _login(b, "push-b@example.org")}
    assert a.post("/api/push", json={"topic": "thema-von-kunde-a"}, headers=ha).status_code == 200
    assert b.get("/api/push").json()["topic"] == ""
    assert a.get("/api/push").json()["topic"] == "thema-von-kunde-a"
    for c, h in ((a, ha), (b, hb)):
        assert c.post("/api/profile", json={"name": PROFILE, "capital": 1000}, headers=h).status_code == 200
    path = a.post("/api/dividends/kalender", json={"profil": PROFILE}, headers=ha).json()["path"]
    feed = _client().get(path)                     # Kalender-App: ohne Login
    assert feed.status_code == 200 and feed.text.startswith("BEGIN:VCALENDAR")
    assert _client().get("/kalender/" + "y" * 32 + ".ics").status_code == 404


# ---------- Datenschutz (Phase H) ----------

def test_export_contains_own_data_without_secrets(multi):
    import io
    import zipfile
    c = _client()
    _login(c, "export@example.org")
    r = c.get("/auth/export")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    data = json.loads(z.read("daten.json"))
    assert data["konto"]["email"] == "export@example.org" and len(data["geraete"]) == 1
    assert "id_hash" not in json.dumps(data) and "csrf" not in json.dumps(data)
    assert _client().get("/auth/export").status_code == 401


def test_delete_locks_now_and_relogin_restores(multi):
    c = _client()
    csrf = _login(c, "weg@example.org")
    h = {"X-CSRF-Token": csrf}
    assert c.post("/auth/delete", json={"confirm": "falsch@example.org"}, headers=h).status_code == 400
    assert c.post("/auth/delete", json={"confirm": "weg@example.org"}, headers=h).json()["ok"]
    assert c.get("/auth/me").status_code == 401
    assert any(m["Subject"].endswith("wird gelöscht") for m in mail.SENT)
    conn = db.connect()
    uid = conn.execute("SELECT id FROM users WHERE email='weg@example.org'").fetchone()[0]
    conn.close()
    c2 = _client()
    _login(c2, "weg@example.org")                 # innerhalb der 30 Tage: Löschung aufgehoben
    assert c2.get("/auth/me").json()["user"] == uid


def test_purge_removes_only_that_customer(api, multi, monkeypatch):  # noqa: F811
    if not db.database_url():
        pytest.skip("Kunden-Zeilen gibt es nur mit Postgres")
    from find_stocks import datenschutz
    _as_app_role(monkeypatch)
    a, b = _client(), _client()
    ha, hb = {"X-CSRF-Token": _login(a, "purge-a@example.org")}, {"X-CSRF-Token": _login(b, "purge-b@example.org")}
    for c, h in ((a, ha), (b, hb)):
        assert c.post("/api/profile", json={"name": PROFILE, "capital": 1000}, headers=h).status_code == 200
    a.post("/auth/delete", json={"confirm": "purge-a@example.org"}, headers=ha)
    conn = db.connect()
    assert datenschutz.purge(conn) == []          # noch keine 30 Tage
    later = konten._now() + timedelta(days=datenschutz.PURGE_DAYS + 1)
    gone = datenschutz.purge(conn, now=later)
    assert len(gone) == 1
    assert conn.execute("SELECT COUNT(*) FROM users WHERE email='purge-a@example.org'").fetchone()[0] == 0
    from find_stocks import mandanten
    with mandanten.as_customer(conn, gone[0]):
        assert conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0] == 0
    conn.close()
    assert b.get(f"/api/overview?profil={PROFILE}").json()["profile"]["name"] == PROFILE   # B bleibt


def test_multi_mode_refuses_superuser_connection(multi):
    """Als Superuser griffe die Zeilen-Sperre nicht: dann lieber gar keine Daten ausliefern."""
    if not db.database_url():
        pytest.skip("nur mit Postgres")
    from find_stocks import betrieb
    conn = db.connect()
    is_super = conn.execute("SELECT rolsuper FROM pg_roles WHERE rolname=current_user").fetchone()[0]
    conn.close()
    if not is_super:
        pytest.skip("Test-Datenbank läuft nicht als Superuser")
    api_app._ROLE_OK.clear()
    c = _client()
    _login(c, "super@example.org")
    r = c.get("/api/profiles")
    assert r.status_code == 503 and "Zeilen-Sperre" in r.json()["error"]
    with pytest.raises(betrieb.UnsichereRolle):
        betrieb.check_app_role(db.connect())
