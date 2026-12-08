import numpy as np
import pandas as pd

from find_stocks import runde15


def _inst(vals, ends, filed=None):
    ends = pd.to_datetime(ends)
    filed = pd.to_datetime(filed) if filed is not None else ends + pd.Timedelta(days=30)
    return pd.DataFrame({"filed": filed, "end": ends, "val": vals})


def test_split_adjust_rechnet_auf_heutige_basis():
    s = _inst([100.0, 99.0, 396.0, 395.0], ["2020-03-31", "2020-06-30", "2020-09-30", "2020-12-31"])
    out = runde15.split_adjust(s)
    assert np.allclose(out["val"], [400.0, 396.0, 396.0, 395.0])


def test_split_adjust_laesst_fusion_stehen():
    # +55 % durch eine Übernahme mit Aktien: kein runder Faktor -> kein Split
    s = _inst([100.0, 155.0], ["2020-03-31", "2020-06-30"])
    assert np.allclose(runde15.split_adjust(s)["val"], [100.0, 155.0])


def test_sue_braucht_vier_quartale_und_ist_standardisiert():
    ends = pd.date_range("2018-03-31", periods=8, freq="QE")
    ttm = pd.DataFrame({"filed": ends + pd.Timedelta(days=35), "end": ends,
                        "ttm": [100, 101, 103, 102, 104, 105, 104, 120.0]})
    s = runde15.sue_series(ttm)
    assert len(s) == 3                      # erst ab dem 4. vorhandenen Vorquartalsvergleich
    assert s["sue"].iloc[-1] > 3            # Sprung von +16 bei Streuung ~1,3
    assert (s["filed"] > s["end"]).all()    # gilt erst ab Veröffentlichung


def test_market_cap_dividendenbereinigung_hebt_alte_werte():
    idx = pd.date_range("2020-01-01", periods=504, freq="B")
    close = pd.DataFrame({"A": np.full(504, 100.0)}, index=idx)
    shares = pd.DataFrame({"A": np.full(504, 10.0)}, index=idx)
    div = pd.DataFrame({"A": np.full(504, 50.0)}, index=idx)     # 5 % Rendite
    mc = runde15.market_cap(close, shares, div, {"A": 10.0}, log=lambda *_: None)
    assert mc["A"].iloc[-1] == 1000.0
    assert 1090 < mc["A"].iloc[0] < 1120                         # ~2 Jahre × 5 %
