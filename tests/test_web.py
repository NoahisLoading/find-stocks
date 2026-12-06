"""Web-App: Server-Endpunkte mit synthetischen Daten."""
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

from find_stocks import db, portfolio
from find_stocks.web import server
from tests.test_integration import seed_universe


def _get(port, path):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}") as r:
        return json.loads(r.read())


def _post_raw(port, path, body):
    """Wie _post, liefert aber (Statuscode, JSON) auch bei Fehlercodes."""
    import urllib.error
    try:
        return 200, _post(port, path, body)
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def _post(port, path, body):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def test_web_endpoints(home):
    conn = db.connect()  # derselbe Pfad wie der Server
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as r:
            assert b"find-stocks" in r.read()
        o = _get(port, "/api/overview?profil=P")
        assert o["profile"]["name"] == "P" and "markets" in o
        sc = _get(port, "/api/scan?profil=P")
        assert "cands" in sc and sc["info"]["limits"]
        c = sc["cands"][0]
        _post(port, "/api/buy", {"profil": "P", "ticker": c["ticker"], "shares": 1, "price": c["price"],
                                 "stop": c["stop"], "horizon": c["horizon"]})
        ps = _get(port, "/api/positions?profil=P")
        assert ps and ps[0]["ticker"] == c["ticker"]
        ch = _get(port, f"/api/chart?ticker={c['ticker']}")
        assert len(ch["close"]) > 50
        p0 = ps[0]
        ct = _get(port, f"/api/chart?ticker={c['ticker']}&full=1&days=130&hz={p0['horizon']}&k={p0['k'] or ''}"
                        f"&side=long&entry_date={p0['entry_date']}&entry={p0['entry']}&stop={p0['initial_stop']}")
        assert len(ct["trail"]) == len(ct["dates"]) and "trail_strategy" in ct
        cs = _get(port, f"/api/chart?ticker={c['ticker']}&full=1&days=130&hz=swing&k=2.5&side=long")
        assert cs["trail"][-1] is not None and cs["trail_strategy"] is True
        pv = _get(port, f"/api/sellpreview?profil=P&ticker={c['ticker']}&price={c['price'] * 1.1}")
        assert pv["net"] > 0 and pv["value"] > pv["cost"] and pv["tax"] == 0   # im Freibetrag
        tx = _get(port, "/api/tax?profil=P")
        assert tx["state"]["allowance_left"] == 1000 and tx["positions"][0]["ticker"] == c["ticker"]
        assert "room" in tx and "tax_all" in tx
        st = _post(port, "/api/tax/state", {"profil": "P", "allowance": 800, "allowance_used": 800, "stock_loss_pot": 50})
        assert st["allowance_left"] == 0 and st["stock_loss_pot"] == 50
        code, err = _post_raw(port, "/api/tax/state", {"profil": "P", "allowance": 5000})
        assert code == 400
        res = _post(port, "/api/sell", {"profil": "P", "ticker": c["ticker"], "price": c["price"] * 1.1})
        assert res["net"] > 0
        tx = _get(port, "/api/tax?profil=P")
        assert tx["realized"]["verkauf"]["n"] == 1 and tx["positions"] == []
    finally:
        httpd.shutdown()
        conn.close()


def test_scheduler_due_ignores_afternoon_manual_run():
    from datetime import datetime
    now = datetime(2026, 12, 1, 22, 50)
    assert server.due("2026-12-01T20:15:00", now, 22, 45)       # manueller Lauf vorher -> Abendlauf trotzdem
    assert not server.due("2026-12-01T22:46:10", now, 22, 45)   # schon gelaufen
    assert not server.due("", datetime(2026, 12, 1, 22, 30), 22, 45)  # noch zu früh
    assert server.due("2026-11-30T22:45:30", now, 22, 45)       # gestern gelaufen


def test_web_profile_tab_endpoints(home):
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        tars = _get(port, "/api/tariffs")  # lieferte 500 (3-Tupel entpackt als 2)
        assert {"broker": "tr", "tariff": "bestpreis"}.items() <= tars[0].items() or any(
            t["broker"] == "tr" and t["tariff"] == "bestpreis" for t in tars)
        assert all(t["name"] for t in tars)
        assert isinstance(_get(port, "/api/trades?profil=P"), list)
    finally:
        httpd.shutdown()
        conn.close()


