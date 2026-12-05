import numpy as np
import pandas as pd

from find_stocks import data
from find_stocks import etf_rotation as er
from tests.conftest import make_prices


def _feat(n=600, strong=("A", "B", "C"), weak=("D", "E", "F")):
    idx = pd.bdate_range("2015-01-01", periods=n)
    prices = {tk: pd.Series(np.linspace(100, 300, n), index=idx) for tk in strong}
    prices.update({tk: pd.Series(np.linspace(100, 110, n), index=idx) for tk in weak})
    return er.features(prices)


def test_v2_buys_three_strongest_and_keeps_inside_top5():
    f = _feat()
    d = f.close.index[-1]
    out, inn = er.targets("V2_top3_12m", f, d, [])
    assert out == [] and sorted(inn) == ["A", "B", "C"]
    out, inn = er.targets("V2_top3_12m", f, d, ["D"])          # D ist Platz 4 bis 6: im Top 5 bleibt er
    mom = f.mom12.loc[d].sort_values(ascending=False)
    assert ("D" in out) == ("D" not in list(mom.index[:5]))


def test_v2_goes_to_cash_when_momentum_negative():
    idx = pd.bdate_range("2015-01-01", periods=600)
    f = er.features({tk: pd.Series(np.linspace(200, 100, 600), index=idx) for tk in "ABCDEF"})
    out, inn = er.targets("V2_top3_12m", f, idx[-1], ["A"])
    assert out == ["A"] and inn == []


def test_simulate_costs_and_tax_reduce_result():
    f = _feat(900)
    a, b = f.close.index[300], f.close.index[-1]
    real = er.simulate("V2_top3_12m", f, a, b, cfg=er.Rahmen(capital=5000), spreads={tk: 0.15 for tk in f.close.columns})
    ideal = er.simulate("V2_top3_12m", f, a, b, cfg=er.Rahmen(capital=5000, with_tax=False, with_costs=False))
    assert ideal["final"] > real["final"] > 5000
    assert real["tax"] > 0 and real["orders"] >= 6


def test_despike_removes_single_day_glitch_only():
    idx = pd.bdate_range("2020-01-01", periods=6)
    s = pd.Series([1.27, 1.28, 1.49, 1.29, 1.30, 1.31], index=idx)
    assert len(er.despike(s, 0.05)) == 5
    real_jump = pd.Series([100, 101, 120, 121, 122, 123], index=idx, dtype=float)
    assert len(er.despike(real_jump)) == 6


def test_payload_from_db(conn):
    for i, tk in enumerate(er.tickers()):
        data.store_prices(conn, tk, make_prices(n=400, drift=0.0005 * (i - 4), seed=i))
    data.store_prices(conn, data.FX_TICKER, make_prices(n=400, vol=0.0001, start=1.1, seed=99))
    p = er.payload(conn)
    assert p["available"] and len(p["ranking"]) == len(er.tickers())
    assert len(p["held"]) <= 3 and all(r["im_modell"] == (r["ticker"] in p["held"]) for r in p["ranking"])
    assert next(r for r in p["ranking"] if r["ticker"] == "XLK")["ucits"]["isin"] == "IE00BWBXM948"


def test_payload_without_prices(conn):
    p = er.payload(conn)
    assert p["available"] is False and "XLK" in p["missing"]
