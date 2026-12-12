"""Server-Betrieb (Mehrbenutzer-Umbau, Phase G): Datenbank einrichten, Rollen prüfen, Worker starten.

Zwei Datenbank-Rollen:
- Besitzer (z. B. `find_stocks_owner`): legt Tabellen an, schaltet die Zeilen-Sperre ein. Nur für
  `find-stocks server migrate` beim Ausliefern.
- App (z. B. `find_stocks_app`): `web` und `worker`. Kein Superuser, kein BYPASSRLS, sonst griffe die
  Zeilen-Sperre nicht. Die Container setzen FIND_STOCKS_DB_MIGRATE=0, damit sie nichts am Schema ändern.
"""
from __future__ import annotations

import re
import threading

from . import db, mandanten, pg

_ROLE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


class UnsichereRolle(RuntimeError):
    """Die App verbindet sich als Rolle, die die Zeilen-Sperre umgeht."""


def check_app_role(conn) -> None:
    """Abbrechen, wenn die Verbindung als Superuser oder mit BYPASSRLS läuft (nur Postgres)."""
    if not pg.is_pg(conn):
        return
    row = conn.execute("SELECT rolsuper, rolbypassrls, rolname FROM pg_roles WHERE rolname = current_user").fetchone()
    if row and (row[0] or row[1]):
        raise UnsichereRolle(f"Rolle {row[2]} umgeht die Zeilen-Sperre (Superuser oder BYPASSRLS). "
                             "web und worker brauchen die App-Rolle.")


def migrate(conn, app_role: str) -> list[str]:
    """Als Besitzer: alle Tabellen anlegen, Kunden-Tabellen schützen, der App-Rolle die nötigen Rechte geben.
    Gibt die geschützten Kunden-Tabellen zurück. Mehrfach aufrufbar."""
    if not pg.is_pg(conn):
        raise RuntimeError("Nur mit Postgres (FIND_STOCKS_DATABASE_URL).")
    if not _ROLE.match(app_role):
        raise ValueError(f"Ungültiger Rollenname: {app_role}")
    from . import konten, kundenstand, regeln
    konten.ensure(conn)
    kundenstand.ensure(conn)
    regeln.ensure(conn)
    protected = mandanten.apply(conn)
    schema = conn.execute("SELECT current_schema()").fetchone()[0]
    for stmt in (f'GRANT USAGE ON SCHEMA "{schema}" TO {app_role}',
                 f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "{schema}" TO {app_role}',
                 f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA "{schema}" TO {app_role}',
                 f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{schema}" GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {app_role}',
                 f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{schema}" GRANT USAGE, SELECT ON SEQUENCES TO {app_role}'):
        conn.execute(stmt)
    conn.commit()
    return protected


def worker(stop: threading.Event | None = None, log=print) -> None:
    """Hintergrund-Läufe ohne Web-Oberfläche: Tageslauf, Live-News, Stop-Wächter (je Kunde, Phase F)."""
    from .web import server
    conn = db.connect()
    try:
        check_app_role(conn)
    finally:
        conn.close()
    stop = stop or threading.Event()
    threads = [threading.Thread(target=f, args=(stop,), daemon=True, name=f.__name__)
               for f in (server.scheduler, server.news_loop, server.stop_watch)]
    for t in threads:
        t.start()
    log("find-stocks worker läuft: Tageslauf, News, Stop-Wächter (Strg+C beendet)")
    try:
        while not stop.wait(3600):
            pass
    except KeyboardInterrupt:
        stop.set()
