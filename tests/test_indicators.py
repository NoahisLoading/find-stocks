import numpy as np
import pandas as pd

from find_stocks.indicators import atr, features, momentum, rsi, true_range
from tests.conftest import make_prices


def test_true_range_uses_previous_close():
    df = pd.DataFrame({"High": [10, 12], "Low": [9, 11], "Close": [9.5, 11.5], "Open": [9, 11], "Volume": [1, 1]})
    tr = true_range(df)
    assert tr.iloc[1] == 2.5  # High 12 - prev close 9.5


def test_atr_constant_range():
    n = 50
    df = pd.DataFrame({"Open": [100.0] * n, "High": [101.0] * n, "Low": [99.0] * n, "Close": [100.0] * n,
                       "Volume": [1.0] * n})
    assert abs(atr(df, 14).iloc[-1] - 2.0) < 1e-9


def test_rsi_bounds_and_trend():
    up = pd.Series(np.linspace(100, 200, 100))
    assert rsi(up, 14).iloc[-1] == 100
    df = make_prices(300, seed=1)
    r = rsi(df["Close"], 14).dropna()
    assert ((r >= 0) & (r <= 100)).all()


def test_momentum_skip():
    s = pd.Series(range(1, 301), dtype=float)
    m = momentum(s, 252, 21)
    assert abs(m.iloc[-1] - (s.iloc[-22] / s.iloc[-253] - 1)) < 1e-12


def test_features_columns():
    f = features(make_prices(400, drift=0.001))
    for col in ("ma200", "atr14", "atr22", "mom_12_1", "near_high", "vol_ratio", "turnover20", "gap_p95"):
        assert col in f.columns
    assert np.isfinite(f["ma200"].iloc[-1])
