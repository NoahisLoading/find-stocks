"""Web-App: Server-Endpunkte mit synthetischen Daten."""
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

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


def test_web_endpoints(home, monkeypatch):
    from find_stocks.web import offenlegung
    monkeypatch.setattr(offenlegung, "_cfg", lambda: {"profile": ["P"]})   # Profil P als Bestand des Erstellers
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
        assert "cands" in sc and "limits" not in sc["info"]
        # Signale für alle gleich: keine Stückzahl oder Depot-Limits des Profils (rechtlicher Umbau)
        assert all("shares" not in x and "sizing_ok" not in x and "rule_ok" in x for x in sc["cands"])
        c = sc["cands"][0]
        assert "land_trend" in c and "sektor_trend" in c   # Bullenfilter der App (nur Anzeige)
        purchase = {"profil": "P", "ticker": c["ticker"], "shares": 1, "price": c["price"],
                    "stop": c["stop"], "horizon": c["horizon"]}
        code, error = _post_raw(port, "/api/buy", {**purchase, "shares": -1, "bereits_ausgefuehrt": True})
        assert code == 400 and "Stückzahl" in error["error"]
        _post(port, "/api/buy", purchase)
        ps = _get(port, "/api/positions?profil=P")
        assert ps and ps[0]["ticker"] == c["ticker"]
        # Eigene Regeln: Profil P gab es vor der Tabelle, also Vorlage; Speichern über die API
        rg = _get(port, "/api/regeln?profil=P")
        assert rg["rules"]["halteband"] is True and len(rg["catalog"]) == 6
        _post(port, "/api/regeln", {"profil": "P", "rules": {"ziel": True}})
        assert _get(port, "/api/regeln?profil=P")["rules"]["halteband"] is False
        _post(port, "/api/regeln", {"profil": "P", "rules": rg["rules"]})
        # Offenlegung: Ersteller und eigener Bestand als Interessenkonflikt am Signal
        sc2 = _get(port, "/api/scan?profil=P")
        assert sc2["offenlegung"]["ersteller"] and sc2["offenlegung"]["methode"]
        assert next(x for x in sc2["cands"] if x["ticker"] == c["ticker"])["eigenbestand"] is True
        day = _get(port, "/api/depot-tag?profil=P")
        assert day["rows"][0]["ticker"] == c["ticker"]
        assert day["rows"][0]["change_pct"] is not None
        assert _get(port, "/api/gewinnwachstum")["version"] == "F3-6b"
        assert _get(port, "/api/trendfolge")["version"] == "TF10-9b"
        plan = _get(port, "/api/kernplan?profil=P")
        assert [p["ticker"] for p in plan["deposit_positions"]] == [c["ticker"]]
        preview = _post(port, "/api/kernplan/einzahlung", {"profil": "P", "amount": "500,00",
                                                          "targets": {c["ticker"]: "100"}})
        assert preview["rows"][0]["buy_shares"] > 0
        assert preview["invested"] + preview["fees"] + preview["remaining"] == 500
        assert _get(port, "/api/positions?profil=P") == ps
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
        assert tx["settings"]["church_tax"] == 0 and tx["settings"]["pauschbetrag"] == 1000
        assert "countries" in tx["withholding"] and "vap" in tx["vorabpauschale"]
        se = _post(port, "/api/tax/settings", {"church_tax": 0.09, "joint": True, "allowances": {"P": 1500}})
        assert se["church_tax"] == 0.09 and se["pauschbetrag"] == 2000 and se["depots"][0]["allowance"] == 1500
        assert _get(port, "/api/tax?profil=P")["state"]["rate"] == pytest.approx(0.279951, abs=1e-5)
        code, err = _post_raw(port, "/api/tax/settings", {"church_tax": 0.07})
        assert code == 400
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


