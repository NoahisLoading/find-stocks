import sqlite3
from datetime import date, datetime

import pandas as pd
import pytest

from find_stocks import faktorrotation as fr


def _kurse(end="2027-04-15", rendite=None):
    idx = pd.bdate_range("2025-06-02", end)
    rendite = rendite or {}
    closes = {}
    for t in fr.tickers():
        d = rendite.get(t, 0.0002)
        closes[t] = pd.Series(100 * (1 + d) ** pd.Series(range(len(idx))).values, index=idx, dtype=float)
    welt = pd.Series(100 * 1.0003 ** pd.Series(range(len(idx))).values, index=idx, dtype=float)
    return closes, welt


def test_laufender_monat_zaehlt_nicht():
    closes, welt = _kurse(end="2027-04-15")
    r = fr.monatsrenditen(closes, welt)
    assert r.index[-1] == pd.Timestamp("2027-03-31")
    assert set(r.columns) == {"w", "scv", "value", "mom", "quality"}


def test_wahl_nimmt_staerksten_faktor_und_friert_ein():
    conn = sqlite3.connect(":memory:")
    closes, welt = _kurse(rendite={"IS3R.DE": 0.001})
    info = fr.update(conn, log=lambda *_: None, now=datetime(2027, 4, 15), closes=closes, welt=welt)
    assert info["aktuell"]["wahl"] == "mom"
    assert info["aktuell"]["monat"] == "2027-04"
    monate = [r["monat"] for r in fr._rows(conn)]
    assert monate[0] == fr.START and "2026-12" not in monate
    # spätere Kurse mit anderem Sieger ändern alte Monate nicht
    closes2, welt2 = _kurse(rendite={"IS3S.DE": 0.003})
    fr.update(conn, log=lambda *_: None, closes=closes2, welt=welt2)
    assert all(r["wahl"] == "mom" for r in fr._rows(conn))


def test_auswertung_rechnet_spread_bei_wechsel():
    idx = pd.date_range("2027-01-31", periods=3, freq="ME")
    r = pd.DataFrame({"w": 0.01, "scv": 0.0, "value": 0.02, "mom": 0.03, "quality": 0.0}, index=idx)
    rows = [{"monat": "2027-01", "wahl": "mom"}, {"monat": "2027-02", "wahl": "mom"}, {"monat": "2027-03", "wahl": "value"}]
    m = fr.vergleich_monate(rows, r)
    assert m[1]["rotation"] == pytest.approx(0.03)
    assert m[2]["rotation"] == pytest.approx(0.02 - 2 * fr.SPREAD)
    assert m[0]["fest"] == pytest.approx(0.0125)


def test_urteil_termine():
    assert fr.urteil(0, None, None, None, date(2027, 1, 5))["stufe"] == "zu früh"
    assert fr.urteil(12, 5.0, 4.0, 3.0, date(2028, 2, 1))["stufe"] == "Zwischenstand"
    assert fr.urteil(24, 5.0, 4.0, 3.0, date(2029, 2, 1))["stufe"] == "hält"
    assert fr.urteil(24, 5.0, 6.0, 3.0, date(2029, 2, 1))["stufe"] == "hält nicht"


def test_fehlende_kurse():
    conn = sqlite3.connect(":memory:")
    closes, welt = _kurse()
    del closes["ZPRX.DE"]
    assert fr.update(conn, log=lambda *_: None, closes=closes, welt=welt)["fehlt"] == ["ZPRX.DE"]
