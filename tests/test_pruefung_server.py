"""Prüfung 13. 12. 2026 (Bereich Server/Sicherheit/Daten): Profil löschen, atomare Buchungen, Kunden-Trennung,
Push-Adresse, Nachtlauf, Webhook, Offenlegung, Datenschutz, Login, kleine Eingabeprüfungen."""
import json
import math
import os
from datetime import date

import pytest

from find_stocks import cashzinsen, corporate, db, dividends, kundenstand, portfolio
from tests.test_api_contract import api, offline  # noqa: F401  (Fixtures)


class Flaky:
    """Verbindung, die bei einer bestimmten Anweisung abbricht (z. B. Verbindung weg)."""

    def __init__(self, c, start: str):
        self.c, self.start = c, start

    def execute(self, sql, *a):
        if sql.lstrip().startswith(self.start):
            raise RuntimeError("simulierter Abbruch")
        return self.c.execute(sql, *a)

    def __getattr__(self, n):
        return getattr(self.c, n)


# ---------- 1. Profil löschen nimmt alles mit ----------

def test_delete_profile_removes_profile_settings_links_and_corp_actions(conn, home):
    portfolio.create_profile(conn, "A", 10000.0, "tr", "bestpreis")
    portfolio.create_profile(conn, "B", 10000.0, "tr", "bestpreis")
    cashzinsen.configure(conn, "A", True, 3.0, today=date(2026, 1, 1))
    cashzinsen.configure(conn, "B", True, 2.0, today=date(2026, 1, 1))
    tok = dividends.ical_token(conn, "A")
    kundenstand.put(conn, "rebalancing_last:A", "2026-01-01")
    pos = portfolio.buy(conn, "A", "SAP.DE", 10, 100.0, stop=90.0)
    assert corporate.apply_split(conn, pos, "2026-06-01", 2.0)

    res = portfolio.delete_profile(conn, "A")
    dump = json.loads(open(res["backup"], encoding="utf-8").read())
    assert {r["key"] for r in dump["tables"]["user_state"]} >= {"cash_zinsen:A", "cash_zinsen_lauf:A",
                                                                "ical_token:A", "rebalancing_last:A"}
    assert len(dump["tables"]["corp_actions"]) == 1 and len(dump["tables"]["ical_links"]) == 1

    keys = {r[0] for r in conn.execute("SELECT key FROM user_state")}
    assert not {k for k in keys if k.endswith(":A")}
    assert "cash_zinsen:B" in keys   # anderes Profil bleibt
    assert kundenstand.token_owner(conn, tok) is None
    assert conn.execute("SELECT COUNT(*) FROM corp_actions").fetchone()[0] == 0

    # Szenario der Prüfung: neues Profil gleichen Namens erbt keine Zins-Einstellung
    portfolio.create_profile(conn, "A", 50000.0, "tr", "bestpreis")
    assert cashzinsen.get(conn, "A")["on"] is False
    assert cashzinsen.accrue(conn, "A", today=date(2026, 12, 13)) == []
    assert portfolio.get_profile(conn, "A")["cash"] == 50000.0


# ---------- 2. Atomare Buchungen ----------

def test_transaction_rolls_back_and_nests(conn):
    portfolio.create_profile(conn, "A", 1000.0, "tr", "bestpreis")
    with pytest.raises(RuntimeError):
        with db.transaction(conn):
            conn.execute("UPDATE profiles SET cash=1 WHERE name='A'")
            raise RuntimeError("x")
    assert portfolio.get_profile(conn, "A")["cash"] == 1000.0
    with db.transaction(conn):
        conn.execute("UPDATE profiles SET cash=2 WHERE name='A'")
        with pytest.raises(RuntimeError):
            with db.transaction(conn):
                conn.execute("UPDATE profiles SET cash=3 WHERE name='A'")
                raise RuntimeError("innen")
    other = db.connect(conn_path(conn))
    assert other.execute("SELECT cash FROM profiles WHERE name='A'").fetchone()[0] == 2
    other.close()


