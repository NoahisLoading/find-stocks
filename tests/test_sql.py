"""SQL-Helfer für SQLite und Postgres (Mehrbenutzer-Umbau, Phase B)."""
import sqlite3

from find_stocks import sql


def _conn():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE kv (a TEXT, b TEXT, v TEXT, n INTEGER DEFAULT 7, PRIMARY KEY (b, a))")
    c.execute("CREATE TABLE u (x TEXT, y TEXT, UNIQUE (x, y))")
    return c


def test_columns_and_key_in_order():
    c = _conn()
    assert sql.table_columns(c, "kv") == ["a", "b", "v", "n"]
    assert sql.primary_key(c, "kv") == ["b", "a"]


def test_upsert_overwrites_same_key_and_keeps_rowid():
    c = _conn()
    sql.upsert(c, "kv", ("1", "2", "alt", 1))
    rid = c.execute("SELECT rowid FROM kv").fetchone()[0]
    sql.upsert(c, "kv", ("1", "2", "neu", 2))
    assert c.execute("SELECT v, n, rowid FROM kv").fetchall() == [("neu", 2, rid)]


def test_upsert_with_columns_leaves_other_columns():
    c = _conn()
    sql.upsert(c, "kv", ("1", "2", "alt"), ("a", "b", "v"))
    sql.upsert(c, "kv", [("1", "2", "neu"), ("3", "4", "x")], ("a", "b", "v"), many=True)
    assert c.execute("SELECT a, v, n FROM kv ORDER BY a").fetchall() == [("1", "neu", 7), ("3", "x", 7)]


def test_insert_ignore_counts_new_rows_only():
    c = _conn()
    assert sql.insert_ignore(c, "u", ("a", "b")).rowcount == 1
    assert sql.insert_ignore(c, "u", ("a", "b")).rowcount == 0
    sql.insert_ignore(c, "u", [("a", "b"), ("a", "c")], many=True)
    assert c.execute("SELECT COUNT(*) FROM u").fetchone()[0] == 2
