"""Einstellungen je Kunde (Push, Umschicht-Hinweis, Kalender-Abo) statt in der gemeinsamen Tabelle app_state.

app_state bleibt für Daten, die allen gehören (letzter Tageslauf, Makro-Ampel, Stand der Fundamentaldaten, …).
Was einem Kunden gehört, liegt in `user_state`: auf dem Mac eine einfache Tabelle, auf dem Server kundengetrennt
(mandanten.EXTRA_USER_TABLES). Beim ersten Anlegen ziehen die bisherigen Schlüssel aus app_state um.

Kalender-Abo: Die Adresse /kalender/<geheim>.ics wird ohne Login abgerufen (Kalender-Apps können das nicht).
Deshalb gibt es zusätzlich `ical_links` mit dem Hash des Geheimnisses, dem Kunden (`owner`) und dem Depot
(`depot`). Die Spalten heißen bewusst nicht user_id/profile: Diese Tabelle muss vor dem Wissen, wer anfragt,
lesbar sein und darf deshalb nicht kundengetrennt sein.
"""
from __future__ import annotations

import hashlib

from . import sql

SCHEMA = """
CREATE TABLE IF NOT EXISTS user_state (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS ical_links (token_hash TEXT PRIMARY KEY, owner TEXT NOT NULL, depot TEXT NOT NULL);
"""

# Schlüssel in app_state, die einem Kunden gehören (Stand 12. 12. 2026)
_MOVE = ("push_%", "rebalancing_last:%", "ical_token:%")


def ensure(conn) -> None:
    have = set(sql.tables(conn))
    if {"user_state", "ical_links"} <= have:
        return
    from . import db, mandanten
    conn.executescript(SCHEMA)
    mandanten.protect(conn, "user_state")   # Server: je Kunde getrennt (auf SQLite ohne Wirkung)
    if "app_state" in have:
        where = " OR ".join("key LIKE ?" for _ in _MOVE)
        rows = conn.execute(f"SELECT key, value FROM app_state WHERE {where}", _MOVE).fetchall()
        for key, value in rows:
            sql.upsert(conn, "user_state", (key, value))
            if key.startswith("ical_token:") and value:
                sql.insert_ignore(conn, "ical_links", (_hash(value), db.current_user(), key.split(":", 1)[1]))
        conn.execute(f"DELETE FROM app_state WHERE {where}", _MOVE)
    conn.commit()


def get(conn, key: str, default=None):
    ensure(conn)
    r = conn.execute("SELECT value FROM user_state WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def put(conn, key: str, value) -> None:
    ensure(conn)
    sql.upsert(conn, "user_state", (key, str(value)))
    conn.commit()


def delete(conn, key: str) -> None:
    ensure(conn)
    conn.execute("DELETE FROM user_state WHERE key=?", (key,))
    conn.commit()


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def link_token(conn, token: str, depot: str, old: str | None = None) -> None:
    """Kalender-Geheimnis dem Kunden der Anfrage und dem Depot zuordnen; das alte ungültig machen."""
    from . import db
    ensure(conn)
    if old:
        conn.execute("DELETE FROM ical_links WHERE token_hash=?", (_hash(old),))
    sql.upsert(conn, "ical_links", (_hash(token), db.current_user(), depot))
    conn.commit()


def token_owner(conn, token: str) -> tuple[str, str] | None:
    """(Kunde, Depot) zum Kalender-Geheimnis oder None."""
    ensure(conn)
    r = conn.execute("SELECT owner, depot FROM ical_links WHERE token_hash=?", (_hash(token),)).fetchone()
    return (r[0], r[1]) if r else None
