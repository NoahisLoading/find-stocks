"""Scan: Kaufkandidaten (Long/Short) für ein Profil und Prüfung offener Positionen."""
from __future__ import annotations

import copy
import sqlite3
import threading
import time
import traceback
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import backtest, config, data, factors, fees, kundenstand, limits, macro, news, portfolio, regeln, rules, sectors, tr_universe, universe
from . import markets as markets_mod
from .exits import ExitCheck, atr_col, calibrate_k, check_position, initial_levels, trail_status, verpasster_stop
from .indicators import features
from .risk import class_allowed, risk_class, size_position
from .signals import SETUPS, Signal, detect_row, takeover_pattern
from . import speicher, sql

HISTORY_DAYS = 1600   # ~4,4 Jahre: 36 Monate Regression + 12 Monate Momentum


@dataclass
class Candidate:
    ticker: str
    name: str
    market: str
    currency: str
    side: str
    setup: str
    setup_text: str
    horizon: str
    instrument: str
    price: float            # in Handelswährung
    price_eur: float
    stop: float
    tp1: float | None
    tp2: float | None
    k: float
    k_samples: int
    atr_pct: float
    risk_class: str
    shares: float
    position_eur: float
    risk_eur: float
    sizing_ok: bool
    sizing_note: str
    costs_eur: float
    costs_pct: float
    gross_pct: float        # Chance bis Ziel (ohne Ziel: 2R) in %
    net_pct: float
    crv_net: float
    score: float
    reasons: list[str] = field(default_factory=list)
    earnings: str | None = None
    news: str = ""
    news_veto: bool = False
    stats: dict | None = None
    ko_barrier: float | None = None
    sector: str = ""
    country: str = ""
    evidence: str = ""
    comp_rank: float | None = None
    mom_rank: float | None = None
    factors: dict = field(default_factory=dict)
    sector_note: str = ""
    warnings: list[str] = field(default_factory=list)
    expected_note: str = ""
    entry_limit: float | None = None   # Limit-Kurs für die Order (Handelswährung)
    entry_max: float | None = None     # darüber (Short: darunter) nicht hinterherkaufen
    entry_note: str = ""
    tech: dict = field(default_factory=dict)
    fx: float = 1.0                    # EUR je Einheit Handelswährung (Euro-Dollar vom selben Tag)
    bar_date: str = ""                 # Datum des Kursbalkens, auf dem das Signal beruht
    market_evidence: str = ""          # Belastbarkeit der Regel in diesem Markt (Runde 9, 34): belastbar/schwach/...
    market_auswahl: str = ""           # Etikett für Reihenfolge und Papier-Profil (markets.auswahl), sonst wie oben
    market_hint: str = ""              # Warnhinweis zum Markt, der das Papier-Profil nicht sperrt (autopilot.eligible)
    # Bullenfilter (nur Anzeige/Filter in der App, Standard aus; Runde 11 B1/B2: im Test schlechter als ohne Filter)
    land_trend: bool | None = None     # Index des Markts über seiner 200-Tage-Linie, None = unbekannt
    sektor_trend: bool | None = None   # Sektorindex des Markts über seiner 200-Tage-Linie, None = unbekannt


def _has_evidence(c: Candidate) -> bool:
    """Signale ohne „nicht belegt“ auf Regel- oder Marktebene haben Vorrang (Markt: Stand von markets.auswahl)."""
    return c.evidence != "nicht belegt" and (c.market_auswahl or c.market_evidence) != "nicht belegt"


def _bench(conn: sqlite3.Connection, market: str) -> pd.DataFrame:
    return data.load_prices(conn, markets_mod.benchmark(market))


def _load(conn: sqlite3.Connection, ticker: str) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    start = (date.today() - timedelta(days=HISTORY_DAYS)).isoformat()
    df = data.load_prices(conn, ticker, start)
    if len(df) < config.settings()["min_history_days"]:
        return None
    return df, features(df)


def market_states(conn: sqlite3.Connection, markets: list[str]) -> dict[str, factors.MarketState]:
    s = config.settings()
    return {m: factors.market_state(_bench(conn, m), s["regime_ma"]) for m in markets}


def regimes(conn: sqlite3.Connection, markets: list[str]) -> dict[str, tuple[bool, str]]:
    return {m: (st.bull, st.text) for m, st in market_states(conn, markets).items()}


@dataclass
class Context:
    """Alles, was für Scan und Positionsprüfung über den Querschnitt berechnet wird."""
    loaded: dict[str, tuple[dict, pd.DataFrame, pd.DataFrame]]
    panel: factors.Panel
    states: dict[str, factors.MarketState]
    macro: macro.MacroState
    fundamentals: dict[str, dict]
    rate_betas: dict[str, float]
    benches: dict[str, pd.DataFrame] = field(default_factory=dict)

    def data_issue(self, market: str, df: pd.DataFrame) -> str | None:
        """Datenprüfung gegen den Handelskalender des Index (siehe data.quality_issue)."""
        bench = self.benches.get(market)
        return data.quality_issue(df, bench.index if bench is not None and not bench.empty else None)


def data_age_warning(benches: dict[str, pd.DataFrame], today: date | None = None) -> str | None:
    """Warnung, wenn die Index-Kurse selbst alt sind (Tageslauf/Update lief nicht)."""
    today = today or date.today()
    old = []
    for m, b in benches.items():
        if b is None or b.empty:
            old.append(f"{m.upper()}: keine Indexkurse")
            continue
        last = b.index[-1].date()
        if data.quote_is_stale(last, today):
            old.append(f"{m.upper()}: letzter Kurs {last:%d.%m.%Y}")
    if not old:
        return None
    detail = ", ".join(old) if len(old) <= 3 else f"{len(old)} von {len(benches)} Märkten"
    return "Kursdaten nicht aktuell (" + detail + "). Der Tageslauf holt sie nach, oder oben auf Aktualisieren tippen (Kommandozeile: find-stocks daten update)."


_CTX_CACHE: dict = {}            # Schlüssel -> (Zeit, Context); wenige Einträge, je einige 100 MB
_CTX_LOCK = threading.Lock()
_CTX_BUILDING: dict = {}         # Schlüssel -> Event, solange ein Thread den Kontext baut
_CTX_TTL = 1800                  # Sicherheitsnetz, falls sich Daten ändern, ohne dass der Stempel es merkt
# Ein Kontext je Profil (eigene Märkte und Extra-Werte) plus der volle für Scan und Risiko. Mit nur 4 Plätzen warfen
# sich 16 Profile gegenseitig hinaus, auch den vollen (Neubau rund 30 s, 23.12.2026). Die Kursreihen teilen sich alle
# (_LOAD_CACHE). Darüber hinaus belegt ein kleiner Kontext rund 50 MB, einer über alle Märkte rund 240 MB: Bei vielen
# Profilen mit eigenen Extra-Werten waren das mehrere GB (Absturz am 26.12.2026). Deshalb zusätzlich eine Obergrenze.
_CTX_MAX = 24
_CTX_BYTES = 1_000_000_000       # Ranglisten aller Kontexte zusammen
_CTX_BASIS: set = set()          # Schlüssel ohne Extra-Werte (Scan, Risiko): werden zuletzt verdrängt
_CTX_USED: dict = {}             # Schlüssel -> letzter Zugriff; verdrängt wird, was am längsten nicht gebraucht wurde
_LOAD_CACHE: dict = {}           # Ticker -> (Stempel, Kurse und Indikatoren); geteilt von allen Kontexten
_LOAD_SEEN: dict = {}            # Datenbank -> (Kursstand data.prices_version, Tag), bis zu dem _LOAD_CACHE abgeglichen ist


def invalidate_context() -> None:
    """Zwischengespeicherten Kontext verwerfen (nach dem Tageslauf)."""
    with _CTX_LOCK:
        _CTX_CACHE.clear()
        _CTX_USED.clear()
        _CTX_BASIS.clear()
        _LOAD_CACHE.clear()
        _LOAD_SEEN.clear()


def last_context(conn: sqlite3.Connection, markets: list[str]) -> Context | None:
    """Zuletzt berechneten Querschnitt verwenden, ohne beim Öffnen einer Liste neu zu ranken."""
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    market_key = tuple(sorted(markets))
    with _CTX_LOCK:
        recent = [item for key, item in _CTX_CACHE.items() if key[0] == market_key and key[1][0] == path]
        return max(recent, key=lambda item: item[0])[1] if recent else None


def _data_stamp(conn: sqlite3.Connection, secs: list[dict]) -> tuple:
    """Billiger Fingerabdruck der Daten, auf denen der Kontext beruht: Stand der Kurse und Fundamentaldaten
    (sql.data_versions zählt bei jedem neuen oder korrigierten Wert hoch)."""
    px = data.prices_version(conn)
    try:
        fu = (sql.version(conn, "fundamentals"),
              *conn.execute("SELECT COUNT(*), MAX(updated) FROM fundamentals").fetchone())
    except sqlite3.OperationalError:
        fu = None
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    return path, px, fu, hash(repr(secs)), date.today().isoformat()


