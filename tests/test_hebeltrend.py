import sqlite3
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from find_stocks import hebeltrend as ht


def _reihen(end="2027-04-15", drift=0.0004):
    idx = pd.bdate_range("2025-01-02", end)
    welt = pd.Series(100 * (1 + drift) ** np.arange(len(idx)), index=idx)
    anl = pd.Series(100 * 1.0001 ** np.arange(len(idx)), index=idx)
    zins = pd.Series(4.0, index=idx)
    return ht.monatsreihen(welt, anl, zins)


def test_laufender_monat_zaehlt_nicht():
    r = _reihen("2027-04-15")
    assert r.index[-1] == pd.Timestamp("2027-03-31")
    assert set(r.columns) == {"kurs", "w", "x2", "b"}


def test_steigender_markt_gibt_vollen_anteil_und_friert_ein():
    conn = sqlite3.connect(":memory:")
    r = _reihen()
    info = ht.update(conn, log=lambda *_: None, now=datetime(2027, 4, 15), reihen=r)
    assert info["aktuell"]["anteil"] == 1.0
    monate = [x["monat"] for x in ht._rows(conn)]
    assert monate[0] == ht.START and "2026-12" not in monate
    # fallender Markt danach ändert alte Monate nicht
    r2 = _reihen("2027-05-15", drift=-0.01)
    ht.update(conn, log=lambda *_: None, reihen=r2)
    assert all(x["anteil"] == 1.0 for x in ht._rows(conn) if x["monat"] <= "2027-03")


def test_fallender_markt_geht_in_anleihen():
    idx = pd.bdate_range("2025-01-02", "2027-02-15")
    welt = pd.Series(100 * 0.9995 ** np.arange(len(idx)), index=idx)
    anl = pd.Series(100.0, index=idx)
    r = ht.monatsreihen(welt, anl, pd.Series(4.0, index=idx))
    a = ht.anteil_fuer(r["kurs"], r.index[-1])
    assert a is not None and a[0] == 0.0


def test_kosten_bei_aenderung_des_anteils():
    idx = pd.date_range("2027-01-31", periods=2, freq="ME")
    r = pd.DataFrame({"kurs": 100.0, "w": 0.01, "x2": 0.02, "b": 0.0}, index=idx)
    m = ht.vergleich_monate([{"monat": "2027-01", "anteil": 1.0}, {"monat": "2027-02", "anteil": 0.5}], r)
    assert m[0]["mix"] == pytest.approx(0.02)
    assert m[1]["mix"] == pytest.approx(0.5 * 0.02 - ht.COST * 0.5)


def test_urteil_stufen():
    assert ht.urteil(0, None, None, None, None, date(2027, 1, 5))["stufe"] == "zu früh"
    assert ht.urteil(14, 20.0, 10.0, -30, -20, date(2028, 3, 1))["stufe"] == "Zwischenstand"
    assert ht.urteil(48, 90.0, 60.0, -40, -30, date(2031, 2, 1))["stufe"] == "hält"
    assert ht.urteil(48, 40.0, 60.0, -40, -30, date(2031, 2, 1))["stufe"] == "hält nicht"
