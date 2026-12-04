import numpy as np
import pandas as pd

from find_stocks import config, fees, research

from .conftest import make_prices


def test_plan_days_first_trading_day_from_2nd_and_16th():
    idx = pd.bdate_range("2026-02-01", "2026-03-31")
    p = research.plan_days(idx)
    got = [d.date().isoformat() for d in idx[p]]
    # 2.2.26 Mo, 16.2.26 Mo, 2.3.26 Mo, 16.3.26 Mo
    assert got == ["2026-02-02", "2026-02-16", "2026-03-02", "2026-03-16"]
    idx2 = pd.bdate_range("2026-05-01", "2026-05-31")  # 2.5. ist Samstag, 16.5. Samstag
    got2 = [d.date().isoformat() for d in idx2[research.plan_days(idx2)]]
    assert got2 == ["2026-05-04", "2026-05-18"]


def test_information_discreteness_smooth_vs_jumpy():
    n = 400
    idx = pd.bdate_range("2020-01-01", periods=n)
    smooth = pd.Series(100 * np.exp(np.cumsum(np.full(n, 0.001))), index=idx)
    r = np.full(n, -0.0005)
    r[::20] = 0.03  # wenige große Sprünge nach oben
    jumpy = pd.Series(100 * np.exp(np.cumsum(r)), index=idx)
    a, b = research.information_discreteness(smooth).iloc[-1], research.information_discreteness(jumpy).iloc[-1]
    assert a < 0 < b


def _universe(n=12, seed=0):
    data, mk, sc = {}, {}, {}
    for k in range(n):
        tk = f"T{k}"
        data[tk] = make_prices(n=700, drift=0.0004 * (k - n / 2), seed=seed + k, volume=5_000_000)
        mk[tk] = "us"
        sc[tk] = "Tech" if k % 2 else "Industrie"
    bench = {"us": make_prices(n=700, drift=0.0003, seed=99)}
    return data, mk, sc, bench


def test_variants_run_and_sparplan_saves_buy_fee(home):
    data, mk, sc, bench = _universe()
    prep = research.prepare(data, mk, sc, bench)
    fm = fees.model("tr", "bestpreis")
    vs = {v.name: v for v in research.variants()}
    base = research.run_variant(prep, vs["basis"], fm, 200.0)
    a1 = research.run_variant(prep, vs["A1_sparplan"], fm, 200.0)
    a0 = research.run_variant(prep, vs["A0_nur_termine"], fm, 200.0)
    assert base and a1
    # gleiche Einstiege in A0/A1, nur die Kaufgebühr (1 € auf 200 € = 0,5 %) unterscheidet sich
    assert len(a0) == len(a1)
    assert abs((a0[0].cost_pct - a1[0].cost_pct) - 0.5) < 1e-9
    plan = {d for tk in data for d in prep.feats[tk].index[research.plan_days(prep.feats[tk].index)]}
    for r in a1:
        nxt = prep.feats[r.ticker].index.get_loc(r.entry_date) + 1
        assert prep.feats[r.ticker].index[nxt] in plan
    # Halteband-Override wird nach dem Lauf zurückgesetzt
    before = config.settings()["horizons"]["mittel"]["rank_exit"]
    research.run_variant(prep, vs["E1_band70"], fm, 200.0)
    assert config.settings()["horizons"]["mittel"]["rank_exit"] == before
    table = research.evaluate({"basis": base, "A1_sparplan": a1}, split=str(data["T0"].index[500].date()))
    assert set(table["part"]) <= {"dev", "lockbox"}
    assert "diff_vs_basis_pct" in table.columns


def test_min_hold_delays_band_exit(home):
    data, mk, sc, bench = _universe(seed=5)
    prep = research.prepare(data, mk, sc, bench)
    fm = fees.model("tr", "bestpreis")
    vs = {v.name: v for v in research.variants()}
    base = research.run_variant(prep, vs["basis"], fm, 200.0)
    e3 = research.run_variant(prep, vs["E3_min63"], fm, 200.0)
    band = [r for r in e3 if r.reason == "Halteband verlassen"]
    assert all(r.days >= 63 for r in band)
    assert base is not None


