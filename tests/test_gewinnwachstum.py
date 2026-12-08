from datetime import date

import numpy as np
import pandas as pd

from find_stocks import data, wochenbericht
from find_stocks import gewinnwachstum as gw
from find_stocks.backtest import TradeResult


def _t(tk, sig, days, net, exit_day, reason="Stop", px=100.0):
    sig = pd.Timestamp(sig)
    entry = sig + pd.offsets.BDay(1)
    return TradeResult(tk, "momentum_trend", "long", "mittel", sig, days, net + 0.5, net, reason, 0.5, 0.0, 90.0,
                       "us", 0.2, entry, pd.Timestamp(exit_day), px, "mittel")


def _frame(idx, close):
    return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": 1e6}, index=idx)


def test_protokoll_friert_einstieg_ein_und_verwirft_nur_offene(conn):
    last = {"AAA": pd.Timestamp("2027-01-29"), "BBB": pd.Timestamp("2027-01-29")}
    run1 = [_t("AAA", "2027-01-04", 10, 5.0, "2027-01-19"),
            _t("BBB", "2027-01-11", 13, 2.0, "2027-01-29", reason="Zeitstop", px=50.0)]
    _, opened, n = gw.protokoll(conn, "F3", run1, last, 120, "2027-01-29T23:00:00")
    assert n == 2 and opened == {"BBB"}
    st = dict(conn.execute("SELECT ticker, status FROM gw_trades").fetchall())
    assert st == {"AAA": "beendet", "BBB": "offen"}
    # zweiter Tag: AAA mit anderem Ergebnis (bleibt beendet wie gespeichert), BBB mit anderem Kaufkurs (bleibt)
    run2 = [_t("AAA", "2027-01-04", 10, -3.0, "2027-01-19"),
            _t("BBB", "2027-01-11", 14, 4.0, "2027-02-01", reason="Ziel", px=55.0)]
    last2 = {k: pd.Timestamp("2027-02-01") for k in last}
    _, opened, n = gw.protokoll(conn, "F3", run2, last2, 120, "2027-02-01T23:00:00")
    assert n == 0 and opened == set()
    rows = {r[0]: r[1:] for r in conn.execute("SELECT ticker, net_pct, entry_px, status FROM gw_trades")}
    assert rows["AAA"] == (5.0, 100.0, "beendet")
    assert rows["BBB"] == (4.0, 50.0, "beendet")
    # offener Trade, den die Regel nicht mehr ergibt: bleibt stehen, zählt nicht
    gw.protokoll(conn, "F3", [_t("CCC", "2027-02-01", 1, 1.0, "2027-02-02", reason="Zeitstop")],
                 {"CCC": pd.Timestamp("2027-02-02")}, 120, "2027-02-02T23:00:00")
    gw.protokoll(conn, "F3", [], {}, 120, "2027-02-03T23:00:00")
    assert conn.execute("SELECT verworfen FROM gw_trades WHERE ticker='CCC'").fetchone()[0] == "2027-02-03"
    assert [r["ticker"] for r in gw._rows(conn, "F3")] == ["AAA", "BBB"]


def test_je_trade_in_euro_gegen_etf():
    idx = pd.bdate_range("2027-01-01", periods=30)
    etf = pd.Series(np.linspace(100, 103, 30), index=idx)
    fx = pd.Series(1.10, index=idx)
    fx.iloc[-10:] = 1.00          # Dollar wird teurer: US-Gewinn in Euro größer
    rows = [{"ticker": "AAA", "signal_date": str(idx[1].date()), "entry_date": str(idx[2].date()),
             "exit_date": str(idx[-1].date()), "status": "beendet", "reason": "Ziel", "net_pct": 10.0, "market": "us"}]
    summ, trades = gw._per_trade(rows, etf, fx, idx[-1])
    exp = (1.10 * 1.10 / 1.00 - 1) * 100
    assert abs(trades[0]["netto_eur_pct"] - exp) < 0.01
    e = (etf.iloc[-1] / etf.asof(idx[2] - pd.Timedelta(days=1)) - 1) * 100
    assert abs(trades[0]["etf_pct"] - e) < 0.01
    assert summ["beendet"] == 1 and summ["t_vorsprung"] is None


def test_urteil_erst_nach_pruefdatum_und_genug_trades():
    def rep(n, f3_dep, b_dep, etf_dep, vor, paired):
        v = lambda dep, n: {"je_trade": {"beendet": n, "avg_vorsprung_pct": vor},
                            "depot": {"rendite_pct": dep, "etf_rendite_pct": etf_dep}}
        return {"varianten": {"F3": v(f3_dep, n), "basis": v(b_dep, n)}, "gepaart": {"diff_pct": paired}}
    assert gw.urteil(rep(50, 20, 10, 5, 1, 1), date(2027, 3, 1))["stufe"] == "zu früh"
    assert gw.urteil(rep(10, 20, 10, 5, 1, 1), date(2027, 7, 1))["stufe"] == "zu früh"
    assert gw.urteil(rep(50, 20, 10, 5, 1, 0.5), date(2027, 7, 1))["stufe"] == "hält"
    assert gw.urteil(rep(50, 1, 0, 0, 1, 0.5), date(2027, 7, 1))["stufe"] == "hält"
    assert gw.urteil(rep(50, 1, 0, None, 1, 0.5), date(2027, 7, 1))["stufe"] == "hält nicht"
    u = gw.urteil(rep(50, 20, 25, 5, 1, 0.5), date(2027, 7, 1))
    assert u["stufe"] == "hält nicht" and "Basis" in u["text"]


def test_sec_nur_woechentlich_und_nie_ohne_kontakt(conn, monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    monkeypatch.setattr(gw.edgar, "_local_ua", lambda: None)
    called = []
    monkeypatch.setattr(gw.edgar, "fetch", lambda *a, **k: called.append(1) or {"tickers": 0, "facts": 0})
    assert "keine Kontaktadresse" in gw.refresh_sec(conn, today=date(2027, 1, 10))
    conn.executescript(gw.edgar.SCHEMA)
    conn.execute("INSERT INTO sec_ciks VALUES ('AAA', 1, 'ticker', '2027-01-08')")
    assert "aktuell genug" in gw.refresh_sec(conn, today=date(2027, 1, 10))
    monkeypatch.setenv("SEC_USER_AGENT", "test kontakt")
    gw.refresh_sec(conn, today=date(2027, 1, 20))
    assert called == [1]


def test_auswertung_und_wochenbericht(conn):
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=40)
    data.store_prices(conn, "VWCE.DE", _frame(idx, np.linspace(100, 104, 40)))
    data.store_prices(conn, "AAA", _frame(idx, np.linspace(50, 60, 40)))
    tr = _t("AAA", str(idx[2].date()), 20, 8.0, str(idx[23].date()), reason="Ziel", px=float(np.linspace(50, 60, 40)[3]))
    gw.protokoll(conn, "F3", [tr], {"AAA": idx[-1]}, 120, "2027-01-01T23:00:00")
    rep = gw.auswertung(conn)
    assert rep["varianten"]["F3"]["je_trade"]["trades"] == 1
    assert rep["varianten"]["basis"]["je_trade"]["trades"] == 0
    assert rep["urteil"]["stufe"] == "zu früh"
    gw._state_set(conn, "auswertung", rep)
    w = wochenbericht.build(conn)
    assert "trades" not in w["gewinnwachstum"]["varianten"]["F3"]
    md = wochenbericht.markdown(w)
    assert "Beobachtung Gewinnwachstum" in md and "kein Kaufsignal" in md
