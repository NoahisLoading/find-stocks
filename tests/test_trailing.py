"""Trailing-Stop und Trailing-Take-Profit in ATR je Profil (Noahs Wunsch 24. 12. 2026, Runde 8d)."""
import copy
import threading
from http.server import ThreadingHTTPServer

import pandas as pd
import pytest

from find_stocks import autopilot, config, data, db, portfolio, regeln, scanner
from find_stocks.backtest import simulate
from find_stocks.exits import TP_TRAIL_K, check_position, trail_path, trail_status
from find_stocks.indicators import features
from find_stocks.web import server
from tests.conftest import make_prices
from tests.test_exits_signals import _frame, _pos
from tests.test_integration import seed_universe
from tests.test_web import _get, _post, _post_raw

SL_START = {"trail_from_r": 0.0}
SL_2R = {"trail_from_r": 2.0}
TP_3R = {"tp_trail_r": 3.0, "tp_trail_k": 2.0}


def _anstieg(schritt: float, tage: int, rest=()):
    """Ruhige Vorgeschichte bei 100, dann `tage` Kerzen mit +schritt je Tag, danach die Kerzen aus `rest`."""
    hist = make_prices(260, drift=0.0, vol=0.01, seed=5, end=pd.Timestamp("2026-01-02"))
    hist = hist * (100 / float(hist["Close"].iloc[-1]))
    hist["Volume"] = 1e6
    rows = [[100 + schritt * i, 101 + schritt * i, 99.5 + schritt * i, 100.5 + schritt * i] for i in range(tage)]
    df = pd.concat([hist, _frame(rows + list(rest))])
    return df, features(df)


def _mittel(**kw):
    return _pos(entry_date="2026-01-05", horizon="mittel", tp1=None, tp2=None, k=4.0, **kw)


def _neuer_stop(pos, df, f, rules=None):
    return next((a.new_stop for a in check_position(pos, df, f, rules) if a.action == "stop_nachziehen"), None)


def test_trailing_stop_ab_kauf_mit_eigenem_abstand(home):
    df, f = _anstieg(0.5, 6)                                    # Hoch 103,5, also erst +0,7 R
    atr, hoch = float(f["atr22"].iloc[-1]), float(df["High"].iloc[-6:].max())
    assert _neuer_stop(_mittel(), df, f) is None                # Mittel zieht ohne Einstellung nicht nach
    assert _neuer_stop(_mittel(**SL_2R), df, f) is None         # Start erst bei +2 R
    assert _neuer_stop(_mittel(**SL_START, trail_k=2.0), df, f) == pytest.approx(hoch - 2 * atr, abs=1e-3)


def test_take_profit_uebernimmt_ab_ziel_mit_engerem_abstand(home):
    df, f = _anstieg(1.5, 8)                                    # Hoch 111,5 = +2,3 R: nur der Trailing-Stop läuft
    atr, hoch = float(f["atr22"].iloc[-1]), float(df["High"].iloc[-8:].max())
    plan = {**SL_2R, **TP_3R}
    assert _neuer_stop(_mittel(**plan), df, f) == pytest.approx(max(95, hoch - 4 * atr), abs=1e-3)
    df, f = _anstieg(1.5, 14)                                   # Hoch 120,5 = +4,1 R: Take-Profit läuft
    atr, hoch = float(f["atr22"].iloc[-1]), float(df["High"].iloc[-14:].max())
    zug = next(a for a in check_position(_mittel(**plan), df, f) if a.action == "stop_nachziehen")
    assert zug.new_stop == pytest.approx(hoch - 2 * atr, abs=1e-3) and "Trailing-Take-Profit, 2.0 × ATR" in zug.reason
    # ohne eigenen Abstand gilt der Standard, ohne Trailing-Stop läuft der Take-Profit allein
    assert _neuer_stop(_mittel(tp_trail_r=3.0), df, f) == pytest.approx(hoch - TP_TRAIL_K * atr, abs=1e-3)
    stand = trail_status(_mittel(**plan), df, f)
    assert [(s["art"], s["aktiv"], s["start"]) for s in stand] == [("stop", True, 110.0), ("ziel", True, 115.0)]
    assert stand[1]["abstand"] == pytest.approx(2 * atr, abs=1e-3)


def test_short_spiegelbildlich(home):
    df, f = _anstieg(-1.5, 14)                                  # Tief 80 = +4 R für eine Short-Position
    atr, tief = float(f["atr22"].iloc[-1]), float(df["Low"].iloc[-14:].min())
    pos = _mittel(side="short", stop=105.0, initial_stop=105.0, **SL_2R, **TP_3R)
    assert _neuer_stop(pos, df, f) == pytest.approx(tief + 2 * atr, abs=1e-3)
    assert trail_status(pos, df, f)[1]["start"] == 85.0


