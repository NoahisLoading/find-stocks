"""Runde 23: Buffett-Check als Filter für die Signale und als Screener-Rangliste (Vorab-Karte in docs/experimente.md).

Der Check (find_stocks/buffett.py) zählt, wie viele von 13 Faustregeln (Margen, Kostenstruktur, Zinslast, Kasse
gegen Schulden, Investitionen je Gewinn, Gewinnrücklagen, Rückkäufe ...) eine Firma erfüllt, mit festen Schwellen,
zeitpunktgenau aus SEC EDGAR. Neu gegenüber Runde 6 und 15: feste absolute Schwellen statt Sektor-z-Werten,
Kostenstruktur (Vertrieb/Verwaltung, Forschung, Abschreibungen je Bruttogewinn), Zinslast, Kasse > Schulden,
Investitionen je Gewinn, Gewinnrücklagen; Banken, Versicherer, Versorger und Immobilien werden nicht geprüft.

Teil A (Labor): Rang-Korrelation (IC) des Checks mit der Rendite des Folgemonats, dazu Mehrrendite der besten und
der schlechtesten Fünftel (Schutz vor schlechten Aktien). Einzelkriterien nur zur Information.
Teil B (Depot): Varianten gegen die Basis, je Trade und im Depot nach Kosten und Steuern gegen den Welt-ETF.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import buffett, edgar, factors, fees, research, runde4, runde15
from .research import Variant

FIELDS = ("voll", "kern", *("k_" + k for k in buffett.KEYS))


def variants() -> list[Variant]:
    return [
        Variant("basis", "-", "aktuelle Regel"),
        Variant("B1_filter_kern", "B", "Kauf nur, wenn mind. 60 % des Kern-Checks erfüllt (oder nicht prüfbar)",
                filter_on="bf_kern"),
        Variant("B2_filter_voll", "B", "Kauf nur, wenn mind. 50 % des vollen Checks erfüllt (oder nicht prüfbar)",
                filter_on="bf_voll"),
        Variant("B3_gewicht", "B", "Buffett-Punkte (voll) als Baustein mit Gewicht 0,25 im Composite",
                extra_weights={"bf_z": 0.25}),
    ]


def filter_frame(score: pd.DataFrame, threshold: float) -> pd.DataFrame:
    """+1 = Kauf erlaubt (erfüllt oder nicht prüfbar), −1 = gesperrt."""
    return pd.DataFrame(np.where(score.isna() | (score >= threshold - 1e-9), 1.0, -1.0), index=score.index,
                        columns=score.columns)


def lab(T: dict[str, pd.DataFrame], close: pd.DataFrame, first_year: int, split_year: int,
        members: dict[str, pd.Series] | None = None) -> pd.DataFrame:
    """Wie runde15.factor_lab, zusätzlich das schlechteste Fünftel (Schutz) und der Anteil mit Wert."""
    me = runde15.month_ends(close.index)
    me = me[me >= pd.Timestamp(f"{first_year - 1}-12-01")]
    px = close.loc[me]
    fwd = px.shift(-1) / px - 1
    elig = px >= 2.0
    if members:
        mem = pd.DataFrame({tk: s.reindex(me, method="ffill") for tk, s in members.items()}).reindex(
            index=me, columns=px.columns).fillna(False).astype(bool)
        elig &= mem
    rows = []
    for k, X in T.items():
        x = X.reindex(index=me, columns=px.columns)
        recs = []
        for d in me[:-1]:
            if d < pd.Timestamp(f"{first_year}-01-01") - pd.Timedelta(days=40):
                continue
            m = elig.loc[d] & x.loc[d].notna() & fwd.loc[d].notna()
            if m.sum() < 30:
                continue
            xs, rs = x.loc[d][m], fwd.loc[d][m]
            if xs.nunique() < 2:
                continue
            top, bot = xs >= xs.quantile(0.8), xs <= xs.quantile(0.2)
            recs.append((d, xs.rank().corr(rs.rank()), float(rs[top].mean() - rs.mean()),
                         float(rs[bot].mean() - rs.mean()), float(m.sum() / max(elig.loc[d].sum(), 1))))
        s = pd.DataFrame(recs, columns=["d", "ic", "top", "bot", "cov"]).set_index("d")
        row = {"baustein": k, "monate": len(s), "Abdeckung %": round(float(s["cov"].mean()) * 100) if len(s) else None}
        for lab_, a, b in (("", None, None), (" 1. H", None, f"{split_year}-01-01"),
                           (" 2. H", f"{split_year}-01-01", None)):
            ss = s
            if a:
                ss = ss[ss.index >= pd.Timestamp(a)]
            if b:
                ss = ss[ss.index < pd.Timestamp(b)]
            n = len(ss)
            ic_m = ss["ic"].mean() if n else np.nan
            sd = ss["ic"].std(ddof=1) if n > 2 else np.nan
            ic_t = ic_m / (sd / math.sqrt(n)) if n > 2 and sd > 0 else np.nan
            row["IC" + lab_] = round(float(ic_m), 3) if n else None
            row["t" + lab_] = round(float(ic_t), 1) if np.isfinite(ic_t) else None
            if lab_ == "":
                row["Top20 % p.a."] = round(float(ss["top"].mean()) * 1200, 1) if n else None
                row["Bottom20 % p.a."] = round(float(ss["bot"].mean()) * 1200, 1) if n else None
                bt = ss["bot"]
                tb = bt.mean() / (bt.std(ddof=1) / math.sqrt(n)) if n > 2 and bt.std() > 0 else np.nan
                row["t Bottom"] = round(float(tb), 1) if np.isfinite(tb) else None
        row["trägt"] = bool((row.get("t") or 0) > 2 and (row.get("IC 1. H") or 0) > 0
                            and (row.get("IC 2. H") or 0) > 0)
        rows.append(row)
    return pd.DataFrame(rows)


def us_tickers(conn, max_n=None) -> list[str]:
    dfs, *_ = research.load(conn, ["us"], max_n)
    return sorted(dfs)


def run_all(conn, fm, position_eur=530.0, first_test_year=2012, split_year=2019, slots=3, capital=1600.0,
            runs=200, point_in_time=False, max_n=None, depot_runs=True, log=print) -> dict:
    dfs, mk, sc, bench, shares = research.load(conn, ["us"], max_n)
    members = None
    if point_in_time:
        from . import survivorship
        members, _, note = survivorship.prepare(conn, dfs, mk, sc)
        log(note)
    facts = edgar.load_facts(conn)
    facts = facts[facts["ticker"].isin(dfs.keys())]
    need = {"sga", "dep", "interest", "retained"}
    have = need & set(facts["item"].unique())
    if facts.empty or len(have) < len(need):
        raise SystemExit(f"SEC-Daten ohne Buffett-Posten ({sorted(need - have)} fehlen): zuerst "
                         "`python -m find_stocks.runde23 --laden` auf dem Mac.")
    log(f"Runde 23 über {len(dfs)} US-Aktien, {facts['ticker'].nunique()} mit SEC-Zahlen, Test ab {first_test_year}.")
    prep = research.prepare(dfs, mk, sc, bench, shares)
    idx = prep.panel.comp_rank.index
    cols = list(prep.panel.comp_rank.columns)
    events = buffett.all_events(facts, cols, log)
    T = buffett.daily(events, idx, cols, sc, FIELDS)
    skip = sum(1 for tk in cols if sc.get(tk) in buffett.NOT_CHECKED)
    dist = {}
    for y in (2012, 2015, 2019, 2023, 2026):
        dd = idx[idx >= pd.Timestamp(f"{y}-01-02")]
        if len(dd):
            v = T["voll"].loc[dd[0]].dropna()
            dist[y] = {"mit Wert": len(v), "Median": round(float(v.median()), 2) if len(v) else None,
                       "≥ 50 %": int((v >= 0.5).sum()),
                       "Kern ≥ 60 %": int((T["kern"].loc[dd[0]].dropna() >= 0.6 - 1e-9).sum())}
    log(f"Nicht geprüft (Finanzen/Versorger/Immobilien): {skip} Aktien. Verteilung am Jahresanfang: {dist}")
    close = pd.DataFrame({tk: prep.data[tk]["Close"] for tk in cols}).reindex(idx)
    lab_t = lab(T, close, first_test_year, split_year, members)
    out = {"labor": lab_t, "verteilung": dist}
    if not depot_runs:
        return out
    prep.extra_z["bf_kern"] = filter_frame(T["kern"], 0.6)
    prep.extra_z["bf_voll"] = filter_frame(T["voll"], 0.5)
    prep.extra_z["bf_z"] = factors.zscore(T["voll"], sc, mk)
    results = {}
    for v in variants():
        log(f"  rechne {v.name}: {v.note}")
        results[v.name] = research.run_variant(prep, v, fm, position_eur, members=members)
    log("  rechne B4_buffett_depot: eigenes Monats-Depot nach Buffett-Punkten")
    S = T["voll"] + 0.001 * T["kern"].fillna(0)
    results["B4_buffett_depot"] = runde15.score_depot(prep, S, fm, position_eur, bench.get("us"),
                                                      f"{first_test_year}-01-01", members, market="us")
    start = pd.Timestamp(f"{first_test_year}-01-01")
    sp = f"{split_year}-01-01"
    trade_table = runde4.per_trade(results, start)
    trade_table["alpha_t"] = [runde15.alpha_t(results[v], f"{first_test_year}-01-01").get("t")
                              for v in trade_table["variante"]]
    trade_table["alpha 1. H"] = [runde15.alpha_t(results[v], f"{first_test_year}-01-01", sp).get("alpha")
                                 for v in trade_table["variante"]]
    trade_table["alpha 2. H"] = [runde15.alpha_t(results[v], sp).get("alpha") for v in trade_table["variante"]]
    trade_table["median_alpha"] = [runde15.alpha_t(results[v], f"{first_test_year}-01-01").get("median_alpha")
                                   for v in trade_table["variante"]]
    periods = [(f"{first_test_year}-01-01", None), (f"{first_test_year}-01-01", sp), (sp, None)]
    dep = runde4.depot(conn, dfs, results, fm, periods, slots, capital, runs, log)
    full = f"{first_test_year}–2026"
    hl = [x for x in dep["zeitraum"].unique() if x != full]
    urteil = runde4.judge(dep, full, hl).merge(trade_table[["variante", "t_diff", "alpha_t"]], on="variante",
                                               how="left")
    urteil["je Trade t > 2"] = [(r["alpha_t"] or 0) > 2 if r["variante"] == "B4_buffett_depot"
                                else (r["t_diff"] or 0) > 2 for _, r in urteil.iterrows()]
    for i, r in urteil.iterrows():
        if r["variante"] == "B4_buffett_depot":
            d = dep[(dep["variante"] == "B4_buffett_depot") & (dep["zeitraum"] == full)].iloc[0]
            urteil.at[i, "über ETF und Basis"] = bool(d["median"] > d["etf"])
    urteil["bestanden"] = (urteil["über ETF und Basis"] & urteil["≥ 60 % der Läufe"] & urteil["beide Hälften"]
                           & urteil["je Trade t > 2"])
    out.update({"trades": trade_table, "depot": dep, "urteil": urteil, "results": results})
    return out


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde23")
    ap.add_argument("--db")
    ap.add_argument("--laden", action="store_true", help="SEC-Zahlen inkl. Buffett-Posten für die US-Aktien laden")
    ap.add_argument("--sec-csv", help="mit --laden: zusätzlich als CSV.gz sichern")
    ap.add_argument("--broker", default="tr")
    ap.add_argument("--tarif", default="bestpreis")
    ap.add_argument("--positionsgroesse", type=float, default=530.0)
    ap.add_argument("--plaetze", type=int, default=3)
    ap.add_argument("--kapital", type=float, default=1600.0)
    ap.add_argument("--testjahre-ab", type=int, default=2012)
    ap.add_argument("--teilung", type=int, default=2019)
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--zeitpunktgenau", action="store_true")
    ap.add_argument("--nur-labor", action="store_true")
    ap.add_argument("--max-aktien", type=int)
    ap.add_argument("--csv", help="Ordner für CSV-Ausgaben")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    if a.laden:
        tks = us_tickers(conn, a.max_aktien)
        print(f"Lade SEC-Zahlen für {len(tks)} US-Aktien ...")
        print(edgar.fetch(conn, only=tks, csv_out=a.sec_csv))
        return
    fm = fees.model(a.broker, a.tarif)
    out = run_all(conn, fm, a.positionsgroesse, a.testjahre_ab, a.teilung, a.plaetze, a.kapital, a.laeufe,
                  a.zeitpunktgenau, a.max_aktien, depot_runs=not a.nur_labor)
    tag = "pit" if a.zeitpunktgenau else "heute"
    with pd.option_context("display.width", 250, "display.max_columns", 40, "display.max_rows", 200):
        print("\nTeil A, Labor (IC = Rang-Korrelation mit der Rendite des Folgemonats):")
        print(out["labor"].to_string(index=False))
        if "trades" in out:
            print("\nJe Trade ab Testbeginn:")
            print(out["trades"].to_string(index=False))
            print("\nDepot nach Kosten und Steuern, % pro Jahr:")
            print(out["depot"].to_string(index=False))
            print("\nUrteil (Vorab-Kriterium):")
            print(out["urteil"].to_string(index=False))
    if a.csv:
        p = Path(a.csv)
        p.mkdir(parents=True, exist_ok=True)
        for k in ("labor", "trades", "depot", "urteil"):
            if k in out:
                out[k].to_csv(p / f"runde23-{tag}-{k}.csv", index=False)


if __name__ == "__main__":
    main()
