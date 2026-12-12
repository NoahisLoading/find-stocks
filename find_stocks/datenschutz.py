"""Datenschutz-Funktionen (Mehrbenutzer-Umbau, Phase H): Daten herunterladen (Art. 15/20 DSGVO), Konto löschen (Art. 17).

Export: alle eigenen Zeilen aller Kunden-Tabellen (mandanten.user_tables) plus Konto, Geräte und Passkeys
(ohne Schlüssel), als ZIP mit `daten.json` und einer CSV je Tabelle. Auf dem Server zeigt die Zeilen-Sperre nur
die eigenen Zeilen; die Spalte user_id lässt der Export weg.

Löschen: Konto sofort gesperrt (alle Sitzungen beendet), nach 30 Tagen endgültig gelöscht (`purge`, läuft im
Tageslauf). Wer sich in den 30 Tagen wieder anmeldet, hebt die Löschung auf (konten.get_or_create_user).
"""
from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import timedelta

from . import konten, kundenstand, mandanten, pg

PURGE_DAYS = 30


def _rows(conn, table: str, account_id: str | None) -> list[dict]:
    # Auf dem Server zusätzlich ausdrücklich nach Kunde filtern: Liefe das als Datenbank-Besitzer, griffe die
    # Zeilen-Sperre nicht, und ohne Filter kämen fremde Zeilen mit.
    if pg.is_pg(conn):
        from . import db
        cur = conn.execute(f'SELECT * FROM "{table}" WHERE user_id=?', (account_id or db.current_user(),))
    else:
        cur = conn.execute(f'SELECT * FROM "{table}"')
    return [{k: r[k] for k in r.keys() if k != "user_id"} for r in cur]


def export(conn, account_id: str | None) -> dict:
    """Alle Daten des Kunden der Verbindung als dict (Tabelle → Zeilen)."""
    out: dict = {"hinweis": "Alle Daten, die find-stocks zu deinem Konto speichert (Art. 15 und 20 DSGVO).",
                 "konto": None, "tabellen": {}}
    if account_id:
        konten.ensure(conn)
        u = konten.user_by_id(conn, account_id)
        out["konto"] = {k: u[k] for k in ("email", "created", "plan", "plan_until")} if u else None
        out["geraete"] = konten.list_sessions(conn, account_id)
        out["passkeys"] = [{k: p[k] for k in ("name", "created", "last_used")} for p in konten.passkeys_of(conn, account_id)]
    kundenstand.ensure(conn)
    for t in mandanten.user_tables(conn):
        rows = _rows(conn, t, account_id)
        if t == "user_state":   # Geheimnisse (Kalender-Adresse, Push-Thema) nicht in die Datei
            rows = [r for r in rows if not str(r.get("key", "")).startswith(("ical_token:", "push_topic"))]
        if t == "push_subscriptions":   # Schlüssel der Geräte nicht in die Datei, nur Gerät und Datum
            rows = [{k: r[k] for k in ("created", "user_agent")} for r in rows]
        if rows:
            out["tabellen"][t] = rows
    return out


def export_zip(conn, account_id: str | None) -> bytes:
    data = export(conn, account_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("daten.json", json.dumps(data, ensure_ascii=False, indent=2, default=str))
        for t, rows in data["tabellen"].items():
            s = io.StringIO()
            w = csv.DictWriter(s, fieldnames=list(rows[0].keys()), delimiter=";", extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
            z.writestr(f"{t}.csv", "﻿" + s.getvalue())   # BOM: Excel erkennt Umlaute
    return buf.getvalue()


def request_delete(conn, account_id: str) -> None:
    """Löschantrag: sofort gesperrt, alle Sitzungen beendet. Endgültig nach PURGE_DAYS (purge)."""
    with conn:
        conn.execute("UPDATE users SET deleted=? WHERE id=? AND deleted IS NULL",
                     (konten._iso(konten._now()), account_id))
    konten.end_all_sessions(conn, account_id)


def purge(conn, now=None) -> list[str]:
    """Konten, deren Löschantrag älter als PURGE_DAYS ist, mit allen Zeilen endgültig löschen. Nur auf dem Server:
    Auf dem Mac gibt es keine Konten mit eigenen Zeilen (alles gehört 'local')."""
    if not pg.is_pg(conn):
        return []
    konten.ensure(conn)
    kundenstand.ensure(conn)
    limit = konten._iso((now or konten._now()) - timedelta(days=PURGE_DAYS))
    gone = []
    for (uid, email) in conn.execute("SELECT id, email FROM users WHERE deleted IS NOT NULL AND deleted<?",
                                     (limit,)).fetchall():
        with mandanten.as_customer(conn, uid):
            with conn:
                for t in mandanten.user_tables(conn):   # ausdrücklich nach Kunde, nicht nur über die Zeilen-Sperre
                    conn.execute(f'DELETE FROM "{t}" WHERE user_id=?', (uid,))
        with conn:
            for t, col in (("sessions", "account_id"), ("passkeys", "account_id"), ("auth_challenges", "account_id"),
                           ("ical_links", "owner")):
                conn.execute(f"DELETE FROM {t} WHERE {col}=?", (uid,))
            conn.execute("DELETE FROM login_links WHERE email=?", (email,))
            conn.execute("DELETE FROM users WHERE id=?", (uid,))
        gone.append(uid)
    return gone