def test_extras_watchlist_risk_calendar(home):
    from find_stocks import db, portfolio
    from find_stocks.web import extras, server

    conn = server._conn()
    portfolio.create_profile(conn, "W", 1000, "tr", "bestpreis")
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency) VALUES ('AAA','A','us','USD')")
    import numpy as np, pandas as pd
    from find_stocks import data
    idx = pd.bdate_range("2025-01-01", periods=300)
    px = pd.DataFrame({"Open": np.linspace(10, 20, 300), "High": np.linspace(10, 20, 300) * 1.01,
                       "Low": np.linspace(10, 20, 300) * .99, "Close": np.linspace(10, 20, 300), "Volume": 1e6}, index=idx)
    data.store_prices(conn, "AAA", px)
    extras.watch_add(conn, "W", "AAA", above="15", below=None)
    w = extras.watch_payload(conn, "W", {"cands": []})
    assert w and w[0]["ticker"] == "AAA" and w[0]["triggered"]
    alerts = []
    n = extras.watch_alerts(conn, "W", {"cands": []}, lambda *a, **k: alerts.append(a))
    assert n == 1 and extras.watch_alerts(conn, "W", {"cands": []}, lambda *a, **k: alerts.append(a)) == 0
    conn.execute("INSERT OR REPLACE INTO events VALUES ('AAA','earnings',?, '')",
                 ((pd.Timestamp.today() + pd.Timedelta(days=5)).date().isoformat(),))
    cal = extras.calendar_payload(conn, "W", None)
    # Makro-Termine aus settings.yaml (z. B. Fed-Sitzung) können je nach Datum davor liegen: nur die eigene Zeile prüfen
    own = [c for c in cal if c["ticker"] == "AAA"]
    assert len(own) == 1 and own[0]["group"] == "watch" and own[0]["kind"] == "Quartalszahlen"
    extras.watch_remove(conn, "W", "AAA")
    assert extras.watch_payload(conn, "W", None) == []


def test_buy_in_euro_for_us_stock(home):
    import pandas as pd
    from find_stocks import data
    conn = db.connect()
    portfolio.create_profile(conn, "E", 1000, "tr", "bestpreis")
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency) VALUES ('UUU','U','us','USD')")
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=3)
    data.store_prices(conn, data.FX_TICKER, pd.DataFrame({"Open": 1.25, "High": 1.25, "Low": 1.25, "Close": 1.25,
                                                          "Volume": 0}, index=idx))
    conn.commit()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        _post(port, "/api/buy", {"profil": "E", "ticker": "UUU", "shares": 2, "price": 200, "stop": 180,
                                 "price_currency": "EUR", "confirm": True})
        p = portfolio.open_positions(conn, "E")[0]
        assert abs(p["entry_price"] - 250) < 1e-6 and abs(p["stop"] - 225) < 1e-6   # 200 € × 1,25 $/€
        assert portfolio.get_profile(conn, "E")["cash"] < 1000 - 399
    finally:
        httpd.shutdown()
        conn.close()


def test_buy_blocked_when_limits_broken(home, monkeypatch):
    """Kauf reißt Sektorlimit und Gesamtrisiko: wird blockiert, auch mit confirm (früher buchte der zweite Klick)."""
    from types import SimpleNamespace
    from find_stocks.web import extras
    monkeypatch.setattr(extras, "context", lambda conn: SimpleNamespace(
        states={}, macro=None, panel=SimpleNamespace(sector_table=None), rate_betas=None))
    conn = db.connect()
    portfolio.create_profile(conn, "L", 1000, "tr", "bestpreis")
    for tk in ("AAA", "BBB", "CCC"):
        conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency, sector) "
                     "VALUES (?,?,'us','EUR','Industrials')", (tk, tk))
    conn.commit()
    portfolio.buy(conn, "L", "AAA", 2, 100, stop=80, currency="EUR")      # 40 € Risiko = 4 %
    portfolio.buy(conn, "L", "CCC", 1, 100, stop=99, currency="EUR")      # Sektor Industrie dann voll (2)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        body = {"profil": "L", "ticker": "BBB", "shares": 2, "price": 100, "stop": 70}
        code, r = _post_raw(port, "/api/buy", body)
        assert code == 409 and r["blocked"]
        text = " ".join(r["errors"])
        assert "Sektorlimit" in text and "Gesamtrisiko" in text
        code, r = _post_raw(port, "/api/buy", body | {"confirm": True})
        assert code == 409
        assert len(portfolio.open_positions(conn, "L")) == 2                   # nie gebucht
        code, r = _post_raw(port, "/api/buy", {"profil": "L", "ticker": "AAA", "shares": 0.1, "price": 100, "stop": 99})
        assert code == 409 and any("schon im Depot" in w for w in r["errors"])
    finally:
        httpd.shutdown()
        conn.close()


