"""Halteband im Depot wie im Backtest: nur an jedem 21. Handelstag nach dem Einstieg prüfen."""
from types import SimpleNamespace

import pandas as pd

from find_stocks.scanner import band_check

HZ = {"rank_exit": 0.6, "rank_check_days": 21}


def _setup(n_days: int, ranks):
    idx = pd.bdate_range("2026-01-05", periods=n_days)
    df = pd.DataFrame({"Close": 1.0}, index=idx)
    panel = SimpleNamespace(comp_rank=pd.DataFrame({"X": ranks}, index=idx))
    return df, panel, {"ticker": "X", "entry_date": idx[0].strftime("%Y-%m-%d")}


def test_vor_der_ersten_pruefung_kein_pruefwert():
    df, panel, pos = _setup(10, [0.3] * 10)  # Rang schon unter 60 %, aber erst 9 Tage gehalten
    day, rk, to_next = band_check(panel, pos, df, HZ)
    assert day is None and rk is None and to_next == 12


def test_pruefung_nimmt_rang_am_pruef_tag_nicht_den_heutigen():
    ranks = [0.95] * 22 + [0.3] * 8  # am Prüftag (Tag 21) noch 95 %, danach eingebrochen
    df, panel, pos = _setup(30, ranks)
    day, rk, to_next = band_check(panel, pos, df, HZ)
    assert day == df.index[21] and rk == 0.95 and to_next == 13


def test_pruefung_unter_grenze_am_pruef_tag():
    ranks = [0.95] * 21 + [0.4] + [0.9] * 5
    df, panel, pos = _setup(27, ranks)
    day, rk, _ = band_check(panel, pos, df, HZ)
    assert day == df.index[21] and rk == 0.4