def test_eigene_einstellung_gilt_auch_ohne_vorlagen_regel(home):
    """Neue Profile starten mit leeren Regeln. Vorher stand der Schalter dort auf „an“ und tat nichts."""
    df, f = _anstieg(1.5, 14)
    leer = dict(regeln.EMPTY)
    assert _neuer_stop(_mittel(**SL_2R), df, f, leer) and _neuer_stop(_mittel(**TP_3R), df, f, leer)
    assert _neuer_stop({**_mittel(), "horizon": "swing"}, df, f, leer) is None      # Vorlage bleibt aus


def test_schluss_schon_unter_dem_neuen_stop(home):
    """Kurssturz nach dem Ziel: Der neue Stop läge über dem Kurs. Gemeldet wird die ausgelöste Regel, auch wenn die App
    den Stop schon übernommen hat und er wegen `stop_ab` für diese Kerze noch nicht gilt."""
    df, f = _anstieg(1.5, 14, [[118, 118.5, 108, 108.5]])
    pos = _mittel(**SL_2R, **TP_3R)
    res = check_position(pos, df, f)
    assert [a.action for a in res] == ["verkaufen", "stop_nachziehen"]
    assert res[0].reason.startswith("Trailing-Take-Profit bei") and res[0].price == 108.5
    danach = {**pos, "stop": res[1].new_stop, "stop_ab": df.index[-1].date().isoformat()}
    assert check_position(danach, df, f)[0].action == "verkaufen"
    # am nächsten Tag ist es ein normaler Stop, der als nachgezogen erkennbar ist
    df2 = pd.concat([df, _frame([[108, 109, 107, 108]], start=str((df.index[-1] + pd.offsets.BDay()).date()))])
    assert check_position(danach, df2, features(df2))[0].reason.endswith("erreicht (nachgezogen)")


@pytest.mark.parametrize("plan", [SL_START, SL_2R, TP_3R, {**SL_2R, **TP_3R}, {**SL_START, **TP_3R}])
@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_tagespruefung_chart_und_backtest_gleich(home, monkeypatch, plan, seed):
    """Tag für Tag geprüft und nachgezogen wie im Tageslauf: gleicher Verkaufstag und Kurs wie backtest.simulate und
    gleicher Stop wie die Linie im Chart. So gelten die Zahlen aus Runde 8d für das, was die App meldet."""
    df = make_prices(700, drift=0.002, vol=0.018, seed=seed)
    f = features(df)
    hz = copy.deepcopy(config.horizon("mittel"))
    hz.update(rank_exit=None, trailing="trail_from_r" in plan, trail_from_r=plan.get("trail_from_r"),
              **{k: v for k, v in plan.items() if k.startswith("tp_")})
    vorlage = copy.deepcopy(config.horizon("mittel"))
    i = 300
    monkeypatch.setitem(config.settings()["horizons"], "mittel", hz)
    tage, brutto, grund, _ = simulate(df, f, i, "long", "mittel")
    monkeypatch.setitem(config.settings()["horizons"], "mittel", vorlage)
    entry, atr0 = float(df["Open"].iloc[i + 1]), float(f["atr22"].iloc[i])
    pos = {"side": "long", "horizon": "mittel", "entry_date": df.index[i + 1].strftime("%Y-%m-%d"), "entry_price": entry,
           "stop": entry - 4 * atr0, "initial_stop": entry - 4 * atr0, "k": 4.0, **plan}
    linie, eigen, _k = trail_path(df, f, "mittel", 4.0, "long", pos["entry_date"], entry, pos["stop"], plan)
    assert eigen
    for j in range(i + 1, len(df)):
        acts = check_position(pos, df.iloc[:j + 1], f.iloc[:j + 1])
        stop = next((a for a in acts if a.action == "verkaufen" and a.reason.startswith("Stop bei")), None)
        if stop:
            assert grund in ("Stop", "Trailing-Ziel")
            assert (j - i - 1, stop.price / entry - 1) == (tage, pytest.approx(brutto, abs=1e-5))
            return
        if any("Zeitstop" in a.reason for a in acts):
            assert grund == "Zeitstop"
            return
        neu = next((a.new_stop for a in acts if a.action == "stop_nachziehen"), None)
        pos["stop"] = neu if neu is not None else pos["stop"]
        assert pos["stop"] == pytest.approx(float(linie.iloc[j]), abs=1e-3)
        pos["highest"] = float(df["High"].iloc[i + 1:j + 1].max())
        pos["stop_ab"] = df.index[j].date().isoformat()
    raise AssertionError("Trade endet nicht")


