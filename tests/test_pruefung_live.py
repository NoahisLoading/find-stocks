"""Tests zu den Live-Regeln, angeglichen an das Getestete (Gesamtprüfung 12/2026)."""
from __future__ import annotations

from find_stocks import config, db, portfolio, scanner
from find_stocks.web import einstieg
from tests.test_integration import seed_universe


# --- 1. Kauf-Limit = Signal-Schluss + 0,5 ATR (backtest.simulate max_gap_atr) ---------------------

def test_limit_ist_getestete_grenze():
    ent = config.settings()["entry"]
    assert float(ent["limit_atr"]) == float(ent["max_gap_atr"]) == 0.5


def test_signal_limit_gleich_grenze_und_text(home):
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    cands, _ = scanner.scan(conn, "P", top=25, log=lambda *_: None)
    longs = [c for c in cands if c.side == "long" and c.entry_limit]
    assert longs
    for c in longs:
        assert abs(c.entry_limit - c.entry_max) < 1e-6
        assert "0,5 ATR über dem Signal-Schluss" in c.entry_note
        assert "Kauf zur Eröffnung" in c.entry_note
    conn.close()


def test_einstieg_urteil_ohne_zwischenstufe():
    lim = mx = 102.0
    assert einstieg.judge_signal(101.0, lim, mx, 90.0)[0] == "gut"
    assert "0,5 ATR" in einstieg.judge_signal(101.0, lim, mx, 90.0)[2]
    assert einstieg.judge_signal(102.5, lim, mx, 90.0)[0] == "zu_teuer"


# --- 2. Makro-Ampel: Monatsentscheid wie in Runde 11 ------------------------------------------------

def _ampel_db(tmp_path, end="2026-01-15", ticker="SPY", crash_from="2026-01-02"):
    import numpy as np
    import pandas as pd
    conn = db.connect(tmp_path / "t.db")
    conn.execute("CREATE TABLE IF NOT EXISTS app_state (key TEXT PRIMARY KEY, value TEXT)")
    days = pd.bdate_range("2025-01-01", end)
    up = days < pd.Timestamp(crash_from)
    px = np.where(up, np.linspace(100, 120, len(days)), 0.0)
    n_down = int((~up).sum())
    px[~up] = np.linspace(110, 80, n_down) if n_down else []
    conn.executemany(f"INSERT INTO prices (ticker,date,open,high,low,close,volume) VALUES ('{ticker}',?,?,?,?,?,0)",
                     [(d.strftime("%Y-%m-%d"), v, v, v, v) for d, v in zip(days, px)])
    months = pd.date_range("2024-01-01", "2026-01-01", freq="MS")
    vals = [4.0] * (len(months) - 3) + [4.3, 4.5, 4.6]      # Arbeitslosigkeit steigt
    conn.executemany("INSERT INTO prices (ticker,date,close,volume) VALUES ('FRED:UNRATE',?,?,0)",
                     [(m.strftime("%Y-%m-%d"), v) for m, v in zip(months, vals)])
    conn.commit()
    return conn


def test_makro_ampel_haelt_monatsentscheid(tmp_path):
    from datetime import date
    from find_stocks import makro_ampel
    conn = _ampel_db(tmp_path)
    s = makro_ampel.state(conn, today=date(2026, 1, 15))
    assert s["decided_on"] == "2025-12-31"
    assert not s["risk_off"]                       # Ende Dezember lag der Index noch über der 200-Tage-Linie
    assert s["today"]["risk_off"]                  # Tageswert nur zur Info
    assert s["next_check"] == "2026-01-30"
    assert s["index_ticker"] == "SPY"


def test_makro_ampel_entscheidet_am_monatsende_oder_danach(tmp_path):
    from datetime import date
    from find_stocks import makro_ampel
    conn = _ampel_db(tmp_path, end="2026-01-30")
    s = makro_ampel.state(conn, today=date(2026, 1, 30))
    assert s["decided_on"] == "2026-01-30" and s["risk_off"]
    assert s["next_check"] == "2026-02-27"
    conn.execute("DELETE FROM prices WHERE ticker='SPY' AND date='2026-01-30'")   # Lauf am Monatsende fehlt
    s = makro_ampel.state(conn, today=date(2026, 1, 30))
    assert s["decided_on"] == "2025-12-31"
    s = makro_ampel.state(conn, today=date(2026, 2, 2))   # erster Lauf danach entscheidet mit dem letzten Januar-Kurs
    assert s["decided_on"] == "2026-01-29" and s["risk_off"]


