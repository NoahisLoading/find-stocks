"""Runde 32e: Wie weit trägt der Hebel-Trend-Mix mit 3x-ETF? Monatsrenditen und Sparplan nach Steuern (USA ab 1926).

Aufruf: python -m find_stocks.runde32e --ordner DATEN_RUNDE16 --daten daten/runde30
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from . import runde30
from . import runde32 as r


def tagesreihe(o: Path) -> pd.DataFrame:
    rows = []
    for ln in (o / "F-F_Research_Data_Factors_daily.csv").read_text(errors="ignore").splitlines():
        c = [x.strip() for x in ln.split(",")]
        if len(c) >= 5 and len(c[0]) == 8 and c[0].isdigit():
            rows.append((c[0], float(c[1]), float(c[4])))
    d = pd.DataFrame(rows, columns=["d", "m", "rf"])
    d.index = pd.to_datetime(d.pop("d"), format="%Y%m%d")
    return d / 100


def mon(x: pd.Series) -> pd.Series:
    x = (1 + x).groupby(x.index.to_period("M")).prod() - 1
    x.index = x.index.to_timestamp("M")
    return x


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ordner", required=True)
    ap.add_argument("--daten", default="daten/runde30")
    a = ap.parse_args()
    d = tagesreihe(Path(a.ordner))
    rd, rf = d["m"] + d["rf"], d["rf"]
    fin = 0.003 / 252
    base = pd.DataFrame({"x1": mon(rd - 0.002 / 252), "x2": mon(2 * rd - (rf + fin) - 0.006 / 252),
                         "x3": mon(3 * rd - 2 * (rf + fin) - 0.0075 / 252), "rf": mon(rf)})
    raw = pd.read_csv(Path(a.daten) / "s-and-p-500.csv", parse_dates=["Date"]).set_index("Date")
    raw.index = raw.index.to_period("M")
    bd = runde30._bond_ret(raw["Long Interest Rate"].ffill() / 100) - 0.001 / 12
    bdt = bd.where(bd < 0, bd * (1 - 0.26375))
    base["bond"] = bdt.reindex(base.index.to_period("M")).values
    base = base.dropna()
    for k in ("x1", "x2", "x3"):
        s = base[k]
        print(k, f"max {s.max()*100:.1f} %, Monate ≥ 25 %: {(s >= .25).sum()} von {len(s)}, schlechtester {s.min()*100:.1f} %,"
                 f" Monate ≤ −50 %: {(s <= -.5).sum()}")
    m3 = base.copy()
    m3["x2"] = m3["x3"]
    for lab, m in (("2x Mix", base), ("3x Mix", m3)):
        print(lab, {k: round(float(v), 1) for k, v in r.bewerte_e(m, 30, fb="bond").items()})
    for lab, m in (("1x", None), ("2x Mix", base), ("3x Mix", m3)):
        v = []
        for i in range(0, len(base) - 360 + 1, 6):
            w = base.iloc[i:i + 360] if m is None else m.iloc[i:i + 360]
            v.append((r.sparplan(w, "K0_ohne") if m is None else r.sparplan_e(w, fb="bond"))["endwert"] / 18000)
        v = np.array(v)
        print(lab, f"Endwert/Einzahlung 30 J.: 5 % {np.quantile(v, .05):.1f}, Median {np.median(v):.1f}, schlechtester {v.min():.1f}")


if __name__ == "__main__":
    main()
