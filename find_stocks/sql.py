"""SQL-Helfer, die auf SQLite und Postgres gleich laufen (Mehrbenutzer-Umbau, Phase B)."""
from __future__ import annotations


# Mehrbenutzer-Umbau (docs/mehrbenutzer-umbau.md, Phase B): Statt INSERT OR REPLACE/IGNORE (nur SQLite) schreiben
# diese Helfer INSERT … ON CONFLICT, das SQLite (ab 3.24) und Postgres gleich verstehen.
# Unterschied zu REPLACE: die Zeile wird geändert statt gelöscht und neu angelegt, die rowid bleibt.

def table_columns(conn, table: str) -> list[str]:
    """Spalten in Tabellen-Reihenfolge."""
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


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
