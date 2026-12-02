"""Dynamische Klumpenlimits: wie viele Positionen, je Sektor, je Land, Korrelation und Gesamtrisiko.

Die Limits passen sich der Marktlage an, weil Korrelationen in Stressphasen steigen und
Diversifikation dann weniger schützt:

Marktstufe je Land (Index):   bull_calm   = über MA200 und ruhig
                              bull_nervous = über MA200, aber nervös oder Erholung nach Bärenmarkt
                              bear        = unter MA200
Zinsen/Kredit (macro.py): Kreditstress oder inverse Zinskurve -> eine Stufe vorsichtiger.

- Max. Positionen  = Basis nach Kapital × positions_factor[Stufe]
- Gesamtrisiko     = Profil-Grenze (4/6/8 %) × open_risk_factor[Stufe]
- je Sektor        = sector_base (+1 starker Sektor bei ruhigem Markt, −1 schwacher Sektor, nervöser
                     Markt oder zinsempfindlicher Sektor bei steigenden Zinsen; min. 1)
- je Land (Long)   = market_max_share[Stufe des Landes] × max. Positionen
- Korrelation      = 60-Tage-Korrelation zu jeder bestehenden/neuen Position höchstens max_corr
                     (ruhig 0,80, nervös 0,70)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import config

LEVELS = ["bull_calm", "bull_nervous", "bear"]
LEVEL_TEXT = {"bull_calm": "Bulle, ruhig", "bull_nervous": "Bulle, nervös", "bear": "Bär"}


def base_positions(capital: float) -> int:
    """Kapitalprofil aus der Recherche: unter 250 € eine Position, bis 1.000 € drei, usw."""
    if capital < 250:
        return 1
    if capital < 1000:
        return 3
    if capital < 5000:
        return 5
    if capital < 25000:
        return config.settings().get("max_open_positions", 8)
    return 10


def risk_bucket(risk_setting: str) -> str:
    try:
        r = float(risk_setting)
    except (TypeError, ValueError):
        r = float(config.settings()["default_risk_pct"])
    if r <= 0.5:
        return "conservative"
    if r <= 1.0:
        return "balanced"
    return "offensive"


def level_of(state, macro_caution: bool = False) -> str:
    lvl = "bear" if not state.bull else ("bull_nervous" if (state.nervous or state.rebound) else "bull_calm")
    if macro_caution and lvl != "bear":
        lvl = LEVELS[LEVELS.index(lvl) + 1]
    return lvl


@dataclass
class LimitContext:
    level: str
    market_levels: dict[str, str]
    max_positions: int
    open_risk_cap_eur: float
    open_risk_cap_pct: float
    sector_limits: dict[str, int]
    market_share: dict[str, float]
    max_corr: float
    notes: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lv = ", ".join(f"{m.upper()} {LEVEL_TEXT[v]}" for m, v in self.market_levels.items())
        sec = ", ".join(f"{s} {n}" for s, n in sorted(self.sector_limits.items()) if n != config.settings()["limits"]["sector_base"])
        txt = (f"Limits ({lv}): max. {self.max_positions} Positionen, Gesamtrisiko max. {self.open_risk_cap_pct:.1f} %, "
               f"Korrelation max. {self.max_corr:.2f}, je Sektor {config.settings()['limits']['sector_base']}")
        if sec:
            txt += f" (abweichend: {sec})"
        return txt


def context(prof: dict, equity: float, states: dict, macro_state=None, sector_table: pd.DataFrame | None = None,
            rate_betas: dict[str, float] | None = None) -> LimitContext:
    s = config.settings()
    lim = s["limits"]
    caution = bool(macro_state and macro_state.available and macro_state.caution)
    mlevels = {m: level_of(st, caution) for m, st in states.items()}
    worst = max(mlevels.values(), key=LEVELS.index) if mlevels else "bull_calm"
    nervous = worst != "bull_calm"
    notes = []
    if caution:
        notes.extend(macro_state.notes[:2])
    max_pos = max(1, math.floor(base_positions(prof["capital"]) * lim["positions_factor"][worst] + 0.5))
    risk_cap_pct = s["max_open_risk_pct"][risk_bucket(prof["risk"])] * lim["open_risk_factor"][worst]

    # Sektorlimits
    sector_limits: dict[str, int] = {}
    sectors = set()
    if sector_table is not None and not sector_table.empty:
        sectors = {sec for _m, sec in sector_table.index}
    rate_sensitive = set()
    if macro_state is not None and macro_state.available and macro_state.rates_rising and rate_betas:
        thr = s.get("macro", {}).get("rate_sensitive_beta", -1.0)
        by_sector: dict[str, list[float]] = {}
        for key, b in rate_betas.items():
            by_sector.setdefault(key.split("|", 1)[1], []).append(b)
        rate_sensitive = {sec for sec, bs in by_sector.items() if np.mean(bs) < thr}
        if rate_sensitive:
            notes.append("Zinsen steigen: enger begrenzt " + ", ".join(sorted(rate_sensitive)))
    for sec in sectors:
        rows = sector_table[sector_table.index.get_level_values(1) == sec]
        rank = float(rows["rank"].mean()) if "rank" in rows else 0.5
        above = rows["above_ma200"].dropna()
        strong = rank >= 2 / 3 and len(above) and bool(above.all())
        weak = rank <= 1 / 3 or (len(above) and not bool(above.any()))
        n = lim["sector_base"]
        if strong and not nervous:
            n += lim["sector_strong_bonus"]
        # Bärenmarkt: alle Sektoren enger. Nur nervös: starke Sektoren behalten das Basislimit.
        if weak or worst == "bear" or (nervous and not strong) or sec in rate_sensitive:
            n -= lim["sector_weak_malus"]
        sector_limits[sec] = max(1, n)
    share = {m: lim["market_max_share"][lv] for m, lv in mlevels.items()}
    max_corr = lim["max_corr"]["nervous" if nervous else "calm"]
    return LimitContext(worst, mlevels, max_pos, equity * risk_cap_pct / 100, risk_cap_pct, sector_limits, share,
                        max_corr, notes)


def _corr(a: pd.Series | None, b: pd.Series | None) -> float | None:
    if a is None or b is None:
        return None
    df = pd.concat([a, b], axis=1).dropna().iloc[-60:]
    if len(df) < 30:
        return None
    c = df.iloc[:, 0].corr(df.iloc[:, 1])
    return float(c) if np.isfinite(c) else None


def open_risk_eur(positions: list[dict], fx: dict[str, float]) -> float:
    """Summe des Verlusts bis zum Stop über alle offenen Positionen (0, wenn Stop schon im Gewinn)."""
    total = 0.0
    for p in positions:
        sign = 1 if p["side"] == "long" else -1
        dist = sign * (p["entry_price"] - (p["stop"] or p["entry_price"]))
        total += max(dist, 0.0) * p["shares"] * fx.get(p["ticker"], p.get("fx_entry") or 1.0)
    return total


def apply(cands: list, held: list[dict], ctx: LimitContext, returns: dict[str, pd.Series],
          sector_of: dict[str, str], market_of: dict[str, str], held_risk_eur: float) -> None:
    """Markiert Kandidaten, die ein Limit reißen (sizing_ok=False mit Begründung). Reihenfolge = Rangfolge."""
    accepted: list[str] = [p["ticker"] for p in held]
    sec_count: dict[str, int] = {}
    mkt_long: dict[str, int] = {}
    for p in held:
        sec = sector_of.get(p["ticker"]) or "?"
        sec_count[sec] = sec_count.get(sec, 0) + 1
        if p["side"] == "long":
            m = market_of.get(p["ticker"], "us")
            mkt_long[m] = mkt_long.get(m, 0) + 1
    risk = held_risk_eur
    held_set = set(accepted)
    for c in cands:
        if c.ticker in held_set:
            # Schon im Depot: kein zweiter Kauf über den Scanner (Klumpen und doppeltes Risiko)
            if c.sizing_ok:
                c.sizing_ok = False
                c.sizing_note = "bereits im Depot"
            continue
        if not c.sizing_ok:
            continue
        why = None
        sec = c.sector or "?"
        if len(accepted) >= ctx.max_positions:
            why = f"Positionslimit {ctx.max_positions} erreicht ({LEVEL_TEXT[ctx.level]})"
        elif sec != "?" and sec_count.get(sec, 0) >= ctx.sector_limits.get(sec, config.settings()["limits"]["sector_base"]):
            why = f"Sektorlimit {sec}: {sec_count.get(sec, 0)} von {ctx.sector_limits.get(sec)}"
        elif c.side == "long" and (mkt_long.get(c.market, 0) + 1) > max(1, math.floor(ctx.market_share.get(c.market, 1.0) * ctx.max_positions + 0.5)):
            why = f"Länderlimit {c.market.upper()} ({ctx.market_share.get(c.market, 1.0):.0%} der Positionen)"
        elif risk + c.risk_eur > ctx.open_risk_cap_eur + 1e-6:
            why = f"Gesamtrisiko wäre {risk + c.risk_eur:.0f} € > {ctx.open_risk_cap_eur:.0f} € ({ctx.open_risk_cap_pct:.1f} %)"
        else:
            for other in accepted:
                rho = _corr(returns.get(c.ticker), returns.get(other))
                if rho is not None and rho > ctx.max_corr:
                    why = f"korreliert {rho:.2f} mit {other} (max. {ctx.max_corr:.2f})"
                    break
        if why:
            c.sizing_ok = False
            c.sizing_note = why
            continue
        accepted.append(c.ticker)
        sec_count[sec] = sec_count.get(sec, 0) + 1
        if c.side == "long":
            mkt_long[c.market] = mkt_long.get(c.market, 0) + 1
        risk += c.risk_eur
