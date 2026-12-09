"""Runde 19b: Lassen sich die frühen v2-Kandidaten filtern? (Vorab-Karte in docs/experimente.md.)

Runde 19 zeigte: v2 hat 90 % der späteren find-stocks-Signale ~35 Handelstage früher auf der Liste, meldet aber
viermal so viele Aktien, die Hälfte Fehlstarts, und im Schnitt ist die v2-Auswahl nicht besser. Hier werden 8 vorab
festgelegte Filter auf die v2-Neuaufnahmen gelegt und die Folgerendite gegen den eigenen Index gemessen
(3/6/12 Monate; kurz/swing sind schon an den Kosten gescheitert). Heutige Listen aller Märkte und S&P 500
zeitpunktgenau.

    python -m find_stocks.runde19b --db KOPIE.db [--aus runde19b-ergebnis]
"""
from __future__ import annotations

import gc
from pathlib import Path

import numpy as np
import pandas as pd

from . import markets, research, runde7, runde19, survivorship

HOLDS = (63, 126, 252)
FILTERS = {
    "F1_rang70": "find-stocks-Composite-Rang am v2-Tag ≥ 70 %",
    "F2_mom70": "Residual-Momentum-Rang ≥ 70 %",
    "F3_markt": "eigener Index über seiner 200-Tage-Linie",
    "F4_ruhig": "Volatilität 60 T unter dem Median des Markts am Tag",
    "F5_hoch": "Kurs ≥ 95 % des 52-Wochen-Hochs",
    "F6_score85": "v2-Score ≥ 85",
    "F7_rang_markt": "F1 und F3",
    "F8_rang_ruhig": "F1 und F4",
}
MIN_N = 300
T_MIN = 3.0          # strenger als sonst (t ≥ 2), weil 8 Filter × 3 Haltedauern = 24 Versuche


def rows(prep: research.Prepared, sigs: dict, universe: str) -> pd.DataFrame:
    """Je v2- und fs-Neuaufnahme: Merkmale am Signaltag und Folge-Alpha 3/6/12 M ab Eröffnung t+1."""
    mom_all = prep.panel.mom_rank
    vol = pd.DataFrame({tk: f["vol60"] for tk, f in prep.feats.items()})
    vol_rank = vol.rank(axis=1, pct=True)
    out = []
    for tk, sg in sigs.items():
        idx = sg["idx"]
        df = prep.data[tk].reindex(idx)
        f = prep.feats[tk]
        O = df["Open"].to_numpy(dtype=float)
        b = (sg["bclose"].reindex(idx).ffill().to_numpy(dtype=float) if sg["bclose"] is not None
             else np.full(len(idx), np.nan))
        mf = prep.market.get(prep.markets.get(tk, "us"))
        mflag = (mf["ma200"].reindex(idx, method="ffill").fillna(True).to_numpy(dtype=bool) if mf is not None
                 else np.ones(len(idx), bool))
        mom = mom_all[tk].reindex(idx).to_numpy() if tk in mom_all.columns else np.full(len(idx), np.nan)
        vr = vol_rank[tk].reindex(idx).to_numpy() if tk in vol_rank.columns else np.full(len(idx), np.nan)
        nh = f["near_high"].to_numpy()
        for rule in ("v2", "fs"):
            for t in np.flatnonzero(runde19.new_entries(sg[rule])):
                r = {"universum": universe, "markt": prep.markets.get(tk, "us"), "ticker": tk, "auswahl": rule,
                     "datum": idx[t], "rang": sg["comp"][t], "mom": mom[t], "markt_ok": bool(mflag[t]),
                     "vol_rang": vr[t], "nah_hoch": nh[t], "v2score": sg["v2score"][t]}
                for h in HOLDS:
                    r[f"a{h}"] = runde19._fwd(O, b, t + 1, t + 1 + h)[1]
                out.append(r)
    return pd.DataFrame(out)


def masks(d: pd.DataFrame) -> dict[str, pd.Series]:
    f1 = d["rang"] >= 0.70
    f3 = d["markt_ok"].astype(bool)
    f4 = d["vol_rang"] <= 0.5
    return {"ohne_filter": pd.Series(True, index=d.index), "F1_rang70": f1, "F2_mom70": d["mom"] >= 0.70,
            "F3_markt": f3, "F4_ruhig": f4, "F5_hoch": d["nah_hoch"] >= 0.95, "F6_score85": d["v2score"] >= 85,
            "F7_rang_markt": f1 & f3, "F8_rang_ruhig": f1 & f4}