def test_live_news_loop_alerts_new_depot_news(home, monkeypatch):
    from datetime import datetime, timezone
    from find_stocks.web import newsfeed
    conn = db.connect()
    portfolio.create_profile(conn, "N", 1000, "tr", "bestpreis")
    newsfeed.ensure_schema(conn)
    monkeypatch.setattr(newsfeed, "groups", lambda c, p, s: {"depot": {"AAA"}, "watch": set(), "signal": {"BBB"}})
    calls = []

    def fake_refresh(c, tickers, general=True, max_age_min=30, log=None):
        calls.append((tuple(tickers), general, max_age_min))
        now = datetime.now().isoformat(timespec="seconds")
        pub = datetime.now(timezone.utc).isoformat()
        if "AAA" in tickers:
            c.execute("INSERT OR IGNORE INTO news_items VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      ("x1", "AAA", "g", "Reuters", "AAA senkt Prognose", "http://x", pub, "prognose_runter", -1, 3, now))
            c.execute("INSERT OR IGNORE INTO news_items VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      ("x2", "AAA", "g", "Reuters", "AAA Randnotiz", "http://y", pub, "sonstiges", 0, 0, now))
            c.commit()
        return 0
    monkeypatch.setattr(newsfeed, "refresh", fake_refresh)
    stop = threading.Event()
    stop.set()   # nur ein Durchlauf
    server.news_loop(stop)
    assert calls[0][0] == ("AAA",) and calls[0][1] is True
    assert calls[1] == (("BBB",), False, 30)
    rows = [dict(r) for r in db.connect().execute("SELECT * FROM alerts WHERE kind='news'")]
    assert len(rows) == 1 and "Prognose" in rows[0]["title"] and rows[0]["level"] == "warn"


def test_snapshot_write(home):
    from find_stocks.web import snapshot
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "S", 1000, "tr", "bestpreis")
    res = server.run_scan("S")
    path = snapshot.write(conn, {"S": res})
    d = json.loads(path.read_text())
    p = d["profiles"]["S"]
    assert set(p) >= {"overview", "signals", "positions", "watchlist", "news", "screener", "details", "calendar", "risk", "plans", "backtest"}
    ok = [c for c in res["cands"] if c["sizing_ok"]]
    assert len(p["signals"]) == len(ok[:25]) and isinstance(p["screener"], list)
    assert all(c["sizing_ok"] for c in p["signals"])                     # gesperrte/Mini-Positionen nicht als Signal
    assert len(p["signals_blocked"]) == min(25, len(res["cands"]) - len(ok))
    assert all(c["sizing_note"] for c in p["signals_blocked"])


def test_journal_endpoint_and_data_warning(home):
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "J", 10_000, "tr", "bestpreis")
    res = server.run_scan("J")
    assert "data_warning" in res["info"] and "data_issues" in res["info"]
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/journal?profil=J") as r:
            j = json.loads(r.read())
        assert j["saved"] >= 0 and isinstance(j["rows"], list) and "overlaps" in j
    finally:
        httpd.shutdown()
        conn.close()


def test_long_term_fund_without_stop_labels(home):
    """ETF im Depot ohne Stop: Horizont 'langfristig', Sektor 'ETF/ETP' statt 'Mittel 2–12 Monate' und '?'."""
    import numpy as np, pandas as pd
    from find_stocks import data
    from find_stocks.web import extras

    conn = server._conn()
    seed_universe(conn, 3)
    portfolio.create_profile(conn, "L", 2000, "tr", "bestpreis")
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency) VALUES ('ETF.DE','Welt-ETF','de','EUR')")
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=300)
    line = np.linspace(100, 120, 300)
    data.store_prices(conn, "ETF.DE", pd.DataFrame({"Open": line, "High": line * 1.01, "Low": line * .99,
                                                    "Close": line, "Volume": 1e6}, index=idx))
    portfolio.buy(conn, "L", "ETF.DE", 2, 110.0, horizon="mittel")
    pos = server.positions_payload(conn, "L")
    assert pos[0]["horizon_label"].startswith("Langfristig") and pos[0]["action"] == "halten"
    risk = extras.risk_payload(conn, "L")
    assert risk["positions"][0]["sector"] == "ETF/ETP"

