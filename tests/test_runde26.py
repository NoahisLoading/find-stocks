import numpy as np
import pandas as pd
import pytest

from find_stocks import runde26 as r26


def test_gewichte():
    assert r26.gewichte("H2_lebenszyklus", 360)[:120].sum() == 120
    assert r26.gewichte("H2_lebenszyklus", 360)[120:].sum() == 0
    assert r26.gewichte("H3_haelfte", 10).tolist() == [0.5] * 10


def test_sparplan_ohne_rendite():
    idx = pd.date_range("1990-01-31", periods=24, freq="ME")
    r = pd.DataFrame({"x1": 0.0, "x2": 0.0}, index=idx)
    res = r26.sparplan(r, r26.gewichte("H1_voll", 24))
    assert res["endwert"] == pytest.approx(50 * 24)


def test_taeglich_parser(tmp_path):
    (tmp_path / "F-F_Research_Data_Factors_daily.csv").write_text(
        "head\n,Mkt-RF,SMB,HML,RF\n19260701,    0.10,   -0.25,   -0.27,    0.01\n19260702,    0.45,   -0.33,   -0.06,    0.01\n")
    m = r26.reihen_a_taeglich(tmp_path)
    assert len(m) == 1 and m["x2"].iloc[0] > m["x1"].iloc[0]