def test_makro_ampel_gespeicherter_entscheid_gilt(tmp_path):
    from datetime import date
    from find_stocks import makro_ampel
    conn = _ampel_db(tmp_path)
    s = makro_ampel.state(conn, today=date(2026, 1, 15))
    makro_ampel.remember(conn, {**s, "risk_off": True})   # z. B. damals mit anderem Datenstand entschieden
    assert makro_ampel.state(conn, today=date(2026, 1, 20))["risk_off"]


def test_makro_ampel_nimmt_gspc_wenn_vorhanden(tmp_path):
    from datetime import date
    from find_stocks import makro_ampel
    conn = _ampel_db(tmp_path, ticker="^GSPC")
    assert makro_ampel.pick_index(conn) == "^GSPC"
    assert makro_ampel.state(conn, today=date(2026, 1, 15))["index_ticker"] == "^GSPC"


# --- 3. Verwaltetes Profil: News-Veto und Quartalszahlen vor dem Anlegen der Aufträge -------------

def _ap(conn, monkeypatch):
    from find_stocks import autopilot
    from find_stocks.web import extras
    portfolio.create_profile(conn, "Claude", 4000, "tr", "bestpreis")
    autopilot.enable(conn, "Claude")
    monkeypatch.setattr(extras, "buy_check", lambda *a, **k: {"block": [], "warn": []})
    return autopilot


AP_CAND = {"ticker": "AAA.DE", "side": "long", "sizing_ok": True, "news_veto": False, "warnings": [], "shares": 4,
           "entry_max": 101.0, "stop": 90.0, "k": 5.0, "horizon": "mittel", "setup": "momentum_trend",
           "setup_text": "Momentum", "bar_date": "2026-12-01", "position_eur": 300, "risk_eur": 30, "reasons": []}


def test_autopilot_news_veto_vor_auftrag(conn, monkeypatch):
    import time
    ap = _ap(conn, monkeypatch)
    now = int(time.time())
    monkeypatch.setattr(ap, "_news_raw", lambda tk: [{"content": {
        "title": "Company AAA faces fraud investigation", "pubDate": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
        "provider": {"displayName": "X"}, "canonicalUrl": {"url": "https://x/1"}}, "id": "n1"}]
                        if tk == "AAA.DE" else [])
    monkeypatch.setattr(ap, "_calendar_raw", lambda tk: {})
    cands = ap.vet_candidates(conn, "Claude", [AP_CAND, {**AP_CAND, "ticker": "BBB.DE"}])
    assert cands[0]["news_veto"] and not cands[1]["news_veto"]
    ap.queue_buys(conn, "Claude", cands)
    assert [o["ticker"] for o in ap.orders(conn, "Claude")] == ["BBB.DE"]


def test_autopilot_news_fehler_kein_veto_aber_hinweis(conn, monkeypatch):
    ap = _ap(conn, monkeypatch)

    def boom(tk):
        raise OSError("kein Netz")
    monkeypatch.setattr(ap, "_news_raw", boom)
    monkeypatch.setattr(ap, "_calendar_raw", lambda tk: {})
    cands = ap.vet_candidates(conn, "Claude", [AP_CAND])
    ap.queue_buys(conn, "Claude", cands)
    o = ap.orders(conn, "Claude")
    assert len(o) == 1 and "News nicht geladen" in o[0]["note"]


def test_autopilot_news_zeitlimit(conn, monkeypatch):
    import time
    ap = _ap(conn, monkeypatch)
    monkeypatch.setattr(ap, "_news_raw", lambda tk: time.sleep(2) or [])
    monkeypatch.setattr(ap, "_calendar_raw", lambda tk: {})
    t0 = time.monotonic()
    cands = ap.vet_candidates(conn, "Claude", [AP_CAND], timeout=0.2)
    assert time.monotonic() - t0 < 1.5
    assert "News nicht geladen" in cands[0]["autopilot_hint"] and not cands[0]["news_veto"]


