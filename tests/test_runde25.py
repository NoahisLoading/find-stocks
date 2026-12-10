import numpy as np
import pandas as pd
import pytest

from find_stocks import runde25 as r25


def _daten(n=60):
    idx = pd.date_range("2000-01-31", periods=n, freq="ME")
    return pd.DataFrame({"w": 0.005, "scv": 0.0, "value": 0.002, "mom": 0.01, "quality": 0.004}, index=idx)


def test_signal_nutzt_nur_vergangenheit():
    r = _daten()
    r.loc[r.index[20], "scv"] = 5.0   # Sprung im Monat 20
    z = r25.ziele(r, "R1_top1")
    assert z.index[0] == r.index[12]
    assert z.loc[r.index[20], "scv"] == 0      # im Sprungmonat noch nicht gehalten
    assert z.loc[r.index[21], "scv"] == 1      # erst danach


def test_r2_bleibt_in_welt_wenn_kein_faktor_besser():
    r = _daten()
    r["mom"] = 0.001
    z = r25.ziele(r, "R2_top1_welt")
    assert (z["w"] == 1).all()
    z3 = r25.ziele(r, "R3_positiv")
    assert (z3["w"] == 1).all()


def test_r3_verteilt_gleich():
    r = _daten()
    r["quality"] = 0.008
    z = r25.ziele(r, "R3_positiv")
    assert z.iloc[0]["mom"] == pytest.approx(0.5)
    assert z.iloc[0]["quality"] == pytest.approx(0.5)


def test_quartal_wechselt_seltener():
    rng = np.random.default_rng(1)
    idx = pd.date_range("2000-01-31", periods=120, freq="ME")
    r = pd.DataFrame(rng.normal(0.005, 0.04, (120, 5)), index=idx, columns=["w", "scv", "value", "mom", "quality"])
    _, w1 = r25.rotation_returns(r, r25.ziele(r, "R1_top1"))
    _, w4 = r25.rotation_returns(r, r25.ziele(r, "R4_top1_quartal"))
    assert w4 <= w1


def test_sparplan_ohne_rendite_kostet_nur_wechsel():
    idx = pd.date_range("2000-01-31", periods=36, freq="ME")
    r = pd.DataFrame(0.0, index=idx, columns=["w", "scv", "value", "mom", "quality"])
    z = pd.DataFrame(0.0, index=idx, columns=r.columns)
    z["mom"] = 1.0
    res = r25.sparplan_rotation(r, z)
    assert res["orders"] == 0
    assert res["endwert"] == pytest.approx(500 * 36)
    z.iloc[18:, :] = 0.0
    z.iloc[18:, z.columns.get_loc("value")] = 1.0
    res2 = r25.sparplan_rotation(r, z)
    assert res2["orders"] == 2
    assert res2["endwert"] < 500 * 36
