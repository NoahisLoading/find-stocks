import numpy as np
import pandas as pd

from find_stocks import fees
from find_stocks import runde27 as r27


def _ins(rows):
    return pd.DataFrame([{"ISSUERTRADINGSYMBOL": t, "RPTOWNER_RELATIONSHIP": rel, "RPTOWNER_TITLE": title,
                          "TRANS_SHARES": sh, "TRANS_PRICEPERSHARE": px, "FILING_DATE": pd.Timestamp(d),
                          "RPTOWNERCIK": o} for t, rel, title, sh, px, d, o in rows])


def test_insider_einzel_und_abstand():
    df = _ins([("ABC", "Director", "", 1000, 30, "2015-01-05", 1),
               ("ABC", "Director", "", 1000, 30, "2015-03-01", 2),     # innerhalb 6 Monate: kein neues Signal
               ("ABC", "TenPercentOwner", "", 99999, 30, "2016-01-05", 3),   # kein Organ
               ("XYZ", "Officer", "VP", 100, 30, "2015-01-05", 4)])   # zu klein
    ev = r27.insider_events(df, "I1_kauf")
    assert list(ev["ticker"]) == ["ABC"]
    assert ev["datum"].iloc[0] == pd.Timestamp("2015-01-05")


def test_insider_gruppe_braucht_drei_personen():
    rows = [("ABC", "Director", "", 1000, 20, f"2015-01-{d:02d}", o) for d, o in ((5, 1), (10, 2), (20, 3))]
    ev = r27.insider_events(_ins(rows), "I2_gruppe")
    assert list(ev["datum"]) == [pd.Timestamp("2015-01-20")]
    ev2 = r27.insider_events(_ins(rows[:2]), "I2_gruppe")
    assert ev2.empty


def test_insider_chef():
    df = _ins([("ABC", "Officer", "Chief Executive Officer", 5000, 30, "2015-01-05", 1),
               ("XYZ", "Officer", "VP Sales", 5000, 30, "2015-01-05", 2)])
    assert list(r27.insider_events(df, "I3_chef")["ticker"]) == ["ABC"]


def _q():
    return pd.DataFrame([
        {"manager": "A", "PERIODOFREPORT": pd.Timestamp("2015-03-31"), "FILING_DATE": pd.Timestamp("2015-05-15"), "ticker": "X", "gewicht": 0.9},
        {"manager": "A", "PERIODOFREPORT": pd.Timestamp("2015-06-30"), "FILING_DATE": pd.Timestamp("2015-08-14"), "ticker": "X", "gewicht": 0.8},
        {"manager": "A", "PERIODOFREPORT": pd.Timestamp("2015-06-30"), "FILING_DATE": pd.Timestamp("2015-08-14"), "ticker": "Y", "gewicht": 0.2},
        {"manager": "B", "PERIODOFREPORT": pd.Timestamp("2015-06-30"), "FILING_DATE": pd.Timestamp("2015-08-10"), "ticker": "Y", "gewicht": 1.0},
        {"manager": "C", "PERIODOFREPORT": pd.Timestamp("2015-06-30"), "FILING_DATE": pd.Timestamp("2015-08-12"), "ticker": "Y", "gewicht": 1.0},
    ])


def test_guru_neu_und_mehrere():
    s1 = r27.guru_events(_q(), "S1_neu")
    assert list(zip(s1["manager"], s1["ticker"])) == [("A", "Y")]
    s2 = r27.guru_events(_q(), "S2_mehrere")
    assert list(s2["ticker"]) == ["Y"] and s2["datum"].iloc[0] == pd.Timestamp("2015-08-14")
    s3 = r27.guru_events(_q(), "S3_top3")
    assert s3[(s3.manager == "A") & (s3.ticker == "X")]["bis"].iloc[0] == pd.Timestamp("2015-08-14")


def test_trade_kauft_nach_meldetag():
    idx = pd.bdate_range("2015-01-01", periods=300)
    px = pd.Series(np.linspace(10, 20, 300), index=idx)
    df = pd.DataFrame({"Open": px, "High": px, "Low": px, "Close": px, "Volume": 1})
    ev = pd.DataFrame({"ticker": ["ABC"], "datum": [idx[10]]})
    res = r27.trades_from_events(ev, {"ABC": df}, {"ABC": "us"}, df, fees.model("tr", "bestpreis"), 50)
    assert res[0].entry_day == idx[11] and res[0].exit_day == idx[61]
    assert abs(res[0].bench_pct - res[0].gross_pct) < 1e-9