def conn_path(conn):
    from find_stocks import pg
    if pg.is_pg(conn):
        return None
    return conn.execute("PRAGMA database_list").fetchone()[2]


def _reopen(conn):
    p = conn_path(conn)
    conn.close()
    return db.connect(p) if p else db.connect()


def test_split_is_atomic_even_if_later_commit(conn):
    portfolio.create_profile(conn, "A", 10000.0, "tr", "bestpreis")
    pos = portfolio.buy(conn, "A", "SAP.DE", 10, 100.0, stop=90.0)
    with pytest.raises(RuntimeError):
        corporate.apply_split(Flaky(conn, "UPDATE positions SET shares=shares*"), pos, "2026-06-01", 2.0)
    conn.commit()   # spätere Stelle im Tageslauf schreibt fest
    conn = _reopen(conn)
    assert conn.execute("SELECT COUNT(*) FROM corp_actions").fetchone()[0] == 0
    assert conn.execute("SELECT shares FROM positions").fetchone()[0] == 10
    assert corporate.apply_split(conn, pos, "2026-06-01", 2.0)
    assert conn.execute("SELECT shares FROM positions").fetchone()[0] == 20
    conn.close()


def test_split_ohne_stop_haelt_die_anderen_positionen_nicht_auf(conn):
    """ETF ohne Stop: Der Hinweis warf einen TypeError, die übrigen Positionen blieben an dem Tag unangepasst."""
    import pandas as pd
    portfolio.create_profile(conn, "A", 10000.0, "tr", "bestpreis")
    portfolio.buy(conn, "A", "AAA.DE", 10, 100.0, stop=None, on="2026-01-05")
    portfolio.buy(conn, "A", "BBB.DE", 10, 100.0, stop=90.0, on="2026-01-05")
    leer = pd.Series(dtype=float)
    hinweise = []
    r = corporate.process(conn, "A", add_alert=lambda c, kind, title, detail, *a, **k: hinweise.append(detail),
                          fetch=lambda t: (pd.Series([10.0], index=[pd.Timestamp("2026-06-01")]), leer))
    assert r["splits"] == 2
    assert [tuple(x) for x in conn.execute("SELECT shares, stop FROM positions ORDER BY id")] == [(100, None), (100, 9)]
    assert hinweise == ["Jetzt 100 Stück.", "Jetzt 100 Stück, Stop 9,00. Beim Broker prüfen, ob die Stop-Order angepasst wurde."]


def test_dividend_is_atomic(conn):
    portfolio.create_profile(conn, "A", 10000.0, "tr", "bestpreis")
    pos = portfolio.buy(conn, "A", "SAP.DE", 10, 100.0, stop=90.0)
    cash = portfolio.get_profile(conn, "A")["cash"]
    with pytest.raises(RuntimeError):
        corporate.credit_dividend(Flaky(conn, "INSERT INTO trades"), pos, "2026-06-01", 1.0)
    conn.commit()
    conn = _reopen(conn)
    assert portfolio.get_profile(conn, "A")["cash"] == cash
    assert conn.execute("SELECT COUNT(*) FROM corp_actions").fetchone()[0] == 0
    assert corporate.credit_dividend(conn, pos, "2026-06-01", 1.0)
    assert conn.execute("SELECT COUNT(*) FROM trades WHERE action='dividende'").fetchone()[0] == 1
    conn.close()


def test_sell_lot_is_atomic(conn):
    portfolio.create_profile(conn, "A", 10000.0, "tr", "bestpreis")
    portfolio.buy(conn, "A", "SAP.DE", 10, 100.0, stop=90.0)
    cash = portfolio.get_profile(conn, "A")["cash"]
    with pytest.raises(RuntimeError):
        portfolio.sell(Flaky(conn, "INSERT INTO trades"), "A", "SAP.DE", 110.0)
    conn.commit()
    conn = _reopen(conn)
    assert portfolio.get_profile(conn, "A")["cash"] == cash
    assert conn.execute("SELECT shares, open FROM positions").fetchone()[0] == 10
    assert conn.execute("SELECT COUNT(*) FROM trades WHERE action='verkauf'").fetchone()[0] == 0
    portfolio.sell(conn, "A", "SAP.DE", 110.0)
    assert conn.execute("SELECT open FROM positions").fetchone()[0] == 0
    conn.close()


