"""Web-Push (webpush.py): Geräte anmelden, senden, nachts vormerken, abgemeldete Geräte entfernen."""
import base64
import os
import time

import pytest

pytest.importorskip("pywebpush")
from find_stocks import datenschutz, push, webpush  # noqa: E402

SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc123", "keys": {"p256dh": "BPkey", "auth": "authkey"}}


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(webpush, "_webpush", lambda info, data: out.append((info["endpoint"], data)))
    return out


@pytest.mark.parametrize("url,ok", [
    ("https://fcm.googleapis.com/fcm/send/x", True),
    ("https://web.push.apple.com/QGx", True),
    ("https://updates.push.services.mozilla.com/wpush/v2/x", True),
    ("https://wns2-db5p.notify.windows.com/w/?token=x", True),
    ("http://fcm.googleapis.com/x", False),
    ("https://127.0.0.1/x", False),
    ("https://fcm.googleapis.com.evil.example/x", False),
    ("https://evil.example/fcm.googleapis.com", False),
])
def test_only_known_push_services(url, ok):
    assert webpush.valid_endpoint(url) is ok


def test_key_is_created_private_and_public_key_has_right_shape(home):
    pub = webpush.public_key()
    assert len(base64.urlsafe_b64decode(pub + "==")) == 65                 # unkomprimierter P-256-Punkt
    assert oct(os.stat(home / "vapid_private.pem").st_mode & 0o777) == "0o600"
    assert webpush.public_key() == pub                                       # bleibt gleich


def test_device_turns_push_on_without_ntfy(conn, sent):
    assert push.settings(conn)["on"] is False
    with pytest.raises(ValueError):
        webpush.subscribe(conn, {"endpoint": "https://evil.example/x", "keys": SUB["keys"]})
    webpush.subscribe(conn, SUB, "iPhone")
    st = push.settings(conn)
    assert st["devices"] == 1 and st["on"] is True and st["topic"] == "" and st["vapid_public"]
    assert push.send(conn, "Stop erreicht", "SAP unter 180 €", "stop_hit") is True
    assert sent and sent[0][0] == SUB["endpoint"] and "SAP unter 180" in sent[0][1]


def test_night_messages_wait_for_the_morning(conn, sent):
    webpush.subscribe(conn, SUB)
    morning = int(time.time()) + 8 * 3600
    push.send(conn, "Heute zu tun", "3 Hinweise", "todo", delay=morning)
    assert sent == []
    assert webpush.deliver_due(conn) == 0
    assert webpush.deliver_due(conn, now=morning + 1) == 1 and len(sent) == 1
    assert webpush.deliver_due(conn, now=morning + 2) == 0                  # nur einmal


def test_gone_device_is_removed(conn, monkeypatch):
    class Gone(Exception):
        response = type("R", (), {"status_code": 410})()

    def boom(info, data):
        raise Gone()
    webpush.subscribe(conn, SUB)
    monkeypatch.setattr(webpush, "_webpush", boom)
    assert webpush.send_now(conn, {"title": "x"}) == 0
    assert webpush.count(conn) == 0


def test_kein_geraet_erreicht_ist_kein_erfolg_und_wird_nachgeholt(conn, sent, monkeypatch):
    """Früher: send() True, „zuletzt gesendet“ gesetzt, Nachricht verloren."""
    webpush.subscribe(conn, SUB)
    ok = webpush._webpush

    def boom(info, data):
        raise OSError("Netz weg")
    monkeypatch.setattr(webpush, "_webpush", boom)
    t0 = time.time()
    assert push.send(conn, "SAP.DE: Stop 95 erreicht", "x", "stop_hit") is False
    st = push.settings(conn)
    assert "kein Gerät erreicht" in st["last_error"] and st["last_sent"] == ""
    assert webpush.deliver_due(conn, now=t0 + 660) == 0                      # weiter gestört: bleibt vorgemerkt
    monkeypatch.setattr(webpush, "_webpush", ok)
    assert webpush.deliver_due(conn, now=t0 + 1400) == 1 and "Stop 95 erreicht" in sent[0][1]
    assert webpush.deliver_due(conn, now=t0 + 9999) == 0
    monkeypatch.setattr(webpush, "_webpush", boom)
    push.send(conn, "Alt", "x", "stop_hit")
    assert webpush.deliver_due(conn, now=t0 + 13 * 3600) == 0                # nach 12 Stunden überholt
    assert conn.execute("SELECT COUNT(*) FROM push_outbox").fetchone()[0] == 0


def test_zwei_stops_ersetzen_sich_nicht(conn, sent):
    """Gleiche Kennung (tag) heißt für den Browser: alte Meldung ohne Ton ersetzen."""
    import json
    from pathlib import Path
    webpush.subscribe(conn, SUB)
    push.send(conn, "SAP.DE: Stop 95,00 € erreicht", "x", "stop_hit")
    push.send(conn, "ALV.DE: Stop 95,00 € erreicht", "x", "stop_hit")
    tags = [json.loads(data)["tag"] for _, data in sent]
    assert len(set(tags)) == 2
    sw = (Path(push.__file__).parent / "web" / "static" / "sw.js").read_text(encoding="utf-8")
    assert "renotify: Boolean(d.tag)" in sw


def test_export_leaves_out_device_keys(conn):
    webpush.subscribe(conn, SUB, "iPhone")
    rows = datenschutz.export(conn, None)["tabellen"]["push_subscriptions"]
    assert rows == [{"created": rows[0]["created"], "user_agent": "iPhone"}]
