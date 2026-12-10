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


def test_verkaufsziel_aus_dem_profil(home):
    from find_stocks import scanner
    pos = {"entry_price": 100.0, "initial_stop": 90.0, "stop": 92.0, "tp2": None, "side": "long"}
    assert scanner.with_sell_target(pos, 0)["tp2"] is None
    assert scanner.with_sell_target(pos, 3.0)["tp2"] == 130.0
    assert scanner.with_sell_target({**pos, "tp2": 120.0}, 3.0)["tp2"] == 120.0   # eigenes Ziel bleibt
    assert scanner.with_sell_target({**pos, "stop": None, "initial_stop": None}, 3.0)["tp2"] is None  # Kern ohne Stop
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    df = __import__("find_stocks.data", fromlist=["x"]).load_prices(conn, "T27.DE")
    entry = float(df["Close"].iloc[-120])   # danach Tief −2,4 %, Hoch +46 %: Ziel +9 % wird erreicht
    portfolio.buy(conn, "P", "T27.DE", 1, entry, horizon="mittel", stop=entry * 0.97,
                  on=df.index[-120].strftime("%Y-%m-%d"))
    off = server.positions_payload(conn, "P")[0]
    assert off["tp2"] is None
    portfolio.update_profile(conn, "P", sell_target_r=3.0)
    on = server.positions_payload(conn, "P")[0]
    assert on["tp2"] and on["tp2_from_profile"]
    assert on["action"] == "verkaufen"
    acts = scanner.check(conn, "P", apply_stops=False)[0].actions
    assert any(a.action == "verkaufen" and "Ziel" in a.reason for a in acts)
    conn.close()


def test_kurz_vor_signal_genau_eine_bedingung_fehlt(home, monkeypatch):
    from find_stocks import scanner
    from find_stocks import markets as markets_mod
    from find_stocks.web import kurzvorsignal
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    ctx = scanner.build_context(conn, markets_mod.signal_keys())
    tks = list(ctx.loaded)[:4]
    # Ränge und Kurse gezielt setzen: A fehlt MA200 knapp, B fehlt Rang knapp, C zu weit weg, D erfüllt beides
    setup = {tks[0]: (0.95, 95.0, 100.0), tks[1]: (0.87, 110.0, 100.0), tks[2]: (0.95, 80.0, 100.0),
             tks[3]: (0.95, 110.0, 100.0)}
    monkeypatch.setattr(ctx.panel, "last", lambda tk: {"comp": setup.get(tk, (0.1,))[0], "mom": 0.5})
    for tk, (_r, close, ma) in setup.items():
        sec, df, f = ctx.loaded[tk]
        f = f.copy()
        f.loc[f.index[-1], ["close", "ma200", "turnover20"]] = [close, ma, 1e9]
        ctx.loaded[tk] = (sec, df, f)
    monkeypatch.setattr(ctx, "data_issue", lambda m, df: None)
    got = {x["ticker"]: x for x in kurzvorsignal.candidates(conn, ctx, "P")}
    assert set(got) == {tks[0], tks[1]}
    assert got[tks[0]]["missing"] == "ma200" and abs(got[tks[0]]["trigger_price"] - 100.0) < 1e-9
    assert got[tks[1]]["missing"] == "rang"
    portfolio.buy(conn, "P", tks[0], 1, 95.0, horizon="mittel", stop=85.0)
    assert tks[0] not in {x["ticker"] for x in kurzvorsignal.candidates(conn, ctx, "P")}   # im Depot: nicht zeigen
    conn.close()


def test_kurz_vor_signal_baut_keinen_eigenen_querschnitt(home, monkeypatch):
    from find_stocks import scanner
    from find_stocks.web import kurzvorsignal
    conn = db.connect()
    scanner.invalidate_context()
    monkeypatch.setattr(scanner, "build_context", lambda *a, **k: (_ for _ in ()).throw(AssertionError("teuer")))
    out = kurzvorsignal.payload(conn, None, None)
    assert out["pending"] and out["items"] == []
    conn.close()
