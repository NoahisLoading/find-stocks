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

from .. import config, portfolio  # noqa: F401

CAND_KEYS = ("ticker", "name", "market", "currency", "side", "setup_text", "horizon_label", "instrument", "price",
             "price_eur", "stop", "tp1", "entry_limit", "entry_max", "entry_note", "shares", "position_eur", "risk_eur",
             "costs_eur", "net_pct", "crv_net", "score", "reasons", "risk_class", "sector", "country", "warnings",
             "robust", "news", "news_veto", "earnings", "expected_note", "fx", "sizing_ok", "sizing_note")
STAT_KEYS = ("trades", "win_rate", "avg_net_pct", "pos_years", "oos_avg_net_pct", "first_date", "avg_win_pct", "avg_loss_pct")
SCR_KEYS = ("ticker", "name", "market", "currency", "sector", "industry", "country", "indices", "price", "price_eur",
            "cap_eur", "near_high", "trailing_pe", "forward_pe", "revenue_growth", "earnings_growth", "profit_margin",
            "operating_margin", "roe", "dividend_yield", "payout_ratio", "debt_to_equity", "beta", "price_to_book",
            "price_date", "price_stale", "fundamentals_date", "fundamentals_stale",
            "r1d", "r1w", "r1m", "r3m", "ytd", "r1y", "mom", "signal", "own", "watch")
PROFILE_KEYS = ("name", "currency", "close", "date", "previousClose", "dayHigh", "dayLow", "fiftyTwoWeekHigh",
                "fiftyTwoWeekLow", "marketCap", "trailingPE", "forwardPE", "trailingEps", "dividendYield", "beta",
                "spread_pct", "isin", "wkn", "sector", "industry", "country", "employees", "website", "summary",
                "target", "analysts", "recommendation", "earnings")
NEWS_KEYS = ("ticker", "name", "source", "title", "link", "published", "topic", "group", "direction", "strength")


def _pick(d: dict, keys) -> dict:
    return {k: d.get(k) for k in keys if k in d}


def _round(v, d=4):
    return round(v, d) if isinstance(v, float) else v


def _detail(conn: sqlite3.Connection, ticker: str) -> dict:
    """Steckbrief einer Aktie: Kennzahlen, 1 Jahr Schlusskurse, Jahreszahlen, Konkurrenten. Fehler je Teil überspringen."""
    from datetime import date, timedelta

    from .. import data
    from . import market, stock

    out: dict = {}
    try:
        out["profile"] = _pick(stock.profile_payload(conn, ticker), PROFILE_KEYS)
    except Exception:  # noqa: BLE001
        pass
    try:
        df = data.load_prices(conn, ticker, (date.today() - timedelta(days=370)).isoformat())
        out["closes"] = [[d.strftime("%Y-%m-%d"), round(float(c), 4)] for d, c in df["Close"].dropna().items()]
    except Exception:  # noqa: BLE001
        pass
    try:
        f = stock.financials_payload(conn, ticker, "year")
        out["fin"] = {"dates": f.get("dates"), "currency": f.get("currency"),
                      "rows": [{"label": r["label"], "key": r.get("key"), "pct": r.get("pct"), "values": r["values"]}
                               for r in f.get("rows", [])]}
    except Exception:  # noqa: BLE001
        pass
    try:
        pp = market.peers_payload(conn, ticker)
        out["peers"] = [{k: _round(v) for k, v in r.items()} for r in pp.get("rows") or []]
        out["peer_group"] = pp.get("group")
        out["peer_basis"] = pp.get("basis")
    except Exception:  # noqa: BLE001
        pass
    return out


