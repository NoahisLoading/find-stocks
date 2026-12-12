"""SQL-Helfer, die auf SQLite und Postgres gleich laufen (Mehrbenutzer-Umbau, Phase B)."""
from __future__ import annotations


# Mehrbenutzer-Umbau (docs/mehrbenutzer-umbau.md, Phase B): Statt INSERT OR REPLACE/IGNORE (nur SQLite) schreiben
# diese Helfer INSERT … ON CONFLICT, das SQLite (ab 3.24) und Postgres gleich verstehen.
# Unterschied zu REPLACE: die Zeile wird geändert statt gelöscht und neu angelegt, die rowid bleibt.

def table_columns(conn, table: str, include_user: bool = False) -> list[str]:
    """Spalten in Tabellen-Reihenfolge. Die Kunden-Spalte user_id (nur auf dem Server, mandanten.py) setzt die
    Datenbank selbst; sie fehlt hier, damit Code mit Werten in Tabellen-Reihenfolge auf Mac und Server gleich läuft."""
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    return cols if include_user else [c for c in cols if c != "user_id"]


def shift_day(day: str, days: int) -> str:
    """Wie SQLites date(day, '+N days'), aber in Python (Postgres kennt date() mit Versatz nicht)."""
    from datetime import date, timedelta
    return (date.fromisoformat(str(day)[:10]) + timedelta(days=days)).isoformat()


def tables(conn) -> list[str]:
    """Alle Tabellen der Datenbank (SQLite: sqlite_master, Postgres: aktuelles Schema)."""
    from . import pg
    if pg.is_pg(conn):
        return [r[0] for r in conn.execute("SELECT table_name FROM information_schema.tables "
                                           "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'")]
    return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]


def primary_key(conn, table: str) -> list[str]:
    rows = [r for r in conn.execute(f"PRAGMA table_info({table})") if r[5]]
    return [r[1] for r in sorted(rows, key=lambda r: r[5])]


def _insert_sql(conn, table: str, columns, conflict: str) -> str:
    cols = list(columns) if columns else table_columns(conn, table)
    return f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) {conflict}", cols


def upsert(conn, table: str, values, columns=None, key=None, many: bool = False):
    """Zeile einfügen oder bei gleichem Schlüssel überschreiben (Ersatz für INSERT OR REPLACE).

    values: Tupel in Reihenfolge von `columns` (ohne columns: alle Spalten der Tabelle); bei many=True eine Liste davon.
    key: Konflikt-Spalten, Standard ist der Primärschlüssel."""
    key = list(key) if key else primary_key(conn, table)
    if not key:
        raise ValueError(f"{table}: kein Primärschlüssel für upsert")
    cols = list(columns) if columns else table_columns(conn, table)
    rest = [c for c in cols if c not in key]
    action = ("DO UPDATE SET " + ", ".join(f"{c}=excluded.{c}" for c in rest)) if rest else "DO NOTHING"
    sql, _ = _insert_sql(conn, table, cols, f"ON CONFLICT ({', '.join(key)}) {action}")
    return conn.executemany(sql, values) if many else conn.execute(sql, values)


def insert_ignore(conn, table: str, values, columns=None, many: bool = False):
    """Einfügen, bestehende Zeile (gleicher Schlüssel oder UNIQUE) unverändert lassen (Ersatz für INSERT OR IGNORE).
    rowcount ist 1 bei neuer Zeile, 0 wenn sie schon da war."""
    sql, _ = _insert_sql(conn, table, columns, "ON CONFLICT DO NOTHING")
    return conn.executemany(sql, values) if many else conn.execute(sql, values)


# ------------------------------------------------------------------ Datenstände
# Scanner und Zwischenspeicher müssen merken, wenn neue Kurse kommen. Früher las man dafür MAX(rowid) der
# Kurstabelle, das nur mit INSERT OR REPLACE steigt und in Postgres nicht existiert. Jetzt zählt data_versions
# einen gemeinsamen Zähler hoch und merkt sich je Name (z. B. "prices:SAP.DE", "fundamentals"), wann er sich
# zuletzt geändert hat.

VERSIONS_SCHEMA = "CREATE TABLE IF NOT EXISTS data_versions (name TEXT PRIMARY KEY, seq INTEGER NOT NULL)"


def bump_versions(conn, names) -> int:
    """Namen als geändert markieren; liefert den neuen Stand."""
    names = list(dict.fromkeys(names))
    if not names:
        return version(conn)
    conn.execute(VERSIONS_SCHEMA)   # auch für Verbindungen, die nicht über db.connect kommen (Tests, Skripte)
    seq = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM data_versions").fetchone()[0] + 1
    upsert(conn, "data_versions", [(n, seq) for n in names], many=True)
    return seq


def version(conn, prefix: str = "") -> int:
    """Höchster Stand aller Namen mit diesem Anfang (0, solange nichts geschrieben wurde)."""
    conn.execute(VERSIONS_SCHEMA)
    return conn.execute("SELECT COALESCE(MAX(seq), 0) FROM data_versions WHERE name LIKE ?",
                        (prefix + "%",)).fetchone()[0]


def changed_since(conn, seq: int, prefix: str = "") -> list[str]:
    """Namen (ohne prefix), die sich nach Stand `seq` geändert haben."""
    return [r[0][len(prefix):] for r in conn.execute(
        "SELECT name FROM data_versions WHERE seq > ? AND name LIKE ?", (seq, prefix + "%"))]