def test_quick_price_update_is_profile_scoped_and_leaves_daily_schedule_alone(home, monkeypatch):
    import time
    from find_stocks import data, markets

    conn = server._conn()
    monkeypatch.setattr(server, "STATE", server.State())
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    portfolio.create_profile(conn, "Anderes Profil", 1000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "OWN", 1, 100, currency="USD", fx=0.9)
    portfolio.buy(conn, "Anderes Profil", "OTHER", 1, 100)
    conn.execute("INSERT INTO watchlist (profile,ticker,added) VALUES ('P','WATCH.DE','2026-01-01')")
    conn.execute("INSERT INTO savings_plans (profile,name,ticker,amount,rhythm,start,created) "
                 "VALUES ('P','Sparplan','PLAN.DE',50,'monatlich','2026-01-01','2026-01-01')")
    server._kv_set(conn, "last_auto", "2026-12-07T22:46:00")
    started, release = threading.Event(), threading.Event()
    requested = []

    def fake_update(c, tickers, **kwargs):
        requested.extend(tickers)
        started.set()
        assert release.wait(5)
        return {tk: 1 for tk in tickers if tk != "WATCH.DE"}

    monkeypatch.setattr(data, "update", fake_update)
    with ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            port = httpd.server_address[1]
            assert _post(port, "/api/run/prices", {"profil": "P"})["ok"]
            assert started.wait(5)
            assert _post_raw(port, "/api/run/prices", {"profil": "P"})[0] == 409
            release.set()
            until = time.monotonic() + 5
            job = _get(port, "/api/job")
            while job["running"] and time.monotonic() < until:
                job = _get(port, "/api/job")
            assert not job["running"] and job["mode"] == "prices"
            assert not job["error"] and "WATCH.DE" in job["warning"]
            assert set(requested) == {"OWN", "WATCH.DE", "PLAN.DE", markets.benchmark("de"),
                                      markets.benchmark("us"), markets.FX_TICKERS["USD"]}
            assert server._kv_get(conn, "last_auto") == "2026-12-07T22:46:00"
        finally:
            release.set()
            httpd.shutdown()
            conn.close()


def test_opening_a_view_fetches_only_its_prices_and_reuses_recent_downloads(home, monkeypatch):
    from find_stocks import data, markets, scanner
    from tests.conftest import make_prices

    conn = server._conn()
    monkeypatch.setattr(server, "STATE", server.State())
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "OWN.DE", 1, 100)
    conn.execute("INSERT INTO watchlist (profile,ticker,added) VALUES ('P','WATCH.DE','2026-01-01')")
    conn.commit()
    requests = []
    ranking_attempts = []
    prices = make_prices(8, start=100)

    def download(tickers, start, log):
        requests.append(tickers)
        return {tk: prices for tk in tickers}

    def fail_ranking(*args, **kwargs):
        ranking_attempts.append(True)
        raise AssertionError("Die Watchlist soll das Universum nicht neu ranken")

    monkeypatch.setattr(data, "download", download)
    monkeypatch.setattr(scanner, "build_context", fail_ranking)
    with ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            port = httpd.server_address[1]
            assert _get(port, "/api/watchlist?profil=P&leicht=1")[0]["price"] is None
            depot = {"profil": "P", "scope": "depot"}
            watch = {"profil": "P", "scope": "watch"}
            assert _post(port, "/api/run/view-prices", depot)["changed"]
            assert _post(port, "/api/run/view-prices", depot)["updated"] == 0
            assert _post(port, "/api/run/view-prices", watch)["changed"]
            assert _post(port, "/api/run/view-prices", watch)["updated"] == 0
            assert requests == [["OWN.DE", markets.benchmark("de")], ["WATCH.DE"]]
            assert _get(port, "/api/watchlist?profil=P&leicht=1")[0]["price"] == round(float(prices.Close.iloc[-1]), 6)
            assert ranking_attempts == []
            assert server._kv_get(conn, "last_auto") is None
        finally:
            httpd.shutdown()
            conn.close()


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


