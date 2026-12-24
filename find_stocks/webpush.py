"""Web-Push: Benachrichtigungen direkt an Browser und Home-Bildschirm-App (iPhone ab iOS 16.4), ohne ntfy.

- Jedes Gerät meldet sich mit einer Push-Adresse des Browser-Herstellers an (`push_subscriptions`, je Kunde).
- Der Server signiert mit einem eigenen VAPID-Schlüssel: FIND_STOCKS_VAPID_KEY_FILE (Server) oder
  `<FIND_STOCKS_HOME>/vapid_private.pem`, das beim ersten Bedarf angelegt wird (Mac).
- Web-Push kennt keine geplante Zustellung. Was nachts entsteht (Tageslauf), wartet in `push_outbox` und geht
  morgens raus (`deliver_due`, läuft im Stop-Wächter alle paar Minuten).
- Nur Push-Adressen der bekannten Dienste werden angenommen: Sonst könnte jemand den Server Anfragen an beliebige
  Adressen schicken lassen.
"""
from __future__ import annotations

import base64
import json
import os
import time
import traceback
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from . import sql
from .config import home_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS push_subscriptions (
    endpoint TEXT PRIMARY KEY, p256dh TEXT NOT NULL, auth TEXT NOT NULL, created TEXT NOT NULL, user_agent TEXT
);
CREATE TABLE IF NOT EXISTS push_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT, not_before INTEGER NOT NULL, payload TEXT NOT NULL
);
"""

# Push-Dienste von Chrome/Android/Edge, Firefox, Safari/iOS, Windows
_HOSTS = ("fcm.googleapis.com", "android.googleapis.com", "updates.push.services.mozilla.com",
          "push.services.mozilla.com", "web.push.apple.com", "notify.windows.com")


def ensure(conn) -> None:
    if {"push_subscriptions", "push_outbox"} <= set(sql.tables(conn)):
        return
    from . import mandanten
    conn.executescript(SCHEMA)
    mandanten.protect(conn, "push_subscriptions")
    mandanten.protect(conn, "push_outbox")
    conn.commit()


# ---------- Schlüssel ----------

def _key_file() -> Path:
    return Path(os.environ.get("FIND_STOCKS_VAPID_KEY_FILE") or home_dir() / "vapid_private.pem")


def _vapid():
    from py_vapid import Vapid
    path = _key_file()
    if not path.exists():
        _create_key(path)
    return Vapid.from_file(str(path))


def _create_key(path: Path) -> None:
    """Neuen Schlüssel anlegen, ohne je einen vorhandenen zu überschreiben: erst vollständig in eine eigene
    Datei (nur für den Besitzer lesbar), dann per Hardlink an den Zielnamen. Legen zwei Prozesse gleichzeitig an,
    gewinnt der erste; der zweite nimmt dessen Schlüssel (sonst wären angemeldete Geräte stumm)."""
    from py_vapid import Vapid
    v = Vapid()
    v.generate_keys()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(v.private_pem())
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, path)
        except FileExistsError:
            pass   # ein anderer Prozess war schneller: dessen Schlüssel gilt
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def public_key() -> str | None:
    """Öffentlicher Schlüssel für pushManager.subscribe (applicationServerKey), base64url."""
    try:
        from cryptography.hazmat.primitives import serialization
        raw = _vapid().public_key.public_bytes(serialization.Encoding.X962,
                                               serialization.PublicFormat.UncompressedPoint)
    except ImportError:   # Mac-Image ohne Zusatzpakete: dann eben nur ntfy
        return None
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _subject() -> str:
    return os.environ.get("FIND_STOCKS_VAPID_SUBJECT", "mailto:push@localhost")


# ---------- Geräte ----------

def valid_endpoint(endpoint: str) -> bool:
    u = urlparse(endpoint or "")
    host = (u.hostname or "").lower()
    return (u.scheme == "https" and len(endpoint) < 1000
            and any(host == h or host.endswith("." + h) for h in _HOSTS))


def subscribe(conn, sub: dict, user_agent: str | None = None) -> None:
    ensure(conn)
    endpoint = str((sub or {}).get("endpoint", ""))
    keys = (sub or {}).get("keys") or {}
    if not valid_endpoint(endpoint) or not keys.get("p256dh") or not keys.get("auth"):
        raise ValueError("Unbekannter Push-Dienst oder unvollständige Anmeldung.")
    sql.upsert(conn, "push_subscriptions", (endpoint, str(keys["p256dh"])[:200], str(keys["auth"])[:100],
                                            datetime.now().isoformat(timespec="seconds"), (user_agent or "")[:200]))
    conn.commit()


def unsubscribe(conn, endpoint: str) -> bool:
    ensure(conn)
    n = conn.execute("DELETE FROM push_subscriptions WHERE endpoint=?", (endpoint,)).rowcount
    conn.commit()
    return n > 0


def count(conn) -> int:
    ensure(conn)
    return conn.execute("SELECT COUNT(*) FROM push_subscriptions").fetchone()[0]


# ---------- Senden ----------

def _webpush(sub_info: dict, data: str) -> None:   # in Tests ersetzt
    from pywebpush import webpush
    webpush(subscription_info=sub_info, data=data, vapid_private_key=str(_key_file()),
            vapid_claims={"sub": _subject()}, ttl=12 * 3600, timeout=10)   # ohne Grenze hinge der Stop-Wächter mit


def send_now(conn, payload: dict) -> int:
    """An alle Geräte des Kunden. Abgemeldete Geräte (404/410) werden entfernt. Gibt die Zahl der Zustellungen zurück."""
    ensure(conn)
    _vapid()   # Schlüssel anlegen, falls noch keiner da ist
    data = json.dumps(payload, ensure_ascii=False)
    sent = 0
    for endpoint, p256dh, auth in conn.execute("SELECT endpoint, p256dh, auth FROM push_subscriptions").fetchall():
        try:
            _webpush({"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}}, data)
            sent += 1
        except Exception as exc:  # noqa: BLE001
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (404, 410):   # Gerät hat Push abbestellt oder die App gelöscht
                conn.execute("DELETE FROM push_subscriptions WHERE endpoint=?", (endpoint,))
                conn.commit()
            else:
                traceback.print_exc()
    return sent


def send(conn, title: str, body: str, url: str = "/", tag: str = "", not_before: int | None = None,
         retry: bool = True) -> int:
    """Sofort senden oder (not_before in der Zukunft, Unix-Zeit) für den Morgen vormerken. Erreicht die Nachricht kein
    Gerät, holt der Stop-Wächter sie nach (`retry`)."""
    payload = {"title": title[:200], "body": body[:1000], "url": url or "/", "tag": tag}
    now = time.time()
    if not_before and not_before > now:
        ensure(conn)
        _queue(conn, payload, not_before)
        return 0
    return _send_or_queue(conn, payload, now, since=now) if retry else send_now(conn, payload)


RETRY_SECONDS = 600           # kein Gerät erreicht (Netz weg, Push-Dienst gestört): so lange warten, dann erneut
RETRY_MAX_AGE = 12 * 3600     # danach ist die Meldung überholt; sie steht weiter in der App


def _queue(conn, payload: dict, not_before: float) -> None:
    conn.execute("INSERT INTO push_outbox (not_before, payload) VALUES (?, ?)",
                 (int(not_before), json.dumps(payload, ensure_ascii=False)))
    conn.commit()


def _send_or_queue(conn, payload: dict, now: float, since: float) -> int:
    sent = send_now(conn, payload)
    if not sent and count(conn) and now - since < RETRY_MAX_AGE:   # abgemeldete Geräte (410) zählen nicht mehr
        _queue(conn, {**payload, "since": int(since)}, now + RETRY_SECONDS)
    return sent


def deliver_due(conn, now: float | None = None) -> int:
    """Vorgemerkte Nachrichten, deren Zeit gekommen ist, zustellen (Stop-Wächter, alle paar Minuten)."""
    ensure(conn)
    now = now or time.time()
    rows = conn.execute("SELECT id, payload, not_before FROM push_outbox WHERE not_before<=? ORDER BY id",
                        (int(now),)).fetchall()
    sent = 0
    for rid, payload, not_before in rows:
        conn.execute("DELETE FROM push_outbox WHERE id=?", (rid,))
        conn.commit()
        p = json.loads(payload)
        sent += _send_or_queue(conn, p, now, since=p.get("since", not_before))
    return sent
