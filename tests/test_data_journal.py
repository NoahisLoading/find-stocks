"""Datenprüfung (veraltet, Lücken, eingefroren) und Vorwärtstest der Signale nach Kosten."""
import numpy as np
import pandas as pd
import pytest

from find_stocks import data, portfolio, scanner
from tests.conftest import make_prices
from tests.test_integration import seed_universe


# ---------------- Datenprüfung ----------------

def test_quality_ok():
    df = make_prices(300, seed=1)
    assert data.quality_issue(df, df.index) is None


def test_quality_stale():
    bench = make_prices(300, seed=1)
    df = bench.iloc[:-5]
    assert "veraltet" in data.quality_issue(df, bench.index)
    # 2 Tage Rückstand (US-Kurs am Abend noch nicht da) sind erlaubt
    assert data.quality_issue(bench.iloc[:-2], bench.index) is None


def test_quality_gaps():
    bench = make_prices(300, seed=1)
    df = bench.drop(bench.index[-30:-24])   # 6 fehlende Tage in den letzten 60
    assert "Kurslücken" in data.quality_issue(df, bench.index)
    df3 = bench.drop(bench.index[-30:-27])  # 3 fehlende Tage sind noch ok
    assert data.quality_issue(df3, bench.index) is None


def test_quality_frozen():
    df = make_prices(300, seed=1)
    df.iloc[-5:, df.columns.get_loc("Close")] = 50.0
    df.iloc[-5:, df.columns.get_loc("Volume")] = 0.0
    assert "eingefroren" in data.quality_issue(df, df.index)


def test_scan_drops_stale_stock(conn):
    seed_universe(conn)
    # Eine Aktie hat seit 10 Handelstagen keine neuen Kurse
    last = conn.execute("SELECT date FROM prices WHERE ticker='T29.DE' ORDER BY date DESC LIMIT 10").fetchall()
    conn.executemany("DELETE FROM prices WHERE ticker='T29.DE' AND date=?", [(r["date"],) for r in last])
    conn.commit()
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    cands, info = scanner.scan(conn, "P", markets=["de"])
    assert "T29.DE" in info["data_issues"]
    assert info["dropped_data"] >= 1
    assert all(c.ticker != "T29.DE" for c in cands)
    # Mit --alle sichtbar, aber ohne Größe und mit Warnung
    cands, _ = scanner.scan(conn, "P", markets=["de"], show_all=True, tickers=["T29.DE"])
    for c in cands:
        assert not c.sizing_ok and any("Datenproblem" in w for w in c.warnings)


def test_data_age_warning():
    old = make_prices(100, end=pd.Timestamp("2026-11-02"))
    assert "nicht aktuell" in scanner.data_age_warning({"de": old}, today=pd.Timestamp("2026-11-20").date())
    assert scanner.data_age_warning({"de": old}, today=pd.Timestamp("2026-11-03").date()) is None


def test_price_update_batches_adjusted_series_and_keeps_incomplete_history(conn, monkeypatch):
    source = make_prices(22, start=100, seed=3)
    for ticker in ("A.DE", "B.DE"):
        data.store_prices(conn, ticker, source.iloc[:-1])
    revised = source.copy()
    revised[["Open", "High", "Low", "Close"]] *= 0.5
    downloads = []
    pauses = []

    def download(tickers, start, log):
        downloads.append(tickers)
        if len(downloads) == 1:
            return {ticker: revised.iloc[-4:] for ticker in tickers}
        return {"A.DE": revised, "B.DE": revised.drop(revised.index[3])}

    monkeypatch.setattr(data, "download", download)
    monkeypatch.setattr(data.time, "sleep", pauses.append)
    progress = []
    updated = data.update(conn, ["A.DE", "B.DE", "A.DE"], log=lambda *_: None, progress=progress.append)
    assert downloads == [["A.DE", "B.DE"], ["A.DE", "B.DE"]]
    assert pauses == [1.0] and progress == [2]
    assert updated == {"A.DE": 22}
    pd.testing.assert_frame_equal(data.load_prices(conn, "A.DE", clean=False), revised, check_names=False, check_freq=False)
    pd.testing.assert_frame_equal(data.load_prices(conn, "B.DE", clean=False), source.iloc[:-1],
                                  check_names=False, check_freq=False)


def test_view_price_update_does_not_replace_identical_cached_rows(conn, monkeypatch):
    source = make_prices(8)
    data.store_prices(conn, "A.DE", source)
    stamp = data._prices_stamp(conn)
    monkeypatch.setattr(data, "download", lambda *args, **kwargs: {"A.DE": source.copy()})
    assert data.update(conn, ["A.DE"], changed_only=True) == {"A.DE": len(source)}
    assert data._prices_stamp(conn) == stamp


# ---------------- Vorwärtstest ----------------

