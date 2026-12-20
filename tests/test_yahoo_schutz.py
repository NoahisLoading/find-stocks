"""Schutz vor vertauschten Yahoo-Downloads: Sperre um yf.download und Erkennung gleicher Kursreihen."""
import threading
import time

import pandas as pd
import pytest

from find_stocks import data, push
from tests.conftest import make_prices


def test_fingerprint_gleich_bei_gleicher_reihe():
    df = make_prices(60, seed=3)
    assert data.ohlcv_fingerprint(df) == data.ohlcv_fingerprint(df.copy())
    assert data.ohlcv_fingerprint(df) != data.ohlcv_fingerprint(make_prices(60, seed=4))


def test_fingerprint_ohne_umsatz_oder_leer_nicht_vergleichbar():
    df = make_prices(60, seed=3)
    df["Volume"] = 0
    assert data.ohlcv_fingerprint(df) is None
    assert data.ohlcv_fingerprint(pd.DataFrame()) is None
    assert data.ohlcv_fingerprint(None) is None


def test_vertauschte_reihen_werden_verworfen():
    a = make_prices(60, seed=1)
    frames = {"A.DE": a, "B.DE": a.copy(), "C.DE": make_prices(60, seed=2)}
    logs = []
    out = data.drop_cross_wired(frames, log=logs.append)
    assert set(out) == {"C.DE"}
    assert "A.DE" in logs[0] and "B.DE" in logs[0]


def test_devisen_ohne_umsatz_bleiben():
    fx = make_prices(60, seed=5)
    fx["Volume"] = 0
    frames = {"EURUSD=X": fx, "EURGBP=X": fx.copy()}
    assert data.drop_cross_wired(frames, log=lambda *_: None) == frames


def test_download_verwirft_gleiche_reihen(monkeypatch):
    import yfinance as yf
    a = make_prices(40, seed=7)
    raw = pd.concat({"X": a, "Y": a.copy(), "Z": make_prices(40, seed=8)}, axis=1)
    monkeypatch.setattr(yf, "download", lambda *args, **kwargs: raw)
    monkeypatch.setattr(data, "drop_running_candle", lambda tk, df, now=None: df)
    out = data.download(["X", "Y", "Z"], "2020-01-01", log=lambda *_: None)
    assert set(out) == {"Z"}


@pytest.mark.parametrize("call", ["tageslauf", "stopwaechter"])
def test_downloads_laufen_nie_gleichzeitig(monkeypatch, call):
    import yfinance as yf
    active, peak = [0], [0]
    guard = threading.Lock()

    def fake_download(*args, **kwargs):
        with guard:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with guard:
            active[0] -= 1
        return pd.DataFrame()

    monkeypatch.setattr(yf, "download", fake_download)

    def run():
        if call == "tageslauf":
            data.download(["A"], "2020-01-01", retries=1, log=lambda *_: None)
        else:
            push.intraday(["A"])

    threads = [threading.Thread(target=run) for _ in range(2)]
    threads.append(threading.Thread(target=lambda: data.download(["B"], "2020-01-01", retries=1,
                                                                 log=lambda *_: None)))
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == 1