def test_sell_several_lots_still_commits_together(conn):
    portfolio.create_profile(conn, "A", 10000.0, "tr", "bestpreis")
    portfolio.buy(conn, "A", "SAP.DE", 5, 100.0, stop=90.0)
    portfolio.buy(conn, "A", "SAP.DE", 5, 100.0, stop=90.0)
    r = portfolio.sell(conn, "A", "SAP.DE", 110.0, shares=8)
    assert r["lots"] == 2
    conn = _reopen(conn)
    assert conn.execute("SELECT COUNT(*) FROM trades WHERE action='verkauf'").fetchone()[0] == 2
    conn.close()


def test_delete_profile_is_atomic(conn):
    portfolio.create_profile(conn, "A", 10000.0, "tr", "bestpreis")
    portfolio.buy(conn, "A", "SAP.DE", 10, 100.0, stop=90.0)
    with pytest.raises(RuntimeError):
        portfolio.delete_profile(Flaky(conn, "DELETE FROM profiles"), "A")
    conn.commit()
    conn = _reopen(conn)
    assert conn.execute("SELECT COUNT(*) FROM positions WHERE profile='A'").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM trades WHERE profile='A'").fetchone()[0] == 1
    conn.close()


@pytest.mark.skipif(bool(os.environ.get("FIND_STOCKS_TEST_PG")),
                    reason="SQLite: offene Änderungen; Postgres schreibt ohne Klammer sofort (Klammer: db.transaction)")
def test_customer_day_rolls_back_after_error(conn, monkeypatch):
    from find_stocks.web import server
    conn.executescript(server.ALERTS_SCHEMA)
    portfolio.create_profile(conn, "A", 1000.0, "tr", "bestpreis")

    def half(c, name, add_alert=None):
        c.execute("UPDATE profiles SET cash=1 WHERE name=?", (name,))   # halbe Buchung, nicht festgeschrieben
        raise RuntimeError("Abbruch mitten in der Buchung")

    class Stop(Exception):
        pass

    def later(c, name, **kw):
        c.commit()   # eine spätere Stelle schreibt fest
        raise Stop

    monkeypatch.setattr(server.corporate, "process", half)
    monkeypatch.setattr(server, "positions_payload", later)
    monkeypatch.setattr(server.cashzinsen, "accrue", lambda c, n: [])
    with pytest.raises(Stop):
        server._customer_day(conn, False)
    conn = _reopen(conn)
    assert portfolio.get_profile(conn, "A")["cash"] == 1000.0
    conn.close()


# ---------- 3. Server: Job-Status und Tageslauf je Kunde ----------

PG = bool(os.environ.get("FIND_STOCKS_TEST_PG"))
needs_pg = pytest.mark.skipif(not PG, reason="nur mit Postgres")


def test_job_view_hides_other_customers(monkeypatch):
    from find_stocks.web import server
    monkeypatch.setattr(server, "STATE", server.State())
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    tok = db.CURRENT_USER.set("kunde-a")
    try:
        assert server.STATE.start_job("prices", "Positionen prüfen (Geheim-a)")
        server.STATE.set_job(error="Fehler bei Kunde a", warning="Keine Kurse für GEHEIM.DE")
        assert server.job_view()["step"] == "Positionen prüfen (Geheim-a)"   # eigener Job: voller Stand
    finally:
        db.CURRENT_USER.reset(tok)
    tok = db.CURRENT_USER.set("kunde-b")
    try:
        body = json.dumps(server.job_view())
        assert "Geheim" not in body and "Kunde a" not in body and "GEHEIM" not in body
        assert server.job_view()["running"] is True
    finally:
        db.CURRENT_USER.reset(tok)
    monkeypatch.setenv("FIND_STOCKS_MODE", "single")
    assert server.job_view()["error"] == "Fehler bei Kunde a"   # Mac: alles wie bisher


