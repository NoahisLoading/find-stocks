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


def test_batch_groups_signals(sconn, sent):
    push.update(sconn, {"topic": "mein-geheimes-thema"})
    push.begin_batch()
    for tk in ("SAP.DE", "NVDA", "RHM.DE"):
        server.add_alert(sconn, "signal", f"Neues Signal: {tk} long", "Momentum · Mittel", "buy", "P", tk)
    server.add_alert(sconn, "verkauf", "MSFT: verkaufen", "Trendbruch", "sell", "P", "MSFT")
    assert sent == []
    assert push.flush(sconn) == 2
    titles = [p["title"] for _, p in sent]
    assert "MSFT: verkaufen" in titles and "3 neue Signale" in titles
    sig = next(p for _, p in sent if p["title"] == "3 neue Signale")
    assert "SAP.DE long: Momentum" in sig["message"]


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
