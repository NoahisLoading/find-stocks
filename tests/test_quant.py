"""Tests der Forschungsformeln: Residual-Momentum, sektorneutrale z-Werte, DSR, Kelly, Limits, Makro."""
import math

import numpy as np
import pandas as pd
import pytest

from find_stocks import backtest, config, data, factors, limits, macro, scanner, sectors, portfolio
from find_stocks.factors import MarketState
from find_stocks.indicators import features
from find_stocks.signals import takeover_pattern
from tests.conftest import make_prices


def test_sector_normalize():
    assert sectors.normalize("Information Technology") == "Technologie"
    assert sectors.normalize("Pharma & Healthcare") == "Gesundheit"
    assert sectors.normalize("Real Estate") == "Immobilien"
    assert sectors.normalize("Automotive") == "Zyklischer Konsum"
    assert sectors.normalize("Consumer Defensive") == "Basiskonsum"
    assert sectors.normalize("Banks") == "Finanzen"
    assert sectors.normalize("") == "" and sectors.normalize(None) == ""


def test_residual_momentum_finds_idiosyncratic_drift():
    rng = np.random.default_rng(1)
    idx = pd.date_range("2018-01-31", periods=48, freq="ME")
    mkt = pd.Series(rng.normal(0.01, 0.04, 48), index=idx)
    noise = rng.normal(0, 0.02, 48)
    alpha_stock = pd.Series(1.2 * mkt.to_numpy() + noise, index=idx)
    alpha_stock.iloc[-12:] += 0.03   # firmenspezifische Stärke im letzten Jahr
    beta_stock = pd.Series(1.2 * mkt.to_numpy() + rng.normal(0, 0.02, 48), index=idx)
    f = pd.DataFrame({"mkt": mkt})
    ra = factors.residual_momentum(alpha_stock, f).iloc[-1]
    rb = factors.residual_momentum(beta_stock, f).iloc[-1]
    assert ra > rb and ra > 1


def test_zscore_is_sector_neutral():
    X = pd.DataFrame([[1, 2, 3, 4, 5, 10, 20, 30, 40, 50]], columns=[f"T{i}" for i in range(10)], dtype=float)
    groups = {f"T{i}": ("A" if i < 5 else "B") for i in range(10)}
    z = factors.zscore(X, groups, {t: "us" for t in X.columns})
    # beide Sektoren haben dieselbe Rangfolge -> gleiche z-Werte, obwohl Niveaus verschieden
    assert np.allclose(z.iloc[0, :5].to_numpy(), z.iloc[0, 5:].to_numpy())


def test_deflated_sharpe_penalises_many_trials():
    one = backtest.deflated_sharpe(0.15, 400, 0.0, 3.0, [0.15])
    many = backtest.deflated_sharpe(0.15, 400, 0.0, 3.0, [0.15, 0.0, -0.1, 0.12, 0.05, 0.2, -0.05, 0.1])
    assert one > 0.99 and many < one


def test_deflated_sharpe_not_always_zero_for_strong_t():
    # t ≈ 4 bei 1600 Trades, 18 getestete Varianten -> klar über der Mehrfachtest-Hürde
    sr = 4.08 / 1618 ** 0.5
    trials = [sr, -0.3, -0.25, 0.1, -0.2, 0.08, -0.15, -0.1, 0.05] * 2
    assert backtest.deflated_sharpe(sr, 1618, 0.5, 6.0, trials) > 0.95
    assert backtest.deflated_sharpe(0.02, 300, 0.0, 3.0, trials) < 0.5


def test_kelly_cap():
    st = {"trades": 200, "win_rate": 45.0, "avg_win_pct": 6.0, "avg_loss_pct": 3.0}
    # Kelly = 0,45 − 0,55/2 = 0,175 -> ¼-Kelly = 4,375 %
    assert scanner.kelly_cap_pct(st) == pytest.approx(4.38, abs=0.01)
    assert scanner.kelly_cap_pct({**st, "win_rate": 20.0}) is None


