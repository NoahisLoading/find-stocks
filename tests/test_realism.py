"""Vergleich mit dem Welt-ETF, Depot-Simulation mit Steuern, Marktampel und zeitpunktgenaue Indexlisten."""
import numpy as np
import pandas as pd

from find_stocks import (
    backtest,
    data,
    depotsim,
    fees,
    portfolio,
    survivorship,
    tax,
    vergleich,
)
from find_stocks.backtest import TradeResult

from .conftest import make_prices


def _line(start, end, v0, v1):
    idx = pd.bdate_range(start, end)
    return pd.Series(np.linspace(v0, v1, len(idx)), index=idx)


def test_chain_extends_backwards_and_scales():
    new = _line("2020-01-01", "2020-12-31", 50, 60)
    old = _line("2018-01-01", "2020-06-30", 10, 30)
    s, segs = vergleich.chain([("NEU", new), ("ALT", old)])
    assert s.index[0] == old.index[0] and s.index[-1] == new.index[-1]
    assert [x["ticker"] for x in segs] == ["ALT", "NEU"]
    # Übergang ohne Sprung: der letzte alte Wert ist auf den ersten neuen skaliert
    first_new = s.index.get_loc(new.index[0])
    assert abs(s.iloc[first_new - 1] / s.iloc[first_new] - 1) < 0.01
    # Rendite im alten Teil bleibt erhalten
    a, b = old.index[0], old.index[100]
    assert abs(s[b] / s[a] - old[b] / old[a]) < 1e-9


def test_etf_buy_hold_taxes_gain_above_allowance():
    s = _line("2015-01-01", "2017-12-29", 100, 200)   # vor 2018: keine Vorabpauschale
    r = vergleich.etf_buy_hold(s, 10_000, s.index[0], s.index[-1], allowance=1000, with_costs=False)
    gain = 10_000.0
    expected_tax = (gain * 0.7 - 1000) * tax.combined_rate(0)
    assert abs(r["final_pre_tax"] - 20_000) < 1
    assert abs(r["tax_paid"] - expected_tax) < 1
    assert abs(r["final_after_tax"] - (20_000 - expected_tax)) < 1
    plain = vergleich.etf_buy_hold(s, 10_000, s.index[0], s.index[-1], with_tax=False, with_costs=False)
    assert abs(plain["final_after_tax"] - 20_000) < 1


def test_etf_vorabpauschale_after_2018(home):
    s = _line("2023-01-02", "2025-06-30", 100, 130)
    r = vergleich.etf_buy_hold(s, 100_000, s.index[0], s.index[-1], allowance=0, with_costs=False)
    # Vorabpauschale 2023 (Basiszins 2,55 %) wird bezahlt, am Ende nicht noch einmal versteuert
    assert r["tax_paid"] > 0
    total_gain = 30_000.0
    assert abs(r["tax_paid"] - total_gain * 0.7 * tax.combined_rate(0)) < 50


def _trade(tk, day, days, px, gross, market="de", score=50.0, spread=0.1):
    d = pd.Timestamp(day)
    return TradeResult(tk, "momentum_trend", "long", "mittel", d - pd.Timedelta(days=1), days, gross, gross, "Zeitstop",
                       0.0, 0.0, score, market, spread, d, d + pd.Timedelta(days=int(days * 1.45)), px, "mittel")


def test_depot_sim_whole_shares_fees_and_tax(home):
    fm = fees.model("tr", "bestpreis")
    trades = [_trade("A", "2021-01-04", 60, 50.0, 100.0, score=90),   # verdoppelt sich
              _trade("TEUER", "2021-01-04", 60, 5000.0, 50.0, score=80)]   # ganzes Stück zu teuer
    cfg = depotsim.DepotConfig(capital=1600, slots=3, allowance=0, with_costs=True)
    out = depotsim.simulate(trades, {}, pd.Series(dtype=float), fm, cfg)
    assert out["trades"] == 1 and out["skipped"]["zu_teuer"] == 1
    # 1600/3 = 533 €, minus 1 € Gebühr, 50,025 € je Stück inkl. halbem Spread -> 10 Stück
    shares = 10
    basis = shares * 50 * 1.0005 + 1
    proceeds = shares * 100 * (1 - 0.0005) - 1
    pnl = proceeds - basis
    expect = 1600 - basis + proceeds - pnl * tax.combined_rate(0)
    assert abs(out["final_after_tax"] - expect) < 0.05
    assert abs(out["tax_total"] - pnl * tax.combined_rate(0)) < 0.05
    no_tax = depotsim.simulate(trades, {}, pd.Series(dtype=float), fm,
                               depotsim.DepotConfig(capital=1600, slots=3, with_tax=False))
    assert no_tax["final_after_tax"] > out["final_after_tax"]


