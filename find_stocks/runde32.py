"""Runde 32: Gehebelter ETF mit Trendfilter (10-Monats-Linie) gegen den ungehebelten Welt-/US-ETF, nach Steuern.

Vorab-Karte: docs/experimente.md, Runde 32. Nutzt die Daten aus Runde 16 (Ken French täglich ab 1926, SPY ab 1993).
Aufruf: python -m find_stocks.runde32 --ordner DATEN [--csv ORDNER] [--sma 10]
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from . import runde16 as r16
from . import runde26 as r26
from . import tax
from .vergleich import basiszins

RATE = 50.0
JAHRE_A, JAHRE_B = 30, 20
SMA = 10
SWITCH_COST = 0.001       # 0,1 % des umgeschichteten Betrags (Spread/Handel)
ST_RATE = tax.combined_rate(0.0)
VARIANTEN = {
    "K0_ohne": "1x, nie verkaufen (Kontrolle)",
    "H3_haelfte": "halb 1x, halb 2x, nie verkaufen (Runde 26, Referenz)",
    "T1_1x_trend": "1x über der 10-Monats-Linie, sonst Tagesgeld",
    "L1_2x_trend": "2x über der 10-Monats-Linie, sonst Tagesgeld",
    "L2_2x_oder_1x": "2x über der 10-Monats-Linie, sonst 1x",
}


def monate_aus_tagen(d: pd.DataFrame) -> pd.DataFrame:
    """d: Spalten r (Tagesrendite Markt), rf (Tagesrendite risikofrei). -> Monatsrenditen x1, x2, rf."""
    x1 = d["r"] - r26.TER_1X / 100 / 252
    x2 = 2 * d["r"] - (d["rf"] + r26.FIN_SPREAD / 100 / 252) - r26.TER_2X / 100 / 252
    m = pd.DataFrame({"x1": x1, "x2": x2, "rf": d["rf"]})
    m = (1 + m).groupby(m.index.to_period("M")).prod() - 1
    m.index = m.index.to_timestamp("M")
    return m


def reihe_a(ordner: Path) -> pd.DataFrame:
    rows = []
    for ln in (ordner / "F-F_Research_Data_Factors_daily.csv").read_text(errors="ignore").splitlines():
        c = [x.strip() for x in ln.split(",")]
        if len(c) >= 5 and len(c[0]) == 8 and c[0].isdigit():
            rows.append((c[0], float(c[1]), float(c[4])))
    d = pd.DataFrame(rows, columns=["d", "m", "rf"])
    d.index = pd.to_datetime(d.pop("d"), format="%Y%m%d")
    d = d / 100
    return monate_aus_tagen(pd.DataFrame({"r": d["m"] + d["rf"], "rf": d["rf"]}))


def reihe_b(ordner: Path) -> pd.DataFrame:
    df = pd.read_csv(ordner / "etf_kurse.csv.gz", parse_dates=["date"])
    df["date"] = pd.to_datetime(df["date"], utc=True).dt.tz_localize(None).dt.normalize()
    s = df[df.ticker == "SPY"].set_index("date")["adjclose"].dropna().sort_index()
    s = s[~s.index.duplicated(keep="last")]
    d = s.pct_change().dropna()
    ra = reihe_a(ordner)["rf"]
    rf_d = ra.reindex(d.index.to_period("M").to_timestamp("M"), method="ffill").values / 21
    rf_d = pd.Series(np.nan_to_num(rf_d, nan=float(ra.iloc[-1]) / 21), index=d.index)
    return monate_aus_tagen(pd.DataFrame({"r": d, "rf": rf_d})).iloc[1:-1]


def ziel(var: str, ueber: bool) -> dict[str, float]:
    """Zielgewichte der Anlage je Variante und Signal (ueber = Index über seiner Linie)."""
    if var == "K0_ohne":
        return {"x1": 1.0}
    if var == "H3_haelfte":
        return {"x1": 0.5, "x2": 0.5}
    if var == "T1_1x_trend":
        return {"x1": 1.0} if ueber else {"cash": 1.0}
    if var == "L1_2x_trend":
        return {"x2": 1.0} if ueber else {"cash": 1.0}
    if var == "L2_2x_oder_1x":
        return {"x2": 1.0} if ueber else {"x1": 1.0}
    raise KeyError(var)


KEYS = ("x1", "x2", "cash")


def sparplan(r: pd.DataFrame, var: str, rate: float = RATE, sma: int = SMA) -> dict:
    """Monatlicher Sparplan. Neue Rate und Umschichtung nach Zielgewichten; Umschichtung nur bei trendgesteuerten
    Varianten (Verkauf realisiert Gewinn: Teilfreistellung 30 % bei Fonds, Freibetrag, Verlusttöpfe).
    Tagesgeld: Zins nach Abgeltungsteuer laufend (ohne Freibetrag, vorsichtig). Vorabpauschale je Fonds wie Runde 26."""
    val = dict.fromkeys(KEYS, 0.0)
    cost = dict.fromkeys(KEYS, 0.0)
    vapt = dict.fromkeys(KEYS, 0.0)
    start_val = dict.fromkeys(KEYS, 0.0)
    flow = dict.fromkeys(KEYS, 0.0)      # Zuflüsse minus Verkäufe im Jahr
    state: dict = {}
    tax_paid = 0.0
    peak, dd = 0.0, 0.0
    arr = r[["x1", "x2", "rf"]].to_numpy()
    idx = r.index
    n = len(r)
    px = (1 + r["x1"]).cumprod().to_numpy()
    trend = var in ("T1_1x_trend", "L1_2x_trend", "L2_2x_oder_1x")
    ueber = True
    switches = 0

    def st(y):
        if state.get("year") != y:
            pots = {k: state.get(k, 0.0) for k in ("stock_loss_pot", "general_loss_pot")}
            state.clear()
            state.update({"profile": "r32", "year": y, "allowance_used": 0.0, "tax_paid": 0.0,
                          "taxed_stock_base": 0.0, "taxed_other_base": 0.0, **pots})
        return state

    for i in range(n):
        d = idx[i]
        if i == 0 or d.year != idx[i - 1].year:
            for k in KEYS:
                start_val[k], flow[k] = val[k], 0.0
        # Rate nach aktuellem Ziel
        for k, w in ziel(var, ueber).items():
            val[k] += rate * w
            cost[k] += rate * w
            flow[k] += rate * w
        # Monatsrendite
        for k, j in (("x1", 0), ("x2", 1)):
            val[k] *= 1 + arr[i, j]
        if val["cash"] > 0:
            g = val["cash"] * arr[i, 2]
            t = g * ST_RATE
            val["cash"] += g - t
            cost["cash"] += g - t
            tax_paid += t
        tot = sum(val.values())
        peak = max(peak, tot)
        if peak > 0:
            dd = min(dd, tot / peak - 1)
        # Vorabpauschale im Dezember
        if d.month == 12 and i < n - 1:
            z = basiszins(d.year)
            if z > 0:
                for k in ("x1", "x2"):
                    gain = val[k] - start_val[k] - flow[k]
                    vap = max(0.0, min(start_val[k] * z / 100 * 0.7, gain))
                    if vap > 0:
                        res = tax.apply(st(d.year + 1), tax.taxable_part(vap, "etf"), False, r16.FREIBETRAG)
                        tax_paid += res.tax
                        vapt[k] += vap
        # Signal am Monatsende, wirksam ab nächstem Monat
        if trend and i >= sma:
            neu = bool(px[i] > px[i - sma:i].mean())
            if neu != ueber:
                ueber = neu
                switches += 1
                want = ziel(var, ueber)
                for k in KEYS:
                    if k in want or val[k] <= 0:
                        continue
                    amt = val[k]
                    if k == "cash":
                        pnl = 0.0
                    else:
                        pnl = amt * (1 - SWITCH_COST) - cost[k] - vapt[k]
                        res = tax.apply(st(d.year), tax.taxable_part(pnl, "etf"), False, r16.FREIBETRAG)
                        tax_paid += res.tax
                    # Erlös (nach Spread und Steuer) in die Zielanlage; bei mehreren Zielen nur ein Ziel nötig
                    proceeds = amt * (1 - SWITCH_COST) - (res.tax if k != "cash" else 0.0)
                    tk = next(iter(want))
                    val[k], cost[k], vapt[k] = 0.0, 0.0, 0.0
                    val[tk] += proceeds
                    cost[tk] += proceeds
                    flow[k] -= amt
                    flow[tk] += proceeds
    gross = sum(val.values())
    gain = sum(val[k] - cost[k] - vapt[k] for k in ("x1", "x2"))
    res = tax.apply(st(idx[-1].year), tax.taxable_part(gain, "etf"), False, r16.FREIBETRAG)
    net = gross - tax_paid - res.tax
    flows = [-rate] * n + [net]
    return {"endwert": net, "irr": r16.irr(flows), "dd": dd * 100, "wechsel": switches, "eingezahlt": rate * n,
            "steuer": tax_paid + res.tax}


def bewerte(r: pd.DataFrame, jahre: int, sma: int = SMA, varianten=VARIANTEN):
    n = jahre * 12
    rows = []
    for i in range(0, len(r) - n + 1):
        win = r.iloc[i:i + n]
        for v in varianten:
            rows.append({"start": win.index[0], "variante": v, **sparplan(win, v, sma=sma)})
    df = pd.DataFrame(rows)
    base = df[df.variante == "K0_ohne"].set_index("start")["endwert"]
    out = []
    for v in varianten:
        g = df[df.variante == v].set_index("start")
        rel = g["endwert"] / base.reindex(g.index)
        h = g.index.year <= 1960 if g.index.year.min() < 1950 else g.index.year <= g.index.year.min() + (g.index.year.max() - g.index.year.min()) // 2
        out.append({"variante": v, "fenster": len(g), "median": g["endwert"].median(), "q05": g["endwert"].quantile(.05),
                    "min": g["endwert"].min(), "median_irr": g["irr"].median(), "median_dd": g["dd"].median(),
                    "min_dd": g["dd"].min(), "wechsel": g["wechsel"].median(), "steuer_med": g["steuer"].median(),
                    "vor_k0_pct": (rel > 1.0001).mean() * 100,
                    "h1_vs_k0": (g["endwert"][h].median() / base.reindex(g.index)[h].median() - 1) * 100,
                    "h2_vs_k0": (g["endwert"][~h].median() / base.reindex(g.index)[~h].median() - 1) * 100})
    s = pd.DataFrame(out).set_index("variante")
    s["median_vs_k0"] = (s["median"] / s.loc["K0_ohne", "median"] - 1) * 100
    s["q05_vs_k0"] = (s["q05"] / s.loc["K0_ohne", "q05"] - 1) * 100
    return s, df


def urteil(a: pd.Series, k0a: pd.Series, b: pd.Series) -> tuple[str, str]:
    k = [a["median_vs_k0"] >= 10, a["q05_vs_k0"] >= 0, a["h1_vs_k0"] > 0 and a["h2_vs_k0"] > 0,
         a["median_dd"] >= k0a["median_dd"] - 10, b["median_vs_k0"] > 0 and b["q05_vs_k0"] >= -10]
    s = "".join("✓" if x else "✗" for x in k)
    return s, "besteht" if all(k) else "nicht bestanden"


def main_e(o: Path) -> None:
    ra, rb = reihe_a(o), reihe_b(o)
    for lab, l in (("E1 6/8/10/12", (6, 8, 10, 12)), ("E2 6..12", tuple(range(6, 13))), ("E3 3/6/9/12", (3, 6, 9, 12))):
        print(lab, "A", {k: round(float(v), 1) for k, v in bewerte_e(ra, JAHRE_A, l).items()})
        print(lab, "B", {k: round(float(v), 1) for k, v in bewerte_e(rb, JAHRE_B, l).items()})


def main(argv=None):
    import sys
    if argv is None and "--ensemble" in sys.argv:
        main_e(Path(sys.argv[sys.argv.index("--ordner") + 1]))
        return
    ap = argparse.ArgumentParser()
    ap.add_argument("--ordner", required=True)
    ap.add_argument("--csv")
    ap.add_argument("--sma", type=int, default=SMA)
    a = ap.parse_args(argv)
    o = Path(a.ordner)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    ra, rb = reihe_a(o), reihe_b(o)
    sa, da = bewerte(ra, JAHRE_A, a.sma)
    sb, db = bewerte(rb, JAHRE_B, a.sma)
    print("== A: USA 1926-2026 täglich, 30-J-Fenster, SMA", a.sma)
    print(sa.round(1).to_string())
    print("== B: SPY 1993-2026, 20-J-Fenster")
    print(sb.round(1).to_string())
    for v in VARIANTEN:
        if v in ("K0_ohne", "H3_haelfte"):
            continue
        print(v, *urteil(sa.loc[v], sa.loc["K0_ohne"], sb.loc[v]))
    print("H3 (Referenz)", *urteil(sa.loc["H3_haelfte"], sa.loc["K0_ohne"], sb.loc["H3_haelfte"]))
    if a.csv:
        c = Path(a.csv)
        c.mkdir(parents=True, exist_ok=True)
        sa.to_csv(c / "a.csv"); sb.to_csv(c / "b.csv"); da.to_csv(c / "a_fenster.csv"); db.to_csv(c / "b_fenster.csv")


if __name__ == "__main__":
    main()


# ---------------------------------------------------------------- Runde 32b: Linien-Ensemble (vorab festgelegt)
LINIEN = (6, 8, 10, 12)


def anteil(px: np.ndarray, i: int, linien=LINIEN) -> float:
    """Anteil der Linien, über denen der Index am Monatsende i liegt (0..1)."""
    ok = [px[i] > px[i - s:i].mean() for s in linien if i >= s]
    return float(np.mean(ok)) if ok else 1.0


def sparplan_e(r: pd.DataFrame, hebel: str = "x2", linien=LINIEN, rate: float = RATE, fb: str = "cash", lz: float = 0.0, band: float = 0.0) -> dict:
    """Ensemble: Anteil f im Hebel-ETF (f = Anteil der Linien über dem Kurs), Rest Tagesgeld. Monatsende:
    Übergewicht wird verkauft (Gewinn anteilig, Steuer wie sonst), Erlös in das Untergewicht."""
    val = dict.fromkeys(KEYS, 0.0)
    cost = dict.fromkeys(KEYS, 0.0)
    vapt = dict.fromkeys(KEYS, 0.0)
    start_val = dict.fromkeys(KEYS, 0.0)
    flow = dict.fromkeys(KEYS, 0.0)
    state: dict = {}
    tax_paid = 0.0
    peak, dd = 0.0, 0.0
    arr = r[["x1", "x2", "rf"]].to_numpy()
    fbarr = r[fb].to_numpy() if fb != "cash" else None
    idx = r.index
    n = len(r)
    px = (1 + r["x1"]).cumprod().to_numpy()
    f = 1.0
    umsatz = 0.0

    def st(y):
        if state.get("year") != y:
            pots = {k: state.get(k, 0.0) for k in ("stock_loss_pot", "general_loss_pot")}
            state.clear()
            state.update({"profile": "r32e", "year": y, "allowance_used": 0.0, "tax_paid": 0.0,
                          "taxed_stock_base": 0.0, "taxed_other_base": 0.0, **pots})
        return state

    for i in range(n):
        d = idx[i]
        if i == 0 or d.year != idx[i - 1].year:
            for k in KEYS:
                start_val[k], flow[k] = val[k], 0.0
        for k, w in ((hebel, f), ("cash", 1 - f)):
            val[k] += rate * w
            cost[k] += rate * w
            flow[k] += rate * w
        for k, j in (("x1", 0), ("x2", 1)):
            val[k] *= 1 + arr[i, j]
        if fb != "cash":      # Ausweichanlage Gold/Anleihe: Rendite wird erst beim Verkauf versteuert
            val["cash"] *= 1 + fbarr[i]
        elif val["cash"] > 0:
            g = val["cash"] * arr[i, 2]
            t = g * ST_RATE
            val["cash"] += g - t
            cost["cash"] += g - t
            tax_paid += t
        tot = sum(val.values())
        peak = max(peak, tot)
        if peak > 0:
            dd = min(dd, tot / peak - 1)
        if d.month == 12 and i < n - 1:
            z = basiszins(d.year)
            if z > 0:
                for k in ("x1", "x2"):
                    gain = val[k] - start_val[k] - flow[k]
                    vap = max(0.0, min(start_val[k] * z / 100 * 0.7, gain))
                    if vap > 0:
                        res = tax.apply(st(d.year + 1), tax.taxable_part(vap, "etf"), False, r16.FREIBETRAG)
                        tax_paid += res.tax
                        vapt[k] += vap
        if i >= max(linien):
            neu = anteil(px, i, linien)
            if lz > 0:   # Lebenszyklus: Hebelanteil sinkt, wenn das Depot im Verhältnis zu den noch kommenden Raten groß wird
                neu *= min(1.0, lz * rate * (n - i - 1) / max(sum(val.values()), 1.0))
            if abs(neu - f) > max(1e-9, band):
                tot = sum(val.values())
                soll = {hebel: neu * tot, "cash": (1 - neu) * tot}
                for k in (hebel, "cash"):
                    zu = val[k] - soll[k]
                    if zu > 1e-9:   # verkaufen
                        umsatz += zu
                        if k == hebel:
                            teil = zu / val[k]
                            pnl = zu * (1 - SWITCH_COST) - teil * (cost[k] + vapt[k])
                            res = tax.apply(st(d.year), tax.taxable_part(pnl, "etf"), False, r16.FREIBETRAG)
                            tax_paid += res.tax
                            cost[k] *= 1 - teil
                            vapt[k] *= 1 - teil
                            erloes = zu * (1 - SWITCH_COST) - res.tax
                        elif fb != "cash":
                            teil = zu / val[k]
                            pnl = zu * (1 - SWITCH_COST) - teil * cost[k]
                            res = tax.apply(st(d.year), tax.taxable_part(pnl, "fonds"), False, r16.FREIBETRAG)
                            tax_paid += res.tax
                            cost[k] *= 1 - teil
                            erloes = zu * (1 - SWITCH_COST) - res.tax
                        else:
                            teil = zu / val[k]
                            cost[k] *= 1 - teil
                            erloes = zu
                        val[k] -= zu
                        flow[k] -= zu
                        o = "cash" if k == hebel else hebel
                        val[o] += erloes
                        cost[o] += erloes
                        flow[o] += erloes
                f = neu
    gross = sum(val.values())
    gain = sum(val[k] - cost[k] - vapt[k] for k in ("x1", "x2"))
    res = tax.apply(st(idx[-1].year), tax.taxable_part(gain, "etf"), False, r16.FREIBETRAG)
    extra = 0.0
    if fb != "cash":
        res2 = tax.apply(st(idx[-1].year), tax.taxable_part(val["cash"] - cost["cash"], "fonds"), False, r16.FREIBETRAG)
        extra = res2.tax
    net = gross - tax_paid - res.tax - extra
    return {"endwert": net, "irr": r16.irr([-rate] * n + [net]), "dd": dd * 100, "wechsel": umsatz / max(rate * n, 1),
            "eingezahlt": rate * n, "steuer": tax_paid + res.tax}


def bewerte_e(r: pd.DataFrame, jahre: int, linien=LINIEN, fb: str = "cash", lz: float = 0.0, band: float = 0.0):
    n = jahre * 12
    rows = []
    for i in range(0, len(r) - n + 1):
        win = r.iloc[i:i + n]
        k0 = sparplan(win, "K0_ohne")
        e = sparplan_e(win, linien=linien, fb=fb, lz=lz, band=band)
        rows.append({"start": win.index[0], "k0": k0["endwert"], "e": e["endwert"], "k0_dd": k0["dd"], "e_dd": e["dd"],
                     "umsatz": e["wechsel"]})
    df = pd.DataFrame(rows).set_index("start")
    h = df.index.year <= (1960 if df.index.year.min() < 1950 else df.index.year.min() + (df.index.year.max() - df.index.year.min()) // 2)
    return {"fenster": len(df), "median_vs_k0": (df.e.median() / df.k0.median() - 1) * 100,
            "q05_vs_k0": (df.e.quantile(.05) / df.k0.quantile(.05) - 1) * 100,
            "h1": (df.e[h].median() / df.k0[h].median() - 1) * 100, "h2": (df.e[~h].median() / df.k0[~h].median() - 1) * 100,
            "dd_e": df.e_dd.median(), "dd_k0": df.k0_dd.median(), "min_dd_e": df.e_dd.min(),
            "vor_k0": (df.e > df.k0).mean() * 100, "umsatz_je_eingezahlt": df.umsatz.median()}