def test_autopilot_quartalszahlen_halbe_groesse_und_sperre(conn, monkeypatch):
    from datetime import date, timedelta
    ap = _ap(conn, monkeypatch)
    soon = date.today() + timedelta(days=3)
    monkeypatch.setattr(ap, "_news_raw", lambda tk: [])
    monkeypatch.setattr(ap, "_calendar_raw", lambda tk: {"Earnings Date": [soon]})
    cands = ap.vet_candidates(conn, "Claude", [AP_CAND, {**AP_CAND, "ticker": "KKK.DE", "horizon": "kurz"}])
    assert cands[0]["shares"] == 2 and cands[0]["position_eur"] == 150 and cands[0]["earnings"] == soon.isoformat()
    assert not cands[1]["sizing_ok"]
    ap.queue_buys(conn, "Claude", cands)
    o = ap.orders(conn, "Claude")
    assert [x["ticker"] for x in o] == ["AAA.DE"] and o[0]["shares"] == 2


# --- 4. Papier-Depot: Stop über alle Kerzen seit der letzten Prüfung ------------------------------

def _bars(conn, ticker, rows):
    from find_stocks import sql
    sql.upsert(conn, "securities", (ticker, ticker, "de", "EUR"), ("ticker", "name", "market", "currency"))
    for d, o, h, l, c in rows:
        sql.upsert(conn, "prices", (ticker, d, o, h, l, c, 1e6))
    conn.commit()


def test_stop_auf_frueherer_kerze_wird_erkannt(conn, monkeypatch):
    import pytest
    ap = _ap(conn, monkeypatch)
    _bars(conn, "AAA.DE", [("2026-12-01", 100, 101, 99, 100), ("2026-12-02", 100, 101, 99, 100)])
    pos = portfolio.buy(conn, "Claude", "AAA.DE", 3, 100.0, stop=90, on="2026-12-01", horizon="mittel")
    assert ap.check_stops(conn, "Claude") == []          # erste Prüfung: letzte Kerze, merkt sich 02.12.
    _bars(conn, "AAA.DE", [("2026-12-03", 95, 96, 85, 92), ("2026-12-04", 93, 101, 92, 100)])
    out = ap.check_stops(conn, "Claude")
    assert out and out[0]["price"] == pytest.approx(90.0)
    assert not portfolio.open_positions(conn, "Claude")
    sell = conn.execute("SELECT * FROM trades WHERE profile='Claude' AND action='verkauf'").fetchone()
    assert sell["date"] == "2026-12-03" and sell["price"] == pytest.approx(90.0)
    assert pos["id"]


def test_stop_mit_kursluecke_zur_eroeffnung(conn, monkeypatch):
    import pytest
    ap = _ap(conn, monkeypatch)
    _bars(conn, "BBB.DE", [("2026-12-01", 100, 101, 99, 100)])
    portfolio.buy(conn, "Claude", "BBB.DE", 3, 100.0, stop=90, on="2026-12-01", horizon="mittel")
    ap.check_stops(conn, "Claude")
    _bars(conn, "BBB.DE", [("2026-12-02", 80, 82, 78, 81), ("2026-12-03", 81, 83, 80, 82)])
    out = ap.check_exits(conn, "Claude")
    assert out[0]["price"] == pytest.approx(80.0) and "Kurslücke" in out[0]["reason"]


# --- 5. Ein erreichter Stop kommt nur einmal aufs Handy ---------------------------------------------