def build_context(conn: sqlite3.Connection, markets: list[str], extra: list[str] | None = None) -> Context:
    """Querschnitt über das Universum. Der Aufbau dauert mehrere Sekunden (rund 500 Kursreihen plus Indikatoren),
    deshalb wird er zwischengespeichert, solange sich die Kursdaten nicht ändern."""
    secs = universe.load(conn, markets)
    known = {x["ticker"] for x in secs}
    n_basis = len(secs)
    for t in extra or []:
        if t not in known:
            secs.append(universe.ensure_security(conn, t))
            known.add(t)
    key = (tuple(sorted(markets)), _data_stamp(conn, secs))
    with _CTX_LOCK:
        if len(secs) == n_basis:
            _CTX_BASIS.add(key)
        hit = _CTX_CACHE.get(key)
        # Abgelaufen bei gleichem Kursstand: sofort mit dem alten antworten, das Sicherheitsnetz baut im Hintergrund
        if hit and (time.time() - hit[0] < _CTX_TTL or key in _CTX_BUILDING or _refresh_later(conn, markets, secs, key)):
            _CTX_USED[key] = time.time()
            return hit[1]
        # Nur ein Thread baut je Kursstand; die anderen warten auf dessen Ergebnis. Ohne das bauten auf dem
        # Server viele gleichzeitige Anfragen denselben Kontext parallel (je Sekunden CPU, Lasttest Phase I).
        building = _CTX_BUILDING.get(key)
        mine = building is None
        if mine:
            building = _CTX_BUILDING[key] = threading.Event()
    if not mine:
        building.wait(300)
        with _CTX_LOCK:
            hit = _CTX_CACHE.get(key)
        if hit:
            return hit[1]
        return build_context(conn, markets, extra)   # der andere Bau ist gescheitert: selbst versuchen
    try:
        return _build_and_store(conn, markets, secs, key)
    finally:
        with _CTX_LOCK:
            _CTX_BUILDING.pop(key, None)
        building.set()


def _refresh_later(conn, markets, secs, key) -> bool:
    """Abgelaufenen Kontext mit unverändertem Kursstand im Hintergrund neu bauen (Aufruf unter _CTX_LOCK).
    Früher wartete alle 30 Minuten eine Anfrage auf den ganzen Neubau. Nur für die SQLite-Datei (True = läuft);
    auf dem Server (Postgres) hängt die Verbindung am Kunden, dort baut wie bisher die Anfrage selbst."""
    path = conn.execute("PRAGMA database_list").fetchone()[2] if isinstance(conn, sqlite3.Connection) else None
    if not path:
        return False
    done = _CTX_BUILDING[key] = threading.Event()

    def run():
        c = None
        try:
            from . import db
            c = db.connect(Path(path))
            _build_and_store(c, markets, secs, key)
        except Exception:  # noqa: BLE001  (alter Kontext bleibt gültig, nächster Aufruf versucht es erneut)
            traceback.print_exc()
        finally:
            if c is not None:
                c.close()
            with _CTX_LOCK:
                _CTX_BUILDING.pop(key, None)
            done.set()

    threading.Thread(target=run, daemon=True).start()
    return True


def _build_and_store(conn, markets, secs, key) -> Context:
    with _CTX_LOCK:
        # Kontexte und Kursreihen auf älterem Kursstand loslassen, bevor der neue gebaut wird: Mit 15 Märkten
        # (rund 3.200 Aktien) belegt ein Kontext gut 2 GB; alte Stände im Speicher ließen den Container im
        # Tageslauf am Speicherlimit abstürzen (8. 12. 2026)
        cur = (key[1][0], key[1][1], key[1][4])
        for k in [k for k in _CTX_CACHE if (k[1][0], k[1][1], k[1][4]) != cur]:
            _CTX_CACHE.pop(k, None)
            _CTX_USED.pop(k, None)
        _CTX_BASIS.intersection_update({*_CTX_CACHE, *_CTX_BUILDING, key})
        _sync_load_cache(conn, key[1])
    speicher.freigeben()
    ctx = _build_context(conn, markets, secs, key[1])
    with _CTX_LOCK:
        _CTX_CACHE[key] = (time.time(), ctx)
        _CTX_USED[key] = time.time()
        _verdraengen(key)
    return ctx


def _panel_bytes(ctx: Context) -> int:
    """Speicher der Ranglisten eines Kontexts. Die Kursreihen zählen nicht mit, sie teilen sich alle Kontexte."""
    total = 0
    panel = getattr(ctx, "panel", None)
    for v in vars(panel).values() if panel is not None else ():
        for df in v.values() if isinstance(v, dict) else (v,):
            if isinstance(df, pd.DataFrame):
                total += int(df.memory_usage(index=False).sum())
    return total


def _verdraengen(neu) -> None:
    """Überzählige Kontexte loslassen, den gerade gebauten nie (Aufruf unter _CTX_LOCK)."""
    size = {k: _panel_bytes(v[1]) for k, v in _CTX_CACHE.items()}
    while len(_CTX_CACHE) > 1 and (len(_CTX_CACHE) > _CTX_MAX or sum(size.values()) > _CTX_BYTES):
        old = min((k for k in _CTX_CACHE if k != neu), key=lambda k: (k in _CTX_BASIS, _CTX_USED.get(k, 0)))
        _CTX_CACHE.pop(old)
        _CTX_USED.pop(old, None)
        size.pop(old)


def _sync_load_cache(conn: sqlite3.Connection, stamp: tuple) -> None:
    """Nur die Aktien aus _LOAD_CACHE werfen, deren Kurse sich seit dem letzten Abgleich geändert haben.

    data_versions merkt sich je Aktie den Stand ihrer letzten Kursänderung (auch Löschen). Alles oberhalb des zuletzt
    gesehenen Stands ist also neu oder korrigiert. Früher verwarf jeder neue Kurs (etwa das Nachladen von fünf Depotwerten) den Cache
    aller rund 3.200 Aktien, und der Neuaufbau belegte die App minutenlang (8. 12. 2026). Neuer Tag, andere
    Datenbank oder kleinerer Stand: alles verwerfen. Aufruf unter _CTX_LOCK."""
    path, px, day = stamp[0], stamp[1], stamp[4]
    seen = _LOAD_SEEN.get(path)
    if seen is None or seen[1] != day or px is None or seen[0] is None or px < seen[0]:
        for t in [t for t, v in _LOAD_CACHE.items() if v[0][0] == path or v[0][1] != day]:
            _LOAD_CACHE.pop(t, None)
    elif px > seen[0]:
        for t in sql.changed_since(conn, seen[0], "prices:"):
            _LOAD_CACHE.pop(t, None)
    _LOAD_SEEN[path] = (px, day)


def _load_cached(conn: sqlite3.Connection, ticker: str, stamp: tuple):
    """Kurse plus Indikatoren je Aktie: der teuerste Teil des Kontexts. Einmal gerechnet, nutzen ihn Scan,
    Risiko und die Positionsprüfung aller Profile, bis neue Kurse für genau diese Aktie kommen (_sync_load_cache)."""
    st = (stamp[0], stamp[4])                     # Datenbank, Tag
    with _CTX_LOCK:
        hit = _LOAD_CACHE.get(ticker)
    if hit and hit[0] == st:
        return hit[1]
    got = _load(conn, ticker)
    with _CTX_LOCK:
        _LOAD_CACHE[ticker] = (st, got)
    return got


def _build_context(conn: sqlite3.Connection, markets: list[str], secs: list[dict], stamp: tuple) -> Context:
    loaded = {}
    for sec in secs:
        got = _load_cached(conn, sec["ticker"], stamp)
        if got:
            loaded[sec["ticker"]] = (sec, got[0], got[1])
    funda = sectors.load(conn)
    sector_map = {tk: sectors.normalize((funda.get(tk) or {}).get("sector") or sec.get("sector"))
                  for tk, (sec, _df, _f) in loaded.items()}
    market_map = {tk: sec["market"] for tk, (sec, _df, _f) in loaded.items()}
    all_markets = sorted(set(market_map.values()) | set(markets))
    benches = {m: _bench(conn, m) for m in all_markets}
    panel = factors.build({tk: f for tk, (_s, _d, f) in loaded.items()}, market_map, sector_map, benches, funda)
    tnx = data.load_prices(conn, macro.TICKERS["us10y"])
    betas = macro.sector_rate_betas(panel.sector_index, tnx["Close"]) if not tnx.empty else {}
    mstate = macro.state(conn)
    mstate.sector_rate_beta = betas
    states = {m: factors.market_state(benches[m], config.settings()["regime_ma"]) for m in all_markets}
    min_b = config.settings().get("macro", {}).get("min_breadth", 0.40)
    for m, st in states.items():
        flags = [bool(f.iloc[-1]["close"] > f.iloc[-1]["ma200"]) for tk, (sec, _d, f) in loaded.items()
                 if sec["market"] == m and np.isfinite(f.iloc[-1]["ma200"])]
        if len(flags) >= 20:
            st.add_breadth(sum(flags) / len(flags), min_b)
    return Context(loaded, panel, states, mstate, funda, betas, benches)


