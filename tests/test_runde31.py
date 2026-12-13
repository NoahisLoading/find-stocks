import numpy as np
import pandas as pd

from find_stocks import runde11, runde31


def _series(vals, start="2000-01-03"):
    return pd.Series(vals, index=pd.bdate_range(start, periods=len(vals)), dtype=float)


def test_dollar_flags_nur_mit_vortag():
    n = 400
    dxy = _series(np.r_[np.full(300, 100.0), np.full(100, 110.0)])   # Sprung +10 % am Tag 300
    spx = _series(np.linspace(100, 200, n))
    fl = runde31.dollar_flags(dxy, spx, dxy.index)
    d = dxy.index
    assert not fl.loc[d[300], "D1_dollar_6m"]          # am Sprungtag selbst noch nicht bekannt
    assert fl.loc[d[301], "D1_dollar_6m"]              # ab dem Folgetag an
    assert fl.loc[d[301], "D3_dollar_3m"]
    assert not fl["T0_trend"].any()                    # S&P steigt, nie unter MA200
    assert not fl["D4_dollar_und_trend"].any()


def test_switch_sim_liefert_sharpe():
    px = _series(100 * np.cumprod(1 + np.random.default_rng(1).normal(0.0004, 0.01, 1500)))
    rate = _series(np.full(1500, 2.0))
    r = runde11.switch_sim(px, pd.Series(False, index=px.index), rate, 1, px.index[0], px.index[-1])
    assert np.isfinite(r["sharpe"])


def test_judge_mit_sharpe():
    rows = []
    for regel, ren, dd, sh in [("kaufen_halten", 10, -50, 0.6), ("D1_dollar_6m", 9.5, -30, 0.7)]:
        for z in ("g", "h1", "h2"):
            rows.append({"regel": regel, "zeitraum": z, "rendite": ren, "rueckgang": dd, "sharpe": sh})
    for regel in runde31.TESTED[1:]:
        for z in ("g", "h1", "h2"):
            rows.append({"regel": regel, "zeitraum": z, "rendite": 5, "rueckgang": -50, "sharpe": 0.3})
    u = runde31._judge(pd.DataFrame(rows), "g", ["h1", "h2"]).set_index("regel")
    assert u.loc["D1_dollar_6m", "bestanden"]
    assert not u.loc["D2_dollar_trend", "bestanden"]
