"""Kompakter Datenstand für die Ansicht im Claude-Chat (nur lesen).

Nach jedem Tageslauf schreibt der Server <home>/snapshot/snapshot.json. Ein Skript auf dem Mac
(mac/push_snapshot.sh) lädt die Datei in den Branch `find-stocks-snapshot` des privaten Repos, von dort
wird die Seite im Chat aktualisiert. Enthält nur echte Daten aus der Datenbank, nichts Geschätztes dazu.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from .. import config, portfolio

CAND_KEYS = ("ticker", "name", "market", "currency", "side", "setup_text", "horizon_label", "instrument", "price",
             "price_eur", "stop", "tp1", "entry_limit", "entry_max", "entry_note", "shares", "position_eur", "risk_eur",
             "costs_eur", "net_pct", "crv_net", "score", "reasons", "risk_class", "sector", "country", "warnings",
             "robust", "news", "news_veto", "earnings", "expected_note", "fx")
STAT_KEYS = ("trades", "win_rate", "avg_net_pct", "pos_years", "oos_avg_net_pct", "first_date")
NEWS_KEYS = ("ticker", "name", "source", "title", "link", "published", "topic", "group", "direction", "strength")


def _pick(d: dict, keys) -> dict:
    return {k: d.get(k) for k in keys if k in d}


def build(conn: sqlite3.Connection, profile: str, scan: dict | None) -> dict:
    from . import extras, market, newsfeed, server

    o = server.overview(conn, profile)
    cands = []
    for c in (scan or {}).get("cands", [])[:25]:
        x = _pick(c, CAND_KEYS)
        x["stats"] = _pick(c.get("stats") or {}, STAT_KEYS)
        cands.append(x)
    news = newsfeed.news_payload(conn, profile, scan, refresh_now=False, limit=60)
    heat = {}
    for per in ("1T", "1M", "YTD"):
        h = market.heatmap_payload(conn, profile, per, "sektor")
        heat[per] = {"label": h.get("period_label"), "n": h.get("n"), "up": h.get("up"), "down": h.get("down"),
                     "median": h.get("median"),
                     "groups": [{"name": g["name"], "ret": g.get("ret"), "w": g.get("w"),
                                 "items": [{"t": i["ticker"], "n": (i.get("name") or "")[:40], "r": i.get("ret"),
                                            "w": i.get("w"), "own": i.get("own")} for i in g["items"]]}
                                for g in h.get("groups", [])]}
    return server.clean({
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "scan_time": (scan or {}).get("time"),
        "profile": profile,
        "overview": {k: o.get(k) for k in ("profile", "tariff", "equity", "invested", "pnl_pct", "positions", "tax",
                                            "markets", "rates", "dividends_year")}
        | {"macro_text": (o.get("macro") or {}).get("text"), "alerts": (o.get("alerts") or [])[:12]},
        "signals": cands,
        "positions": server.positions_payload(conn, profile),
        "watchlist": extras.watch_payload(conn, profile, scan),
        "calendar": extras.calendar_payload(conn, profile, scan)[:30],
        "news": [_pick(n, NEWS_KEYS) for n in news["items"]],
        "heatmap": heat,
    })


def write(conn: sqlite3.Connection, scans: dict, folder: Path | None = None) -> Path:
    """Alle Profile in eine Datei schreiben (atomar)."""
    folder = folder or config.home_dir() / "snapshot"
    folder.mkdir(parents=True, exist_ok=True)
    profiles = [p["name"] for p in portfolio.list_profiles(conn)]
    out = {"version": 1, "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
           "profiles": {p: build(conn, p, scans.get(p)) for p in profiles}}
    tmp = folder / "snapshot.json.tmp"
    tmp.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    target = folder / "snapshot.json"
    tmp.replace(target)
    return target