def test_stop_ereignis_nur_einmal_gepusht(home, monkeypatch):
    from datetime import date, datetime
    from find_stocks import push
    from find_stocks.web import server
    sent = []
    monkeypatch.setattr(push, "_sender", lambda srv, payload: sent.append(payload))
    conn = server._conn()
    push.update(conn, {"topic": "mein-geheimes-thema"})
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    pos = portfolio.buy(conn, "P", "SAP.DE", 2, 200, stop=190, currency="EUR")
    calls = []

    def fake_alert(conn_, kind, title, detail="", level="info", profile=None, ticker=None, quiet=False):
        calls.append((kind, quiet))
    fetch = lambda tks: {"SAP.DE": {"low": 189.5, "high": 201, "last": 191}}  # noqa: E731
    push.stop_watch_once(conn, fake_alert, now=datetime(2026, 12, 8, 10), fetch=fetch)
    push.stop_watch_once(conn, fake_alert, now=datetime(2026, 12, 9, 10), fetch=fetch)   # nächster Tag
    assert calls == [("stop_hit", False), ("stop_hit", True)]
    # abends im Tageslauf "Regel ausgelöst" für denselben Stop: nur App
    assert push.stop_event(conn, "verkauf", "P", pos["id"], 190.0, today=date(2026, 12, 8)) == "still"
    assert push.stop_event(conn, "verkauf", "P", pos["id"], 190.0, today=date(2026, 12, 10)) == "still"
    assert push.stop_event(conn, "verkauf", "P", pos["id"], 190.0, today=date(2026, 12, 11)) == "erinnern"
    assert push.stop_event(conn, "verkauf", "P", pos["id"], 190.0, today=date(2026, 12, 12)) == "still"
    # neuer Stop-Kurs = neues Ereignis
    assert push.stop_event(conn, "verkauf", "P", pos["id"], 195.0, today=date(2026, 12, 12)) == "neu"
    conn.close()


def test_stop_ereignis_ruhemodus_zaehlt_nicht(home, monkeypatch):
    from datetime import date
    from find_stocks import push
    from find_stocks.web import server
    monkeypatch.setattr(push, "_sender", lambda srv, payload: None)
    conn = server._conn()
    push.update(conn, {"topic": "mein-geheimes-thema", "kinds": ["verkauf"]})   # Stop-Wächter-Push aus
    assert push.stop_event(conn, "stop_hit", "P", 1, 190.0, today=date(2026, 12, 8)) == "still"
    assert push.stop_event(conn, "verkauf", "P", 1, 190.0, today=date(2026, 12, 8)) == "neu"   # abends einmal
    conn.close()


# --- 6. Spread im Signal-Journal nach Umsatz in Euro ------------------------------------------------

def test_journal_spread_nach_umsatz_in_euro(conn, monkeypatch):
    import numpy as np
    import pandas as pd
    import pytest
    from find_stocks import backtest, data
    from find_stocks import markets as markets_mod
    from find_stocks.indicators import features
    from tests.test_data_journal import _insert
    from tests.conftest import make_prices
    df = make_prices(400, vol=0.01, seed=5, end=pd.Timestamp("2026-06-30"))
    data.store_prices(conn, "X.T", df)
    i = 300
    _insert(conn, "X.T", df.index[i].strftime("%Y-%m-%d"), market="jp")
    conn.commit()
    seen = []
    orig = backtest.cost_pct
    monkeypatch.setattr(backtest, "cost_pct", lambda fm, pos, turnover, *a, **k: seen.append(turnover) or orig(fm, pos, turnover, *a, **k))
    scanner.evaluate_journal(conn)
    assert seen
    raw = float(features(data.load_prices(conn, "X.T"))["turnover20"].iloc[i])
    assert np.isfinite(raw)
    assert seen[0] == pytest.approx(raw * markets_mod.approx_eur("JPY"))


# --- 7. Signal-Journal: Halteband im Mittel-Horizont ------------------------------------------------

def test_journal_mittel_mit_halteband(conn, monkeypatch):
    import types

    import numpy as np
    import pandas as pd
    from find_stocks import data
    from tests.conftest import make_prices
    from tests.test_data_journal import _insert
    df = make_prices(600, drift=0.0005, vol=0.01, seed=7, end=pd.Timestamp("2026-06-30"))
    data.store_prices(conn, "Y.DE", df)
    i = 300
    _insert(conn, "Y.DE", df.index[i].strftime("%Y-%m-%d"), horizon="mittel", setup="momentum_trend", k=50.0)
    conn.commit()
    rank = pd.DataFrame({"Y.DE": np.r_[np.full(i + 15, 0.95), np.full(len(df) - i - 15, 0.30)]}, index=df.index)
    ctx = types.SimpleNamespace(panel=types.SimpleNamespace(comp_rank_band=rank))
    monkeypatch.setattr(scanner, "last_context", lambda conn_, mk: ctx)
    res = scanner.evaluate_journal(conn)
    row = res.iloc[0]
    assert row["exit_reason"] == "Halteband verlassen"
    assert int(row["days"]) == 22            # erste Monatsprüfung, Verkauf zur nächsten Eröffnung
