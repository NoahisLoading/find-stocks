"""Runde 9: Trendfolge am 52-Wochen-Hoch, Etiketten je Markt."""
import numpy as np
import pandas as pd

from find_stocks import fees, markets, runde9
from tests.conftest import make_prices


def test_trailing_exit_rises_only_and_uses_close():
    close = np.array([100, 110, 120, 115, 108, 100, 90], dtype=float)
    atr = np.full(len(close), 2.0)
    # k=5: Stop nach dem Hoch 120 bei 110; Schluss 108 an Tag 4 liegt darunter
    assert runde9.trailing_exit(close, atr, 1, 100.0, 5.0) == 4
    # k=30: Stop 120 − 60 = 60 wird nie unterschritten
    assert runde9.trailing_exit(close, atr, 1, 100.0, 30.0) is None


def test_entry_flags_need_new_closing_high_and_uptrend():
    idx = pd.bdate_range("2020-01-01", periods=400)
    close = pd.Series(np.linspace(50, 100, 400), index=idx)
    f = pd.DataFrame({"close": close, "ma200": close.rolling(200).mean(), "ma50": close.rolling(50).mean()})
    flags = runde9.entry_flags(f)
    assert not flags[:252].any()            # ohne 252 Tage Vorlauf kein Hoch
    assert flags[300]                       # steigt stetig: jeder Tag ein neues Hoch
    f2 = f.copy()
    f2["close"] = close[::-1].to_numpy()    # fällt: nie ein neues Hoch
    assert not runde9.entry_flags(f2).any()


def test_trend_trades_one_position_at_a_time(home):
    df = make_prices(n=900, drift=0.002, vol=0.01, seed=3)
    bench = {"us": make_prices(n=900, drift=0.0005, seed=4)}
    res = runde9.trend_trades({"AAA": df}, {"AAA": "us"}, bench, fees.model("tr", "bestpreis"), 530.0, 10.0)
    assert res, "starker Aufwärtstrend muss Käufe auslösen"
    for a, b in zip(res, res[1:]):
        assert b.entry_day > a.exit_day      # nie zwei Käufe derselben Aktie gleichzeitig
    r = res[0]
    assert r.setup == runde9.SETUP and r.market == "us" and r.cost_pct > 0
    assert abs(r.net_pct - (r.gross_pct - r.cost_pct)) < 1e-9


def _verdict_inputs(alpha_halves, t, med, etf, beat, dd, etf_dd, trades=200):
    full, h1, h2 = "2012–2026", "2012–2018", "2019–2026"
    pt = pd.DataFrame([{"markt": "x", "zeitraum": full, "trades": trades, "alpha_pct": 1.0, "t_alpha": t},
                       {"markt": "x", "zeitraum": h1, "trades": trades // 2, "alpha_pct": alpha_halves[0], "t_alpha": 1},
                       {"markt": "x", "zeitraum": h2, "trades": trades // 2, "alpha_pct": alpha_halves[1], "t_alpha": 1}])
    dep = pd.DataFrame([{"markt": "x", "zeitraum": z, "median": m, "etf": e, "schlaegt_etf_pct": beat,
                         "rueckgang_median": dd, "etf_rueckgang": etf_dd}
                        for z, m, e in [(full, med[0], etf[0]), (h1, med[1], etf[1]), (h2, med[2], etf[2])]])
    return pt, dep, full, [h1, h2]


def test_label_scale():
    pt, dep, full, halves = _verdict_inputs((0.5, 0.4), 2.5, (13, 12, 15), (12, 10, 14), 70, -30, -33)
    assert runde9.label("x", pt, dep, full, halves)["stufe"] == "belastbar"
    pt, dep, full, halves = _verdict_inputs((0.5, 0.4), 2.5, (11, 12, 15), (12, 10, 14), 40, -30, -33)
    assert runde9.label("x", pt, dep, full, halves)["stufe"] == "schwach"
    pt, dep, full, halves = _verdict_inputs((0.5, -0.1), 2.5, (13, 12, 15), (12, 10, 14), 70, -30, -33)
    assert runde9.label("x", pt, dep, full, halves)["stufe"] == "nicht belegt"
    pt, dep, full, halves = _verdict_inputs((0.5, 0.4), 2.5, (13, 12, 15), (12, 10, 14), 70, -45, -33)
    assert runde9.label("x", pt, dep, full, halves)["stufe"] == "schwach"   # Rückgang zu tief


def test_chosen_variant_and_labels_file(tmp_path, monkeypatch):
    v = pd.DataFrame([{"regel": "standard", "markt": "us", "stufe": "schwach"},
                      {"regel": "TF10", "markt": "us", "stufe": "nicht belegt"},
                      {"regel": "TF6", "markt": "us", "stufe": "nicht belegt"},
                      {"regel": "TF10", "markt": "alle", "stufe": "belastbar"}])
    assert runde9.chosen_variant(v) is None          # „alle“ zählt nicht
    path = tmp_path / "ev.yaml"
    out = runde9.write_labels(v, path, "2026-12-08")
    assert out["momentum_trend"] == {"us": "schwach"} and out[runde9.SETUP] == {}
    monkeypatch.setattr(markets, "_evidence_file", lambda: path)
    assert markets.evidence("momentum_trend", "us") == "schwach"
    assert markets.evidence("momentum_trend", "jp") == "ungetestet"
    assert markets.evidence("pullback", "us") == "ungetestet"


def test_trendfolge_logs_and_freezes_entry(conn, monkeypatch):
    from datetime import date as _date
    from find_stocks import data, trendfolge
    df = make_prices(n=900, drift=0.002, vol=0.01, seed=3)
    conn.execute("INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) "
                 "VALUES ('AAA','AAA','us','USD','','sp500','2026-12-08')")
    data.store_prices(conn, "AAA", df)
    data.store_prices(conn, "SPY", make_prices(n=900, drift=0.0005, seed=4))
    conn.commit()
    start = str(df.index[0].date())
    info = trendfolge.update(conn, start=start, log=lambda *_: None)
    rows = trendfolge._rows(conn)
    assert info["neue_trades"] == len(rows) > 0
    assert all(r["signal_date"] >= start for r in rows)
    px = rows[0]["entry_px"]
    conn.execute("UPDATE tf_trades SET entry_px=? WHERE ticker=? AND signal_date=?",
                 (px * 1.01, rows[0]["ticker"], rows[0]["signal_date"]))
    conn.commit()
    assert trendfolge.update(conn, start=start, log=lambda *_: None)["neue_trades"] == 0   # nichts doppelt
    assert trendfolge._rows(conn)[0]["entry_px"] == px * 1.01                              # Kaufkurs eingefroren
    rep = trendfolge.auswertung(conn, today=_date(2026, 12, 8))
    assert rep["urteil"]["stufe"] == "zu früh" and rep["je_trade"]["trades"] == len(rows)
