import numpy as np
import pandas as pd
import pytest

from find_stocks import config
from find_stocks.exits import calibrate_k, chandelier, check_position, initial_levels, ratchet, trail_path
from find_stocks.indicators import features
from find_stocks.signals import cross_rank, detect_row, regime
from tests.conftest import make_prices


def test_levels_long_short(home):
    lv = initial_levels(100, 2, 2.5, "long", "swing")
    assert lv.stop == 95 and lv.tp1 is None and lv.tp2 is None   # Swing: kein festes Ziel, Trailing
    kv = initial_levels(100, 2, 2.0, "long", "kurz")
    assert kv.stop == 96 and kv.tp2 == 108                        # Kurz: optionales Ziel +2 R
    sv = initial_levels(100, 2, 2.0, "short", "kurz")
    assert sv.stop == 104 and sv.tp2 == 92
    mv = initial_levels(100, 2, 3, "long", "mittel")
    assert mv.tp2 is None


def test_chandelier_and_ratchet():
    assert chandelier(120, 2, 3, "long") == 114
    assert chandelier(80, 2, 3, "short") == 86
    assert ratchet(100, 95, "long") == 100
    assert ratchet(100, 95, "short") == 95


def test_calibrate_k_bounded(home):
    df = make_prices(900, drift=0.0008, vol=0.02, seed=3)
    f = features(df)
    k, n = calibrate_k(df, f, "swing", "long")
    s = config.settings()
    assert s["k_min"] <= k <= s["k_max"]
    assert n > 0


def test_calibrate_k_default_without_data(home):
    df = make_prices(260, seed=2)
    k, n = calibrate_k(df, features(df), "kurz", "long")
    assert k == config.horizon("kurz")["k_default"] or n >= 10


def _pos(**kw):
    base = {"side": "long", "horizon": "swing", "entry_date": None, "entry_price": 100.0, "stop": 95.0,
            "initial_stop": 95.0, "tp1": 110.0, "tp2": 117.5, "k": 2.5, "highest": 100.0, "lowest": 100.0,
            "tp1_done": 0}
    base.update(kw)
    return base


def _frame(rows, start="2026-01-05"):
    idx = pd.bdate_range(start, periods=len(rows))
    df = pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)
    df["Volume"] = 1e6
    return df


def test_stop_hit_with_gap(home):
    hist = make_prices(260, drift=0.001, seed=4, end=pd.Timestamp("2026-01-02"))
    df = pd.concat([hist, _frame([[100, 101, 99, 100], [92, 93, 90, 91]])])
    pos = _pos(entry_date="2026-01-05")
    res = check_position(pos, df, features(df))
    assert res[0].action == "verkaufen"
    assert res[0].price == 92  # Lücke: Eröffnung unter dem Stop


def test_position_without_stop_is_held(home):
    """Langfristige Position ohne Stop (ETF aus Sparplan) darf nicht abstürzen und kein Verkaufssignal geben."""
    hist = make_prices(260, drift=0.001, seed=4, end=pd.Timestamp("2026-01-02"))
    df = pd.concat([hist, _frame([[100, 101, 99, 100], [92, 93, 90, 91]])])
    pos = _pos(entry_date="2026-01-05", stop=None, initial_stop=None, tp1=None, tp2=None)
    res = check_position(pos, df, features(df))
    assert [r.action for r in res] == ["halten"]


def test_ensure_security_euro_exchanges(conn):
    from find_stocks import universe
    for t in ("3GOL.MI", "CW8.PA", "ASML.AS", "EUNL.DE"):
        sec = universe.ensure_security(conn, t)
        assert sec["currency"] == "EUR" and sec["market"] == "de", t
    assert universe.ensure_security(conn, "CSX")["currency"] == "USD"


def test_trailing_moves_stop_up(home):
    hist = make_prices(260, drift=0.001, seed=5, end=pd.Timestamp("2026-01-02"))
    rows = [[100 + i, 101 + i, 99.5 + i, 100.5 + i] for i in range(8)]
    df = pd.concat([hist, _frame(rows)])
    pos = _pos(entry_date="2026-01-05", tp1=None, tp2=None)
    res = check_position(pos, df, features(df))
    moves = [r for r in res if r.action == "stop_nachziehen"]
    assert moves and moves[0].new_stop > 95


def test_trail_path_matches_check_position(home):
    """Chart-Linie und Tagesprüfung müssen denselben Stop ergeben."""
    hist = make_prices(260, drift=0.001, seed=5, end=pd.Timestamp("2026-01-02"))
    rows = [[100 + i, 101 + i, 99.5 + i, 100.5 + i] for i in range(8)]
    df = pd.concat([hist, _frame(rows)])
    f = features(df)
    line, strategy, k = trail_path(df, f, "swing", 2.5, "long", "2026-01-05", 100.0, 95.0)
    assert strategy and k == 2.5
    assert line.loc[:"2026-01-02"].isna().all()
    assert (line.dropna().diff().dropna() >= 0).all()           # nur nachziehen, nie zurück
    move = [r for r in check_position(_pos(entry_date="2026-01-05", tp1=None, tp2=None), df, f)
            if r.action == "stop_nachziehen"][0]
    assert line.iloc[-1] == pytest.approx(move.new_stop, abs=1e-3)


