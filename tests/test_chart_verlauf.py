"""Ideen aus einem Beispiel-Dashboard: eigene Buchungen im Chart, Kursentwicklung im Steckbrief."""
import pandas as pd

from find_stocks import data
from find_stocks.web import server, stock
from tests.conftest import make_prices


def test_price_history_stats_periods_drawdown_volume():
    idx = pd.bdate_range(end="2026-12-11", periods=1200)
    close = pd.Series(100.0, index=idx)
    close.loc["2026-06-01":] = 80.0            # Rückgang 20 % im letzten Jahr
    close.iloc[-1] = 120.0
    vol = pd.Series(1_000.0, index=idx)
    vol.iloc[-1] = 3_000.0
    df = pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": vol})
    v = stock.price_history_stats(df)
    assert v["y1"] == 20.0 and v["ytd"] == 20.0 and v["m1"] == 50.0
    assert v["y5"] is None                      # 1200 Handelstage reichen nicht für 5 Jahre
    assert v["max_dd_1y"] == -20.0
    assert v["vol_rel"] == 3.0
    assert stock.price_history_stats(df.iloc[:1]) == {}


def test_chart_marks_own_trades_on_trading_days(home):
    conn = server._conn()
    data.store_prices(conn, "AAA", make_prices(300, end=pd.Timestamp("2026-12-11")))
    rows = [("p", "AAA", "kauf", 2, 100.0, "2026-11-28"),   # Samstag -> Montag 30. 11.
            ("p", "AAA", "dividende", 2, 0.5, "2026-12-04"),
            ("p", "AAA", "verkauf", 1, 110.0, "2026-12-14"),  # nach dem letzten Kurs -> letzter Tag
            ("p", "AAA", "kauf", 1, 90.0, "2020-01-02"),       # vor dem Zeitraum
            ("q", "AAA", "kauf", 5, 99.0, "2026-12-01")]        # anderes Profil
    for pr, tk, a, sh, px, d in rows:
        conn.execute("INSERT INTO trades (profile, ticker, side, instrument, action, shares, price, fee, date) "
                     "VALUES (?,?,'long','aktie',?,?,?,0,?)", (pr, tk, a, sh, px, d))
    conn.commit()
    ch = server.chart(conn, "AAA", 130, full=True, profile="p")
    got = [(t["action"], t["date"], t["booked"]) for t in ch["trades"]]
    assert got == [("kauf", "2026-11-30", "2026-11-28"), ("dividende", "2026-12-04", "2026-12-04"),
                   ("verkauf", "2026-12-11", "2026-12-14")]
    assert "trades" not in server.chart(conn, "AAA", 130, full=True)


def test_ratings_split_current_month():
    df = pd.DataFrame([{"period": "0m", "strongBuy": 5, "buy": 11, "hold": 9, "sell": 1, "strongSell": 1},
                       {"period": "-1m", "strongBuy": 1, "buy": 1, "hold": 1, "sell": 1, "strongSell": 1}])
    assert stock.ratings_split(df) == {"buy": 16, "hold": 9, "sell": 2}
    assert stock.ratings_split(pd.DataFrame()) is None
    assert stock.ratings_split(pd.DataFrame([{"period": "0m", "strongBuy": 0, "buy": 0, "hold": 0, "sell": 0,
                                              "strongSell": 0}])) is None