def test_market_state_and_breadth():
    up = make_prices(600, drift=0.001, vol=0.006, seed=5)
    st = factors.market_state(up)
    assert st.bull and not st.rebound
    st.add_breadth(0.3, 0.4)
    assert st.nervous and "schmal" in st.text


def test_dynamic_limits_tighten_in_bear(home):
    prof = {"capital": 10_000, "risk": "1"}
    calm = MarketState(True, False, False, 0.12, "")
    bear = MarketState(False, True, False, 0.35, "")
    tbl = pd.DataFrame([{"market": "us", "sector": "Technologie", "mom_12_1": 0.3, "mom_3m": 0.1, "above_ma200": True,
                         "members": 20, "rank": 0.9},
                        {"market": "us", "sector": "Versorger", "mom_12_1": -0.1, "mom_3m": -0.05,
                         "above_ma200": False, "members": 10, "rank": 0.1}]).set_index(["market", "sector"])
    c1 = limits.context(prof, 10_000, {"us": calm}, None, tbl)
    c2 = limits.context(prof, 10_000, {"us": bear}, None, tbl)
    assert c1.max_positions > c2.max_positions
    assert c1.open_risk_cap_eur > c2.open_risk_cap_eur
    assert c1.sector_limits["Technologie"] == 3 and c1.sector_limits["Versorger"] == 1
    assert c2.sector_limits["Technologie"] == 1
    nerv = MarketState(True, True, False, 0.3, "")
    c3 = limits.context(prof, 10_000, {"us": nerv}, None, tbl)
    assert c3.sector_limits["Technologie"] == 2 and c3.sector_limits["Versorger"] == 1
    assert c1.max_corr > c2.max_corr


def test_rate_sensitive_sector_limited(home):
    prof = {"capital": 10_000, "risk": "1"}
    calm = MarketState(True, False, False, 0.12, "")
    tbl = pd.DataFrame([{"market": "us", "sector": "Immobilien", "mom_12_1": 0.1, "mom_3m": 0.0, "above_ma200": True,
                         "members": 10, "rank": 0.5}]).set_index(["market", "sector"])
    ms = macro.MacroState(True, rates_rising=True)
    c = limits.context(prof, 10_000, {"us": calm}, ms, tbl, {"us|Immobilien": -3.0})
    assert c.sector_limits["Immobilien"] == 1


def test_limits_apply_sector_and_correlation(home):
    class C:
        def __init__(self, tk, sector, risk=50):
            self.ticker, self.sector, self.side, self.market = tk, sector, "long", "us"
            self.sizing_ok, self.sizing_note, self.risk_eur = True, "", risk
    ctx = limits.LimitContext("bull_calm", {"us": "bull_calm"}, 5, 1000, 10, {"Tech": 1}, {"us": 1.0}, 0.8)
    rng = np.random.default_rng(0)
    base = pd.Series(rng.normal(0, 0.01, 80))
    rets = {"A": base, "B": base * 1.01 + rng.normal(0, 0.0005, 80), "C": pd.Series(rng.normal(0, 0.01, 80))}
    cands = [C("A", "Tech"), C("D", "Tech"), C("B", "Energie"), C("C", "Energie")]
    limits.apply(cands, [], ctx, rets, {}, {}, 0.0)
    assert cands[0].sizing_ok
    assert not cands[1].sizing_ok and "Sektorlimit" in cands[1].sizing_note
    assert not cands[2].sizing_ok and "korreliert" in cands[2].sizing_note
    assert cands[3].sizing_ok


def test_limits_apply_marks_held_ticker(home):
    class C:
        def __init__(self, tk, sector):
            self.ticker, self.sector, self.side, self.market = tk, sector, "long", "us"
            self.sizing_ok, self.sizing_note, self.risk_eur = True, "", 10
    ctx = limits.LimitContext("bull_calm", {"us": "bull_calm"}, 5, 1000, 10, {}, {"us": 1.0}, 0.8)
    held = [{"ticker": "A", "side": "long"}]
    cands = [C("A", "Tech"), C("B", "Energie")]
    limits.apply(cands, held, ctx, {}, {"A": "Tech"}, {"A": "us"}, 0.0)
    assert not cands[0].sizing_ok and cands[0].sizing_note == "bereits im Depot"
    assert cands[1].sizing_ok