def scan(conn: sqlite3.Connection, profile_name: str, markets: list[str] | None = None, side: str = "beide",
         horizon: str | None = None, max_risk: str | None = None, top: int = 15, with_news: bool = False,
         use_llm: bool = False, check_insider: bool = False, allow_short_in_bull: bool = False,
         tickers: list[str] | None = None, show_all: bool = False, log=print,
         include_negative: bool = False) -> tuple[list[Candidate], dict]:
    """Findet Kandidaten. Gibt (Kandidaten, Infos) zurück.

    include_negative: Setups, die im Backtest für diesen Horizont nach Kosten verlieren, nicht ausblenden,
    sondern mit deutlicher Warnung zeigen (Horizont-Wähler in der App).
    """
    s = config.settings()
    prof = portfolio.get_profile(conn, profile_name)
    fm = fees.model(prof["broker"], prof["tariff"])
    markets = markets or markets_mod.signal_keys()
    horizon = horizon or (None if prof["horizon"] == "auto" else prof["horizon"])
    max_risk = max_risk or prof["max_risk_class"]
    want_long = side in ("long", "beide")
    want_short = side in ("short", "beide") and bool(prof["allow_short"])
    stats_map = backtest.load_stats(conn, f"{prof['broker']}:{prof['tariff']}")
    ev_table = markets_mod.evidence_table()
    ctx = build_context(conn, markets, tickers)
    info: dict = {"regime": {m: (st.bull, st.text) for m, st in ctx.states.items() if m in markets},
                  "states": ctx.states, "macro": ctx.macro, "dropped_backtest": 0, "dropped_backtest_short": 0,
                  "dropped_risk": 0,
                  "dropped_size": 0, "dropped_takeover": 0, "dropped_earnings": 0, "scanned": 0,
                  "backtest_available": bool(stats_map), "sector_table": ctx.panel.sector_table,
                  "rate_betas": ctx.rate_betas, "dropped_data": 0, "data_issues": {},
                  "data_warning": data_age_warning({m: ctx.benches.get(m) for m in markets})}

    tr_filter = tr_universe.active(prof["broker"])
    info["dropped_broker"] = 0
    if tickers:
        pool = {tk: v for tk, v in ctx.loaded.items() if tk in tickers}
    else:
        pool = {}
        for tk, (sec, df, f) in ctx.loaded.items():
            if sec["market"] not in markets:
                continue
            if tr_filter and tr_universe.tradable(tk) is not True:
                info["dropped_broker"] += 1   # bei Trade Republic nicht handelbar (oder nicht abgeglichen)
                continue
            last = f.iloc[-1]
            fx = data.fx_rate(conn, sec["currency"])
            if last["close"] < s["min_price"] or (last["turnover20"] or 0) * fx < s["min_avg_turnover_eur"]:
                continue
            issue = ctx.data_issue(sec["market"], df)
            if issue:
                info["data_issues"][tk] = issue
                if not show_all:
                    info["dropped_data"] += 1
                    continue
            pool[tk] = (sec, df, f)
    info["scanned"] = len(pool)

    held_pos = portfolio.open_positions(conn, profile_name)
    held = {p["ticker"] for p in held_pos}
    dsplit = depot_split(conn, prof, held_pos, fm)
    trade_equity = dsplit.trading_equity(prof["cash"])
    info["depot"] = {"core_eur": round(dsplit.core_eur, 2), "dust_eur": round(dsplit.dust_eur, 2),
                     "trading_equity": round(trade_equity, 2)}
    out: list[Candidate] = []
    for tk, (sec, df, f) in pool.items():
        st = ctx.states.get(sec["market"])
        bull = st.bull if st else True
        rk = ctx.panel.last(tk)
        fund = ctx.fundamentals.get(tk) or {}
        extra = {"rebound": bool(st and st.rebound), "dtc": fund.get("short_ratio") if sec["market"] == "us" else None}
        sigs = detect_row(tk, f.iloc[-1], f.iloc[-2], {"comp": rk["comp"], "mom": rk["mom"]}, bull,
                          allow_short_in_bull, extra)
        sigs = [x for x in sigs if not backtest.rsi_blocked(f.iloc[-1], x)]
        cluster = news.recent_insider_cluster(conn, tk)
        if cluster and f.iloc[-1]["close"] > f.iloc[-1]["ma200"]:
            sigs.append(Signal(tk, "insider_cluster", "long", "swing", 70.0, [cluster]))
        if not sigs:
            continue
        takeover = takeover_pattern(df)
        if takeover and not show_all:
            info["dropped_takeover"] += 1
            continue
        for sig in sigs:
            if (sig.side == "long" and not want_long) or (sig.side == "short" and not want_short):
                continue
            if sig.side == "short" and sec["market"] in markets_mod.MARKETS and markets_mod.get(sec["market"]).long_only:
                continue   # Turbo Puts gibt es praktisch nur auf US- und deutsche Werte, getestet ist nur Long
            hz = sig.horizon
            if horizon is None:
                hz = backtest.best_horizon(stats_map, sig.setup) or sig.horizon
            elif horizon != sig.horizon:
                usable = backtest.setup_usable(stats_map, sig.setup, horizon)
                if not usable and not (include_negative and usable is False):
                    continue
                hz = horizon
            usable = backtest.setup_usable(stats_map, sig.setup, hz)
            if usable is False and not show_all and not include_negative:
                info["dropped_backtest"] += 1
                if sig.side == "short":
                    info["dropped_backtest_short"] += 1   # für den Hinweis im leeren Short-Filter der App
                continue
            cand = build_candidate(conn, prof, fm, sec, df, f, sig, hz, stats_map.get((sig.setup, hz)), ctx, held_pos,
                                   trade_equity=trade_equity)
            if usable is False:
                st = stats_map.get((sig.setup, hz)) or {}
                cand.warnings.insert(0, f"Backtest negativ: dieses Setup verlor im Horizont {hz} im Schnitt "
                                        f"{st.get('avg_net_pct', 0):+.1f} % je Trade nach Kosten ({st.get('trades', 0)} Trades). "
                                        "Erwartung ist ein Verlust.")
            cand.market_evidence = markets_mod.evidence(sig.setup, sec["market"], ev_table)
            cand.market_auswahl = markets_mod.auswahl(sig.setup, sec["market"], ev_table)
            if cand.market_evidence == "nicht belegt":
                hint = f"{markets_mod.label(sec['market'])}: " + markets_mod.EVIDENCE_TEXT["nicht belegt"]
                cand.warnings.insert(0, hint)
                cand.market_hint = hint if cand.market_auswahl != "nicht belegt" else ""
            elif cand.market_evidence == "ungetestet" and sec["market"] not in markets_mod.ORIGINAL:
                cand.warnings.append(f"{markets_mod.label(sec['market'])}: " + markets_mod.EVIDENCE_TEXT["ungetestet"])
            if sec["market"] in markets_mod.MARKET_NOTE:
                cand.warnings.append(markets_mod.MARKET_NOTE[sec["market"]])
            if not class_allowed(cand.risk_class, max_risk):
                info["dropped_risk"] += 1
                continue
            if takeover:
                cand.warnings.append(takeover)
                cand.sizing_ok = False
                cand.sizing_note = "Übernahme-Muster"
            issue = info["data_issues"].get(tk) or (ctx.data_issue(sec["market"], df) if tickers else None)
            if issue:
                cand.warnings.append(f"Datenproblem: {issue}. Signal, Stop und Größe nicht verlässlich.")
                cand.sizing_ok = False
                cand.sizing_note = "Datenproblem"
            if prof.get("market_light") and sig.side == "long" and not bull:
                cand.warnings.insert(0, "Index-Ampel rot: Der Index liegt unter seiner 200-Tage-Linie, keine neuen Käufe "
                                        "(Einstellungen › Kauf- und Verkaufsregeln).")
                cand.sizing_ok = False
                cand.sizing_note = MARKET_LIGHT_NOTE
                info["dropped_market_light"] = info.get("dropped_market_light", 0) + 1
            if tk in held:
                cand.reasons.append("bereits im Depot")
            out.append(cand)

    # Pro Aktie und Richtung nur das beste Setup (belegte Regeln/Märkte vor „nicht belegt“), sortiert nach Score
    best: dict[tuple[str, str], Candidate] = {}
    for c in out:
        key = (c.ticker, c.side)
        if key not in best or (_has_evidence(c), c.score) > (_has_evidence(best[key]), best[key].score):
            best[key] = c
    ranked = sorted(best.values(), key=lambda c: (c.sizing_ok, _has_evidence(c), c.score), reverse=True)

    if check_insider:
        for c in [c for c in ranked if c.market == "us"][: top * 2]:
            try:
                news.insider_cluster(conn, c.ticker)
            except Exception as exc:  # noqa: BLE001
                log(f"[yellow]Insider-Prüfung übersprungen: {exc}[/yellow]")
                break
    if with_news:
        for c in ranked[: top * 2]:
            items = news.fetch_news(conn, c.ticker, use_llm=use_llm)
            c.news_veto, c.news = news.assess(items, c.side)
            if news.fetch_earnings_date(conn, c.ticker):
                c.earnings = news.earnings_within(conn, c.ticker, config.horizon(c.horizon)["max_days"])
        ranked = [c for c in ranked if not c.news_veto or show_all]
    # Kurz-Horizont: kein Einstieg kurz vor Quartalszahlen
    kept = []
    for c in ranked:
        soon = news.earnings_within(conn, c.ticker, 7)
        if c.horizon == "kurz" and soon and not show_all:
            info["dropped_earnings"] += 1
            continue
        kept.append(c)
    ranked = kept

    # Dynamische Klumpenlimits (Positionen, Sektor, Land, Korrelation, Gesamtrisiko)
    # Limits gelten für das Trading-Depot: Kern-ETFs und Restposten zählen nicht als Positionen
    trade_pos = dsplit.trading
    equity = trade_equity
    typ_stop = limits.typical_stop_pct([(c.price, c.stop) for c in ranked]
                                       + [(p["entry_price"], p["stop"]) for p in trade_pos])
    lctx = limits.context(prof, equity, {m: ctx.states[m] for m in ctx.states}, ctx.macro, ctx.panel.sector_table,
                          ctx.rate_betas, fm=fm, typ_stop_pct=typ_stop)
    returns = {tk: v[1]["Close"].pct_change() for tk, v in ctx.loaded.items()
               if tk in {c.ticker for c in ranked} | held}
    fxmap = {p["ticker"]: data.fx_rate(conn, p["currency"]) for p in held_pos}
    for c in ranked:   # Kern/Restposten zählen nicht für Limits, aber kein Zweitkauf derselben Aktie
        if c.ticker in held and c.ticker not in {p["ticker"] for p in trade_pos} and c.sizing_ok:
            c.sizing_ok, c.sizing_note = False, "bereits im Depot"
    market_of = {tk: v[0]["market"] for tk, v in ctx.loaded.items()}
    held_risk = limits.open_risk_eur(trade_pos, fxmap)
    rang = lambda c: (c.sizing_ok, _has_evidence(c), c.score)  # noqa: E731
    # Der laufende Vorwärtstest zählt weiter, als gäbe es die Regel für kleine Depots nicht: Sie macht mehr Signale
    # kaufbar, die dann mit 200 € statt der Standardgröße und damit höheren Kosten ins Journal kämen.
    lctx_journal = limits.context(prof, equity, {m: ctx.states[m] for m in ctx.states}, ctx.macro,
                                  ctx.panel.sector_table, ctx.rate_betas, fm=fm, typ_stop_pct=typ_stop, small_rule=False)
    fuer_journal = [copy.copy(c) for c in ranked]
    limits.apply(fuer_journal, trade_pos, lctx_journal, returns, ctx.panel.sector_of, market_of, held_risk)
    limits.apply(ranked, trade_pos, lctx, returns, ctx.panel.sector_of, market_of, held_risk)
    info["limits"] = lctx
    ranked = sorted(ranked, key=rang, reverse=True)
    if not show_all:
        info["dropped_size"] = sum(1 for c in ranked if not c.sizing_ok)
    ranked = ranked[:top]
    if not include_negative:   # Vorwärtstest nur für den normalen Scan, sonst doppelte Einträge je Horizont
        journal(conn, sorted(fuer_journal, key=rang, reverse=True)[:top], f"{prof['broker']}:{prof['tariff']}")
    return ranked, info


