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


# ---------------------------------------------------------------- 2. ETF-Vergleich mit Freibetrag

def _etf_line(start, end, mu=0.10):
    idx = pd.bdate_range(start, end)
    return pd.Series(100 * np.exp(np.linspace(0, np.log(1 + mu) * len(idx) / 261, len(idx))), index=idx)


def test_etf_harvest_allowance_lowers_tax(home):
    px = _etf_line("2012-01-02", "2026-11-30")
    plain = vergleich.etf_buy_hold(px, 10_000, px.index[0], px.index[-1], 1000.0, 0.0, True, True)
    harv = vergleich.etf_buy_hold(px, 10_000, px.index[0], px.index[-1], 1000.0, 0.0, True, True,
                                  harvest_allowance=True)
    assert harv["tax_paid"] < plain["tax_paid"] - 1000
    assert harv["final_after_tax"] > plain["final_after_tax"] + 1000
    assert 0 < harv["harvest_costs"] < 400       # 2 Orders und Spread je Jahr
    nofee = vergleich.etf_buy_hold(px, 10_000, px.index[0], px.index[-1], 1000.0, 0.0, True, False,
                                   harvest_allowance=True)
    assert nofee["harvest_costs"] == pytest.approx(0, abs=1e-6)


def test_etf_first_year_vorabpauschale_twelfth_and_january_price(home):
    px = _etf_line("2022-01-03", "2024-06-28", mu=0.20)
    buy = pd.Timestamp("2023-07-03")
    r = vergleich.etf_buy_hold(px, 10_000, buy, px.index[-1], 0.0, 0.0, True, False)
    units = 10_000 / px[buy]
    p_jan = px[px.index < "2023-01-01"].iloc[-1]
    p_dec = px[px.index.year == 2023].iloc[-1]
    per_unit = min(p_jan * vergleich.basiszins(2023) / 100 * 0.7, p_dec - p_jan)
    assert r["vap"][2023] == pytest.approx(units * per_unit * 6 / 12)   # Kauf im Juli: 6 volle Monate vorher


def test_etf_monthly_net_is_after_tax(home):
    px = _etf_line("2015-01-02", "2019-12-31", mu=0.15)
    r = vergleich.etf_buy_hold(px, 10_000, px.index[0], px.index[-1], 1000.0, 0.0, True, True)
    assert (r["monthly_net"] <= r["monthly"] + 1e-6).all()
    assert r["monthly_net"].iloc[-1] == pytest.approx(r["final_after_tax"])


# ---------------------------------------------------------------- 3. Depot-Zeitfenster, Platzgröße, Sharpe

def _px_burst():
    idx = pd.bdate_range("2019-01-01", "2021-12-31")
    g = np.where(np.arange(len(idx)) < 60, 0.30 / 60, 0.05 / 252)   # erste 60 Tage +30 %, danach ruhig
    return idx, pd.Series(100 * np.exp(np.cumsum(g)), index=idx)


def _chain_trades(idx, px, first):
    out, i = [], first
    while i + 21 < len(idx):
        out.append(TradeResult("X.DE", "s", "long", "mittel", idx[i - 1], 21, (px.iat[i + 21] / px.iat[i] - 1) * 100,
                               0, "z", 0, 0, 1.0, "de", 0.0, idx[i], idx[i + 21], float(px.iat[i]), "mittel"))
        i += 21
    return out


def test_depot_window_is_period_not_first_trade(home):
    idx, px = _px_burst()
    fm = fees.model("tr", "bestpreis")
    cfg = depotsim.DepotConfig(capital=10_000, slots=1, with_tax=False, with_costs=False, whole_shares=False,
                               start="2019-01-01", end=idx[-1])
    late = depotsim.simulate(_chain_trades(idx, px, 61), {"X.DE": px}, pd.Series(dtype=float), fm, cfg, etf=px)
    early = depotsim.simulate(_chain_trades(idx, px, 1), {"X.DE": px}, pd.Series(dtype=float), fm, cfg, etf=px)
    assert late["start"] == early["start"] == "2019-01-01"
    assert late["etf_cagr_after_tax"] == pytest.approx(early["etf_cagr_after_tax"])
    assert late["cagr_after_tax"] < late["etf_cagr_after_tax"] - 5   # Sperre verpasst den Anstieg