def test_takeover_pattern(home):
    df = make_prices(400, drift=0.0, vol=0.02, seed=4)
    assert takeover_pattern(df) is None
    df2 = df.copy()
    jump_at = len(df2) - 60
    df2.iloc[jump_at:, df2.columns.get_loc("Close")] = df2["Close"].iloc[jump_at - 1] * 1.3 * (
        1 + np.random.default_rng(1).normal(0, 0.001, 60))
    assert takeover_pattern(df2) is not None


def test_macro_state_from_series():
    idx = pd.bdate_range("2023-01-01", periods=400)
    tnx = pd.Series(np.linspace(3.0, 5.0, 400), index=idx)
    irx = pd.Series(5.2, index=idx)
    hy = pd.Series(np.linspace(80, 60, 400), index=idx)
    ig = pd.Series(95.0, index=idx)
    st = macro.state_from_series(tnx, irx, hy, ig, pd.Series(30.0, index=idx))
    assert st.rates_rising and st.curve_inverted and st.credit_stress and st.vix_high and st.caution


def test_knockout_cost_uses_rates(home):
    from find_stocks import fees
    hi = fees.knockout_cost_pct(365, ref_rate_pa=4.0)
    lo = fees.knockout_cost_pct(365, ref_rate_pa=None)
    assert hi < lo


def test_scan_has_factors_and_limits(conn):
    from tests.test_integration import seed_universe
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    cands, info = scanner.scan(conn, "P", markets=["de"], show_all=True)
    assert "limits" in info and info["limits"].max_positions >= 1
    assert cands, "synthetischer Aufwärtsmarkt sollte Long-Kandidaten liefern"
    assert all(c.comp_rank is not None for c in cands)
    assert any(c.factors for c in cands)


def test_macd_and_timing_filter():
    from find_stocks.indicators import macd
    up = pd.Series(np.linspace(100, 200, 120))
    m = macd(up)
    assert m["macd"].iloc[-1] > 0
    row = pd.Series({"macd_hist": -0.5, "rsi14": 85.0})
    assert not backtest.timing_ok(row, "long", "macd")
    assert not backtest.timing_ok(row, "long", "rsi")
    assert backtest.timing_ok(pd.Series({"macd_hist": 0.5, "rsi14": 60.0}), "long", "beide")


def test_entry_rule_skips_gap_open():
    from find_stocks.indicators import features
    n = 300
    close = pd.Series(np.linspace(100, 160, n), index=pd.bdate_range("2024-01-01", periods=n))
    df = pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close, "Volume": 1e6})
    df.iloc[281, df.columns.get_loc("Open")] = close.iloc[280] * 1.10   # Gap +10 % am Einstiegstag
    f = features(df)
    assert backtest.simulate(df, f, 280, "long", "swing", max_gap_atr=0.5) is None
    assert backtest.simulate(df, f, 280, "long", "swing") is not None


def test_rsi_block_only_for_breakout():
    from find_stocks.signals import Signal
    hot = pd.Series({"rsi14": 85.0})
    assert backtest.rsi_blocked(hot, Signal("X", "breakout", "long", "mittel", 70.0, []))
    assert not backtest.rsi_blocked(hot, Signal("X", "momentum_trend", "long", "mittel", 70.0, []))


def test_clean_prices_removes_one_day_spike_but_keeps_real_jump():
    idx = pd.bdate_range("2025-01-01", periods=6)
    c = pd.Series([10, 10.1, 30.0, 10.2, 10.3, 10.4], index=idx)       # Datenfehler: 1 Tag x3
    df = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1.0})
    out = data.clean_prices(df)
    assert out["Close"].iloc[2] == pytest.approx(10.1)
    c2 = pd.Series([10, 10.1, 15.0, 15.1, 15.2, 15.0], index=idx)      # echte Übernahme: bleibt
    out2 = data.clean_prices(pd.DataFrame({"Open": c2, "High": c2, "Low": c2, "Close": c2, "Volume": 1.0}))
    assert out2["Close"].iloc[2] == 15.0


