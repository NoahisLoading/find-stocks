import pandas as pd

from find_stocks import runde17


def test_history_file_loads_and_has_full_lists():
    hist = runde17.load_history()
    sets = runde17.snapshot_sets(hist)
    mid, small = sets["us_mid"], sets["us_small"]
    assert mid[0][0] < pd.Timestamp("2011-06-01") and len(mid) > 50
    assert small[0][0] < pd.Timestamp("2019-06-01")
    assert all(380 <= len(s) <= 420 for _, s in mid)
    assert all(570 <= len(s) <= 730 for _, s in small)
    # S&P 600 aus der S&P-1000-Zeit enthält keine S&P-400-Werte derselben Zeit
    d, s600 = small[0]
    s400 = [m for dd, m in mid if dd <= d][-1]
    assert not (s600 & s400)


def test_member_series_from_snapshots():
    snaps = [(pd.Timestamp("2020-01-01"), {"A", "B"}), (pd.Timestamp("2020-04-01"), {"B", "C"}),
             (pd.Timestamp("2020-07-01"), {"A", "C"})]
    idx = pd.bdate_range("2019-12-01", "2020-09-30")
    a = runde17.member_series(snaps, idx, "A")
    assert not a[pd.Timestamp("2019-12-31")]
    assert a[pd.Timestamp("2020-02-03")] and not a[pd.Timestamp("2020-05-01")] and a[pd.Timestamp("2020-08-03")]
    c = runde17.member_series(snaps, idx, "C")
    assert not c[pd.Timestamp("2020-03-31")] and c[pd.Timestamp("2020-04-01")] and c.iloc[-1]