def test_depot_slot_size_uses_market_value(home):
    idx = pd.bdate_range("2021-01-04", periods=80)
    a_px = pd.Series(np.linspace(10, 20, 80), index=idx)
    b_px = pd.Series(10.0, index=idx)
    ta = TradeResult("A", "s", "long", "mittel", idx[0], 70, 90.0, 0, "z", 0, 0, 2.0, "de", 0.0, idx[1], idx[71],
                     float(a_px.iat[1]), "mittel")
    tb = TradeResult("B", "s", "long", "mittel", idx[39], 30, 50.0, 0, "z", 0, 0, 1.0, "de", 0.0, idx[40], idx[70],
                     10.0, "mittel")
    fm = fees.model("tr", "bestpreis")
    cfg = depotsim.DepotConfig(capital=3000, slots=3, with_tax=False, with_costs=False, whole_shares=False)
    out = depotsim.simulate([ta, tb], {"A": a_px, "B": b_px}, pd.Series(dtype=float), fm, cfg)
    sh_a = 1000 / a_px.iat[1]
    equity = 2000 + sh_a * a_px.asof(idx[40] - pd.Timedelta(days=1))
    alloc_b = min(2000, equity / 3)
    final = 3000 - 1000 - alloc_b + sh_a * a_px.iat[1] * 1.9 + alloc_b * 1.5
    assert out["final_after_tax"] == pytest.approx(final)


def test_depot_etf_sharpe_same_basis(home):
    """Aktie = ETF, ohne Kosten: Depot (verkauft jedes Quartal) und ETF werden beide nach Steuer bewertet."""
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2012-01-02", "2020-12-31")
    px = pd.Series(100 * np.exp(np.cumsum(rng.normal(0.10 / 252, 0.16 / np.sqrt(252), len(idx)))), index=idx)
    trades, i = [], 1
    while i + 64 < len(idx):
        trades.append(TradeResult("X.DE", "s", "long", "mittel", idx[i - 1], 63, (px.iat[i + 63] / px.iat[i] - 1) * 100,
                                  0, "z", 0, 0, 1.0, "de", 0.0, idx[i], idx[i + 63], float(px.iat[i]), "mittel"))
        i += 63
    fm = fees.model("tr", "bestpreis")
    cfg = depotsim.DepotConfig(capital=100_000, slots=1, with_tax=False, with_costs=False, whole_shares=False,
                               start=idx[0], end=trades[-1].exit_day)
    out = depotsim.simulate(trades, {"X.DE": px}, pd.Series(dtype=float), fm, cfg, etf=px)
    assert out["sharpe"] == pytest.approx(out["etf_sharpe"], abs=0.02)
    assert out["etf_harvest"] is True
    taxed = depotsim.simulate(trades, {"X.DE": px}, pd.Series(dtype=float), fm,
                              depotsim.DepotConfig(**{**cfg.__dict__, "with_tax": True}), etf=px)
    e = vergleich.etf_buy_hold(px, 100_000, idx[0], trades[-1].exit_day, 1000.0, 0.0, True, False,
                               harvest_allowance=True)
    assert taxed["etf_sharpe"] == pytest.approx(depotsim._sharpe(e["monthly_net"]))
    assert taxed["yearly"][0]["etf_value"] == pytest.approx(e["years_net"][2012])


# ---------------------------------------------------------------- 5. Regelwahl walk-forward

