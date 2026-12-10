"""Runde 26, Zusatzprüfung (nur berichtet): Wie viel vom Hebel-Vorteil mit Tagesdaten kommt aus der Zeit vor 1970
und aus dem positiven Zusammenhang aufeinanderfolgender Tagesrenditen (Autokorrelation)?

1. Autokorrelation der Tagesrendite je Jahrzehnt.
2. Gleiche Auswertung wie a_taeglich, nur Fenster mit Start ab 1950 / 1970 / 1980.
3. Gemischte Tage: Tagesrenditen innerhalb jedes Monats zufällig umsortiert (Monatsrendite des 1x bleibt gleich,
   Autokorrelation verschwindet), 20 Ziehungen, Median der Kennzahlen.

Aufruf: python -m find_stocks.runde26_check --ordner .find_stocks_demo/runde16
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from find_stocks import runde26 as r26


def tage(ordner: Path) -> pd.DataFrame:
    f = ordner / "F-F_Research_Data_Factors_daily.csv"
    rows = []
    for ln in f.read_text(errors="ignore").splitlines():
        c = [x.strip() for x in ln.split(",")]
        if len(c) >= 5 and len(c[0]) == 8 and c[0].isdigit():
            rows.append((c[0], float(c[1]), float(c[4])))
    d = pd.DataFrame(rows, columns=["d", "mkt_rf", "rf"])
    d.index = pd.to_datetime(d.pop("d"), format="%Y%m%d")
    return d / 100


def monate(d: pd.DataFrame) -> pd.DataFrame:
    r = d["mkt_rf"] + d["rf"]
    x1 = r - r26.TER_1X / 100 / 252
    x2 = 2 * r - (d["rf"] + r26.FIN_SPREAD / 100 / 252) - r26.TER_2X / 100 / 252
    m = pd.DataFrame({"x1": x1, "x2": x2})
    m = (1 + m).groupby(m.index.to_period("M")).prod() - 1
    m.index = m.index.to_timestamp("M")
    return m


def autokorr(d: pd.DataFrame) -> pd.DataFrame:
    r = d["mkt_rf"] + d["rf"]
    out = []
    for dek, g in r.groupby((r.index.year // 10) * 10):
        out.append({"jahrzehnt": f"{dek}er", "tage": len(g), "autokorr_1tag": round(g.autocorr(1), 3)})
    return pd.DataFrame(out)


def kurz(s: pd.DataFrame) -> pd.DataFrame:
    return s.set_index("variante")[["fenster", "median_vs_k0", "q05_vs_k0", "anteil_vor_k0", "median_dd", "min_dd"]].round(1)


def gemischt(d: pd.DataFrame, n: int = 20, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    per = d.index.to_period("M")
    res = []
    for _ in range(n):
        pos = np.arange(len(d))
        for _, idx in pd.Series(pos).groupby(per.values):
            v = idx.values
            pos[v] = rng.permutation(v)
        dd = d.iloc[pos].copy()
        dd.index = d.index
        s, _ = r26.bewerte(monate(dd), r26.JAHRE_A)
        res.append(s.set_index("variante")[["median_vs_k0", "q05_vs_k0", "anteil_vor_k0"]])
    return pd.concat(res).groupby(level=0).median().round(1)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ordner", type=Path, required=True)
    ap.add_argument("--ziehungen", type=int, default=20)
    a = ap.parse_args()
    pd.set_option("display.width", 200)
    d = tage(a.ordner)
    print("== Autokorrelation der Tagesrendite (1 Tag) je Jahrzehnt")
    print(autokorr(d).to_string(index=False))
    m = monate(d)
    for ab in ("1926", "1950", "1970", "1980"):
        if len(m[m.index >= ab]) < r26.JAHRE_A * 12:
            continue
        s, _ = r26.bewerte(m[m.index >= ab], r26.JAHRE_A)
        print(f"\n== Tagesdaten, 30-Jahres-Fenster mit Start ab {ab}")
        print(kurz(s).to_string())
    print(f"\n== Gemischte Tage (Autokorrelation entfernt), Start ab 1926, Median aus {a.ziehungen} Ziehungen")
    print(gemischt(d, a.ziehungen).to_string())


if __name__ == "__main__":
    main()