def _values(conn: sqlite3.Connection, positions: list[dict]) -> dict[int, float]:
    """Aktueller Wert jeder Position in EUR (Short: Einsatz + Gewinn)."""
    out = {}
    for p in positions:
        px = data.last_close(conn, p["ticker"]) or p["entry_price"]
        fx = data.fx_rate(conn, p["currency"])
        if p["side"] == "long":
            out[p["id"]] = p["shares"] * px * fx
        else:
            out[p["id"]] = p["shares"] * (2 * p["entry_price"] * p["fx_entry"] - px * fx)
    return out


def _equity(conn: sqlite3.Connection, prof: dict, positions: list[dict]) -> float:
    return prof["cash"] + sum(_values(conn, positions).values())


def depot_split(conn: sqlite3.Connection, prof: dict, positions: list[dict], fm: fees.FeeModel | None = None) -> rules.Split:
    """Teilt das Depot in Kern, Restposten und Trading-Positionen (rules.py)."""
    fm = fm or fees.model(prof["broker"], prof["tariff"])
    names = {p["ticker"]: universe.ensure_security(conn, p["ticker"]).get("name") for p in positions}
    return rules.split(positions, _values(conn, positions), names, fm)


def kelly_cap_pct(stat: dict | None) -> float | None:
    """Obergrenze Risiko je Trade = Bruchteil × Kelly. Kelly f = p − (1 − p)/b mit b = Ø Gewinn / Ø Verlust."""
    if not stat or (stat.get("trades") or 0) < 30 or not stat.get("avg_loss_pct") or not stat.get("avg_win_pct"):
        return None
    p = stat["win_rate"] / 100
    b = stat["avg_win_pct"] / stat["avg_loss_pct"]
    f = p - (1 - p) / b
    if f <= 0:
        return None
    return round(f * config.settings().get("kelly_fraction", 0.25) * 100, 2)