def summarize(ev: pd.DataFrame) -> pd.DataFrame:
    out = []
    for uni in ev["universum"].unique():
        e = ev[ev["universum"] == uni]
        fs = e[e["auswahl"] == "fs"]
        v2 = e[e["auswahl"] == "v2"]
        groups = {"fs_ohne_filter": fs, **{f"v2_{k}": v2[m] for k, m in masks(v2).items()}}
        for name, g in groups.items():
            for per, gp in runde19._periods_df(g, "datum"):
                row = {"universum": uni, "variante": name, "zeitraum": per, "neuaufnahmen": len(gp)}
                for h in HOLDS:
                    m, t, _ = runde19._tclust(gp, f"a{h}", "datum")
                    row[f"alpha{h}"], row[f"t{h}"] = round(m, 2), round(t, 1)
                    row[f"treffer{h}"] = round(100 * (gp[f"a{h}"] > 0).mean(), 1) if len(gp) else np.nan
                out.append(row)
    return pd.DataFrame(out)


def judge(s: pd.DataFrame) -> pd.DataFrame:
    """Filter besteht für Haltedauer h, wenn in BEIDEN Universen: Alpha > 0 in beiden Hälften, t ≥ 3 gesamt,
    ≥ 300 Neuaufnahmen gesamt; und zeitpunktgenau gesamt über v2 ohne Filter und über find-stocks."""
    full = runde7._label(*runde19.PERIODS[0])
    halves = [runde7._label(*p) for p in runde19.PERIODS[1:]]
    out = []
    for k in FILTERS:
        for h in HOLDS:
            row = {"filter": k, "halte_tage": h}
            ok = True
            for uni in ("heute", "sp500_pit"):
                g = s[(s["universum"] == uni) & (s["variante"] == f"v2_{k}")].set_index("zeitraum")
                if g.empty:
                    ok = False
                    continue
                row[f"{uni}_alpha"], row[f"{uni}_t"] = g.loc[full, f"alpha{h}"], g.loc[full, f"t{h}"]
                row[f"{uni}_n"] = g.loc[full, "neuaufnahmen"]
                ok &= bool(all(g.loc[x, f"alpha{h}"] > 0 for x in halves) and g.loc[full, f"t{h}"] >= T_MIN
                           and g.loc[full, "neuaufnahmen"] >= MIN_N)
            p = s[s["universum"] == "sp500_pit"].set_index(["variante", "zeitraum"])
            base_v2 = p.loc[("v2_ohne_filter", full), f"alpha{h}"]
            base_fs = p.loc[("fs_ohne_filter", full), f"alpha{h}"]
            better = row.get("sp500_pit_alpha", -np.inf) > max(base_v2, base_fs)
            row["pit_über_v2_und_fs"] = bool(better)
            row["bestanden"] = bool(ok and better)
            out.append(row)
    return pd.DataFrame(out)


def run(conn, keys: list[str], log=print) -> pd.DataFrame:
    parts = []
    for k in keys:
        dfs, mk, sc, bench, shares = research.load(conn, [k], scan_only=False)
        if len(dfs) < 20:
            continue
        prep = research.prepare(dfs, mk, sc, bench, shares)
        parts.append(rows(prep, runde19.signals(prep), "heute"))
        log(f"{k}: {len(parts[-1]):,} Neuaufnahmen")
        del prep, dfs
        gc.collect()
    dfs, mk, sc, bench, shares = research.load(conn, ["us"], scan_only=False)
    members, _, text = survivorship.prepare(conn, dfs, mk, sc)
    log(text)
    prep = research.prepare(dfs, mk, sc, bench, shares)
    parts.append(rows(prep, runde19.signals(prep, members), "sp500_pit"))
    return pd.concat(parts, ignore_index=True)


def main(argv: list[str] | None = None) -> None:
    import argparse

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde19b")
    ap.add_argument("--db")
    ap.add_argument("--aus", default="runde19b-ergebnis")
    ap.add_argument("--markt", nargs="+", choices=markets.all_keys())
    a = ap.parse_args(argv)
    out = Path(a.aus)
    out.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    pd.set_option("display.max_rows", 400)
    conn = db.connect(Path(a.db) if a.db else None)
    ev = run(conn, a.markt or markets.all_keys(), log=lambda *x: print(*x, flush=True))
    ev.to_csv(out / "neuaufnahmen.csv.gz", index=False)
    s = summarize(ev)
    s.to_csv(out / "filter.csv", index=False)
    u = judge(s)
    u.to_csv(out / "urteil.csv", index=False)
    print(s.to_string(index=False))
    print(u.to_string(index=False))


if __name__ == "__main__":
    main()