def test_adjustment_change_detected(home):
    from find_stocks import db
    conn = db.connect()
    idx = pd.bdate_range("2025-01-01", periods=10)
    old = pd.DataFrame({"Open": 100.0, "High": 100.0, "Low": 100.0, "Close": 100.0, "Volume": 1.0}, index=idx)
    data.store_prices(conn, "SPL", old)
    new = old.iloc[-3:] / 2   # 2:1-Split rückwirkend bereinigt
    new["Volume"] = 1.0
    assert data._adjustment_changed(conn, "SPL", new)
    assert not data._adjustment_changed(conn, "SPL", old.iloc[-3:])


def test_fx_rate_ignores_broken_rows(home):
    import pandas as pd
    from find_stocks import data, db
    conn = db.connect()
    idx = pd.bdate_range("2026-11-02", periods=5)
    close = [1.08, 1.09, 1.10, 0.0108, 1.10]
    data.store_prices(conn, data.FX_TICKER, pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close,
                                                          "Volume": 0}, index=idx))
    assert abs(data.fx_rate(conn, "USD") - 1 / 1.10) < 1e-9
    assert abs(data.fx_rate(conn, "USD", idx[3]) - 1 / 1.10) < 1e-9


def test_split_and_dividend_on_open_position(home):
    import pandas as pd
    from find_stocks import corporate, data, db, portfolio, tax
    conn = db.connect()
    portfolio.create_profile(conn, "C", 5000, "tr", "bestpreis")
    idx = pd.bdate_range("2026-10-01", periods=40)
    data.store_prices(conn, data.FX_TICKER, pd.DataFrame({"Open": 1.25, "High": 1.25, "Low": 1.25, "Close": 1.25,
                                                          "Volume": 0}, index=idx))
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency) VALUES ('SPL','S','us','USD')")
    portfolio.buy(conn, "C", "SPL", 2, 1000, horizon="mittel", stop=900, currency="USD", fx=0.8, on="2026-10-01")
    cash0 = portfolio.get_profile(conn, "C")["cash"]
    splits = pd.Series([10.0], index=[pd.Timestamp("2026-10-20")])
    divs = pd.Series([1.0], index=[pd.Timestamp("2026-11-02")])     # 1 $ je Aktie nach Split
    alerts = []
    r = corporate.process(conn, "C", lambda *a, **k: alerts.append(a), fetch=lambda t: (splits, divs))
    p = portfolio.open_positions(conn, "C")[0]
    assert r == {"splits": 1, "dividends": 1}
    assert p["shares"] == 20 and abs(p["entry_price"] - 100) < 1e-9 and abs(p["stop"] - 90) < 1e-9
    # 20 × 1 $ × 0,8 = 16 € brutto, 15 % Quellensteuer 2,40 €, Rest im Freibetrag -> 13,60 € netto
    assert abs(portfolio.get_profile(conn, "C")["cash"] - cash0 - 13.60) < 0.01
    # zweiter Lauf ändert nichts
    assert corporate.process(conn, "C", None, fetch=lambda t: (splits, divs)) == {"splits": 0, "dividends": 0}
    assert corporate.dividends_received(conn, "C", 2026) == 13.6


@pytest.mark.skipif(bool(__import__("os").environ.get("FIND_STOCKS_TEST_PG")), reason="SQLite-Sicherung; Postgres sichert der Server")
def test_backup_keeps_last(home):
    from find_stocks import config, corporate, db
    conn = db.connect()
    folder = config.home_dir() / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(20):
        (folder / f"find_stocks-2020-01-{i + 1:02d}.db").write_bytes(b"")
    t = corporate.backup(conn, keep=14)
    assert t.exists() and len(list(folder.glob("find_stocks-*.db"))) == 14


