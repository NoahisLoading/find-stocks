"""Push-Alarme (ntfy): Einstellungen, Bündeln im Tageslauf, Stop-Wächter im Handel, Endpunkte."""
import threading
from datetime import datetime
from http.server import ThreadingHTTPServer

import pytest

from find_stocks import db, portfolio, push
from find_stocks.web import server
from tests.test_web import _get, _post, _post_raw


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(push, "_sender", lambda srv, payload: out.append((srv, payload)))
    return out


@pytest.fixture
def sconn(home):
    c = server._conn()
    yield c
    c.close()


def test_off_without_topic(sconn, sent):
    assert push.settings(sconn)["on"] is False
    server.add_alert(sconn, "signal", "Neues Signal: SAP.DE long", "Ausbruch", "buy", "P", "SAP.DE")
    assert sent == []


def test_alert_pushes_once_per_day(sconn, sent):
    push.update(sconn, {"generate": True})
    st = push.settings(sconn)
    assert st["on"] and st["topic"].startswith("find-stocks-") and len(st["topic"]) > 20
    assert server.add_alert(sconn, "verkauf", "AAPL: verkaufen", "Stop unterschritten", "sell", "P", "AAPL") is True
    assert server.add_alert(sconn, "verkauf", "AAPL: verkaufen", "Stop unterschritten", "sell", "P", "AAPL") is False
    assert len(sent) == 1
    srv, payload = sent[0]
    assert srv == "https://ntfy.sh" and payload["topic"] == st["topic"] and payload["priority"] == 4
    # nicht gewählte Art: kein Push, aber weiterhin Hinweis in der App
    server.add_alert(sconn, "markt", "Zinsen steigen", "", "warn")
    assert len(sent) == 1


def test_batch_one_todo_message(sconn, sent):
    push.update(sconn, {"topic": "mein-geheimes-thema"})
    push.begin_batch()
    for tk in ("SAP.DE", "NVDA", "RHM.DE"):
        server.add_alert(sconn, "signal", f"Neues Signal: {tk} long", "Momentum · Mittel", "buy", "P", tk)
    server.add_alert(sconn, "verkauf", "MSFT: verkaufen", "Trendbruch", "sell", "P", "MSFT")
    server.add_alert(sconn, "news", "SAP.DE: Gewinnwarnung", "", "warn", "P", "SAP.DE")   # nur App
    server.add_alert(sconn, "signal", "Neues Signal: ADS.DE long", "", "buy", "P", "ADS.DE", quiet=True)
    assert sent == []
    assert push.flush(sconn) == 1
    p = sent[0][1]
    assert p["title"] == "Heute zu tun: Regel ausgelöst, 3× Kaufsignal" and p["priority"] == 4
    lines = p["message"].split("\n")
    assert lines[0] == "• MSFT: verkaufen: Trendbruch" and "• SAP.DE long: Momentum · Mittel" in lines
    assert "Gewinnwarnung" not in p["message"] and "ADS.DE" not in p["message"]


def test_old_choice_migrated_to_quiet_defaults(sconn, sent):
    sconn.execute("INSERT INTO app_state VALUES ('push_kinds', 'signal,news,watch')")
    sconn.commit()
    push.update(sconn, {"topic": "mein-geheimes-thema"})
    st = push.settings(sconn)
    assert "news" not in st["kinds"] and "watch" not in st["kinds"] and "stop_nah" in st["kinds"]
    push.update(sconn, {"kinds": ["news"]})   # danach zählt wieder die eigene Wahl
    assert push.settings(sconn)["kinds"] == ["news"]


def test_morning_delay():
    late = datetime(2026, 12, 8, 22, 50)
    t = push.morning_delay(late, "07:30")
    assert datetime.fromtimestamp(t) == datetime(2026, 12, 9, 7, 30)
    assert datetime.fromtimestamp(push.morning_delay(datetime(2026, 12, 9, 3, 0), "07:30")) == datetime(2026, 12, 9, 7, 30)
    assert push.morning_delay(datetime(2026, 12, 8, 12, 0), "07:30") is None
    assert push.morning_delay(late, "") is None