def test_web_csv_import_uses_preview_and_rejects_repeated_booking(home):
    import base64
    from find_stocks import trimport
    from tests.test_trimport import _csv, _CSV_BUY

    conn = db.connect()
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    trimport.remember_ticker(conn, "DE0007164600", "SAP.DE")
    conn.commit()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        port = httpd.server_address[1]
        name, csv = _csv(_CSV_BUY)
        preview = _post(port, "/api/trimport/preview",
                        {"profil": "P", "files": [{"name": name, "data": base64.b64encode(csv).decode()}]})
        assert preview["bookable"] == 1
        assert portfolio.get_profile(conn, "P")["cash"] == 1000
        body = {"profil": "P", "items": preview["items"]}
        assert len(_post(port, "/api/trimport/book", body)["booked"]) == 1
        repeated = _post(port, "/api/trimport/book", body)
        assert not repeated["booked"] and "Schon eingelesen" in repeated["failed"][0]["error"]
        assert repeated["cash"] == 244.8
    finally:
        httpd.shutdown()
        conn.close()


def test_watchlist_since_added(home):
    """+/- seit Aufnahme: Kurs bei Aufnahme wird gespeichert; alte Einträge nehmen den Schlusskurs am Aufnahmetag."""
    import numpy as np, pandas as pd
    from find_stocks import data, portfolio
    from find_stocks.web import extras, server

    conn = server._conn()
    portfolio.create_profile(conn, "W", 1000, "tr", "bestpreis")
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency) VALUES ('AAA','A','us','USD')")
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=300)
    close = np.linspace(10, 20, 300)
    data.store_prices(conn, "AAA", pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": 1e6}, index=idx))
    extras.watch_add(conn, "W", "AAA")
    w = extras.watch_payload(conn, "W", None)[0]
    assert w["added_price"] == 20 and abs(w["since_pct"]) < 1e-9
    extras.watch_add(conn, "W", "AAA", above="25")   # Alarm ändern lässt Aufnahmekurs stehen
    assert conn.execute("SELECT added_price FROM watchlist").fetchone()[0] == 20
    # älterer Eintrag ohne gespeicherten Kurs (vor diesem Update aufgenommen)
    day = idx[99]
    conn.execute("UPDATE watchlist SET added=?, added_price=NULL", (day.date().isoformat(),))
    w = extras.watch_payload(conn, "W", None)[0]
    assert w["added_price"] == close[99] and abs(w["since_pct"] - (20 / close[99] - 1) * 100) < 1e-6


def test_extras_watchlist_risk_calendar(home):
    from find_stocks import db, portfolio
    from find_stocks.web import extras, server

    conn = server._conn()
    portfolio.create_profile(conn, "W", 1000, "tr", "bestpreis")
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency) VALUES ('AAA','A','us','USD')")
    import numpy as np, pandas as pd
    from find_stocks import data
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=300)   # feste Daten fielen 2027 aus dem Fenster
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