def build_candidate(conn: sqlite3.Connection, prof: dict, fm: fees.FeeModel, sec: dict, df: pd.DataFrame,
                    f: pd.DataFrame, sig: Signal, hz: str, stat: dict | None, ctx: Context | None = None,
                    held_pos: list[dict] | None = None, trade_equity: float | None = None) -> Candidate:
    s = config.settings()
    hzc = config.horizon(hz)
    last = f.iloc[-1]
    price = float(last["close"])
    fx = data.fx_rate(conn, sec["currency"])
    atr = float(last[atr_col(hz)])
    k, k_n = calibrate_k(df, f, hz, sig.side)
    lv = initial_levels(price, atr, k, sig.side, hz)
    instrument = "knockout" if sig.side == "short" else "aktie"
    earnings = news.earnings_within(conn, sec["ticker"], hzc["max_days"])
    # Quartalszahlen sind nicht schlecht (im Mittel eher leicht positiv, Earnings-Announcement-Premium), aber sie
    # bringen Kurslücken über den Stop hinaus. Kleiner wird die Position nur, wenn die Zahlen bald kommen. Bei
    # 2–12 Monaten Haltedauer liegen fast immer Zahlen im Horizont; bis dahin hat der Trade Puffer oder ist raus.
    earnings_near = news.earnings_within(conn, sec["ticker"], int(s.get("earnings_half_days", 10))) if earnings else None
    gap = float(last["gap_p95"]) if np.isfinite(last["gap_p95"]) else 0.0
    turnover_eur = float(last["turnover20"]) * fx if np.isfinite(last["turnover20"]) else None
    cls = risk_class(float(last["atr_pct"]), gap, turnover_eur, bool(earnings_near), instrument)
    held_pos = held_pos if held_pos is not None else portfolio.open_positions(conn, prof["name"])
    equity = _equity(conn, prof, held_pos)
    # Positionsgröße aus dem Trading-Kapital: Kern-ETFs und Restposten sind kein Spielgeld für Einzelwerte
    if trade_equity is None:
        trade_equity = depot_split(conn, prof, held_pos, fm).trading_equity(prof["cash"])

    # Abschläge auf das Risiko je Trade
    mult, notes = 1.0, []
    vs = s.get("vol_spike", {})
    if np.isfinite(last.get("atr100", np.nan)) and last["atr100"] > 0 and last["atr14"] / last["atr100"] > vs.get("ratio", 1.5):
        mult *= vs.get("factor", 0.5)
        notes.append(f"Volatilität springt (ATR14/ATR100 {last['atr14'] / last['atr100']:.1f}): halbe Größe")
    dd = s.get("drawdown_cut", {})
    if equity < prof["capital"] * (1 - dd.get("threshold_pct", 10) / 100):
        mult *= dd.get("factor", 0.8)
        notes.append(f"Depot {equity / prof['capital'] - 1:.0%} im Minus: Positionen 20 % kleiner (Turtle-Regel)")
    if sig.setup == "momentum_down":
        mult *= 0.5
        notes.append("Short-Momentum: halbe Größe (Crash-Risiko des Short-Beins)")
    if earnings_near and hz != "kurz":
        mult *= 0.5
        notes.append(f"Quartalszahlen am {earnings_near} (bald): halbe Größe")
    elif earnings:
        notes.append(f"Quartalszahlen am {earnings} im Horizont: volle Größe, Kurslücke über den Stop möglich")
    kcap = kelly_cap_pct(stat)
    # Einstiegskurs: Limit = Signal-Schluss + max_gap_atr × ATR (getestete Grenze); Stop bleibt am Preis fest ->
    # Größe auf das Limit rechnen (ungünstigster ausgeführter Kurs)
    ent = s.get("entry", {})
    sign = 1 if sig.side == "long" else -1
    entry_limit = price + sign * float(ent.get("limit_atr", 0.25)) * atr
    entry_max = price + sign * float(ent.get("max_gap_atr", 0.5)) * atr
    de = lambda v: f"{v:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")  # noqa: E731
    gap_atr = float(ent.get("max_gap_atr", 0.5))
    word = "über" if sig.side == "long" else "unter"
    entry_note = (f"Regel wie im Backtest: {'Kauf' if sig.side == 'long' else 'Einstieg'} zur Eröffnung am nächsten "
                  f"Handelstag, solange sie höchstens {f'{gap_atr:g}'.replace('.', ',')} ATR {word} dem Signal-Schluss "
                  f"{de(price)} liegt: Limit-{'Kauf' if sig.side == 'long' else 'Order'} {de(entry_limit)} (gültig 1 Tag).")
    if abs(entry_limit - entry_max) > 1e-9:
        entry_note += f" Grenze der Regel {de(entry_max)}."
    entry_note += (f" Eröffnet die Aktie {word} {de(entry_max)}, gab es im Backtest keinen Kauf, auch nicht später am "
                   f"Tag; die Regel wartet dann auf den nächsten Scan. Stop bei {de(lv.stop)}.")
    if sec["market"] in ("us", "us_mid", "us_small"):
        entry_note += " US-Werte: bei Trade Republic/Scalable sind die Spreads ab 15:30 Uhr (US-Börse offen) meist enger."
    elif sec["market"] in markets_mod.ASIA_PACIFIC:
        entry_note += (" Die Heimatbörse ist während der deutschen Handelszeit geschlossen: Spreads sind breiter, "
                       "die Regel rechnet mit einer Limit-Order.")
    elif sec["market"] == "ca":
        entry_note += " Kanadische Werte: bei Trade Republic/Scalable sind die Spreads ab 15:30 Uhr (Börse Toronto offen) meist enger."
    if sec["currency"] != "EUR":
        cur = {"USD": "Euro-Dollar", "GBp": "Euro-Pfund (Kurs in Pence)"}.get(sec["currency"], f"Euro-{sec['currency']}")
        entry_note += (f" In Euro beim Broker ({cur} {1 / fx:.4f}".replace(".", ",") +
                       f"): Limit {de(entry_limit * fx)} €"
                       + (f", nicht {word} {de(entry_max * fx)} €" if abs(entry_limit - entry_max) > 1e-9 else "")
                       + f", Stop {de(lv.stop * fx)} €.")
    sz = size_position(trade_equity, prof["cash"], entry_limit * fx, lv.stop * fx, prof["risk"], cls, fm,
                       gap_buffer_pct=gap / 2, risk_mult=mult, max_risk_pct=kcap, account_size=prof["capital"])
    days = hzc["max_days"]
    pos_val = sz.position_value if sz.position_value > 0 else max(fm.min_position(s["max_fee_pct_of_position"]), 100)
    ref_rate = macro.ref_rate_pa(conn, sec["currency"]) if instrument == "knockout" else None
    costs = fees.trade_costs(fm, pos_val, turnover_eur, sec["market"], instrument, int(days * 1.45), ref_rate_pa=ref_rate)
    target = lv.tp1 if lv.tp1 is not None else (lv.tp2 if lv.tp2 is not None else
                                                price + (2 if sig.side == "long" else -2) * lv.r)
    gross_pct = abs(target - price) / price * 100
    risk_pct = lv.r / price * 100
    net_pct = gross_pct - costs["pct"]
    crv = net_pct / (risk_pct + costs["pct"]) if risk_pct > 0 else 0.0
    score = sig.score
    if stat and stat["trades"] >= 30:
        score += max(-15.0, min(15.0, stat["avg_net_pct"] * 3)) + (5 if backtest.robust(stat) else 0)
    if earnings_near:
        score -= 5
    warnings: list[str] = []
    fee_warn = s.get("fee_vs_risk_warn_pct", 10)
    if sz.risk_eur > 0 and costs["total"] > sz.risk_eur * fee_warn / 100:
        warnings.append(f"Kosten {costs['total']:.2f} € = {costs['total'] / sz.risk_eur:.0%} des Risikos (> {fee_warn:.0f} %)")
    ko_barrier = None
    if instrument == "knockout":
        ko_barrier = lv.stop + atr + price * gap / 100  # Barriere jenseits des Stops + Puffer
    reasons = list(sig.reasons)
    if k_n:
        reasons.append(f"Stop {k:.1f}×ATR (MAE-kalibriert, n={k_n}{', dünn' if k_n < 20 else ''})")
    if kcap is not None and sz.risk_pct >= kcap - 1e-9:
        notes.append(f"Risiko auf ¼-Kelly {kcap:.1f} % begrenzt")
    reasons.extend(notes)
    fund = (ctx.fundamentals.get(sec["ticker"]) if ctx else None) or {}
    sector = (ctx.panel.sector_of.get(sec["ticker"]) if ctx else None) or sec.get("sector") or ""
    sector_note = ""
    comp = mom = None
    fz: dict = {}
    if ctx:
        lastv = ctx.panel.last(sec["ticker"])
        comp, mom = lastv.get("comp"), lastv.get("mom")
        fz = {k2: v for k2, v in lastv.items() if k2 not in ("comp", "mom") and v is not None}
        si = ctx.panel.sector_info(sec["ticker"], sec["market"])
        if si:
            trend = "über" if si.get("above_ma200") else "unter"
            sector_note = (f"{sector} ({sec['market'].upper()}): 12-1 {si['mom_12_1']:+.0%}, Rang {si['rank']:.0%} "
                           f"der Sektoren, {trend} MA200")
            beta = ctx.rate_betas.get(f"{sec['market']}|{sector}")
            if beta is not None:
                sector_note += f", Zinsbeta {beta:+.1f} % je +1 PP"
                if ctx.macro.rates_rising and beta < s.get("macro", {}).get("rate_sensitive_beta", -1.0):
                    warnings.append("Sektor zinsempfindlich und Zinsen steigen")
    expected = ""
    if stat and stat.get("trades", 0) >= 30:
        hurdle = macro.cash_hurdle_pct(int(stat.get("avg_days") or days))
        expected = (f"Backtest Ø netto {stat['avg_net_pct']:+.1f} % in {stat['avg_days']:.0f} Tagen, "
                    f"halbiert für Verfall {stat['avg_net_pct'] / 2:+.1f} %, Cash-Zins in der Zeit {hurdle:.1f} %")
        if stat["avg_net_pct"] / 2 < hurdle:
            warnings.append("Erwartung nach Verfall-Abschlag liegt unter dem Cash-Zins")
    tech = technicals(last)
    for key in ("gross_margin", "roe", "roa", "price_to_book", "forward_pe", "short_pct_float", "beta", "market_cap"):
        if fund.get(key) is not None:
            tech[key] = fund[key]
    r14 = tech.get("rsi14")
    if r14 is not None and (r14 > 80 if sig.side == "long" else r14 < 20):
        warnings.append(f"RSI14 {r14:.0f}: kurzfristig {'überkauft' if sig.side == 'long' else 'überverkauft'} "
                        "(nur Hinweis; Wirkung im Backtest mit --timing rsi prüfbar)")
    return Candidate(
        ticker=sec["ticker"], name=sec.get("name") or sec["ticker"], market=sec["market"], currency=sec["currency"],
        side=sig.side, setup=sig.setup, setup_text=SETUPS[sig.setup][2], horizon=hz, instrument=instrument,
        price=price, price_eur=price * fx, fx=fx, bar_date=f.index[-1].strftime("%Y-%m-%d"), stop=lv.stop, tp1=lv.tp1, tp2=lv.tp2, k=k, k_samples=k_n,
        atr_pct=float(last["atr_pct"]), risk_class=cls, shares=sz.shares, position_eur=sz.position_value,
        risk_eur=sz.risk_eur, sizing_ok=sz.ok, sizing_note=sz.reason, costs_eur=costs["total"],
        costs_pct=costs["pct"], gross_pct=round(gross_pct, 2), net_pct=round(net_pct, 2), crv_net=round(crv, 2),
        score=round(score, 1), reasons=reasons, earnings=earnings, stats=stat, ko_barrier=ko_barrier,
        sector=sector, country=fund.get("country") or (markets_mod.get(sec["market"]).country if sec["market"] in markets_mod.MARKETS
                                         else "USA"),
        evidence=SETUPS[sig.setup][3], comp_rank=comp, mom_rank=mom, factors=fz, sector_note=sector_note,
        warnings=warnings, expected_note=expected, entry_limit=round(entry_limit, 4), entry_max=round(entry_max, 4),
        entry_note=entry_note, tech=tech, **bull_flags(ctx, sec["ticker"], sec["market"]),
    )


BULL_MIN_MEMBERS = 5   # wie Runde 11 B1: Sektorindex erst ab 5 Aktien, sonst kein Urteil (Filter lässt durch)


def bull_flags(ctx: "Context | None", ticker: str, market: str) -> dict:
    """Land und Sektor im Aufwärtstrend (über der 200-Tage-Linie), so wie in Runde 11 (B1/B2) getestet.
    Ändert kein Signal; die App kann damit auf Wunsch filtern. None = nicht beurteilbar."""
    if ctx is None:
        return {"land_trend": None, "sektor_trend": None}
    st = ctx.states.get(market)
    land = bool(st.bull) if st is not None and np.isfinite(st.vol20) else None
    si = ctx.panel.sector_info(ticker, market)
    sek = None
    above = (si or {}).get("above_ma200")
    if isinstance(above, (bool, np.bool_)) and (si.get("members") or 0) >= BULL_MIN_MEMBERS:
        sek = bool(above)
    return {"land_trend": land, "sektor_trend": sek}


def technicals(last: pd.Series) -> dict:
    """Klassische Indikatoren zur Anzeige (RSI, MACD, Abstand zu Durchschnitten, Volumen)."""
    def g(key):
        v = last.get(key, np.nan)
        return float(v) if v is not None and np.isfinite(v) else None
    close = g("close")
    out = {"rsi14": g("rsi14"), "rsi3": g("rsi3"), "macd": g("macd"), "macd_signal": g("macd_signal"),
           "macd_hist": g("macd_hist"), "atr_pct": g("atr_pct"), "vol_ratio": g("vol_ratio"),
           "mom_12_1": g("mom_12_1"), "mom_3": g("mom_3"), "vol_ann": g("vol_ann")}
    for ma in ("ma20", "ma50", "ma200"):
        m = g(ma)
        out[f"dist_{ma}"] = (close / m - 1) * 100 if close and m else None
    nh = g("near_high")
    out["below_high_pct"] = (1 - nh) * 100 if nh else None
    return {k: v for k, v in out.items() if v is not None}


def journal(conn: sqlite3.Connection, cands: list[Candidate], broker_key: str | None = None) -> None:
    """Speichert die gemeldeten Signale für die Live-Auswertung (Vorwärtstest).

    Ein Signal, das an mehreren Tagen hintereinander erscheint, ist derselbe Trade: solange ein gleiches Signal
    (Aktie, Seite, Setup) noch nicht ausgewertet ist, wird kein neues gespeichert. Sonst zählt ein Treffer
    mehrfach und die Trefferquote wirkt sicherer, als sie ist (überlappende Beobachtungen).
    """
    today = date.today().isoformat()
    for c in cands:
        if c.sizing_note == MARKET_LIGHT_NOTE:
            continue   # von der Marktampel gesperrt: wäre nicht gekauft worden, zählt nicht im Vorwärtstest
        open_same = conn.execute("SELECT 1 FROM signal_journal WHERE ticker=? AND side=? AND setup=? AND exit_reason IS NULL",
                                 (c.ticker, c.side, c.setup)).fetchone()
        if open_same:
            continue
        # Nur kaufbare Signale haben eine echte Größe. Bei gesperrten/Mini-Positionen (z. B. 4 €) würden die
        # Gebühren sonst 50–90 % "Kosten" ergeben: dann wie der Backtest mit Standardgröße rechnen (None).
        pos = c.position_eur if c.sizing_ok and c.position_eur and c.position_eur > 0 else None
        sql.insert_ignore(conn, "signal_journal",
                         (today, c.ticker, c.side, c.setup, c.horizon, c.price, c.stop, c.tp1, c.score,
                          c.bar_date or None, c.k, c.market, pos, broker_key),
                         ("date", "ticker", "side", "setup", "horizon", "entry", "stop", "tp1", "score",
                          "bar_date", "k", "market", "position_eur", "broker"))
    conn.commit()


