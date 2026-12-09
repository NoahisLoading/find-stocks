import pandas as pd
import pytest

from find_stocks import runde16 as r16

SAMPLE = """This file was created by CMPT_ME_BEME_RETS using the 202610 CRSP database.
 The portfolios ...

  Average Value Weighted Returns -- Monthly
,SMALL LoBM,ME1 BM2,SMALL HiBM,BIG LoBM,ME2 BM2,BIG HiBM
199007,   1.00,   2.00,   3.00,  -1.00,   0.50,  -99.99
199008,   -2.00,   1.00,   1.50,  2.00,   0.50,   1.00

  Average Equal Weighted Returns -- Monthly
,SMALL LoBM,ME1 BM2,SMALL HiBM,BIG LoBM,ME2 BM2,BIG HiBM
199007,   9.00,   9.00,   9.00,  9.00,   9.00,   9.00
"""


def test_parse_french_nimmt_ersten_monatsblock():
    df = r16.parse_french(SAMPLE)
    assert list(df.index.strftime("%Y-%m")) == ["1990-07", "1990-08"]
    assert df["SMALL HiBM"].iloc[0] == pytest.approx(0.03)
    assert pd.isna(df["BIG HiBM"].iloc[0])


def test_sparplan_ohne_rendite_ohne_steuer():
    idx = pd.date_range("2019-01-31", periods=36, freq="ME")
    z = pd.Series(0.0, index=idx)
    res = r16.sparplan({"w": z, "f": z}, {"w": 0.8, "f": 0.2})
    assert res["irr"] == pytest.approx(0.0, abs=1e-6)
    assert res["steuer"] == pytest.approx(0.0)
    assert res["endwert"] == pytest.approx(500 * 36)


def test_sparplan_rendite_und_steuer():
    idx = pd.date_range("2010-01-31", periods=240, freq="ME")
    r = pd.Series(0.006, index=idx)   # ~7,4 % p. a.
    brutto = r16.sparplan({"w": r}, {"w": 1.0})
    assert 5.5 < brutto["irr"] < 7.4
    assert brutto["steuer"] > 0
    # gleiche Reihe zweimal = gleiches Ergebnis wie 100 % Welt
    mix = r16.sparplan({"w": r, "f": r}, {"w": 0.8, "f": 0.2})
    assert mix["irr"] == pytest.approx(brutto["irr"], abs=0.05)
    reb = r16.sparplan({"w": r, "f": r * 2}, {"w": 0.8, "f": 0.2}, rebalance=True)
    assert reb["steuer"] > 0


def test_kennzahlen():
    r = pd.Series([0.1, -0.5, 0.2], index=pd.date_range("2020-01-31", periods=3, freq="ME"))
    assert r16.maxdd(r) == pytest.approx(-50.0)
    assert r16.mix_returns(r, r).values == pytest.approx(r.values)