def test_seasonality_uses_only_past_same_month():
    idx = pd.bdate_range("2015-01-01", "2020-12-31")
    # jeder Januar +10 %, sonst flach
    r = pd.Series(0.0, index=idx)
    for y in range(2015, 2021):
        jan = idx[(idx.year == y) & (idx.month == 1)]
        r[jan] = (1.10 ** (1 / len(jan))) - 1
    close = pd.DataFrame({"A": 100 * (1 + r).cumprod()})
    s = research.same_month_seasonality(close)
    assert np.isnan(s.loc["2016-01-15", "A"])           # erst 1 Vorjahr
    assert abs(s.loc["2019-01-15", "A"] - 0.10) < 0.01  # 2016–2018 Januar (ab 3 Beobachtungen)
    assert abs(s.loc["2019-06-14", "A"]) < 1e-9


def test_short_term_momentum_sign_by_turnover():
    idx = pd.bdate_range("2020-01-01", periods=80)
    up = pd.Series(np.linspace(100, 120, 80), index=idx)
    close = pd.DataFrame({"HI": up, "LO": up, "MID": pd.Series(100.0, index=idx)})
    vol = pd.DataFrame({"HI": 5e6, "LO": 1e4, "MID": 1e5}, index=idx)
    stm = research.short_term_momentum(close, vol, {"HI": 1e7, "LO": 1e7, "MID": 1e7}, {k: "us" for k in close})
    last = stm.iloc[-1]
    assert last["HI"] > 0 > last["LO"]


def test_new_variants_run(home):
    data, mk, sc, bench = _universe(seed=3)
    shares = {tk: 1e7 for tk in data}
    prep = research.prepare(data, mk, sc, bench, shares)
    fm = fees.model("tr", "bestpreis")
    for name in ("C1_stmom_gewicht", "C2_stmom_filter", "S1_saison_gewicht", "B2_fip_filter"):
        v = next(x for x in research.variants() if x.name == name)
        assert isinstance(research.run_variant(prep, v, fm, 200.0), list)


def test_round2_variants_run(home):
    data, mk, sc, bench = _universe(seed=7)
    prep = research.prepare(data, mk, sc, bench, {tk: 1e7 for tk in data})
    fm = fees.model("tr", "bestpreis")
    vs = {v.name: v for v in research.variants_round2()}
    base = research.run_variant(prep, vs["basis"], fm, 530.0)
    for name, v in vs.items():
        res = research.run_variant(prep, v, fm, 530.0)
        assert isinstance(res, list)
        if v.market_filter or v.pullback_entry:
            assert len(res) <= len(base) + 5
    assert any(r.bench_pct != 0.0 for r in base)
    table = research.evaluate({"basis": base}, split=str(data["T0"].index[500].date()), slots=3)
    assert "alpha_pct" in table.columns and "port_worst_year" in table.columns


def test_news_jumps_counts_loud_gaps():
    idx = pd.bdate_range("2021-01-01", periods=120)
    close = pd.Series(100.0, index=idx)
    df = pd.DataFrame({"Open": close, "High": close + 1, "Low": close - 1, "Close": close, "Volume": 1e6})
    df.iloc[100, df.columns.get_loc("Open")] = 110.0  # Lücke nach oben ...
    df.iloc[100:, df.columns.get_loc("Close")] = 110.0
    df.iloc[100:, df.columns.get_loc("High")] = 111.0
    df.iloc[100:, df.columns.get_loc("Low")] = 109.0
    df.iloc[100, df.columns.get_loc("Volume")] = 5e6   # ... mit Volumen
    from find_stocks.indicators import features
    f = features(df)
    nj = research.news_jumps({"X": df}, {"X": f}, idx, window=63)
    assert nj["X"].iloc[-1] == 1