def test_macro_eu_parse_and_state(home):
    from find_stocks import db, macro, macro_eu
    fred = "observation_date,ECBDFR\n2026-05-01,2.25\n2026-06-11,2.00\n2026-11-30,.\n2026-12-01,2.00\n"
    s = macro_eu.parse_fred_csv(fred)
    assert len(s) == 3 and s.iloc[-1] == 2.0
    ecb = ("KEY,FREQ,TIME_PERIOD,OBS_VALUE\nYC.B,B,2026-11-27,2.71\nYC.B,B,2026-11-28,2.73\n")
    e = macro_eu.parse_ecb_csv(ecb)
    assert e.iloc[-1] == 2.73
    conn = db.connect()
    macro_eu._store(conn, "FRED:ECBDFR", s)
    macro_eu._store(conn, "EZB:EU10Y", e)
    macro_eu._store(conn, "EZB:EU3M", e - 0.8)
    r = macro_eu.state(conn)
    assert r.ecb == 2.0 and abs(r.eu_curve - 0.8) < 1e-9 and r.ecb_change_6m == -0.25
    assert macro.ref_rate_pa(conn, "EUR") == 2.0


def test_macro_eu_fallback_parsers():
    from find_stocks import macro_eu
    effr = macro_eu.parse_nyfed_effr({"refRates": [{"effectiveDate": "2026-11-30", "percentRate": 3.89},
                                                   {"effectiveDate": "2026-11-27", "percentRate": 3.88}]})
    assert list(effr.round(2)) == [3.88, 3.89]
    bls = macro_eu.parse_bls({"Results": {"series": [{"data": [
        {"year": "2026", "period": "M10", "value": "337.476"},
        {"year": "2026", "period": "M09", "value": "-"},          # fehlender Monat
        {"year": "2025", "period": "M13", "value": "330.0"}]}]}})
    assert len(bls) == 1 and bls.iloc[0] == 337.476
    es = macro_eu.parse_eurostat({"dimension": {"time": {"category": {"index": {"2026-10": 0, "2026-11": 1}}}},
                                  "value": {"0": 134.93}})
    assert len(es) == 1 and es.index[0].month == 10


def test_select_top_respects_slots_and_score():
    import pandas as pd
    from find_stocks.backtest import TradeResult, select_top
    d0 = pd.Timestamp("2024-01-02")
    rs = [TradeResult("A", "s", "long", "kurz", d0, 5, 1, 1, "x", score=50),
          TradeResult("B", "s", "long", "kurz", d0, 5, 1, 1, "x", score=90),
          TradeResult("C", "s", "long", "kurz", d0, 5, 1, 1, "x", score=70),
          TradeResult("D", "s", "long", "kurz", d0 + pd.Timedelta(days=2), 5, 1, 1, "x", score=99),   # Plätze belegt
          TradeResult("E", "s", "long", "kurz", d0 + pd.Timedelta(days=30), 5, 1, 1, "x", score=10)]  # wieder frei
    got = [r.ticker for r in select_top(rs, max_positions=2)]
    assert got == ["B", "C", "E"]


