"""Methodik-Änderung 13. 12. 2026: t-Werte mit Monats-Clustern, fairer ETF-Vergleich, Depot-Zeitfenster,
Ausstiege zur nächsten Eröffnung, Regelwahl ohne Vorausschau, Rang nur über damalige Indexmitglieder."""
import math

import numpy as np
import pandas as pd
import pytest

from find_stocks import backtest, depotsim, fees, research, runde7, tax, vergleich
from find_stocks.backtest import TradeResult

from .conftest import make_prices


def _clustered_trades(n_months=36, per_month=20, seed=1, setup="momentum_trend", horizon="mittel"):
    """Trades mit gemeinsamem Monatsanteil (gleichzeitig laufende Trades hängen am selben Markt)."""
    rng = np.random.default_rng(seed)
    out = []
    months = pd.date_range("2015-01-01", periods=n_months, freq="MS")
    for m in months:
        common = rng.normal(0.3, 4.0)
        for k in range(per_month):
            d = m + pd.Timedelta(days=int(k))
            net = common + rng.normal(0, 6.0)
            out.append(TradeResult(f"T{k}", setup, "long", horizon, d, 20, net + 0.2, net, "Zeitstop", 0.2,
                                   common, 50.0, "us", 0.1, d + pd.Timedelta(days=1), d + pd.Timedelta(days=29),
                                   10.0, horizon))
    return out


# ---------------------------------------------------------------- 1. t mit Monats-Clustern

def test_t_cluster_means_per_month_then_t():
    dates = pd.to_datetime(["2020-01-02", "2020-01-20", "2020-02-03", "2020-03-04", "2020-03-05", "2020-04-01"])
    vals = [1.0, 3.0, 4.0, -1.0, 1.0, 2.0]
    t, n = backtest.t_cluster(vals, dates)
    m = np.array([2.0, 4.0, 0.0, 2.0])
    assert n == 4
    assert t == pytest.approx(m.mean() / (m.std(ddof=1) / math.sqrt(4)))


def test_stats_uses_cluster_t_and_keeps_naive_for_comparison():
    res = _clustered_trades()
    row = backtest.stats(res).iloc[0]
    net = pd.Series([r.net_pct for r in res])
    t_cl, n_m = backtest.t_cluster(net, [r.entry_date for r in res])
    assert row["t_stat"] == pytest.approx(round(t_cl, 2))
    assert row["months"] == n_m == 36
    naive = net.mean() / (net.std(ddof=1) / math.sqrt(len(net)))
    assert row["t_stat_naiv"] == pytest.approx(round(naive, 2))
    assert row["t_stat_naiv"] > row["t_stat"] * 1.5    # gemeinsamer Monatsanteil: naiver t-Wert zu groß


def test_dsr_uses_months_as_effective_n():
    res = _clustered_trades(seed=3)
    row = backtest.stats(res).iloc[0]
    m = backtest.month_means([r.net_pct for r in res], [r.entry_date for r in res])
    sr = m.mean() / m.std(ddof=1)
    exp = backtest.deflated_sharpe(sr, len(m), float(m.skew()), float(m.kurt()) + 3, [sr])
    assert row["dsr"] == pytest.approx(round(exp, 3))


def test_robust_follows_cluster_t():
    # naiv t weit über 3, mit Monats-Clustern darunter -> nicht robust
    res = _clustered_trades(n_months=60, per_month=40, seed=5)
    row = backtest.stats(res).iloc[0].to_dict()
    assert row["t_stat_naiv"] >= 3 > row["t_stat"]
    assert not backtest.robust(row)


def test_research_summary_cluster_t():
    res = _clustered_trades(seed=7)
    s = research._summary(res, 3)
    t_cl, n_m = backtest.t_cluster([r.net_pct for r in res], [r.entry_date for r in res])
    assert s["t_stat"] == pytest.approx(t_cl)
    assert s["months"] == n_m
    assert abs(s["t_stat_naiv"]) > abs(s["t_stat"])
    ev = research.evaluate({"basis": res}, "2016-06-01", 3)
    assert {"t_stat", "t_stat_naiv", "dsr"} <= set(ev.columns)


def test_runde7_t_alpha_is_clustered():
    res = _clustered_trades(seed=11)
    rows = runde7.per_trade("us", res, [("2015-01-01", None)])
    alpha = [r.net_pct - r.bench_pct for r in res]
    t_cl, _ = backtest.t_cluster(alpha, [r.entry_date for r in res])
    assert rows[0]["t_alpha"] == pytest.approx(round(t_cl, 1))
    assert "t_alpha_naiv" in rows[0]
