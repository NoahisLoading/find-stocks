"""Lokale Web-App für find-stocks: Server mit JSON-Schnittstelle und täglichem Automatiklauf.

Start:  find-stocks web            -> http://localhost:8765
        find-stocks web --lan      -> auch im WLAN erreichbar (iPhone: Adresse öffnen, "Zum Home-Bildschirm")

Nur Python-Standardbibliothek (http.server), damit nichts zusätzlich installiert werden muss.
Der Automatiklauf (Kurse laden, Positionen prüfen, Scan) läuft werktags zur eingestellten Uhrzeit,
solange der Server läuft. Seine Ergebnisse erscheinen in der App als Hinweise.
"""
from __future__ import annotations

import contextvars
import ctypes
import dataclasses
import gc
import gzip
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
import pandas as pd

from . import extras, market, newsfeed, stock
from . import signale_oeffentlich
from .. import DISCLAIMER, autopilot, backtest, push, corporate, dividends, macro_eu, config, data, db, exits, fees, macro, makro_ampel, portfolio, rules, scanner, sectors, tax, tradejournal, universe
from .. import markets as markets_mod
from .. import regeln
from .. import cashzinsen
from .. import kundenstand, mandanten, sql

STATIC = Path(__file__).parent / "static"


def _build_id() -> str:
    """Kennung der ausgelieferten Oberfläche; ändert sich bei jedem Update, damit offene Fenster neu laden."""
    import hashlib
    h = hashlib.sha1()
    for f in sorted(STATIC.glob("*.*")):
        h.update(f.read_bytes())
    return h.hexdigest()[:12]


BUILD = _build_id()
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".webmanifest": "application/manifest+json",
        ".woff2": "font/woff2"}

ALERTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT NOT NULL, profile TEXT, kind TEXT NOT NULL,
    ticker TEXT, title TEXT NOT NULL, detail TEXT, level TEXT NOT NULL DEFAULT 'info', seen INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS app_state (key TEXT PRIMARY KEY, value TEXT);
