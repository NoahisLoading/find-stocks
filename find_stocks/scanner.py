"""Scan: Kaufkandidaten (Long/Short) für ein Profil und Prüfung offener Positionen."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import backtest, config, data, fees, news, portfolio, universe
from .exits import ExitCheck, atr_col, calibrate_k, check_position, initial_levels
from .indicators import features
from .risk import class_allowed, risk_class, size_position
from .signals import SETUPS, Signal, cross_rank, detect_row, momentum_score, regime

HISTORY_DAYS = 900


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
    gross_pct: float        # Chance bis Ziel 1 (Mittel: bis 3R) in %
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


def _bench(conn: sqlite3.Connection, market: str) -> pd.DataFrame:
    return data.load_prices(conn, config.settings()["benchmarks"][market])


def _load(conn: sqlite3.Connection, ticker: str) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    start = (date.today() - timedelta(days=HISTORY_DAYS)).isoformat()
    df = data.load_prices(conn, ticker, start)
    if len(df) < config.settings()["min_history_days"]:
        return None
    return df, features(df)


def regimes(conn: sqlite3.Connection, markets: list[str]) -> dict[str, tuple[bool, str]]:
    s = config.settings()
    return {m: regime(_bench(conn, m), s["regime_ma"]) for m in markets}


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
    reg = regimes(conn, markets)
    info: dict = {"regime": reg, "dropped_backtest": 0, "dropped_risk": 0, "dropped_size": 0, "scanned": 0,
                  "backtest_available": bool(stats_map)}

    secs = [universe.ensure_security(conn, t) for t in tickers] if tickers else universe.load(conn, markets)
    loaded: dict[str, tuple[dict, pd.DataFrame, pd.DataFrame]] = {}
    mom: dict[str, dict[str, float]] = {m: {} for m in ("us", "de")}
    for sec in secs:
        got = _load(conn, sec["ticker"])
        if not got:
            continue
        df, f = got
        last = f.iloc[-1]
        fx = data.fx_rate(conn, sec["currency"])
        if last["close"] < s["min_price"] or not tickers and (last["turnover20"] or 0) * fx < s["min_avg_turnover_eur"]:
            continue
        loaded[sec["ticker"]] = (sec, df, f)
        mom[sec["market"]][sec["ticker"]] = float(momentum_score(f).iloc[-1])
    info["scanned"] = len(loaded)
    # Für Einzelprüfung: Rang gegen das ganze Universum berechnen, falls vorhanden
    ranks: dict[str, float] = {}
    for m in mom:
        universe_mom = dict(mom[m])
        if tickers:
            for sec in universe.load(conn, [m]):
                if sec["ticker"] not in universe_mom:
                    got = _load(conn, sec["ticker"])
                    if got:
                        universe_mom[sec["ticker"]] = float(momentum_score(got[1]).iloc[-1])
        ranks.update({k: v for k, v in cross_rank(universe_mom).items() if k in mom[m]})

    held = {p["ticker"] for p in portfolio.open_positions(conn, profile_name)}
    out: list[Candidate] = []
    for tk, (sec, df, f) in loaded.items():
        bull = reg[sec["market"]][0] if sec["market"] in reg else True
        sigs = detect_row(tk, f.iloc[-1], f.iloc[-2], ranks.get(tk), bull, allow_short_in_bull)
        cluster = news.recent_insider_cluster(conn, tk)
        if cluster and f.iloc[-1]["close"] > f.iloc[-1]["ma200"]:
            sigs.append(Signal(tk, "insider_cluster", "long", "swing", 70.0, [cluster]))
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
            cand = build_candidate(conn, prof, fm, sec, df, f, sig, hz, stats_map.get((sig.setup, hz)))
            if not class_allowed(cand.risk_class, max_risk):
                info["dropped_risk"] += 1
                continue
            if tk in held:
                cand.reasons.append("bereits im Depot")
            out.append(cand)

    # Pro Aktie nur das beste Setup, sortiert nach Score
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
    if not show_all:
        info["dropped_size"] = sum(1 for c in ranked if not c.sizing_ok)
    ranked = ranked[:top]
    journal(conn, ranked)
    return ranked, info


def build_candidate(conn: sqlite3.Connection, prof: dict, fm: fees.FeeModel, sec: dict, df: pd.DataFrame,
                    f: pd.DataFrame, sig: Signal, hz: str, stat: dict | None) -> Candidate:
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
    equity = prof["capital"] if prof["cash"] > prof["capital"] else max(prof["cash"], 0.0)
    total_equity = prof["cash"] + sum(p["shares"] * p["entry_price"] * p["fx_entry"]
                                      for p in portfolio.open_positions(conn, prof["name"]))
    sz = size_position(total_equity or equity, prof["cash"], price * fx, lv.stop * fx, prof["risk"], cls, fm,
                       gap_buffer_pct=gap / 2)
    days = hzc["max_days"]
    pos_val = sz.position_value if sz.position_value > 0 else max(fm.min_position(s["max_fee_pct_of_position"]), 100)
    costs = fees.trade_costs(fm, pos_val, turnover_eur, sec["market"], instrument, int(days * 1.45))
    # Ohne festes Ziel (Mittel): Chance = 2R als vorsichtige Annahme
    target = lv.tp1 if lv.tp1 is not None else (price + (2 if sig.side == "long" else -2) * lv.r)
    gross_pct = abs(target - price) / price * 100
    risk_pct = lv.r / price * 100
    net_pct = gross_pct - costs["pct"]
    crv = net_pct / (risk_pct + costs["pct"]) if risk_pct > 0 else 0.0
    score = sig.score
    if stat and stat["trades"] >= 30:
        score += max(-15.0, min(15.0, stat["avg_net_pct"] * 3)) + (5 if stat["t_stat"] >= 3 else 0)
    if earnings:
        score -= 5
    ko_barrier = None
    if instrument == "knockout":
        ko_barrier = lv.stop + atr + price * gap / 100  # Barriere jenseits des Stops + Puffer
    reasons = list(sig.reasons)
    if k_n:
        reasons.append(f"Stop {k:.1f}×ATR (an Aktie angepasst, n={k_n})")
    return Candidate(
        ticker=sec["ticker"], name=sec.get("name") or sec["ticker"], market=sec["market"], currency=sec["currency"],
        side=sig.side, setup=sig.setup, setup_text=SETUPS[sig.setup][2], horizon=hz, instrument=instrument,
        price=price, price_eur=price * fx, stop=lv.stop, tp1=lv.tp1, tp2=lv.tp2, k=k, k_samples=k_n,
        atr_pct=float(last["atr_pct"]), risk_class=cls, shares=sz.shares, position_eur=sz.position_value,
        risk_eur=sz.risk_eur, sizing_ok=sz.ok, sizing_note=sz.reason, costs_eur=costs["total"],
        costs_pct=costs["pct"], gross_pct=round(gross_pct, 2), net_pct=round(net_pct, 2), crv_net=round(crv, 2),
        score=round(score, 1), reasons=reasons, earnings=earnings, stats=stat, ko_barrier=ko_barrier,
        sector=sec.get("sector") or "",
    )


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
    # Momentum-Ränge für 'Signal gekippt'
    markets = sorted({universe.ensure_security(conn, p["ticker"])["market"] for p in positions})
    ranks: dict[str, float] = {}
    for m in markets:
        moms = {}
        for sec in universe.load(conn, [m]):
            got = _load(conn, sec["ticker"])
            if got:
                moms[sec["ticker"]] = float(momentum_score(got[1]).iloc[-1])
        ranks.update(cross_rank(moms))
    for pos in positions:
        sec = universe.ensure_security(conn, pos["ticker"])
        got = _load(conn, pos["ticker"])
        if not got:
            out.append(PositionCheck(pos, float("nan"), float("nan"), 0.0, [], ["keine Kursdaten – 'daten update' ausführen"]))
            continue
        df, f = got
        price = float(df["Close"].iloc[-1])
        fx = data.fx_rate(conn, sec["currency"])
        sign = 1 if pos["side"] == "long" else -1
        pnl_pct = sign * (price * fx / (pos["entry_price"] * pos["fx_entry"]) - 1) * 100
        actions = check_position(pos, df, f)
        warnings: list[str] = []
        rk = ranks.get(pos["ticker"])
        hz_band = config.horizon(pos["horizon"]).get("rank_exit")
        if rk is not None:
            band = hz_band or 0.5
            out_long = pos["side"] == "long" and pos["setup"] in ("momentum_trend", "pullback", "breakout") and rk < band
            out_short = pos["side"] == "short" and rk > 1 - band
            if (out_long or out_short) and hz_band:
                actions = [ExitCheck("verkaufen", f"Halteband verlassen: Momentum-Rang {rk:.0%} (Grenze {band:.0%})",
                                     price=price)] + [a for a in actions if a.action != "halten"]
            elif out_long:
                warnings.append(f"Signal gekippt: Momentum-Rang nur noch {rk:.0%} – Verkauf erwägen")
            elif out_short:
                warnings.append(f"Signal gekippt: Momentum-Rang {rk:.0%} – Short schließen erwägen")
        e = news.earnings_within(conn, pos["ticker"], 5)
        if e:
            warnings.append(f"Quartalszahlen am {e}: Kurslücken-Risiko, Stop greift evtl. nicht")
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