def test_delay_falls_back_without_scheduling(sconn, monkeypatch):
    push.update(sconn, {"topic": "mein-geheimes-thema"})
    got = []

    def srv(server_url, payload):
        if "delay" in payload:
            raise OSError("400 delay not allowed")
        got.append(payload)
    monkeypatch.setattr(push, "_sender", srv)
    assert push.send(sconn, "x", "y", delay=2_000_000_000) is True and len(got) == 1


def test_weekly_digest(sconn, sent):
    from datetime import date
    push.update(sconn, {"topic": "mein-geheimes-thema"})
    server.add_alert(sconn, "news", "SAP.DE: News", "", "info", "P", "SAP.DE")
    server.add_alert(sconn, "watch", "NVDA: Zahlen am 12.12.", "", "info", "P", "NVDA")
    server.add_alert(sconn, "news", "NVDA: News", "", "info", "P", "NVDA")
    assert sent == []
    rep = {"profiles": [{"profile": "Haupt", "diff": -123.4, "week": {"pct": 1.26}}]}
    fri, thu = date.today(), date.today()
    while fri.weekday() != 4:
        fri = fri.fromordinal(fri.toordinal() + 1)
    while thu.weekday() != 3:
        thu = thu.fromordinal(thu.toordinal() + 1)
    assert push.weekly_digest(sconn, rep, today=thu) is False
    assert push.weekly_digest(sconn, rep, today=fri) is True
    p = sent[-1][1]
    assert p["title"].startswith("Wochenzusammenfassung KW")
    assert "Haupt: -123 € gegen den ETF, Woche +1,3 %" in p["message"]
    assert "2 News, 1 Watchlist" in p["message"]
    assert push.weekly_digest(sconn, rep, today=fri) is False   # nur einmal


def test_kinds_and_validation(sconn, sent):
    with pytest.raises(ValueError):
        push.update(sconn, {"topic": "kurz"})
    push.update(sconn, {"topic": "mein-geheimes-thema", "kinds": ["stop_hit", "unsinn"], "on": False})
    st = push.settings(sconn)
    assert st["kinds"] == ["stop_hit"] and st["on"] is False
    assert push.send(sconn, "x", "y") is False and push.send(sconn, "x", "y", force=True) is True


def test_send_error_is_remembered(sconn, monkeypatch):
    push.update(sconn, {"topic": "mein-geheimes-thema"})

    def boom(srv, payload):
        raise OSError("Netz weg")
    monkeypatch.setattr(push, "_sender", boom)
    assert push.send(sconn, "x", "y") is False
    assert "Netz weg" in push.settings(sconn)["last_error"]


def test_stop_alarm_ueberlebt_einen_netzfehler(sconn, monkeypatch):
    """Ein Netzfehler beim Senden: Früher war der Stop-Alarm weg, weil Ereignis und Hinweis schon verbucht waren."""
    push.update(sconn, {"topic": "mein-geheimes-thema"})
    portfolio.create_profile(sconn, "P", 10_000, "tr", "bestpreis")
    portfolio.buy(sconn, "P", "SAP.DE", 2, 200, stop=190, currency="EUR")
    netz, got = {"da": False}, []

    def sender(srv, payload):
        if not netz["da"]:
            raise OSError("Netz weg")
        got.append(payload)

    monkeypatch.setattr(push, "_sender", sender)
    tue10 = datetime(2026, 12, 8, 10)
    fetch = lambda tks: {"SAP.DE": {"low": 189.5, "high": 201, "last": 191}}  # noqa: E731
    push.stop_watch_once(sconn, server.add_alert, now=tue10, fetch=fetch)
    assert got == [] and push.retry_failed(sconn) == 0
    assert "mein-geheimes-thema" not in push._kv(sconn, push.RETRY_KEY)     # Geheimnis, käme sonst in den Datenexport
    netz["da"] = True
    push.stop_watch_once(sconn, server.add_alert, now=tue10, fetch=fetch)   # allein kommt er nicht wieder
    assert got == []
    assert push.retry_failed(sconn) == 1
    assert got[0]["topic"] == "mein-geheimes-thema"
    assert [p["priority"] for p in got] == [5] and "Stop 190,00 € erreicht" in got[0]["title"]
    assert push.settings(sconn)["last_error"] == ""
    assert push.retry_failed(sconn) == 0 and len(got) == 1                  # genau einmal