def test_profil_speichert_und_prueft_werte(conn):
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    p = portfolio.get_profile(conn, "P")
    assert scanner.trail_plan(p) == {}                          # Standard: aus
    p = portfolio.update_profile(conn, "P", trail_from_r="kauf", trail_k="2,5", tp_trail_r="3", tp_trail_k=2)
    assert scanner.trail_plan(p) == {"trail_from_r": 0.0, "trail_k": 2.5, "tp_trail_r": 3.0, "tp_trail_k": 2.0}
    p = portfolio.update_profile(conn, "P", trail_from_r="0", trail_k="auto", tp_trail_r=0)
    assert p["trail_from_r"] is None and p["trail_k"] is None and scanner.trail_plan(p) == {}
    for falsch in ({"trail_k": 0.5}, {"trail_k": 11}, {"tp_trail_k": "eng"}, {"tp_trail_r": -1}, {"tp_trail_r": float("nan")}):
        with pytest.raises(portfolio.ProfileError):
            portfolio.update_profile(conn, "P", **falsch)


def test_papier_profil_bleibt_bei_der_vorlage(conn):
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    portfolio.update_profile(conn, "P", trail_from_r=2, tp_trail_r=3)
    assert scanner.trail_plan(autopilot.enable(conn, "P")) == {}
    assert "tp_trail_r" not in scanner.trail_plan({"autopilot": 1, "trail_from_r": None, "tp_trail_r": 3.0})


def test_tageslauf_zieht_stop_im_depot_nach(home):
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    df = data.load_prices(conn, "T27.DE")
    entry = float(df["Close"].iloc[-120])
    portfolio.buy(conn, "P", "T27.DE", 1, entry, horizon="mittel", stop=entry * 0.95, k=4.0,
                  on=df.index[-120].strftime("%Y-%m-%d"))
    assert not scanner.check(conn, "P", apply_stops=True)[0].trailing
    assert portfolio.open_positions(conn, "P")[0]["stop"] == pytest.approx(entry * 0.95)
    portfolio.update_profile(conn, "P", trail_from_r=2, tp_trail_r=3)
    c = scanner.check(conn, "P", apply_stops=True)[0]
    assert [t["art"] for t in c.trailing] == ["stop", "ziel"] and all(t["aktiv"] for t in c.trailing)
    f = features(df)
    ziel = float(df["High"].iloc[-22:].max()) - 2 * float(f["atr22"].iloc[-1])
    neu = portfolio.open_positions(conn, "P")[0]
    assert neu["stop"] == pytest.approx(ziel, abs=1e-3) and neu["initial_stop"] == pytest.approx(entry * 0.95)
    conn.close()


def test_api_einstellen_anzeigen_und_abschalten(home):
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    portfolio.create_profile(conn, "Papier", 10_000, "tr", "bestpreis")
    autopilot.enable(conn, "Papier")
    df = data.load_prices(conn, "T27.DE")
    tag, entry = df.index[-120].strftime("%Y-%m-%d"), float(df["Close"].iloc[-120])
    portfolio.buy(conn, "P", "T27.DE", 1, entry, horizon="mittel", stop=entry * 0.95, k=4.0, on=tag)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    chart = f"/api/chart?ticker=T27.DE&full=1&hz=mittel&k=4&side=long&entry_date={tag}&entry={entry}&stop={entry * 0.95}&profil=P"
    try:
        assert _get(port, chart)["trail_strategy"] is False     # Mittel ohne Einstellung: nur Info-Linie
        _post(port, "/api/verkaufsziel", {"profil": "P", "on": True})
        r = _post(port, "/api/ausstieg", {"profil": "P", "trail_from_r": "2", "trail_k": "auto", "tp_trail_r": "3", "tp_trail_k": "2"})
        assert (r["trail_from_r"], r["trail_k"], r["tp_trail_r"], r["tp_trail_k"]) == (2.0, None, 3.0, 2.0)
        assert r["sell_target_r"] == 0                          # festes Ziel +3 R käme sonst immer zuerst
        o = _get(port, "/api/overview?profil=P")
        assert o["profile"]["tp_trail_r"] == 3.0 and o["broker_trailing"] is True
        ch = _get(port, chart)
        assert ch["trail_strategy"] is True and [x["name"] for x in ch["trail_rules"]] == ["Trailing-Stop", "Trailing-Take-Profit"]
        p = _get(port, "/api/positions?profil=P")[0]
        assert [t["name"] for t in p["trailing"]] == ["Trailing-Stop", "Trailing-Take-Profit"]
        assert p["new_stop"] == pytest.approx(ch["trail"][-1], abs=1e-3)
        # „aus“ kommt aus der App als "0" und darf das feste Ziel nicht mit abschalten
        _post(port, "/api/verkaufsziel", {"profil": "P", "on": True})
        assert _get(port, "/api/overview?profil=P")["profile"]["tp_trail_r"] is None
        r = _post(port, "/api/ausstieg", {"profil": "P", "trail_from_r": "0", "tp_trail_r": "0"})
        assert r["trail_from_r"] is None and r["sell_target_r"] == 3.0
        code, err = _post_raw(port, "/api/ausstieg", {"profil": "Papier", "trail_from_r": "2"})
        assert code == 400 and "Papier-Profil" in err["error"]
    finally:
        httpd.shutdown()
        conn.close()