MARKET_LIGHT_NOTE = "Index-Ampel rot"
JOURNAL_FALLBACK_POSITION_EUR = 1000.0   # alte Einträge ohne gespeicherte Größe: wie der Backtest-Standard


def _journal_market(conn: sqlite3.Connection, row) -> str:
    if row["market"]:
        return row["market"]
    sec = conn.execute("SELECT market FROM securities WHERE ticker=?", (row["ticker"],)).fetchone()
    if sec and sec["market"]:
        return sec["market"]
    return markets_mod.market_of_suffix(row["ticker"])


def _journal_fee_model(conn: sqlite3.Connection, row, fallback: fees.FeeModel | None) -> fees.FeeModel:
    if row["broker"]:
        try:
            return fees.model(*row["broker"].split(":", 1))
        except ValueError:
            pass
    if fallback is not None:
        return fallback
    profs = portfolio.list_profiles(conn)
    return fees.model(profs[0]["broker"], profs[0]["tariff"]) if profs else fees.model("tr", "bestpreis")


def evaluate_one(df: pd.DataFrame, row, today: pd.Timestamp | None = None, rank: np.ndarray | None = None) -> dict | None:
    """Wertet ein gespeichertes Signal mit denselben Regeln wie der Backtest aus (backtest.simulate):
    Einstieg zur nächsten Eröffnung, nicht hinterherkaufen bei Lücke > max_gap_atr × ATR, Stop mit k je Aktie,
    Trailing, Zeitstops. Alles wird aus der aktuellen Kursreihe neu berechnet, deshalb verfälschen spätere
    Split- oder Dividendenbereinigungen das Ergebnis nicht.

    rank: Composite-Rang je Kurstag (an df.index ausgerichtet) für das Halteband des Mittel-Horizonts, wie im
    Backtest. None = ohne Halteband-Ausstieg.

    None = noch offen (Horizont nicht abgelaufen oder Kurse fehlen).
    """
    if df is None or len(df) < 30:
        return None
    feats = features(df)
    sig_day = pd.Timestamp(row["bar_date"] or row["date"])
    pos = int(df.index.searchsorted(sig_day, side="right")) - 1
    if pos < 0:
        return None
    # Alte Einträge ohne Balkendatum: Signal-Tag = letzter Kursbalken bis zum Scan-Datum (Näherung).
    if pos + 1 >= len(df):
        return None
    hz = config.horizon(row["horizon"])
    gap_atr = config.settings().get("entry", {}).get("max_gap_atr", 0.5)
    a = feats[atr_col(row["horizon"])].iloc[pos]
    if not np.isfinite(a) or a <= 0:
        return {"status": "ungueltig", "reason": "keine ATR am Signaltag"}
    sign = 1 if row["side"] == "long" else -1
    if sign * (float(df["Open"].iloc[pos + 1]) - float(df["Close"].iloc[pos])) > gap_atr * a:
        return {"status": "nicht_gefuellt", "reason": "Eröffnung zu weit weg, Limit nicht ausgeführt",
                "exit_date": df.index[pos + 1].strftime("%Y-%m-%d")}
    res = backtest.simulate(df, feats, pos, row["side"], row["horizon"], k=row["k"] or None, rank=rank,
                            max_gap_atr=gap_atr)
    if res is None:
        return None
    days, ret, reason, partial = res
    if reason == "Zeitstop" and pos + 1 + hz["max_days"] > len(df) - 1:
        return None   # Horizont noch nicht vorbei: Trade läuft noch
    exit_i = min(len(df) - 1, pos + 1 + days)
    turnover = feats["turnover20"].iloc[pos] if "turnover20" in feats else None
    return {"status": "fertig", "gross_pct": ret * 100, "days": days, "reason": reason, "partial": partial,
            "exit_date": df.index[exit_i].strftime("%Y-%m-%d"),
            "turnover": float(turnover) if turnover is not None and np.isfinite(turnover) else None}


def _band_ranks(conn: sqlite3.Connection) -> pd.DataFrame | None:
    """Composite-Rang je Tag und Aktie für das Halteband (wie band_check: comp_rank_band, ohne Qualität/Value).
    Aus dem Kontext des letzten Scans; fehlt er, wird er gebaut. None, wenn das nicht geht."""
    try:
        mk = markets_mod.signal_keys()
        ctx = last_context(conn, mk) or build_context(conn, mk)
    except Exception:  # noqa: BLE001  (ohne Rang-Historie wie bisher ohne Halteband)
        return None
    panel = getattr(ctx, "panel", None)
    ranks = getattr(panel, "comp_rank_band", None)
    return ranks if ranks is not None else getattr(panel, "comp_rank", None)


def evaluate_journal(conn: sqlite3.Connection, fallback_fm: fees.FeeModel | None = None) -> pd.DataFrame:
    """Wertet gespeicherte Signale aus, deren Horizont abgelaufen ist (Live-Trefferquote nach Kosten).

    Kosten wie im Backtest (Gebühren des Profils, Spread, bei Short Knock-out-Kosten) für die beim Signal
    geplante Positionsgröße. Überlappende Signale (gleiche Aktie/Seite/Setup, solange der erste Trade noch
    lief) werden markiert und zählen in der Statistik nicht.
    """
    rows = conn.execute("SELECT * FROM signal_journal WHERE net_pct IS NULL AND (exit_reason IS NULL)").fetchall()
    cache: dict[str, pd.DataFrame] = {}
    ranks = _band_ranks(conn) if any(config.horizon(r["horizon"]).get("rank_exit") for r in rows) else None
    for r in rows:
        if r["ticker"] not in cache:
            cache[r["ticker"]] = data.load_prices(conn, r["ticker"])
        rank = None
        if ranks is not None and config.horizon(r["horizon"]).get("rank_exit") and r["ticker"] in ranks.columns:
            rank = ranks[r["ticker"]].reindex(cache[r["ticker"]].index).to_numpy(dtype=float)
        out = evaluate_one(cache[r["ticker"]], r, rank=rank)
        if out is None:
            continue
        if out["status"] != "fertig":
            conn.execute("UPDATE signal_journal SET resolved=1, result_pct=NULL, exit_reason=?, exit_date=? WHERE id=?",
                         (out["reason"], out.get("exit_date"), r["id"]))
            continue
        market = _journal_market(conn, r)
        fm = _journal_fee_model(conn, r, fallback_fm)
        pos_eur = r["position_eur"] or JOURNAL_FALLBACK_POSITION_EUR
        rate = None
        if r["side"] == "short":
            try:
                rate = macro.ref_rate_pa(conn, "USD" if market == "us" else "EUR")
            except Exception:  # noqa: BLE001
                rate = None
        # Spread hängt am Umsatz in Euro (wie backtest.py): Umsatz der Kursreihe ist in Handelswährung
        turn_eur = (out["turnover"] * markets_mod.approx_eur(markets_mod.currency_of(r["ticker"]))
                    if out["turnover"] is not None else None)
        cost = backtest.cost_pct(fm, pos_eur, turn_eur, market, r["side"], out["days"], out["partial"], rate)
        conn.execute("UPDATE signal_journal SET resolved=1, result_pct=?, net_pct=?, cost_pct=?, exit_reason=?, "
                     "exit_date=?, days=?, market=?, position_eur=COALESCE(position_eur, ?) WHERE id=?",
                     (out["gross_pct"], out["gross_pct"] - cost, cost, out["reason"], out["exit_date"], out["days"],
                      market, None if r["position_eur"] else pos_eur, r["id"]))
    _mark_overlaps(conn)
    conn.commit()
    return pd.read_sql_query("SELECT * FROM signal_journal", conn)


def journal_running(conn: sqlite3.Connection) -> dict:
    """Zwischenstand der noch laufenden Signale: Rendite seit Einstieg (nächste Eröffnung nach dem Signal)
    gegen den Index des Markts im selben Zeitraum, vor Kosten.

    Mittel-Signale laufen bis zu 12 Monate; bis die ersten fertig sind, ist das der einzige Live-Hinweis,
    ob die Auswahl besser als der Markt ist. Wenige Wochen sind vor allem Zufall, deshalb nur ein Zwischenstand.
    """
    rows = conn.execute("SELECT * FROM signal_journal WHERE net_pct IS NULL AND exit_reason IS NULL").fetchall()
    benches: dict[str, pd.DataFrame] = {}
    out = []
    for r in rows:
        df = data.load_prices(conn, r["ticker"])
        if df is None or df.empty:
            continue
        pos = int(df.index.searchsorted(pd.Timestamp(r["bar_date"] or r["date"]), side="right")) - 1
        if pos < 0 or pos + 1 >= len(df):
            continue   # noch kein Einstiegstag
        entry_day = df.index[pos + 1]
        entry, last = float(df["Open"].iloc[pos + 1]), float(df["Close"].iloc[-1])
        if not (entry > 0 and last > 0):
            continue
        sign = 1 if r["side"] == "long" else -1
        market = _journal_market(conn, r)
        if market not in benches:
            benches[market] = _bench(conn, market)
        b = benches[market]
        bench = None
        if not b.empty:
            bi = int(b.index.searchsorted(entry_day))
            if bi < len(b) and float(b["Open"].iloc[bi]) > 0:
                bench = sign * (float(b["Close"].iloc[-1]) / float(b["Open"].iloc[bi]) - 1) * 100
        out.append({"ret": sign * (last / entry - 1) * 100, "bench": bench, "days": len(df) - 1 - pos})
    if not out:
        return {"n": 0}
    rets = [o["ret"] for o in out]
    paired = [o for o in out if o["bench"] is not None]
    return {"n": len(out), "avg_pct": float(np.mean(rets)), "win_rate": float(np.mean([x > 0 for x in rets]) * 100),
            "avg_bench_pct": float(np.mean([o["bench"] for o in paired])) if paired else None,
            "beat_rate": float(np.mean([o["ret"] > o["bench"] for o in paired]) * 100) if paired else None,
            "avg_days": float(np.mean([o["days"] for o in out]))}


