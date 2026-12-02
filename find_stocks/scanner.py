"""Scan: Kaufkandidaten (Long/Short) für ein Profil und Prüfung offener Positionen."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import backtest, config, data, factors, fees, limits, macro, news, portfolio, sectors, universe
from .exits import ExitCheck, atr_col, calibrate_k, check_position, initial_levels
from .indicators import features
from .risk import class_allowed, risk_class, size_position
from .signals import SETUPS, Signal, detect_row, takeover_pattern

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


def _bench(conn: sqlite3.Connection, market: str) -> pd.DataFrame:
    return data.load_prices(conn, config.settings()["benchmarks"][market])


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


def build_context(conn: sqlite3.Connection, markets: list[str], extra: list[str] | None = None) -> Context:
    secs = universe.load(conn, markets)
    known = {x["ticker"] for x in secs}
    for t in extra or []:
        if t not in known:
            secs.append(universe.ensure_security(conn, t))
    loaded = {}
    for sec in secs:
        got = _load(conn, sec["ticker"])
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
    return Context(loaded, panel, states, mstate, funda, betas)


def scan(conn: sqlite3.Connection, profile_name: str, markets: list[str] | None = None, side: str = "beide",
         horizon: str | None = None, max_risk: str | None = None, top: int = 15, with_news: bool = False,
         use_llm: bool = False, check_insider: bool = False, allow_short_in_bull: bool = False,
         tickers: list[str] | None = None, show_all: bool = False, log=print) -> tuple[list[Candidate], dict]:
    """Findet Kandidaten. Gibt (Kandidaten, Infos) zurück."""
    s = config.settings()
    prof = portfolio.get_profile(conn, profile_name)
    fm = fees.model(prof["broker"], prof["tariff"])
    markets = markets or ["us", "de"]
    horizon = horizon or (None if prof["horizon"] == "auto" else prof["horizon"])
    max_risk = max_risk or prof["max_risk_class"]
    want_long = side in ("long", "beide")
    want_short = side in ("short", "beide") and bool(prof["allow_short"])
    stats_map = backtest.load_stats(conn, f"{prof['broker']}:{prof['tariff']}")
    ctx = build_context(conn, markets, tickers)
    info: dict = {"regime": {m: (st.bull, st.text) for m, st in ctx.states.items() if m in markets},
                  "states": ctx.states, "macro": ctx.macro, "dropped_backtest": 0, "dropped_risk": 0,
                  "dropped_size": 0, "dropped_takeover": 0, "dropped_earnings": 0, "scanned": 0,
                  "backtest_available": bool(stats_map), "sector_table": ctx.panel.sector_table,
                  "rate_betas": ctx.rate_betas}

    if tickers:
        pool = {tk: v for tk, v in ctx.loaded.items() if tk in tickers}
    else:
        pool = {}
        for tk, (sec, df, f) in ctx.loaded.items():
            if sec["market"] not in markets:
                continue
            last = f.iloc[-1]
            fx = data.fx_rate(conn, sec["currency"])
            if last["close"] < s["min_price"] or (last["turnover20"] or 0) * fx < s["min_avg_turnover_eur"]:
                continue
            pool[tk] = (sec, df, f)
    info["scanned"] = len(pool)

    held_pos = portfolio.open_positions(conn, profile_name)
    held = {p["ticker"] for p in held_pos}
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
            hz = sig.horizon
            if horizon is None:
                hz = backtest.best_horizon(stats_map, sig.setup) or sig.horizon
            elif horizon != sig.horizon:
                usable = backtest.setup_usable(stats_map, sig.setup, horizon)
                if not usable:
                    continue
                hz = horizon
            usable = backtest.setup_usable(stats_map, sig.setup, hz)
            if usable is False and not show_all:
                info["dropped_backtest"] += 1
                continue
            cand = build_candidate(conn, prof, fm, sec, df, f, sig, hz, stats_map.get((sig.setup, hz)), ctx, held_pos)
            if not class_allowed(cand.risk_class, max_risk):
                info["dropped_risk"] += 1
                continue
            if takeover:
                cand.warnings.append(takeover)
                cand.sizing_ok = False
                cand.sizing_note = "Übernahme-Muster"
            if tk in held:
                cand.reasons.append("bereits im Depot")
            out.append(cand)

    # Pro Aktie und Richtung nur das beste Setup, sortiert nach Score
    best: dict[tuple[str, str], Candidate] = {}
    for c in out:
        key = (c.ticker, c.side)
        if key not in best or c.score > best[key].score:
            best[key] = c
    ranked = sorted(best.values(), key=lambda c: (c.sizing_ok, c.score), reverse=True)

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
    equity = _equity(conn, prof, held_pos)
    lctx = limits.context(prof, equity, {m: ctx.states[m] for m in ctx.states}, ctx.macro, ctx.panel.sector_table,
                          ctx.rate_betas)
    returns = {tk: v[1]["Close"].pct_change() for tk, v in ctx.loaded.items()
               if tk in {c.ticker for c in ranked} | held}
    fxmap = {p["ticker"]: data.fx_rate(conn, p["currency"]) for p in held_pos}
    limits.apply(ranked, held_pos, lctx, returns, ctx.panel.sector_of,
                 {tk: v[0]["market"] for tk, v in ctx.loaded.items()}, limits.open_risk_eur(held_pos, fxmap))
    info["limits"] = lctx
    ranked = sorted(ranked, key=lambda c: (c.sizing_ok, c.score), reverse=True)
    if not show_all:
        info["dropped_size"] = sum(1 for c in ranked if not c.sizing_ok)
    ranked = ranked[:top]
    journal(conn, ranked)
    return ranked, info


def _equity(conn: sqlite3.Connection, prof: dict, positions: list[dict]) -> float:
    total = prof["cash"]
    for p in positions:
        df = data.load_prices(conn, p["ticker"], (date.today() - timedelta(days=10)).isoformat())
        px = float(df["Close"].iloc[-1]) if not df.empty else p["entry_price"]
        fx = data.fx_rate(conn, p["currency"])
        if p["side"] == "long":
            total += p["shares"] * px * fx
        else:
            total += p["shares"] * (2 * p["entry_price"] * p["fx_entry"] - px * fx)
    return total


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
                    held_pos: list[dict] | None = None) -> Candidate:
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
    gap = float(last["gap_p95"]) if np.isfinite(last["gap_p95"]) else 0.0
    turnover_eur = float(last["turnover20"]) * fx if np.isfinite(last["turnover20"]) else None
    cls = risk_class(float(last["atr_pct"]), gap, turnover_eur, bool(earnings), instrument)
    held_pos = held_pos if held_pos is not None else portfolio.open_positions(conn, prof["name"])
    equity = _equity(conn, prof, held_pos)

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
    if earnings and hz != "kurz":
        mult *= 0.5
        notes.append("Quartalszahlen im Horizont: halbe Größe")
    kcap = kelly_cap_pct(stat)
    # Einstiegskurs: Limit leicht jenseits des Schlusskurses, Stop bleibt am Preis fest -> Größe auf Limit rechnen
    ent = s.get("entry", {})
    sign = 1 if sig.side == "long" else -1
    entry_limit = price + sign * float(ent.get("limit_atr", 0.25)) * atr
    entry_max = price + sign * float(ent.get("max_gap_atr", 0.5)) * atr
    de = lambda v: f"{v:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")  # noqa: E731
    entry_note = (f"Limit-{'Kauf' if sig.side == 'long' else 'Order'} {de(entry_limit)} am nächsten Handelstag (gültig 1 Tag). "
                  f"Eröffnet die Aktie {'über' if sig.side == 'long' else 'unter'} {de(entry_max)}, nicht hinterherkaufen "
                  f"und den nächsten Scan abwarten. Stop bleibt bei {de(lv.stop)}.")
    if sec["market"] == "us":
        entry_note += " US-Werte bei Trade Republic/Scalable am besten ab 15:30 Uhr handeln (engere Spreads)."
        entry_note += (f" In Euro beim Broker (Euro-Dollar {1 / fx:.4f}".replace(".", ",") +
                       f"): Limit {de(entry_limit * fx)} €, nicht über {de(entry_max * fx)} €, Stop {de(lv.stop * fx)} €.")
    sz = size_position(equity, prof["cash"], entry_limit * fx, lv.stop * fx, prof["risk"], cls, fm,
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
    if earnings:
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
        price=price, price_eur=price * fx, fx=fx, stop=lv.stop, tp1=lv.tp1, tp2=lv.tp2, k=k, k_samples=k_n,
        atr_pct=float(last["atr_pct"]), risk_class=cls, shares=sz.shares, position_eur=sz.position_value,
        risk_eur=sz.risk_eur, sizing_ok=sz.ok, sizing_note=sz.reason, costs_eur=costs["total"],
        costs_pct=costs["pct"], gross_pct=round(gross_pct, 2), net_pct=round(net_pct, 2), crv_net=round(crv, 2),
        score=round(score, 1), reasons=reasons, earnings=earnings, stats=stat, ko_barrier=ko_barrier,
        sector=sector, country=fund.get("country") or ("Deutschland" if sec["market"] == "de" else "USA"),
        evidence=SETUPS[sig.setup][3], comp_rank=comp, mom_rank=mom, factors=fz, sector_note=sector_note,
        warnings=warnings, expected_note=expected, entry_limit=round(entry_limit, 4), entry_max=round(entry_max, 4),
        entry_note=entry_note, tech=tech,
    )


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


def journal(conn: sqlite3.Connection, cands: list[Candidate]) -> None:
    today = date.today().isoformat()
    for c in cands:
        conn.execute("INSERT OR IGNORE INTO signal_journal (date, ticker, side, setup, horizon, entry, stop, tp1, score) "
                     "VALUES (?,?,?,?,?,?,?,?,?)", (today, c.ticker, c.side, c.setup, c.horizon, c.price, c.stop, c.tp1, c.score))
    conn.commit()


def evaluate_journal(conn: sqlite3.Connection) -> pd.DataFrame:
    """Wertet gespeicherte Signale aus, deren Horizont abgelaufen ist (Live-Trefferquote)."""
    rows = conn.execute("SELECT * FROM signal_journal WHERE resolved=0").fetchall()
    for r in rows:
        df = data.load_prices(conn, r["ticker"], r["date"])
        hz = config.horizon(r["horizon"])
        if len(df) < 2:
            continue
        window = df.iloc[1: hz["max_days"] + 2]
        if len(window) < hz["max_days"] + 1 and pd.Timestamp(r["date"]) > pd.Timestamp.today() - pd.Timedelta(days=hz["max_days"] * 1.5):
            continue
        entry = float(window["Open"].iloc[0])
        sign = 1 if r["side"] == "long" else -1
        result = None
        for _, bar in window.iterrows():
            if (sign == 1 and bar["Low"] <= r["stop"]) or (sign == -1 and bar["High"] >= r["stop"]):
                result = sign * (r["stop"] / entry - 1) * 100
                break
            if r["tp1"] and ((sign == 1 and bar["High"] >= r["tp1"]) or (sign == -1 and bar["Low"] <= r["tp1"])):
                result = sign * (r["tp1"] / entry - 1) * 100
                break
        if result is None:
            result = sign * (float(window["Close"].iloc[-1]) / entry - 1) * 100
        conn.execute("UPDATE signal_journal SET resolved=1, result_pct=? WHERE id=?", (result, r["id"]))
    conn.commit()
    df = pd.read_sql_query("SELECT * FROM signal_journal", conn)
    return df


@dataclass
class PositionCheck:
    position: dict
    price: float
    price_eur: float
    pnl_pct: float
    actions: list
    warnings: list[str]
    preview: dict | None = None


def check(conn: sqlite3.Connection, profile_name: str, with_news: bool = False, apply_stops: bool = True) -> list[PositionCheck]:
    """Prüft alle offenen Positionen: halten, Stop nachziehen oder verkaufen."""
    out = []
    positions = portfolio.open_positions(conn, profile_name)
    if not positions:
        return out
    markets = sorted({universe.ensure_security(conn, p["ticker"])["market"] for p in positions})
    ctx = build_context(conn, markets, [p["ticker"] for p in positions])
    for pos in positions:
        sec = universe.ensure_security(conn, pos["ticker"])
        got = ctx.loaded.get(pos["ticker"])
        if not got:
            out.append(PositionCheck(pos, float("nan"), float("nan"), 0.0, [], ["keine Kursdaten – 'daten update' ausführen"]))
            continue
        _sec, df, f = got
        price = float(df["Close"].iloc[-1])
        fx = data.fx_rate(conn, sec["currency"])
        sign = 1 if pos["side"] == "long" else -1
        pnl_pct = sign * (price * fx / (pos["entry_price"] * pos["fx_entry"]) - 1) * 100
        actions = check_position(pos, df, f)
        warnings: list[str] = []
        ranks = ctx.panel.last(pos["ticker"])
        hz_band = config.horizon(pos["horizon"]).get("rank_exit")
        rk = ranks["comp"] if hz_band else ranks["mom"]
        if rk is not None:
            band = hz_band or 0.5
            out_long = pos["side"] == "long" and pos["setup"] in ("momentum_trend", "pullback", "breakout") and rk < band
            out_short = pos["side"] == "short" and rk > 1 - band
            if (out_long or out_short) and hz_band:
                actions = [ExitCheck("verkaufen", f"Halteband verlassen: Composite-Rang {rk:.0%} (Grenze {band:.0%})",
                                     price=price)] + [a for a in actions if a.action != "halten"]
            elif out_long:
                warnings.append(f"Signal gekippt: Momentum-Rang nur noch {rk:.0%} – Verkauf erwägen")
            elif out_short:
                warnings.append(f"Signal gekippt: Momentum-Rang {rk:.0%} – Short schließen erwägen")
        st = ctx.states.get(sec["market"])
        if st and pos["side"] == "short" and st.rebound:
            warnings.append("Markt erholt sich nach Bärenmarkt: Shorts crashen in solchen Phasen oft – schließen erwägen")
        if st and pos["side"] == "short" and st.bull:
            warnings.append("Index wieder über MA200: Short-Regime vorbei")
        tko = takeover_pattern(df)
        if tko and pos["side"] == "long":
            warnings.append(tko + " – Restchance klein, Verkauf erwägen")
        e = news.earnings_within(conn, pos["ticker"], 5)
        if e:
            warnings.append(f"Quartalszahlen am {e}: Kurslücken-Risiko, Stop greift evtl. nicht "
                            f"({'vorher schließen' if pos['horizon'] == 'kurz' else 'halbieren erwägen'})")
        if with_news:
            veto, text = news.assess(news.fetch_news(conn, pos["ticker"]), pos["side"])
            if veto:
                warnings.append(f"Starke Gegen-News: {text}")
        if apply_stops:
            since = df[df.index >= pd.Timestamp(pos["entry_date"])]
            for a in actions:
                if a.action == "stop_nachziehen":
                    portfolio.update_stop(conn, pos["id"], a.new_stop,
                                          highest=float(since["High"].max()) if not since.empty else None,
                                          lowest=float(since["Low"].min()) if not since.empty else None)
        sell = next((a for a in actions if a.action in ("verkaufen", "teilverkauf")), None)
        preview = None
        if sell:
            sh = pos["shares"] / 2 if sell.action == "teilverkauf" else None
            preview = portfolio.preview_sell(conn, pos, sell.price or price, fx, sh)
        out.append(PositionCheck(pos, price, price * fx, round(pnl_pct, 2), actions, warnings, preview))
    return out