def test_nachholen_verwirft_altes_und_testnachrichten(sconn, monkeypatch):
    import time
    push.update(sconn, {"topic": "mein-geheimes-thema"})
    got = []

    def weg(srv, payload):
        raise OSError("Netz weg")

    monkeypatch.setattr(push, "_sender", weg)
    push.send(sconn, "Test", "x", force=True)
    assert push.retry_failed(sconn) == 0 and push._kv(sconn, push.RETRY_KEY) is None
    push.send(sconn, "Heute zu tun", "x", "todo", delay=int(time.time()) + 3600)
    monkeypatch.setattr(push, "_sender", lambda srv, payload: got.append(payload))
    assert push.retry_failed(sconn, now=time.time() + 2 * 3600) == 1
    assert "delay" not in got[0]                                             # Zustellzeit vorbei: sofort
    monkeypatch.setattr(push, "_sender", weg)
    push.send(sconn, "Alt", "x", "stop_hit")
    monkeypatch.setattr(push, "_sender", lambda srv, payload: got.append(payload))
    assert push.retry_failed(sconn, now=time.time() + 13 * 3600) == 0 and len(got) == 1
    assert push.retry_failed(sconn) == 0


def test_stop_waechter_holt_nachrichten_nach(home, monkeypatch):
    """Die Schleife ruft das Nachholen auf, auch wenn gerade keine Börse offen ist."""
    calls = []
    monkeypatch.setattr(push, "retry_failed", lambda conn: calls.append(1))
    monkeypatch.setattr(push, "stop_watch_once", lambda *a, **k: 0)
    stop = threading.Event()
    stop.set()
    server.stop_watch(stop)
    assert calls == [1]


def test_market_hours():
    tue = datetime(2026, 12, 8)
    assert push.market_open("SAP.DE", tue.replace(hour=10))
    assert not push.market_open("SAP.DE", tue.replace(hour=19))
    assert push.market_open("AAPL", tue.replace(hour=16))
    assert not push.market_open("AAPL", tue.replace(hour=10))
    assert not push.market_open("AAPL", datetime(2026, 12, 6, 16))   # Sonntag


def test_check_levels_long_short():
    pos = [{"ticker": "A", "side": "long", "stop": 95, "tp1": 120, "currency": "USD"},
           {"ticker": "B", "side": "long", "stop": 95, "tp1": 120, "currency": "EUR"},
           {"ticker": "C", "side": "short", "stop": 110, "tp1": 80, "currency": "EUR"},
           {"ticker": "D", "side": "long", "stop": 95, "tp1": 120, "tp1_done": 1, "currency": "EUR"}]
    q = {"A": {"low": 94.5, "high": 101, "last": 96}, "B": {"low": 99, "high": 121, "last": 119},
         "C": {"low": 100, "high": 104, "last": 101}, "D": {"low": 99, "high": 125, "last": 124}}
    hits = push.check_levels(pos, q)
    assert [(k, t) for k, t, *_ in hits] == [("stop_hit", "A"), ("ziel", "B")]
    assert "94,50 USD" in hits[0][3]
    near = push.check_levels([{"ticker": "E", "side": "long", "stop": 100, "currency": "EUR"},
                              {"ticker": "F", "side": "short", "stop": 100, "currency": "EUR"},
                              {"ticker": "G", "side": "long", "stop": 100, "currency": "EUR"}],
                             {"E": {"low": 101, "high": 103, "last": 101.5}, "F": {"low": 97, "high": 99, "last": 98.5},
                              "G": {"low": 104, "high": 106, "last": 105}}, near_pct=2)
    assert [(k, t) for k, t, *_ in near] == [("stop_nah", "E"), ("stop_nah", "F")]
    assert "noch 1,5 % Abstand" in near[0][3]
    assert push.check_levels([{"ticker": "E", "side": "long", "stop": 100, "currency": "EUR"}],
                             {"E": {"low": 101, "high": 103, "last": 101.5}}) == []   # ohne near_pct wie bisher