def test_depot_day_uses_local_headlines_and_indicates_estimated_dividends(conn, monkeypatch):
    from datetime import date, datetime, timedelta, timezone
    from find_stocks import dividends
    from find_stocks.web import newsfeed

    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "SAP.DE", 1, 100)
    portfolio.buy(conn, "P", "SAP.DE", 1, 100)
    newsfeed.ensure_schema(conn)
    today = date.today()
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("INSERT INTO news_items VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 ("n", "SAP.DE", "g", "Quelle", "SAP Meldung", "https://example.org", now, None, 0, 0, now))
    dividends.store(conn, "SAP.DE", {"hist": [((today - timedelta(days=80)).isoformat(), 3)],
                                      "ex_date": (today + timedelta(days=10)).isoformat(),
                                      "pay_date": (today + timedelta(days=15)).isoformat()})

    def fail_refresh(*args, **kwargs):
        raise AssertionError("Die Depotübersicht darf keinen News-Abruf starten")

    monkeypatch.setattr(newsfeed, "refresh", fail_refresh)
    row, = server.depot_day_payload(conn, "P")["rows"]
    assert row["change_pct"] is None
    assert row["news"]["title"] == "SAP Meldung"
    assert row["dividend"] == {"pay_date": (today + timedelta(days=15)).isoformat(), "status": "angekündigt"}


def test_snapshot_write(home, ohne_yahoo):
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
    assert risk["positions"][0]["asset_class"] == "ETFs"
    assert risk["countries"] == [{"label": "Fonds (breit gestreut)", "pct": risk["positions"][0]["weight_pct"]}]

def test_public_snapshot_has_no_depot(home, ohne_yahoo):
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


def test_live_prices_every_five_seconds_up_to_25_values_then_every_minute(home, monkeypatch):
    from find_stocks import push

    conn = server._conn()
    monkeypatch.setattr(server, "STATE", server.State())
    portfolio.create_profile(conn, "P", 5000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "OWN.DE", 1, 100)
    for i in range(26):
        conn.execute("INSERT INTO watchlist (profile,ticker,added) VALUES ('P',?,'2026-01-01')", (f"W{i}.DE",))
    conn.commit()
    calls = []

    def intraday(tickers):
        calls.append(list(tickers))
        return {tk: {"last": 101.5, "low": 99, "high": 102, "time": "2026-12-08T16:55:00+01:00"} for tk in tickers}

    clock = [1000.0]
    monkeypatch.setattr(push, "intraday", intraday)
    monkeypatch.setattr(server.time, "monotonic", lambda: clock[0])
    with ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            port = httpd.server_address[1]
            depot = {"profil": "P", "scope": "depot"}
            r = _post(port, "/api/run/live-prices", depot)
            assert r["enabled"] and r["interval"] == 5 and r["quotes"]["OWN.DE"]["price"] == 101.5
            assert not server.STATE.job["running"]
            clock[0] += 2   # innerhalb von 5 s: kein neuer Abruf, gespeicherter Kurs kommt zurück
            assert _post(port, "/api/run/live-prices", depot)["quotes"]["OWN.DE"]["price"] == 101.5
            clock[0] += 4
            _post(port, "/api/run/live-prices", depot)
            assert calls == [["OWN.DE"], ["OWN.DE"]]
            # 26 Werte auf der Watchlist: zu viele für 5 s, dann jede Minute
            watch = {"profil": "P", "scope": "watch"}
            r = _post(port, "/api/run/live-prices", watch)
            assert r["enabled"] and r["interval"] == 60 and len(r["quotes"]) == 26
            clock[0] += 30
            _post(port, "/api/run/live-prices", watch)
            assert len(calls) == 3
            clock[0] += 31
            _post(port, "/api/run/live-prices", watch)
            assert len(calls) == 4
        finally:
            httpd.shutdown()
            conn.close()


def test_allocation_by_asset_class_and_country():
    from find_stocks.web import extras

    assert extras.asset_class("AAPL", "Apple Inc.", "aktie", "long") == "Aktien"
    assert extras.asset_class("EUNL.DE", "iShares Core MSCI World", "aktie", "long") == "ETFs"
    assert extras.asset_class("3GOL.L", "WisdomTree Gold 3x Daily Leveraged", "aktie", "long") == "Rohstoffe (ETC/ETP)"
    assert extras.asset_class("AAPL", "Apple Inc.", "knockout", "short") == "Short"
    fund = {"AAPL": {"country": "United States"}, "XYZ": {"country": ""}}
    assert extras.country_of(fund, {"ticker": "AAPL", "market": "us"}, "Aktien") == "USA"
    assert extras.country_of(fund, {"ticker": "XYZ", "market": "jp"}, "Aktien") == "Japan"
    assert extras.country_of(fund, {"ticker": "EUNL.DE", "market": "de"}, "ETFs") == "Fonds (breit gestreut)"
    rows = [{"country": "USA", "weight_pct": 30.0}, {"country": "Japan", "weight_pct": 10.0}, {"country": "USA", "weight_pct": 5.0}]
    assert extras._shares(rows, "country") == [{"label": "USA", "pct": 35.0}, {"label": "Japan", "pct": 10.0}]


def test_navigation_has_five_labelled_areas_and_every_page_is_routed():
    """Tableiste: 5 beschriftete Bereiche, jede Unterseite hat einen Renderer, keine Emojis in der Oberfläche."""
    import re
    from pathlib import Path
    static = Path(server.__file__).parent / "static"
    html, js = (static / "index.html").read_text(), (static / "app.js").read_text()
    tabs = re.findall(r'class="tab" data-tab="(\w+)"', html)
    labels = re.findall(r'<span class="tl">([^<]+)</span>', html)
    assert tabs == ["heute", "depot", "screener", "markt", "planen"]
    assert labels[:5] == ["Heute", "Depot", "Aktien-Ideen", "Markt", "Planen"] and "Suche" in labels
    top = js[js.index("const TOP = {"):js.index("const OLD_PAGES")]
    pages = js[js.index("const PAGES = {"):js.index("function go(tab)")]
    for page in re.findall(r'\["(\w+)", "[^"]*"\]', top):
        assert re.search(rf"\b{page}:", pages), page
    for name in ("suche", "filter", "profil"):
        assert re.search(rf"\b{name}:", pages)
    emoji = re.compile("[\U0001F000-\U0001FAFF\uFE0F]")
    assert not emoji.search(html) and not emoji.search(js)


def test_delete_profile_needs_name_and_removes_everything(home):
    conn = server._conn()
    seed_universe(conn)
    portfolio.create_profile(conn, "Weg", 1000, "tr", "bestpreis")
    portfolio.buy(conn, "Weg", "OWN", 1, 100)
    portfolio.create_profile(conn, "Bleibt", 1000, "tr", "bestpreis")
    for name in ("Weg", "Bleibt"):
        conn.execute("INSERT INTO watchlist (profile,ticker,added) VALUES (?,'WATCH.DE','2026-01-01')", (name,))
    conn.commit()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        u = _get(port, "/api/profile/usage?profil=Weg")
        assert u["watchlist"] == 1 and u["open_positions"] == 1 and u["trades"] == 1
        code, err = _post_raw(port, "/api/profile/delete", {"profil": "Weg", "confirm": "weg"})
        assert code == 400 and "Profilnamen" in err["error"]
        assert portfolio.get_profile(conn, "Weg")
        res = _post(port, "/api/profile/delete", {"profil": "Weg", "confirm": "Weg"})
        assert res["ok"] and res["backup"]
        from pathlib import Path
        dump = json.loads(Path(res["backup"]).read_text(encoding="utf-8"))
        assert dump["profile"]["name"] == "Weg" and len(dump["tables"]["watchlist"]) == 1
        assert [p["name"] for p in portfolio.list_profiles(conn)] == ["Bleibt"]
        for table in ("watchlist", "positions", "trades"):
            assert all(r[0] == "Bleibt" for r in conn.execute(f"SELECT profile FROM {table}"))
        assert _get(port, "/api/overview")["profile"]["name"] == "Bleibt"
    finally:
        httpd.shutdown()
        conn.close()


def test_shortcuts_follow_the_five_areas():
    """Tastenkürzel ⌘1–5 folgen der Reihenfolge der Tableiste, die Mac-App nutzt denselben Einstieg fsKey."""
    import re
    from pathlib import Path
    static = Path(server.__file__).parent / "static"
    html, js = (static / "index.html").read_text(), (static / "app.js").read_text()
    swift = (Path(server.__file__).parents[2] / "mac" / "FindStocks.swift").read_text()
    tabs = re.findall(r'class="tab" data-tab="(\w+)"', html)
    labels = re.findall(r'<span class="tl">([^<]+)</span>', html)
    areas = re.search(r"const AREAS = \[([^\]]+)\]", js).group(1)
    assert re.findall(r'"(\w+)"', areas) == tabs
    assert all(f'data-tab="{t}" title="{label} (⌘{i})"' in html for i, (t, label) in enumerate(zip(tabs, labels), 1))
    assert re.findall(r'"([^"]+)"', re.search(r"for \(i, title\) in \[([^\]]+)\]", swift).group(1)) == labels[:len(tabs)]
    for cmd in re.findall(r'representedObject = "(\w+)"', swift) + ["area1", "next", "prev", "search", "settings", "help"]:
        assert cmd.startswith("area") or f'cmd === "{cmd}"' in js, cmd
    assert "window.fsKey" in swift


def test_fremde_webseiten_werden_abgewiesen(home):
    """CSRF/DNS-Rebinding: ohne Passwort darf nur die App selbst buchen, nicht jede Webseite im Browser."""
    import urllib.error
    db.connect().close()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def call(path, data=None, headers=None):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers or {})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status
        except urllib.error.HTTPError as exc:
            return exc.code

    body = json.dumps({"topic": "angreifer-thema"}).encode()
    try:
        # Formular einer fremden Seite (text/plain, ohne Preflight) und fremde Herkunft
        assert call("/api/push", body, {"Content-Type": "text/plain"}) == 403
        assert call("/api/push", body, {"Content-Type": "application/json", "Origin": "https://evil.example"}) == 403
        assert call("/api/push", body, {"Content-Type": "application/json", "Origin": "null"}) == 403
        # DNS-Rebinding: fremder Name im Host
        assert call("/api/push", None, {"Host": "rebind.evil.example:8765"}) == 403
        assert call("/", None, {"Host": "rebind.evil.example"}) == 403
        # Die App selbst: localhost, Tailscale, Mac-App
        assert call("/api/push", None, {"Host": "macbook-pro-von-noah.tailc756d6.ts.net"}) == 200
        assert call("/api/push", body, {"Content-Type": "application/json",
                                        "Origin": f"http://127.0.0.1:{port}"}) == 200
        assert call("/api/push", body, {"Content-Type": "application/json; charset=utf-8",
                                        "Origin": "https://macbook-pro-von-noah.tailc756d6.ts.net"}) == 200
    finally:
        httpd.shutdown()


