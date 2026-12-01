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
        res = _post(port, "/api/sell", {"profil": "P", "ticker": c["ticker"], "price": c["price"] * 1.1})
        assert res["net"] > 0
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
    assert cal and cal[0]["group"] == "watch"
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
                                 "price_currency": "EUR"})
        p = portfolio.open_positions(conn, "E")[0]
        assert abs(p["entry_price"] - 250) < 1e-6 and abs(p["stop"] - 225) < 1e-6   # 200 € × 1,25 $/€
        assert portfolio.get_profile(conn, "E")["cash"] < 1000 - 399
    finally:
        httpd.shutdown()
        conn.close()
