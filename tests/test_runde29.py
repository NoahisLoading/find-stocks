import numpy as np
import pandas as pd

from find_stocks import runde29


def test_put_price_and_hedge_series():
    p = float(runde29.bs_put(100, 90, 0.25, 0.02, 0.2))
    assert 0.3 < p < 1.5          # 10 % aus dem Geld, 3 Monate, Vola 20 %
    idx = pd.bdate_range("2020-01-01", periods=300)
    spx = pd.Series(np.r_[np.full(230, 100.0), np.linspace(100, 70, 30), np.full(40, 70.0)], index=idx)  # Crash
    vix = pd.Series(25.0, index=idx)
    irx = pd.Series(1.0, index=idx)
    put = runde29.hedge_put(spx, vix, irx)
    assert put.x.sum() > 0       # Put gewinnt im schnellen Absturz
    slow = runde29.hedge_put(pd.Series(np.linspace(100, 70, 300), index=idx), vix, irx)
    assert slow.x.sum() < 0      # langsamer Rückgang (7,5 % je Quartal) erreicht den Basispreis nie
    short = runde29.hedge_short(spx, irx, runde29.h_ma200(spx))
    assert short.h.iloc[-1] == 1.0 and short.h.iloc[0] == 0.0


def test_vol_target_only_weekly_and_bounded():
    idx = pd.bdate_range("2020-01-01", periods=120)
    rng = np.random.default_rng(1)
    spx = pd.Series(100 * np.cumprod(1 + rng.normal(0, 0.03, 120)), index=idx)
    h = runde29.h_vol_target(spx)
    assert h.between(0, 1).all()
    changes = h.diff().fillna(0) != 0
    assert all(d.dayofweek == 4 for d in h.index[changes])