def _wf_trades():
    rng = np.random.default_rng(4)
    out = []
    for y in range(2014, 2019):
        for k in range(60):
            d = pd.Timestamp(y, 1, 5) + pd.Timedelta(days=k * 5)
            for hz, mu in (("kurz", 4.0), ("mittel", -0.5)):
                net = mu + rng.normal(0, 2.0)
                out.append(TradeResult(f"T{k % 7}", "s", "long", hz, d, 10, net, net, "z", 0, 0, 1.0, "de", 0.1,
                                       d + pd.Timedelta(days=1), d + pd.Timedelta(days=15), 10.0, "mittel"))
    return out


def test_pick_trades_walk_forward_uses_only_past_stats():
    res = _wf_trades()
    full = depotsim.stats_from_table(backtest.stats(res))
    old = depotsim.pick_trades(res, full, walk_forward=False)
    assert {r.horizon for r in old} == {"kurz"}                       # Vorausschau: von Anfang an der beste
    wf = depotsim.pick_trades(res, full)
    first = [r for r in wf if r.entry_day.year == 2014]
    later = [r for r in wf if r.entry_day.year == 2016]
    assert first and {r.horizon for r in first} == {"mittel"}         # 2014 noch keine Statistik: Standard
    assert later and {r.horizon for r in later} == {"kurz"}


def test_runde9_depot_uses_period_window(home, monkeypatch):
    from find_stocks import runde9
    idx, px = _px_burst()
    monkeypatch.setattr(vergleich, "etf_series", lambda conn: (px, [{"ticker": "X", "from": "2019-01-01"}]))
    res = {"spaet": _chain_trades(idx, px, 61)}
    dep = runde9.depot(None, {"X.DE": pd.DataFrame({"Close": px})}, res, fees.model("tr", "bestpreis"),
                       [("2019-01-01", None)], slots=1, capital=10_000, runs=3, log=lambda *a: None,
                       fx=pd.Series(dtype=float))
    row = dep.iloc[0]
    full = (px.iloc[-1] / px.iloc[0]) ** (365.25 / (px.index[-1] - px.index[0]).days) * 100 - 100
    assert row["etf"] > full - 3          # ETF ab Periodenanfang, nicht ab dem ersten Trade
    assert row["median"] < row["etf"]


# ---------------------------------------------------------------- 4. Ausstieg zur nächsten Eröffnung

def _gap_case():
    from find_stocks.exits import atr_col
    n = 400
    idx = pd.bdate_range("2020-01-01", periods=n)
    c = np.full(n, 100.0)
    c[301:] = 90.0                                  # Tag 301 eröffnet 10 % tiefer
    df = pd.DataFrame({"Open": c.copy(), "High": c + 0.5, "Low": c - 0.5, "Close": c}, index=idx)
    feats = pd.DataFrame({atr_col("mittel"): 2.0, "ma50": 100.0, "atr14": 2.0}, index=idx)
    return df, feats


def test_rank_band_exit_at_next_open(home):
    from find_stocks import config
    df, feats = _gap_case()
    hz = config.horizon("mittel")
    rank = np.full(len(df), 0.95)
    rank[279:] = 0.30
    i_sig = 300 - hz.get("rank_check_days", 21) - 1    # Prüftag = Tag 300
    days, ret, reason, _ = backtest.simulate(df, feats, i_sig, "long", "mittel", rank=rank)
    assert reason == "Halteband verlassen"
    assert days == hz.get("rank_check_days", 21) + 1
    assert ret == pytest.approx(-0.10)              # Eröffnung Tag 301, nicht Schluss Tag 300


def test_time_stop_at_next_open(home):
    from find_stocks import config
    df, feats = _gap_case()
    hz = config.horizon("mittel")
    i_sig = 300 - hz["max_days"] - 1                 # Haltedauer endet am Schluss von Tag 300
    days, ret, reason, _ = backtest.simulate(df, feats, i_sig, "long", "mittel", rank=np.full(len(df), 0.95))
    assert reason == "Zeitstop"
    assert days == hz["max_days"] + 1 and ret == pytest.approx(-0.10)