"""


_SCHEMA_READY: set = set()   # Postgres-Adressen, auf denen die Tabellen dieses Moduls schon geprüft sind


def _conn():
    c = db.connect()
    url = db.database_url()
    if url and url in _SCHEMA_READY:   # Server: die Prüfungen unten kosteten je Anfrage rund 20 ms (Lasttest Phase I)
        return c
    c.executescript(ALERTS_SCHEMA)
    extras.ensure_schema(c)
    stock.ensure_schema(c)
    newsfeed.ensure_schema(c)
    corporate.ensure_schema(c)
    regeln.ensure(c)   # eigene Regeln je Profil; bestehende Profile beim ersten Mal mit der Vorlage
    if url:
        _SCHEMA_READY.add(url)
    return c


def clean(o):
    """Macht Ergebnisse JSON-tauglich (NaN -> None, numpy -> Python, Dataclasses -> dict)."""
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        return clean(dataclasses.asdict(o))
    if isinstance(o, dict):
        return {str(k) if not isinstance(k, tuple) else "|".join(map(str, k)): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return None if math.isnan(f) or math.isinf(f) else round(f, 6)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, (pd.Timestamp, datetime, date)):
        return o.isoformat()
    if isinstance(o, pd.DataFrame):
        return clean(o.reset_index().to_dict("records"))
    return o


# ------------------------------------------------------------------ Zustand
# Bis 25 Werte (eine Yahoo-Anfrage, ca. 1-2 s) alle 5 s, größere Ansichten bis 300 Werte jede Minute.
LIVE_VIEW_LIMIT = 25
LIVE_POLL_SECONDS = 5
LIVE_LARGE_LIMIT = 300
LIVE_LARGE_SECONDS = 60

class PerUser(dict):
    """Speicher, der je Kunde getrennt ist (db.current_user), aber wie ein dict mit Profil-Schlüsseln aussieht.
    Auf dem Server haben zwei Kunden oft beide ein Profil „Haupt“; ohne Trennung sähe einer den Scan des anderen.
    Auf dem Mac gibt es nur den Kunden 'local'."""

    def _k(self, key):
        return (db.current_user(), key)

    def __getitem__(self, key):
        return dict.__getitem__(self, self._k(key))

    def __setitem__(self, key, value):
        dict.__setitem__(self, self._k(key), value)

    def __delitem__(self, key):
        dict.__delitem__(self, self._k(key))

    def __contains__(self, key):
        return dict.__contains__(self, self._k(key))

    def get(self, key, default=None):
        return dict.get(self, self._k(key), default)

    def pop(self, key, *default):
        return dict.pop(self, self._k(key), *default)

    def _mine(self):
        me = db.current_user()
        return [(k[1], v) for k, v in dict.items(self) if k[0] == me]

    def __iter__(self):
        return iter([k for k, _ in self._mine()])

    def keys(self):
        return [k for k, _ in self._mine()]

    def values(self):
        return [v for _, v in self._mine()]

    def items(self):
        return self._mine()

    def __len__(self):
        return len(self._mine())

    def copy(self):
        return dict(self._mine())


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.scans: dict[str, dict] = PerUser()      # Profil -> {"time", "cands", "info"} (je Kunde)
        self.hscans: dict[tuple[str, str], dict] = PerUser()   # (Profil, Horizont) -> Scan aus dem Horizont-Wähler
        self.job: dict = {"running": False, "step": "", "started": None, "finished": None, "error": None}
        self.price_refresh_due: dict[str, float] = {}
        self.live_quotes: dict[str, dict] = {}
        self.live_price_due: dict[str, float] = {}

    def set_job(self, **kw):
        with self.lock:
            self.job.update(kw)

    def start_job(self, mode: str, step: str) -> bool:
        with self.lock:
            if self.job["running"]:
                return False
            self._begin_job(mode, step)
            return True

    def _begin_job(self, mode: str, step: str) -> None:
        # owner: wer den Lauf gestartet hat (Server: nur der sieht Schritt, Fehler und Hinweis, siehe job_view)
        self.job.update(running=True, mode=mode, step=step, started=datetime.now().isoformat(timespec="seconds"),
                        finished=None, error=None, warning=None, progress=None, owner=db.current_user())

    def start_view_prices(self, tickers: list[str]) -> list[str]:
        now = time.monotonic()
        with self.lock:
            due = [tk for tk in tickers if self.price_refresh_due.get(tk, 0) <= now]
            if not due or self.job["running"]:
                return []
            self._begin_job("view-prices", "Kurse für geöffnete Ansicht laden")
            return due

    def record_price_refresh(self, tickers: list[str], updated: dict[str, int]) -> None:
        now = time.monotonic()
        with self.lock:
            for tk in tickers:
                # Auch ein gerade fehlgeschlagener Abruf soll beim Tabwechsel nicht sofort wiederholt werden.
                self.price_refresh_due[tk] = now + (900 if tk in updated else 120)

    def start_live_prices(self, tickers: list[str], started: float) -> list[str]:
        with self.lock:
            due = [tk for tk in tickers if self.live_price_due.get(tk, 0) <= started]
            if not due or self.job["running"]:
                return []
            self._begin_job("view-prices", "Letzte Intraday-Kurse abrufen")
            return due

    def finish_live_prices(self, tickers: list[str], quotes: dict[str, dict], started: float,
                           interval: float = LIVE_POLL_SECONDS) -> None:
        now = time.monotonic()
        with self.lock:
            for tk in tickers:
                # Fünf Sekunden zwischen Starts, bei Ausfall zwei Minuten Pause je Wert.
                self.live_price_due[tk] = started + interval if tk in quotes else now + 120
            self.live_quotes.update(quotes)
            self.job.update(running=False, finished=datetime.now().isoformat(timespec="seconds"))


STATE = State()


def multi_mode() -> bool:
    """Server mit mehreren Kunden (FIND_STOCKS_MODE=multi); auf dem Mac 'single'."""
    return os.environ.get("FIND_STOCKS_MODE", "single") != "single"


def job_view() -> dict:
    """Stand des laufenden Jobs für die App. Auf dem Server teilen sich alle Kunden einen Prozess: Schritt, Fehler
    und Hinweis (Profilnamen, Ticker) sieht nur, wer den Job gestartet hat; alle anderen einen neutralen Stand."""
    with STATE.lock:
        job = dict(STATE.job)
    owner = job.pop("owner", None)
    if not multi_mode() or owner == db.current_user():
        return job
    return {"running": bool(job.get("running")), "mode": None, "started": job.get("started"),
            "finished": job.get("finished"), "step": "Aktualisierung läuft" if job.get("running") else "",
            "error": None, "warning": None}
GZIP_TYPES = {"application/json", "application/javascript", "text/javascript", "text/css", "text/html"}

# Antworten rechenintensiver Ansichten (Journal, Screener, Suche, Heatmap, Konkurrenten) zwischenspeichern.
# Gültig, solange sich Kurse und Scan nicht ändern; jede Änderung über die App (POST) leert den Speicher.
_MEMO: dict = {}
_MEMO_LOCK = threading.Lock()
_MEMO_TTL = 1800
_MEMO_PATHS = {"/api/journal", "/api/screener", "/api/search", "/api/heatmap", "/api/peers", "/api/etfrotation"}


# POSTs, die nichts Gespeichertes ändern, dürfen den Speicher nicht leeren: Depot und Watchlist fragen Live-Kurse
# alle 5 s ab, sonst rechnete jede Screener-/Heatmap-/Suche-Ansicht 3–15 s neu. Neue Tageskurse (view-prices)
# leeren ihn selbst in refresh_profile_prices, und der Kursstand im Schlüssel ändert sich dann ohnehin.
_EINSTIEG_QUOTES: dict = {}   # Ticker -> (Abrufzeit, Live-Kurs oder None) für /api/einstieg
_POST_READ_ONLY = {"/api/run/live-prices", "/api/run/view-prices", "/api/trimport/preview",
                   "/api/kernplan/einzahlung", "/api/push/test", "/api/billing/webhook",
                   "/api/push/subscribe", "/api/push/unsubscribe"}


_KEY_LOCKS: dict = {}
_KEY_LOCKS_LOCK = threading.Lock()


def _key_lock(*key) -> threading.Lock:
    """Eine Sperre je Ansicht (und Profil): Fragen mehrere gleichzeitig dasselbe, rechnet nur einer, die anderen
    bekommen sein Ergebnis. Sonst rechnete jeder erneute Aufruf einer langsamen Ansicht noch einmal parallel mit."""
    with _KEY_LOCKS_LOCK:
        return _KEY_LOCKS.setdefault(key, threading.Lock())


def memo_clear() -> None:
    with _MEMO_LOCK:
        _MEMO.clear()
    with _SHARED_LOCK:
        _SHARED.clear()


def _memo_key(conn, path: str, q: dict) -> tuple:
    prof = q.get("profil")
    with STATE.lock:
        scan_t = (STATE.scans.get(prof) or {}).get("time")
    px = data.prices_version(conn)
    return db.current_user(), path, tuple(sorted(q.items())), scan_t, px


def _kv_get(conn, key, default=None):
    r = conn.execute("SELECT value FROM app_state WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def _kv_set(conn, key, value):
    sql.upsert(conn, "app_state", (key, str(value)))
    conn.commit()


def add_alert(conn, kind, title, detail="", level="info", profile=None, ticker=None, quiet=False):
    """Hinweis in der App (einmal je Tag). quiet: nur App, kein Push (z. B. Signal ohne Platz im Screener-Anteil)."""
    today = date.today().isoformat()
    dup = conn.execute("SELECT 1 FROM alerts WHERE kind=? AND title=? AND COALESCE(profile,'')=COALESCE(?, '') "
                       "AND substr(created,1,10)=?", (kind, title, profile, today)).fetchone()
    if dup:
        return False
    conn.execute("INSERT INTO alerts (created, profile, kind, ticker, title, detail, level) VALUES (?,?,?,?,?,?,?)",
                 (datetime.now().isoformat(timespec="seconds"), profile, kind, ticker, title, detail, level))
    conn.commit()
    if not quiet:
        push.notify(conn, kind, title, detail, profile, ticker)   # aufs Handy, falls eingerichtet
    return True


def missed_stop_alert(conn, profile: str, p: dict, text: str) -> None:
    """Ein erst nachträglich bemerkter Stop: wie der sofort bemerkte einmal aufs Handy, nach 3 Tagen einmal erinnern.
    In der App steht er einmal je Ereignis als Hinweis und dauerhaft an der Position."""
    title = f"{p['ticker']}: {text.split(' erreicht')[0]} erreicht"
    ev = push.stop_event(conn, "verkauf", profile, p["id"], p["stop"])
    known = conn.execute("SELECT 1 FROM alerts WHERE kind='verkauf' AND title=? AND profile=?", (title, profile)).fetchone()
    if known and ev != "erinnern":
        return
    add_alert(conn, "verkauf", title, ("Erinnerung: Verkauf noch nicht eingetragen. " if ev == "erinnern" else "") + text,
              "sell", profile, p["ticker"], quiet=ev == "still")


# ------------------------------------------------------------------ Aufbereitung

def _cand(c, ctx=None) -> dict:
    d = clean(c)
    d["vol_scale"] = scanner.vol_scale(ctx, c.ticker, c.horizon)
    d["horizon_label"] = config.horizon(c.horizon)["label"]
    d["robust"] = bool(c.stats and backtest.robust(c.stats))
    d["gegen_index"] = backtest.gegen_index(c.stats) if c.stats else None
    return d


HORIZON_CHOICES = ("kurz", "swing", "mittel")


def run_scan(profile: str, news: bool = False, horizon: str | None = None) -> dict:
    """Normaler Scan (Horizont nach Backtest) oder Scan für einen gewählten Horizont, dann auch Setups mit
    negativem Backtest, deutlich markiert. Nur der normale Scan landet in STATE.scans (Alarme, Snapshot, Journal)."""
    conn = _conn()
    try:
        hz = horizon if horizon in HORIZON_CHOICES else None
        cands, info = scanner.scan(conn, profile, with_news=news, top=25, log=lambda *_: None,
                                   horizon=hz, include_negative=hz is not None)
        res = {"time": datetime.now().isoformat(timespec="seconds"), "cands": [_cand(c, scanner.last_context(conn, markets_mod.signal_keys())) for c in cands],
               "info": _info(info), "horizon": hz}
        with STATE.lock:
            if hz is None:
                STATE.scans[profile] = res
            else:
                STATE.hscans[(profile, hz)] = res
        if hz is None:   # Screener und Suche zeigen Signale: mit dem neuen Scan gleich vorrechnen
            # mit dem Kunden der Anfrage (contextvars gehen sonst nicht in neue Threads über)
            threading.Thread(target=contextvars.copy_context().run, args=(_warm_views, profile), daemon=True).start()
        return res
    finally:
        conn.close()


def _info(info: dict) -> dict:
    lim = info.get("limits")
    mac = info.get("macro")
    return {
        "markets": {m: clean(st) for m, st in info.get("states", {}).items()},
        "macro": {**clean(mac), "text": mac.text()} if mac else None,
        "limits": {**clean(lim), "summary": lim.summary()} if lim else None,
        "scanned": info.get("scanned"), "backtest_available": info.get("backtest_available"),
        "dropped": {k: v for k, v in info.items() if k.startswith("dropped_")},
        "data_warning": info.get("data_warning"),
        "data_issues": info.get("data_issues") or {},
        "sectors": _sectors(info.get("sector_table"), info.get("rate_betas") or {}),
    }


def journal_payload(conn, profile: str) -> dict:
    """Vorwärtstest der Signale (wie 'find-stocks journal'): Live-Ergebnis nach Kosten neben dem Backtest."""
    prof = portfolio.get_profile(conn, profile)
    fm = fees.model(prof["broker"], prof["tariff"])
    # Auswertung und Zwischenstand hängen nicht am Profil (nur an dessen Gebührenmodell): einmal je Kursstand und
    # Journalstand für alle Profile rechnen statt je Profil mehrere Sekunden
    who = db.current_user()
    stand = tuple(conn.execute("SELECT COUNT(*), MAX(id) FROM signal_journal").fetchone())
    df = _shared(conn, f"journal:{who}:{prof['broker']}:{prof['tariff']}",
                 lambda: scanner.evaluate_journal(conn, fm), stand)
    done = df[df["net_pct"].notna()] if "net_pct" in df else df.iloc[0:0]
    unfilled = int((df["exit_reason"] == "Eröffnung zu weit weg, Limit nicht ausgeführt").sum()) if "exit_reason" in df else 0
    overlaps = int((pd.to_numeric(done["overlap"], errors="coerce").fillna(0) == 1).sum()) if len(done) else 0
    stats_map = backtest.load_stats(conn, f"{prof['broker']}:{prof['tariff']}")
    summ = scanner.journal_summary(df, stats_map)
    return clean({"saved": len(df), "evaluated": len(done), "unfilled": unfilled, "overlaps": overlaps,
                  "rows": summ.to_dict("records"), "running": _shared(conn, f"journal_running:{who}", lambda: scanner.journal_running(conn), stand)})


def _sectors(tbl, betas) -> list[dict]:
    if tbl is None or getattr(tbl, "empty", True):
        return []
    out = []
    for (m, sec), r in tbl.iterrows():
        out.append(clean({"market": m, "sector": sec, **r.to_dict(), "rate_beta": betas.get(f"{m}|{sec}")}))
    return sorted(out, key=lambda x: -(x.get("rank") or 0))


def depot_day_payload(conn, profile: str) -> dict:
    """Zeigt letzte Tagesbewegung, jüngste Meldung und nächsten Dividendentermin aus dem lokalen Bestand."""
    today = date.today()
    tickers = sorted({p["ticker"] for p in portfolio.open_positions(conn, profile) if p["side"] == "long"})
    if not tickers:
        return {"rows": []}
    headlines = {}
    for item in newsfeed.news_payload(conn, profile, None, flt="depot", refresh_now=False)["items"]:
        if item["published"][:10] >= (today - timedelta(days=3)).isoformat():
            headlines.setdefault(item["ticker"], item)
    upcoming = {}
    for item in dividends.payload(conn, profile, 90)["items"]:
        upcoming.setdefault(item["ticker"], item)
    rows = []
    for ticker in tickers:
        prices = data.load_prices(conn, ticker, (today - timedelta(days=14)).isoformat())["Close"].dropna()
        last_day, change = None, None
        if len(prices):
            last_day = prices.index[-1].date()
            if len(prices) >= 2 and prices.iloc[-2] > 0 and not data.quote_is_stale(last_day, today):
                change = float((prices.iloc[-1] / prices.iloc[-2] - 1) * 100)
        headline = headlines.get(ticker)
        event = upcoming.get(ticker)
        rows.append({"ticker": ticker, "date": last_day, "change_pct": change,
                     "news": {k: headline[k] for k in ("title", "source", "link")} if headline else None,
                     "dividend": {k: event[k] for k in ("pay_date", "status")} if event else None})
    return {"rows": mit_namen(conn, rows)}


def mit_namen(conn, rows: list[dict]) -> list[dict]:
    """Ergänzt Zeilen mit Kürzel um den Namen aus der Datenbank, damit die App nirgends nur Kürzel zeigt."""
    tickers = sorted({r["ticker"] for r in rows if r.get("ticker")})
    names = {r["ticker"]: r["name"] for r in conn.execute(
        f"SELECT ticker, name FROM securities WHERE ticker IN ({','.join('?' * len(tickers))})", tickers)} if tickers else {}
    for r in rows:
        r["name"] = market.anzeige_name(names.get(r.get("ticker")) or r.get("name"), r.get("ticker"))
    return rows


def positions_payload(conn, profile: str, apply_stops: bool = False) -> list[dict]:
    out = []
    prof = portfolio.get_profile(conn, profile)
    stats_map = backtest.load_stats(conn, f"{prof['broker']}:{prof['tariff']}") if prof else {}
    checks = scanner.check(conn, profile, apply_stops=apply_stops)
    # Kontext für die Orientierungs-Linie: der volle aus dem Scan, sonst der, den check gerade für die Märkte
    # der Positionen gebaut hat (direkt nach einem Neustart gibt es noch keinen Scan)
    pmk = sorted({universe.ensure_security(conn, c.position["ticker"])["market"] for c in checks})
    vctx = scanner.last_context(conn, markets_mod.signal_keys()) or (scanner.last_context(conn, pmk) if pmk else None)
    for c in checks:
        p = c.position
        has_price = c.price_eur == c.price_eur   # NaN: kein prüfbarer Kurs. Dann kein Wert und kein Gewinn, nie der Einstand
        main = next((a for a in c.actions if a.action in ("verkaufen", "teilverkauf")), None)
        trail = next((a for a in c.actions if a.action == "stop_nachziehen"), None)
        sec = universe.ensure_security(conn, p["ticker"])
        fx = data.fx_rate(conn, p["currency"])
        warnings = list(c.warnings)
        if p["currency"] != "EUR" and p.get("fx_entry") and abs(fx / p["fx_entry"] - 1) > 0.02 and p["stop"]:
            warnings.append(f"Der Wechselkurs hat sich seit dem Kauf um {abs(fx / p['fx_entry'] - 1) * 100:.1f} % bewegt: "
                            f"Stop beim Broker auf {p['stop'] * fx:.2f} € anpassen".replace(".", ","))
        out.append(clean({
            "id": p["id"], "ticker": p["ticker"], "name": market.anzeige_name(sec.get("name"), p["ticker"]), "side": p["side"], "shares": p["shares"],
            "entry": p["entry_price"], "entry_date": p["entry_date"], "price": c.price, "price_eur": c.price_eur,
            "pnl_pct": c.pnl_pct, "stop": p["stop"], "initial_stop": p["initial_stop"], "tp1": p["tp1"],
            "tp2": p["tp2"], "tp2_from_profile": bool(p.get("tp2_from_profile")),
            "tp1_from_profile": bool(p.get("tp1_from_profile")), "trailing": c.trailing, "horizon": p["horizon"], "k": p.get("k"),
            "avg_win_pct": (stats_map.get((p["setup"], p["horizon"])) or {}).get("avg_win_pct"),
            "vol_scale": scanner.vol_scale(vctx, p["ticker"], p["horizon"]),
            "horizon_label": (rules.ROLE_TEXT.get(c.role) if c.role in ("kern", "restposten", "ohne_stop")
                              or p["stop"] is None else config.horizon(p["horizon"])["label"]),
            "currency": p["currency"], "setup": p["setup"], "instrument": p.get("instrument") or "aktie",
            "action": main.action if main else ("stop" if trail else "halten"),
            "reason": main.reason if main else (trail.reason if trail else f"Nicht geprüft: {c.issue}" if c.issue else "keine Regel ausgelöst"),
            "data_issue": c.issue,
            "new_stop": trail.new_stop if trail else None, "warnings": warnings, "preview": c.preview,
            "fx": fx, "fx_entry": p.get("fx_entry"),
            "value_eur": rules.position_value_eur(p["side"], p["shares"], p["entry_price"] * p["fx_entry"], c.price_eur)
            if has_price else None,
            "role": c.role, "role_label": rules.ROLE_TEXT.get(c.role, c.role),
            "journal": tradejournal.buy_note(conn, p["id"]),
        }))
    return out


def tax_payload(conn, profile: str) -> dict:
    """Steuer im Depot: Jahresstand, realisierte Ergebnisse, Netto-Vorschau je Position und für alles."""
    prof = portfolio.get_profile(conn, profile)
    year = date.today().year
    items = []
    for p in portfolio.open_positions(conn, prof["name"]):
        px = data.last_close(conn, p["ticker"]) or p["entry_price"]
        pv = portfolio.preview_sell(conn, p, px, data.fx_rate(conn, p["currency"]))
        sec = universe.ensure_security(conn, p["ticker"])
        items.append({"ticker": p["ticker"], "name": market.anzeige_name(sec.get("name"), p["ticker"]), "instrument": p["instrument"],
                      "pnl": pv["net_before_tax"], "value": pv["value"], "fee": pv["fee"],
                      "vap": pv.get("vorabpauschale") or 0.0})
    summ = tax.summary(conn, prof, year)
    view = tax.depot_view(summ, prof["allowance"], items, prof.get("church_tax", 0.0))
    real = conn.execute(
        "SELECT action, COUNT(*) n, COALESCE(SUM(gross_pnl),0) gross, COALESCE(SUM(tax),0) tax, "
        "COALESCE(SUM(net_pnl),0) net FROM trades WHERE profile=? AND substr(date,1,4)=? "
        "AND action IN ('verkauf','dividende','zinsen','vorabpauschale') GROUP BY action",
        (prof["name"], str(year))).fetchall()
    from . import kerncheck
    from .. import vorabpauschale
    vorabpauschale.ensure(conn)
    vap = kerncheck.vorabpauschale(conn, prof["name"])
    vap["booked"] = vorabpauschale.year_booked(conn, prof["name"], year)
    # Fällig am ersten Werktag des Folgejahres gegen den vollen Freibetrag des neuen Jahres
    vap["tax"] = round(max(0.0, vap["taxable"] - prof["allowance"]) * summ["rate"], 2)
    return clean({"year": year, "allowance": prof["allowance"], "church_tax": prof.get("church_tax", 0.0),
                  "state": summ, "realized": {r["action"]: dict(r) for r in real}, **view,
                  "settings": tax.person_settings(conn), "withholding": dividends.withholding_year(conn, prof["name"], year),
                  "vorabpauschale": vap})


_SHARED: dict = {}          # Marktlage für alle Kunden gleich: einmal je Kursstand rechnen (Lasttest Phase I)
_SHARED_LOCK = threading.Lock()


def _shared(conn, name: str, fn, stamp=None):
    """Ergebnis, das nur von Kursen und Makrodaten abhängt, nicht vom Kunden. Neu bei neuem Kursstand,
    spätestens nach 10 Minuten (Makro-Abrufe ändern den Kursstand nicht immer). stamp: weiterer Stand, bei dessen
    Änderung neu gerechnet wird."""
    key = (name, data.prices_version(conn), stamp)

    def cached():
        with _SHARED_LOCK:
            hit = _SHARED.get(name)
        return hit if hit and hit[0] == key and time.monotonic() - hit[1] < 600 else None

    if (hit := cached()):
        return hit[2]
    with _key_lock("shared", name):
        if (hit := cached()):
            return hit[2]
        val = fn()
        with _SHARED_LOCK:
            _SHARED[name] = (key, time.monotonic(), val)
        return val


def overview(conn, profile: str | None) -> dict:
    profiles = portfolio.list_profiles(conn)
    if not profiles:
        return {"profiles": [], "profile": None}
    prof = portfolio.get_profile(conn, profile) if profile else profiles[0]
    pos = portfolio.open_positions(conn, prof["name"])
    invested = 0.0
    for p in pos:
        px = data.last_close(conn, p["ticker"]) or p["entry_price"]
        fx = data.fx_rate(conn, p["currency"])
        invested += rules.position_value_eur(p["side"], p["shares"], p["entry_price"] * p["fx_entry"], px * fx)
    equity = prof["cash"] + invested
    fm = fees.model(prof["broker"], prof["tariff"])
    dsplit = scanner.depot_split(conn, prof, pos, fm)
    year = date.today().year
    with STATE.lock:
        scan = STATE.scans.get(prof["name"])
    job = job_view()   # Server: fremde Profilnamen/Fehler nicht zeigen
    states = _shared(conn, "market_states", lambda: scanner.market_states(conn, markets_mod.signal_keys()))
    mac = _shared(conn, "macro", lambda: macro.state(conn))
    alerts = [dict(r) for r in conn.execute(
        "SELECT * FROM alerts WHERE profile IS NULL OR profile=? ORDER BY id DESC LIMIT 30", (prof["name"],))]
    last_price = _shared(conn, "last_price", lambda: data.last_price_date(conn))
    rates = _shared(conn, "rates", lambda: macro_eu.state(conn))
    ampel = _shared(conn, "ampel", lambda: makro_ampel.state(conn))
    return clean({
        "profiles": [p["name"] for p in profiles], "profile": prof, "tariff": fm.name, "broker_trailing": fm.trailing_stop,
        "equity": equity, "invested": invested,
        "pnl_pct": (equity / prof["capital"] - 1) * 100 if prof["capital"] else None,
        "positions": len(pos), "tax": tax.summary(conn, prof, year),
        "depot": {"core_eur": dsplit.core_eur, "dust_eur": dsplit.dust_eur, "trading_eur": dsplit.trading_eur,
                  "trading_positions": len(dsplit.trading), "trading_equity": dsplit.trading_equity(prof["cash"]),
                  "core_hint": rules.core_hint(dsplit.core_eur, equity)},
        "markets": {m: clean(st) for m, st in states.items()}, "macro": {**clean(mac), "text": mac.text()},
        "rates": clean(rates), "makro_ampel": clean(ampel), "dividends_year": corporate.dividends_received(conn, prof["name"], year),
        "cash_interest": {**cashzinsen.get(conn, prof["name"]), "year": cashzinsen.year_total(conn, prof["name"], year)},
        "alerts": alerts, "unseen": sum(1 for a in alerts if not a["seen"]), "job": job,
        "scan_time": scan["time"] if scan else None, "last_price_date": last_price,
        "auto_time": config.settings().get("web", {}).get("auto_time", "22:20"), "build": BUILD,
        "last_auto": _kv_get(conn, "last_auto"), "last_auto_start": _kv_get(conn, "last_auto_start"),
        "last_auto_seconds": _kv_get(conn, "last_auto_seconds"), "disclaimer": DISCLAIMER,
    })


def chart(conn, ticker: str, days: int = 180, full: bool = False, trail: dict | None = None,
          profile: str | None = None) -> dict:
    """Kurse für Sparkline (nur close) oder den großen Chart (full: OHLCV, MA50/200, RSI, MACD).

    trail (optional, nur full): {"hz", "k", "side", "entry_date", "entry", "stop"} -> Trailing-Stop-Linie
    nach exits.trail_path (mit Einstieg: nachgezogener Stop der Position, ohne: Chandelier für ein Signal),
    mit den Trailing-Einstellungen des Profils.
    profile (optional, nur full): eigene Käufe, Verkäufe und Dividenden dieses Werts im gezeigten Zeitraum als
    Markierungen; das Datum rückt auf den nächsten Handelstag im Chart."""
    if not full:
        df = data.load_prices(conn, ticker, (date.today() - timedelta(days=int(days * 1.5))).isoformat())
        df = df.iloc[-days:]
        return clean({"ticker": ticker, "dates": [d.strftime("%Y-%m-%d") for d in df.index],
                      "close": df["Close"].round(4).tolist()})
    from ..indicators import features

    start = date.today() - timedelta(days=int(days * 1.5) + 420)
    if trail and trail.get("entry_date"):
        try:   # der nachgezogene Stop braucht alle Kurse seit dem Einstieg
            start = min(start, date.fromisoformat(str(trail["entry_date"])[:10]) - timedelta(days=60))
        except ValueError:
            trail["entry_date"] = None
    df = data.load_prices(conn, ticker, start.isoformat())
    if df.empty:
        return {"ticker": ticker, "dates": []}
    f = features(df)
    extra = {}
    if trail and trail.get("hz") in config.settings()["horizons"]:
        try:
            k = float(trail.get("k") or config.horizon(trail["hz"])["k_default"])
            num_ = lambda key: float(trail[key]) if trail.get(key) not in (None, "") else None  # noqa: E731
            plan = scanner.trail_plan(portfolio.get_profile(conn, profile)) if profile else {}
            line, strategy, k_used = exits.trail_path(df, f, trail["hz"], k, trail.get("side") or "long",
                                                      trail.get("entry_date"), num_("entry"), num_("stop"), plan)
            hz = config.horizon(trail["hz"])
            regeln_ = exits.trail_rules(hz, k, plan)
            extra = {"trail": line.iloc[-days:], "trail_strategy": strategy, "trail_k": k_used,
                     "trail_lookback": int(hz.get("trail_lookback", 22)),
                     "trail_from_r": regeln_[0].ab_r if regeln_ else 0.0,
                     "trail_rules": [{"name": exits.TRAIL_NAME[x.art], "ab_r": x.ab_r, "k": x.k} for x in regeln_]}
        except (KeyError, ValueError):
            extra = {}
    df, f = df.iloc[-days:], f.iloc[-days:]
    r = lambda s_, d=4: [None if not np.isfinite(v) else round(float(v), d) for v in s_]  # noqa: E731
    if "trail" in extra:
        extra["trail"] = r(extra["trail"])
    if profile:
        extra["trades"] = chart_trades(conn, profile, ticker, df.index)
    return clean({"ticker": ticker, "dates": [d.strftime("%Y-%m-%d") for d in df.index],
                  "open": r(df["Open"]), "high": r(df["High"]), "low": r(df["Low"]), "close": r(df["Close"]),
                  "volume": r(df["Volume"], 0), "ma50": r(f["ma50"]), "ma200": r(f["ma200"]),
                  "rsi14": r(f["rsi14"], 2), "macd": r(f["macd"]), "macd_signal": r(f["macd_signal"]),
                  "macd_hist": r(f["macd_hist"]), **extra})


def chart_trades(conn, profile: str, ticker: str, index) -> list[dict]:
    """Eigene Buchungen (kauf/verkauf/dividende) im Zeitraum des Charts, je auf einen Handelstag gelegt."""
    if not len(index):
        return []
    days = [d.strftime("%Y-%m-%d") for d in index]
    rows = conn.execute("SELECT action, shares, price, date FROM trades WHERE profile=? AND ticker=? "
                        "AND action IN ('kauf', 'verkauf', 'dividende') AND date >= ? ORDER BY date, id",
                        (profile, ticker, days[0])).fetchall()
    out = []
    for a, sh, px, d in rows:
        k = min(int(np.searchsorted(days, str(d)[:10])), len(days) - 1)   # nach dem letzten Kurs: letzter Tag
        out.append({"date": days[k], "booked": str(d)[:10], "action": a,
                    "shares": round(float(sh or 0), 6), "price": round(float(px or 0), 4)})
    return out


def backtest_payload(conn, profile: str) -> list[dict]:
    prof = portfolio.get_profile(conn, profile)
    rows = backtest.load_stats(conn, f"{prof['broker']}:{prof['tariff']}")
    out = []
    for r in rows.values():
        out.append(clean({**r, "robust": backtest.robust(r), "gegen_index": backtest.gegen_index(r)}))
    return sorted(out, key=lambda r: (r["side"], -(r.get("avg_net_pct") or 0)))


# ------------------------------------------------------------------ Tageslauf

def profile_price_tickers(conn, profile: str, scope: str = "all", *, dependencies: bool = True) -> list[str]:
    currencies = {}
    tickers = []
    if scope in ("all", "depot"):
        currencies = {p["ticker"]: p["currency"] for p in portfolio.open_positions(conn, profile)}
        tickers.extend(currencies)
        tickers.extend(r["ticker"] for r in conn.execute(
            "SELECT ticker FROM savings_plans WHERE profile=? AND active=1", (profile,)))
    if scope in ("all", "watch"):
        tickers.extend(r["ticker"] for r in conn.execute("SELECT ticker FROM watchlist WHERE profile=?", (profile,)))
    if not dependencies:
        return list(dict.fromkeys(tickers))
    related = []
    for ticker in dict.fromkeys(tickers):
        sec = conn.execute("SELECT market, currency FROM securities WHERE ticker=?", (ticker,)).fetchone()
        market_key = sec["market"] if sec and sec["market"] in markets_mod.MARKETS else markets_mod.market_of_suffix(ticker)
        related.append(markets_mod.benchmark(market_key))
        currency = currencies.get(ticker) or (sec["currency"] if sec else markets_mod.currency_of(ticker))
        fx = markets_mod.FX_TICKERS.get("GBP" if currency == "GBp" else currency)
        if fx:
            related.append(fx)
    return list(dict.fromkeys([*tickers, *related]))


def live_price_payload(conn, profile: str, scope: str) -> dict:
    tickers = profile_price_tickers(conn, profile, scope, dependencies=False)
    if not 0 < len(tickers) <= LIVE_LARGE_LIMIT:
        return {"enabled": False, "quotes": {}}
    interval = LIVE_POLL_SECONDS if len(tickers) <= LIVE_VIEW_LIMIT else LIVE_LARGE_SECONDS
    started = time.monotonic()
    due = STATE.start_live_prices(tickers, started)
    if due:
        quotes = {}
        try:
            quotes = push.intraday(due)
        except Exception:  # noqa: BLE001  vorübergehender Providerfehler, bisherige Kurse bleiben sichtbar
            pass
        finally:
            STATE.finish_live_prices(due, quotes, started, interval)
    with STATE.lock:
        snapshot = {tk: STATE.live_quotes[tk] for tk in tickers if tk in STATE.live_quotes}
    result = {}
    for tk, quote in snapshot.items():
        sec = conn.execute("SELECT currency FROM securities WHERE ticker=?", (tk,)).fetchone()
        result[tk] = {"price": quote["last"], "time": quote["time"],
                      "currency": sec["currency"] if sec else markets_mod.currency_of(tk)}
    return {"enabled": True, "interval": interval, "quotes": result}


def refresh_profile_prices(tickers: list[str], *, automatic: bool = False) -> dict:
    conn = None
    updated = {}
    try:
        conn = _conn()
        previous = conn.total_changes
        updated = data.update(conn, tickers, log=lambda *_: None, changed_only=automatic)
        changed = conn.total_changes != previous
        if not updated:
            raise RuntimeError("Der Kursanbieter hat keine Kurse geliefert. Gespeicherte Kurse bleiben erhalten.")
        if changed:
            memo_clear()
            if len(tickers) > 100:   # Zwischenlauf nach Börsenschluss (nicht: ein paar Depotwerte beim Öffnen)
                market.invalidate()
                threading.Thread(target=warm_up, daemon=True).start()   # vorrechnen, bevor jemand die App öffnet
            if not automatic:   # Kontext-Cache nicht ganz verwerfen: neu gerechnet werden nur die geänderten Aktien
                with STATE.lock:
                    STATE.scans.clear()
                    STATE.hscans.clear()
        missing = [ticker for ticker in tickers if ticker not in updated]
        warning = f"Keine Kurse für {', '.join(missing[:5])}" if missing else None
        if len(missing) > 5:
            warning += f" und {len(missing) - 5} weitere"
        STATE.set_job(step=f"{len(updated)} Kursreihen abgerufen", warning=warning)
        return {"updated": len(updated), "changed": changed, "warning": warning}
    except Exception as exc:  # noqa: BLE001  im Jobstatus anzeigen
        STATE.set_job(step="Kursabruf fehlgeschlagen", error=str(exc))
        return {"updated": 0, "warning": str(exc)}
    finally:
        if conn is not None:
            conn.close()
        STATE.record_price_refresh(tickers, updated)
        STATE.set_job(running=False, finished=datetime.now().isoformat(timespec="seconds"))


# Backtest per Knopf: eigener Prozess (find_stocks/backtest_lauf.py), damit ein Speicherabbruch nur den Backtest trifft
BACKTEST_CMD = [sys.executable, "-m", "find_stocks.backtest_lauf"]
BACKTEST_OOM = ("Der Backtest brauchte mehr Arbeitsspeicher, als die App hat, und wurde beendet. Die alten Trefferquoten "
                "bleiben. Abhilfe: in Docker Desktop mehr Speicher zuweisen oder im Terminal auf dem Mac rechnen "
                "(find-stocks backtest --profil …).")


def backtest_job(profile: str, cmd: list[str] | None = None) -> None:
    """Rechnet den Standard-Backtest des Profils neu und meldet den Fortschritt in STATE.job (mode 'backtest')."""
    result: dict = {}
    try:
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as err:
            proc = subprocess.Popen([*(cmd or BACKTEST_CMD), "--profil", profile], stdout=subprocess.PIPE,
                                    stderr=err, text=True, encoding="utf-8")
            for line in proc.stdout:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if msg.get("ende") or msg.get("fehler"):
                    result = msg
                elif msg.get("gesamt"):
                    STATE.set_job(step=f"Backtest: {msg.get('fertig', 0)} von {msg['gesamt']} Aktien",
                                  progress={"done": int(msg.get("fertig") or 0), "total": int(msg["gesamt"])})
                elif msg.get("schritt"):
                    STATE.set_job(step=str(msg["schritt"]), progress=None)
            rc = proc.wait()
            err.seek(0)
            tail = [x for x in err.read().strip().splitlines() if x.strip()][-1:]
        if result.get("fehler"):
            STATE.set_job(step="Backtest abgebrochen", error=str(result["fehler"]))
        elif rc in (-9, 137):   # SIGKILL: meist der Speicherwächter (OOM) von Linux bzw. Docker
            STATE.set_job(step="Backtest abgebrochen", error=BACKTEST_OOM)
        elif rc != 0 or not result:
            STATE.set_job(step="Backtest abgebrochen",
                          error=f"Backtest mit Fehler beendet (Code {rc})" + (f": {tail[0][:200]}" if tail else ""))
        elif result.get("hinweis"):
            STATE.set_job(step="Backtest nicht gerechnet", warning=str(result["hinweis"]))
        else:
            STATE.set_job(step=f"Backtest fertig: {result.get('setups', 0)} Setups über {result.get('aktien', 0)} "
                               f"Aktien, davon {result.get('robust', 0)} robust")
            # neue Trefferquoten: Scans (Horizontwahl, ausgeblendete Setups) und Zwischenspeicher neu rechnen
            memo_clear()
            with STATE.lock:
                STATE.scans.clear()
                STATE.hscans.clear()
    except Exception as exc:  # noqa: BLE001  im Jobstatus anzeigen
        STATE.set_job(step="Backtest abgebrochen", error=str(exc))
    finally:
        STATE.set_job(running=False, progress=None, finished=datetime.now().isoformat(timespec="seconds"))


def screener_room(conn, name: str, today: date | None = None) -> dict:
    """Liegt der Screener-Teil unter der eigenen Obergrenze (Depot › Kern und Screener)? Ohne ETF-Kern im Profil
    gibt es keine Grenze. Liegt er darüber, höchstens alle 30 Tage ein Hinweis "Umschichten" (Push)."""
    from . import kernplan
    today = today or date.today()
    try:
        prof = portfolio.get_profile(conn, name)
        now = kernplan.current_state(conn, prof, stock.plans_payload(conn, name))
        cfg = kernplan.load_settings(conn, name)
        cap = float(cfg["max_pct"])
    except Exception:  # noqa: BLE001  (im Zweifel Signale wie bisher melden)
        traceback.print_exc()
        return {"ok": True, "pct": None, "cap": None}
    pct = now["screener_pct"]
    key = f"rebalancing_last:{name}"
    # Grenze nur, wenn der Nutzer sie selbst gesetzt hat (10 % ist nur ein Startwert)
    if not cfg.get("max_pct_own") or now["core"] <= 0 or pct is None or pct <= cap + 0.05:
        if kundenstand.get(conn, key):
            kundenstand.delete(conn, key)
        return {"ok": True, "pct": pct, "cap": cap}
    last = kundenstand.get(conn, key)
    if not last or last <= (today - timedelta(days=30)).isoformat():
        excess = now["screener"] - now["total"] * cap / 100
        de = lambda v, d=0: f"{v:,.{d}f}".replace(",", " ").replace(".", ",").replace(" ", ".")  # noqa: E731
        add_alert(conn, "rebalancing", f"Einzelaktien bei {de(pct, 1)} %, Obergrenze {de(cap)} %",
                  f"Über deiner Grenze: rund {de(excess)} €. "
                  "Bis dahin kommen neue Kaufsignale nur in der App, nicht aufs Handy.", "warn", name)
        kundenstand.put(conn, key, today.isoformat())
    return {"ok": False, "pct": pct, "cap": cap}


def _autopilot_alerts(conn, name: str, events: list[dict]) -> None:
    """Meldungen zum verwalteten Papier-Profil: was gekauft/verkauft wurde und was für morgen geplant ist."""
    de = lambda v: f"{v:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")  # noqa: E731
    for e in events:
        a, tk = e["action"], e["ticker"]
        if a == "kauf":
            add_alert(conn, "autopilot", f"{name}: {tk} gekauft", f"Papierkauf zur Eröffnung, {de(e['price'])}", "buy", name, tk)
        elif a == "verkauf":
            add_alert(conn, "autopilot", f"{name}: {tk} verkauft",
                      (e.get("reason") or "Auftrag ausgeführt") + f", {de(e['price'])}", "sell", name, tk)
        elif a == "kern":
            add_alert(conn, "autopilot", f"{name}: {de(e['amount'])} € in die ETF-Basis ({tk})",
                      f"Papierkauf zur Eröffnung, {de(e['price'])}", "buy", name, tk)
        elif a == "kern_geplant":
            add_alert(conn, "autopilot", f"{name}: Cash in die ETF-Basis zur nächsten Eröffnung", e.get("reason") or "",
                      "info", name, tk, quiet=True)
        elif a == "kauf_verworfen":
            add_alert(conn, "autopilot", f"{name}: {tk} nicht gekauft", "Eröffnung über dem Höchstkurs oder Limit voll",
                      "info", name, tk, quiet=True)
        elif a in ("kauf_geplant", "verkauf_geplant"):
            add_alert(conn, "autopilot", f"{name}: {tk} {'Kauf' if a == 'kauf_geplant' else 'Verkauf'} zur nächsten Eröffnung",
                      e.get("reason") or "neues Signal", "info", name, tk, quiet=True)


def _rollback(conn) -> None:
    """Nach einem abgefangenen Fehler im Tageslauf: offene, nicht festgeschriebene Änderungen verwerfen (SQLite),
    damit das nächste commit() einer anderen Stelle keine halbe Buchung festschreibt."""
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001
        traceback.print_exc()


def _customer_day(conn, news: bool) -> None:
    """Tageslauf-Teil je Profil: Splits, verwaltetes Profil, Positionen, Scan, Watchlist, News."""
    for prof in portfolio.list_profiles(conn):
        name = prof["name"]
        STATE.set_job(step=f"Splits und Dividenden ({name})")
        try:
            corporate.process(conn, name, add_alert)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            _rollback(conn)
        try:   # Vorabpauschale des Vorjahres am ersten Werktag (einmal je Position und Jahr)
            from .. import vorabpauschale
            vr = vorabpauschale.run(conn, name)
            if vr["booked"]:
                s_vap = sum(b["vap"] for b in vr["booked"])
                s_tax = sum(b["tax"] for b in vr["booked"])
                add_alert(conn, "steuer", f"{name}: Vorabpauschale {vr['year']} gebucht",
                          f"{s_vap:.2f} € für {', '.join(sorted({b['ticker'] for b in vr['booked']}))}, "
                          f"Steuer {s_tax:.2f} €".replace(".", ","), "info", name, None, quiet=True)
            if vr.get("hint_new"):
                add_alert(conn, "steuer", f"{name}: Vorabpauschale {vr['year']} nicht gebucht", vr["hint"], "warn",
                          name, None)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            _rollback(conn)
        try:   # Zinsen auf Cash (nur wenn im Profil eingeschaltet)
            for z in cashzinsen.accrue(conn, name):
                add_alert(conn, "zinsen", f"{name}: Zinsen {z['month']} gutgeschrieben",
                          f"{z['net']:.2f} € netto ({z['gross']:.2f} € brutto, Steuer {z['tax']:.2f} €)".replace(".", ","),
                          "info", name, None, quiet=True)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            _rollback(conn)
        if autopilot.enabled(prof):
            STATE.set_job(step=f"Verwaltetes Profil: Aufträge und Stops ({name})")
            try:
                _autopilot_alerts(conn, name, autopilot.fill_orders(conn, name) + autopilot.check_exits(conn, name)
                                  + autopilot.rebalance(conn, name))
            except Exception:  # noqa: BLE001  (Papier-Profil, Tageslauf nicht abbrechen)
                traceback.print_exc()
                _rollback(conn)
        STATE.set_job(step=f"Positionen prüfen ({name})")
        for p in positions_payload(conn, name, apply_stops=True):
            if p["action"] in ("verkaufen", "teilverkauf"):
                quiet, detail = False, p["reason"]
                if p["reason"].lower().startswith("stop") and p.get("stop") is not None:
                    # gleicher Stop schon gemeldet (Stop-Wächter oder Vortag): nur App, nach 3 Tagen einmal erinnern
                    ev = push.stop_event(conn, "verkauf", name, p["id"], p["stop"])
                    quiet = ev == "still"
                    if ev == "erinnern":
                        detail = "Erinnerung: Verkauf noch nicht eingetragen. " + detail
                add_alert(conn, "verkauf", f"{p['ticker']}: Regel ausgelöst", detail, "sell", name, p["ticker"],
                          quiet=quiet)
            elif p["action"] == "stop":
                add_alert(conn, "stop", f"{p['ticker']}: Nachzieh-Regel ergibt Stop {str(round(p['new_stop'], 2)).replace('.', ',')}",
                          "Beim Broker anpassen (Trailing-Stop)" + (
                              f": {p['new_stop'] * p['fx']:.2f} € bei deinem Broker".replace(".", ",")
                              if p["currency"] != "EUR" else "."), "warn", name, p["ticker"])
            for w in p["warnings"]:
                if w.startswith(scanner.CLUSTER_PREFIX):   # nur in der App, kein täglicher Hinweis/Push
                    continue
                if w.startswith(scanner.MISSED_STOP_PREFIX):
                    missed_stop_alert(conn, name, p, w)
                    continue
                add_alert(conn, "warnung", f"{p['ticker']}: Hinweis", w, "warn", name, p["ticker"])
        STATE.set_job(step=f"Scan ({name})")
        before = {c["ticker"] for c in (STATE.scans.get(name) or {}).get("cands", [])}
        before |= {p["ticker"] for p in portfolio.open_positions(conn, name)}
        # nach einem Neustart ist STATE.scans leer: Signale der letzten Tage nicht erneut als neu melden
        since5 = (date.today() - timedelta(days=5)).isoformat()
        before |= {r["ticker"] for r in conn.execute(
            "SELECT ticker FROM alerts WHERE kind='signal' AND profile=? AND created>=?", (name, since5))}
        room = screener_room(conn, name)
        res = run_scan(name, news=news)
        with STATE.lock:   # neue Kurse: Scans der einzelnen Horizonte beim nächsten Aufruf neu rechnen
            for key in [k for k in STATE.hscans if k[0] == name]:
                STATE.hscans.pop(key, None)
        if autopilot.enabled(prof):
            try:
                # News-Veto und Quartalszahlen nur für die Kandidaten laden, für die Aufträge entstehen würden
                # (der automatische Lauf lädt sonst keine News, Termine erst nach dem Scan)
                cands = autopilot.vet_candidates(conn, name, res["cands"])
                _autopilot_alerts(conn, name, autopilot.queue_buys(conn, name, cands))
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                _rollback(conn)
        for c in res["cands"]:
            if signale_oeffentlich.rule_ok(c) and c["ticker"] not in before:
                # Push nur, wenn der Screener-Anteil noch unter der eigenen Obergrenze liegt
                add_alert(conn, "signal", f"Neues Signal: {c['ticker']} {c['side']}",
                          f"{c['setup_text']} · {c['horizon_label']}", "buy", name, c["ticker"], quiet=not room["ok"])
        STATE.set_job(step=f"Watchlist und Termine ({name})")
        watch = [r["ticker"] for r in conn.execute("SELECT ticker FROM watchlist WHERE profile=?", (name,))]
        own = [p["ticker"] for p in portfolio.open_positions(conn, name)]
        try:
            extras.refresh_earnings(conn, own + watch + [c["ticker"] for c in res["cands"]])
        except Exception:  # noqa: BLE001  (Termine sind Zusatzinfo, Tageslauf nicht abbrechen)
            traceback.print_exc()
            _rollback(conn)
        try:
            extras.refresh_dividends(conn, name)
        except Exception:  # noqa: BLE001  (Dividenden sind Zusatzinfo, Tageslauf nicht abbrechen)
            traceback.print_exc()
            _rollback(conn)
        extras.watch_alerts(conn, name, res, add_alert)
        stock.plan_reminders(conn, name, add_alert)
        STATE.set_job(step=f"News ({name})")
        try:
            g = newsfeed.groups(conn, name, res)
            newsfeed.refresh(conn, list(g["depot"] | g["watch"] | g["signal"]), general=True, max_age_min=0)
            since = (datetime.now() - timedelta(days=1)).astimezone().isoformat()
            for tk in g["depot"] | g["watch"]:
                for r in conn.execute("SELECT * FROM news_items WHERE ticker=? AND strength>=3 AND published>=?",
                                      (tk, since)):
                    add_alert(conn, "news", f"{tk}: {r['title'][:90]}", f"{r['source']} · {r['event']}",
                              "warn" if r["direction"] < 0 else "info", name, tk)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            _rollback(conn)


def _customers_day(conn, market_alerts: list, news: bool) -> None:
    """Mac: einmal ohne Umschalten. Server: je Kunde mit dessen Zeilen, Marktmeldungen und eigenem Push-Bündel."""
    users = mandanten.customers(conn)
    multi = users != [None]
    for user in users:   # Mac: einmal ohne Umschalten; Server: je Kunde mit dessen Zeilen und Push
        with mandanten.as_customer(conn, user):
            if multi:
                push.begin_batch()
            try:
                for a in market_alerts:
                    add_alert(conn, *a)
                _customer_day(conn, news)
                if multi:   # Wochenstand je Kunde speichern (Grundlage der Wochenveränderung), dann Zusammenfassung
                    from .. import wochenbericht
                    weekly = wochenbericht.build(conn)
                    wochenbericht.record(conn, weekly)
                    push.weekly_digest(conn, weekly)
            except Exception:  # noqa: BLE001  (ein Kunde darf den Lauf der anderen nicht abbrechen)
                _rollback(conn)
                if not multi:
                    raise   # Mac: wie bisher, der Lauf gilt als gescheitert und wird wiederholt
                traceback.print_exc()
            finally:
                if multi:
                    push.flush(conn)


def open_tickers_all(conn) -> list[str]:
    """Ticker aller offenen Positionen. Server: je Kunde (ohne gesetzten Kunden zeigt die Zeilen-Sperre keine)."""
    out: list[str] = []
    for user in mandanten.customers(conn):
        with mandanten.as_customer(conn, user):
            out += [r["ticker"] for r in conn.execute("SELECT DISTINCT ticker FROM positions WHERE open=1")]
    return list(dict.fromkeys(out))


def missing_prices(stored: dict, tickers: list[str]) -> str | None:
    """Fehlertext, wenn der Tageslauf kaum Kurse bekam. yf.download wirft bei Drosselung nicht, sondern liefert
    leere Tabellen; data.update meldet dann ein leeres Ergebnis. Auch an Feiertagen kommen für fast alle Werte Zeilen
    zurück (Abruf ab letztem Kurs − 5 Tage), unter der Hälfte ist also immer eine Störung."""
    if not tickers or len(stored) * 2 >= len(tickers):
        return None
    return (f"Kurse nur für {len(stored)} von {len(tickers)} Werten geladen (Yahoo nicht erreichbar oder gedrosselt). "
            "Stops und Signale beruhen auf alten Kursen.")


def release_memory() -> None:
    """Kontext der Scans verwerfen und freien Speicher ans System zurückgeben. Der Kontext (gut 2 GB bei 15 Märkten)
    wird nach den Scans nicht mehr gebraucht, die Vorwärtstests laden ihre Kurse selbst. Beides zusammen brachte den
    Container am 24. 12. 2026 mehrfach ans Speicherlimit. Öffnet jemand eine Ansicht, baut sie ihn neu auf."""
    extras.invalidate()
    gc.collect()
    try:   # glibc behält freigegebenen Speicher sonst; auf dem Mac ohne Docker gibt es die Funktion nicht
        ctypes.CDLL(None).malloc_trim(0)
    except (AttributeError, OSError):
        pass


def daily_job(news: bool = False, *, reserved: bool = False) -> None:
    """Kurse laden, Positionen prüfen (Stops nachziehen), Scan je Profil, Hinweise erzeugen."""
    if not reserved and not STATE.start_job("daily", "Kurse laden"):
        return
    conn = None
    try:
        conn = _conn()
        push.begin_batch()   # Meldungen sammeln, am Ende gebündelt aufs Handy
        s = config.settings()
        last_uni = _kv_get(conn, "universe_refreshed")
        if not last_uni or last_uni < (date.today() - timedelta(days=7)).isoformat():
            STATE.set_job(step="Indexlisten aktualisieren")
            universe.refresh(conn, None, log=lambda *_: None)
            sectors.normalize_universe(conn)
            _kv_set(conn, "universe_refreshed", date.today().isoformat())
        secs = universe.load(conn)   # Märkte des Signal-Scans (settings.yaml: signal_markets)
        sig_keys = ",".join(sorted(markets_mod.signal_keys()))
        if _kv_get(conn, "signal_history_markets") != sig_keys:
            # Neue Signal-Märkte hatten als Screener-Werte nur zwei Jahre Kurse; der Scan braucht rund 4,5 Jahre
            # (Residual-Momentum). Einmalig nachladen, danach reicht das normale Update.
            STATE.set_job(step=f"Kurshistorie für neue Signal-Märkte nachladen ({len(secs)} Werte prüfen)")
            data.backfill_many(conn, [x["ticker"] for x in secs], years=6, log=lambda *_: None)
            _kv_set(conn, "signal_history_markets", sig_keys)
        etfs = markets_mod.etf_tickers()
        tickers = ([x["ticker"] for x in secs] + list(markets_mod.benchmarks().values()) + etfs
                   + markets_mod.fx_tickers() + macro.all_tickers())
        tickers += open_tickers_all(conn)   # Server: offene Positionen aller Kunden (ohne Kunde zeigt RLS keine)
        from .. import kandidatenpruefung
        tickers += kandidatenpruefung.beobachtet(conn)   # Vorwärtstest: auch Aktien, die den Index verlassen haben
        tickers = list(dict.fromkeys(tickers))
        STATE.set_job(step=f"Kurse laden ({len(tickers)} Werte)")
        no_prices = missing_prices(data.update(conn, tickers, log=lambda *_: None), tickers)
        if not no_prices and _kv_get(conn, "vergleichsreihen") != ",".join(etfs):
            # Vergleichsreihen mit Dividenden (Runde 34) einmalig so weit zurück wie die Aktien im Backtest. Klappt der
            # Abruf nicht, versucht es der nächste Lauf; bis dahin steht im Backtest „keine Daten“.
            STATE.set_job(step="Vergleichsreihen mit Dividenden laden")
            data.backfill_many(conn, etfs, years=20, log=lambda *_: None)
            if all(data.last_date(conn, tk) for tk in etfs):
                _kv_set(conn, "vergleichsreihen", ",".join(etfs))
        # Werte nur für Screener und Suche: zwei Jahre reichen (Renditen, 52-Wochen-Hoch, Risiko)
        extra = [x["ticker"] for x in universe.load(conn, screener=True) if x["ticker"] not in set(tickers)]
        if extra and not no_prices:   # gedrosselt: nicht noch mehr abfragen
            STATE.set_job(step=f"Kurse laden, Screener ({len(extra)} Werte)")
            data.update(conn, extra, years=2, log=lambda *_: None)
        last_info = _kv_get(conn, "fundamentals_refreshed")
        sectors.ensure_table(conn)
        old_rows = conn.execute("SELECT COUNT(*) FROM fundamentals WHERE COALESCE(v,0)<2").fetchone()[0]
        # neue Werte (z. B. neue Märkte) und leere Zeilen (gedrosselte Yahoo-Antworten) nicht eine Woche warten lassen
        gaps = conn.execute(
            "SELECT COUNT(*) FROM securities s LEFT JOIN fundamentals f USING(ticker) "
            "WHERE COALESCE(s.indices,'') NOT IN ('', 'ausgeschieden') AND (f.ticker IS NULL OR "
            "(COALESCE(f.sector,'')='' AND COALESCE(f.country,'')='' AND f.market_cap IS NULL))").fetchone()[0]
        if not last_info or old_rows or gaps or last_info < (date.today() - timedelta(days=7)).isoformat():
            STATE.set_job(step="Fundamentaldaten (wöchentlich)")
            sectors.update(conn, [x["ticker"] for x in universe.load(conn, screener=True)],
                           max_age_days=7, log=lambda *_: None)
            _kv_set(conn, "fundamentals_refreshed", date.today().isoformat())
        extras.invalidate()
        memo_clear()
        market.invalidate()
        STATE.set_job(step="Zinsen und Inflation (FRED, EZB)")
        have = conn.execute("SELECT COUNT(*) FROM prices WHERE ticker='FRED:ECBDFR'").fetchone()[0]
        macro_eu.update(conn, years=2 if have > 400 else 20, log=lambda *_: None)
        market_alerts = []   # gelten für alle; auf dem Server bekommt jeder Kunde sie einzeln
        mac = macro.state(conn)
        for n in mac.notes:
            market_alerts.append(("markt", n, mac.text(), "warn"))
        for n in macro_eu.state(conn).notes:
            market_alerts.append(("markt", n, "Quelle: FRED / EZB", "warn"))
        # Makro-Ampel: Signal ist der Monatsentscheid (wie in Runde 11 getestet), Push nur, wenn er wechselt
        first = _kv_get(conn, makro_ampel.KV_KEY) is None   # erster Lauf mit Monatsentscheid: nur festhalten
        amp = makro_ampel.state(conn)
        if amp.get("available"):
            prev, now = _kv_get(conn, "makro_ampel"), "aus" if amp["risk_off"] else "an"
            if prev and prev != now and not first:
                d = amp["decided_on"].split("-")
                market_alerts.append(("ampel", f"Konjunktur-Ampel: Risiko {now}",
                                      f"Monatsentscheid vom {d[2]}.{d[1]}.{d[0]}: {amp['text']}. "
                                      + makro_ampel.EVIDENCE, "warn" if now == "aus" else "info"))
            makro_ampel.remember(conn, amp)
            _kv_set(conn, "makro_ampel", now)
        try:
            corporate.backup(conn)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        try:
            from .. import datenschutz
            datenschutz.purge(conn)   # Server: Löschanträge älter als 30 Tage endgültig löschen
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        _customers_day(conn, market_alerts, news)
        release_memory()
        STATE.set_job(step="Gewinnwachstum beobachten (nur Vorwärtstest)")
        try:
            from .. import gewinnwachstum
            gewinnwachstum.tageslauf(conn)
        except Exception:  # noqa: BLE001  (Beobachtung, Tageslauf nicht abbrechen)
            traceback.print_exc()
        release_memory()
        STATE.set_job(step="Trendfolge beobachten (nur Vorwärtstest)")
        try:
            from .. import trendfolge
            trendfolge.tageslauf(conn, log=lambda *_: None)
        except Exception:  # noqa: BLE001  (Beobachtung, Tageslauf nicht abbrechen)
            traceback.print_exc()
        STATE.set_job(step="Faktor-Rotation beobachten (nur Vorwärtstest)")
        try:
            from .. import faktorrotation
            faktorrotation.tageslauf(conn, log=lambda *_: None)
        except Exception:  # noqa: BLE001  (Beobachtung, Tageslauf nicht abbrechen)
            traceback.print_exc()
        STATE.set_job(step="Hebel-Trend-Mix beobachten (nur Vorwärtstest)")
        try:
            from .. import hebeltrend
            hebeltrend.tageslauf(conn, log=lambda *_: None)
        except Exception:  # noqa: BLE001  (Beobachtung, Tageslauf nicht abbrechen)
            traceback.print_exc()
        STATE.set_job(step="Analysten-Depot Mittelwerte beobachten (nur Vorwärtstest)")
        try:
            from .. import analystendepot
            analystendepot.tageslauf(conn, log=lambda *_: None)
        except Exception:  # noqa: BLE001  (Beobachtung, Tageslauf nicht abbrechen)
            traceback.print_exc()
        release_memory()
        STATE.set_job(step="Analysten-Einordnung (nur Erklärung)")
        try:
            from .. import einordnung
            einordnung.tageslauf(conn, log=lambda *_: None)
        except Exception:  # noqa: BLE001  (Erklärung, Tageslauf nicht abbrechen)
            traceback.print_exc()
        STATE.set_job(step="Buffett-Check (nur Einordnung)")
        try:
            from .. import buffett
            buffett.refresh(conn, log=lambda *_: None)
        except Exception:  # noqa: BLE001  (Einordnung, Tageslauf nicht abbrechen)
            traceback.print_exc()
        STATE.set_job(step="Kandidaten-Prüfung protokollieren (nur Vorwärtstest)")
        try:
            # dict.values: auf dem Server die Scans aller Kunden (nur Marktdaten, STATE.scans zeigt sonst nur eigene)
            kandidatenpruefung.tageslauf(conn, list(dict.values(STATE.scans)), seit=STATE.job.get("started"))
        except Exception:  # noqa: BLE001  (Beobachtung, Tageslauf nicht abbrechen)
            traceback.print_exc()
        STATE.set_job(step="Wochenbericht (Depots gegen Welt-ETF)")
        weekly = None
        try:
            from .. import wochenbericht
            if mandanten.customers(conn) == [None]:   # Server: je Kunde schon in _customers_day gespeichert
                weekly = wochenbericht.build(conn)
                wochenbericht.record(conn, weekly)
                wochenbericht.write_file(weekly)
        except Exception:  # noqa: BLE001  (Zusatz, Tageslauf nicht abbrechen)
            traceback.print_exc()
        try:
            push.weekly_digest(conn, weekly)   # freitags eine ruhige Nachricht statt vieler einzelner
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        STATE.set_job(step="Datenstand für den Chat")
        try:
            from . import snapshot
            with STATE.lock:
                scans = STATE.scans.copy()
            snapshot.write(conn, scans, weekly=weekly)
            snapshot.write_public(conn, scans)   # Ansicht zum Teilen, ohne Depot
        except Exception:  # noqa: BLE001  (Zusatz, Tageslauf nicht abbrechen)
            traceback.print_exc()
        if no_prices:   # last_auto bleibt alt: Der Lauf gilt als gescheitert und wird wiederholt (_scheduler_tick)
            STATE.set_job(step="Fehler", error=no_prices)
            return
        end = datetime.now()
        _kv_set(conn, "last_auto", end.isoformat(timespec="seconds"))
        with STATE.lock:
            started = STATE.job.get("started")
        if started:   # Start und Dauer merken, damit die App zeigen kann, wie lange der Lauf gebraucht hat
            _kv_set(conn, "last_auto_start", started)
            _kv_set(conn, "last_auto_seconds", int((end - datetime.fromisoformat(started)).total_seconds()))
        STATE.set_job(step="fertig")
        threading.Thread(target=warm_up, daemon=True).start()   # neue Kurse: Ansichten gleich vorrechnen
    except Exception as exc:  # noqa: BLE001
        STATE.set_job(step="Fehler", error=str(exc))
        traceback.print_exc()
    finally:
        try:
            if conn is not None:
                try:
                    push.flush(conn)
                finally:
                    conn.close()
        finally:
            STATE.set_job(running=False, finished=datetime.now().isoformat(timespec="seconds"))


def scheduler(stop: threading.Event) -> None:
    """Startet den Tageslauf werktags ab der eingestellten Uhrzeit (einmal pro Tag)."""
    while not stop.wait(60):
        try:
            _scheduler_tick()
        except Exception:  # noqa: BLE001  (z. B. Datenbank kurz gesperrt: sonst endete der Thread und kein Tageslauf mehr bis zum Neustart)
            traceback.print_exc()
        try:
            _early_tick()
        except Exception:  # noqa: BLE001
            traceback.print_exc()


AUTO_RETRY_MINUTES = 30   # nach einem gescheiterten Tageslauf: 30, 60, 90 Min. warten, höchstens 4 Versuche bis Mitternacht
AUTO_MAX_TRIES = 4
_AUTO_FAILS: dict = {"day": None, "count": 0, "at": 0.0}


def _scheduler_tick(now: datetime | None = None, run=None) -> None:
    run = run or daily_job
    cfg = config.settings().get("web", {})
    if not cfg.get("auto", True):
        return
    now = now or datetime.now()
    hh, mm = (int(x) for x in str(cfg.get("auto_time", "22:20")).split(":"))
    if now.weekday() >= 5 or (now.hour, now.minute) < (hh, mm):
        return
    conn = _conn()
    try:
        last = _kv_get(conn, "last_auto") or ""
    finally:
        conn.close()
    if not due(last, now, hh, mm) or STATE.job.get("running"):
        return
    # Scheitert der Lauf (z. B. Yahoo nicht erreichbar), nicht jede Minute neu starten, sondern mit Pause
    day = now.date().isoformat()
    if _AUTO_FAILS["day"] != day:
        _AUTO_FAILS.update(day=day, count=0, at=0.0)
    if _AUTO_FAILS["count"] >= AUTO_MAX_TRIES:
        return
    if _AUTO_FAILS["count"] and now.timestamp() - _AUTO_FAILS["at"] < AUTO_RETRY_MINUTES * 60 * _AUTO_FAILS["count"]:
        return
    run()
    if STATE.job.get("error"):
        _AUTO_FAILS.update(count=_AUTO_FAILS["count"] + 1, at=now.timestamp())
        # Nach Mitternacht läuft nichts mehr (oben: vor der Startzeit). Ab 22:20 passen nur drei Versuche in den Tag
        # (22:20, 22:50, 23:50), der Hinweis muss also schon nach dem letzten kommen, der heute noch möglich war.
        retry = now + timedelta(minutes=AUTO_RETRY_MINUTES * _AUTO_FAILS["count"])
        if _AUTO_FAILS["count"] >= AUTO_MAX_TRIES or retry.date() != now.date():
            c = _conn()
            try:
                add_alert(c, "fehler", "Tageslauf heute mehrfach gescheitert",
                          f"{_AUTO_FAILS['count']} Versuche ohne Erfolg ({STATE.job.get('error')}). Morgen geht es automatisch "
                          "weiter, oder in der App „Jetzt aktualisieren“.", level="warn")
            finally:
                c.close()


def closed_today_tickers(conn, now: datetime | None = None) -> list[str]:
    """Alle Werte (Screener, Indizes, Währungen), deren Heimatbörse heute schon geschlossen hat und deren
    heutiger Schlusskurs noch fehlt. Am frühen Abend sind das Europa und Asien, die USA nicht."""
    now = now or datetime.now(timezone.utc)
    tickers = ([x["ticker"] for x in universe.load(conn, screener=True)] + list(markets_mod.benchmarks().values())
               + markets_mod.fx_tickers())
    tickers += [r[0] for r in conn.execute("SELECT DISTINCT ticker FROM positions WHERE ticker IS NOT NULL")]
    result = []
    for tk in dict.fromkeys(tickers):
        hours = data.exchange_hours(tk)
        if hours is None:
            continue
        local_day = now.astimezone(ZoneInfo(hours[0])).date()
        if local_day.weekday() >= 5 or not data.session_closed(tk, local_day, now):
            continue
        if (data.last_date(conn, tk) or "") >= local_day.isoformat():
            continue
        result.append(tk)
    return result


def early_prices_job() -> None:
    """Zwischenlauf: Schlusskurse aller Börsen, die schon geschlossen haben, ohne Signale und Push.
    Den vollen Tageslauf (Signale, Stops, Hinweise) ersetzt er nicht."""
    conn = None
    try:
        conn = _conn()
        tickers = closed_today_tickers(conn)
        _kv_set(conn, "last_early", datetime.now().isoformat(timespec="seconds"))
    finally:
        if conn is not None:
            conn.close()
    if not tickers:
        STATE.set_job(running=False, finished=datetime.now().isoformat(timespec="seconds"))
        return
    STATE.set_job(step=f"Neue Schlusskurse laden ({len(tickers)} Werte)")
    refresh_profile_prices(tickers, automatic=True)


EARLY_PAUSE_BEFORE_DAILY = timedelta(minutes=20)


def close_due_between(since: datetime, now: datetime) -> bool:
    """Ist zwischen `since` und `now` (naive deutsche Zeit, wie web.auto_time) an einer Börse ein Schlusskurs fällig
    geworden (Handelsende + Puffer, werktags in der Zeitzone der Börse)? Bewusst nicht die Systemzeitzone: Tests
    und Rechner in UTC rechneten sonst eine Stunde daneben."""
    local = ZoneInfo("Europe/Berlin")
    since, now = since.replace(tzinfo=local), now.replace(tzinfo=local)
    for tz, _, end in set(data.EXCHANGE_HOURS.values()) | {data._NY}:
        zone = ZoneInfo(tz)
        for day in {since.astimezone(zone).date(), now.astimezone(zone).date()}:
            if day.weekday() >= 5:
                continue
            moment = datetime.combine(day, end, tzinfo=zone) + data.CLOSE_BUFFER
            if since < moment <= now:
                return True
    return False


def _early_tick(now: datetime | None = None, run=None) -> None:
    """Werktags ab web.early_from (Standard 08:00) alle web.early_minutes (Standard 60) die Schlusskurse der
    Börsen holen, die inzwischen geschlossen haben: morgens Asien, gegen 18 Uhr Europa, nach 22 Uhr die USA.
    Schon geladene Schlusskurse werden nicht noch einmal abgerufen."""
    cfg = config.settings().get("web", {})
    minutes = int(cfg.get("early_minutes", 60) or 0)
    if not cfg.get("auto", True) or minutes <= 0:
        return
    now = now or datetime.now()
    hh, mm = (int(x) for x in str(cfg.get("early_from", "08:00")).split(":"))
    if now.weekday() >= 5 or (now.hour, now.minute) < (hh, mm):
        return
    # Kurz vor dem Tageslauf keinen Zwischenlauf mehr starten: sonst blockiert er den Tageslauf (18.12. erst 22:28
    # statt 22:20 gestartet), und die US-Schlusskurse lädt der Tageslauf ohnehin selbst.
    ah, am = (int(x) for x in str(cfg.get("auto_time", "22:20")).split(":"))
    if now >= now.replace(hour=ah, minute=am, second=0, microsecond=0) - EARLY_PAUSE_BEFORE_DAILY:
        return
    conn = _conn()
    try:
        last = _kv_get(conn, "last_early") or ""
    finally:
        conn.close()
    # Fällig nach dem Stundenabstand oder sobald seit dem letzten Lauf eine Börse ihren Schlusskurs hat
    # (z. B. Xetra/London 17:50 Uhr statt erst beim nächsten Stundentakt bis zu einer Stunde später).
    if last and datetime.fromisoformat(last) > now - timedelta(minutes=minutes) \
            and not close_due_between(datetime.fromisoformat(last), now):
        return
    if not STATE.start_job("prices", "Neue Schlusskurse laden"):
        return
    (run or early_prices_job)()


class _Skip(Exception):
    pass


def news_loop(stop: threading.Event) -> None:
    """Live-News: alle paar Minuten neue Schlagzeilen für Depot, Watchlist und Markt holen.
    Wichtige Meldungen (Stärke >= 3) zu Depot- und Watchlist-Werten werden als Hinweis gemeldet."""
    wait = 0   # nach gesperrter Datenbank: kürzer warten
    while True:
        minutes = float(config.settings().get("news_feeds", {}).get("live_minutes", 5))
        start = datetime.now().isoformat(timespec="seconds")
        conn = None
        try:
            if STATE.job.get("running"):   # Tageslauf holt die News selbst
                raise _Skip
            conn = _conn()
            mine: dict[tuple, set[str]] = {}   # (Kunde, Profil) → Depot- und Watchlist-Werte
            sigs: set[str] = set()
            users = mandanten.customers(conn)
            for user in users:
                with mandanten.as_customer(conn, user):
                    for prof in portfolio.list_profiles(conn):
                        with STATE.lock:
                            scan = STATE.scans.get(prof["name"])
                        g = newsfeed.groups(conn, prof["name"], scan)
                        mine[(user, prof["name"])] = g["depot"] | g["watch"]
                        sigs |= g["signal"]
            own = set().union(*mine.values()) if mine else set()
            newsfeed.refresh(conn, sorted(own), general=True, max_age_min=max(1, minutes - 1))   # einmal für alle
            newsfeed.refresh(conn, sorted(sigs - own), general=False, max_age_min=30)
            for (user, name), tks in mine.items():
                if not tks:
                    continue
                q = ("SELECT * FROM news_items WHERE fetched>=? AND published>=? AND strength>=3 AND ticker IN (%s)"
                     % ",".join("?" * len(tks)))
                recent = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
                with mandanten.as_customer(conn, user):
                    for r in conn.execute(q, (start, recent, *sorted(tks))).fetchall():
                        add_alert(conn, "news", f"{r['ticker']}: {r['title'][:90]}", f"{r['source']} · {r['event']}",
                                  "warn" if (r["direction"] or 0) < 0 else "info", name, r["ticker"])
        except _Skip:
            pass
        except Exception as exc:  # noqa: BLE001  (Netz weg o. Ä.: beim nächsten Durchlauf erneut)
            if "database is locked" in str(exc):   # anderer Schreiber (Tageslauf, Start-Scan): in 1 Min. erneut
                wait = 60
            else:
                traceback.print_exc()
        finally:
            if conn is not None:
                conn.close()
        if stop.wait(wait if wait else minutes * 60):
            return
        wait = 0


def stop_watch(stop: threading.Event) -> None:
    """Im Handel alle paar Minuten prüfen, ob eine offene Position ihren Stop oder ihr Ziel erreicht hat
    (heutiges Tief/Hoch aus 5-Minuten-Kursen). Meldet als Hinweis und, falls eingerichtet, per Push."""
    while True:
        minutes = float(config.settings().get("push", {}).get("stop_watch_minutes", 10))
        conn = None
        try:
            conn = _conn()
            for user in mandanten.customers(conn):   # Server: je Kunde mit dessen Positionen und Push-Thema
                with mandanten.as_customer(conn, user):
                    try:
                        from .. import webpush
                        webpush.deliver_due(conn)   # nachts vorgemerkte Web-Push-Nachrichten am Morgen zustellen
                        push.retry_failed(conn)     # an einem Netzfehler gescheiterte ntfy-Nachrichten nachholen
                    except Exception:  # noqa: BLE001
                        traceback.print_exc()
                    if push.settings(conn)["on"] and not STATE.job.get("running"):
                        push.stop_watch_once(conn, add_alert)
        except Exception:  # noqa: BLE001  (Netz weg o. Ä.: beim nächsten Durchlauf erneut)
            traceback.print_exc()
        finally:
            if conn is not None:
                conn.close()
        if stop.wait(minutes * 60):
            return


def due(last_auto: str, now: datetime, hh: int, mm: int) -> bool:
    """Tageslauf fällig, wenn der letzte Lauf vor der heutigen Startzeit lag.

    Ein manueller Lauf am Nachmittag ("Jetzt aktualisieren") soll den Abendlauf nach
    US-Börsenschluss nicht verhindern; nur ein Lauf ab der Startzeit zählt.
    """
    slot = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return now >= slot and (last_auto or "") < slot.isoformat(timespec="seconds")


def _route_get(conn, path: str, q: dict, prof: str | None) -> bytes:
    """Rechenintensive Ansichten; das Ergebnis (fertiges JSON) wird in do_GET zwischengespeichert."""
    with STATE.lock:
        scan = STATE.scans.get(prof)
    if path == "/api/journal":
        obj = journal_payload(conn, prof)
    elif path == "/api/heatmap":
        obj = market.heatmap_payload(conn, prof, q.get("period", "1T"), q.get("group", "sektor"),
                                     q.get("market", "alle"), q.get("size", "cap"))
    elif path == "/api/screener":
        obj = market.screener_payload(conn, prof, scan)
    elif path == "/api/search":
        obj = market.search_payload(conn, prof, scan)
    elif path == "/api/etfrotation":   # US-Sektor-Rotation (Kandidat aus Runde 5)
        from .. import etf_rotation
        obj = etf_rotation.payload(conn)
    else:
        obj = market.peers_payload(conn, q["ticker"])
    return json.dumps(clean(obj), ensure_ascii=False).encode()


def _memo_store(key: tuple, body: bytes) -> None:
    with _MEMO_LOCK:
        _MEMO[key] = (time.time(), body)
        # Je Ansicht und Profil nur die letzten vier Antworten behalten (Speicher). Ohne das Profil im Vergleich
        # blieben von 16 vorgerechneten Profilen nur vier übrig, die anderen rechneten bei jedem Aufruf neu.
        group = _memo_group(key)
        same = sorted((k for k in _MEMO if _memo_group(k) == group), key=lambda k: _MEMO[k][0])
        for k in same[:-4]:
            _MEMO.pop(k)


def _memo_group(key: tuple) -> tuple:
    """Kunde, Ansicht, Profil eines Schlüssels aus _memo_key."""
    return key[0], key[1], dict(key[2]).get("profil")


def _memo_get(key: tuple) -> bytes | None:
    with _MEMO_LOCK:
        hit = _MEMO.get(key)
    return hit[1] if hit and time.time() - hit[0] < _MEMO_TTL else None


def _memo_body(conn, path: str, q: dict, prof: str | None) -> bytes:
    """Antwort aus dem Speicher, sonst rechnen: je Ansicht und Profil nur einmal gleichzeitig."""
    key = _memo_key(conn, path, q)
    body = _memo_get(key)
    if body is None:
        with _key_lock("memo", *_memo_group(key)):
            key = _memo_key(conn, path, q)   # während des Wartens kann ein neuer Kursstand gekommen sein
            body = _memo_get(key)
            if body is None:
                body = _route_get(conn, path, q, prof)
                _memo_store(key, body)
    return body


# ------------------------------------------------------------------ Schutz vor fremden Webseiten
# Die App hat kein Passwort. Damit eine beliebige Webseite im selben Browser nichts über 127.0.0.1:8765 buchen,
# löschen oder das Push-Thema umbiegen kann (CSRF) und keine fremde Domain per DNS-Rebinding Depotdaten liest:
# - Host muss lokal/privat sein (Tailscale Serve reicht den .ts.net-Namen durch): IP, Name ohne Punkt, .local,
#   .ts.net usw.; weitere Namen über FIND_STOCKS_ALLOWED_HOSTS (kommagetrennt).
# - POST nur als application/json (fremde Seiten bräuchten dafür eine CORS-Freigabe, die es nicht gibt) und,
#   falls der Browser ein Origin mitschickt, nur von einem ebenso erlaubten Namen.
_LOCAL_SUFFIXES = (".localhost", ".local", ".ts.net", ".internal", ".lan", ".home.arpa")


def _host_name(value: str | None) -> str:
    v = (value or "").split(",")[0].strip().lower()
    if "://" in v:
        v = urlparse(v).netloc
    if v.startswith("["):                       # [::1]:8765
        return v[1:v.find("]")] if "]" in v else v
    return v.rsplit(":", 1)[0] if v.count(":") == 1 else v


def host_allowed(value: str | None) -> bool:
    import ipaddress
    import os
    name = _host_name(value).rstrip(".")
    if not name:
        return False
    extra = {h.strip().lower() for h in os.environ.get("FIND_STOCKS_ALLOWED_HOSTS", "").split(",") if h.strip()}
    if name in extra or name == "localhost" or "." not in name or name.endswith(_LOCAL_SUFFIXES):
        return True
    try:
        ipaddress.ip_address(name)              # direkte IP-Adresse: kein DNS-Rebinding möglich
        return True
    except ValueError:
        return False


def request_allowed(method: str, headers) -> str | None:
    """None = in Ordnung, sonst Grund für die Ablehnung (403)."""
    if not host_allowed(headers.get("Host")):
        return "Unbekannter Host-Name. Weitere Namen über FIND_STOCKS_ALLOWED_HOSTS erlauben."
    if method == "POST":
        if (headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            return "Nur JSON-Anfragen der App erlaubt."
        origin = headers.get("Origin")
        if origin is not None and (origin.strip().lower() == "null" or not host_allowed(origin)):
            return "Anfrage von fremder Webseite abgelehnt."
    return None


# ------------------------------------------------------------------ HTTP

# Größte Anfrage, die der Server annimmt: 60 Abrechnungen als Base64 brauchen rund 10 MB.
MAX_BODY_BYTES = 25 * 1024 * 1024

# Sicherheits-Header für jede Antwort. Inline-Styles bleiben erlaubt (die Oberfläche setzt Breiten und
# Farben per style=""), Skripte nur aus eigenen Dateien: eingeschleustes HTML kann so kein Skript starten.
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; "
                               "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
}


class BodyTooLarge(Exception):
    """Anfrage größer als MAX_BODY_BYTES (Antwort 413)."""


def _internal_error(exc: BaseException) -> dict:
    """Unerwarteter Fehler: Details nur ins Protokoll, der Browser bekommt eine kurze Meldung mit Nummer."""
    ref = f"{int(time.time() * 1000) % 100_000_000:08d}"
    print(f"[find-stocks] Fehler {ref}:", flush=True)
    traceback.print_exc()
    return {"error": f"Interner Fehler (Nummer {ref}). Details stehen im Protokoll des Servers.", "ref": ref}


class Handler(BaseHTTPRequestHandler):
    server_version = "find-stocks"

    def log_message(self, fmt, *args):  # ruhig
        pass

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if len(body) > 4096 and "gzip" in (self.headers.get("Accept-Encoding") or "") \
                and ctype.split(";")[0] in GZIP_TYPES:
            body = gzip.compress(body, compresslevel=5)   # Screener/Suche: 600 KB -> rund 80 KB (iPhone im WLAN)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(clean(obj), ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("Ungültige Länge der Anfrage") from None
        if n < 0:
            raise ValueError("Ungültige Länge der Anfrage")
        if n > MAX_BODY_BYTES:
            raise BodyTooLarge()
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def _stripe_webhook(self, conn):
        from ..billing import webhook
        secret = webhook.geheimnis()
        if not secret:
            return self._json({"error": "unbekannt"}, 404)
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            return self._json({"error": "zu groß"}, 413)
        raw = self.rfile.read(n) if n else b""
        try:
            ereignis = webhook.pruefe(raw, self.headers.get("Stripe-Signature"), secret)
        except webhook.SignaturFehler as exc:
            return self._json({"error": str(exc)}, 400)
        return self._json(webhook.verarbeite(conn, ereignis))

    def do_GET(self):  # noqa: N802
        if (why := request_allowed("GET", self.headers)):
            return self._json({"error": why}, 403)
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path.startswith("/kalender/") and u.path.endswith(".ics"):   # Dividenden-Abo, Adresse mit Geheimnis
            conn = _conn()
            try:
                found = dividends.owner_for_token(conn, u.path[len("/kalender/"):-len(".ics")])
                if not found:
                    return self._send(404, b"Unbekannt", "text/plain; charset=utf-8")
                owner, who = found
                # Ohne Login abgerufen: Kunde kommt aus dem Geheimnis (Server: Zeilen-Sperre auf diesen Kunden)
                tok = db.CURRENT_USER.set(owner)
                try:
                    if hasattr(conn, "set_user"):
                        conn.set_user(owner)
                    return self._send(200, dividends.ical(conn, who).encode(), "text/calendar; charset=utf-8")
                finally:
                    db.CURRENT_USER.reset(tok)
            finally:
                conn.close()
        if not u.path.startswith("/api/"):
            path = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            f = (STATIC / path).resolve()
            if STATIC.resolve() not in f.parents or not f.is_file():
                f = STATIC / "index.html"
            return self._send(200, f.read_bytes(), MIME.get(f.suffix, "application/octet-stream"))
        conn = _conn()
        try:
            prof = q.get("profil")
            if u.path in _MEMO_PATHS:
                return self._send(200, _memo_body(conn, u.path, q, prof), "application/json; charset=utf-8")
            if u.path == "/api/overview":
                return self._json(overview(conn, prof))
            if u.path == "/api/gewinnwachstum":   # Beobachtung Gewinnwachstum (Kandidat aus Runde 6)
                from .. import gewinnwachstum
                report = gewinnwachstum.gespeichert(conn) or {
                    "leer": True, "start": gewinnwachstum.START, "pruefung": gewinnwachstum.CHECK,
                    "regel": gewinnwachstum.REGEL}
                return self._json({"version": gewinnwachstum.VERSION, **report})
            if u.path == "/api/hebeltrend":   # Beobachtung Hebel-Trend-Mix (Kandidat aus Runde 32c)
                from .. import hebeltrend
                report = hebeltrend.gespeichert(conn) or {
                    "leer": True, "start": hebeltrend.START, "pruefung": hebeltrend.CHECK,
                    "pruefung_2": hebeltrend.CHECK_2, "regel": hebeltrend.REGEL}
                return self._json({"version": hebeltrend.VERSION, **report})
            if u.path == "/api/faktorrotation":   # Beobachtung Faktor-Rotation (Kandidat aus Runde 25)
                from .. import faktorrotation
                report = faktorrotation.gespeichert(conn) or {
                    "leer": True, "start": faktorrotation.START, "pruefung": faktorrotation.CHECK,
                    "pruefung_2": faktorrotation.CHECK_2, "regel": faktorrotation.REGEL}
                return self._json({"version": faktorrotation.VERSION, **report})
            if u.path == "/api/trendfolge":   # Beobachtung Trendfolge (Kandidat aus Runde 9)
                from .. import trendfolge
                report = trendfolge.gespeichert(conn) or {
                    "leer": True, "start": trendfolge.START, "pruefung": trendfolge.CHECK, "regel": trendfolge.REGEL}
                return self._json({"version": trendfolge.VERSION, **report})
            if u.path == "/api/analystendepot":   # Beobachtung Analysten-Score S&P 400 (Kandidat aus Runde 17)
                from .. import analystendepot
                report = analystendepot.gespeichert(conn) or {
                    "leer": True, "start": analystendepot.START, "pruefung": analystendepot.CHECK,
                    "regel": analystendepot.REGEL}
                return self._json({"version": analystendepot.VERSION, **report})
            if u.path == "/api/scan":
                hz = q.get("horizont") if q.get("horizont") in HORIZON_CHOICES else None
                with STATE.lock:
                    cached = STATE.hscans.get((prof, hz)) if hz else STATE.scans.get(prof)
                # Für alle gleich: ohne Stückzahl und Depot-Limits des Profils (keine Eignungsprüfung)
                if cached and q.get("refresh") != "1":
                    return self._json(signale_oeffentlich.public_scan(cached, conn))
                return self._json(signale_oeffentlich.public_scan(run_scan(prof, news=q.get("news") == "1", horizon=hz), conn))
            if u.path == "/api/regeln":   # eigene Ausstiegs-Regeln des Profils (rechtlicher Umbau)
                return self._json(regeln.payload(conn, prof))
            if u.path == "/api/positions":
                return self._json(positions_payload(conn, prof))
            if u.path == "/api/autopilot":   # verwaltetes Papier-Profil: Aufträge und Ergebnis
                p = portfolio.get_profile(conn, prof)
                return self._json(clean({"on": autopilot.enabled(p), "orders": autopilot.orders(conn, prof, 30)}))
            if u.path == "/api/chart":
                tr = {key: q.get(key) for key in ("hz", "k", "side", "entry_date", "entry", "stop")} if q.get("hz") else None
                return self._json(chart(conn, q["ticker"], int(q.get("days", 180)), full=q.get("full") == "1", trail=tr,
                                       profile=prof))
            if u.path == "/api/backtest":
                return self._json(backtest_payload(conn, prof))
            if u.path == "/api/risk":
                risiko = extras.risk_payload(conn, prof)
                mit_namen(conn, risiko["positions"])
                return self._json(clean(risiko))
            if u.path in ("/api/watchlist", "/api/calendar"):
                with STATE.lock:
                    scan = STATE.scans.get(prof)
                if u.path == "/api/watchlist":
                    return self._json(extras.watch_payload(conn, prof, scan, cached_ranks=q.get("leicht") == "1"))
                return self._json(extras.calendar_payload(conn, prof, scan))
            if u.path == "/api/ki/status":
                from . import kiscreener
                return self._json(kiscreener.status())
            if u.path == "/api/buffett":   # Buffett-Check (Runde 23), Einordnung je US-Aktie
                from .. import buffett
                return self._json(buffett.payload(conn, q["ticker"]))
            if u.path == "/api/szenario":   # Was wäre gewesen: Stückzahl über N Monate aus der Kursgeschichte
                from . import szenario
                fnum = lambda k: float(q[k]) if q.get(k) not in (None, "") else None  # noqa: E731
                return self._json(clean(szenario.payload(conn, prof, q["ticker"], int(q.get("monate") or 3),
                                                         shares=fnum("stueck"), amount=fnum("betrag"),
                                                         stop_pct=fnum("stop"))))
            if u.path in ("/api/rechner/kaufen-mieten", "/api/rechner/vermietung", "/api/rechner/kredit",
                      "/api/rechner/ziel", "/api/rechner/budget", "/api/rechner/vorsorge", "/api/rechner/absicherung"):   # Immobilien-Rechner (Finanz-Kern)
                from ..finanzkern import rechner
                try:
                    fn = {"kaufen-mieten": rechner.kaufen_mieten, "vermietung": rechner.vermieten,
                          "kredit": rechner.kredit_rechner, "ziel": rechner.ziel_rechner,
                          "budget": rechner.budget_rechner, "vorsorge": rechner.vorsorge_rechner,
                          "absicherung": rechner.absicherung_rechner}[u.path.rsplit("/", 1)[1]]
                    return self._json(fn(q))
                except (ValueError, KeyError) as exc:
                    return self._json({"error": str(exc)}, 400)
            if u.path == "/api/einordnung":   # Analysten-Einordnung (Runde 15: nicht belegt, nur Erklärung)
                from .. import einordnung
                return self._json(einordnung.payload(conn, q["ticker"]))
            if u.path == "/api/einstieg":   # Einstiegs-Check: Kurs jetzt gegen Signal und Regel
                from . import einstieg
                tk = universe.ensure_security(conn, q["ticker"])["ticker"]
                with STATE.lock:
                    scan = STATE.scans.get(prof)
                    quote = STATE.live_quotes.get(tk)
                if quote is None or str(quote.get("time", ""))[:10] != date.today().isoformat():
                    # Abruf je Wert höchstens einmal pro Minute (auch Fehlschläge), sonst kostet jeder Steckbrief
                    # 0,7 s und bei Yahoo-Aussetzern bis zu 10 s.
                    hit = _EINSTIEG_QUOTES.get(tk)
                    if hit and time.monotonic() - hit[0] < 60:
                        quote = hit[1]
                    else:
                        try:
                            quote = push.intraday([tk]).get(tk)
                        except Exception:  # noqa: BLE001  ohne Live-Kurs gilt der letzte Schluss
                            quote = None
                        _EINSTIEG_QUOTES[tk] = (time.monotonic(), quote)
                return self._json(clean(einstieg.payload(conn, prof, tk, scan, quote)))
            if u.path == "/api/kurz-vor-signal":   # Aktien, denen für die Standardregel eine Bedingung fehlt
                from . import kurzvorsignal
                with STATE.lock:
                    scan = STATE.scans.get(prof)
                return self._json(clean(kurzvorsignal.payload(conn, prof, scan)))
            if u.path == "/api/kandidaten-pruefung":   # drei Ebenen, Lücken und Klumpen der Long-Signale (Lesehilfe)
                from . import pruefung
                with STATE.lock:
                    scan = STATE.scans.get(prof)
                return self._json(pruefung.payload(conn, scan, laden_erlaubt=not multi_mode()))
            if u.path == "/api/kandidaten-pruefung/protokoll":   # Schattenprotokoll zum Herunterladen
                from .. import kandidatenpruefung
                return self._json({"version": kandidatenpruefung.REGELVERSION,
                                   "laeufe": kandidatenpruefung.laeufe(conn, q.get("seit")),
                                   "querschnitt": kandidatenpruefung.querschnitt(conn, q.get("seit")),
                                   "eintraege": kandidatenpruefung.protokoll(conn, q.get("seit"))})
            if u.path == "/api/ampel":
                from . import ampel
                return self._json(ampel.payload(conn, q["ticker"]))
            if u.path == "/api/stock":
                return self._json(stock.profile_payload(conn, q["ticker"]))
            if u.path == "/api/financials":
                return self._json(stock.financials_payload(conn, q["ticker"], q.get("period", "year")))
            if u.path == "/api/news":
                with STATE.lock:
                    scan = STATE.scans.get(prof)
                return self._json(newsfeed.news_payload(conn, prof, scan, q.get("f", "alle"), q.get("ticker") or None,
                                                        q.get("source") or None, q.get("topic") or None,
                                                        refresh_now=q.get("refresh", "1") == "1"))
            if u.path == "/api/version":
                # leichtgewichtig, jede Minute abgefragt: Build-Kennung und Zahl ungelesener Hinweise (Glocke)
                unseen = conn.execute("SELECT COUNT(*) FROM (SELECT seen FROM alerts WHERE profile IS NULL OR profile=? "
                                      "ORDER BY id DESC LIMIT 30) WHERE seen=0", (prof or "",)).fetchone()[0]
                return self._json({"build": BUILD, "unseen": unseen})
            if u.path == "/api/plans":
                return self._json(stock.plans_payload(conn, prof))
            if u.path == "/api/kernplan":   # ETF-Kern und Screener-Teil gemeinsam planen
                from . import kernplan
                plan = kernplan.payload(conn, prof)
                plan["deposit_positions"] = mit_namen(conn, plan["deposit_positions"])
                return self._json(plan)
            if u.path == "/api/etfs":
                return self._json(stock.etf_list())
            if u.path == "/api/compare":
                return self._json(extras.compare_payload(conn, q["ticker"], int(q.get("days", 255))))
            if u.path == "/api/vermoegen":   # Vermögensübersicht: Depot, Cash, Immobilie, Schulden, Nettovermögen
                from .. import vermoegen
                return self._json(clean(vermoegen.payload(conn, prof)))
            if u.path == "/api/rendite":   # TTWROR und IZF je Zeitraum, mit ETF-Schatten
                from .. import rendite
                return self._json(clean(rendite.payload(conn, prof)))
            if u.path == "/api/dividends":
                return self._json(clean(dividends.payload(conn, prof, int(q.get("days", 365)),
                                                          plans=q.get("plans", "1") != "0")))
            if u.path == "/api/depot-tag":
                return self._json(depot_day_payload(conn, prof))
            if u.path == "/api/tax":
                return self._json(tax_payload(conn, prof))
            if u.path == "/api/sellpreview":   # Netto-Vorschau im Verkaufsformular, bucht nichts
                pos = portfolio.find_position(conn, prof, q["ticker"], int(q["id"]) if q.get("id") else None)
                fx = data.fx_rate(conn, pos["currency"])
                price = float(q["price"]) / (fx if q.get("eur") == "1" and pos["currency"] != "EUR" else 1)
                sh = float(q["shares"]) if q.get("shares") else None
                if sh is not None and sh <= 0:
                    raise ValueError("Stückzahl muss größer als 0 sein")
                return self._json(clean(portfolio.preview_sell(conn, pos, price, fx, sh)))
            if u.path == "/api/tradejournal":   # Trade-Journal: Notizen je Trade und Auswertung
                journal = tradejournal.payload(conn, prof)
                mit_namen(conn, journal["entries"])
                return self._json(clean(journal))
            if u.path == "/api/trimport":   # bisher eingelesene TR-Abrechnungen
                from .. import trimport
                return self._json(trimport.history(conn, prof))
            if u.path == "/api/trades":
                return self._json(portfolio.trades(conn, prof, 50))
            if u.path == "/api/vergleich":   # Screener gegen Welt-ETF: echte Trades, Signale, Depot-Backtest
                from .. import vergleich
                gegen = vergleich.payload(conn, prof)
                mit_namen(conn, (gegen.get("depot") or {}).get("trades") or [])
                return self._json(clean(gegen))
            if u.path == "/api/job":
                return self._json(job_view())
            if u.path == "/api/push":
                return self._json(push.settings(conn))
            if u.path == "/api/profile/usage":   # was beim Löschen mit wegfällt
                return self._json(portfolio.profile_usage(conn, prof))
            if u.path == "/api/billing/angebot":   # Preisvorschau für die Kaufseite, ohne Stripe
                from ..billing import angebot
                try:
                    a = angebot.berechne(conn, q.get("produkt", "plus"), q.get("intervall", "jahr"), code=q.get("code"),
                                         student=q.get("student") == "1", geworben=q.get("geworben") == "1")
                except angebot.AngebotFehler as exc:
                    return self._json({"error": str(exc)}, 400)
                return self._json({"preis": a.preis, "betrag": a.betrag, "endbetrag": a.endbetrag,
                                   "endbetrag_text": a.endbetrag_text, "hinweis": a.hinweis, "probetage": a.probetage})
            if u.path == "/api/tariffs":
                return self._json([{"broker": b, "tariff": t, "name": name}
                                   for b, t, name in fees.list_tariffs()])
            return self._json({"error": "unbekannt"}, 404)
        except (portfolio.ProfileError, ValueError, KeyError) as exc:
            return self._json({"error": str(exc)}, 400)
        except Exception as exc:  # noqa: BLE001
            return self._json(_internal_error(exc), 500)
        finally:
            conn.close()

    def do_POST(self):  # noqa: N802
        if (why := request_allowed("POST", self.headers)):
            return self._json({"error": why}, 403)
        u = urlparse(self.path)
        if u.path not in _POST_READ_ONLY:
            memo_clear()   # Kauf, Watchlist, Profil usw. ändern, was Screener und Suche zeigen
        conn = _conn()
        try:
            if u.path == "/api/billing/webhook":   # Stripe-Nachrichten; nur aktiv mit Webhook-Geheimnis
                return self._stripe_webhook(conn)
            b = self._body()
            if u.path == "/api/ki/screener":
                from . import kiscreener
                frage = (b.get("frage") or "").strip()
                if not frage:
                    raise ValueError("Bitte eine Frage eingeben.")
                if not kiscreener.api_key():
                    raise ValueError("KI-Screener: kein Claude-API-Schlüssel hinterlegt.")
                prof = b.get("profil")
                with STATE.lock:
                    scan = STATE.scans.get(prof)
                return self._json(clean(kiscreener.run(conn, prof, scan, frage)))
            if u.path == "/api/buy":
                if b.get("stop") in (None, ""):
                    raise ValueError("Bitte einen Stop angeben (für Limits und Positionsgröße). ETFs für die ETF-Basis als Sparplan eintragen.")
                for key, label in (("shares", "Stück"), ("price", "Kaufkurs"), ("stop", "Stop")):
                    b[key] = portfolio.parse_amount(b.get(key), label)
                portfolio.check_stop(b.get("side", "long"), b["price"], b["stop"])
                sec = universe.ensure_security(conn, b["ticker"])
                fx = data.fx_rate(conn, sec["currency"])
                if b.get("price_currency") == "EUR" and sec["currency"] != "EUR":
                    b["price"], b["stop"] = float(b["price"]) / fx, float(b["stop"]) / fx   # Broker-Kurs in Euro
                if not markets_mod.fx_plausible(sec["currency"], fx):
                    raise ValueError(f"Wechselkurs {sec['currency']}→EUR unplausibel ({fx:.4f}). Bitte 'find-stocks daten update' laufen lassen.")
                shares, price = float(b["shares"]), float(b["price"])
                portfolio.purchase_value(shares, price, fx)
                # Harte Limits blockieren immer (auch mit confirm). Nur weiche Hinweise brauchen eine Bestätigung.
                try:
                    chk = extras.buy_check(conn, b["profil"], sec["ticker"], b.get("side", "long"), shares,
                                           price, float(b["stop"]) if b.get("stop") else None, fx)
                except Exception as exc:  # noqa: BLE001  scheitert die Prüfung, gilt der Kauf als gesperrt
                    msg = f"Limits konnten nicht geprüft werden ({exc})."
                    if not b.get("bereits_ausgefuehrt"):
                        return self._json({"blocked": True, "check_failed": True, "errors": [msg],
                                           "error": "Kauf nicht eingetragen: " + msg}, 409)
                    # Nur für Käufe, die beim Broker schon ausgeführt sind: buchen und im Journal vermerken
                    chk = {"block": [], "warn": [msg + " Als bereits ausgeführter Kauf nachgetragen."]}
                    b["confirm"] = True
                if chk["block"] and b.get("bereits_ausgefuehrt"):
                    # wie „find-stocks kauf --trotzdem“: beim Broker schon ausgeführt, also buchen und
                    # die gerissenen Limits als bestätigte Hinweise im Journal vermerken
                    chk = {"block": [], "warn": chk["warn"] + chk["block"]}
                    b["confirm"] = True
                if chk["block"]:
                    return self._json({"blocked": True, "errors": chk["block"],
                                       "error": "Kauf nicht eingetragen: " + " ".join(chk["block"])}, 409)
                if chk["warn"] and not b.get("confirm"):
                    return self._json({"needs_confirm": True, "warnings": chk["warn"]})
                pos = portfolio.buy(conn, b["profil"], b["ticker"], shares, price,
                                    side=b.get("side", "long"),
                                    instrument="knockout" if b.get("side") == "short" else "aktie",
                                    horizon=b.get("horizon", "mittel"), setup=b.get("setup") or "manuell",
                                    stop=float(b["stop"]), tp1=b.get("tp1"), tp2=b.get("tp2"), k=b.get("k"),
                                    currency=sec["currency"], fx=fx, journal=b.get("journal"),
                                    entry_max=float(b["entry_max"]) if b.get("entry_max") else None,
                                    confirmed_warnings=chk["warn"])
                return self._json(pos)
            if u.path == "/api/sell":
                b["price"] = portfolio.parse_amount(b.get("price"), "Verkaufskurs")
                sec = universe.ensure_security(conn, b["ticker"])
                fx = data.fx_rate(conn, sec["currency"])
                if b.get("price_currency") == "EUR" and sec["currency"] != "EUR":
                    b["price"] = float(b["price"]) / fx
                sh = float(b["shares"]) if b.get("shares") not in (None, "") else None   # "2" aus Textfeld wie 2
                res = portfolio.sell(conn, b["profil"], b["ticker"], b["price"], fx, sh, reason=b.get("reason", "App"),
                                     journal=b.get("journal"), empfehlung=b.get("empfehlung"),
                                     position_id=int(b["id"]) if b.get("id") else None)
                return self._json(res)
            if u.path == "/api/trimport/preview":
                from .. import trimport
                files = b.get("files") or []
                if not files or len(files) > 60:
                    raise ValueError("1 bis 60 PDF- oder CSV-Dateien auswählen")
                return self._json(clean(trimport.preview(conn, b["profil"], [trimport.decode_upload(f) for f in files])))
            if u.path == "/api/trimport/book":   # ausgewählte Abrechnungen buchen
                from .. import trimport
                res = trimport.book(conn, b["profil"], b.get("items") or [])
                with STATE.lock:
                    STATE.scans.pop(b["profil"], None)
                return self._json(clean(res))
            if u.path == "/api/tradejournal/note":   # Notiz zu einem Trade nachtragen oder ändern
                return self._json(clean(tradejournal.update_note(conn, b["profil"], int(b["trade_id"]), b)))
            if u.path == "/api/stop":
                stop_px = float(b["stop"])
                if not math.isfinite(stop_px) or stop_px <= 0:
                    raise ValueError("Stop muss eine Zahl größer als 0 sein")
                portfolio.update_stop(conn, int(b["id"]), stop_px)
                return self._json({"ok": True})
            if u.path == "/api/cashzinsen":   # Zinsen auf Cash je Profil: an/aus, Satz, Obergrenze
                cap = b.get("cap")
                return self._json(clean(cashzinsen.configure(conn, b["profil"], bool(b.get("on")), b.get("rate_pa"),
                                                       None if cap in (None, "") else float(cap))))
            if u.path == "/api/tax/settings":   # Kirchensteuer (alle Depots), Veranlagung, Freistellungsaufträge
                joint = b.get("joint")
                return self._json(clean(tax.set_person_settings(
                    conn, church_tax=b.get("church_tax"), joint=None if joint is None else bool(joint),
                    allowances=b.get("allowances"))))
            if u.path == "/api/tax/state":   # Freistellungsauftrag und Steuerstand von Hand korrigieren
                portfolio.get_profile(conn, b["profil"])
                year = date.today().year if b.get("year") in (None, "") else int(b["year"])
                if not 2009 <= year <= date.today().year:   # Abgeltungsteuer seit 2009; Vorjahre korrigierbar
                    raise ValueError(f"Steuerjahr: 2009 bis {date.today().year}")
                # Freistellungsauftrag gegen den Pauschbetrag der Veranlagung prüfen, Kirchensteuer gilt für die
                # Person, also für alle Depots (wie /api/tax/settings)
                tax.set_person_settings(
                    conn, church_tax=b.get("church_tax"),
                    allowances=None if b.get("allowance") is None else {b["profil"]: float(b["allowance"])})
                prof = portfolio.get_profile(conn, b["profil"])
                vals = {k: b.get(k) for k in ("allowance_used", "stock_loss_pot", "general_loss_pot", "tax_paid")}
                return self._json(clean(tax.set_state(conn, prof, year, **vals)))
            if u.path == "/api/regeln":   # eigene Regeln speichern; nur, was der Nutzer selbst einschaltet
                portfolio.get_profile(conn, b["profil"])
                return self._json({"ok": True, "rules": regeln.save(conn, b["profil"], b.get("rules") or {})})
            if u.path == "/api/verkaufsziel":   # festes Verkaufsziel +3 R je Profil an/aus (Runde 8: kostet Rendite)
                # Festes Ziel und Trailing-Take-Profit schließen sich aus: Das feste Ziel käme immer zuerst.
                p = portfolio.update_profile(conn, b["profil"], sell_target_r=3.0 if b.get("on") else 0.0,
                                             tp_trail_r=0 if b.get("on") else None)
                return self._json({"ok": True, "sell_target_r": p.get("sell_target_r") or 0})
            if u.path == "/api/autopilot":   # Verwaltung an/aus (an = getestete Grundeinstellungen)
                p = autopilot.enable(conn, b["profil"], bool(b.get("on")))
                with STATE.lock:
                    STATE.scans.pop(b["profil"], None)
                return self._json({"ok": True, "autopilot": bool(p.get("autopilot"))})
            if u.path == "/api/ausstieg":   # Teilverkauf, Trailing-Stop und Trailing-Take-Profit je Profil (0 = aus)
                prof = portfolio.get_profile(conn, b["profil"])
                felder = ("tp1_r", "trail_from_r", "trail_k", "tp_trail_r", "tp_trail_k")
                vals = {k: b.get(k) for k in felder}
                an = lambda k: vals[k] not in (None, "", 0, "0", "aus", False)  # noqa: E731
                if autopilot.enabled(prof) and (an("trail_from_r") or an("tp_trail_r")):
                    raise ValueError("Das Papier-Profil handelt nach der Vorlage der App, Trailing geht dort nicht")
                p = portfolio.update_profile(conn, prof["name"], **vals,
                                             sell_target_r=0 if an("tp_trail_r") else None)
                with STATE.lock:
                    STATE.scans.pop(prof["name"], None)
                return self._json({"ok": True, **{k: p.get(k) for k in felder}, "sell_target_r": p.get("sell_target_r") or 0})
            if u.path == "/api/marktampel":
                p = portfolio.update_profile(conn, b["profil"], market_light=1 if b.get("on") else 0)
                with STATE.lock:   # Signale neu bewerten, sobald der nächste Scan läuft (alle Horizonte)
                    STATE.scans.pop(b["profil"], None)
                    for key in [k for k in STATE.hscans if k[0] == b["profil"]]:
                        STATE.hscans.pop(key, None)
                return self._json({"ok": True, "market_light": bool(p.get("market_light"))})
            if u.path == "/api/profile":
                p = portfolio.create_profile(conn, b["name"], portfolio.parse_amount(b.get("capital"), "Startkapital"), b.get("broker", "tr"),
                                             b.get("tariff", "bestpreis"), risk=str(b.get("risk", "auto")),
                                             church_tax=tax.person_settings(conn)["church_tax"])
                return self._json(p)
            if u.path == "/api/profile/settings":   # Profilwerte, die sonst „find-stocks profil aendern“ setzt
                name = portfolio.get_profile(conn, b["profil"])["name"]
                changes = {k: b.get(k) for k in ("risk", "allow_short", "horizon", "max_risk_class")}
                if b.get("broker") is not None or b.get("tariff") is not None:
                    old_p = portfolio.get_profile(conn, name)
                    changes["broker"] = b.get("broker") or old_p["broker"]
                    changes["tariff"] = b.get("tariff") or old_p["tariff"]
                    fees.model(changes["broker"], changes["tariff"])   # vor dem Speichern prüfen
                for k, v in changes.items():   # erst alles prüfen, dann speichern: nichts halb übernehmen
                    if v is not None:
                        portfolio.check_field(k, v)
                if b.get("church_tax") is not None:
                    portfolio.check_field("church_tax", b["church_tax"])
                if b.get("capital") not in (None, ""):
                    portfolio.set_capital(conn, name, b["capital"])
                p = portfolio.update_profile(conn, name, **changes)
                if b.get("church_tax") is not None:   # gilt für die Person, also alle Depots (wie Depot › Steuer)
                    tax.set_person_settings(conn, church_tax=b["church_tax"])
                    p = portfolio.get_profile(conn, name)
                with STATE.lock:   # Signale und Positionsgrößen mit den neuen Werten neu rechnen
                    STATE.scans.pop(name, None)
                    for key in [k for k in STATE.hscans if k[0] == name]:
                        STATE.hscans.pop(key, None)
                return self._json(clean(p))
            if u.path == "/api/profile/delete":   # nur mit dem Namen als Bestätigung
                name = b["profil"]
                if (b.get("confirm") or "").strip() != name:
                    raise ValueError("Zum Löschen den Profilnamen genau eintippen.")
                res = portfolio.delete_profile(conn, name)
                with STATE.lock:
                    STATE.scans.pop(name, None)
                    for key in [k for k in STATE.hscans if k[0] == name]:
                        STATE.hscans.pop(key, None)
                return self._json(res)
            if u.path == "/api/push":
                return self._json(push.update(conn, b))
            if u.path == "/api/push/subscribe":   # Web-Push: dieses Gerät anmelden
                from .. import webpush
                webpush.subscribe(conn, b.get("subscription") or {}, self.headers.get("User-Agent"))
                return self._json({"ok": True, **push.settings(conn)})
            if u.path == "/api/push/unsubscribe":
                from .. import webpush
                webpush.unsubscribe(conn, str(b.get("endpoint", "")))
                return self._json({"ok": True, **push.settings(conn)})
            if u.path == "/api/push/test":
                ok = push.send(conn, "find-stocks: Test", "Push-Alarme kommen an. Ab jetzt kommt hier nur, was "
                               "etwas zu tun verlangt: Stops, Ziele, Ampel, Kaufsignale mit Platz, Sparplan, Umschichten.", "signal", force=True)
                st = push.settings(conn)
                if not ok:
                    return self._json({"error": "Nicht gesendet: " + (st["last_error"] or "kein Thema eingerichtet")}, 502)
                return self._json({"ok": True, **st})
            if u.path == "/api/run":
                if multi_mode():   # Server: den Tageslauf für alle Kunden macht der Worker, nicht ein Kunde
                    return self._json({"error": "Der Tageslauf läuft auf dem Server automatisch."}, 403)
                if not STATE.start_job("daily", "Kurse laden"):
                    return self._json({"error": "Eine Aktualisierung läuft bereits"}, 409)
                threading.Thread(target=daily_job, kwargs={"news": bool(b.get("news")), "reserved": True}, daemon=True).start()
                return self._json({"ok": True})
            if u.path == "/api/run/backtest":   # Standard-Backtest des Profils neu rechnen (sonst nur im Terminal)
                if multi_mode():   # Server: zu speicherhungrig für einen geteilten Prozess
                    return self._json({"error": "Der Backtest wird auf dem Server zentral gerechnet."}, 403)
                profile = portfolio.get_profile(conn, b["profil"])["name"]
                if not STATE.start_job("backtest", "Backtest vorbereiten"):
                    return self._json({"error": "Eine Aktualisierung läuft bereits"}, 409)
                threading.Thread(target=backtest_job, args=(profile,), daemon=True).start()
                return self._json({"ok": True})
            if u.path == "/api/run/pruefung":   # Ertragskennzahlen der Long-Signale von Yahoo laden
                if multi_mode():   # Server: eine Yahoo-Adresse für alle, das lädt nur der Tageslauf des Workers
                    return self._json({"error": "Die Kennzahlen lädt der Tageslauf auf dem Server."}, 403)
                from . import pruefung
                with STATE.lock:
                    scan = STATE.scans.get(portfolio.get_profile(conn, b["profil"])["name"])
                tickers = pruefung.tickers(scan)
                if not tickers:
                    return self._json({"error": "Keine Kaufsignale im letzten Scan."}, 400)
                if not STATE.start_job("pruefung", f"Kennzahlen von Yahoo laden ({len(tickers)} Aktien)"):
                    return self._json({"error": "Eine Aktualisierung läuft bereits"}, 409)
                threading.Thread(target=pruefung.lade_job, args=(tickers, _conn, STATE), daemon=True).start()
                return self._json({"ok": True})
            if u.path == "/api/run/prices":
                profile = portfolio.get_profile(conn, b["profil"])["name"]
                tickers = profile_price_tickers(conn, profile)
                if not tickers:
                    return self._json({"error": "Das Profil hat noch kein Depot, keine Sparpläne und keine Watchlist."}, 400)
                if not STATE.start_job("prices", f"Depot- und Watchlist-Kurse laden ({len(tickers)} Reihen)"):
                    return self._json({"error": "Eine Aktualisierung läuft bereits"}, 409)
                threading.Thread(target=refresh_profile_prices, args=(tickers,), daemon=True).start()
                return self._json({"ok": True})
            if u.path in ("/api/run/view-prices", "/api/run/live-prices"):
                profile = portfolio.get_profile(conn, b["profil"])["name"]
                scope = b.get("scope")
                if scope not in ("depot", "watch"):
                    return self._json({"error": "Unbekannte Ansicht"}, 400)
                if u.path == "/api/run/live-prices":
                    return self._json(live_price_payload(conn, profile, scope))
                tickers = STATE.start_view_prices(profile_price_tickers(conn, profile, scope))
                if not tickers:
                    return self._json({"updated": 0})
                return self._json(refresh_profile_prices(tickers, automatic=True))
            if u.path == "/api/watch/add":
                return self._json(extras.watch_add(conn, b["profil"], b["ticker"], b.get("above"), b.get("below"), b.get("note")))
            if u.path == "/api/plan/add":
                return self._json(stock.plan_add(conn, b["profil"], b))
            if u.path == "/api/kernplan/save":
                from . import kernplan
                return self._json(kernplan.save_settings(conn, b["profil"], b))
            if u.path == "/api/dividends/kalender":   # Abo-Adresse anlegen oder erneuern
                token = dividends.ical_token(conn, b["profil"], renew=bool(b.get("neu")))
                return self._json({"path": f"/kalender/{token}.ics"})
            if u.path in ("/api/vermoegen/posten", "/api/vermoegen/stand", "/api/vermoegen/loeschen"):
                from .. import vermoegen
                if u.path.endswith("posten"):
                    return self._json(vermoegen.add_posten(conn, b["profil"], b.get("name"), b.get("art"),
                                                           b.get("betrag"), b.get("datum") or None))
                if u.path.endswith("stand"):
                    return self._json(vermoegen.set_stand(conn, b["profil"], b.get("id"), b.get("betrag"),
                                                          b.get("datum") or None))
                return self._json(vermoegen.remove_posten(conn, b["profil"], b.get("id")))
            if u.path == "/api/cashflow":   # Ein- oder Auszahlung im Profil buchen
                from .. import rendite
                return self._json(rendite.book_cash_flow(conn, b["profil"], b.get("amount"), b.get("date") or None))
            if u.path == "/api/kernplan/einzahlung":
                from . import kernplan
                return self._json(clean(kernplan.deposit_preview(conn, b["profil"], b)))
            if u.path == "/api/plan/remove":
                return self._json(stock.plan_remove(conn, b["profil"], int(b["id"])))
            if u.path == "/api/watch/remove":
                return self._json(extras.watch_remove(conn, b["profil"], b["ticker"]))
            if u.path == "/api/earnings/refresh":
                with STATE.lock:
                    scan = STATE.scans.get(b["profil"])
                own = [p["ticker"] for p in portfolio.open_positions(conn, b["profil"])]
                watch = [r["ticker"] for r in conn.execute("SELECT ticker FROM watchlist WHERE profile=?", (b["profil"],))]
                extras.refresh_earnings(conn, own + watch + [c["ticker"] for c in (scan or {}).get("cands", [])])
                dividends.refresh(conn, dividends.held_tickers(conn, b["profil"]), max_age_days=0)
                return self._json({"ok": True})
            if u.path == "/api/alerts/seen":   # nur die Hinweise des offenen Profils (und allgemeine)
                if b.get("id") is not None:   # nur dieser eine Hinweis
                    conn.execute("UPDATE alerts SET seen=1 WHERE id=? AND (profile IS NULL OR profile=?)", (int(b["id"]), b.get("profil")))
                elif b.get("profil"):
                    conn.execute("UPDATE alerts SET seen=1 WHERE profile IS NULL OR profile=?", (b["profil"],))
                else:
                    conn.execute("UPDATE alerts SET seen=1")
                conn.commit()
                return self._json({"ok": True})
            return self._json({"error": "unbekannt"}, 404)
        except BodyTooLarge:
            self.close_connection = True   # Rest der Anfrage nicht lesen
            return self._json({"error": f"Anfrage zu groß (höchstens {MAX_BODY_BYTES // (1024 * 1024)} MB)."}, 413)
        except (portfolio.ProfileError, ValueError, KeyError) as exc:
            return self._json({"error": str(exc)}, 400)
        except Exception as exc:  # noqa: BLE001
            return self._json(_internal_error(exc), 500)
        finally:
            conn.close()


def _warm_views(profile: str, conn=None) -> None:
    """Suche, Screener und Journal eines Profils vorrechnen und zwischenspeichern."""
    own = conn is None
    conn = conn or _conn()
    try:
        for path in ("/api/search", "/api/screener", "/api/journal"):
            _memo_body(conn, path, {"profil": profile}, profile)
    except Exception:  # noqa: BLE001  (nur Vorwärmen)
        traceback.print_exc()
    finally:
        if own:
            conn.close()


def warm_up() -> None:
    """Nach dem Start im Hintergrund vorrechnen, was Depot und Risiko brauchen (sonst dauert der erste
    Aufruf rund 10 Sekunden). Ändert nichts an den Daten. Server (mehrere Kunden): nicht hier, ohne Kunden
    sähe der Lauf keine (oder als Besitzer alle) Profile; der Zwischenspeicher füllt sich je Kunde beim Abruf."""
    if multi_mode():
        return
    conn = _conn()
    try:
        extras.context(conn)
        for p in portfolio.list_profiles(conn):
            positions_payload(conn, p["name"])
        for p in portfolio.list_profiles(conn):          # danach Suche, Screener, Journal je Profil
            _warm_views(p["name"], conn)
    except Exception:  # noqa: BLE001  (nur Vorwärmen; Fehler zeigt dann der echte Aufruf)
        traceback.print_exc()
    finally:
        conn.close()


def serve(host: str = "127.0.0.1", port: int = 8765, auto: bool = True, log=print) -> None:
    # Python wechselt sonst nur alle 5 ms den Thread: Während die Marktauswertung rechnet, wartete die Übersicht bei
    # jeder ihrer rund 100 Datenbankabfragen darauf (Lasttest: 14 s, so 8 s)
    sys.setswitchinterval(0.0005)
    _conn().close()
    threading.Thread(target=warm_up, daemon=True).start()
    httpd = ThreadingHTTPServer((host, port), Handler)
    stop = threading.Event()
    if auto:
        threading.Thread(target=scheduler, args=(stop,), daemon=True).start()
        threading.Thread(target=news_loop, args=(stop,), daemon=True).start()
        threading.Thread(target=stop_watch, args=(stop,), daemon=True).start()
    log(f"find-stocks läuft auf http://{'localhost' if host == '127.0.0.1' else host}:{port}  (Strg+C beendet)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        httpd.server_close()