def test_depotplan_small_account_consistent(home):
    """1.000 € bei TR: Mindestposition 200 €, Risiko auto 2 %, Positionszahl folgt aus dem Gesamtrisiko.
    So rechnen Papier-Profil und Signal-Journal weiter, ohne die Regel für kleine Depots."""
    from find_stocks import fees
    from find_stocks.risk import auto_risk_pct, size_position
    fm = fees.model("tr", "bestpreis")
    prof = {"capital": 1000, "risk": "auto", "broker": "tr", "tariff": "bestpreis", "autopilot": 1}
    calm = MarketState(True, False, False, 0.12, "")
    nerv = MarketState(True, True, False, 0.3, "")
    assert abs(auto_risk_pct(1000, fm) - 2.0) < 1e-9
    assert abs(auto_risk_pct(1500, fm) - 4 / 3) < 1e-6
    assert auto_risk_pct(5000, fm) == 1.0
    c = limits.context(prof, 1000, {"us": calm, "de": calm}, None, None, typ_stop_pct=11.5)
    assert c.plan["min_position"] == 200 and c.plan["small"]
    assert abs(c.open_risk_cap_pct - 8.0) < 1e-9
    assert c.max_positions == 3                      # 80 € / (200 € × 11,5 %) = 3
    assert c.sector_base == 1
    n = limits.context(prof, 1000, {"us": nerv, "de": nerv}, None, None, typ_stop_pct=11.5)
    assert n.max_positions == 2 and n.market_share["us"] == 1.0   # 2 Positionen: kein Länderlimit
    assert any("Kleines Depot" in x for x in n.notes)
    # Mindestens ein Trade passt immer: eine Mindestposition mit typischem Stop bleibt unter allen Grenzen
    sz = size_position(1000, 1000, entry_eur=100, stop_eur=88.5, risk_setting="auto", cls="mittel", fm=fm)
    assert sz.ok and sz.position_value >= 200 and sz.risk_eur <= n.open_risk_cap_eur

    class C:
        def __init__(self, tk, sector, market, risk):
            self.ticker, self.sector, self.side, self.market = tk, sector, "long", market
            self.sizing_ok, self.sizing_note, self.risk_eur = True, "", risk
    cands = [C("A", "Industrie", "us", 23), C("B", "Finanzen", "us", 23), C("D", "Energie", "de", 23)]
    limits.apply(cands, [], n, {}, {}, {}, 0.0)
    assert cands[0].sizing_ok and cands[1].sizing_ok
    assert not cands[2].sizing_ok and cands[2].sizing_note.startswith("Depot voll")


def _small_ctx(eq, state, stop=14.0, sector_table=None, small_rule=True, **prof):
    prof = {"capital": eq, "risk": "auto", "broker": "tr", "tariff": "bestpreis"} | prof
    return limits.context(prof, eq, {"us": state, "de": state}, None, sector_table, typ_stop_pct=stop,
                          small_rule=small_rule)


CALM, NERV, BEAR = (MarketState(True, False, False, 0.12, ""), MarketState(True, True, False, 0.3, ""),
                    MarketState(False, True, False, 0.3, ""))


@pytest.mark.parametrize("eq,state,positionen,risiko_eur", [
    (899, CALM, 3, 899 * 0.08), (900, CALM, 4, 120), (1000, CALM, 4, 120), (1099, CALM, 4, 120),
    (1100, CALM, 5, 150), (2000, CALM, 5, 150), (4999, CALM, 5, 4999 * 0.06),
    (900, NERV, 3, 90), (1100, NERV, 4, 112.5), (900, BEAR, 2, 72), (1100, BEAR, 3, 90)])
def test_kleines_depot_mehr_positionen(home, eq, state, positionen, risiko_eur):
    """Runde 35, Noahs Entscheid: ab 900 € 4, ab 1.100 € 5 Aktien, auch bei weitem Stop (14 %)."""
    c = _small_ctx(eq, state)
    assert c.max_positions == positionen
    assert c.open_risk_cap_eur == pytest.approx(risiko_eur)
    assert c.open_risk_cap_pct == pytest.approx(risiko_eur / eq * 100) and c.open_risk_cap_pct < 14


def test_kleines_depot_marktlage_aus_usa_und_deutschland(home):
    """Ein schwacher Markt am anderen Ende der Welt drückt das kleine Depot nicht mehr auf die Stufe „Bär“."""
    prof = {"capital": 1100, "risk": "auto", "broker": "tr", "tariff": "bestpreis"}
    welt = {"us": CALM, "de": CALM, "kr": BEAR}
    c = limits.context(prof, 1100, welt, typ_stop_pct=14)
    assert c.level == "bull_calm" and c.max_positions == 5 and c.market_share["kr"] == 0.4
    assert limits.context(prof, 1100, welt | {"us": NERV}, typ_stop_pct=14).max_positions == 4
    assert limits.context(prof, 1100, {"kr": BEAR}, typ_stop_pct=14).level == "bear"      # ohne USA und Deutschland
    for alt in (limits.context(prof | {"autopilot": 1}, 1100, welt), limits.context(prof, 1100, welt, small_rule=False),
                limits.context(prof, 10_000, welt)):
        assert alt.level == "bear"