def build(conn: sqlite3.Connection, profile: str, scan: dict | None) -> dict:
    from . import extras, market, newsfeed, server, stock

    o = server.overview(conn, profile)
    cands = []
    # Nur kaufbare Signale exportieren. Gesperrte (Limit, schon im Depot) und Mini-Positionen unter der
    # Mindestgröße fehlten früher die Markierung und sahen in der Chat-Ansicht wie Kaufsignale aus.
    for c in [c for c in (scan or {}).get("cands", []) if c.get("sizing_ok")][:25]:
        x = _pick(c, CAND_KEYS)
        x["stats"] = _pick(c.get("stats") or {}, STAT_KEYS)
        cands.append(x)
    news = newsfeed.news_payload(conn, profile, scan, refresh_now=False, limit=60)
    scr = market.screener_payload(conn, profile, scan)
    screener = [{k: _round(r.get(k)) for k in SCR_KEYS} for r in scr["rows"]]
    positions = server.positions_payload(conn, profile)
    watch = extras.watch_payload(conn, profile, scan)
    tickers = list(dict.fromkeys([c["ticker"] for c in cands] + [p["ticker"] for p in positions]
                                 + [w["ticker"] for w in watch]))
    details = {t: _detail(conn, t) for t in tickers}
    extra = {}
    for key, fn in (("risk", lambda: extras.risk_payload(conn, profile)), ("plans", lambda: stock.plans_payload(conn, profile)),
                    ("backtest", lambda: server.backtest_payload(conn, profile))):
        try:
            extra[key] = fn()
        except Exception:  # noqa: BLE001
            extra[key] = None
    from .. import config, signals
    for b in extra.get("backtest") or []:
        b["setup_text"] = (signals.SETUPS.get(b.get("setup")) or (None, None, b.get("setup")))[2]
        try:
            b["horizon_label"] = config.horizon(b.get("horizon"))["label"]
        except Exception:  # noqa: BLE001
            b["horizon_label"] = b.get("horizon")
    info = (scan or {}).get("info") or {}
    return server.clean({
        "screener": screener, "screener_meta": {"fund_date": scr.get("fund_date"), "eurusd": scr.get("eurusd"),
                                                  "universe_n": scr.get("universe_n"), "price_count": scr.get("price_count"),
                                                  "missing_price_count": scr.get("missing_price_count"),
                                                  "fund_fresh": scr.get("fund_fresh"), "fund_n": scr.get("fund_n"),
                                                  "quality_note": "Fehlende oder alte Werte sind null. Keine Rendite oder Kennzahl darf aus fehlenden Daten abgeleitet werden."},
        "details": details, **extra, "sectors": info.get("sectors"), "limits": info.get("limits"),
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "scan_time": (scan or {}).get("time"),
        "profile": profile,
        "overview": {k: o.get(k) for k in ("profile", "tariff", "equity", "invested", "pnl_pct", "positions", "tax",
                                            "markets", "rates", "dividends_year")}
        | {"macro_text": (o.get("macro") or {}).get("text"), "alerts": (o.get("alerts") or [])[:12]},
        "signals": cands,
        "signals_blocked": [{"ticker": c.get("ticker"), "name": c.get("name"), "side": c.get("side"),
                             "sizing_note": c.get("sizing_note")}
                            for c in (scan or {}).get("cands", []) if not c.get("sizing_ok")][:25],
        "positions": positions,
        "watchlist": watch,
        "calendar": extras.calendar_payload(conn, profile, scan)[:30],
        "news": [_pick(n, NEWS_KEYS) for n in news["items"]],
    })


# Öffentliche Ansicht zum Teilen mit Freunden: nur Marktdaten und Signale, nichts aus dem eigenen Depot.
# Keine Stückzahl, kein Einsatz, kein Risiko in Euro (hängt am eigenen Konto), keine Sperrgründe aus dem Depot.
PUBLIC_CAND_KEYS = ("ticker", "name", "market", "currency", "side", "setup_text", "horizon", "horizon_label", "instrument",
                    "price", "price_eur", "stop", "tp1", "entry_limit", "entry_max", "score", "risk_class", "sector",
                    "country", "robust", "earnings", "fx")
_PRIVATE_HINTS = ("Depot", "Kosten ", "Position ", "Gesamtrisiko", "Sektorlimit", "Länderlimit", "Mindestgröße",
                  "¼-Kelly", "im Minus")


def _public_text(items) -> list[str]:
    return [t for t in (items or []) if not any(h in t for h in _PRIVATE_HINTS)]


