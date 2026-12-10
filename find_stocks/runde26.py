"""Runde 26: Hebel in jungen Jahren (Lebenszyklus), Vorab-Karte in docs/experimente.md.

Nutzt die Daten aus Runde 16 (Ken French USA ab 1926, SPY täglich ab 1993). Kein Internet nötig.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from . import runde16 as r16
from . import tax
from .vergleich import basiszins

TER_1X = 0.20
TER_2X = 0.60
FIN_SPREAD = 0.30          # % p. a. über dem risikofreien Zins auf den geliehenen Teil
RATE = 50.0                # Noahs Sparrate
JAHRE_A = 30
JAHRE_B = 20
HEBEL_JAHRE = 10
VARIANTEN = {
    "K0_ohne": "alle Raten 1x (Kontrolle)",
    "H1_voll": "alle Raten 2x, nie verkaufen",
    "H2_lebenszyklus": "erste 10 Jahre 2x, danach 1x, nichts verkaufen",
    "H3_haelfte": "jede Rate halb 2x, halb 1x",
}


# ------------------------------------------------------------------ Reihen

def reihen_a(ordner: Path) -> pd.DataFrame:
    """USA monatlich ab 7/1926: 1x und angenäherter täglicher 2x (Volatilitätsabschlag ≈ r² des Monats)."""
    us = r16.parse_french((ordner / f"{r16.FRENCH_FILES['us_ff3']}.csv").read_text(errors="ignore"))
    r = us["Mkt-RF"] + us["RF"]
    rf = us["RF"]
    x1 = r - TER_1X / 1200
    x2 = (2 * r - r ** 2 - (rf + FIN_SPREAD / 1200) - TER_2X / 1200).clip(lower=-0.99)
    return pd.DataFrame({"x1": x1, "x2": x2}).dropna()


def reihen_a_taeglich(ordner: Path) -> pd.DataFrame | None:
    """USA ab 7/1926 aus Ken-French-Tagesdaten: echter täglicher 2x-Nachbau, zu Monatsrenditen verkettet
    (Nachtest, falls F-F_Research_Data_Factors_daily.csv im Ordner liegt)."""
    f = ordner / "F-F_Research_Data_Factors_daily.csv"
    if not f.exists():
        return None
    rows = []
    for ln in f.read_text(errors="ignore").splitlines():
        c = [x.strip() for x in ln.split(",")]
        if len(c) >= 5 and len(c[0]) == 8 and c[0].isdigit():
            rows.append((c[0], float(c[1]), float(c[4])))
    d = pd.DataFrame(rows, columns=["d", "mkt_rf", "rf"])
    d.index = pd.to_datetime(d.pop("d"), format="%Y%m%d")
    d = d / 100
    r = d["mkt_rf"] + d["rf"]
    x1 = r - TER_1X / 100 / 252
    x2 = 2 * r - (d["rf"] + FIN_SPREAD / 100 / 252) - TER_2X / 100 / 252
    m = pd.DataFrame({"x1": x1, "x2": x2})
    m = (1 + m).groupby(m.index.to_period("M")).prod() - 1
    m.index = m.index.to_timestamp("M")
    return m


def reihen_b(ordner: Path) -> pd.DataFrame:
    """S&P 500 täglich (SPY inkl. Dividenden), echter täglicher 2x-Nachbau, zu Monatsrenditen verkettet."""
    df = pd.read_csv(ordner / "etf_kurse.csv.gz", parse_dates=["date"])
    df["date"] = pd.to_datetime(df["date"], utc=True).dt.tz_localize(None).dt.normalize()
    s = df[df.ticker == "SPY"].set_index("date")["adjclose"].dropna().sort_index()
    s = s[~s.index.duplicated(keep="last")]
    d = s.pct_change().dropna()
    us = r16.parse_french((ordner / f"{r16.FRENCH_FILES['us_ff3']}.csv").read_text(errors="ignore"))
    rf_m = us["RF"]
    rf_d = rf_m.reindex(d.index.to_period("M").to_timestamp("M"), method="ffill").values / 21
    rf_d = pd.Series(np.nan_to_num(rf_d, nan=float(rf_m.iloc[-1]) / 21), index=d.index)
    x1 = d - TER_1X / 100 / 252
    x2 = 2 * d - (rf_d + FIN_SPREAD / 100 / 252) - TER_2X / 100 / 252
    m = pd.DataFrame({"x1": x1, "x2": x2})
    m = (1 + m).groupby(m.index.to_period("M")).prod() - 1
    m.index = m.index.to_timestamp("M")
    return m.iloc[1:-1]   # erster und letzter Monat unvollständig


def gewichte(variante: str, n: int) -> np.ndarray:
    """Anteil der Rate, der je Monat in den 2x-ETF geht."""
    w = np.zeros(n)
    if variante == "H1_voll":
        w[:] = 1.0
    elif variante == "H2_lebenszyklus":
        w[: HEBEL_JAHRE * 12] = 1.0
    elif variante == "H3_haelfte":
        w[:] = 0.5
    return w


# ------------------------------------------------------------------ Sparplan

def sparplan(r: pd.DataFrame, w2: np.ndarray, rate: float = RATE) -> dict:
    """Monatlicher Sparplan in zwei Fonds (x1, x2), Rate-Aufteilung je Monat nach w2, nie verkaufen bis zum Ende.
    Vorabpauschale je Fonds wie Runde 16, am Ende Verkauf mit Steuer. Gibt Endwert nach Steuern, Zinsfuß und den
    größten Rückgang des Depotwerts zurück."""
    keys = ("x1", "x2")
    val = dict.fromkeys(keys, 0.0)
    cost = dict.fromkeys(keys, 0.0)
    vapt = dict.fromkeys(keys, 0.0)
    start_val = dict.fromkeys(keys, 0.0)
    paid = dict.fromkeys(keys, 0.0)
    state: dict = {}
    tax_paid = 0.0
    peak, dd = 0.0, 0.0
    arr = r[list(keys)].to_numpy()
    idx = r.index

    def st(y):
        if state.get("year") != y:
            pots = {k: state.get(k, 0.0) for k in ("stock_loss_pot", "general_loss_pot")}
            state.clear()
            state.update({"profile": "r26", "year": y, "allowance_used": 0.0, "tax_paid": 0.0,
                          "taxed_stock_base": 0.0, "taxed_other_base": 0.0, **pots})
        return state

    n = len(r)
    for i in range(n):
        d = idx[i]
        if i == 0 or d.year != idx[i - 1].year:
            for k in keys:
                start_val[k], paid[k] = val[k], 0.0
        for j, k in enumerate(keys):
            amt = rate * (w2[i] if k == "x2" else 1 - w2[i])
            val[k] += amt
            cost[k] += amt
            paid[k] += amt
            val[k] *= 1 + arr[i, j]
        tot = val["x1"] + val["x2"]
        peak = max(peak, tot)
        if peak > 0:
            dd = min(dd, tot / peak - 1)
        if d.month == 12 and i < n - 1:
            z = basiszins(d.year)
            if z > 0:
                for k in keys:
                    gain = val[k] - start_val[k] - paid[k]
                    vap = max(0.0, min(start_val[k] * z / 100 * 0.7, gain))
                    if vap > 0:
                        res = tax.apply(st(d.year + 1), tax.taxable_part(vap, "etf"), False, r16.FREIBETRAG)
                        tax_paid += res.tax
                        vapt[k] += vap
    gross = val["x1"] + val["x2"]
    gain = sum(val[k] - cost[k] - vapt[k] for k in keys)
    res = tax.apply(st(idx[-1].year), tax.taxable_part(gain, "etf"), False, r16.FREIBETRAG)
    tax_paid += res.tax
    net = gross - tax_paid
    flows = [-rate] * n + [net]
    return {"endwert": net, "irr": r16.irr(flows), "dd": dd * 100, "eingezahlt": rate * n}


def fenster(r: pd.DataFrame, jahre: int) -> list[pd.DataFrame]:
    n = jahre * 12
    return [r.iloc[i:i + n] for i in range(0, len(r) - n + 1)]


def bewerte(r: pd.DataFrame, jahre: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    rows = []
    for win in fenster(r, jahre):
        for var in VARIANTEN:
            res = sparplan(win, gewichte(var, len(win)))
            rows.append({"start": win.index[0].strftime("%Y-%m"), "variante": var, **res})
    df = pd.DataFrame(rows)
    base = df[df.variante == "K0_ohne"].set_index("start")["endwert"]
    summ = []
    for var in VARIANTEN:
        g = df[df.variante == var].set_index("start")
        rel = g["endwert"] / base.reindex(g.index)
        summ.append({"variante": var, "fenster": len(g), "median_endwert": g["endwert"].median(),
                     "q05_endwert": g["endwert"].quantile(0.05), "min_endwert": g["endwert"].min(),
                     "schlechtestes": g["endwert"].idxmin(), "median_irr": g["irr"].median(),
                     "q05_irr": g["irr"].quantile(0.05), "median_dd": g["dd"].median(), "min_dd": g["dd"].min(),
                     "anteil_vor_k0": float((rel > 1.0001).mean() * 100), "eingezahlt": g["eingezahlt"].iloc[0]})
    s = pd.DataFrame(summ)
    k0 = s.set_index("variante").loc["K0_ohne"]
    s["median_vs_k0"] = (s["median_endwert"] / k0["median_endwert"] - 1) * 100
    s["q05_vs_k0"] = (s["q05_endwert"] / k0["q05_endwert"] - 1) * 100
    return s, df


def urteil(a: pd.Series, b: pd.Series) -> tuple[list[bool], str]:
    k = [a["median_vs_k0"] >= 10, a["q05_vs_k0"] >= 0, b["median_vs_k0"] > 0 and b["q05_vs_k0"] >= -10]
    return k, "besteht" if all(k) else "nicht bestanden"


def rechnen(ordner: Path, csv: Path | None = None) -> dict:
    ra, rb = reihen_a(ordner), reihen_b(ordner)
    sa, da = bewerte(ra, JAHRE_A)
    sb, db = bewerte(rb, JAHRE_B)
    sa = sa.set_index("variante")
    sb = sb.set_index("variante")
    verdict = []
    for var in VARIANTEN:
        if var == "K0_ohne":
            continue
        k, u = urteil(sa.loc[var], sb.loc[var])
        verdict.append({"variante": var, "kriterien": "".join("✓" if x else "✗" for x in k), "urteil": u})
    res = {"a_usa_1926_30j": sa.reset_index(), "b_sp500_taeglich_20j": sb.reset_index(),
           "urteil": pd.DataFrame(verdict), "a_fenster": da, "b_fenster": db}
    rt = reihen_a_taeglich(ordner)
    if rt is not None:   # Nachtest mit echten Tagesdaten ab 1926 (nur berichtet, nach dem Vorab-Lauf ergänzt)
        st, _ = bewerte(rt, JAHRE_A)
        res["a_taeglich_1926_30j"] = st
        st = st.set_index("variante")
        res["urteil_taeglich"] = pd.DataFrame(
            [{"variante": v, **dict(zip(("kriterien", "urteil"), (lambda k: ("".join("✓" if x else "✗" for x in k[0]), k[1]))(
                urteil(st.loc[v], sb.loc[v]))))} for v in VARIANTEN if v != "K0_ohne"])
    if csv:
        csv.mkdir(parents=True, exist_ok=True)
        for k, v in res.items():
            v.to_csv(csv / f"runde26-{k}.csv", index=False)
    return res


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde26")
    ap.add_argument("--ordner", required=True)
    ap.add_argument("--csv")
    a = ap.parse_args(argv)
    res = rechnen(Path(a.ordner), Path(a.csv) if a.csv else None)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    for k in ("a_usa_1926_30j", "b_sp500_taeglich_20j", "urteil", "a_taeglich_1926_30j", "urteil_taeglich"):
        if k not in res:
            continue
        print(f"\n== {k}")
        print(res[k].round(2).to_string(index=False))


if __name__ == "__main__":
    main()
