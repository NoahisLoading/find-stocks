"""Szenario aus der Kursgeschichte: Zeiträume, Stop mit Kurslücke, Kosten, Steuer, ETF-Vergleich."""
import numpy as np
import pandas as pd
import pytest

from find_stocks import data, portfolio
from find_stocks.web import server, szenario
from tests.conftest import make_prices


def _frame(close, low=None, open_=None):
    idx = pd.bdate_range(end="2026-12-11", periods=len(close))
    c = pd.Series(close, index=idx, dtype=float)
    return pd.DataFrame({"Open": c if open_ is None else pd.Series(open_, index=idx, dtype=float),
                         "High": c, "Low": c if low is None else pd.Series(low, index=idx, dtype=float),
                         "Close": c, "Volume": 1.0})


def test_window_returns_plain_and_stop_with_gap():
    df = _frame([100, 100, 100, 100])
    r, hit = szenario.window_returns(df, 2)
    assert np.allclose(r, [0, 0]) and not hit.any()
    # Tag 2: Tief 85 unter Stop 90 -> raus bei 90; Tag 3 öffnet mit Lücke bei 80 -> raus bei 80
    df = _frame([100, 100, 95, 100, 100], low=[100, 100, 85, 100, 100], open_=[100, 100, 100, 100, 100])
    r, hit = szenario.window_returns(df, 2, stop_pct=10)
    assert r[0] == pytest.approx(-0.10) and hit[0]
    df = _frame([100, 100, 85, 100], low=[100, 100, 78, 100], open_=[100, 100, 80, 100])
    r, hit = szenario.window_returns(df, 1, stop_pct=10)
    assert r[1] == pytest.approx(-0.20) and hit[1]


def test_payload_costs_tax_and_etf(home):
    conn = server._conn()
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency, sector, indices) "
                 "VALUES ('AAA','AAA','de','EUR','Tech','dax')")
    data.store_prices(conn, "AAA", make_prices(1500, drift=0.0004, seed=2))
    r = szenario.payload(conn, "P", "AAA", months=3, amount=1000, stop_pct=8)
    assert r["shares"] > 0 and r["windows"] == 1500 - 63 and r["independent"] >= 20
    assert r["bad"]["pct"] <= r["mid"]["pct"] <= r["good"]["pct"]
    assert r["bad"]["pct"] >= -8.0 - 6   # Stop begrenzt, außer bei Lücken
    for c in ("bad", "mid", "good"):
        x = r[c]
        assert x["costs"] >= 2.0          # TR: 1 € je Kauf und Verkauf + Spread
        assert x["net"] == pytest.approx(x["gross"] - x["costs"] - x["tax"], abs=0.02)
    assert r["good"]["tax"] == 0 or r["good"]["net"] < r["good"]["gross"]   # Freibetrag 1000 € zuerst
    assert r["etf"] is None               # kein ETF geladen
    with pytest.raises(ValueError):
        szenario.payload(conn, "P", "AAA", stop_pct=90)
    short = szenario.payload(conn, "P", "AAA", months=12, shares=0)
    assert short["leer"]


def test_payload_compares_with_world_etf(home):
    from find_stocks import vergleich
    conn = server._conn()
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency, sector, indices) "
                 "VALUES ('AAA','AAA','de','EUR','Tech','dax')")
    data.store_prices(conn, "AAA", make_prices(800, drift=0.002, vol=0.001, seed=1))
    etf = vergleich.settings()["etf"]
    data.store_prices(conn, etf, make_prices(800, drift=0.0, vol=0.001, seed=5))
    data.store_prices(conn, data.FX_TICKER, make_prices(800, vol=0.0, start=1.1))
    r = szenario.payload(conn, "P", "AAA", months=1, shares=3)
    assert r["etf"] and r["etf"]["windows"] == 800 - 21
    assert r["etf"]["beat_share"] > 90   # Aktie steigt stetig, ETF nicht