@needs_pg
def test_customer_cannot_start_daily_run_and_sees_neutral_job(api, monkeypatch):
    from find_stocks.web import server
    from tests.test_auth import _as_app_role, _client, _login, multi  # noqa: F401
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    monkeypatch.setenv("FIND_STOCKS_BASE_URL", "https://testserver")
    _as_app_role(monkeypatch)
    c = _client()
    h = {"X-CSRF-Token": _login(c, "kunde-b@example.org")}
    called = []
    monkeypatch.setattr(server, "daily_job", lambda **kw: called.append(kw))
    r = c.post("/api/run", json={}, headers=h)
    assert r.status_code == 403 and not called
    assert not server.STATE.job["running"]
    server.STATE.set_job(step="Positionen prüfen (Geheim-a)", error="Fehler bei Kunde a")
    assert "Geheim-a" not in c.get("/api/job").text and "Kunde a" not in c.get("/api/job").text


# ---------- 4. Push: Betreiber-Schlüssel und interne Adressen ----------

@pytest.mark.parametrize("url", ["http://169.254.169.254/latest", "http://127.0.0.1:8080", "http://10.0.0.5",
                                 "http://172.20.1.1", "http://192.168.1.1", "http://[::1]:80", "http://localhost",
                                 "http://intern", "https://metadata.google.internal"])
def test_push_server_rejects_internal_addresses_in_multi_mode(conn, monkeypatch, url):
    from find_stocks import push
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    with pytest.raises(ValueError):
        push.update(conn, {"server": url})
    assert push._blocked_server(url, resolve=False)
    monkeypatch.setenv("FIND_STOCKS_MODE", "single")
    push.update(conn, {"server": url})   # Mac: eigener Server im Heimnetz bleibt möglich


def test_push_token_only_to_operator_server(monkeypatch):
    from find_stocks import push
    monkeypatch.setenv("FIND_STOCKS_NTFY_TOKEN", "BETREIBER-GEHEIM")
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    monkeypatch.setattr("socket.getaddrinfo", lambda host, *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))])
    sent = []

    class Opener:
        def open(self, req, timeout=None):
            sent.append((req.full_url, req.get_header("Authorization")))
            raise OSError("kein Netz im Test")

    monkeypatch.setattr(push.urllib.request, "build_opener", lambda *a: Opener())
    for url in ("https://ntfy.sh", "https://kunde.example.org"):
        with pytest.raises(OSError):
            push._http_send(url, {"topic": "x"})
    assert sent == [("https://ntfy.sh", "Bearer BETREIBER-GEHEIM"), ("https://kunde.example.org", None)]
    monkeypatch.setenv("FIND_STOCKS_NTFY_SERVER", "https://push.betreiber.example")
    assert push.token_for("https://push.betreiber.example/") == "BETREIBER-GEHEIM"
    # gespeicherte interne Adresse (vor der Prüfung eingetragen) wird beim Versand abgelehnt
    with pytest.raises(ValueError):
        push._http_send("http://169.254.169.254/latest", {"topic": "x"})
    monkeypatch.setattr("socket.getaddrinfo", lambda host, *a, **k: [(2, 1, 6, "", ("10.1.2.3", 0))])
    with pytest.raises(ValueError):
        push._http_send("https://zeigt-nach-innen.example.org", {"topic": "x"})


# ---------- 5. Nachtlauf ohne Kunde: Kurse und Wochenstand aller Kunden ----------