def test_depot_sim_allowance_and_loss_pot(home):
    fm = fees.model("tr", "bestpreis")
    trades = [_trade("W", "2021-01-04", 20, 10.0, 20.0),     # Gewinn ~100 € < 1000 € Freibetrag
              _trade("L", "2021-03-01", 20, 10.0, -30.0)]    # Verlust in den Aktien-Verlusttopf
    out = depotsim.simulate(trades, {}, pd.Series(dtype=float), fm, depotsim.DepotConfig(capital=1600, slots=1))
    assert out["tax_total"] == 0


def test_depot_sim_us_trade_in_euro(home):
    fm = fees.model("tr", "bestpreis")
    fx = pd.Series([1.0, 1.25], index=pd.to_datetime(["2020-01-01", "2021-03-01"]))   # Dollar fällt um 20 %
    t = _trade("US", "2021-01-04", 50, 10.0, 0.0, market="us", spread=0.0)
    out = depotsim.simulate([t], {}, fx, fm, depotsim.DepotConfig(capital=1000, slots=1, with_tax=False))
    # Kurs in Dollar unverändert, in Euro −20 % (Kauf bei 1,00, Verkauf bei 1,25 USD je EUR)
    assert out["final_after_tax"] < 1000 * 0.81


def test_pick_trades_only_long_and_scan_horizon():
    rs = [_trade("A", "2021-01-04", 60, 50.0, 5.0)]
    rs.append(TradeResult("B", "momentum_down", "short", "mittel", pd.Timestamp("2021-01-01"), 10, 1, 1, "x"))
    k = TradeResult("C", "momentum_trend", "long", "kurz", pd.Timestamp("2021-01-01"), 10, 1, 1, "x")
    k.sig_horizon = "mittel"
    picked = depotsim.pick_trades(rs + [k], {})
    assert [r.ticker for r in picked] == ["A"]


def _bt_universe(n=8):
    data_, mk = {}, {}
    for k in range(n):
        data_[f"T{k}"] = make_prices(n=700, drift=0.001 * (k - n / 2) / 4, seed=k, volume=5_000_000)
        mk[f"T{k}"] = "us"
    return data_, mk


def test_market_light_blocks_longs_in_bear_market(home):
    data_, mk = _bt_universe()
    falling = make_prices(n=700, drift=-0.002, seed=99)       # Index die ganze Zeit unter MA200
    fm = fees.model("tr", "bestpreis")
    off = backtest.run(data_, mk, {"us": falling}, fm, 500.0, horizons=["mittel"])
    on = backtest.run(data_, mk, {"us": falling}, fm, 500.0, horizons=["mittel"], market_light=True)
    assert any(r.side == "long" for r in off)
    c = falling["Close"]
    bull = c > c.rolling(200).mean()
    longs_on = [r for r in on if r.side == "long"]
    assert len(longs_on) < len([r for r in off if r.side == "long"])
    assert all(bool(bull.asof(r.entry_date)) for r in longs_on)   # gekauft nur bei grüner Ampel
    assert all(r.entry_day is not None and r.entry_px > 0 for r in off)


def test_members_restrict_entries(home):
    data_, mk = _bt_universe()
    bench = make_prices(n=700, drift=0.0005, seed=98)
    fm = fees.model("tr", "bestpreis")
    cut = data_["T7"].index[500]
    members = {tk: pd.Series(df.index >= cut, index=df.index) for tk, df in data_.items()}
    res = backtest.run(data_, mk, {"us": bench}, fm, 500.0, horizons=["mittel"], members=members)
    assert res and all(r.entry_date >= cut for r in res)


def test_membership_intervals_from_changes():
    current = {"NEW": "2020-06-01", "OLD": "1900-01-01", "BACK": "2024-01-02"}
    changes = [
        {"date": "2020-06-01", "added": "NEW", "removed": "GONE", "reason": "Market capitalization changes."},
        {"date": "2022-03-01", "added": None, "removed": "BACK", "reason": ""},
        {"date": "2024-01-02", "added": "BACK", "removed": None, "reason": ""},
        {"date": "2015-05-05", "added": "GONE", "removed": "X", "reason": "acquired by Y"},
    ]
    iv = survivorship.intervals(current, changes, today="2026-12-01")
    assert iv["NEW"] == [["2020-06-01", None]]
    assert iv["GONE"] == [["2015-05-05", "2020-06-01"]]
    assert iv["BACK"] == [[None, "2022-03-01"], ["2024-01-02", None]]
    assert iv["OLD"] == [[None, None]]
    assert iv["X"] == [[None, "2015-05-05"]]
    info = survivorship.removed_info(changes)
    assert info["X"]["gone"] and not info["GONE"]["gone"]
    idx = pd.bdate_range("2019-01-01", "2026-01-01")
    m = survivorship.member_series(iv["BACK"], idx)
    assert m[pd.Timestamp("2021-01-04")] and not m[pd.Timestamp("2023-01-03")] and m[pd.Timestamp("2025-01-02")]


