"""Push-Nachrichten aufs Handy über ntfy (https://ntfy.sh): kostenlos, ohne Konto.

Einrichtung: ntfy-App installieren (iPhone/Android), in find-stocks unter Profil › Push-Alarme ein Thema
erzeugen lassen und dieses Thema in der App abonnieren. Wer das Thema kennt, kann mitlesen, deshalb ist es
ein langer Zufallsname. Statt ntfy.sh geht auch ein eigener ntfy-Server (push_server).

Welche Hinweise als Push kommen, steht in app_state (push_kinds). Im Tageslauf werden Meldungen gesammelt
und gebündelt verschickt (alle neuen Signale eines Profils in einer Nachricht), sonst sofort.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import traceback
import urllib.request
from collections import defaultdict
from datetime import date, datetime, time as dtime
from typing import Callable

import pandas as pd

DEFAULT_SERVER = "https://ntfy.sh"
# kind des Hinweises -> Beschriftung in der App
KINDS = {
    "signal": "Neue Signale aus dem Tageslauf",
    "stop_hit": "Stop erreicht (im Handel)",
    "ziel": "Ziel erreicht (im Handel)",
    "verkauf": "Verkaufen laut Tageslauf",
    "stop": "Stop nachziehen",
    "watch": "Watchlist-Marken",
    "news": "Wichtige News zu Depot und Watchlist",
}
DEFAULT_KINDS = ("signal", "stop_hit", "ziel", "verkauf", "stop")
PRIORITY = {"stop_hit": 5, "verkauf": 4, "ziel": 4, "signal": 3, "stop": 3}
TAGS = {"stop_hit": ["rotating_light"], "verkauf": ["red_circle"], "ziel": ["dart"], "signal": ["chart_with_upwards_trend"],
        "stop": ["arrow_up"], "watch": ["eyes"], "news": ["newspaper"]}

_local = threading.local()
Sender = Callable[[str, dict], None]


# ------------------------------------------------------------------ Einstellungen

def _kv(conn, key, default=None):
    r = conn.execute("SELECT value FROM app_state WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def _kv_set(conn, key, value) -> None:
    conn.execute("INSERT OR REPLACE INTO app_state VALUES (?,?)", (key, str(value)))
    conn.commit()


def settings(conn) -> dict:
    env = os.environ.get("FIND_STOCKS_NTFY_TOPIC", "").strip()
    topic = env or _kv(conn, "push_topic", "") or ""
    kinds = _kv(conn, "push_kinds")
    return {
        "topic": topic, "from_env": bool(env), "server": (_kv(conn, "push_server") or DEFAULT_SERVER).rstrip("/"),
        "on": bool(topic) and _kv(conn, "push_on", "1") == "1",
        "kinds": [k for k in (kinds.split(",") if kinds is not None else DEFAULT_KINDS) if k in KINDS],
        "app_url": _kv(conn, "push_app_url", "") or "",
        "last_error": _kv(conn, "push_last_error", "") or "",
        "last_sent": _kv(conn, "push_last_sent", "") or "",
        "labels": KINDS,
    }


def new_topic() -> str:
    return "find-stocks-" + secrets.token_urlsafe(12).replace("_", "x").replace("-", "y").lower()


def update(conn, b: dict) -> dict:
    """Einstellungen aus der App speichern. Leeres Thema schaltet Push aus."""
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
        _kv_set(conn, "push_server", s)
    if "app_url" in b:
        _kv_set(conn, "push_app_url", str(b["app_url"] or "").strip())
    return settings(conn)


# ------------------------------------------------------------------ Versand

def _http_send(server: str, payload: dict) -> None:
    req = urllib.request.Request(server, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "find-stocks"})
    with urllib.request.urlopen(req, timeout=10) as r:
        r.read()


_sender: Sender = _http_send


def send(conn, title: str, message: str, kind: str = "", priority: int | None = None, force: bool = False) -> bool:
    """Eine Nachricht an das ntfy-Thema. Fehler (Netz weg) werden gemerkt, nicht geworfen."""
    st = settings(conn)
    if not st["topic"] or (not st["on"] and not force):
        return False
    payload = {"topic": st["topic"], "title": title[:200], "message": message[:3500] or title,
               "priority": priority or PRIORITY.get(kind, 3), "tags": TAGS.get(kind, [])}
    if st["app_url"]:
        payload["click"] = st["app_url"]
    try:
        _sender(st["server"], payload)
        _kv_set(conn, "push_last_sent", datetime.now().isoformat(timespec="seconds"))
        _kv_set(conn, "push_last_error", "")
        return True
    except Exception as exc:  # noqa: BLE001  (Push ist Zusatz, darf nichts abbrechen)
        _kv_set(conn, "push_last_error", f"{datetime.now():%d.%m. %H:%M}: {exc}")
        traceback.print_exc()
        return False


def notify(conn, kind: str, title: str, detail: str = "", profile: str | None = None, ticker: str | None = None) -> None:
    """Von add_alert aufgerufen, wenn ein neuer Hinweis entsteht. Im Sammelmodus nur vormerken."""
    st = settings(conn)
    if not st["on"] or kind not in st["kinds"]:
        return
    item = {"kind": kind, "title": title, "detail": detail or "", "profile": profile, "ticker": ticker}
    if getattr(_local, "batch", None) is not None:
        _local.batch.append(item)
    else:
        _send_items(conn, [item])


def begin_batch() -> None:
    _local.batch = []


def flush(conn) -> int:
    """Gesammelte Meldungen bündeln und schicken. Gibt die Zahl der Nachrichten zurück."""
    items = getattr(_local, "batch", None) or []
    _local.batch = None
    return _send_items(conn, items)


def _send_items(conn, items: list[dict]) -> int:
    n = 0
    multi = len({i["profile"] for i in items if i["profile"]}) > 1
    grouped: dict[tuple, list[dict]] = defaultdict(list)
    for i in items:
        if i["kind"] in ("signal", "stop", "watch", "news") and len(items) > 1:
            grouped[(i["kind"], i["profile"])].append(i)
        else:
            pre = f"[{i['profile']}] " if multi and i["profile"] else ""
            n += send(conn, pre + i["title"], i["detail"], i["kind"])
    head = {"signal": "neue Signale", "stop": "Stops nachziehen", "watch": "Watchlist-Hinweise", "news": "wichtige News"}
    for (kind, prof), its in grouped.items():
        pre = f"[{prof}] " if multi and prof else ""
        if len(its) == 1:
            n += send(conn, pre + its[0]["title"], its[0]["detail"], kind)
            continue
        lines = [f"• {i['title'].removeprefix('Neues Signal: ')}" + (f": {i['detail']}" if i["detail"] else "")
                 for i in its]
        n += send(conn, f"{pre}{len(its)} {head[kind]}", "\n".join(lines), kind)
    return n


# ------------------------------------------------------------------ Stop-Wächter im Handel

def market_open(ticker: str, now: datetime) -> bool:
    """Grobe Handelszeit (deutsche Zeit) des Kurses, den Yahoo liefert. Feiertage stören nicht:
    dann gibt es einfach keine neuen Kurse."""
    if now.weekday() >= 5:
        return False
    t = now.time()
    if "." in ticker:
        return dtime(9, 0) <= t <= dtime(17, 45)        # Xetra und andere Euro-Börsen
    return dtime(15, 30) <= t <= dtime(22, 15)          # US


def intraday(tickers: list[str]) -> dict[str, dict]:
    """Heutiges Hoch, Tief und letzter Kurs je Ticker (5-Minuten-Kerzen von Yahoo)."""
    import yfinance as yf
    if not tickers:
        return {}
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


def check_levels(positions: list[dict], quotes: dict[str, dict]) -> list[tuple[str, str, str, str]]:
    """Positionen gegen den heutigen Kursverlauf: (kind, ticker, title, detail) für Stop und Ziel 1."""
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
        tp1 = p.get("tp1")
        if tp1 and not p.get("tp1_done") and (q["high"] >= tp1 if long else q["low"] <= tp1):
            hits.append(("ziel", p["ticker"], f"{p['ticker']}: Ziel {_fmt(tp1)} {unit} erreicht",
                         f"Jetzt {_fmt(q['last'])} {unit}. Plan: Teil verkaufen oder Stop nachziehen."))
    return hits


def stop_watch_once(conn, add_alert, now: datetime | None = None, fetch=intraday) -> int:
    """Ein Durchlauf: offene Positionen mit Stop oder Ziel, deren Markt gerade handelt, prüfen."""
    now = now or datetime.now()
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM positions WHERE open=1 AND (stop IS NOT NULL OR tp1 IS NOT NULL)")]
    rows = [r for r in rows if market_open(r["ticker"], now)]
    if not rows:
        return 0
    quotes = fetch(sorted({r["ticker"] for r in rows}))
    n = 0
    for r in rows:
        for kind, tk, title, detail in check_levels([r], quotes):
            add_alert(conn, kind, title, detail, "sell" if kind == "stop_hit" else "warn", r["profile"], tk)
            n += 1
    return n