@needs_pg
def test_nightly_sees_open_positions_and_records_week_per_customer(conn, monkeypatch):
    from find_stocks import konten, mandanten, push, wochenbericht
    from find_stocks.web import server
    from tests.test_mandanten import _as_app
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    conn.executescript(server.ALERTS_SCHEMA)
    conn.executescript(wochenbericht.SCHEMA)
    konten.ensure(conn)
    a, _ = konten.get_or_create_user(conn, "a@example.org")
    b, _ = konten.get_or_create_user(conn, "b@example.org")
    _as_app(conn, None)
    for user, prof, tk in ((a, "Depot A", "SAP.DE"), (b, "Depot B", "ADS.DE")):
        with mandanten.as_customer(conn, user):
            portfolio.create_profile(conn, prof, 1000, "tr", "bestpreis")
            portfolio.buy(conn, prof, tk, 1, 10.0, stop=9.0)
    conn.set_user(None)   # wie im Worker: kein Kunde gesetzt
    assert set(server.open_tickers_all(conn)) == {"SAP.DE", "ADS.DE"}

    monkeypatch.setattr(server, "_customer_day", lambda c, news: None)
    monkeypatch.setattr(push, "weekly_digest", lambda c, w: None)
    server._customers_day(conn, [], False)
    for user, prof in ((a, "Depot A"), (b, "Depot B")):
        with mandanten.as_customer(conn, user):
            assert [r[0] for r in conn.execute("SELECT profile FROM weekly_history")] == [prof]


# ---------- 6. Stripe-Webhook ohne Sitzung und ohne CSRF ----------

def test_stripe_webhook_reachable_without_session(home, monkeypatch):
    pytest.importorskip("fastapi")
    import time

    from fastapi.testclient import TestClient

    from find_stocks.api import app as api_app
    from find_stocks.billing import webhook
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_test")
    c = TestClient(api_app.create_app(), base_url="https://testserver")
    h = {"Content-Type": "application/json"}
    bad = c.post("/api/billing/webhook", content=b"{}", headers={**h, "Stripe-Signature": "t=1,v1=x"})
    assert bad.status_code == 400   # Signatur geprüft, nicht 401/403
    body = json.dumps({"id": "evt_1", "type": "ping", "data": {"object": {}}}).encode()
    t = int(time.time())
    ok = c.post("/api/billing/webhook", content=body,
                headers={**h, "Stripe-Signature": f"t={t},v1={webhook.signatur(body, 'whsec_test', t)}"})
    assert ok.status_code == 200 and ok.json()["ok"] is True
    # andere POSTs brauchen weiter eine Sitzung
    assert c.post("/api/profile", json={"name": "x", "capital": 1}).status_code == 401


# ---------- 7. Offenlegung: eigener Bestand nur aus eingetragenen Ersteller-Profilen ----------

def test_eigenbestand_only_from_configured_creator_profiles(conn, monkeypatch):
    from find_stocks import autopilot
    from find_stocks.web import offenlegung
    for name in ("Noah", "Kunde", "Claude"):
        portfolio.create_profile(conn, name, 10000.0, "tr", "bestpreis")
    portfolio.buy(conn, "Noah", "SAP.DE", 1, 100.0, stop=90.0)
    portfolio.buy(conn, "Kunde", "ADS.DE", 1, 100.0, stop=90.0)
    portfolio.buy(conn, "Claude", "BMW.DE", 1, 100.0, stop=90.0)
    autopilot.enable(conn, "Claude")
    monkeypatch.delenv("FIND_STOCKS_MODE", raising=False)

    monkeypatch.setattr(offenlegung, "_cfg", lambda: {"profile": []})
    assert offenlegung.eigenbestand(conn) == set()   # leer = keine Angabe, nicht alle Profile
    assert "nicht eingerichtet" in offenlegung.payload(conn, None)["konflikte_text"]

    monkeypatch.setattr(offenlegung, "_cfg", lambda: {"profile": ["Noah", "Claude"]})
    assert offenlegung.eigenbestand(conn) == {"SAP.DE"}   # Papier-/verwaltetes Profil zählt nicht
    assert "nicht eingerichtet" not in offenlegung.payload(conn, None)["konflikte_text"]

    # Server: nie aus den Profilen des anfragenden Kunden (gleicher Profilname wie beim Ersteller)
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    assert offenlegung.eigenbestand(conn) == set()
    assert "nicht eingerichtet" in offenlegung.payload(conn, None)["konflikte_text"]


