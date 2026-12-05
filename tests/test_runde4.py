import numpy as np
import pandas as pd

from find_stocks import research, runde4
from find_stocks.backtest import TradeResult


def _t(tk, day, net, exit_day=None, px=100.0):
    d = pd.Timestamp(day)
    return TradeResult(tk, "momentum_trend", "long", "mittel", d, 60, net + 1, net, "x", 1.0, 0.0, 50.0, "us", 0.1,
                       d + pd.Timedelta(days=1), pd.Timestamp(exit_day) if exit_day else d + pd.Timedelta(days=90),
                       px, "mittel")


def test_cut_ends_trade_at_period_end():
    idx = pd.bdate_range("2018-11-01", "2019-03-01")
    closes = {"A": pd.Series(np.linspace(100, 130, len(idx)), index=idx)}
    r = _t("A", "2018-11-15", 5.0, exit_day="2019-02-20")
    c = runde4._cut(r, pd.Timestamp("2019-01-01"), closes)
    assert c.exit_day < pd.Timestamp("2019-01-01")
    assert c.gross_pct == (closes["A"][closes["A"].index < "2019-01-01"].iloc[-1] / 100 - 1) * 100
    assert r.exit_day == pd.Timestamp("2019-02-20")          # Original unverändert
    early = _t("A", "2018-11-15", 5.0, exit_day="2018-12-01")
    assert runde4._cut(early, pd.Timestamp("2019-01-01"), closes) is early


def test_judge_needs_all_criteria():
    rows = []
    for z, etf in (("2012–2026", 10.0), ("2012–2018", 10.0), ("2019–2026", 10.0)):
        rows.append({"zeitraum": z, "variante": "basis", "median": 9.0, "etf": etf, "schlaegt_etf_pct": 40})
        rows.append({"zeitraum": z, "variante": "gut", "median": 12.0, "etf": etf, "schlaegt_etf_pct": 70})
        rows.append({"zeitraum": z, "variante": "halb", "median": 12.0 if z != "2019–2026" else 9.5, "etf": etf,
                     "schlaegt_etf_pct": 70})
    j = runde4.judge(pd.DataFrame(rows), "2012–2026", ["2012–2018", "2019–2026"]).set_index("variante")
    assert j.loc["gut", "bestanden"] and not j.loc["halb", "bestanden"]


def test_market_flags_breadth_and_abs_momentum():
    idx = pd.bdate_range("2015-01-01", periods=400)
    up = pd.Series(np.linspace(100, 200, 400), index=idx)
    feats = {f"S{i}": pd.DataFrame({"close": up, "ma200": up.rolling(200).mean()}) for i in range(25)}
    mf = pd.DataFrame({"ma200": True, "ruhig": True, "close": up}, index=idx)
    prep = research.Prepared(data={}, feats=feats, markets={k: "us" for k in feats}, panel=type("P", (), {
        "z": {"lowvol": pd.DataFrame()}})(), extra_z={}, market={"us": mf})
    runde4.add_market_flags(prep)
    assert prep.market["us"]["breite"].iloc[-1] and prep.market["us"]["abs12"].iloc[-1]
    assert "lowvol" in prep.extra_z
