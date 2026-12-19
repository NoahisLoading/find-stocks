"""Kunden-Trennung auf dem Server (Postgres, Row-Level-Security). Läuft nur mit FIND_STOCKS_TEST_PG.

Superuser umgehen Row-Level-Security immer; die Tests wechseln deshalb in eine normale Rolle wie die Web-App.
"""
import os

import pytest

from find_stocks import db, mandanten, portfolio, sql
from find_stocks.web import extras

pytestmark = pytest.mark.skipif(not os.environ.get("FIND_STOCKS_TEST_PG"), reason="nur mit Postgres")

APP_ROLE = "find_stocks_app_test"


def _as_app(conn, user: str | None):
    """Verbindung in die normale App-Rolle versetzen und Kunden-Nummer setzen."""
    raw = conn._raw
    if not raw.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (APP_ROLE,)).fetchone():
        raw.execute(f"CREATE ROLE {APP_ROLE} NOSUPERUSER NOBYPASSRLS")
    schema = raw.execute("SELECT current_schema()").fetchone()[0]
    raw.execute(f"GRANT USAGE ON SCHEMA {schema} TO {APP_ROLE}")
    raw.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {schema} TO {APP_ROLE}")
    raw.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA {schema} TO {APP_ROLE}")
    raw.execute(f"SET ROLE {APP_ROLE}")
    conn.set_user(user)
    return conn


def _seed(conn, user):
    _as_app(conn, user)
    portfolio.create_profile(conn, "Haupt", 10_000, "tr", "bestpreis")
    portfolio.buy(conn, "Haupt", "SAP.DE", 2, 100.0, stop=90.0)
    extras.ensure_schema(conn)
    conn.execute("INSERT INTO watchlist (profile, ticker, added) VALUES (?,?,?)", ("Haupt", "AAPL", "2026-12-12"))
    return conn


def test_every_profile_table_is_protected(home):
    conn = db.connect()
    tables = mandanten.user_tables(conn)
    assert {"profiles", "positions", "trades", "tax_state", "deposits", "watchlist", "alerts",
            "kern_plan", "savings_plans", "tr_imports", "autopilot_orders", "weekly_history", "vermoegen_posten",
            "vermoegen_staende"} <= set(tables)
    rls = {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = ANY(?)", (tables,))}
    assert all(rls[t] == (True, True) for t in tables), rls
    assert all("user_id" in sql.table_columns(conn, t, include_user=True) for t in tables)
    assert all("user_id" not in sql.table_columns(conn, t) for t in tables)


def test_customer_a_never_sees_customer_b(home):
    a = _seed(db.connect(), "kunde-a")
    b = db.connect()
    _seed(b, "kunde-b")            # gleicher Profilname erlaubt
    for conn, me in ((a, "kunde-a"), (b, "kunde-b")):
        assert [p["name"] for p in portfolio.list_profiles(conn)] == ["Haupt"]
        assert len(portfolio.open_positions(conn, "Haupt")) == 1
        for t in mandanten.user_tables(conn):
            owners = {r[0] for r in conn.execute(f'SELECT DISTINCT user_id FROM "{t}"')}
            assert owners <= {me}, (t, owners)
    portfolio.sell(a, "Haupt", "SAP.DE", 110.0)       # A verkauft, B bleibt unberührt
    assert portfolio.open_positions(a, "Haupt") == []
    assert len(portfolio.open_positions(b, "Haupt")) == 1
    # Ohne Kunden-Nummer sieht eine Sitzung nichts und kann nichts anlegen
    a.set_user(None)
    assert portfolio.list_profiles(a) == []
    with pytest.raises(Exception):
        portfolio.create_profile(a, "Fremd", 1_000, "tr", "bestpreis")


def test_writing_rows_for_another_customer_is_refused(home):
    a = _seed(db.connect(), "kunde-a")
    with pytest.raises(Exception):
        a.execute("INSERT INTO profiles (user_id, name, capital, cash, broker, tariff, risk, created) "
                  "VALUES ('kunde-b', 'X', 1, 1, 'tr', 'bestpreis', '1', '2026-12-12')")
    n = a.execute("UPDATE profiles SET cash = 0 WHERE user_id = 'kunde-b'").rowcount
    assert n == 0


def test_reused_connection_forgets_customer_and_role(home):
    """Der Verbindungs-Vorrat (pg.py) darf Kunden-Nummer und Rolle nicht an die nächste Anfrage weitergeben."""
    from find_stocks import pg
    pg.close_pool()
    first = _as_app(db.connect(), "kunde-a")
    raw = first._raw
    first.close()
    second = db.connect()
    assert second._raw is raw                       # wirklich dieselbe Verbindung aus dem Vorrat
    user, setting = second._raw.execute("SELECT current_user, current_setting('app.user_id', true)").fetchone()
    assert user != APP_ROLE
    assert setting == "local"                       # Startwert aus der Test-Adresse, nicht "kunde-a"
    second.close()


def test_connection_in_open_transaction_is_not_reused(home):
    from find_stocks import pg
    pg.close_pool()
    conn = db.connect()
    raw = conn._raw
    raw.execute("BEGIN")   # conn.execute("BEGIN") ist in pg.py bewusst ohne Wirkung
    conn.close()
    assert raw.closed
    other = db.connect()
    assert other._raw is not raw
    other.close()
