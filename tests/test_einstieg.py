"""Einstiegs-Check: Kurs gegen Signal (Limit, Grenze, Stop) und, ohne Signal, gegen die Bedingungen der Regel."""
import threading
from http.server import ThreadingHTTPServer

from find_stocks import db, portfolio
from find_stocks.web import einstieg, server
from tests.test_integration import seed_universe
from tests.test_web import _get, _post


def test_judge_signal_stufen():
    lim, mx, stop = 100.0, 102.0, 90.0
    assert einstieg.judge_signal(99.5, lim, mx, stop)[0] == "gut"
    assert einstieg.judge_signal(101.0, lim, mx, stop)[0] == "limit"
    assert einstieg.judge_signal(103.0, lim, mx, stop)[0] == "zu_teuer"
    assert einstieg.judge_signal(89.0, lim, mx, stop)[0] == "hinfaellig"


def test_rule_checks_nennt_fehlende_bedingung():
    c = einstieg.rule_checks(50.0, 60.0, 0.95, 5e6)
    assert [x["ok"] for x in c[:2]] == [True, False]
    assert "nötig 90 %" in c[0]["value"]


def test_einstieg_endpoint(home, monkeypatch):
    monkeypatch.setattr(server.push, "intraday", lambda tickers: {})   # kein Netz im Test
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        sc = _get(port, "/api/scan?profil=P")
        longs = [c for c in sc["cands"] if c["side"] == "long" and c.get("entry_limit")]
        assert longs
        c = longs[0]
        e = _get(port, f"/api/einstieg?profil=P&ticker={c['ticker']}")
        # ohne Live-Kurs gilt der Signal-Schluss, und das Limit liegt 0,25 ATR darüber
        assert e["status"] == "gut" and e["max"] == c["entry_max"]
        weak = next(f"T{i:02d}.DE" for i in range(30) if f"T{i:02d}.DE" not in {x["ticker"] for x in sc["cands"]})
        n = _get(port, f"/api/einstieg?profil=P&ticker={weak}")
        assert n["status"] == "kein_signal" and n["checks"]
        _post(port, "/api/buy", {"profil": "P", "ticker": c["ticker"], "shares": 1, "price": c["price"],
                                 "stop": c["stop"], "horizon": c["horizon"]})
        h = _get(port, f"/api/einstieg?profil=P&ticker={c['ticker']}")
        assert h["status"] == "im_depot"
    finally:
        httpd.shutdown()
        conn.close()


def test_positionen_haben_vol_scale_ohne_vorherigen_scan(home):
    from find_stocks import scanner
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "T25.DE", 1, 100.0, horizon="mittel", stop=90.0)
    scanner.invalidate_context()   # wie nach einem Neustart: noch kein Scan im Speicher
    ps = server.positions_payload(conn, "P")
    assert ps and ps[0]["vol_scale"] is not None
    conn.close()