def _row(**kw):
    base = {"bar_date": None, "date": None, "side": "long", "horizon": "kurz", "k": 2.0}
    base.update(kw)
    return base


def _trend(n=400, seed=3, drift=0.0):
    return make_prices(n, drift=drift, vol=0.01, seed=seed, end=pd.Timestamp("2026-06-30"))


def test_evaluate_one_open_until_horizon_over():
    df = _trend()
    sig = df.index[-5].strftime("%Y-%m-%d")
    # Kurz-Horizont max. 15 Tage: nach 4 Tagen noch offen, wenn kein Stop/Zeitstop gegriffen hat
    out = scanner.evaluate_one(df, _row(bar_date=sig))
    assert out is None or out["status"] == "fertig" and out["reason"] != "Zeitstop"


def test_evaluate_one_stop_and_split_safe():
    df = _trend()
    i = 300
    df = df.copy()
    # Nach dem Signal fällt die Aktie 20 % -> Stop
    df.iloc[i + 3:, :4] = df.iloc[i + 3:, :4] * 0.8
    df.iloc[i + 1, df.columns.get_loc("Open")] = df["Close"].iloc[i]   # keine Eröffnungslücke
    row = _row(bar_date=df.index[i].strftime("%Y-%m-%d"))
    out = scanner.evaluate_one(df, row)
    assert out["status"] == "fertig" and out["reason"] == "Stop" and out["gross_pct"] < 0
    # Spätere 2:1-Split-Bereinigung der ganzen Reihe ändert das Ergebnis nicht
    split = df.copy()
    split.iloc[:, :4] = split.iloc[:, :4] / 2
    out2 = scanner.evaluate_one(split, row)
    assert out2["gross_pct"] == pytest.approx(out["gross_pct"])


def test_evaluate_one_gap_not_filled():
    df = _trend().copy()
    i = 300
    df.iloc[i + 1, df.columns.get_loc("Open")] = df["Close"].iloc[i] * 1.10   # +10 % Eröffnung
    out = scanner.evaluate_one(df, _row(bar_date=df.index[i].strftime("%Y-%m-%d")))
    assert out["status"] == "nicht_gefuellt"


def _insert(conn, ticker, bar_date, **kw):
    vals = {"date": bar_date, "ticker": ticker, "side": "long", "setup": "breakout", "horizon": "kurz",
            "entry": 1.0, "stop": 0.9, "tp1": None, "score": 50, "bar_date": bar_date, "k": 2.0, "market": "de",
            "position_eur": 200.0, "broker": "tr:bestpreis"}
    vals.update(kw)
    cols = ",".join(vals)
    conn.execute(f"INSERT INTO signal_journal ({cols}) VALUES ({','.join('?' * len(vals))})", list(vals.values()))


def test_evaluate_journal_costs_and_overlap(conn):
    df = make_prices(400, vol=0.01, seed=5, end=pd.Timestamp("2026-06-30"))
    data.store_prices(conn, "X.DE", df)
    d1, d2, d3 = (df.index[j].strftime("%Y-%m-%d") for j in (300, 302, 360))
    _insert(conn, "X.DE", d1)
    _insert(conn, "X.DE", d2)   # zwei Tage später, erster Trade läuft noch -> überlappend
    _insert(conn, "X.DE", d3)
    conn.commit()
    res = scanner.evaluate_journal(conn).sort_values("bar_date")
    done = res[res["net_pct"].notna()]
    assert len(done) >= 2
    # 200 € bei TR: 2 € Gebühren = 1 % plus Spread
    assert (done["cost_pct"] > 1.0).all()
    assert np.allclose(done["net_pct"], done["result_pct"] - done["cost_pct"])
    first, second = res.iloc[0], res.iloc[1]
    assert first["exit_date"] > d2 and first["overlap"] == 0
    assert second["overlap"] == 1          # lief noch während des ersten Trades -> zählt nicht
    assert res.iloc[2]["overlap"] == 0
    summ = scanner.journal_summary(res)
    assert summ["n"].sum() == int((done["overlap"] == 0).sum())


def test_journal_skips_repeated_signal(conn):
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    cands, _ = scanner.scan(conn, "P", markets=["de"], show_all=True)
    n = conn.execute("SELECT COUNT(*) FROM signal_journal").fetchone()[0]
    assert n == len(cands)
    # Gleiches Signal am nächsten Tag: kein zweiter Eintrag, solange der erste nicht ausgewertet ist
    conn.execute("UPDATE signal_journal SET date='2000-01-01'")
    scanner.journal(conn, cands, "tr:bestpreis")
    assert conn.execute("SELECT COUNT(*) FROM signal_journal").fetchone()[0] == n
    row = conn.execute("SELECT bar_date, broker FROM signal_journal LIMIT 1").fetchone()
    if row:
        assert row["bar_date"] and row["broker"] == "tr:bestpreis"
    # Größe nur für kaufbare Signale speichern. Gesperrte/Mini-Positionen (z. B. 4 €) liefen sonst mit
    # 50–90 % Gebührenkosten in den Vorwärtstest ein.
    for c in cands:
        r = conn.execute("SELECT position_eur FROM signal_journal WHERE ticker=? AND side=? AND setup=?",
                         (c.ticker, c.side, c.setup)).fetchone()
        if c.sizing_ok:
            assert r["position_eur"] == pytest.approx(c.position_eur)
        else:
            assert r["position_eur"] is None


