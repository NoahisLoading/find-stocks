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