def test_public_snapshot_has_no_depot(home):
    """Ansicht zum Teilen: keine Positionen, kein Cash, keine Größen, keine Depot-Gründe."""
    from find_stocks.web import snapshot
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "Privat", 10_000, "tr", "bestpreis")
    res = server.run_scan("Privat")
    tk = res["cands"][0]["ticker"] if res["cands"] else None
    if tk:
        portfolio.buy(conn, "Privat", tk, 1, 100, stop=90, currency="EUR")
    res = server.run_scan("Privat")
    path = snapshot.write_public(conn, {"Privat": res})
    text = path.read_text(encoding="utf-8")
    data = json.loads(text)
    p = data["profiles"]["Signale"]
    assert data["public"] and p["public"] and "Privat" not in text
    assert not ({"positions", "watchlist", "risk", "plans", "calendar", "limits"} & set(p))
    assert "profile" not in p["overview"] and "equity" not in p["overview"]
    for c in p["signals"]:
        assert not ({"shares", "position_eur", "risk_eur", "costs_eur", "sizing_note"} & set(c))
        assert not any("Depot" in r for r in c["reasons"] + c["warnings"])
    assert all("own" not in r and "watch" not in r for r in p["screener"])
    conn.close()


def test_web_vergleich_and_marktampel(home):
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 2_000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "T29.DE", 2, 100.0, setup="momentum_trend")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        v = _get(port, "/api/vergleich?profil=P")
        assert v["market_light"] is False and set(v["lights"]) == {"us", "de"}
        assert v["depot"]["trades"][0]["ticker"] == "T29.DE"
        assert v["depot"]["etf_available"] is False   # kein ETF-Kurs geladen: ehrlich als fehlend gemeldet
        r = _post(port, "/api/marktampel", {"profil": "P", "on": True})
        assert r["market_light"] is True
        assert _get(port, "/api/overview?profil=P")["profile"]["market_light"] == 1
    finally:
        httpd.shutdown()
        conn.close()


def test_buy_blocked_when_limit_check_fails(home, monkeypatch):
    """Scheitert die Limitprüfung, bucht die App nicht. Nur der ausdrückliche Nachtrag bucht, mit Journalvermerk."""
    from find_stocks.web import extras

    def boom(*a, **k):
        raise RuntimeError("Devisenkurs fehlt")
    monkeypatch.setattr(extras, "buy_check", boom)
    conn = db.connect()
    portfolio.create_profile(conn, "F", 1000, "tr", "bestpreis")
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency, sector) "
                 "VALUES ('AAA','AAA','de','EUR','Industrials')")
    conn.commit()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        body = {"profil": "F", "ticker": "AAA", "shares": 1, "price": 100, "stop": 90}
        code, r = _post_raw(port, "/api/buy", body)
        assert code == 409 and r["blocked"] and r["check_failed"]
        code, r = _post_raw(port, "/api/buy", body | {"confirm": True})
        assert code == 409                                                       # auch mit Bestätigung nicht
        assert portfolio.open_positions(conn, "F") == []
        code, r = _post_raw(port, "/api/buy", body | {"bereits_ausgefuehrt": True})
        assert code == 200
        flags = conn.execute("SELECT * FROM trades WHERE profile='F'").fetchone()
        assert "nicht geprüft" in json.dumps(dict(flags), ensure_ascii=False)
    finally:
        httpd.shutdown()
        conn.close()


def test_marktampel_clears_horizon_scans(home):
    conn = db.connect()
    portfolio.create_profile(conn, "M", 1000, "tr", "bestpreis")
    conn.close()
    with server.STATE.lock:
        server.STATE.scans["M"] = {"cands": []}
        server.STATE.hscans[("M", "swing")] = {"cands": []}
        server.STATE.hscans[("X", "swing")] = {"cands": []}
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        _post(port, "/api/marktampel", {"profil": "M", "on": True})
        assert "M" not in server.STATE.scans
        assert ("M", "swing") not in server.STATE.hscans
        assert ("X", "swing") in server.STATE.hscans                           # anderes Profil bleibt
    finally:
        server.STATE.hscans.pop(("X", "swing"), None)
        httpd.shutdown()