def _mark_overlaps(conn: sqlite3.Connection) -> None:
    """Ein Signal zählt nur, wenn der vorige gezählte Trade derselben Aktie/Seite/Setup schon beendet war."""
    rows = conn.execute("SELECT id, ticker, side, setup, COALESCE(bar_date, date) AS d, exit_date FROM signal_journal "
                        "WHERE exit_date IS NOT NULL ORDER BY ticker, side, setup, d, id").fetchall()
    last_exit: dict[tuple, str] = {}
    for r in rows:
        key = (r["ticker"], r["side"], r["setup"])
        overlap = key in last_exit and r["d"] < last_exit[key]
        conn.execute("UPDATE signal_journal SET overlap=? WHERE id=?", (1 if overlap else 0, r["id"]))
        if not overlap:
            last_exit[key] = r["exit_date"]


def journal_summary(df: pd.DataFrame, stats_map: dict | None = None) -> pd.DataFrame:
    """Live-Ergebnis je Setup/Seite/Horizont, nur unabhängige, ausgeführte Signale, neben dem Backtest."""
    cols = ["setup", "side", "horizon", "n", "win_rate", "avg_net_pct", "avg_gross_pct", "bt_avg_net_pct", "bt_trades"]
    if df.empty or "net_pct" not in df:
        return pd.DataFrame(columns=cols)
    done = df[df["net_pct"].notna() & (pd.to_numeric(df["overlap"], errors="coerce").fillna(0) == 0)]
    out = []
    for (setup, side, hz), g in done.groupby(["setup", "side", "horizon"]):
        bt = (stats_map or {}).get((setup, hz)) or {}
        out.append({"setup": setup, "side": side, "horizon": hz, "n": len(g),
                    "win_rate": float((g["net_pct"] > 0).mean() * 100), "avg_net_pct": float(g["net_pct"].mean()),
                    "avg_gross_pct": float(g["result_pct"].mean()),
                    "bt_avg_net_pct": bt.get("avg_net_pct"), "bt_trades": bt.get("trades")})
    return pd.DataFrame(out, columns=cols)


@dataclass
class PositionCheck:
    position: dict
    price: float
    price_eur: float
    pnl_pct: float
    actions: list
    warnings: list[str]
    preview: dict | None = None
    role: str = "trade"
    issue: str | None = None   # Grund, warum Kurs und Stop nicht verlässlich geprüft sind (kein Kurs, zu kurz, alt)
    trailing: list[dict] = field(default_factory=list)   # Stand von Trailing-Stop und Trailing-Take-Profit


def vol_scale(ctx: Context | None, ticker: str, horizon: str = "mittel") -> float | None:
    """Schwankung der Aktie (ATR/Kurs) geteilt durch den Median ihres Marktes, gekappt auf 0,5 bis 2,5.

    Für die Orientierungs-Linie im Chart: Ø-Gewinner-Trade aus dem Backtest × diesem Faktor. Ruhige Aktien bekommen
    eine nähere, wilde eine fernere Linie. Reine Anzeige, kein Verkaufsziel (Runde 8: Ziele kosten Rendite)."""
    if ctx is None or ticker not in ctx.loaded:
        return None
    col = atr_col(horizon)
    cache = ctx.__dict__.setdefault("_vol_median", {})
    sec, _df, f = ctx.loaded[ticker]
    mkt = sec.get("market")
    if (mkt, col) not in cache:
        vals = []
        for s2, _d2, f2 in ctx.loaded.values():
            if s2.get("market") == mkt and col in f2 and len(f2):
                v = f2[col].iloc[-1] / f2["close"].iloc[-1]
                if np.isfinite(v) and v > 0:
                    vals.append(float(v))
        cache[(mkt, col)] = float(np.median(vals)) if len(vals) >= 5 else None
    med = cache[(mkt, col)]
    own = f[col].iloc[-1] / f["close"].iloc[-1] if col in f and len(f) else float("nan")
    if not med or not np.isfinite(own) or own <= 0:
        return None
    return float(min(2.5, max(0.5, own / med)))


def with_sell_target(pos: dict, target_r: float) -> dict:
    """Verkaufsziel aus dem Profil (Vielfaches von R = Einstieg − Anfangs-Stop) für Positionen ohne eigenes Ziel.

    Wird nur zur Prüfung gesetzt, nicht gespeichert: Abschalten im Profil nimmt das Ziel sofort wieder weg.
    exits.check_position meldet am Ziel „Verkaufen“ (wie T1 in Runde 8)."""
    if not target_r or pos.get("tp2") is not None or pos.get("stop") is None:
        return pos
    entry = float(pos["entry_price"])
    r = abs(entry - float(pos.get("initial_stop") or pos["stop"]))
    if r <= 0:
        return pos
    sign = 1 if pos["side"] == "long" else -1
    return {**pos, "tp2": round(entry + sign * target_r * r, 4), "tp2_from_profile": True}


def with_exit_plan(pos: dict, prof: dict) -> dict:
    """Ausstieg aus dem Profil: Teilverkauf bei +tp1_r R (Ziel 1, Hälfte), Trailing-Stop ab +trail_from_r R und
    Trailing-Take-Profit ab +tp_trail_r R. Wie with_sell_target nur zur Prüfung gesetzt, nicht gespeichert.
    Positionen ohne Stop (ETF-Kern) bleiben unberührt."""
    if pos.get("stop") is None:
        return pos
    out = dict(pos)
    tp1_r = float(prof.get("tp1_r") or 0)
    if tp1_r > 0 and pos.get("tp1") is None:
        entry = float(pos["entry_price"])
        r = abs(entry - float(pos.get("initial_stop") or pos["stop"]))
        if r > 0:
            sign = 1 if pos["side"] == "long" else -1
            out.update(tp1=round(entry + sign * tp1_r * r, 4), tp1_from_profile=True)
    return {**out, **trail_plan(prof)}


def trail_plan(prof: dict) -> dict:
    """Eingeschaltetes Trailing des Profils für exits.trail_rules, leer = aus. Das Papier-Profil läuft nach der
    Vorlage der App und bekommt keinen Trailing-Take-Profit, sonst änderte sich ein laufender Test."""
    out = {}
    if prof.get("trail_from_r") is not None:
        out["trail_from_r"] = float(prof["trail_from_r"])
        if prof.get("trail_k"):
            out["trail_k"] = float(prof["trail_k"])
    if prof.get("tp_trail_r") is not None and not prof.get("autopilot"):
        out["tp_trail_r"] = float(prof["tp_trail_r"])
        if prof.get("tp_trail_k"):
            out["tp_trail_k"] = float(prof["tp_trail_k"])
    return out