def test_stop_watch_once(sconn, sent):
    push.update(sconn, {"topic": "mein-geheimes-thema"})
    portfolio.create_profile(sconn, "P", 10_000, "tr", "bestpreis")
    portfolio.buy(sconn, "P", "SAP.DE", 2, 200, stop=190, currency="EUR")
    tue10 = datetime(2026, 12, 8, 10)
    fetch = lambda tks: {"SAP.DE": {"low": 189.5, "high": 201, "last": 191}}  # noqa: E731
    assert push.stop_watch_once(sconn, server.add_alert, now=tue10, fetch=fetch) == 1
    push.stop_watch_once(sconn, server.add_alert, now=tue10, fetch=fetch)   # gleicher Tag: kein zweiter Push
    assert len(sent) == 1 and sent[0][1]["priority"] == 5 and "Stop 190,00 € erreicht" in sent[0][1]["title"]
    # außerhalb der Handelszeit wird nichts abgefragt
    assert push.stop_watch_once(sconn, server.add_alert, now=tue10.replace(hour=20),
                                fetch=lambda t: pytest.fail("abgefragt")) == 0


def test_signals_quiet_when_screener_over_cap(sconn, sent, monkeypatch):
    from find_stocks.web import kernplan
    push.update(sconn, {"topic": "mein-geheimes-thema"})
    portfolio.create_profile(sconn, "P", 10_000, "tr", "bestpreis")
    state = {"core": 9_000.0, "screener": 1_500.0, "total": 10_500.0, "screener_pct": 1_500 / 105}
    monkeypatch.setattr(kernplan, "current_state", lambda conn, prof, plans: dict(state))
    # 10 % ist nur ein Startwert: ohne selbst gesetzte Grenze kein Hinweis
    assert server.screener_room(sconn, "P")["ok"] is True and not sent
    kernplan.save_settings(sconn, "P", {"max_pct": 10})
    room = server.screener_room(sconn, "P")
    assert room["ok"] is False and len(sent) == 1
    assert sent[0][1]["title"].startswith("Einzelaktien bei 14,3 %, Obergrenze 10 %")
    assert server.screener_room(sconn, "P")["ok"] is False and len(sent) == 1   # höchstens alle 30 Tage
    state.update(screener=500.0, total=9_500.0, screener_pct=500 / 95)
    assert server.screener_room(sconn, "P")["ok"] is True
    state.update(core=0.0, screener=10_000.0, total=10_000.0, screener_pct=100.0)   # reines Screener-Depot
    assert server.screener_room(sconn, "P")["ok"] is True


def test_push_endpoints(home, sent):
    db.connect().close()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        assert _get(port, "/api/push")["topic"] == ""
        code, r = _post_raw(port, "/api/push/test", {})
        assert code == 502
        st = _post(port, "/api/push", {"generate": True})
        assert st["on"] and st["topic"]
        assert _post(port, "/api/push/test", {})["ok"] is True
        assert sent and sent[-1][1]["topic"] == st["topic"]
        assert _post(port, "/api/push", {"kinds": ["signal"]})["kinds"] == ["signal"]
    finally:
        httpd.shutdown()


def test_zugangsschluessel_wird_gesendet_aber_nie_angezeigt(home, monkeypatch):
    import urllib.request
    seen = {}

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b""

    def fake(req, timeout=10):
        seen["auth"] = req.get_header("Authorization")
        return R()

    monkeypatch.setenv("FIND_STOCKS_NTFY_TOKEN", "tk_geheim")
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    push._http_send("https://ntfy.sh", {"topic": "x"})
    assert seen["auth"] == "Bearer tk_geheim"
    c = server._conn()
    st = push.settings(c)
    c.close()
    assert st["token"] is True and "tk_geheim" not in str(st)
    assert len(push.new_topic()) == len("find-stocks-") + 32
