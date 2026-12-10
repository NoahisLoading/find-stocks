"""Runde 24: Kell-Regeln und Warnzeichen."""
import numpy as np
import pandas as pd

from find_stocks import depotsim, edgar, fees, runde24
from find_stocks.indicators import features
from tests.conftest import make_prices


def _arr(*xs):
    return [np.array(x, dtype=float) for x in xs]


def test_exit_path_stop_with_gap_uses_open():
    opn, high, low, close = _arr([10, 10, 8], [11, 11, 9], [9.6, 9.6, 7.5], [10.5, 10.2, 8])
    e10, e20, atr = _arr([9, 9, 9], [8, 8, 8], [1, 1, 1])
    j, px, why, part = runde24.exit_path(opn, high, low, close, e10, e20, atr, 1, 9.5, False)
    assert (j, px, why, part) == (2, 8.0, "stop", False)       # Lücke unter den Stop: Eröffnung 8, nicht 9,5


def test_exit_path_close_below_both_emas_sells_next_open():
    opn, high, low, close = _arr([10, 10, 10, 9.9], [11] * 4, [9.8] * 4, [10.5, 10.4, 9.7, 9.8])
    e10, e20, atr = _arr([10, 10, 10, 10], [9.9, 9.9, 9.9, 9.9], [1] * 4)
    j, px, why, _ = runde24.exit_path(opn, high, low, close, e10, e20, atr, 1, 9.0, False)
    assert (j, px, why) == (3, 9.9, "ema")


def test_exit_path_exhaustion_sells_half_first():
    opn, high, low, close = _arr([10, 10, 14, 13, 11], [15] * 5, [9.8, 9.8, 12, 11, 10.5],
                                 [10, 14, 13, 11, 11])
    e10, e20, atr = _arr([10, 10, 11, 12, 12], [9.5, 9.5, 10, 11.5, 11.5], [1] * 5)
    j, px, why, part = runde24.exit_path(opn, high, low, close, e10, e20, atr, 1, 9.0, True)
    # Tag 1: Schluss 14 ≥ 10 + 3 → Hälfte zu 14 (Eröffnung Tag 2); Tag 3: Schluss 11 unter beiden → Rest zu 11
    assert part and why == "ema" and j == 4 and px == (14 + 11) / 2
    j2, px2, _, part2 = runde24.exit_path(opn, high, low, close, e10, e20, atr, 1, 9.0, False)
    assert not part2 and px2 == 11


def test_base_break_needs_tight_base_and_volume():
    df = make_prices(n=400, drift=0.001, vol=0.004, seed=1)
    i = 350
    df.iloc[i, df.columns.get_loc("Close")] = df["High"].iloc[i - 15:i].max() * 1.03
    df.iloc[i, df.columns.get_loc("High")] = df["Close"].iloc[i] * 1.005
    k = runde24.kell_frame(df, features(df))
    assert not k["base"].iloc[i]                    # ohne Volumen kein Signal
    df.iloc[i, df.columns.get_loc("Volume")] *= 3
    k = runde24.kell_frame(df, features(df))
    assert k["base"].iloc[i]


def test_kell_trades_one_position_and_stop_distance(home):
    df = make_prices(n=900, drift=0.001, vol=0.02, seed=5)
    rng = np.random.default_rng(1)
    df["Volume"] = df["Volume"] * rng.uniform(0.5, 2.5, len(df))
    bench = {"us": make_prices(n=900, drift=0.0003, seed=6)}
    stops = {}
    res = runde24.kell_trades({"AAA": df}, {"AAA": "us"}, bench, fees.model("tr", "bestpreis"), 530.0,
                              "K3_kell_voll", stops=stops)
    assert res
    for a, b in zip(res, res[1:]):
        assert b.entry_day > a.exit_day
    assert all((r.ticker, r.entry_day) in stops and stops[(r.ticker, r.entry_day)] > 0 for r in res)
    assert all(abs(r.net_pct - (r.gross_pct - r.cost_pct)) < 1e-9 for r in res)
    fn = runde24.risk_size_fn(stops)
    assert all(0 < fn(r) <= 1 / 3 for r in res)


def test_trade_size_fn_overrides_slots():
    cfg = depotsim.DepotConfig(capital=1000, slots=3, trade_size_fn=lambda r: 0.5)
    assert cfg.trade_size_fn(None) == 0.5


def _f(item, start, end, val, filed, concept=None):
    names = edgar.CONCEPTS.get(item) or (edgar.EXTRA[item][2] if item in edgar.EXTRA else runde24.LOCAL_FLOWS[item])
    return {"ticker": "AAA", "item": item, "concept": concept or names[0], "start": start, "end": end, "val": val,
            "filed": filed}


def test_warn_metrics_flags():
    y0, y1 = ("2018-01-01", "2018-12-31"), ("2019-01-01", "2019-12-31")
    rows = [_f("rev", *y0, 1000, "2019-02-20"),
            _f("rev", *y1, 1010, "2020-02-20"),     # +1 % → Warnung Wachstum
            _f("gp", *y1, 80, "2020-02-20"),        # 7,9 % → Warnung Bruttomarge
            _f("ni", *y1, 20, "2020-02-20"),        # 2 % Nettomarge → keine Warnung
            _f("ocf", *y1, 10, "2020-02-20"),       # Gewinn > Cashflow → Warnung
            _f("opinc", *y1, 25, "2020-02-20"),
            _f("dep", *y1, 10, "2020-02-20"),       # EBITDA 35 / 1010 = 3,5 % → keine Warnung
            _f("interest", *y1, 20, "2020-02-20")]  # 25 / 20 = 1,25 → Warnung
    m = runde24.warn_metrics(pd.DataFrame(rows)).set_index("known")
    r = m.loc[pd.Timestamp("2020-02-20")]
    assert r["w_umsatzwachstum"] == 1 and r["w_bruttomarge"] == 1 and r["w_gewinn_ueber_cashflow"] == 1
    assert r["w_nettomarge"] == 0 and r["w_ebitda_marge"] == 0 and r["w_zinsdeckung"] == 1
    assert r["warnungen"] == 4 and r["geprueft"] == 6
    idx = pd.bdate_range("2020-01-01", "2020-12-31")
    D = runde24.warn_daily(m.reset_index(), idx, ["AAA", "BANK"], {"AAA": "Technology", "BANK": "Financial Services"})
    assert D["warnungen"]["AAA"][:"2020-02-20"].isna().all() and D["warnungen"]["AAA"]["2020-02-21"] == 4
    assert D["warnungen"]["BANK"].isna().all()
    blk = runde24.block_frame(D["warnungen"], 2)
    assert blk["AAA"]["2020-03-02"] == -1 and blk["AAA"]["2020-01-02"] == 1


def test_no_interest_is_no_warning():
    y1 = ("2019-01-01", "2019-12-31")
    rows = [_f("rev", *y1, 1000, "2020-02-20"), _f("opinc", *y1, 100, "2020-02-20")]
    m = runde24.warn_metrics(pd.DataFrame(rows))
    assert m["w_zinsdeckung"].iloc[0] == 0
