import os
import socket
import uuid
from urllib.parse import urlsplit

import numpy as np
import pandas as pd
import pytest

from find_stocks import config, db
from find_stocks.web import market

# --- Kein Test darf ins Netz. Kursquellen drosseln, und ein grüner Test darf nicht vom Netz abhängen. ---------------
# Viele Abrufe fangen Fehler ab, deshalb zählt schon der Versuch als Fehler des Tests (Fixture kein_netz).
_NETZ_VERSUCHE: list[str] = []
_PROXY_PORTS = {urlsplit(v).port for k, v in os.environ.items()
                if k.lower() in ("http_proxy", "https_proxy", "all_proxy") and v}


def _netz_verboten(ziel: str):
    _NETZ_VERSUCHE.append(ziel)
    raise OSError(f"Test ohne Netz: Verbindung zu {ziel} gesperrt")


@pytest.fixture(scope="session", autouse=True)
def _netzsperre():
    mp = pytest.MonkeyPatch()
    lokal = ("127.0.0.1", "localhost", "::1", "0.0.0.0", "", None)
    connect, getaddrinfo = socket.socket.connect, socket.getaddrinfo

    def pruef_connect(self, addr):
        if isinstance(addr, tuple) and (addr[0] not in lokal or addr[1] in _PROXY_PORTS):
            _netz_verboten(f"{addr[0]}:{addr[1]}")
        return connect(self, addr)

    def pruef_dns(host, *args, **kwargs):
        if (host.decode() if isinstance(host, bytes) else host) not in lokal:
            _netz_verboten(str(host))
        return getaddrinfo(host, *args, **kwargs)

    mp.setattr(socket.socket, "connect", pruef_connect)
    mp.setattr(socket, "getaddrinfo", pruef_dns)
    # yfinance lädt über curl_cffi (C-Bibliothek) an Pythons socket vorbei, daher dort sperren
    import curl_cffi
    mp.setattr(curl_cffi.Curl, "perform", lambda self, *a, **k: _netz_verboten("curl_cffi (yfinance)"))
    yield
    mp.undo()


@pytest.fixture(autouse=True)
def kein_netz():
    """Schlägt fehl, wenn der Test eine Verbindung nach draußen versucht hat, auch wenn der Code den Fehler schluckt."""
    _NETZ_VERSUCHE.clear()
    yield _NETZ_VERSUCHE
    versuche = sorted(set(_NETZ_VERSUCHE))
    _NETZ_VERSUCHE.clear()
    assert not versuche, f"Test wollte ins Netz: {versuche}. Abruf mocken (z. B. Fixture ohne_yahoo)."


@pytest.fixture
def ohne_yahoo(monkeypatch):
    """Yahoo nicht erreichbar: jeder yfinance-Abruf scheitert sofort, wie bei einem Ausfall."""
    import yfinance as yf

    def aus(*_a, **_k):
        raise OSError("Yahoo nicht erreichbar (Test)")

    for name in ("download", "Ticker", "Search"):
        monkeypatch.setattr(yf, name, aus)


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
    # Renditen und Risiko merkt sich der Prozess 15 Minuten je letztem Kurstag, nicht je Datenbank. In der App gibt es
    # nur eine, im Test bekäme die zweite Datenbank mit demselben letzten Kurstag sonst die Werte der ersten.
    for speicher in (market._CACHE, market._RCACHE):
        speicher.update(t=0.0, key=None, val=None)
    market._SQL_CACHE.clear()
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
