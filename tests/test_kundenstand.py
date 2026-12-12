"""Einstellungen je Kunde (user_state) und Kalender-Abo ohne Login (ical_links)."""
from find_stocks import dividends, kundenstand, portfolio, push, sql


def test_moves_customer_keys_out_of_app_state(conn):
    for t in ("user_state", "ical_links"):   # wie eine Datenbank von vor dem Umbau
        conn.execute(f"DROP TABLE IF EXISTS {t}")
    conn.execute("CREATE TABLE IF NOT EXISTS app_state (key TEXT PRIMARY KEY, value TEXT)")
    for k, v in (("push_topic", "mein-thema-123"), ("rebalancing_last:P", "2026-12-01"),
                 ("ical_token:P", "x" * 32), ("makro_ampel", "gruen")):
        sql.upsert(conn, "app_state", (k, v))
    conn.commit()
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    assert push.settings(conn)["topic"] == "mein-thema-123"
    assert kundenstand.get(conn, "rebalancing_last:P") == "2026-12-01"
    left = {r[0] for r in conn.execute("SELECT key FROM app_state")}
    assert left == {"makro_ampel"}                       # Gemeinsames bleibt, Kunden-Schlüssel ziehen um
    assert dividends.ical_token(conn, "P") == "x" * 32   # alte Abo-Adresse gilt weiter
    assert dividends.owner_for_token(conn, "x" * 32) == ("local", "P")


def test_renewed_calendar_token_invalidates_old(conn):
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    old = dividends.ical_token(conn, "P")
    new = dividends.ical_token(conn, "P", renew=True)
    assert old != new and dividends.profile_for_token(conn, old) is None
    assert dividends.profile_for_token(conn, new) == "P"
    # In der Datenbank steht für die Abfrage ohne Login nur der Hash
    assert new not in {r[0] for r in conn.execute("SELECT token_hash FROM ical_links")}