@needs_pg
def test_eigenbestand_on_server_reads_creator_account(conn, monkeypatch):
    from find_stocks import konten, mandanten
    from find_stocks.web import offenlegung
    from tests.test_mandanten import _as_app
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    konten.ensure(conn)
    noah, _ = konten.get_or_create_user(conn, "noah@example.org")
    kunde, _ = konten.get_or_create_user(conn, "kunde@example.org")
    _as_app(conn, None)
    for user, tk in ((noah, "SAP.DE"), (kunde, "ADS.DE")):
        with mandanten.as_customer(conn, user):
            portfolio.create_profile(conn, "Haupt", 10000.0, "tr", "bestpreis")
            portfolio.buy(conn, "Haupt", tk, 1, 100.0, stop=90.0)
    monkeypatch.setattr(offenlegung, "_cfg", lambda: {"profile": ["Haupt"], "konto": "noah@example.org"})
    conn.close()
    url = db.database_url()
    from tests.test_mandanten import APP_ROLE
    url = url.replace("-capp.user_id=local", f"-capp.user_id=local -crole={APP_ROLE}")
    monkeypatch.setenv("FIND_STOCKS_DATABASE_URL", url)
    monkeypatch.setattr(db, "_PG_READY", db._PG_READY | {url})
    tok = db.CURRENT_USER.set(kunde)
    try:
        c = db.connect()
        assert offenlegung.eigenbestand(c) == {"SAP.DE"}
        assert {r[0] for r in c.execute("SELECT ticker FROM positions")} == {"ADS.DE"}   # Kunde bleibt Kunde
        c.close()
    finally:
        db.CURRENT_USER.reset(tok)


# ---------- 8. Datenschutz: Export, endgültiges Löschen, outbox.log ----------

def test_export_contains_corp_actions_and_login_links(multi_sqlite):
    from find_stocks import datenschutz, konten
    conn = db.connect()
    konten.ensure(conn)
    uid, _ = konten.get_or_create_user(conn, "ex@example.org")
    conn.execute("INSERT INTO login_links (token_hash, email, ip, created, expires) VALUES (?,?,?,?,?)",
                 ("geheim-hash", "ex@example.org", "1.2.3.4", "2026-12-01T00:00:00", "2026-12-01T00:15:00"))
    conn.execute("INSERT INTO login_links (token_hash, email, ip, created, expires) VALUES (?,?,?,?,?)",
                 ("anderer", "fremd@example.org", "5.6.7.8", "2026-12-01T00:00:00", "2026-12-01T00:15:00"))
    import contextlib

    from find_stocks import mandanten
    with mandanten.as_customer(conn, uid) if PG else contextlib.nullcontext():
        portfolio.create_profile(conn, "A", 10000.0, "tr", "bestpreis")
        pos = portfolio.buy(conn, "A", "SAP.DE", 10, 100.0, stop=90.0)
        corporate.apply_split(conn, pos, "2026-06-01", 2.0)
        data = datenschutz.export(conn, uid)
    assert data["tabellen"]["corp_actions"][0]["kind"] == "split"
    assert any(r["ip"] == "1.2.3.4" for r in data["anmelde_links"])
    text = json.dumps(data, default=str)
    assert "geheim-hash" not in text and "fremd@example.org" not in text
    conn.close()


@pytest.fixture
def multi_sqlite(home, monkeypatch):
    monkeypatch.setenv("FIND_STOCKS_MODE", "single")
    return home


def test_profile_backup_per_customer_and_no_server_path(home, monkeypatch):
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    conn = db.connect()
    tok = db.CURRENT_USER.set("kunde-1")
    try:
        portfolio.create_profile(conn, "A", 1000.0, "tr", "bestpreis")
        res = portfolio.delete_profile(conn, "A")
    finally:
        db.CURRENT_USER.reset(tok)
    conn.close()
    assert "/" not in res["backup"] and str(home) not in res["backup"]
    assert (home / "geloeschte_profile" / "kunde-1" / res["backup"]).is_file()
    assert portfolio.backup_folder("kunde-1") == home / "geloeschte_profile" / "kunde-1"