def test_valid_history_rejects_reused_tickers():
    df = make_prices(n=1500, end=pd.Timestamp("2026-11-30"))
    assert survivorship.valid_history(df, "2024-01-02", gone=False) is None          # abgestiegen, läuft weiter
    assert "neu vergeben" in survivorship.valid_history(df, "2024-01-02", gone=True)   # übernommen, läuft weiter
    late = make_prices(n=200, end=pd.Timestamp("2026-11-30"))
    assert "neu vergeben" in survivorship.valid_history(late, "2024-01-02", gone=False)
    assert survivorship.valid_history(pd.DataFrame(), "2024-01-02", gone=True) == "keine Kurse bei Yahoo"


def test_parse_wikipedia_tables():
    cols = pd.MultiIndex.from_tuples([("Effective Date", "Effective Date"), ("Added", "Ticker"), ("Added", "Security"),
                                      ("Removed", "Ticker"), ("Removed", "Security"), ("Reason", "Reason")])
    tbl = pd.DataFrame([["October 30, 2026", "OKTA", "Okta", "KVUE", "Kenvue", "Kimberly-Clark acquired Kenvue."],
                        ["March 19, 2018", "BRK.B", "Berkshire", np.nan, np.nan, "Spin-off"]], columns=cols)
    ch = survivorship.parse_changes([pd.DataFrame({"a": [1]}), tbl])
    assert ch[0] == {"date": "2026-10-30", "added": "OKTA", "removed": "KVUE", "reason": "Kimberly-Clark acquired Kenvue."}
    assert ch[1]["added"] == "BRK-B" and ch[1]["removed"] is None
    cons = pd.DataFrame({"Symbol": ["MMM", "TSLA"], "Security": ["3M", "Tesla"], "Date added": ["1957-03-04", "2020-12-21"]})
    assert survivorship.parse_added([cons]) == {"MMM": "1957-03-04", "TSLA": "2020-12-21"}


def test_depot_vs_etf_shadow_trades(conn):
    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    idx = pd.bdate_range("2026-01-02", periods=120)
    etf = pd.DataFrame({"Open": 100.0, "High": 100.0, "Low": 100.0, "Close": np.linspace(100, 110, 120), "Volume": 1e6},
                       index=idx)
    stock = etf.copy()
    stock["Close"] = np.linspace(20, 30, 120)
    data.store_prices(conn, "VWCE.DE", etf)
    data.store_prices(conn, "ABC.DE", stock)
    conn.execute("UPDATE profiles SET created='2025-12-31' WHERE name='P'")
    portfolio.buy(conn, "P", "ABC.DE", 10, 20.0, on=str(idx[0].date()), setup="momentum_trend")
    portfolio.sell(conn, "P", "ABC.DE", 25.0, on=str(idx[59].date()))
    portfolio.buy(conn, "P", "VWCE.DE", 1, 100.0, instrument="etf", on=str(idx[0].date()))   # zählt nicht
    res = vergleich.depot_vs_etf(conn, "P", today=idx[-1])
    assert len(res["trades"]) == 1
    r = res["trades"][0]
    assert abs(r["pnl"] - (50 - 2)) < 0.01          # 10 × 5 € Gewinn, 2 € Gebühren, vor Steuer
    units = 201 * (1 - 0.0005) / etf["Close"].iloc[0]
    assert abs(r["etf_pnl"] - (units * etf["Close"].iloc[59] * (1 - 0.0005) - 201)) < 1e-6
    assert r["diff"] == r["pnl"] - r["etf_pnl"]
    assert res["total"]["months"] >= 5 and res["verdict"]["level"] == "grau"
    assert res["whole"] and res["whole"]["capital"] == 2000


def test_market_light_profile_switch(conn):
    p = portfolio.create_profile(conn, "Q", 1000, "tr", "bestpreis")
    assert not p["market_light"]
    p = portfolio.update_profile(conn, "Q", market_light=1)
    assert p["market_light"] == 1


def test_scan_market_light_blocks_buys_and_journal(conn):
    from find_stocks import scanner
    from tests.test_integration import seed_universe
    seed_universe(conn)
    data.store_prices(conn, "^GDAXI", make_prices(700, drift=-0.002, vol=0.008, seed=97))   # Index unter MA200
    portfolio.create_profile(conn, "A", 10_000, "tr", "bestpreis")
    portfolio.update_profile(conn, "A", market_light=1, allow_short=0)
    cands, info = scanner.scan(conn, "A", markets=["de"], show_all=True)
    longs = [c for c in cands if c.side == "long"]
    assert longs and all(not c.sizing_ok and c.sizing_note == scanner.MARKET_LIGHT_NOTE for c in longs)
    assert info["dropped_market_light"] >= len(longs)
    n = conn.execute("SELECT COUNT(*) FROM signal_journal WHERE side='long'").fetchone()[0]
    assert n == 0   # gesperrte Käufe zählen nicht im Vorwärtstest
    portfolio.update_profile(conn, "A", market_light=0)
    cands, _ = scanner.scan(conn, "A", markets=["de"], show_all=True)
    assert not any(c.sizing_note == scanner.MARKET_LIGHT_NOTE for c in cands)
