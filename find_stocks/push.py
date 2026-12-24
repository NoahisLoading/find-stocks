"""Push-Nachrichten aufs Handy über ntfy (https://ntfy.sh): kostenlos, ohne Konto.

Einrichtung: ntfy-App installieren (iPhone/Android), in find-stocks unter Profil › Push-Alarme ein Thema
erzeugen lassen und dieses Thema in der App abonnieren. Wer das Thema kennt, kann mitlesen, deshalb ist es
ein langer Zufallsname. Statt ntfy.sh geht auch ein eigener ntfy-Server (push_server). Wer das Thema
zusätzlich schützen will (reserviertes Thema bei ntfy.sh oder eigener Server mit Anmeldung), hinterlegt einen
Zugangsschlüssel: Umgebungsvariable FIND_STOCKS_NTFY_TOKEN oder Datei <home>/ntfy_token (eine Zeile). Er wird
nur als Authorization-Header gesendet und nie angezeigt.

Ruhe-Modus: aufs Handy kommt nur, was eine Handlung verlangt.
- Sofort (im Handel, Stop-Wächter): Stop erreicht, Kurs nahe am Stop, Ziel erreicht. Ein erreichter Stop kommt
  nur einmal aufs Handy (auch nicht noch einmal als "Regel ausgelöst" im Tageslauf), danach steht er nur in der
  App; nach 3 Tagen ohne eingetragenen Verkauf einmal eine Erinnerung.
- Eine Nachricht nach dem Tageslauf ("Heute zu tun"): Verkaufen, Stop nachziehen, Makro-Ampel wechselt (nur am Monatsentscheid),
  neue Kaufsignale (nur wenn der Screener-Anteil unter der eigenen Obergrenze liegt), Sparplan morgen,
  Umschichten (Screener über Obergrenze), eigene Kursalarme. Nach 21 Uhr kommt sie erst am Morgen
  (push.morning in settings.yaml).
- Alles andere (News, Watchlist-Termine, Marktnotizen, Dividenden ...) steht nur in der App und wird freitags in
  der Wochenzusammenfassung gezählt, zusammen mit dem Wochenbericht gegen den Welt-ETF.
Welche Arten einzeln kommen, steht in app_state (push_kinds).
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
import traceback
import urllib.request
from collections import defaultdict
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Callable

import pandas as pd

DEFAULT_SERVER = "https://ntfy.sh"
# kind des Hinweises -> Beschriftung in der App (Reihenfolge = Reihenfolge der Knöpfe)
KINDS = {
    "stop_hit": "Stop erreicht (sofort)",
    "stop_nah": "Kurs nahe am Stop (sofort)",
    "ziel": "Ziel erreicht (sofort)",
    "verkauf": "Eigene Regel ausgelöst (Tageslauf)",
    "stop": "Nachzieh-Regel ergibt neuen Stop",
    "ampel": "Konjunktur-Ampel wechselt (Monatsentscheid)",
    "signal": "Kaufsignale im erlaubten Anteil für Einzelaktien",
    "sparplan": "Sparplan morgen fällig",
    "rebalancing": "Einzelaktien über Obergrenze",
    "kursalarm": "Eigene Kursalarme",
    "woche": "Wochenzusammenfassung (freitags)",
    "watch": "Watchlist-Termine und -Signale",
    "news": "Wichtige News",
    "markt": "Markt- und Zinsnotizen",
}
QUIET_KINDS = ("watch", "news", "markt")          # nur App und Wochenzusammenfassung
DEFAULT_KINDS = tuple(k for k in KINDS if k not in QUIET_KINDS)
RUHE_VERSION = "1"                               # einmalig auf die neuen Standard-Arten umstellen
PRIORITY = {"stop_hit": 5, "stop_nah": 4, "verkauf": 4, "ziel": 4, "ampel": 4, "rebalancing": 3, "signal": 3,
            "stop": 3, "sparplan": 3, "kursalarm": 3, "woche": 2}
TAGS: dict[str, list[str]] = {}   # keine ntfy-Tags: ntfy zeigt sie als Emojis (Projektvorgabe: keine Emojis)
# Kurzname je Art für die Sammelnachricht und die Wochenzusammenfassung
SHORT = {"stop_hit": "Stop erreicht", "stop_nah": "nahe am Stop", "ziel": "Ziel erreicht", "verkauf": "Regel ausgelöst",
         "stop": "Neuer Stop laut Regel", "ampel": "Konjunktur-Ampel", "signal": "Kaufsignal", "sparplan": "Sparplan",
         "rebalancing": "Einzelaktien über Obergrenze", "kursalarm": "Kursalarm", "watch": "Watchlist", "news": "News",
         "markt": "Markt", "warnung": "Hinweise zu Positionen", "dividende": "Dividenden", "split": "Splits"}

_local = threading.local()
Sender = Callable[[str, dict], None]


# ------------------------------------------------------------------ Einstellungen

def _kv(conn, key, default=None):
    from . import kundenstand
    return kundenstand.get(conn, key, default)   # je Kunde (auf dem Server getrennt)


def _kv_set(conn, key, value) -> None:
    from . import kundenstand
    kundenstand.put(conn, key, value)


def _migrate(conn) -> None:
    if _kv(conn, "push_ruhe") != RUHE_VERSION:
        # Ruhe-Modus: alte Auswahl (News, Watchlist ...) einmalig auf die neuen Standard-Arten setzen
        _kv_set(conn, "push_kinds", ",".join(DEFAULT_KINDS))
        _kv_set(conn, "push_ruhe", RUHE_VERSION)


def _devices(conn) -> int:
    try:
        from . import webpush
        return webpush.count(conn)
    except Exception:  # noqa: BLE001  (Push ist Zusatz)
        traceback.print_exc()
        return 0


def _vapid_public() -> str | None:
    try:
        from . import webpush
        return webpush.public_key()
    except Exception:  # noqa: BLE001
        return None


def settings(conn) -> dict:
    env = os.environ.get("FIND_STOCKS_NTFY_TOPIC", "").strip()
    topic = env or _kv(conn, "push_topic", "") or ""
    _migrate(conn)
    kinds = _kv(conn, "push_kinds")
    devices = _devices(conn)
    return {
        "topic": topic, "from_env": bool(env), "server": (_kv(conn, "push_server") or DEFAULT_SERVER).rstrip("/"),
        "on": (bool(topic) or devices > 0) and _kv(conn, "push_on", "1") == "1",
        "devices": devices,   # Web-Push: Browser/Home-Bildschirm-Apps dieses Kunden
        "vapid_public": _vapid_public(),
        "kinds": [k for k in (kinds.split(",") if kinds is not None else DEFAULT_KINDS) if k in KINDS],
        "app_url": _kv(conn, "push_app_url", "") or "",
        "last_error": _kv(conn, "push_last_error", "") or "",
        "last_sent": _kv(conn, "push_last_sent", "") or "",
        "labels": KINDS,
        "morning": morning_time(),
        "weekly_last": _kv(conn, "push_weekly_last", "") or "",
        "token": access_token() is not None,   # nur ob einer hinterlegt ist, nie der Schlüssel selbst
    }


def _cfg() -> dict:
    try:
        from . import config
        return config.settings().get("push", {}) or {}
    except Exception:  # noqa: BLE001
        return {}


def morning_time() -> str:
    """Uhrzeit, zu der die Sammelnachricht kommt, wenn der Tageslauf nachts endet ("" = sofort)."""
    return str(_cfg().get("morning", "07:30") or "")


def stop_near_pct() -> float:
    return float(_cfg().get("stop_near_pct", 2.0) or 0)


def morning_delay(now: datetime | None = None, at: str | None = None) -> int | None:
    """Zwischen 21 und 7 Uhr: Unix-Zeit des nächsten Morgens (ntfy liefert dann erst um diese Zeit), sonst None."""
    now = now or datetime.now()
    at = morning_time() if at is None else at
    if not at or dtime(7, 0) <= now.time() < dtime(21, 0):
        return None
    hh, mm = (int(x) for x in at.split(":"))
    target = datetime.combine(now.date(), dtime(hh, mm))
    if target <= now:
        target += timedelta(days=1)
    return int(target.timestamp())


def new_topic() -> str:
    # 32 Zeichen Zufall (rund 160 Bit): nicht zu erraten, auch wenn ntfy.sh öffentliche Themen hat
    return "find-stocks-" + secrets.token_urlsafe(24).replace("_", "x").replace("-", "y").lower()[:32]


def access_token() -> str | None:
    """Optionaler ntfy-Zugangsschlüssel (Env oder Datei), nie ins Repo, nie in die App."""
    env = os.environ.get("FIND_STOCKS_NTFY_TOKEN", "").strip()
    if env:
        return env
    from . import config
    p = config.home_dir() / "ntfy_token"
    try:
        return p.read_text(encoding="utf-8").strip() or None if p.is_file() else None
    except OSError:
        return None


def update(conn, b: dict) -> dict:
    """Einstellungen aus der App speichern. Leeres Thema schaltet Push aus."""
    _migrate(conn)
    if b.get("generate"):
        _kv_set(conn, "push_topic", new_topic())
    elif "topic" in b:
        t = str(b["topic"] or "").strip()
        if t and (len(t) < 8 or not all(ch.isalnum() or ch in "-_" for ch in t)):
            raise ValueError("Thema: mindestens 8 Zeichen, nur Buchstaben, Ziffern, - und _")
        _kv_set(conn, "push_topic", t)
    if "on" in b:
        _kv_set(conn, "push_on", "1" if b["on"] else "0")
    if "kinds" in b:
        _kv_set(conn, "push_kinds", ",".join(k for k in b["kinds"] if k in KINDS))
    if "server" in b:
        s = str(b["server"] or "").strip()
        if s and not s.startswith(("https://", "http://")):
            raise ValueError("Server muss mit https:// beginnen")
        if s and _multi() and (why := _blocked_server(s, resolve=False)):
            raise ValueError(why)
        _kv_set(conn, "push_server", s)
    if "app_url" in b:
        _kv_set(conn, "push_app_url", str(b["app_url"] or "").strip())
    return settings(conn)


# ------------------------------------------------------------------ Versand

def _multi() -> bool:
    return os.environ.get("FIND_STOCKS_MODE", "single") != "single"


def _origin(url: str) -> tuple[str, str, int | None]:
    from urllib.parse import urlsplit
    u = urlsplit(url.strip())
    port = u.port or {"https": 443, "http": 80}.get(u.scheme.lower())
    return u.scheme.lower(), (u.hostname or "").lower().rstrip("."), port


def operator_servers() -> list[str]:
    """Server, an die der Zugangsschlüssel des Betreibers gehen darf: ntfy.sh und FIND_STOCKS_NTFY_SERVER."""
    own = os.environ.get("FIND_STOCKS_NTFY_SERVER", "").strip()
    return [DEFAULT_SERVER] + ([own] if own else [])


def token_for(server: str) -> str | None:
    """Zugangsschlüssel für diesen Server. Server (mehrere Kunden): nur an den Standard-/Betreiber-Server, nie an
    eine Adresse, die ein Kunde eingetragen hat. Mac: der Schlüssel gehört dem, der auch den Server einträgt."""
    token = access_token()
    if token and _multi() and _origin(server) not in {_origin(s) for s in operator_servers()}:
        return None
    return token


def _bad_ip(ip: str) -> bool:
    import ipaddress
    try:
        a = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    if getattr(a, "ipv4_mapped", None):
        a = a.ipv4_mapped
    return (a.is_private or a.is_loopback or a.is_link_local or a.is_reserved or a.is_multicast
            or a.is_unspecified)


def _blocked_server(url: str, resolve: bool = True) -> str | None:
    """Server-Betrieb: keine Adressen im eigenen Netz (Schutz vor Anfragen an interne Dienste, z. B. 169.254.169.254).
    Gibt den Grund zurück oder None."""
    _, host, _ = _origin(url)
    why = "Push-Server: nur öffentliche Adressen (kein localhost, keine internen Netze)"
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        return why
    if "." not in host and ":" not in host:   # Hostname ohne Punkt (Netz-intern); IPv6 hat Doppelpunkte
        return why
    if _bad_ip(host):
        return why
    if resolve:
        import socket
        try:
            infos = socket.getaddrinfo(host, None)
        except OSError:
            return None   # nicht auflösbar: der Versand scheitert ohnehin
        if any(_bad_ip(info[4][0]) for info in infos):
            return why
    return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D102  (keine Weiterleitung an andere Adressen)
        return None


def _http_send(server: str, payload: dict) -> None:
    headers = {"Content-Type": "application/json", "User-Agent": "find-stocks"}
    multi = _multi()
    if multi and (why := _blocked_server(server)):
        raise ValueError(why)
    token = token_for(server)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(server, data=json.dumps(payload).encode(), method="POST", headers=headers)
    opener = urllib.request.build_opener(_NoRedirect) if multi else None
    with (opener.open(req, timeout=10) if opener else urllib.request.urlopen(req, timeout=10)) as r:
        r.read()


_sender: Sender = _http_send


def send(conn, title: str, message: str, kind: str = "", priority: int | None = None, force: bool = False,
         delay: int | None = None) -> bool:
    """Eine Nachricht an das ntfy-Thema. Fehler (Netz weg) werden gemerkt, nicht geworfen.
    delay: Unix-Zeit, ab der ntfy zustellt (geplante Zustellung). Lehnt der Server das ab, sofort senden."""
    st = settings(conn)
    if not (st["topic"] or st["devices"]) or (not st["on"] and not force):
        return False
    web = False
    if st["devices"]:   # Web-Push an Browser/Home-Bildschirm-App; nachts vorgemerkt bis zum Morgen
        try:
            from . import webpush
            # Kennung je Meldung, nicht je Art: Der Browser ersetzt Meldungen mit gleicher Kennung ohne Ton. Mit
            # „stop_hit“ für alle hätte der Stop der zweiten Aktie den der ersten still überschrieben.
            web = bool(webpush.send(conn, title, message or title, st["app_url"] or "/", f"{kind}:{title}"[:200],
                                    not_before=delay, retry=not force)) or bool(delay)
            if web:
                _kv_set(conn, "push_last_sent", datetime.now().isoformat(timespec="seconds"))
            else:
                _kv_set(conn, "push_last_error", f"{datetime.now():%d.%m. %H:%M}: Web-Push: kein Gerät erreicht")
        except Exception as exc:  # noqa: BLE001
            _kv_set(conn, "push_last_error", f"{datetime.now():%d.%m. %H:%M}: Web-Push: {exc}")
            traceback.print_exc()
    if not st["topic"]:
        return web
    payload = {"topic": st["topic"], "title": title[:200], "message": message[:3500] or title,
               "priority": priority or PRIORITY.get(kind, 3), "tags": TAGS.get(kind, [])}
    if st["app_url"]:
        payload["click"] = st["app_url"]
    try:
        try:
            _sender(st["server"], {**payload, "delay": str(delay)} if delay else payload)
        except Exception:  # noqa: BLE001  (eigener Server ohne geplante Zustellung: dann eben sofort)
            if not delay:
                raise
            _sender(st["server"], payload)
        _kv_set(conn, "push_last_sent", datetime.now().isoformat(timespec="seconds"))
        _kv_set(conn, "push_last_error", "")
        return True
    except Exception as exc:  # noqa: BLE001  (Push ist Zusatz, darf nichts abbrechen)
        _kv_set(conn, "push_last_error", f"{datetime.now():%d.%m. %H:%M}: {exc}")
        traceback.print_exc()
        if not force:   # Testnachricht nicht nachholen
            _remember_failed(conn, payload)
        return False


RETRY_KEY = "push_nachholen"
RETRY_HOURS = 12     # danach ist die Meldung überholt; sie steht weiter in der App
RETRY_MAX = 20


def _remember_failed(conn, payload: dict) -> None:
    """Nicht zugestellte Nachricht für den Stop-Wächter vormerken. Ohne das ginge ein Stop-Alarm bei einem einzigen
    Netzfehler verloren: stop_event und add_alert haben ihn da schon als gemeldet verbucht."""
    items = json.loads(_kv(conn, RETRY_KEY) or "[]")
    # ohne Thema: Es ist ein Geheimnis und gehört nicht in den Datenexport; beim Nachholen gilt das aktuelle
    items.append({"id": secrets.token_hex(6), "created": time.time(),
                  "payload": {k: v for k, v in payload.items() if k != "topic"}})
    _kv_set(conn, RETRY_KEY, json.dumps(items[-RETRY_MAX:], ensure_ascii=False))


def retry_failed(conn, now: float | None = None) -> int:
    """Vorgemerkte Nachrichten erneut schicken (Stop-Wächter, alle paar Minuten). Beim ersten Fehler ist Schluss bis
    zum nächsten Durchlauf. Gibt die Zahl der zugestellten Nachrichten zurück."""
    items = json.loads(_kv(conn, RETRY_KEY) or "[]")
    if not items:
        return 0
    now = now or time.time()
    st = settings(conn)
    done, sent = set(), 0
    for i in items:
        if not (st["on"] and st["topic"]) or now - i["created"] > RETRY_HOURS * 3600:
            done.add(i["id"])
            continue
        payload = {**i["payload"], "topic": st["topic"]}
        if int(payload.get("delay") or 0) <= now + 60:   # Zustellzeit am Morgen schon vorbei: sofort
            payload.pop("delay", None)
        try:
            _sender(st["server"], payload)
        except Exception as exc:  # noqa: BLE001
            _kv_set(conn, "push_last_error", f"{datetime.now():%d.%m. %H:%M}: {exc}")
            break
        done.add(i["id"])
        sent += 1
        _kv_set(conn, "push_last_sent", datetime.now().isoformat(timespec="seconds"))
        _kv_set(conn, "push_last_error", "")
    if done:   # neu lesen: Während des Sendens kann der Tageslauf etwas vorgemerkt haben
        rest = [i for i in json.loads(_kv(conn, RETRY_KEY) or "[]") if i["id"] not in done]
        _kv_set(conn, RETRY_KEY, json.dumps(rest, ensure_ascii=False))
    return sent


def notify(conn, kind: str, title: str, detail: str = "", profile: str | None = None, ticker: str | None = None) -> None:
    """Von add_alert aufgerufen, wenn ein neuer Hinweis entsteht. Im Sammelmodus nur vormerken."""
    st = settings(conn)
    if not st["on"] or kind not in st["kinds"]:
        return
    if profile and _managed(conn, profile):   # Papier-Profil, das die App selbst verwaltet: nur in der App
        return
    item = {"kind": kind, "title": title, "detail": detail or "", "profile": profile, "ticker": ticker}
    if getattr(_local, "batch", None) is not None:
        _local.batch.append(item)
    else:
        _send_items(conn, [item])


STOP_REMIND_DAYS = 3   # Stop erreicht, Verkauf noch nicht eingetragen: nach so vielen Tagen einmal erinnern


def would_push(conn, kind: str, profile: str | None) -> bool:
    st = settings(conn)
    return st["on"] and kind in st["kinds"] and not (profile and _managed(conn, profile))


def stop_event(conn, kind: str, profile: str | None, position_id, stop: float, today: date | None = None) -> str:
    """Ein erreichter Stop ist ein Ereignis (Position, Art, Stop-Kurs) und kommt nur einmal aufs Handy, egal ob
    zuerst der Stop-Wächter oder der Tageslauf ("Regel ausgelöst") es meldet. Danach steht es nur in der App;
    ist der Verkauf nach STOP_REMIND_DAYS Tagen noch nicht eingetragen, kommt einmal eine Erinnerung.
    Rückgabe: "neu" (pushen), "erinnern" (einmal pushen), "still" (nur App). Gemerkt wird nur, was wirklich aufs
    Handy ginge (Ruhe-Modus: ist die Art abgeschaltet, zählt die Meldung nicht als geschickt)."""
    if not would_push(conn, kind, profile):
        return "still"
    today = today or date.today()
    key = f"push_stopevent:{profile or ''}:{position_id}:{round(float(stop), 4)}"
    first = _kv(conn, key)
    if not first:
        _kv_set(conn, key, today.isoformat())
        return "neu"
    if first.endswith("+"):
        return "still"
    if (today - date.fromisoformat(first[:10])).days >= STOP_REMIND_DAYS:
        _kv_set(conn, key, first + "+")
        return "erinnern"
    return "still"


def _managed(conn, profile: str) -> bool:
    try:
        row = conn.execute("SELECT autopilot FROM profiles WHERE name=?", (profile,)).fetchone()
    except Exception:  # noqa: BLE001  (alte Datenbank ohne Spalte)
        return False
    return bool(row and row[0])


def begin_batch() -> None:
    _local.batch = []


def flush(conn) -> int:
    """Gesammelte Meldungen bündeln und schicken. Gibt die Zahl der Nachrichten zurück."""
    items = getattr(_local, "batch", None) or []
    _local.batch = None
    return _send_items(conn, items)


def _line(i: dict, multi: bool) -> str:
    pre = f"[{i['profile']}] " if multi and i["profile"] else ""
    title = i["title"].removeprefix("Neues Signal: ")
    return f"• {pre}{title}" + (f": {i['detail']}" if i["detail"] else "")


def _send_items(conn, items: list[dict], now: datetime | None = None) -> int:
    """Einzelne Meldung sofort; mehrere (Tageslauf) als eine Nachricht "Heute zu tun", wichtigste zuerst.
    Endet der Tageslauf nachts, stellt ntfy die Sammelnachricht erst am Morgen zu."""
    if not items:
        return 0
    multi = len({i["profile"] for i in items if i["profile"]}) > 1
    if len(items) == 1:
        i = items[0]
        pre = f"[{i['profile']}] " if multi and i["profile"] else ""
        delay = None if i["kind"] in ("stop_hit", "stop_nah", "ziel") else morning_delay(now)
        return int(send(conn, pre + i["title"], i["detail"], i["kind"], delay=delay))
    order = list(KINDS)
    items = sorted(items, key=lambda i: (-PRIORITY.get(i["kind"], 3), order.index(i["kind"]) if i["kind"] in order else 99))
    counts: dict[str, int] = defaultdict(int)
    for i in items:
        counts[i["kind"]] += 1
    head = ", ".join(f"{n}× {SHORT.get(k, k)}" if n > 1 else SHORT.get(k, k) for k, n in counts.items())
    prio = max(PRIORITY.get(i["kind"], 3) for i in items)
    ok = send(conn, f"Heute zu tun: {head}"[:200], "\n".join(_line(i, multi) for i in items), "todo",
              priority=prio, delay=morning_delay(now))
    return int(ok)


# ------------------------------------------------------------------ Wochenzusammenfassung

def weekly_due(conn, today: date | None = None) -> bool:
    """Freitags (oder wenn die letzte Zusammenfassung über eine Woche her ist) einmal."""
    today = today or date.today()
    last = _kv(conn, "push_weekly_last", "") or ""
    if last == today.isoformat():
        return False
    if today.weekday() == 4:
        return True
    return bool(last) and last <= (today - timedelta(days=8)).isoformat()


def weekly_digest(conn, report: dict | None = None, today: date | None = None, force: bool = False) -> bool:
    """Eine ruhige Nachricht pro Woche: Depots gegen den Welt-ETF und was nur in der App steht."""
    st = settings(conn)
    today = today or date.today()
    if not st["on"] or "woche" not in st["kinds"] or not (force or weekly_due(conn, today)):
        return False
    lines = []
    for r in (report or {}).get("profiles", []):
        if r.get("diff") is None:
            continue
        diff = f"{r['diff']:+,.0f} €".replace(",", ".")
        week = (r.get("week") or {}).get("pct")
        lines.append(f"• {r['profile']}: {diff} gegen den ETF" + (f", Woche {week:+.1f} %".replace(".", ",")
                                                                    if week is not None else ""))
    since = (today - timedelta(days=7)).isoformat()
    counts = defaultdict(int)
    for r in conn.execute("SELECT kind, COUNT(*) FROM alerts WHERE substr(created,1,10)>? GROUP BY kind", (since,)):
        if r[0] not in st["kinds"]:
            counts[r[0]] += r[1]
    if counts:
        lines.append("Nur in der App (nichts dringend): " + ", ".join(
            f"{n} {SHORT.get(k, k)}" for k, n in sorted(counts.items(), key=lambda x: -x[1])))
    if not lines:
        lines.append("Keine Hinweise diese Woche.")
    ok = send(conn, f"Wochenzusammenfassung KW {today.isocalendar()[1]}", "\n".join(lines), "woche",
              delay=morning_delay())
    if ok:
        _kv_set(conn, "push_weekly_last", today.isoformat())
    return ok


# ------------------------------------------------------------------ Stop-Wächter im Handel

def market_open(ticker: str, now: datetime) -> bool:
    """Handelszeit der Heimatbörse des Kurses, den Yahoo liefert (data.exchange_hours: Zeitzone je Börse,
    Sommerzeit über zoneinfo; Kanada wie New York, London, Asien je eigene Zeit). Bis 20 Minuten nach
    Handelsende (Schlussauktion). `now` ohne Zeitzone gilt als deutsche Zeit. Feiertage stören nicht:
    dann gibt es einfach keine neuen Kurse."""
    from zoneinfo import ZoneInfo
    from . import data
    hours = data.exchange_hours(ticker) or ("America/New_York", dtime(9, 30), dtime(16, 0))
    if now.tzinfo is None:
        now = now.replace(tzinfo=ZoneInfo("Europe/Berlin"))
    local = now.astimezone(ZoneInfo(hours[0]))
    if local.weekday() >= 5:
        return False
    start = datetime.combine(local.date(), hours[1], tzinfo=local.tzinfo)
    end = datetime.combine(local.date(), hours[2], tzinfo=local.tzinfo) + data.CLOSE_BUFFER
    return start <= local <= end


def intraday(tickers: list[str]) -> dict[str, dict]:
    """Heutiges Hoch, Tief und letzter Kurs je Ticker (5-Minuten-Kerzen von Yahoo)."""
    import yfinance as yf
    if not tickers:
        return {}
    from . import data
    with data.YAHOO_LOCK:   # nicht gleichzeitig mit dem Tageslauf (data.YAHOO_LOCK)
        raw = yf.download(tickers, period="1d", interval="5m", progress=False, auto_adjust=False,
                          group_by="ticker", threads=True)
    out = {}
    for t in tickers:
        try:
            df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
            df = df.dropna(subset=["Close"])
            if df.empty or df.index[-1].date() != date.today():
                continue
            out[t] = {"low": float(df["Low"].min()), "high": float(df["High"].max()), "last": float(df["Close"].iloc[-1]),
                      "time": df.index[-1].isoformat()}
        except Exception:  # noqa: BLE001
            continue
    return out


def _fmt(x: float) -> str:
    return f"{x:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def check_levels(positions: list[dict], quotes: dict[str, dict], near_pct: float = 0.0) -> list[tuple[str, str, str, str]]:
    """Positionen gegen den heutigen Kursverlauf: (kind, ticker, title, detail) für Stop, Ziel 1 und, mit
    near_pct > 0, "nahe am Stop" (letzter Kurs höchstens near_pct Prozent vom Stop entfernt)."""
    hits = []
    for p in positions:
        q = quotes.get(p["ticker"])
        if not q:
            continue
        cur = p.get("currency") or ""
        unit = "€" if cur == "EUR" else cur
        long = p["side"] == "long"
        stop = p.get("stop")
        if stop and (q["low"] <= stop if long else q["high"] >= stop):
            touched = q["low"] if long else q["high"]
            hits.append(("stop_hit", p["ticker"], f"{p['ticker']}: Stop {_fmt(stop)} {unit} erreicht",
                         f"Kurs heute bis {_fmt(touched)} {unit}, jetzt {_fmt(q['last'])} {unit}. "
                         "Prüfe beim Broker, ob die Stop-Order ausgeführt wurde, und trage den Verkauf ein."))
            continue
        if stop and near_pct > 0:
            gap = (q["last"] / stop - 1) * 100 if long else (1 - q["last"] / stop) * 100
            if 0 <= gap <= near_pct:
                hits.append(("stop_nah", p["ticker"], f"{p['ticker']}: Kurs nahe am Stop {_fmt(stop)} {unit}",
                             f"Jetzt {_fmt(q['last'])} {unit}, noch {_fmt(gap)[:-1]} % Abstand. "
                             + "Prüfe, ob die Stop-Order beim Broker liegt. Nicht nachträglich weiter weg setzen."))
                continue
        tp1 = p.get("tp1")
        if tp1 and not p.get("tp1_done") and (q["high"] >= tp1 if long else q["low"] <= tp1):
            hits.append(("ziel", p["ticker"], f"{p['ticker']}: Ziel {_fmt(tp1)} {unit} erreicht",
                         f"Jetzt {_fmt(q['last'])} {unit}. Was dann passiert, steht in deiner Regel."))
    return hits


def stop_watch_once(conn, add_alert, now: datetime | None = None, fetch=intraday) -> int:
    """Ein Durchlauf: offene Positionen mit Stop oder Ziel, deren Markt gerade handelt, prüfen."""
    now = now or datetime.now(timezone.utc)
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM positions WHERE open=1 AND (stop IS NOT NULL OR tp1 IS NOT NULL)")]
    rows = [r for r in rows if market_open(r["ticker"], now)]
    if not rows:
        return 0
    quotes = fetch(sorted({r["ticker"] for r in rows}))
    n = 0
    for r in rows:
        for kind, tk, title, detail in check_levels([r], quotes, stop_near_pct()):
            quiet = kind == "stop_hit" and stop_event(conn, kind, r["profile"], r["id"], r["stop"],
                                                      today=now.date()) == "still"
            add_alert(conn, kind, title, detail, "sell" if kind == "stop_hit" else "warn", r["profile"], tk,
                      quiet=quiet)
            n += 1
    return n
