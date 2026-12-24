"""Konkurrenten und Heatmap ordnen nach Marktwert, vergleichen aber Rohwerte in Heimatwährung: 2 Bio. Yen (rund
12 Mrd. €) stehen dann vor 900 Mrd. Dollar. Die Liste der Aktien rechnet schon in Euro um (cap_eur)."""
import pandas as pd
import pytest

from find_stocks import data, sectors, sql
from find_stocks.web import market, server
from tests.conftest import make_prices


@pytest.fixture(autouse=True)
def ohne_speicher(monkeypatch):
    """Renditen anderer Tests mit demselben letzten Kurstag nicht übernehmen (15 Minuten Zwischenspeicher)."""
    monkeypatch.setitem(market._CACHE, "key", None)


def _universum():
    conn = server._conn()
    sectors.ensure_table(conn)
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=300)
    for t, w in (("EURUSD=X", 1.15), ("EURJPY=X", 170.0)):
        data.store_prices(conn, t, pd.DataFrame({"Open": w, "High": w, "Low": w, "Close": w, "Volume": 0.0}, index=idx))
    firmen = [("SAP.DE", "de", "EUR", 250e9), ("GROSS", "us", "USD", 900e9)]
    firmen += [(f"{i}.T", "jp", "JPY", 2e12) for i in range(1001, 1009)]
    for n, (t, m, c, cap) in enumerate(firmen):
        conn.execute("INSERT INTO securities (ticker, name, market, currency, sector, indices) VALUES (?,?,?,?,'Tech','x')",
                     (t, f"Firma {t}", m, c))
        data.store_prices(conn, t, make_prices(300, seed=n))
        sql.upsert(conn, "fundamentals", (t, "2026-12-20", "Technology", "Software", cap),
                   ["ticker", "updated", "sector", "industry", "market_cap"])
    conn.commit()
    return conn


def test_konkurrenten_nach_marktwert_in_einer_waehrung(home):
    conn = _universum()
    reihe = [r["ticker"] for r in market.peers_payload(conn, "SAP.DE")["rows"]]
    conn.close()
    assert reihe[0] == "SAP.DE" and reihe[1] == "GROSS", reihe


def test_heatmap_flaeche_nach_marktwert_in_einer_waehrung(home):
    conn = _universum()
    w = {i["ticker"]: i["w"] for g in market.heatmap_payload(conn, None)["groups"] for i in g["items"]}
    conn.close()
    assert w["GROSS"] > w["1001.T"]