def test_journal_ignores_mini_position_size(conn):
    from dataclasses import replace
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    cands, _ = scanner.scan(conn, "P", markets=["de"], show_all=True)
    assert cands
    conn.execute("DELETE FROM signal_journal")
    mini = replace(cands[0], sizing_ok=False, position_eur=4.4, sizing_note="Position 4 € < 200 €")
    scanner.journal(conn, [mini], "tr:bestpreis")
    assert conn.execute("SELECT position_eur FROM signal_journal").fetchone()["position_eur"] is None


def test_cli_journal(home, capsys):
    from find_stocks import cli, db
    c = db.connect()
    df = make_prices(400, vol=0.01, seed=5, end=pd.Timestamp("2026-06-30"))
    data.store_prices(c, "X.DE", df)
    _insert(c, "X.DE", df.index[300].strftime("%Y-%m-%d"))
    c.commit()
    c.close()
    cli.main(["journal"])
    out = capsys.readouterr().out
    assert "1 ausgewertet" in out and "Zufall" in out


@pytest.mark.parametrize("near", [False, True])
def test_earnings_half_size_only_when_near(conn, monkeypatch, near):
    """Zahlen irgendwann im Horizont: volle Größe mit Hinweis. Zahlen in den nächsten 10 Handelstagen: halbe Größe."""
    from find_stocks import news
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 100_000, "tr", "bestpreis")
    base, _ = scanner.scan(conn, "P", markets=["de"], show_all=True)
    assert base
    conn.execute("DELETE FROM signal_journal")

    def fake(c, ticker, trading_days):
        if trading_days <= 10:
            return "2026-12-10" if near else None
        return "2027-02-01"
    monkeypatch.setattr(news, "earnings_within", fake)
    cands, _ = scanner.scan(conn, "P", markets=["de"], show_all=True)
    by = {(c.ticker, c.setup): c for c in base}
    checked = [c for c in cands if c.horizon != "kurz"]
    assert checked
    for c in checked:
        text = " ".join(c.reasons)
        if near:
            assert "halbe Größe" in text and "(bald)" in text
        else:
            assert "volle Größe" in text and "(bald)" not in text
            ref = by.get((c.ticker, c.setup))
            if ref and ref.sizing_ok and c.sizing_ok:
                assert c.risk_eur == pytest.approx(ref.risk_eur, rel=0.05)


def test_journal_running_vs_index(conn):
    """Laufende Signale: Rendite ab der Eröffnung nach dem Signal, daneben der Index im selben Zeitraum."""
    df = make_prices(300, drift=0.002, vol=0.01, seed=7, end=pd.Timestamp("2026-06-30"))
    bench = make_prices(300, drift=0.0, vol=0.005, seed=8, end=pd.Timestamp("2026-06-30"))
    data.store_prices(conn, "Y.DE", df)
    data.store_prices(conn, "^GDAXI", bench)
    d = df.index[280].strftime("%Y-%m-%d")
    _insert(conn, "Y.DE", d, horizon="mittel")
    _insert(conn, "Y.DE", df.index[-1].strftime("%Y-%m-%d"), setup="pullback", horizon="mittel")  # noch kein Einstieg
    conn.commit()
    run = scanner.journal_running(conn)
    assert run["n"] == 1 and run["avg_days"] == 19
    assert run["avg_pct"] == pytest.approx((df["Close"].iloc[-1] / df["Open"].iloc[281] - 1) * 100)
    assert run["avg_bench_pct"] == pytest.approx((bench["Close"].iloc[-1] / bench["Open"].iloc[281] - 1) * 100)
    assert run["beat_rate"] in (0.0, 100.0)


def test_store_prices_drops_non_positive_for_securities(conn):
    df = make_prices(10, seed=3)
    df.iloc[:3, :4] = -2.5   # Yahoo: negative bereinigte Kurse in der frühen Historie
    assert data.store_prices(conn, "ABI.BR", df) == 7
    rate = df.copy(); rate.iloc[:, :4] = -0.5
    assert data.store_prices(conn, "FRED:ECBDFR", rate) == 10   # negative Zinsen sind echt
