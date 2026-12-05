import numpy as np
import pandas as pd

from find_stocks import data, portfolio, wochenbericht


def _frame(idx, close):
    return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": 1e6}, index=idx)


def test_wochenbericht_profile_against_etf(conn):
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=30)
    start = idx[10]
    data.store_prices(conn, "VWCE.DE", _frame(idx, np.linspace(100, 110, 30)))
    data.store_prices(conn, "ABC.DE", _frame(idx, np.linspace(20, 30, 30)))
    data.store_prices(conn, "OLD.DE", _frame(idx, np.linspace(50, 40, 30)))
    # Testprofil: kauft nach dem Start
    portfolio.create_profile(conn, "Haupt", 1000, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET created=? WHERE name='Haupt'", (str(start.date()) + "T19:00:00",))
    portfolio.buy(conn, "Haupt", "ABC.DE", 10, float(np.linspace(20, 30, 30)[12]), on=str(idx[12].date()))
    # echtes Depot: Position lag schon vor dem Start im Depot
    portfolio.create_profile(conn, "TR", 500, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET created=? WHERE name='TR'", (str(start.date()) + "T19:00:00",))
    portfolio.buy(conn, "TR", "OLD.DE", 2, 60.0, on=str(idx[0].date()), setup="TR-Depot: Alt")
    conn.execute("UPDATE profiles SET cash=500 WHERE name='TR'")
    portfolio.buy(conn, "TR", "ABC.DE", 1, float(np.linspace(20, 30, 30)[15]), on=str(idx[15].date()))

    rep = wochenbericht.build(conn)
    by = {r["profile"]: r for r in rep["profiles"]}
    h = by["Haupt"]
    etf = np.linspace(100, 110, 30)
    assert abs(h["etf_pct"] - (etf[-1] / etf[10] - 1) * 100) < 1e-9
    assert abs(h["value"] - (1000 - 1 + 10 * (30 - float(np.linspace(20, 30, 30)[12])))) < 0.05
    assert h["diff"] == h["value"] - h["etf_value"]
    assert h["best"]["ticker"] == "ABC.DE" and h["worst"] is None and h["week"] is None
    t = by["TR"]
    old = np.linspace(50, 40, 30)
    worst = t["worst"]
    assert worst["ticker"] == "OLD.DE"
    assert abs(worst["pnl"] - 2 * (old[-1] - old[10])) < 1e-6   # ab Schlusskurs am Starttag, nicht ab Kauf
    assert t["best"]["ticker"] == "ABC.DE"

    # Stand von vor einer Woche gespeichert -> Wochenveränderung
    conn.executescript(wochenbericht.SCHEMA)
    week_ago = (pd.Timestamp.today().normalize() - pd.Timedelta(days=7)).date().isoformat()
    conn.execute("INSERT INTO weekly_history VALUES (?,?,?,?)", (week_ago, "Haupt", 1000.0, 1000.0))
    rep = wochenbericht.build(conn)
    h = {r["profile"]: r for r in rep["profiles"]}["Haupt"]
    assert abs(h["week"]["pct"] - (h["value"] / 1000 - 1) * 100) < 1e-9
    wochenbericht.record(conn, rep)
    md = wochenbericht.markdown(rep)
    assert "| Haupt |" in md and "| TR |" in md and "erste Woche" in md