def test_tageslauf_wartet_nach_fehler(home, monkeypatch):
    """Gescheiterter Tageslauf: nicht jede Minute neu, sondern 30/60/90 Min. Pause, höchstens 4 Versuche, dann Hinweis."""
    from datetime import datetime, timedelta
    db.connect().close()
    monkeypatch.setattr(server, "_AUTO_FAILS", {"day": None, "count": 0, "at": 0.0})
    runs = []

    def fail():
        runs.append(1)
        server.STATE.set_job(error="Yahoo nicht erreichbar", running=False)

    monkeypatch.setattr(server, "AUTO_RETRY_MINUTES", 10)
    t0 = datetime(2026, 12, 10, 22, 46)   # Donnerstag nach der Startzeit
    try:
        for minute, expected in ((0, 1), (1, 1), (11, 2), (20, 2), (32, 3), (50, 3), (63, 4), (73, 4)):
            server._scheduler_tick(t0 + timedelta(minutes=minute), fail)
            assert len(runs) == expected, minute
        conn = server._conn()
        assert conn.execute("SELECT COUNT(*) FROM alerts WHERE kind='fehler'").fetchone()[0] == 1
        conn.close()
    finally:
        server.STATE.set_job(error=None, running=False)


def test_tageslauf_hinweis_kommt_noch_am_selben_abend(home, monkeypatch):
    """Mit den echten Zeiten (22:20, 30/60/90 Min.) läge der vierte Versuch nach Mitternacht und fände nie statt.
    Der Hinweis „mehrfach gescheitert“ muss deshalb nach dem dritten kommen."""
    from datetime import datetime, timedelta
    db.connect().close()
    monkeypatch.setattr(server, "_AUTO_FAILS", {"day": None, "count": 0, "at": 0.0})
    runs = []
    t0 = datetime(2026, 12, 14, 22, 0)   # Montag
    try:
        for minute in range(0, 5 * 24 * 60, 5):
            now = t0 + timedelta(minutes=minute)
            server._scheduler_tick(now, lambda: (runs.append(f"{now:%d. %H:%M}"),
                                                 server.STATE.set_job(error="Yahoo nicht erreichbar", running=False)))
            if now == datetime(2026, 12, 15, 0, 0):
                conn = server._conn()
                rows = conn.execute("SELECT detail FROM alerts WHERE kind='fehler'").fetchall()
                conn.close()
                assert runs == ["14. 22:20", "14. 22:50", "14. 23:50"]
                assert len(rows) == 1 and rows[0][0].startswith("3 Versuche ohne Erfolg")
        assert len(runs) == 15   # je Werktag wieder drei, Samstag keiner
    finally:
        server.STATE.set_job(error=None, running=False)


