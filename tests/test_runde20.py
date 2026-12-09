"""Runde 20: Wertreihen für Nachkaufen, Aufstocken, Halbieren und Volatilitäts-Deckel."""
import numpy as np
import pandas as pd
import pytest

from find_stocks.backtest import TradeResult
from find_stocks.runde20 import plan


def _setup(closes):
    idx = pd.bdate_range("2020-01-01", periods=len(closes))
    c = np.array(closes, dtype=float)
    df = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c}, index=idx)
    f = pd.DataFrame({"atr22": np.full(len(c), 2.5), "close": c}, index=idx)  # R = 4 × 2,5 = 10
    r = TradeResult("X", "momentum_trend", "long", "mittel", idx[0], len(c) - 2, (c[-1] / c[1] - 1) * 100, 0.0,
                    "Zeitstop", entry_day=idx[1], exit_day=idx[-1], entry_px=float(c[1]), market="de")
    return r, df, f


def test_basis_entspricht_dem_trade():
    r, df, f = _setup([100, 100, 90, 110, 120])
    p = plan("basis", r, df, f, 4.0, "atr22", {})
    assert p["gross"] == pytest.approx(0.2) and p["invested"] == 1.0


def test_verbilligen_kauft_nach_minus_halbem_r():
    # Einstieg 100, −0,5 R = 95. Schluss 94 an Tag 2 -> Kauf zur Eröffnung Tag 3 (94), Ausstieg 120
    r, df, f = _setup([100, 100, 94, 94, 120])
    p = plan("N1_verbilligen_05r", r, df, f, 4.0, "atr22", {})
    assert p["triggered"]
    assert p["gross"] == pytest.approx(0.5 * 0.2 + 0.5 * (120 / 94 - 1))


def test_verbilligen_ohne_ausloesen_haelt_reserve():
    r, df, f = _setup([100, 100, 105, 110, 120])
    p = plan("N1_verbilligen_05r", r, df, f, 4.0, "atr22", {})
    assert not p["triggered"] and p["gross"] == pytest.approx(0.5 * 0.2)


def test_halbieren_verkauft_die_haelfte():
    r, df, f = _setup([100, 100, 94, 90, 80])
    p = plan("H1_halbieren_05r", r, df, f, 4.0, "atr22", {})
    assert p["gross"] == pytest.approx(0.5 * (80 / 100 - 1) + 0.5 * (90 / 100 - 1))  # Verkauf zur Eröffnung Tag 3


def test_aufstocken_und_vol_deckel():
    r, df, f = _setup([100, 100, 111, 111, 120])
    p = plan("P1_aufstocken_1r", r, df, f, 4.0, "atr22", {})
    assert p["gross"] == pytest.approx(0.5 * 0.2 + 0.5 * (120 / 111 - 1))
    med = {"de": pd.Series(0.0125, index=df.index)}   # Aktie 2,5 % -> halbe Position
    v = plan("V1_vol_deckel", r, df, f, 4.0, "atr22", med)
    assert v["a0"] == pytest.approx(0.5) and v["gross"] == pytest.approx(0.5 * 0.2)
    assert v["path"].iloc[-1] == pytest.approx(1.1)
