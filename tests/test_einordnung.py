import json

from find_stocks import db, einordnung


def _setup(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    from find_stocks import sectors
    sectors.ensure_table(conn)
    rows = []
    for i in range(8):
        tk = f"T{i}"
        conn.execute("INSERT INTO securities (ticker, name, market, currency, sector, indices) VALUES (?,?,?,?,?,?)",
                     (tk, tk, "us", "USD", "Technologie", "sp500"))
        conn.execute("INSERT INTO fundamentals (ticker, sector, forward_pe, price_to_book, roe, market_cap) "
                     "VALUES (?,?,?,?,?,?)", (tk, "Technologie", 10 + 5 * i, 1 + i, 0.30 - 0.03 * i, 1e9))
    conn.commit()
    return conn


def test_rang_im_sektor_und_urteil(tmp_path):
    conn = _setup(tmp_path)
    n = einordnung.tageslauf(conn, log=lambda *_: None)
    assert n == 8
    best = einordnung.payload(conn, "T0")       # billigste, profitabelste Aktie
    worst = einordnung.payload(conn, "T7")
    v0 = next(t for t in best["themen"] if t["code"] == "V")
    v7 = next(t for t in worst["themen"] if t["code"] == "V")
    assert v0["rang"] == 100 and v0["urteil"] == "dafür"
    assert v7["urteil"] == "dagegen"
    assert "Bewertung" in best["dafuer"] and "Qualität" in worst["dagegen"]
    assert best["vergleich"] == "Sektor"
    assert "kein Kaufsignal" in best["hinweis"]
    kgv = next(k for k in v0["kennzahlen"] if k["key"] == "forward_pe")
    assert kgv["wert"] == "10,0" and kgv["sektor"] == "27,5"


def test_ohne_daten_leer(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    assert einordnung.payload(conn, "XYZ")["leer"] is True


def test_format():
    assert einordnung.fmt(0.125, "%") == "+12,5 %"
    assert einordnung.fmt(0.25, "%u") == "25,0 %"
    assert einordnung.fmt(None, "x") == "–"
    json.dumps(einordnung.THEMES)