def test_bench_return_from_open_of_buy_day():
    idx = pd.bdate_range("2021-01-04", periods=5)
    close = pd.Series([100, 110, 120, 130, 140.0], index=idx)
    opn = pd.Series([100, 105, 115, 125, 135.0], index=idx)
    assert backtest.bench_return(close, opn, idx[1], idx[3]) == pytest.approx((130 / 105 - 1) * 100)
    assert backtest.bench_return(close, opn, idx[1], idx[3], exit_at_open=True) == pytest.approx((125 / 105 - 1) * 100)
    bad = opn.copy()
    bad.iloc[1] = 0.0                                # Index ohne Eröffnung: Schluss des Vortags
    assert backtest.bench_return(close, bad, idx[1], idx[3]) == pytest.approx(30.0)


# ---------------------------------------------------------------- 7. Monatszins erst ab Folgemonat

def test_switch_sim_monthly_rate_from_next_month():
    from find_stocks import runde11
    days = pd.bdate_range("2020-01-01", "2020-02-28")
    px = pd.Series(100.0, index=days)
    off = pd.Series(True, index=days)                 # immer Bargeld
    rate = pd.Series([0.0, 12.0], index=pd.to_datetime(["2020-01-01", "2020-02-01"]))   # Februar-Mittel 12 %
    r = runde11.switch_sim(px, off, rate, 1, days[0], days[-1])
    assert r["cagr"] == pytest.approx(0.0, abs=1e-9)  # Februar-Zins steht erst Ende Februar fest


# ---------------------------------------------------------------- 6. Rang nur über damalige Mitglieder

def test_factors_rank_only_over_members_of_the_day(home):
    from find_stocks import factors
    from find_stocks.indicators import features
    data_ = {f"T{k}": make_prices(n=500, drift=0.0004 * k, seed=k, volume=5_000_000) for k in range(8)}
    mk = {tk: "us" for tk in data_}
    feats = {tk: features(df) for tk, df in data_.items()}
    idx = feats["T0"].index
    cut = idx[420]
    members = {"T7": pd.Series(idx >= cut, index=idx)}   # T7 (stärkster Wert) erst später im Index
    full = factors.build(feats, mk, {}, {}, with_residual=False)
    pit = factors.build(feats, mk, {}, {}, with_residual=False, members=members)
    d = idx[400]
    assert np.isnan(pit.comp_rank.loc[d, "T7"]) and np.isfinite(full.comp_rank.loc[d, "T7"])
    others = [f"T{k}" for k in range(7)]
    exp = full.comp_rank.loc[d, others]
    assert not np.allclose(pit.comp_rank.loc[d, others].to_numpy(), exp.to_numpy())   # Ränge ohne T7
    assert pit.comp_rank.loc[d, others].max() == pytest.approx(1.0)
    d2 = idx[-1]
    assert pit.comp_rank.loc[d2].to_dict() == pytest.approx(full.comp_rank.loc[d2].to_dict())


def test_backtest_run_ranks_with_members(home, monkeypatch):
    from find_stocks import factors
    seen = {}
    orig = factors.build

    def spy(*a, **k):
        seen["members"] = k.get("members")
        return orig(*a, **k)

    monkeypatch.setattr(factors, "build", spy)
    data_ = {f"T{k}": make_prices(n=400, seed=k, volume=5_000_000) for k in range(6)}
    mem = {"T1": pd.Series(True, index=data_["T1"].index)}
    backtest.run(data_, {tk: "us" for tk in data_}, {}, fees.model("tr", "bestpreis"), 500.0, horizons=["mittel"],
                 members=mem)
    assert seen["members"] is mem
    research.prepare(data_, {tk: "us" for tk in data_}, {}, {}, members=mem)
    assert seen["members"] is mem
