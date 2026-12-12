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


def test_versions_count_up_per_name():
    c = _conn()
    assert sql.version(c, "prices:") == 0
    s1 = sql.bump_versions(c, ["prices:A", "prices:B"])
    s2 = sql.bump_versions(c, ["fundamentals"])
    assert s2 > s1 and sql.version(c, "prices:") == s1 and sql.version(c) == s2
    sql.bump_versions(c, ["prices:B"])
    assert sql.changed_since(c, s1, "prices:") == ["B"]


def test_price_writes_change_the_stamp_only_when_values_change(conn):
    from find_stocks import data
    from tests.conftest import make_prices

    df = make_prices(5)
    data.store_prices(conn, "A.DE", df)
    v1 = data.prices_version(conn)
    assert v1 > 0
    rows = data._price_rows("A.DE", df)
    data._write_prices(conn, rows, changed_only=True)           # gleiche Werte
    assert data.prices_version(conn) == v1
    changed = [rows[0][:5] + (rows[0][5] * 1.01, rows[0][6])] + rows[1:]
    data._write_prices(conn, changed, changed_only=True)
    v2 = data.prices_version(conn)
    assert v2 > v1 and sql.changed_since(conn, v1, "prices:") == ["A.DE"]
    assert conn.execute("SELECT close FROM prices WHERE ticker='A.DE' ORDER BY date LIMIT 1").fetchone()[0] \
        == changed[0][5]
    data.delete_prices(conn, "A.DE")
    assert data.prices_version(conn) > v2