@needs_pg
def test_purge_removes_corp_actions_and_profile_backups(conn, monkeypatch):
    from find_stocks import datenschutz, konten, mandanten
    from tests.test_mandanten import _as_app
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    konten.ensure(conn)
    corporate.ensure_schema(conn)
    a, _ = konten.get_or_create_user(conn, "a@example.org")
    b, _ = konten.get_or_create_user(conn, "b@example.org")
    _as_app(conn, None)
    for user in (a, b):
        with mandanten.as_customer(conn, user):
            portfolio.create_profile(conn, "Haupt", 10000.0, "tr", "bestpreis")
            pos = portfolio.buy(conn, "Haupt", "SAP.DE", 10, 100.0, stop=90.0)
            corporate.apply_split(conn, pos, "2026-06-01", 2.0)
            portfolio.create_profile(conn, "Alt", 1000.0, "tr", "bestpreis")
            portfolio.delete_profile(conn, "Alt")
    datenschutz.request_delete(conn, a)
    from datetime import timedelta
    assert datenschutz.purge(conn, now=konten._now() + timedelta(days=datenschutz.PURGE_DAYS + 1)) == [a]
    assert not portfolio.backup_folder(a).exists() and any(portfolio.backup_folder(b).iterdir())
    with mandanten.as_customer(conn, b):
        assert len(datenschutz._corp_actions(conn, b)) == 1
        assert conn.execute("SELECT COUNT(*) FROM corp_actions").fetchone()[0] == 1


def test_outbox_log_is_limited(home, monkeypatch):
    from find_stocks import mail
    monkeypatch.delenv("FIND_STOCKS_SMTP_HOST", raising=False)
    monkeypatch.setattr(mail, "OUTBOX_MAX_BYTES", 4000)
    for i in range(200):
        mail.send(f"n{i}@example.org", "Anmelde-Link", "x" * 100)
    text = (home / "outbox.log").read_text(encoding="utf-8")
    assert len(text.encode()) <= 4000 and text.startswith("--- ") and "n199@example.org" in text


# ---------- 9. Login: Herkunft, Sicherheits-Header, Lösch-Mail ----------

def _auth_client():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from find_stocks.api import app as api_app
    return TestClient(api_app.create_app(), base_url="https://testserver", follow_redirects=False)


@pytest.fixture
def multi_auth(home, monkeypatch):
    from find_stocks import mail
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    monkeypatch.setenv("FIND_STOCKS_BASE_URL", "https://testserver")
    mail.SENT.clear()
    return home