def test_kleines_depot_mehr_risiko_nur_fuer_mehr_aktien(home):
    """Wenige große Positionen bekommen das höhere Gesamtrisiko nicht, erst die vierte und fünfte Aktie."""
    c = _small_ctx(1100, CALM)
    alt = _small_ctx(1100, CALM, autopilot=1).open_risk_cap_eur
    assert [c.risk_cap(n) for n in (1, 2, 3, 4, 5, 6)] == pytest.approx([alt, alt, 90, 120, 150, 150])
    gross = _small_ctx(10_000, CALM)
    assert gross.risk_cap(1) == gross.risk_cap(8) == gross.open_risk_cap_eur


def test_kleines_depot_fuenf_aktien_im_scan(home):
    """Fünf Aktien zu 28 € Risiko sind kaufbar, die sechste nicht. Bisher war nach zwei bis drei Schluss."""
    from types import SimpleNamespace as NS

    def scan(ctx, risk=28.0):
        sektoren = ["Industrie", "Technik", "Finanzen", "Energie", "Gesundheit", "Konsum"]
        cands = [NS(ticker=f"T{i}", sector=s, side="long", market="us" if i % 2 else "de", sizing_ok=True,
                    sizing_note="", risk_eur=risk) for i, s in enumerate(sektoren)]
        limits.apply(cands, [], ctx, {}, {}, {}, 0.0)
        return cands
    neu = scan(_small_ctx(1100, CALM))
    assert [c.sizing_ok for c in neu] == [True] * 5 + [False] and neu[5].sizing_note.startswith("Depot voll: 5 von 5")
    assert sum(c.sizing_ok for c in scan(_small_ctx(1100, CALM, autopilot=1))) == 3   # 84 € Limit
    weit = scan(_small_ctx(1100, CALM), risk=50.0)
    assert sum(c.sizing_ok for c in weit) == 1 and "bei 2 Positionen" in weit[1].sizing_note


def test_kleines_depot_hoechstens_zwei_je_sektor(home):
    """Der Anlass von Runde 35: nie wieder drei von fünf Aktien aus einem Sektor, auch wenn er stark ist."""
    idx = pd.MultiIndex.from_tuples([("us", "Industrie"), ("us", "Versorger")])
    tbl = pd.DataFrame({"rank": [0.9, 0.1], "above_ma200": [True, False]}, index=idx)
    c = _small_ctx(1100, CALM, sector_table=tbl)
    assert c.sector_limits == {"Industrie": 2, "Versorger": 1}
    assert _small_ctx(1100, CALM, stop=10.0, sector_table=tbl, autopilot=1).sector_limits["Industrie"] == 3
    assert _small_ctx(10_000, CALM, sector_table=tbl).sector_limits["Industrie"] == 3


def test_kleines_depot_papierprofil_und_journal_unveraendert(home):
    """Papier-Profil und Signal-Journal rechnen ohne die neue Regel, sonst ändern sich laufende Vorwärtstests."""
    for eq in (977, 1100, 1600):
        for st in (CALM, NERV, BEAR):
            papier, journal = _small_ctx(eq, st, autopilot=1), _small_ctx(eq, st, small_rule=False)
            assert papier == journal and papier.open_risk_cap_pct <= 8.0 and papier.max_positions <= 3