def build_public(conn: sqlite3.Connection, profile: str, scan: dict | None) -> dict:
    """Datenstand ohne Depot, Cash, Watchlist, Limits und eigene Größen. Alle Signale des Scans (auch die,
    die für das eigene Konto gesperrt sind), weil Freunde mit eigenem Konto rechnen."""
    from . import market, newsfeed, server

    o = server.overview(conn, profile)
    sigs = []
    for c in (scan or {}).get("cands", [])[:25]:
        x = _pick(c, PUBLIC_CAND_KEYS)
        x["reasons"] = _public_text(c.get("reasons"))
        x["warnings"] = _public_text(c.get("warnings"))
        x["stats"] = _pick(c.get("stats") or {}, STAT_KEYS)
        sigs.append(x)
    scr = market.screener_payload(conn, profile, scan)
    screener = [{k: _round(r.get(k)) for k in SCR_KEYS if k not in ("own", "watch")} for r in scr["rows"]]
    news = newsfeed.news_payload(conn, profile, scan, refresh_now=False, limit=80)
    news_items = [_pick(n, NEWS_KEYS) for n in news["items"] if n.get("group") not in ("depot", "watch")]
    details = {c["ticker"]: _detail(conn, c["ticker"]) for c in sigs}
    info = (scan or {}).get("info") or {}
    try:
        bt = server.backtest_payload(conn, profile)
    except Exception:  # noqa: BLE001
        bt = None
    from .. import signals as _signals
    for b in bt or []:
        b["setup_text"] = (_signals.SETUPS.get(b.get("setup")) or (None, None, b.get("setup")))[2]
        try:
            b["horizon_label"] = config.horizon(b.get("horizon"))["label"]
        except Exception:  # noqa: BLE001
            b["horizon_label"] = b.get("horizon")
    return server.clean({
        "public": True,
        "screener": screener, "screener_meta": {"fund_date": scr.get("fund_date"), "eurusd": scr.get("eurusd"),
                                                  "universe_n": scr.get("universe_n"), "price_count": scr.get("price_count"),
                                                  "missing_price_count": scr.get("missing_price_count"),
                                                  "fund_fresh": scr.get("fund_fresh"), "fund_n": scr.get("fund_n"),
                                                  "quality_note": "Fehlende oder alte Werte sind null. Keine Rendite oder Kennzahl darf aus fehlenden Daten abgeleitet werden."},
        "details": details, "backtest": bt, "sectors": info.get("sectors"),
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "scan_time": (scan or {}).get("time"),
        "overview": {k: o.get(k) for k in ("markets", "rates")} | {"macro_text": (o.get("macro") or {}).get("text")},
        "signals": sigs,
        "news": news_items,
    })


def write_public(conn: sqlite3.Connection, scans: dict, folder: Path | None = None) -> Path | None:
    """public.json neben snapshot.json: ein Profil reicht (Signale sind marktweit), das erste mit Scan."""
    folder = folder or config.home_dir() / "snapshot"
    folder.mkdir(parents=True, exist_ok=True)
    names = [p["name"] for p in portfolio.list_profiles(conn)]
    name = next((n for n in names if scans.get(n)), names[0] if names else None)
    if name is None:
        return None
    out = {"version": 1, "public": True, "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
           "profiles": {"Signale": build_public(conn, name, scans.get(name))}}
    tmp = folder / "public.json.tmp"
    tmp.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    target = folder / "public.json"
    tmp.replace(target)
    return target


def write(conn: sqlite3.Connection, scans: dict, folder: Path | None = None, weekly: dict | None = None) -> Path:
    """Alle Profile in eine Datei schreiben (atomar). `weekly`: Wochenbericht (Depots gegen Welt-ETF)."""
    folder = folder or config.home_dir() / "snapshot"
    folder.mkdir(parents=True, exist_ok=True)
    profiles = [p["name"] for p in portfolio.list_profiles(conn)]
    out = {"version": 1, "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
           "profiles": {p: build(conn, p, scans.get(p)) for p in profiles}}
    if weekly:
        from .server import clean
        out["wochenbericht"] = clean(weekly)
    tmp = folder / "snapshot.json.tmp"
    tmp.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    target = folder / "snapshot.json"
    tmp.replace(target)
    return target
