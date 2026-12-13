"""Runde 25: Faktor-Momentum, den zuletzt starken Faktor halten (Vorab-Karte in docs/experimente.md).

Baut auf den Daten von Runde 16 auf (Ken French Developed + echte Xetra-ETFs). Kein Internet nötig.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from . import runde16 as r16
from . import tax
from .vergleich import basiszins

FAKTOREN = {   # Kürzel -> Runde-16-Variante (für Stellvertreter-Spalte und Abschläge)
    "scv": "F1_scv", "value": "F2_value", "mom": "F3_momentum", "quality": "F4_quality",
}
ECHT = {"scv": ["ZPRV.DE", "ZPRX.DE"], "value": ["IS3S.DE"], "mom": ["IS3R.DE"], "quality": ["IS3Q.DE"]}
VARIANTEN = {
    "R1_top1": "höchste 12-Monats-Rendite, monatlich",
    "R2_top1_welt": "wie R1, nur wenn besser als Welt, sonst Welt",
    "R3_positiv": "alle Faktoren über der Welt gleich verteilt, sonst Welt",
    "R4_top1_quartal": "wie R1, nur zum Quartalsende",
}
SPREAD = 0.001     # je umgeschichtetem Euro
ORDER_EUR = 1.0    # je Order beim Wechsel (Sparplan)
LOOKBACK = 12


# ------------------------------------------------------------------ Daten

def netto_proxies(p: pd.DataFrame, start: str = "1990-07-01") -> pd.DataFrame:
    """Monatsrenditen nach TER und Umsetzungsabschlag: Spalte w (Welt) und je Faktor."""
    out = {"w": p["dev_welt"] - r16.TER_WELT / 1200}
    for k, var in FAKTOREN.items():
        _, col, _, ter, abschlag = r16.VARIANTEN[var]
        out[k] = p[col] - (ter + abschlag) / 1200
    df = pd.DataFrame(out).dropna()
    return df[df.index >= pd.Timestamp(start)]


def echte_etfs(kurse: dict[str, pd.Series]) -> pd.DataFrame:
    out = {"w": r16.welt_echt(kurse)}
    for k, tks in ECHT.items():
        out[k] = pd.concat([r16.monatlich(kurse[t]) for t in tks], axis=1).dropna().mean(axis=1)
    return pd.DataFrame(out).dropna()


# ------------------------------------------------------------------ Regeln

def ziele(r: pd.DataFrame, variante: str) -> pd.DataFrame:
    """Gewichte des Rotationsteils je Monat (Zeile t = gehalten im Monat t, Signal aus t-12..t-1)."""
    fak = [c for c in r.columns if c != "w"]
    mom = (1 + r).rolling(LOOKBACK).apply(np.prod, raw=True) - 1
    sig = mom.shift(1)   # nur Vergangenheit
    rows = []
    prev = None
    for d, s in sig.iterrows():
        if s.isna().any():
            rows.append(None)
            continue
        if variante == "R4_top1_quartal" and prev is not None and d.month not in (1, 4, 7, 10):
            rows.append(prev)
            continue
        w = dict.fromkeys(r.columns, 0.0)
        best = s[fak].idxmax()
        if variante in ("R1_top1", "R4_top1_quartal"):
            w[best] = 1.0
        elif variante == "R2_top1_welt":
            w[best if s[best] > s["w"] else "w"] = 1.0
        elif variante == "R3_positiv":
            gut = [f for f in fak if s[f] > s["w"]]
            for f in gut or ["w"]:
                w[f] = 1.0 / len(gut or ["w"])
        else:
            raise ValueError(variante)
        prev = w
        rows.append(w)
    idx = [d for d, x in zip(sig.index, rows) if x is not None]
    return pd.DataFrame([x for x in rows if x is not None], index=idx)


def rotation_returns(r: pd.DataFrame, z: pd.DataFrame) -> tuple[pd.Series, float]:
    """Zeitgewichtete Rendite des Rotationsteils nach Spread, und Wechsel pro Jahr."""
    rr = r.loc[z.index]
    gross = (rr * z).sum(axis=1)
    umschicht = z.diff().clip(lower=0).sum(axis=1).fillna(0.0)
    net = gross - umschicht * SPREAD * 2   # verkaufen + kaufen
    wechsel = float((umschicht > 1e-9).sum()) / (len(z) / 12)
    return net, wechsel


# ------------------------------------------------------------------ Sparplan mit Wechseln

def sparplan_rotation(r: pd.DataFrame, z: pd.DataFrame, anteil: float = r16.ANTEIL,
                      rate: float = r16.RATE) -> dict:
    """Sparplan: (1-anteil) in Welt-Kern, anteil in den Rotationsteil nach z. Verlässt ein Fonds den Rotationsteil,
    wird er ganz verkauft (Steuer aus dem Erlös), der Rest geht in die neuen Fonds. Vorabpauschale wie Runde 16."""
    rr = r.loc[z.index]
    keys = ["kern"] + [f"rot_{c}" for c in r.columns]
    src = {"kern": "w", **{f"rot_{c}": c for c in r.columns}}
    val = dict.fromkeys(keys, 0.0)
    cost = dict.fromkeys(keys, 0.0)
    vap_taxed = dict.fromkeys(keys, 0.0)
    start_val = dict.fromkeys(keys, 0.0)
    paid = dict.fromkeys(keys, 0.0)
    state: dict = {}
    tax_paid = 0.0
    vap_tax = 0.0
    flows: list[float] = []
    orders = 0

    def st(y):
        if state.get("year") != y:
            pots = {k: state.get(k, 0.0) for k in ("stock_loss_pot", "general_loss_pot")}
            state.clear()
            state.update({"profile": "r25", "year": y, "allowance_used": 0.0, "tax_paid": 0.0,
                          "taxed_stock_base": 0.0, "taxed_other_base": 0.0, **pots})
        return state

    def buy(k, amount):
        val[k] += amount
        cost[k] += amount
        paid[k] += amount

    for i, (d, row) in enumerate(rr.iterrows()):
        if i == 0 or d.year != rr.index[i - 1].year:
            for k in keys:
                start_val[k], paid[k] = val[k], 0.0
        tw = z.loc[d]
        # 1. Wechsel: Fonds ohne Zielgewicht ganz verkaufen
        erloes = 0.0
        for c in r.columns:
            k = f"rot_{c}"
            if val[k] > 0 and tw[c] <= 0:
                brutto = val[k] * (1 - SPREAD) - ORDER_EUR
                g = brutto - cost[k] - vap_taxed[k]
                res = tax.apply(st(d.year), tax.taxable_part(g, "etf"), False, r16.FREIBETRAG)
                tax_paid += res.tax
                erloes += brutto - res.tax
                val[k] = cost[k] = vap_taxed[k] = start_val[k] = paid[k] = 0.0
                orders += 1
        if erloes > 0:
            ziel = [c for c in r.columns if tw[c] > 0]
            for c in ziel:
                buy(f"rot_{c}", erloes * tw[c] * (1 - SPREAD) - ORDER_EUR)
                orders += 1
        # 2. Sparrate
        if anteil < 1:
            buy("kern", rate * (1 - anteil))
        for c in r.columns:
            if tw[c] > 0:
                buy(f"rot_{c}", rate * anteil * tw[c])
        flows.append(-rate)
        # 3. Rendite
        for k in keys:
            val[k] *= 1 + row[src[k]]
        # 4. Vorabpauschale
        if d.month == 12 and i < len(rr) - 1:
            zins = basiszins(d.year)
            for k in keys:
                gain = val[k] - start_val[k] - paid[k]
                vap = max(0.0, min(start_val[k] * zins / 100 * 0.7, gain))
                if vap > 0:
                    res = tax.apply(st(d.year + 1), tax.taxable_part(vap, "etf"), False, r16.FREIBETRAG)
                    tax_paid += res.tax
                    vap_tax += res.tax
                    vap_taxed[k] += vap
    gross = sum(val.values())
    gain = sum(val[k] - cost[k] - vap_taxed[k] for k in keys)
    res = tax.apply(st(rr.index[-1].year), tax.taxable_part(gain, "etf"), False, r16.FREIBETRAG)
    tax_paid += res.tax
    # Steuer auf die Vorabpauschale ging vom Konto ab (wie r16.sparplan); Steuer auf Wechsel-Verkäufe ist schon
    # aus dem wieder angelegten Erlös heraus.
    net = gross - res.tax - vap_tax
    flows.append(net)
    return {"irr": r16.irr(flows), "endwert": net, "steuer": tax_paid, "orders": orders}


# ------------------------------------------------------------------ Bewertung

def bewerte(r: pd.DataFrame, variante: str, anteil: float = r16.ANTEIL) -> dict:
    z = ziele(r, variante)
    rot, wechsel = rotation_returns(r, z)
    rw = r.loc[z.index, "w"]
    mix = (1 - anteil) * rw + anteil * rot
    h1, h2 = mix.index < r16.HAELFTE, mix.index >= r16.HAELFTE
    sp_w = r16.sparplan({"w": rw}, {"w": 1.0})
    sp_m = sparplan_rotation(r, z, anteil)
    haelften = {}
    if h1.any() and h2.any():
        haelften = {"h1_vorsprung": r16.cagr(mix[h1]) - r16.cagr(rw[h1]),
                    "h2_vorsprung": r16.cagr(mix[h2]) - r16.cagr(rw[h2])}
    anteile = {f"anteil_{c}": float((z[c] > 0).mean() * 100) for c in z.columns}
    return {"variante": variante, "von": str(z.index[0].date())[:7], "bis": str(z.index[-1].date())[:7],
            "rot_minus_welt_pa": float((rot - rw).mean() * 1200), "t": r16.tstat(rot - rw),
            "welt_cagr": r16.cagr(rw), "rot_cagr": r16.cagr(rot), "mix_cagr": r16.cagr(mix), **haelften,
            "welt_dd": r16.maxdd(rw), "mix_dd": r16.maxdd(mix), "rot_dd": r16.maxdd(rot),
            "sparplan_welt": sp_w["irr"], "sparplan_mix": sp_m["irr"], "wechsel_pa": wechsel,
            "orders": sp_m["orders"], **anteile}


def fest_vergleich(r: pd.DataFrame, von: pd.Timestamp) -> list[dict]:
    """Nur berichtet: feste 20-%-Beimischung je Faktor im selben Zeitraum."""
    out = []
    d = r[r.index >= von]
    for c in [c for c in r.columns if c != "w"]:
        mix = (1 - r16.ANTEIL) * d["w"] + r16.ANTEIL * d[c]
        sp = r16.sparplan({"w": d["w"], "f": d[c]}, {"w": 1 - r16.ANTEIL, "f": r16.ANTEIL})
        out.append({"fest": c, "mix_cagr": r16.cagr(mix), "welt_cagr": r16.cagr(d["w"]), "sparplan_mix": sp["irr"]})
    return out


def urteil(a: dict, b: dict) -> tuple[list[bool], str]:
    k = [a["t"] > 2, a.get("h1_vorsprung", -1) > 0 and a.get("h2_vorsprung", -1) > 0,
         a["sparplan_mix"] > a["sparplan_welt"], a["mix_dd"] >= a["welt_dd"] - 2,
         b["sparplan_mix"] >= b["sparplan_welt"] - 0.5]
    if all(k):
        return k, "besteht"
    if all(k[:4]):
        return k, "Kandidat (echte ETFs widersprechen)"
    return k, "nicht bestanden"


def rechnen(ordner: Path, csv: Path | None = None) -> dict:
    p = r16.proxies(ordner)
    r = netto_proxies(p)
    kurse, _ = r16.lade_kurse(ordner)
    e = echte_etfs(kurse)
    res: dict = {"proxy": [], "echt": [], "voll": [], "fest": []}
    for var in VARIANTEN:
        a = bewerte(r, var)
        b = bewerte(e, var)
        k, u = urteil(a, b)
        a.update({"kriterien": "".join("✓" if x else "✗" for x in k), "urteil": u})
        res["proxy"].append(a)
        res["echt"].append(b)
        v = bewerte(r, var, anteil=1.0)
        res["voll"].append({"variante": var, "rot_cagr": v["rot_cagr"], "welt_cagr": v["welt_cagr"],
                            "rot_dd": v["rot_dd"], "sparplan_rot": v["sparplan_mix"], "sparplan_welt": v["sparplan_welt"]})
    von = ziele(r, "R1_top1").index[0]
    res["fest"] = fest_vergleich(r, von)
    if csv:
        csv.mkdir(parents=True, exist_ok=True)
        for key, rows in res.items():
            pd.DataFrame(rows).to_csv(csv / f"runde25-{key}.csv", index=False)
    return res


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde25")
    ap.add_argument("--ordner", required=True, help="Datenordner aus Runde 16 (runde16 laden)")
    ap.add_argument("--csv")
    args = ap.parse_args(argv)
    res = rechnen(Path(args.ordner), Path(args.csv) if args.csv else None)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    for key, rows in res.items():
        print(f"\n== {key}")
        print(pd.DataFrame(rows).round(2).to_string(index=False))


if __name__ == "__main__":
    main()