@pytest.mark.parametrize("geladen, erfolgreich", [(0.0, False), (0.3, False), (0.9, True)])
def test_tageslauf_ohne_kurse_gilt_nicht_als_erledigt(home, monkeypatch, geladen, erfolgreich):
    """yf.download wirft bei Drosselung nicht, data.update liefert dann nichts. Früher hieß der Lauf trotzdem
    „fertig“, last_auto war gesetzt und der Abend ohne neue Kurse wurde nie wiederholt."""
    import importlib
    from datetime import date
    conn = server._conn()
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    for key, value in (("universe_refreshed", date.today().isoformat()),
                       ("fundamentals_refreshed", date.today().isoformat()),
                       ("signal_history_markets", ",".join(sorted(server.markets_mod.signal_keys())))):
        server._kv_set(conn, key, value)
    nichts = lambda *a, **k: None   # noqa: E731  (alles, was ins Netz ginge oder hier nicht Thema ist)
    profile, historie = [], []
    monkeypatch.setattr(server.data, "update", lambda c, tks, **k: {tk: 5 for tk in tks[:int(len(tks) * geladen)]})
    monkeypatch.setattr(server.data, "backfill_many", lambda c, tks, years, **k: historie.append((tks, years)))
    monkeypatch.setattr(server, "_customers_day", lambda *a: profile.append(1))
    monkeypatch.setattr(server.sectors, "update", nichts)
    monkeypatch.setattr(server.macro_eu, "update", nichts)
    monkeypatch.setattr(server, "warm_up", nichts)
    for name in ("gewinnwachstum", "trendfolge", "faktorrotation", "hebeltrend", "analystendepot", "einordnung",
                 "kandidatenpruefung"):
        monkeypatch.setattr(importlib.import_module(f"find_stocks.{name}"), "tageslauf", nichts)
    monkeypatch.setattr(importlib.import_module("find_stocks.buffett"), "refresh", nichts)
    # Ein Scan von „P“ aus einem früheren Test im selben Prozess brächte Aktien in den Snapshot, und der ginge ins Netz
    monkeypatch.setattr(server.STATE, "scans", type(server.STATE.scans)())
    try:
        server.daily_job()
        job = dict(server.STATE.job)
        assert profile == [1]            # Positionen werden wie bisher trotzdem geprüft
        assert job["running"] is False and job["finished"]
        if erfolgreich:
            assert job["error"] is None and job["step"] == "fertig" and server._kv_get(conn, "last_auto")
            assert historie == [(server.markets_mod.etf_tickers(), 20)]        # Vergleichsreihen, lang genug
            assert server._kv_get(conn, "vergleichsreihen") is None            # nichts angekommen: nächster Lauf wieder
        else:
            assert "Yahoo nicht erreichbar oder gedrosselt" in job["error"]
            assert server._kv_get(conn, "last_auto") is None   # der Zeitplaner versucht es wieder
            assert historie == []                              # gedrosselt: nicht noch mehr abfragen
    finally:
        server.STATE.set_job(error=None, step="", running=False)
        conn.close()