def band_check(panel, pos: dict, df: pd.DataFrame, hz: dict) -> tuple[pd.Timestamp | None, float | None, int]:
    """Letzte Halteband-Prüfung wie im Backtest: an Handelstag 21, 42, … nach dem Einstieg (held % check_days == 0,
    ab rank_min_days). Gibt (Prüftag, Composite-Rang an dem Tag, Handelstage bis zur nächsten Prüfung) zurück.

    Der Rang am Prüftag kommt aus panel.comp_rank_band (ohne Qualität/Value, wie im Backtest getestet). Qualität und
    Value liegen nur für den heutigen Tag vor; mit ihnen kippte das Urteil am Tag nach dem Prüftag."""
    every = int(hz.get("rank_check_days", 21))
    min_days = int(hz.get("rank_min_days") or 0)
    since = df.index[df.index >= pd.Timestamp(pos["entry_date"])]
    held = len(since) - 1
    to_next = every - held % every if held >= 0 else every
    last = (held // every) * every if held > 0 else 0
    ranks = getattr(panel, "comp_rank_band", None)
    if ranks is None:
        ranks = panel.comp_rank
    if last <= 0 or last < min_days or pos["ticker"] not in ranks.columns:
        return None, None, to_next
    day = since[last]
    s = ranks[pos["ticker"]].loc[:day].dropna()
    if s.empty:
        return day, None, to_next
    return day, float(s.iloc[-1]), to_next


def check(conn: sqlite3.Connection, profile_name: str, with_news: bool = False, apply_stops: bool = True) -> list[PositionCheck]:
    """Prüft alle offenen Positionen: halten, Stop nachziehen oder verkaufen."""
    out = []
    positions = portfolio.open_positions(conn, profile_name)
    if not positions:
        return out
    prof = portfolio.get_profile(conn, profile_name)
    fm = fees.model(prof["broker"], prof["tariff"])
    markets = sorted({universe.ensure_security(conn, p["ticker"])["market"] for p in positions})
    ctx = build_context(conn, markets, [p["ticker"] for p in positions])
    target_r = float(prof.get("sell_target_r") or 0)
    # Eigene Regeln (rechtlicher Umbau), der Stop wird immer geprüft. Das Papier-Profil (Musterdepot) handelt
    # immer nach der Vorlage der App.
    own = dict(regeln.TEMPLATE) if prof.get("autopilot") else regeln.load(conn, profile_name)
    for pos in positions:
        pos = with_exit_plan(with_sell_target(pos, target_r), prof)
        sec = universe.ensure_security(conn, pos["ticker"])
        got, kurz = ctx.loaded.get(pos["ticker"]), None
        if got:
            _sec, df, f = got
        else:   # Börsenneuling oder abgerissene Reihe: Der Stop wird trotzdem geprüft, er braucht keine Vorgeschichte
            df = data.load_prices(conn, pos["ticker"], (date.today() - timedelta(days=HISTORY_DAYS)).isoformat())
            if df.empty:
                issue = "keine Kursdaten gespeichert"
                out.append(PositionCheck(pos, float("nan"), float("nan"), float("nan"), [],
                                         [f"Stop nicht geprüft: {issue}. Kurs beim Broker prüfen."], issue=issue))
                continue
            f, kurz = features(df), len(df)
        price = float(df["Close"].iloc[-1])
        fx = data.fx_rate(conn, sec["currency"])
        sign = 1 if pos["side"] == "long" else -1
        issue = ctx.data_issue(sec["market"], df)
        pnl_pct = sign * (price * fx / (pos["entry_price"] * pos["fx_entry"]) - 1) * 100
        pos["stop_ab"] = kundenstand.get(conn, f"stop_ab:{pos['id']}")
        actions = check_position(pos, df, f, {} if kurz else own)
        warnings: list[str] = []
        if kurz and pos.get("stop") is not None:
            warnings.append(f"Nur der Stop ist geprüft: {kurz} Kurstage gespeichert, die übrigen Regeln brauchen "
                            f"{config.settings()['min_history_days']}")
        role = rules.classify(pos, sec.get("name"), pos["shares"] * price * fx if pos["side"] == "long" else None, fm)
        if (role.role != "restposten" and not actions[0].reason.startswith("Stop bei")
                and (w := missed_stop_warning(conn, pos, df))):
            warnings.append(w)
        if role.role == "restposten":
            # Verkauf kostet mehr, als er schützt: keine Verkaufs- oder Stop-Hinweise
            actions = [ExitCheck("halten", role.notes[0])]
        else:
            warnings.extend(role.notes)
        if issue:
            warnings.append(f"Datenproblem: {issue}. Stop-Prüfung beruht auf alten Kursen, Kurs beim Broker prüfen.")
        ranks = ctx.panel.last(pos["ticker"])
        hz_band = config.horizon(pos["horizon"]).get("rank_exit") if own.get("halteband") else None
        if hz_band and own.get("halteband_grenze"):
            hz_band = float(own["halteband_grenze"]) / 100
        rk = ranks["comp"] if hz_band else ranks["mom"]
        if rk is not None and own.get("halteband"):
            band = hz_band or 0.5
            out_long = pos["side"] == "long" and pos["setup"] in ("momentum_trend", "pullback", "breakout") and rk < band
            band_s = config.horizon(pos["horizon"]).get("rank_exit_short") or band
            out_short = pos["side"] == "short" and rk > 1 - band_s
            if hz_band:
                # Wie im Backtest (backtest.py): Halteband nur an jedem rank_check_days-ten Handelstag nach dem
                # Einstieg prüfen. Täglich geprüft verkauft die App öfter, als die Regel getestet wurde.
                lim = band if pos["side"] == "long" else 1 - band_s
                chk_date, chk_rk, to_next = band_check(ctx.panel, pos, df, config.horizon(pos["horizon"]))
                chk_out = chk_rk is not None and (
                    (pos["side"] == "long" and pos["setup"] in ("momentum_trend", "pullback", "breakout")
                     and chk_rk < band) or (pos["side"] == "short" and chk_rk > 1 - band_s))
                if chk_out:
                    actions = [ExitCheck("verkaufen", f"Halteband verlassen: Composite-Rang {chk_rk:.0%} bei der "
                                         f"Monatsprüfung am {chk_date:%d.%m.%Y} (Grenze {lim:.0%})", price=price)
                               ] + [a for a in actions if a.action != "halten"]
                elif out_long or out_short:
                    warnings.append(f"Composite-Rang jetzt {rk:.0%}, Grenze {lim:.0%}. Geprüft wird monatlich wie im "
                                    f"Backtest: Verkauf erst, wenn er bei der nächsten Prüfung (in {to_next} "
                                    f"Handelstagen) noch darunter liegt")
            elif out_long:
                warnings.append(f"Momentum-Rang nur noch {rk:.0%}, unter der Grenze des Signals")
            elif out_short:
                warnings.append(f"Momentum-Rang {rk:.0%}, über der Grenze des Short-Signals")
        st = ctx.states.get(sec["market"])
        if st and pos["side"] == "short" and st.rebound:
            warnings.append("Markt erholt sich nach Bärenmarkt: Shorts fielen in solchen Phasen oft stark")
        if st and pos["side"] == "short" and st.bull:
            warnings.append("Index wieder über MA200: Short-Regime vorbei")
        tko = takeover_pattern(df)
        if tko and pos["side"] == "long":
            warnings.append(tko + ": Restchance auf weitere Kursgewinne klein")
        e = news.earnings_within(conn, pos["ticker"], 5)
        if e:
            warnings.append(f"Quartalszahlen am {e}: Kurslücken möglich, ein Stop greift dann evtl. erst tiefer")
        if with_news:
            veto, text = news.assess(news.fetch_news(conn, pos["ticker"]), pos["side"])
            if veto:
                warnings.append(f"Starke Gegen-News: {text}")
        if apply_stops and role.role != "restposten":
            since = df[df.index >= pd.Timestamp(pos["entry_date"])]
            for a in actions:
                if a.action == "stop_nachziehen":
                    kundenstand.put(conn, f"stop_ab:{pos['id']}", df.index[-1].date().isoformat())
                    portfolio.update_stop(conn, pos["id"], a.new_stop,
                                          highest=float(since["High"].max()) if not since.empty else None,
                                          lowest=float(since["Low"].min()) if not since.empty else None)
        sell = next((a for a in actions if a.action in ("verkaufen", "teilverkauf")), None)
        preview = None
        if sell:
            sh = pos["shares"] / 2 if sell.action == "teilverkauf" else None
            preview = portfolio.preview_sell(conn, pos, sell.price or price, fx, sh)
        out.append(PositionCheck(pos, price, price * fx, round(pnl_pct, 2), actions, warnings, preview, role.role, issue,
                                 [] if role.role == "restposten" else trail_status(pos, df, f)))
    add_cluster_warnings(conn, out)
    return out


CLUSTER_PREFIX = "Sektor-Klumpen"
MISSED_STOP_PREFIX = "Stop war am "


def missed_stop_warning(conn: sqlite3.Connection, pos: dict, df: pd.DataFrame) -> str | None:
    """Hinweis, wenn der heutige Stop an einem früheren Tag erreicht war und keine Prüfung lief. Ändert keine Aktion."""
    divs = {} if "corp_actions" not in sql.tables(conn) else {r["day"]: float(r["value"]) for r in conn.execute(
        "SELECT day, value FROM corp_actions WHERE position_id=? AND kind='dividende' AND value IS NOT NULL", (pos["id"],))}
    hit = verpasster_stop(pos, df, divs)
    if not hit:
        return None
    de = lambda v: f"{v:.2f}".replace(".", ",")  # noqa: E731
    return (f"{MISSED_STOP_PREFIX}{hit[0]:%d.%m.%Y} erreicht: {'Tief' if pos['side'] == 'long' else 'Hoch'} {de(hit[1])}, "
            f"Stop {de(float(pos['stop']))} {pos['currency']}. Prüfe beim Broker, ob die Stop-Order ausgeführt wurde, und "
            "trage den Verkauf ein.")


def add_cluster_warnings(conn: sqlite3.Connection, checks: list[PositionCheck]) -> None:
    """Hinweis, wenn zwei oder mehr Trading-Positionen (Long) im selben Sektor liegen. Noahs Wunsch nach Runde 29:
    Streuung über Sektoren war nicht belegt (zeitpunktgenau gesamt −0,9 Punkte, nur in beiden Hälften leicht
    besser), der Hinweis ist reine Risiko-Information ohne Renditeversprechen und geht nicht per Push."""
    funda = sectors.load(conn)
    groups: dict[str, list[PositionCheck]] = {}
    for c in checks:
        p = c.position
        if c.role != "trade" or p.get("side") != "long":
            continue
        sec = universe.ensure_security(conn, p["ticker"])
        name = sectors.normalize((funda.get(p["ticker"]) or {}).get("sector") or sec.get("sector"))
        if name:
            groups.setdefault(name, []).append(c)
    for name, cs in groups.items():
        if len(cs) < 2:
            continue
        tks = ", ".join(c.position["ticker"] for c in cs)
        for c in cs:
            c.warnings.append(f"{CLUSTER_PREFIX}: {len(cs)} Positionen in {name} ({tks}). Fällt die Branche, fallen "
                              f"alle zusammen. Nächsten Kauf möglichst aus einem anderen Sektor (Runde 29: nur "
                              f"Risiko-Hinweis, Rendite nicht belegt)")
