"""Trailing Take-Profit (Runde 8): Erweiterung von backtest.simulate, Standardverhalten unverändert."""
import copy

import numpy as np
import pandas as pd
import pytest

from find_stocks import backtest, config
from find_stocks.indicators import features


def _up_then_down(n=420, top=360):
    up = np.linspace(100, 200, top)
    down = np.linspace(200, 120, n - top)
    close = pd.Series(np.concatenate([up, down]), index=pd.bdate_range("2020-01-01", periods=n))
    return pd.DataFrame({"Open": close, "High": close * 1.005, "Low": close * 0.995, "Close": close, "Volume": 1e6})


@pytest.fixture
def mittel():
    s = config.settings()
    backup = copy.deepcopy(s["horizons"]["mittel"])
    yield s["horizons"]["mittel"]
    s["horizons"]["mittel"] = backup


def test_trailing_tp_sells_after_target_and_keeps_gain(mittel):
    df = _up_then_down()
    f = features(df)
    rank = np.full(len(df), 0.95)
    i = 270
    base = backtest.simulate(df, f, i, "long", "mittel", rank=rank)
    mittel.update({"tp_trail_r": 1.0, "tp_trail_k": 2.0})
    tt = backtest.simulate(df, f, i, "long", "mittel", rank=rank)
    assert tt[2] == "Trailing-Ziel" and not tt[3]
    assert tt[0] < base[0] and tt[1] > base[1]


def test_trailing_tp_partial_marks_half_sale(mittel):
    df = _up_then_down()
    f = features(df)
    rank = np.full(len(df), 0.95)
    mittel.update({"tp_trail_r": 1.0, "tp_trail_k": 2.0, "tp_trail_partial": True})
    days, ret, reason, partial = backtest.simulate(df, f, 270, "long", "mittel", rank=rank)
    assert partial and reason == "Trailing-Ziel"


def test_default_settings_have_no_trailing_tp():
    for hz in config.settings()["horizons"].values():
        assert "tp_trail_r" not in hz
