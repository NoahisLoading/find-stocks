"""Depot-Simulation: Was wäre aus echtem Geld geworden, nach allen Kosten und Steuern, verglichen mit einem ETF?

Der Trade-Backtest (backtest.py) misst die Rendite je Trade. Für die Frage "Screener oder ETF-Sparplan" zählt aber,
was am Ende im Depot liegt. Diese Simulation spielt die Backtest-Trades mit einem kleinen Depot nach, so wie es
bei Trade Republic laufen würde:

- Startkapital (Standard: Profil-Kapital), höchstens `slots` Positionen gleichzeitig, an jedem Tag die Signale mit
  dem höchsten Score zuerst, je Position ein gleicher Anteil am Depot (wächst und schrumpft mit dem Depot)
- nur ganze Stücke (TR: Stop-Order nur für ganze Stücke), zu teure Aktien fallen weg
- Gebühr je Order laut Tarif (TR Bestpreis 1 €), Spread je Aktie nach Liquidität, halb beim Kauf, halb beim Verkauf
- US-Aktien in Euro: Kauf und Verkauf zum jeweiligen Euro-Dollar-Kurs (Währungsgewinne und -verluste zählen mit)
- Abgeltungsteuer 25 % + Soli (+ Kirchensteuer laut Profil) bei jedem Verkauf, Sparer-Pauschbetrag je Jahr,
  Aktien-Verlusttopf mit Vortrag, Erstattung bei Verlusten im selben Jahr (tax.apply, wie im echten Depot)
- am Ende: offene Positionen zum letzten Kurs verkauft und versteuert

Maßstab: dasselbe Startkapital am ersten Tag in den Welt-ETF (vergleich.etf_buy_hold), mit Vorabpauschale und
Steuer beim Verkauf am Ende. Der ETF hat dabei einen echten Vorteil, den der Trade-Backtest nicht sieht: Er
zahlt fast keine Steuer bis zum Verkauf (Steuerstundung) und nur auf 70 % des Gewinns (Teilfreistellung).

Grenzen: Depotwert zwischen Kauf und Verkauf wird monatlich mit Schlusskursen bewertet (für den größten Rückgang).
Teilverkäufe am Ziel werden als ein Verkauf zum Durchschnittskurs gerechnet.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import backtest, fees, tax, vergleich
from .backtest import TradeResult


@dataclass
class DepotConfig:
    capital: float = 1600.0
    slots: int = 3
    allowance: float = 1000.0
    church_tax: float = 0.0
    with_tax: bool = True
    with_costs: bool = True
    whole_shares: bool = True
    max_fee_pct: float = 1.0      # wie im Scan: Position nur, wenn Kauf + Verkauf höchstens 1 % kosten
    size_fn: object = None        # Experiment (Runde 13): Faktor auf die Platzgröße je Kauftag, None = 1
    trade_size_fn: object = None  # Experiment (Runde 24): Anteil am Depot je Trade (statt 1 / slots), None = aus
    allow_fn: object = None       # Experiment (Runde 29): allow_fn(trade, gehaltene Ticker, Tag) -> bool
    hedge: object = None          # Experiment (Runde 29): Absicherungs-Konto, siehe runde29.Hedge


def pick_trades(results: list[TradeResult], stats_map: dict | None = None) -> list[TradeResult]:
    """Die Trades, die der Live-Scan gemeldet hätte: nur Long (Shorts gehen bei TR nur über Knock-outs), je Setup
    der Horizont, den der Scan wählt (bester Horizont laut Backtest, sonst der Standard des Setups), und keine
    Setups, die im Backtest nach Kosten verlieren."""
    stats_map = stats_map or {}
    out = []
    for r in results:
        if r.side != "long":
            continue
        hz = backtest.best_horizon(stats_map, r.setup) or r.sig_horizon or r.horizon
        if r.horizon != hz or backtest.setup_usable(stats_map, r.setup, hz) is False:
            continue
        out.append(r)
    return out


def stats_from_table(table: pd.DataFrame) -> dict:
    return {(r["setup"], r["horizon"]): r for r in table.to_dict("records")} if table is not None and len(table) else {}


def _fx_factor(fx, market: str, day, ticker: str = "") -> float:
    """Euro je Einheit Handelswährung (US: 1 / EURUSD).

    fx: entweder die EUR/USD-Reihe (bisher, nur Dollar-Werte werden umgerechnet) oder ein dict Währung -> Reihe
    (data.fx_book), dann gilt die Währung der Aktie nach ihrer Börsen-Endung (London in Pence, Tokio in Yen ...)."""
    from . import markets
    if not isinstance(fx, dict):   # bisheriger Aufruf: nur der Markt "us" ist in Dollar
        cur = "USD" if market == "us" else "EUR"
        s = fx
    else:
        cur = markets.currency_of(ticker) if ticker else ("USD" if market == "us" else "EUR")
        s = fx.get(cur)
    if cur in ("EUR", ""):
        return 1.0
    if s is None or s.empty:
        return 1.0 if not isinstance(fx, dict) else markets.approx_eur(cur)
    v = s.asof(pd.Timestamp(day))
    if not np.isfinite(v):
        v = s.iloc[0]
    return 1.0 / float(v)


def simulate(results: list[TradeResult], closes: dict[str, pd.Series], fx: pd.Series, fm: fees.FeeModel,
             cfg: DepotConfig, etf: pd.Series | None = None, rng: np.random.Generator | None = None) -> dict:
    """rng: statt nach Score zufällig unter den Signalen des Tages wählen (für die Streuung über viele Läufe)."""
    trades = [r for r in results if r.entry_day is not None and r.exit_day is not None and np.isfinite(r.entry_px)
              and r.entry_px > 0]
    if not trades:
        return {"trades": 0}
    by_day: dict[pd.Timestamp, list[TradeResult]] = {}
    for r in trades:
        by_day.setdefault(pd.Timestamp(r.entry_day), []).append(r)
    start = min(by_day)
    end = max(pd.Timestamp(r.exit_day) for r in trades)
    month_ends = list(pd.date_range(start, end, freq="BME"))
    days = sorted(set(by_day) | {pd.Timestamp(r.exit_day) for r in trades} | set(month_ends) | {end})
    hg = cfg.hedge
    if hg is not None:   # Absicherung braucht jeden Handelstag
        days = sorted(set(days) | {d for d in hg.x.index if start <= d <= end})
    hedge_open = 0.0      # aufgelaufener, noch nicht abgerechneter Gewinn/Verlust der Absicherung
    hedge_h, hedge_v = 0.0, None
    hedge_log = {"kosten": 0.0, "ergebnis": 0.0, "steuer": 0.0, "tage_aktiv": 0, "tage": 0}
    min_pos = fm.min_position(cfg.max_fee_pct) if cfg.with_costs else 0.0

    cash = cfg.capital
    open_pos: list[dict] = []
    states: dict[int, dict] = {}
    pots = {"stock_loss_pot": 0.0, "general_loss_pot": 0.0}
    yearly: dict[int, dict] = {}
    monthly: dict[pd.Timestamp, float] = {}
    skipped = {"kein_platz": 0, "zu_teuer": 0, "zu_klein": 0, "regel": 0}
    taken = 0

    def year_row(y):
        return yearly.setdefault(y, {"year": y, "tax": 0.0, "fees": 0.0, "spread": 0.0, "trades": 0, "wins": 0})

    def tstate(y):
        if y not in states:
            states[y] = {"profile": "sim", "year": y, "allowance_used": 0.0, **pots,
                         "tax_paid": 0.0, "taxed_stock_base": 0.0, "taxed_other_base": 0.0}
        return states[y]

    def close_position(p: dict, day: pd.Timestamp, px_local: float) -> float:
        nonlocal cash
        f = _fx_factor(fx, p["market"], day, p["ticker"])
        value = p["shares"] * px_local * f
        sp = value * p["spread"] / 200 if cfg.with_costs else 0.0
        fee = fm.order_fee(value) if cfg.with_costs else 0.0
        proceeds = value - sp - fee
        pnl = proceeds - p["basis"]
        t = 0.0
        if cfg.with_tax:
            st = tstate(day.year)
            t = tax.apply(st, pnl, True, cfg.allowance, cfg.church_tax).tax
            pots.update(stock_loss_pot=st["stock_loss_pot"], general_loss_pot=st["general_loss_pot"])
        row = year_row(day.year)
        row["tax"] += t
        row["fees"] += fee
        row["spread"] += sp
        row["trades"] += 1
        row["wins"] += int(pnl > 0)
        cash += proceeds - t
        return pnl

    def mark(day: pd.Timestamp) -> float:
        v = cash + hedge_open
        for p in open_pos:
            s = closes.get(p["ticker"])
            px = s.asof(day) if s is not None and len(s) else np.nan
            if not np.isfinite(px):
                px = p["entry_px"]
            v += p["shares"] * px * _fx_factor(fx, p["market"], day, p["ticker"])
        return v

    for d in days:
        # 1. Verkäufe
        for p in [p for p in open_pos if p["exit_day"] <= d]:
            open_pos.remove(p)
            close_position(p, p["exit_day"], p["exit_px"])
        # 2. Käufe: freie Plätze mit den besten Signalen des Tages
        cands = by_day.get(d, [])
        if rng is not None:
            cands = [cands[i] for i in rng.permutation(len(cands))]
        else:
            cands = sorted(cands, key=lambda r: -(r.score if np.isfinite(r.score) else -1e9))
        held = {p["ticker"] for p in open_pos}
        for r in cands:
            if r.ticker in held:
                continue
            if len(open_pos) >= cfg.slots:
                skipped["kein_platz"] += 1
                continue
            if cfg.allow_fn is not None and not cfg.allow_fn(r, [p["ticker"] for p in open_pos], d):
                skipped["regel"] += 1
                continue
            equity = cash + sum(p["basis"] for p in open_pos)
            if cfg.trade_size_fn is not None:
                alloc = min(cash, equity * cfg.trade_size_fn(r))
            else:
                alloc = min(cash, equity / cfg.slots * (cfg.size_fn(d) if cfg.size_fn is not None else 1.0))
            if alloc < min_pos or alloc <= 0:
                skipped["zu_klein"] += 1
                continue
            f = _fx_factor(fx, r.market, d, r.ticker)
            px_eur = r.entry_px * f
            sp_pct = r.spread_pct if np.isfinite(r.spread_pct) else 0.2
            unit = px_eur * (1 + (sp_pct / 200 if cfg.with_costs else 0.0))
            fee = fm.order_fee(alloc) if cfg.with_costs else 0.0
            shares = (alloc - fee) / unit
            if cfg.whole_shares:
                shares = math.floor(shares)
            if shares <= 0:
                skipped["zu_teuer"] += 1
                continue
            fee = fm.order_fee(shares * px_eur) if cfg.with_costs else 0.0
            basis = shares * unit + fee
            if basis > cash + 1e-9:
                skipped["zu_teuer"] += 1
                continue
            cash -= basis
            row = year_row(d.year)
            row["fees"] += fee
            row["spread"] += shares * (unit - px_eur)
            open_pos.append({"ticker": r.ticker, "market": r.market, "shares": shares, "entry_px": r.entry_px,
                             "exit_px": r.entry_px * (1 + r.gross_pct / 100), "exit_day": pd.Timestamp(r.exit_day),
                             "basis": basis, "spread": sp_pct})
            held.add(r.ticker)
            taken += 1
        if hg is not None:
            # Ergebnis des Tages auf die gestern festgelegte Quote, dann neue Quote für morgen
            if hedge_v is not None and hedge_h > 0:
                hedge_open += hedge_h * hedge_v * float(hg.x.get(d, 0.0))
                hedge_log["tage_aktiv"] += 1
            hedge_log["tage"] += 1
            v_now = mark(d)
            h_new = float(hg.h.asof(d)) if len(hg.h) else 0.0
            h_new = h_new if np.isfinite(h_new) else 0.0
            if abs(h_new - hedge_h) > 1e-9 and cfg.with_costs:
                c = abs(h_new - hedge_h) * v_now * hg.trade_cost_pct / 100 + fm.order_fee(abs(h_new - hedge_h) * v_now)
                hedge_open -= c
                hedge_log["kosten"] += c
            hedge_h, hedge_v = h_new, mark(d)
            if d in month_ends or d == end:   # monatlich abrechnen, als Termingeschäft versteuern
                t = 0.0
                if cfg.with_tax and abs(hedge_open) > 1e-9:
                    st = tstate(d.year)
                    t = tax.apply(st, hedge_open, False, cfg.allowance, cfg.church_tax).tax
                    pots.update(stock_loss_pot=st["stock_loss_pot"], general_loss_pot=st["general_loss_pot"])
                    year_row(d.year)["tax"] += t
                hedge_log["ergebnis"] += hedge_open
                hedge_log["steuer"] += t
                cash += hedge_open - t
                hedge_open = 0.0
        if d in month_ends or d == end:
            monthly[d] = mark(d)
    pre_tax_end = mark(end)
    # Am Ende alles verkaufen (mit Steuer), damit der Vergleich mit dem ETF fair ist
    for p in list(open_pos):
        open_pos.remove(p)
        s = closes.get(p["ticker"])
        px = s.asof(end) if s is not None and len(s) else p["entry_px"]
        close_position(p, end, px if np.isfinite(px) else p["entry_px"])
    final = cash
    m = pd.Series(monthly).sort_index()
    years_n = max((end - start).days / 365.25, 1e-9)
    out = {
        "start": str(start.date()), "end": str(end.date()), "years": round(years_n, 1), "capital": cfg.capital,
        "slots": cfg.slots, "trades": taken, "skipped": skipped,
        "final_pre_tax": pre_tax_end, "final_after_tax": final,
        "cagr_after_tax": (final / cfg.capital) ** (1 / years_n) * 100 - 100 if final > 0 else -100.0,
        "max_drawdown_pct": _max_dd(m), "sharpe": _sharpe(m),
        "tax_total": sum(r["tax"] for r in yearly.values()), "fees_total": sum(r["fees"] for r in yearly.values()),
        "spread_total": sum(r["spread"] for r in yearly.values()),
        "hedge": hedge_log if hg is not None else None,
        "win_rate": (sum(r["wins"] for r in yearly.values()) / max(sum(r["trades"] for r in yearly.values()), 1) * 100),
    }
    ye = m.groupby(m.index.year).last() if len(m) else pd.Series(dtype=float)
    rows = []
    prev = cfg.capital
    etf_res = None
    if etf is not None and not etf.empty:
        etf_res = vergleich.etf_buy_hold(etf, cfg.capital, start, end, cfg.allowance, cfg.church_tax,
                                         with_tax=cfg.with_tax, with_costs=cfg.with_costs)
        e_final = etf_res["final_after_tax"]
        out.update({"etf_final_pre_tax": etf_res["final_pre_tax"], "etf_final_after_tax": e_final,
                    "etf_cagr_after_tax": (e_final / cfg.capital) ** (1 / years_n) * 100 - 100,
                    "etf_max_drawdown_pct": _max_dd(etf_res["monthly"]),
                    "etf_sharpe": _sharpe(etf_res["monthly"]), "etf_tax_total": etf_res["tax_paid"]})
    e_prev = cfg.capital
    for y in sorted(set(ye.index) | set(yearly)):
        v = float(ye.get(y, np.nan))
        row = {**yearly.get(y, {"year": y, "tax": 0.0, "fees": 0.0, "spread": 0.0, "trades": 0, "wins": 0}),
               "value": v, "ret_pct": (v / prev - 1) * 100 if np.isfinite(v) and prev else None}
        if etf_res and y in etf_res["years"]:
            ev = float(etf_res["years"][y])
            row.update(etf_value=ev, etf_ret_pct=(ev / e_prev - 1) * 100)
            e_prev = ev
        rows.append(row)
        if np.isfinite(v):
            prev = v
    out["yearly"] = rows
    return out


def _sharpe(series: pd.Series) -> float | None:
    """Sharpe aus Monatsschlüssen, ohne Abzug eines Zinses (gleicher Maßstab für Depot und ETF), p. a."""
    if series is None or len(series) < 13:
        return None
    r = series.astype(float).pct_change().dropna()
    sd = float(r.std(ddof=1))
    return float(r.mean() / sd * np.sqrt(12)) if sd > 0 else None


def _max_dd(series: pd.Series) -> float | None:
    if series is None or len(series) < 2:
        return None
    s = series.astype(float)
    return float((s / s.cummax() - 1).min() * 100)


def run_all(results: list[TradeResult], closes: dict[str, pd.Series], fx: pd.Series, fm: fees.FeeModel,
            cfg: DepotConfig, etf: pd.Series | None, stats_map: dict | None = None, runs: int = 100) -> dict:
    """Realistische Simulation plus dieselbe ohne Steuern und ohne Kosten, damit man sieht, was beides kostet."""
    picked = pick_trades(results, stats_map)
    real = simulate(picked, closes, fx, fm, cfg, etf)
    if not real.get("trades"):
        return real
    no_tax = simulate(picked, closes, fx, fm, DepotConfig(**{**cfg.__dict__, "with_tax": False}), etf)
    ideal = simulate(picked, closes, fx, fm, DepotConfig(**{**cfg.__dict__, "with_tax": False, "with_costs": False,
                                                           "whole_shares": False}), etf)
    real["ohne_steuer_final"] = no_tax["final_after_tax"]
    real["ohne_steuer_cagr"] = no_tax["cagr_after_tax"]
    real["etf_ohne_steuer_final"] = no_tax.get("etf_final_after_tax")
    real["ideal_final"] = ideal["final_after_tax"]
    real["ideal_cagr"] = ideal["cagr_after_tax"]
    real["setups"] = sorted({f"{r.setup}/{r.horizon}" for r in picked})
    real["streuung"] = spread_runs(picked, closes, fx, fm, cfg, etf, runs, real.get("etf_cagr_after_tax"))
    return real


def spread_runs(picked: list[TradeResult], closes, fx, fm, cfg: DepotConfig, etf, runs: int = 100,
                etf_cagr: float | None = None) -> dict | None:
    """Mit nur 3 Plätzen entscheiden wenige Trades über das Ergebnis: Welche der vielen gleichwertigen Signale
    eines Tages man nimmt, ist praktisch Zufall (der Score sagt im Backtest nichts voraus). Deshalb viele Läufe
    mit zufälliger Auswahl: Median und Spannweite sagen mehr als ein einzelner Lauf."""
    if runs <= 0:
        return None
    rng = np.random.default_rng(7)
    cagr, dd, sh = [], [], []
    for _ in range(runs):
        r = simulate(picked, closes, fx, fm, cfg, None, rng)
        cagr.append(r["cagr_after_tax"])
        dd.append(r["max_drawdown_pct"] if r["max_drawdown_pct"] is not None else np.nan)
        sh.append(r.get("sharpe") if r.get("sharpe") is not None else np.nan)
    c = np.array(cagr)
    out = {"runs": runs, "cagr_p10": float(np.percentile(c, 10)), "cagr_median": float(np.median(c)),
           "cagr_p90": float(np.percentile(c, 90)), "dd_median": float(np.nanmedian(dd)),
           "sharpe_median": float(np.nanmedian(sh)) if np.isfinite(sh).any() else None}
    if etf_cagr is not None:
        out["beat_etf_pct"] = float((c > etf_cagr).mean() * 100)
    return out