def test_trail_path_signal_and_mittel_info(home):
    df = make_prices(300, drift=0.001, seed=3)
    f = features(df)
    line, strategy, _ = trail_path(df, f, "swing", 2.5)
    assert strategy and line.iloc[-1] < df["High"].iloc[-22:].max()
    _, strategy, k = trail_path(df, f, "mittel", 4.0)
    assert not strategy and k == 3.0                            # Mittel: kein Trailing, nur Info-Linie


def test_cross_rank():
    r = cross_rank({"a": 0.1, "b": 0.5, "c": np.nan, "d": 0.3})
    assert r["b"] == 1.0 and "c" not in r


def test_detect_long_momentum(home):
    df = make_prices(400, drift=0.003, vol=0.01, seed=6)
    f = features(df)
    sigs = detect_row("X", f.iloc[-1], f.iloc[-2], 0.95, bull=True)
    assert any(s.setup == "momentum_trend" and s.side == "long" for s in sigs)
    assert not any(s.side == "short" for s in sigs)


def test_detect_short_only_in_bear(home):
    df = make_prices(400, drift=-0.003, vol=0.01, seed=7)
    f = features(df)
    assert not detect_row("Y", f.iloc[-1], f.iloc[-2], 0.02, bull=True)
    sigs = detect_row("Y", f.iloc[-1], f.iloc[-2], 0.02, bull=False)
    assert any(s.setup == "momentum_down" for s in sigs)


def test_regime():
    up = make_prices(300, drift=0.002, seed=8)
    assert regime(up)[0] is True
    down = make_prices(300, drift=-0.002, seed=9)
    assert regime(down)[0] is False


def test_mittel_trailing_nur_mit_profil_einstellung(home):
    """Mittel-Horizont zieht nicht nach; mit trail_from_r aus dem Profil ab +x R schon (Testkunden 21. 12. 2026)."""
    hist = make_prices(260, drift=0.001, seed=5, end=pd.Timestamp("2026-01-02"))
    rows = [[100 + 3 * i, 101 + 3 * i, 99.5 + 3 * i, 100.5 + 3 * i] for i in range(10)]   # bis +27, Stop 95 → 5 R
    df = pd.concat([hist, _frame(rows)])
    pos = _pos(entry_date="2026-01-05", horizon="mittel", tp1=None, tp2=None, k=4.0)
    assert not [r for r in check_position(pos, df, features(df)) if r.action == "stop_nachziehen"]
    moves = [r for r in check_position({**pos, "trail_from_r": 2.0}, df, features(df)) if r.action == "stop_nachziehen"]
    assert moves and moves[0].new_stop > 95
    # noch nicht bei +2 R: kein Nachziehen
    assert not [r for r in check_position({**pos, "trail_from_r": 50.0}, df, features(df))
                if r.action == "stop_nachziehen"]


def test_exit_plan_aus_dem_profil(home):
    from find_stocks import scanner
    pos = {"entry_price": 100.0, "initial_stop": 90.0, "stop": 92.0, "tp1": None, "tp2": None, "side": "long"}
    out = scanner.with_exit_plan(pos, {"tp1_r": 3.0, "trail_from_r": 2.0})
    assert out["tp1"] == 130.0 and out["tp1_from_profile"] and out["trail_from_r"] == 2.0
    assert scanner.with_exit_plan(pos, {"tp1_r": None, "trail_from_r": None}) == pos
    assert scanner.with_exit_plan({**pos, "tp1": 120.0}, {"tp1_r": 3.0})["tp1"] == 120.0   # eigenes Ziel bleibt
    kern = {**pos, "stop": None, "initial_stop": None}
    assert scanner.with_exit_plan(kern, {"tp1_r": 3.0, "trail_from_r": 2.0}) == kern


def test_ausstieg_im_profil_speichern(conn):
    from find_stocks import portfolio
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    p = portfolio.update_profile(conn, "P", tp1_r="3", trail_from_r=2)
    assert p["tp1_r"] == 3.0 and p["trail_from_r"] == 2.0
    p = portfolio.update_profile(conn, "P", tp1_r=0, trail_from_r="")
    assert p["tp1_r"] is None and p["trail_from_r"] is None
    with pytest.raises(portfolio.ProfileError):
        portfolio.update_profile(conn, "P", trail_from_r=-1)
