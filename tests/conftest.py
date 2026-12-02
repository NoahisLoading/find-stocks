import numpy as np
import pandas as pd
import pytest

from find_stocks import config, db


def make_prices(n=600, drift=0.0, vol=0.015, start=100.0, seed=0, volume=2_000_000, end=None):
    rng = np.random.default_rng(seed)
    rets = rng.normal(drift, vol, n)
    close = start * np.exp(np.cumsum(rets))
    open_ = np.concatenate([[start], close[:-1]]) * (1 + rng.normal(0, vol / 4, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, vol / 2, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, vol / 2, n)))
    idx = pd.bdate_range(end=end or pd.Timestamp.today().normalize(), periods=n)
    return pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close,
                         "Volume": np.full(n, float(volume))}, index=idx)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FIND_STOCKS_HOME", str(tmp_path))
    config.settings.cache_clear()
    config.brokers.cache_clear()
    yield tmp_path
    config.settings.cache_clear()
    config.brokers.cache_clear()


@pytest.fixture
def conn(home):
    c = db.connect(home / "test.db")
    yield c
    c.close()
