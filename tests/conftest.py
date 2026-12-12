import os
import uuid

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


# Mehrbenutzer-Umbau: Mit FIND_STOCKS_TEST_PG (Postgres-DSN, z. B. "host=127.0.0.1 port=5432 user=fs dbname=test")
# laufen alle Tests, die über db.connect gehen, gegen Postgres. Jeder Test bekommt ein eigenes leeres Schema.
PG_BASE = os.environ.get("FIND_STOCKS_TEST_PG", "").strip()


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FIND_STOCKS_HOME", str(tmp_path))
    config.settings.cache_clear()
    config.brokers.cache_clear()
    schema = None
    if PG_BASE:
        import psycopg
        schema = "t_" + uuid.uuid4().hex[:12]
        with psycopg.connect(PG_BASE, autocommit=True) as c:
            c.execute(f"CREATE SCHEMA {schema}")
        monkeypatch.setenv("FIND_STOCKS_DATABASE_URL", f"{PG_BASE} options='-csearch_path={schema} -capp.user_id=local'")
    yield tmp_path
    config.settings.cache_clear()
    config.brokers.cache_clear()
    if schema:
        import psycopg
        from find_stocks import pg
        pg.close_pool()
        with psycopg.connect(PG_BASE, autocommit=True) as c:
            c.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.fixture
def conn(home):
    c = db.connect(home / "test.db")
    yield c
    c.close()
