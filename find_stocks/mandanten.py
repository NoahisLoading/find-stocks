"""Daten je Kunde trennen (Mehrbenutzer-Umbau, Phase E; docs/mehrbenutzer-umbau.md).

Nur für Postgres. Noahs Mac (SQLite) bleibt Ein-Personen-Betrieb und ändert sich nicht.

Idee: Der App-Code bleibt, wie er ist (`WHERE profile=?`). Die Trennung macht die Datenbank:
- Jede kundenbezogene Tabelle (alle mit Spalte `profile`, dazu `profiles`) bekommt `user_id TEXT NOT NULL`.
  Standardwert ist die Kunden-Nummer der Sitzung (`app.user_id`). Ohne gesetzte Nummer schlägt
  jedes Einfügen fehl, statt Daten ohne Besitzer anzulegen.
- Der Primärschlüssel bekommt `user_id` vorn (zwei Kunden dürfen beide ein Profil „Haupt“ haben). Tabellen mit
  eigener `id` behalten ihren Schlüssel.
- Row-Level-Security (ENABLE + FORCE): Jede Abfrage sieht nur Zeilen mit `user_id = app.user_id`, auch für den
  Besitzer der Tabellen. Ohne gesetzte Nummer sieht eine Sitzung nichts.
- Die Verbindungs-Hülle (pg.py) ergänzt `user_id` in `ON CONFLICT (…)`, wo Code den alten Schlüssel nennt.

Die Kunden-Nummer setzt die Web-App je Anfrage (`pg.PgConnection.set_user`); der Nachtlauf läuft je Kunde
mit dessen Nummer (Phase F).
"""
from __future__ import annotations

USER_SETTING = "app.user_id"
POLICY = "eigene_zeilen"

# Tabellen, die nicht an der Spalte `profile` zu erkennen sind, aber Kunden gehören. corp_actions (Splits und
# Dividenden je Position) hängt über position_id an positions; ihr Bestand bekommt beim Nachrüsten den Kunden der
# Position (BACKFILL), nicht 'local'.
EXTRA_USER_TABLES = ("profiles", "user_state", "push_subscriptions", "push_outbox", "corp_actions")
# Tabelle -> (eigene Spalte, Eltern-Tabelle, Spalte dort): Kunde des Bestands aus der Eltern-Zeile
BACKFILL = {"corp_actions": ("position_id", "positions", "id")}


def ensure_all_schemas(conn) -> None:
    """Alle Tabellen anlegen, die Module sonst erst bei der ersten Nutzung anlegen. Danach kennt apply() jede
    kundenbezogene Tabelle (später angelegte bekämen sonst keine Trennung)."""
    from . import autopilot, corporate, dividends, sectors, trimport
    from .billing import speicher
    from .web import extras, kernplan, newsfeed, server, stock

    conn.executescript(server.ALERTS_SCHEMA)
    # regeln.ensure fehlt absichtlich: es füllt beim ersten Anlegen bestehende Profile mit der Vorlage und
    # schützt seine Tabelle selbst über protect().
    for ensure in (corporate.ensure_schema, dividends.ensure_schema, sectors.ensure_table,
                   autopilot.ensure, kernplan.ensure_schema, newsfeed.ensure_schema, trimport.ensure_schema,
                   stock.ensure_schema, speicher.ensure_schema, extras.ensure_schema):
        ensure(conn)
    from . import ertragsdaten, kandidatenpruefung, konten, kundenstand, vermoegen, wochenbericht
    ertragsdaten.ensure_schema(conn)
    kandidatenpruefung.ensure_schema(conn)
    vermoegen.ensure_schema(conn)
    conn.executescript(wochenbericht.SCHEMA)
    kundenstand.ensure(conn)
    from . import webpush
    webpush.ensure(conn)
    konten.ensure(conn)   # Konten/Sitzungen: ohne Spalte profile, also nicht kundengetrennt (vor dem Login gelesen)


def user_tables(conn) -> list[str]:
    from . import sql
    out = []
    for t in sql.tables(conn):
        cols = sql.table_columns(conn, t, include_user=True)
        if t in EXTRA_USER_TABLES or "profile" in cols:
            out.append(t)
    return sorted(out)


def apply(conn) -> list[str]:
    """Trennung einrichten oder nachziehen (mehrfach aufrufbar). Liefert die getrennten Tabellen."""
    from . import pg
    if not pg.is_pg(conn):
        return []
    ensure_all_schemas(conn)
    # Tabellen mit Eltern-Bezug (BACKFILL) zuletzt: ihr Bestand liest den Kunden aus der schon getrennten Eltern-Tabelle
    done = [t for t in sorted(user_tables(conn), key=lambda t: t in BACKFILL) if protect(conn, t)]
    # Einmalige Daten-Umstellungen über alle Kunden (der Besitzer sieht dafür kurz alle Zeilen)
    from . import rules
    with owner_view(conn, ("positions", "trades")):
        rules.migrate_instruments(conn)
    return done