def test_verify_rejects_foreign_origin(multi_auth):
    import re

    from find_stocks import mail
    c = _auth_client()
    assert c.post("/auth/link", json={"email": "o@example.org"}).status_code == 200
    token = re.search(r"t=([\w-]+)", mail.SENT[-1].get_content()).group(1)
    r = c.post("/auth/verify", data={"t": token}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and not c.cookies.get("__Host-sid")
    r = c.post("/auth/verify", data={"t": token}, headers={"Referer": "https://evil.example/x"})
    assert r.status_code == 403
    r = c.post("/auth/verify", data={"t": token}, headers={"Origin": "https://testserver"})
    assert r.status_code == 303   # Link wurde durch die Ablehnungen nicht verbraucht


def test_auth_pages_have_security_headers(multi_auth):
    r = _auth_client().get("/auth/anmelden?t=abc")
    assert r.headers["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_delete_mail_names_link_login(multi_auth):
    from find_stocks import mail
    from tests.test_auth import _login
    c = _auth_client()
    csrf = _login(c, "weg2@example.org")
    assert c.post("/auth/delete", json={"confirm": "weg2@example.org"}, headers={"X-CSRF-Token": csrf}).json()["ok"]
    text = mail.SENT[-1].get_content()
    assert "Anmelde-Link" in text and "Passkey" in text


def test_auth_handlers_do_not_block_event_loop():
    import inspect
    pytest.importorskip("webauthn")

    from find_stocks.api import auth
    src = inspect.getsource(auth.router)
    # jeder async-Handler gibt die Arbeit mit Datenbank/SMTP an den Threadpool ab
    for name in ("link", "verify", "end_one", "delete", "reg_verify", "login_verify", "passkey_delete"):
        body = src.split(f"async def {name}(", 1)[1].split("\n    @r.", 1)[0].split("\n    def _", 1)[0]
        assert "_conn()" not in body and "mail.send" not in body, name
        assert "run_in_threadpool" in body, name


# ---------- 10. Kleinigkeiten ----------

@pytest.mark.parametrize("name, capital", [("", 1000.0), ("   ", 1000.0), (None, 1000.0), (5, 1000.0),
                                           ("A", float("nan")), ("A", float("inf")), ("A", -1.0), ("A", "viel")])
def test_create_profile_rejects_bad_input(conn, name, capital):
    with pytest.raises(portfolio.ProfileError):
        portfolio.create_profile(conn, name, capital, "tr", "bestpreis")
    assert portfolio.list_profiles(conn) == []


def test_lasttest_needs_explicit_flag(monkeypatch, capsys):
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location("lasttest", os.path.join(os.path.dirname(__file__), "..",
                                                                           "werkzeuge", "lasttest.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    called = []
    monkeypatch.setattr(mod, "vorbereiten", lambda n: called.append(n))
    monkeypatch.delenv("FIND_STOCKS_LASTTEST", raising=False)
    monkeypatch.setattr(sys, "argv", ["lasttest.py", "vorbereiten", "--kunden", "3"])
    assert mod.main() == 2 and not called
    monkeypatch.setattr(sys, "argv", ["lasttest.py", "vorbereiten", "--testdatenbank", "--kunden", "3"])
    assert mod.main() == 0 and called == [3]
    monkeypatch.setenv("FIND_STOCKS_LASTTEST", "1")
    monkeypatch.setattr(sys, "argv", ["lasttest.py", "vorbereiten"])
    assert mod.main() == 0


def test_mac_app_opens_webcal_and_build_names_real_command():
    root = os.path.join(os.path.dirname(__file__), "..", "mac")
    swift = open(os.path.join(root, "FindStocks.swift"), encoding="utf-8").read()
    assert '"webcal"' in swift
    build = open(os.path.join(root, "build.sh"), encoding="utf-8").read()
    assert "find-stocks app installieren" not in build and "run.sh" in build


def test_vapid_key_is_never_overwritten(home, monkeypatch):
    pytest.importorskip("py_vapid")
    from find_stocks import webpush
    path = home / "vapid_private.pem"
    first = webpush.public_key()
    old = path.read_bytes()
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    webpush._create_key(path)   # zweiter Prozess legt gleichzeitig an: der vorhandene Schlüssel bleibt
    assert path.read_bytes() == old and webpush.public_key() == first
    assert [p.name for p in home.iterdir() if p.name.endswith(".tmp")] == []


# ---------- Vorwärmen je Kunde ----------

def test_warm_views_runs_for_requesting_customer(monkeypatch):
    import threading

    from find_stocks.web import server
    seen, done = [], threading.Event()

    def warm(profile, conn=None):
        seen.append((db.CURRENT_USER.get(), profile))
        done.set()

    monkeypatch.setattr(server, "_warm_views", warm)
    monkeypatch.setattr(server.scanner, "scan", lambda *a, **k: ([], {}))
    monkeypatch.setattr(server, "_info", lambda info: {})
    monkeypatch.setattr(server, "_conn", lambda: type("C", (), {"close": lambda self: None})())
    monkeypatch.setattr(server, "STATE", server.State())
    tok = db.CURRENT_USER.set("kunde-x")
    try:
        server.run_scan("Haupt")
    finally:
        db.CURRENT_USER.reset(tok)
    assert done.wait(5) and seen == [("kunde-x", "Haupt")]


def test_warm_up_skipped_in_multi_mode(monkeypatch):
    from find_stocks.web import server
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    monkeypatch.setattr(server, "_conn", lambda: (_ for _ in ()).throw(AssertionError("kein Vorwärmen ohne Kunde")))
    server.warm_up()
