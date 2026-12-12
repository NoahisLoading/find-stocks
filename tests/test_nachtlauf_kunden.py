"""Nachtlauf je Kunde (Phase F): Marktmeldungen, Profil-Teil und Push-Bündel laufen für jeden Kunden getrennt."""
import os

import pytest

from find_stocks import db, konten, mandanten, portfolio, push
from find_stocks.web import server


def test_single_mode_runs_once_without_switching(conn, monkeypatch):
    monkeypatch.delenv("FIND_STOCKS_MODE", raising=False)
    conn.executescript(server.ALERTS_SCHEMA)
    assert mandanten.customers(conn) == [None]
    seen = []
    monkeypatch.setattr(server, "_customer_day", lambda c, news: seen.append(db.CURRENT_USER.get()))
    server._customers_day(conn, [("markt", "Testmeldung", "", "warn")], False)
    assert seen == [None]
    assert conn.execute("SELECT COUNT(*) FROM alerts WHERE title='Testmeldung'").fetchone()[0] == 1


def test_single_mode_failure_still_fails_the_run(conn, monkeypatch):
    monkeypatch.delenv("FIND_STOCKS_MODE", raising=False)

    def boom(c, news):
        raise RuntimeError("kaputt")
    monkeypatch.setattr(server, "_customer_day", boom)
    with pytest.raises(RuntimeError):
        server._customers_day(conn, [], False)


@pytest.mark.skipif(not os.environ.get("FIND_STOCKS_TEST_PG"), reason="nur mit Postgres")
def test_each_customer_gets_own_profiles_alerts_and_push(conn, monkeypatch):
    from tests.test_mandanten import _as_app
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    conn.executescript(server.ALERTS_SCHEMA)
    konten.ensure(conn)
    a, _ = konten.get_or_create_user(conn, "a@example.org")
    b, _ = konten.get_or_create_user(conn, "b@example.org")
    _as_app(conn, None)
    for user, prof in ((a, "Depot A"), (b, "Depot B")):
        with mandanten.as_customer(conn, user):
            portfolio.create_profile(conn, prof, 1000, "tr", "bestpreis")
    with mandanten.as_customer(conn, a):
        push.update(conn, {"topic": "thema-nur-fuer-a"})
    assert mandanten.customers(conn) == [a, b]

    seen, sent = {}, []

    def day(c, news):
        seen[db.CURRENT_USER.get()] = [p["name"] for p in portfolio.list_profiles(c)]
        for p in portfolio.list_profiles(c):
            server.add_alert(c, "verkauf", f"Regel ausgelöst in {p['name']}", "", "sell", p["name"])

    monkeypatch.setattr(server, "_customer_day", day)
    monkeypatch.setattr(push, "_send_items", lambda c, items, now=None: sent.append((db.current_user(), items)) or 1)
    monkeypatch.setattr(push, "weekly_digest", lambda c, w: None)
    server._customers_day(conn, [("markt", "Markt fällt", "", "warn")], False)

    assert seen == {a: ["Depot A"], b: ["Depot B"]}
    for user, other in ((a, "Depot B"), (b, "Depot A")):
        with mandanten.as_customer(conn, user):
            titles = {r[0] for r in conn.execute("SELECT title FROM alerts")}
        assert "Markt fällt" in titles and f"Regel ausgelöst in {other}" not in titles
    # Push nur für A (nur A hat ein Thema), mit A's Meldungen
    pushed = {u: [i["title"] for i in items] for u, items in sent if items}
    assert set(pushed) == {a} and "Regel ausgelöst in Depot A" in pushed[a]
