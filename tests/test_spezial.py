import pandas as pd

from find_stocks import spezial
from find_stocks.backtest import TradeResult


def _t(tk, year, month, net, market="us"):
    return TradeResult(tk, "momentum_trend", "long", "mittel", pd.Timestamp(year, month, 15), 60, net + 1, net, "x",
                       1.0, 0.0, 50.0, market)


def _results():
    # Sektor A: Regel "band70" in allen Jahren besser; Sektor B: Standardregel verliert immer
    res = {"basis": [], "band70": []}
    for y in range(2008, 2016):
        for m in range(1, 13):
            res["basis"].append(_t("A1", y, m, 1.0))
            res["band70"].append(_t("A1", y, m, 2.0))
            res["basis"].append(_t("B1", y, m, -1.0))
            res["band70"].append(_t("B1", y, m, -1.5))
    return res


def test_walk_forward_picks_from_past_only():
    res = _results()
    sectors = {"A1": "Tech", "B1": "Energie"}
    picked, ch = spezial.walk_forward(res, sectors, "sektor_regel", first_test_year=2011)
    assert set(ch["year"]) == set(range(2011, 2016))
    a = ch[ch["group"] == "us|Tech"]["choice"].unique().tolist()
    b = ch[ch["group"] == "us|Energie"]["choice"].unique().tolist()
    assert a == ["band70"] and b == ["basis"]
    assert all(pd.Timestamp(r.entry_date).year >= 2011 for r in picked)


def test_sperre_blocks_losing_sector_and_compare():
    res = _results()
    sectors = {"A1": "Tech", "B1": "Energie"}
    picked, ch = spezial.walk_forward(res, sectors, "sektor_sperre", first_test_year=2011)
    assert {r.ticker for r in picked} == {"A1"}
    c = spezial.compare(res["basis"], picked, 2011)
    assert c["avg_net_pct"] == 1.0 and c["diff_vs_basis_pct"] > 0
    assert spezial.stability(ch) == 1.0


def test_not_enough_training_keeps_basis():
    res = {"basis": [_t("A1", 2010, 1, 1.0), _t("A1", 2012, 1, 1.0)],
           "band70": [_t("A1", 2010, 1, 5.0), _t("A1", 2012, 1, 0.0)]}
    picked, ch = spezial.walk_forward(res, {"A1": "Tech"}, "aktie_regel", first_test_year=2012)
    assert ch["choice"].tolist() == ["basis"]