def test_kauf_pruefung_im_kleinen_depot(conn, monkeypatch):
    """Eingetragener Kauf: fünfte Aktie zu 200 € geht durch, die sechste und eine zu riskante werden gesperrt."""
    from types import SimpleNamespace as NS
    from find_stocks import regeln
    from find_stocks.web import extras
    monkeypatch.setattr(extras, "context", lambda c: NS(states={"us": CALM}, macro=None, rate_betas=None,
                                                        panel=NS(sector_table=None)))
    regeln.ensure(conn)
    portfolio.create_profile(conn, "K", 1300, "tr", "bestpreis")
    regeln.save(conn, "K", {"depotlimits": True})
    for i, sektor in enumerate(["Industrials", "Technology", "Financials", "Energy", "Healthcare", "Utilities"]):
        conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency, sector) VALUES (?,?,'us','EUR',?)",
                     (f"T{i}", f"T{i}", sektor))
    conn.commit()
    for i in range(4):
        assert extras.buy_check(conn, "K", f"T{i}", "long", 2, 100, 86, 1.0)["block"] == [], i
        portfolio.buy(conn, "K", f"T{i}", 2, 100, stop=86, currency="EUR")
    zu_viel = extras.buy_check(conn, "K", "T4", "long", 2, 100, 60, 1.0)["block"]
    assert len(zu_viel) == 1 and "Gesamtrisiko" in zu_viel[0]
    assert extras.buy_check(conn, "K", "T4", "long", 2, 100, 86, 1.0)["block"] == []
    portfolio.buy(conn, "K", "T4", 2, 100, stop=86, currency="EUR")
    voll = extras.buy_check(conn, "K", "T5", "long", 1, 100, 99, 1.0)["block"]
    assert any("Depot voll: danach 6 Positionen, erlaubt sind 5" in x for x in voll)


def test_kleines_depot_teurer_broker(home):
    """Wo fünf Positionen mit höchstens 1 % Gebühr gar nicht hineinpassen, bleibt das Gesamtrisiko, wie es war."""
    from types import SimpleNamespace as NS
    assert limits.small_depot(1100, NS(min_position=lambda pct: 1000.0)) is None
    assert limits.small_depot(1100, NS(min_position=lambda pct: 200.0)) == (5, 30.0)
    assert limits.small_depot(5000, NS(min_position=lambda pct: 200.0)) is None


def test_scan_journal_ohne_kleindepot_regel(conn, monkeypatch):
    """Der Scan zeigt nach der neuen Regel kaufbare Aktien, das Journal bekommt die Größe nach der alten."""
    from tests.test_integration import seed_universe
    seed_universe(conn)
    portfolio.create_profile(conn, "K", 1100, "tr", "bestpreis")
    gesehen, rufe = [], []
    monkeypatch.setattr(scanner, "journal", lambda _c, cands, _b=None: gesehen.extend(cands))

    def apply(cands, held, ctx, *a):
        rufe.append(ctx.open_risk_base_eur is None)
        for c in cands:
            c.sizing_ok, c.sizing_note = ctx.open_risk_base_eur is not None, "Test"
    monkeypatch.setattr(limits, "apply", apply)
    cands, info = scanner.scan(conn, "K", markets=["de"], show_all=True)
    assert sorted(rufe) == [False, True] and info["limits"].max_positions >= 3
    assert cands and all(c.sizing_ok for c in cands)
    assert {c.ticker for c in gesehen} == {c.ticker for c in cands} and not any(c.sizing_ok for c in gesehen)


def test_depotplan_large_account_unchanged(home):
    prof = {"capital": 10_000, "risk": "1", "broker": "tr", "tariff": "bestpreis"}
    calm = MarketState(True, False, False, 0.12, "")
    c = limits.context(prof, 10_000, {"us": calm}, None, None, typ_stop_pct=11.5)
    assert c.max_positions == 8 and c.sector_base == 2 and not c.plan["small"]
    assert abs(c.open_risk_cap_pct - 6.0) < 1e-9


def test_fx_rate_before_first_rate_uses_oldest_not_newest(home):
    """Rückdatierte Buchung vor dem ersten gespeicherten Kurs: ältester Kurs statt Kurs von heute."""
    import pandas as pd
    from find_stocks import data, db
    conn = db.connect()
    idx = pd.bdate_range("2026-11-02", periods=5)
    close = [1.00, 1.05, 1.10, 1.15, 1.20]
    data.store_prices(conn, data.FX_TICKER, pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close,
                                                          "Volume": 0}, index=idx))
    assert abs(data.fx_rate(conn, "USD", pd.Timestamp("2026-10-15")) - 1 / 1.00) < 1e-9
    assert abs(data.fx_rate(conn, "USD", idx[2]) - 1 / 1.10) < 1e-9
    assert abs(data.fx_rate(conn, "USD") - 1 / 1.20) < 1e-9
