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


def test_split_keeps_position_result(conn):
    """2:1-Split: aus 10 zu 100 € werden 20 zu 50 €, der Bericht zeigt kein Minus (#33)."""
    from find_stocks import corporate
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=20)
    data.store_prices(conn, "VWCE.DE", _frame(idx, np.full(20, 100.0)))
    data.store_prices(conn, "SPL.DE", _frame(idx, np.full(20, 50.0)))      # Kurse split-bereinigt
    portfolio.create_profile(conn, "S", 2000, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET created=? WHERE name='S'", (str(idx[2].date()) + "T19:00:00",))
    pos = portfolio.buy(conn, "S", "SPL.DE", 10, 100.0, on=str(idx[5].date()), fee=0)
    corporate.apply_split(conn, pos, str(idx[10].date()), 2.0)
    rep = wochenbericht.build(conn)
    s = rep["profiles"][0]
    assert s["best"]["ticker"] == "SPL.DE"
    assert abs(s["best"]["pnl"]) < 1e-6 and abs(s["best"]["pct"]) < 1e-6


def test_deposit_is_no_week_gain_and_enters_etf_later(conn):
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=30)
    etf = np.linspace(100, 130, 30)
    data.store_prices(conn, "VWCE.DE", _frame(idx, etf))
    portfolio.create_profile(conn, "D", 1000, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET created=? WHERE name='D'", (str(idx[0].date()) + "T19:00:00",))
    dep_day = idx[-3]
    conn.execute("UPDATE profiles SET capital=capital+500, cash=cash+500 WHERE name='D'")
    conn.execute("INSERT INTO deposits (profile, date, amount, source) VALUES ('D', ?, 500, 'Test')", (str(dep_day.date()),))
    conn.executescript(wochenbericht.SCHEMA)
    week_ago = (pd.Timestamp.today().normalize() - pd.Timedelta(days=7)).date().isoformat()
    conn.execute("INSERT INTO weekly_history VALUES (?,?,?,?)", (week_ago, "D", 1000.0, 1100.0))
    conn.commit()
    d = wochenbericht.build(conn)["profiles"][0]
    assert d["value"] == 1500 and d["pnl"] == 0
    assert abs(d["week"]["pnl"]) < 1e-9 and abs(d["week"]["pct"]) < 1e-9        # früher +50 %
    from find_stocks import vergleich
    cfg = vergleich.settings()
    s, f = 1 - cfg["spread_pct"] / 100, cfg["kauf_gebuehr"]
    want = 1000 * etf[-1] / etf[0] * s - f + 500 * etf[-1] / etf[-3] * s - f
    assert abs(d["etf_value"] - want) < 1e-6