def test_bull_flags_follow_index_and_sector_trend():
    """Bullenfilter: Land = Index über MA200, Sektor = Sektorindex über MA200 ab 5 Aktien, sonst unbekannt."""
    import numpy as np
    from types import SimpleNamespace
    from find_stocks import scanner
    from find_stocks.factors import MarketState
    info = {("us", "AAA"): {"above_ma200": np.bool_(False), "members": 7}, ("us", "BBB"): {"above_ma200": True, "members": 3}}
    ctx = SimpleNamespace(
        states={"us": MarketState(True, False, False, 0.15, ""), "jp": MarketState(True, False, False, float("nan"), "")},
        panel=SimpleNamespace(sector_info=lambda tk, m: info.get((m, tk))))
    assert scanner.bull_flags(ctx, "AAA", "us") == {"land_trend": True, "sektor_trend": False}
    assert scanner.bull_flags(ctx, "BBB", "us") == {"land_trend": True, "sektor_trend": None}
    assert scanner.bull_flags(ctx, "CCC", "jp") == {"land_trend": None, "sektor_trend": None}
    assert scanner.bull_flags(None, "AAA", "us") == {"land_trend": None, "sektor_trend": None}


def test_zwischenlauf_stuendlich_nur_geschlossene_boersen(home, monkeypatch):
    """Zwischenläufe: werktags ab 08:00 höchstens stündlich, nur Werte mit geschlossener Börse und fehlendem Schlusskurs."""
    from datetime import datetime, timedelta, timezone
    db.connect().close()
    runs = []

    def fake():
        runs.append(1)
        conn = server._conn()
        server._kv_set(conn, "last_early", fake.now.isoformat(timespec="seconds"))
        conn.close()
        server.STATE.set_job(running=False)

    t0 = datetime(2026, 12, 14, 7, 30)   # Montag vor 08:00
    try:
        for minute, expected in ((0, 0), (30, 1), (31, 1), (49, 1), (51, 2), (89, 2), (111, 3), (172, 4)):   # 08:20 Shanghai, 09:30 Hongkong schließen
            fake.now = t0 + timedelta(minutes=minute)
            server._early_tick(fake.now, fake)
            assert len(runs) == expected, minute
        fake.now = datetime(2026, 12, 12, 12, 0)   # Samstag
        server._early_tick(fake.now, fake)
        assert len(runs) == 4
    finally:
        server.STATE.set_job(error=None, running=False)

    conn = server._conn()
    monkeypatch.setattr(server.universe, "load", lambda c, screener=False: [{"ticker": "SAP.DE"}, {"ticker": "AAPL"},
                                                                          {"ticker": "ALV.DE"}])
    monkeypatch.setattr(server.markets_mod, "benchmarks", lambda: {})
    monkeypatch.setattr(server.markets_mod, "fx_tickers", lambda: [])
    conn.execute("INSERT INTO prices (ticker, date, close) VALUES ('ALV.DE', '2026-12-14', 1)")
    conn.commit()
    abends = datetime(2026, 12, 14, 17, 0, tzinfo=timezone.utc)   # 18:00 Berlin, 12:00 New York
    assert server.closed_today_tickers(conn, abends) == ["SAP.DE"]
    nachts = datetime(2026, 12, 14, 21, 30, tzinfo=timezone.utc)  # 22:30 Berlin, 16:30 New York
    assert server.closed_today_tickers(conn, nachts) == ["SAP.DE", "AAPL"]
    conn.close()


def test_heute_zeigt_depotverlauf_gegen_welt_etf():
    """Heute: Karte Depot gegen Welt-ETF aus denselben Daten wie Depot › Rendite, Achse ohne Nullpunkt."""
    from pathlib import Path
    js = (Path(server.__file__).parent / "static" / "app.js").read_text()
    heute = js[js.index("async function renderHeute()"):js.index("function drawHeutePositions(")]
    assert 'id="h-verlauf"' in heute and "/api/rendite?" in heute and "drawHeuteVerlauf(r)" in heute
    assert "{ fit: true }" in heute
    assert "o.fit" in js[js.index("function drawLines("):]
