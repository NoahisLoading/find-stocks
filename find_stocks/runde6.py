"""Runde 6: Momentum plus Bilanz-Qualität, zeitpunktgenau aus SEC EDGAR (Vorab-Karte in docs/experimente.md).

Bisher konnte der Backtest Qualität aus der Bilanz nicht ehrlich testen, weil die Datenbank nur den heutigen Stand
kennt. Mit `find_stocks.edgar` gilt jede Kennzahl erst ab dem Tag nach ihrer Veröffentlichung bei der SEC.
Nur US-Aktien (EDGAR), Test ab 2012, gemessen wie Runde 4: je Trade gepaart und im Depot nach Kosten und Steuern
gegen den Welt-ETF.

Varianten:
  F1_qualitaet_live      ROA + Bruttomarge mit Gewicht 0,25 (genau der Qualitäts-Baustein des Live-Scans)
  F2_bruttogewinn        Bruttogewinn je Bilanzsumme (Novy-Marx 2013), Gewicht 0,15
  F3_gewinnwachstum      Gewinnveränderung über 12 Monate je Bilanzsumme, Gewicht 0,15
  F4_qualitaet_filter    Kauf nur, wenn der breite Qualitätswert > 0 ist (überdurchschnittlich im Sektor)
  F5_qualitaet_breit     breiter Qualitätswert mit Gewicht 0,25
Breiter Qualitätswert = Mittel der Sektor-z-Werte von ROA, Bruttogewinn/Bilanzsumme, Gewinnwachstum, niedriger
Verschuldung und Cashflow-Qualität (operativer Cashflow über Gewinn), mindestens 3 der 5 vorhanden.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import edgar, factors, fees, research, runde4
from .research import Variant


def variants() -> list[Variant]:
    return [
        Variant("basis", "-", "aktuelle Regel (Backtest ohne Bilanzdaten)"),
        Variant("F1_qualitaet_live", "F", "ROA + Bruttomarge, Gewicht 0,25 (wie Live-Scan)",
                extra_weights={"q_live": 0.25}),
        Variant("F2_bruttogewinn", "F", "Bruttogewinn je Bilanzsumme, Gewicht 0,15", extra_weights={"gpa": 0.15}),
        Variant("F3_gewinnwachstum", "F", "Gewinnveränderung 12 Monate je Bilanzsumme, Gewicht 0,15",
                extra_weights={"growth": 0.15}),
        Variant("F4_qualitaet_filter", "F", "Kauf nur bei Qualitätswert > 0", filter_on="q_breit"),
        Variant("F5_qualitaet_breit", "F", "breiter Qualitätswert, Gewicht 0,25", extra_weights={"q_breit": 0.25}),
    ]


def quality_z(frames: dict[str, pd.DataFrame], sectors: dict[str, str], markets: dict[str, str],
              idx: pd.DatetimeIndex, cols) -> dict[str, pd.DataFrame]:
    """Sektorneutrale z-Werte der Bilanz-Kennzahlen (täglich, Datum × Aktie)."""
    def z(df):
        return factors.zscore(df.reindex(index=idx, columns=cols), sectors, markets)
    zr, zgm, zgpa = z(frames["roa"]), z(frames["gm"]), z(frames["gpa"])
    zg, zlev, zacc = z(frames["ni_growth"]), z(-frames["leverage"]), z(frames["accruals"])
    live = pd.concat([zr, zgm]).groupby(level=0).mean().reindex(idx)
    parts = [zr, zgpa, zg, zlev, zacc]
    cnt = sum(p.notna().astype(int) for p in parts)
    broad = (sum(p.fillna(0) for p in parts) / cnt.replace(0, np.nan)).where(cnt >= 3)
    return {"q_live": live, "gpa": zgpa, "growth": zg, "q_breit": broad}


def run_all(conn, fm, position_eur=530.0, first_test_year=2012, split_year=2019, slots=3, capital=1600.0,
            runs=200, point_in_time=False, max_n=None, log=print) -> dict:
    dfs, mk, sc, bench, shares = research.load(conn, ["us"], max_n)
    members = None
    if point_in_time:
        from . import survivorship
        members, _, note = survivorship.prepare(conn, dfs, mk, sc)
        log(note)
    facts = edgar.load_facts(conn)
    if facts.empty:
        raise SystemExit("Keine SEC-Daten: zuerst `python -m find_stocks.edgar laden` (oder `import --csv`).")
    metrics = edgar.pit_metrics(facts[facts["ticker"].isin(dfs.keys())])
    log(f"Runde 6 über {len(dfs)} US-Aktien, {metrics['ticker'].nunique()} mit SEC-Kennzahlen, "
        f"Position {position_eur:.0f} €, {fm.name}, Test ab {first_test_year}.")
    prep = research.prepare(dfs, mk, sc, bench, shares)
    idx = prep.panel.comp_rank.index
    cols = list(prep.panel.comp_rank.columns)
    frames = edgar.daily_frames(metrics, idx, cols)
    cov = {y: round(edgar.coverage(frames, y) * 100) for y in (2010, 2012, 2015, 2019, 2023, 2026)}
    log(f"Anteil Aktien mit Kennzahl am Jahresanfang (%): {cov}")
    prep.extra_z.update(quality_z(frames, sc, mk, idx, cols))
    results = {}
    for v in variants():
        log(f"  rechne {v.name}: {v.note}")
        results[v.name] = research.run_variant(prep, v, fm, position_eur, members=members)
    start = pd.Timestamp(f"{first_test_year}-01-01")
    trade_table = runde4.per_trade(results, start)
    halves = {}
    for a, b in ((f"{first_test_year}-01-01", f"{split_year}-01-01"), (f"{split_year}-01-01", None)):
        sub = {k: [r for r in v if pd.Timestamp(r.entry_date) >= pd.Timestamp(a)
                   and (b is None or pd.Timestamp(r.entry_date) < pd.Timestamp(b))] for k, v in results.items()}
        halves[f"{a[:4]}–{int(b[:4]) - 1 if b else 2026}"] = runde4.per_trade(sub, pd.Timestamp(a))
    periods = [(f"{first_test_year}-01-01", None), (f"{first_test_year}-01-01", f"{split_year}-01-01"),
               (f"{split_year}-01-01", None)]
    dep = runde4.depot(conn, dfs, results, fm, periods, slots, capital, runs, log)
    full = f"{first_test_year}–2026"
    hl = [x for x in dep["zeitraum"].unique() if x != full]
    urteil = runde4.judge(dep, full, hl).merge(
        trade_table[["variante", "diff_vs_basis", "t_diff"]], on="variante", how="left")
    urteil["je Trade t > 2"] = urteil["t_diff"].fillna(0) > 2
    urteil["bestanden"] = urteil["bestanden"] & urteil["je Trade t > 2"]
    return {"trades": trade_table, "haelften": halves, "depot": dep, "urteil": urteil, "abdeckung": cov,
            "results": results, "metrics": metrics}


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde6")
    ap.add_argument("--db")
    ap.add_argument("--broker", default="tr")
    ap.add_argument("--tarif", default="bestpreis")
    ap.add_argument("--positionsgroesse", type=float, default=530.0)
    ap.add_argument("--plaetze", type=int, default=3)
    ap.add_argument("--kapital", type=float, default=1600.0)
    ap.add_argument("--testjahre-ab", type=int, default=2012)
    ap.add_argument("--teilung", type=int, default=2019)
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--zeitpunktgenau", action="store_true")
    ap.add_argument("--max-aktien", type=int)
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model(a.broker, a.tarif)
    out = run_all(conn, fm, a.positionsgroesse, a.testjahre_ab, a.teilung, a.plaetze, a.kapital, a.laeufe,
                  a.zeitpunktgenau, a.max_aktien)
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_rows", 200):
        print("\nJe Trade ab Testbeginn (gepaart gegen basis):")
        print(out["trades"].to_string(index=False))
        for k, v in out["haelften"].items():
            print(f"\nJe Trade {k}:")
            print(v.to_string(index=False))
        print("\nDepot nach Kosten und Steuern, % pro Jahr:")
        print(out["depot"].to_string(index=False))
        print("\nUrteil (Vorab-Kriterium):")
        print(out["urteil"].to_string(index=False))


if __name__ == "__main__":
    main()