import contextlib  # noqa: E402


@contextlib.contextmanager
def owner_view(conn, tables):
    """Für Umstellungen: Row-Level-Security der Tabellen für den Besitzer kurz aufheben (NO FORCE), in einer
    Transaktion. Danach (oder bei Fehler durch Zurückrollen) gilt FORCE wieder. Nur Postgres, nur als Besitzer."""
    from . import db, pg
    if not pg.is_pg(conn):
        yield
        return
    with db.transaction(conn):
        forced = [t for t in tables if (r := conn.execute(
            "SELECT relforcerowsecurity FROM pg_class WHERE oid = to_regclass(?)", (t,)).fetchone()) and r[0]]
        for t in forced:
            conn.execute(f'ALTER TABLE "{t}" NO FORCE ROW LEVEL SECURITY')
        yield
        for t in forced:
            conn.execute(f'ALTER TABLE "{t}" FORCE ROW LEVEL SECURITY')


def protect(conn, t: str) -> bool:
    """Eine Kunden-Tabelle trennen (Postgres; auf SQLite ohne Wirkung). Mehrfach aufrufbar."""
    from . import pg, sql
    if not pg.is_pg(conn):
        return False
    # Leer oder nicht gesetzt = niemand: Standardwert NULL (Einfügen scheitert an NOT NULL), Sperre sieht nichts
    me = f"NULLIF(current_setting('{USER_SETTING}', true), '')"
    cols = sql.table_columns(conn, t, include_user=True)
    if "user_id" not in cols:
        conn.execute(f'ALTER TABLE "{t}" ADD COLUMN user_id TEXT')
        own, parent, pcol = BACKFILL.get(t, (None, None, None))
        if parent and "user_id" in sql.table_columns(conn, parent, include_user=True):
            # Bestand: Kunde der Eltern-Zeile (z. B. Position einer Kapitalmaßnahme)
            with owner_view(conn, (parent,)):
                conn.execute(f'UPDATE "{t}" SET user_id = (SELECT p.user_id FROM "{parent}" p '
                             f'WHERE p."{pcol}" = "{t}"."{own}") WHERE user_id IS NULL')
        conn.execute(f"UPDATE \"{t}\" SET user_id = 'local' WHERE user_id IS NULL")   # Bestand: Noah
    conn.execute(f'ALTER TABLE "{t}" ALTER COLUMN user_id SET DEFAULT {me}')
    conn.execute(f'ALTER TABLE "{t}" ALTER COLUMN user_id SET NOT NULL')
    pk = sql.primary_key(conn, t)
    if pk and "user_id" not in pk and pk != ["id"]:
        name = conn.execute("SELECT conname FROM pg_constraint WHERE conrelid = to_regclass(?) AND contype = 'p'",
                            (t,)).fetchone()[0]
        conn.execute(f'ALTER TABLE "{t}" DROP CONSTRAINT "{name}"')
        conn.execute(f'ALTER TABLE "{t}" ADD PRIMARY KEY (user_id, {", ".join(pk)})')
    conn.execute(f'ALTER TABLE "{t}" ENABLE ROW LEVEL SECURITY')
    conn.execute(f'ALTER TABLE "{t}" FORCE ROW LEVEL SECURITY')
    conn.execute(f'DROP POLICY IF EXISTS {POLICY} ON "{t}"')
    conn.execute(f'CREATE POLICY {POLICY} ON "{t}" USING (user_id = {me}) WITH CHECK (user_id = {me})')
    conn._user_tables = None   # Hülle soll die Liste neu lesen
    return True


# ---------- Hintergrund-Läufe je Kunde (Phase F) ----------

def customers(conn) -> list[str | None]:
    """Für wen Tageslauf, Stop-Wächter und News laufen. Mac/Einzelbenutzer: [None] = wie bisher, ohne Umschalten.
    Server (Mehrbenutzer-Modus mit Postgres): alle Konten, die nicht gelöscht sind."""
    import os

    from . import db, konten
    if os.environ.get("FIND_STOCKS_MODE", "single") == "single" or not db.database_url():
        return [None]
    konten.ensure(conn)
    return [r[0] for r in conn.execute("SELECT id FROM users WHERE deleted IS NULL ORDER BY created, id")]


class as_customer:  # noqa: N801  (wird wie eine Funktion benutzt: with as_customer(conn, kunde): …)
    """Verbindung und neue Verbindungen (db.CURRENT_USER) für die Dauer des Blocks auf einen Kunden stellen."""

    def __init__(self, conn, user: str | None):
        self.conn, self.user, self.token = conn, user, None

    def __enter__(self):
        if self.user is not None:
            from . import db
            self.token = db.CURRENT_USER.set(self.user)
            self.conn.set_user(self.user)
        return self

    def __exit__(self, *exc):
        if self.token is not None:
            from . import db
            db.CURRENT_USER.reset(self.token)
            self.conn.set_user(None)
        return False
