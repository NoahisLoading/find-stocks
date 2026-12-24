"""Dynamische Klumpenlimits: wie viele Positionen, je Sektor, je Land, Korrelation und Gesamtrisiko.

Die Limits passen sich der Marktlage an, weil Korrelationen in Stressphasen steigen und
Diversifikation dann weniger schützt:

Marktstufe je Land (Index):   bull_calm   = über MA200 und ruhig
                              bull_nervous = über MA200, aber nervös oder Erholung nach Bärenmarkt
                              bear        = unter MA200
Zinsen/Kredit (macro.py): Kreditstress oder inverse Zinskurve -> eine Stufe vorsichtiger.

Alle Limits hängen an der Depotgröße und passen zusammen (Depotplan):
- Mindestposition  = Gebühren ≤ 1 % (TR: 200 €)
- Risiko je Trade  = "auto": 1–2 % je nach Depot (risk.auto_risk_pct), sonst Profilwert
- Gesamtrisiko     = Profil-Grenze (4/6/8 %, "auto" gleitend 6–8 %) × open_risk_factor[Stufe]
- Max. Positionen  = kleinster Wert aus
                       Basis nach Depot × positions_factor[Stufe],
                       Depot / Mindestposition (so viele passen überhaupt hinein),
                       Gesamtrisiko / Risiko einer Mindestposition mit typischem Stop (nur wenn die
                       Mindestposition mehr riskiert als der Risikowert je Trade, also bei kleinen Depots)
- Kleines Depot    = ab 900 € 4, ab 1.100 € 5 Positionen (Runde 35, Noahs Entscheid vom 24. 12. 2026). Dafür darf das
                     Gesamtrisiko bis zu Positionen × Mindestposition × weiter Stop (15 %) steigen, bei TR 120 oder
                     150 €, also höchstens rund 13,6 % des Depots. Das höhere Risiko gibt es nur für mehr Aktien
                     (LimitContext.risk_cap), und auch diese Grenze sinkt mit der Marktstufe. Als Marktstufe zählt
                     hier die schwächere aus USA und Deutschland statt der schwächsten aller 15 Märkte. Je Sektor
                     höchstens die Hälfte der Positionen, abgerundet (2 von 5). Gilt nicht fürs Papier-Profil
                     (autopilot) und nicht fürs Signal-Journal, damit die laufenden Vorwärtstests gleich bleiben.
- je Sektor        = 1 bis 3 Positionen, 2 ab 4 Positionen (+1 starker Sektor bei ruhigem Markt, −1 schwacher
                     Sektor, nervöser Markt oder zinsempfindlicher Sektor bei steigenden Zinsen;
                     min. 1, höchstens die Hälfte der Positionen)
- je Land (Long)   = market_max_share[Stufe des Landes] × max. Positionen; bei 1–2 Positionen kein Länderlimit
- Korrelation      = 60-Tage-Korrelation zu jeder bestehenden/neuen Position höchstens max_corr
                     (ruhig 0,80, nervös 0,70)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import config
from . import fees as fees_mod
from .markets import ORIGINAL
from .risk import auto_risk_pct, min_position_eur, open_risk_pct

LEVELS = ["bull_calm", "bull_nervous", "bear"]
LEVEL_TEXT = {"bull_calm": "Aufwärtstrend, ruhig", "bull_nervous": "Aufwärtstrend, nervös", "bear": "Abwärtstrend"}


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


def small_depot(equity: float, fm) -> tuple[int, float] | None:
    """Kleines Depot: (Positionen im ruhigen Markt, Risiko je Position in Euro) oder None, wenn die Regel nicht greift.

    Mehr Aktien statt höchstens 2 bis 3: In Runde 35 war der größte Rückgang mit 5 Plätzen kleiner als mit 3, bei
    ähnlicher Rendite. Das Euro-Risiko ist fest, sein Anteil sinkt also von selbst, wenn das Depot wächst.
    """
    cfg = config.settings()["limits"].get("small_depot") or {}
    goal = max((int(n) for ab, n in (cfg.get("positions") or {}).items() if equity >= float(ab)), default=0)
    if not goal or equity >= float(cfg.get("below_eur", 5000)):
        return None
    p_ref = fm.min_position(config.settings()["max_fee_pct_of_position"])   # 1 % Gebühren, TR: 200 €
    if goal * p_ref > equity:
        return None     # teurer Broker: so viele Positionen passen nicht hinein
    return goal, p_ref * float(cfg.get("wide_stop_pct", 15.0)) / 100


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
    sector_base: int = 2
    plan: dict = field(default_factory=dict)
    open_risk_base_eur: float | None = None   # kleines Depot: Grenze ohne die Regel für kleine Depots
    slot_risk_eur: float = 0.0                # kleines Depot: so viel Risiko bringt jede Position mit

    def risk_cap(self, n: int) -> float:
        """Erlaubtes Gesamtrisiko in Euro bei n Positionen. Im kleinen Depot gibt es das höhere Risiko nur für mehr
        Aktien, nicht für wenige große."""
        if self.open_risk_base_eur is None:
            return self.open_risk_cap_eur
        return min(self.open_risk_cap_eur, max(self.open_risk_base_eur, n * self.slot_risk_eur))

    def summary(self) -> str:
        lv = ", ".join(f"{m.upper()} {LEVEL_TEXT[v]}" for m, v in self.market_levels.items())
        sec = ", ".join(f"{s} {n}" for s, n in sorted(self.sector_limits.items()) if n != self.sector_base)
        txt = (f"Limits ({lv}): max. {self.max_positions} Positionen, Gesamtrisiko max. {self.open_risk_cap_pct:.1f} %, "
               f"Korrelation max. {self.max_corr:.2f}, je Sektor {self.sector_base}")
        if sec:
            txt += f" (abweichend: {sec})"
        if self.plan.get("text"):
            txt = self.plan["text"] + " " + txt
        return txt


def _fee_model(prof: dict):
    try:
        return fees_mod.model(prof.get("broker") or "tr", prof.get("tariff") or "bestpreis")
    except ValueError:
        return fees_mod.model("tr", "bestpreis")


def _de(v: float, d: int = 0) -> str:
    return f"{v:,.{d}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def typical_stop_pct(pairs, default: float = 10.0) -> float:
    """Median-Abstand Kurs–Stop in % aus (Kurs, Stop)-Paaren; ohne Daten `default`."""
    d = [abs(px - st) / px * 100 for px, st in pairs if px and st and px > 0 and abs(px - st) > 0]
    return float(np.median(d)) if d else default


def context(prof: dict, equity: float, states: dict, macro_state=None, sector_table: pd.DataFrame | None = None,
            rate_betas: dict[str, float] | None = None, fm=None, typ_stop_pct: float | None = None,
            small_rule: bool = True) -> LimitContext:
    """small_rule=False rechnet ohne die Regel für kleine Depots (Papier-Profil immer, Signal-Journal)."""
    s = config.settings()
    lim = s["limits"]
    caution = bool(macro_state and macro_state.available and macro_state.caution)
    mlevels = {m: level_of(st, caution) for m, st in states.items()}
    fm = fm or _fee_model(prof)
    eq = max(float(equity or 0.0), 0.0) or float(prof.get("capital") or 0.0)
    small = small_depot(eq, fm) if small_rule and not prof.get("autopilot") else None
    # Kleines Depot: USA und Deutschland zählen. Unter allen 15 Märkten steht fast immer einer unter seiner
    # 200-Tage-Linie, dann gälte dauerhaft die Stufe „Bär“ und die vierte und fünfte Aktie gäbe es nie.
    core = [mlevels[m] for m in ORIGINAL if m in mlevels] if small else []
    worst = max(core or mlevels.values(), key=LEVELS.index) if mlevels else "bull_calm"
    nervous = worst != "bull_calm"
    notes = []
    if caution:
        notes.extend(macro_state.notes[:2])
        notes.append("Diese Zins-/Kredit-Vorsicht ist nicht getestet; in Runde 11 schützten Zinskurve und "
                     "Kreditaufschlag allein nicht vor Rückgängen.")
    # Depotplan: alle Limits aus Depotgröße, Gebühren und Risiko ableiten, damit sie sich nicht widersprechen
    acct = float(prof.get("capital") or eq)
    p_min = min_position_eur(fm, acct)
    if prof.get("risk") == "auto":
        r_trade = auto_risk_pct(eq, fm, acct)
    else:
        try:
            r_trade = float(prof.get("risk"))
        except (TypeError, ValueError):
            r_trade = float(s["default_risk_pct"])
    risk_cap_pct = open_risk_pct(prof.get("risk"), eq, fm, acct) * lim["open_risk_factor"][worst]
    cap_eur = eq * risk_cap_pct / 100
    d = float(typ_stop_pct) if typ_stop_pct and typ_stop_pct > 0 else 10.0
    base_eur = None
    if small:
        small_eur = small[0] * small[1] * lim["open_risk_factor"][worst]
        if small_eur > cap_eur + 1e-9:
            base_eur, cap_eur, risk_cap_pct = cap_eur, small_eur, small_eur / eq * 100
    n_base = max(1, math.floor((small[0] if small else base_positions(eq)) * lim["positions_factor"][worst] + 0.5))
    n_money = max(1, math.floor(eq / p_min + 1e-9)) if p_min > 0 else n_base
    min_pos_risk = p_min * d / 100
    min_binds = min_pos_risk > eq * r_trade / 100 + 1e-9
    n_risk = max(1, math.floor(cap_eur / max(min_pos_risk, eq * r_trade / 100, 1e-9) + 1e-9))
    max_pos = min(n_base, n_money, n_risk if min_binds else n_base)
    eff_r = max(r_trade, min_pos_risk / eq * 100) if eq > 0 else r_trade
    plan = {"equity": round(eq, 2), "min_position": round(p_min, 2), "risk_trade_pct": round(r_trade, 2),
            "typ_stop_pct": round(d, 1), "min_pos_risk_eur": round(min_pos_risk, 2), "eff_risk_pct": round(eff_r, 2),
            "n_base": n_base, "n_money": n_money, "n_risk": n_risk if min_binds else None, "small": bool(min_binds),
            "binding": ("Gesamtrisiko" if min_binds and max_pos == n_risk and n_risk < min(n_base, n_money) else
                        "Depot / Mindestposition" if max_pos == n_money and n_money < n_base else
                        "Marktlage" if nervous else "Depotgröße")}
    plan["text"] = (f"Depot {_de(eq)} €: bis {max_pos} Positionen ab {_de(p_min)} €, Risiko je Trade ca. "
                    f"{_de(eff_r, 1)} %.")
    if base_eur is not None:
        plan["tradeoff"] = (f"Kleines Depot: Für bessere Streuung sind bis zu {max_pos} Positionen ab {_de(p_min)} € "
                            f"erlaubt. Greifen alle Stops, kostet das bis zu {_de(risk_cap_pct, 1)} % des Depots "
                            f"({_de(cap_eur)} €), bei Kurslücken über den Stop hinaus auch mehr.")
        notes.append(plan["tradeoff"])
    elif min_binds:
        plan["tradeoff"] = (f"Kleines Depot: Eine Mindestposition von {_de(p_min)} € mit typischem Stop "
                            f"{_de(d, 0)} % riskiert {_de(min_pos_risk)} € ({_de(eff_r, 1)} % des Depots), mehr als die "
                            f"üblichen {_de(r_trade, 1)} %. Damit das Gesamtrisiko bei {_de(risk_cap_pct, 1)} % "
                            f"({_de(cap_eur)} €) bleibt, passen nur {max_pos} Position{'en' if max_pos != 1 else ''}. "
                            "Weniger Streuung, jeder einzelne Verlust wiegt schwerer.")
        notes.append(plan["tradeoff"])

    # Sektorlimits: bei 1–3 Positionen 1 je Sektor, sonst sector_base (2)
    sector_base = 1 if max_pos <= 3 else int(lim["sector_base"])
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
        n = sector_base
        if strong and not nervous:
            n += lim["sector_strong_bonus"]
        # Bärenmarkt: alle Sektoren enger. Nur nervös: starke Sektoren behalten das Basislimit.
        if weak or worst == "bear" or (nervous and not strong) or sec in rate_sensitive:
            n -= lim["sector_weak_malus"]
        half = max_pos // 2 if small else math.ceil(max_pos / 2)   # kleines Depot: nie 3 von 5 in einem Sektor
        sector_limits[sec] = max(1, min(n, half))
    if max_pos <= 2:
        # Mit 1–2 Positionen erzwingt ein Länderlimit nur eine zufällige Auswahl, keine echte Streuung
        share = {m: 1.0 for m in mlevels}
    else:
        share = {m: lim["market_max_share"][lv] for m, lv in mlevels.items()}
    max_corr = lim["max_corr"]["nervous" if nervous else "calm"]
    return LimitContext(worst, mlevels, max_pos, cap_eur, risk_cap_pct, sector_limits, share,
                        max_corr, notes, sector_base, plan, base_eur, small[1] if base_eur is not None else 0.0)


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
            eq = ctx.plan.get("equity")
            why = (f"Depot voll: {len(accepted)} von {ctx.max_positions} Positionen"
                   + (f" (bei {_de(eq)} €, {LEVEL_TEXT[ctx.level]})" if eq else f" ({LEVEL_TEXT[ctx.level]})"))
        elif sec != "?" and sec_count.get(sec, 0) >= ctx.sector_limits.get(sec, ctx.sector_base):
            why = f"Sektorlimit {sec}: {sec_count.get(sec, 0)} von {ctx.sector_limits.get(sec)}"
        elif c.side == "long" and (mkt_long.get(c.market, 0) + 1) > max(1, math.floor(ctx.market_share.get(c.market, 1.0) * ctx.max_positions + 0.5)):
            why = f"Länderlimit {c.market.upper()} ({ctx.market_share.get(c.market, 1.0):.0%} der Positionen)"
        elif risk + c.risk_eur > (cap := ctx.risk_cap(len(accepted) + 1)) + 1e-6:
            why = f"Gesamtrisiko wäre {risk + c.risk_eur:.0f} € > {cap:.0f} €"
            why += (f" bei {len(accepted) + 1} Positionen" if cap < ctx.open_risk_cap_eur - 1e-6
                    else f" ({ctx.open_risk_cap_pct:.1f} %)")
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
