"""Runde 3: Lohnen sich eigene Regeln je Sektor oder je Aktie?

Die naheliegende Methode, für jede Aktie die beste Regel aus der Vergangenheit zu suchen, ist eine Overfitting-
Maschine: Bei 700 Aktien und 6 Regeln findet man für jede Aktie eine, die im Rückblick glänzt. Deshalb wird hier
nicht die beste Regel je Aktie gezeigt, sondern gemessen, ob das *Verfahren* "beste Regel je Gruppe aus der
Vergangenheit wählen" in den folgenden Jahren besser ist als eine Regel für alle (Walk-forward):

  Für jedes Testjahr Y ab `first_test_year`:
    Training = alle Trades mit Einstieg vor Y (wachsendes Fenster)
    je Gruppe (Sektor oder Aktie) die Regel mit dem besten Ø netto je Trade im Training wählen
    (mindestens `min_train` Trades je Regel in der Gruppe, sonst Standardregel)
    im Jahr Y nur die Trades dieser Regel in dieser Gruppe nehmen

Verfahren (vorab festgelegt, docs/experimente.md, Runde 3):
  global         eine Regel für alle, jedes Jahr neu gewählt (Kontrolle: hilft Wählen überhaupt?)
  sektor_regel   je Markt und Sektor die beste Regel
  sektor_sperre  je Markt und Sektor: Standardregel, oder gar nicht handeln, wenn sie im Training netto < 0 war
  aktie_regel    je Aktie die beste Regel
  aktie_sperre   je Aktie: Standardregel, oder gesperrt, wenn sie im Training netto < 0 war
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import fees, research
from .backtest import TradeResult
from .research import Variant


def menu() -> list[Variant]:
    """Die Regeln, aus denen je Gruppe gewählt wird (alle schon einzeln getestet, keine neuen Parameter)."""
    return [
        Variant("basis", "-", "aktuelle Regel (Halteband 60 %, Einstieg ab Rang 90 %)"),
        Variant("band70", "M", "Halteband 70 %", hz_override={"rank_exit": 0.70}),
        Variant("band50", "M", "Halteband 50 %", hz_override={"rank_exit": 0.50}),
        Variant("einstieg95", "M", "Einstieg erst ab Composite-Rang 95 %", entry_rank=0.95),
        Variant("risiko_momentum", "M", "Momentum je Volatilität mit Gewicht 0,15", extra_weights={"riskmom": 0.15}),
        Variant("marktampel", "M", "keine neuen Käufe unter der 200-Tage-Linie des Index", market_filter="ma200"),
    ]


SCHEMES = {
    "global": ("all", "regel", 100),
    "sektor_regel": ("sector", "regel", 30),
    "sektor_sperre": ("sector", "sperre", 30),
    "aktie_regel": ("ticker", "regel", 8),
    "aktie_sperre": ("ticker", "sperre", 5),
}


def _frame(results: dict[str, list[TradeResult]], sectors: dict[str, str]) -> pd.DataFrame:
    rows = []
    for name, res in results.items():
        for k, r in enumerate(res):
            rows.append({"variant": name, "k": k, "ticker": r.ticker, "market": r.market,
                         "sector": f"{r.market}|{sectors.get(r.ticker) or '?'}", "all": "alle",
                         "year": pd.Timestamp(r.entry_date).year, "month": pd.Timestamp(r.entry_date).to_period("M"),
                         "net": r.net_pct})
    return pd.DataFrame(rows)


def walk_forward(results: dict[str, list[TradeResult]], sectors: dict[str, str], scheme: str,
                 first_test_year: int = 2012) -> tuple[list[TradeResult], pd.DataFrame]:
    """Gibt die Trades zurück, die das Verfahren in den Testjahren genommen hätte, und die Wahl je Jahr/Gruppe."""
    level, mode, min_train = SCHEMES[scheme]
    df = _frame(results, sectors)
    last_year = int(df["year"].max())
    picked: list[TradeResult] = []
    choices = []
    for y in range(first_test_year, last_year + 1):
        train = df[df["year"] < y]
        test = df[df["year"] == y]
        groups = test[level].unique()
        stats = train.groupby([level, "variant"])["net"].agg(["mean", "count"])
        for g in groups:
            choice = "basis"
            if mode == "regel":
                best, best_mean = None, -np.inf
                for v in results:
                    if (g, v) in stats.index:
                        m, c = stats.loc[(g, v)]
                        if c >= min_train and m > best_mean:
                            best, best_mean = v, m
                choice = best or "basis"
            else:
                if (g, "basis") in stats.index:
                    m, c = stats.loc[(g, "basis")]
                    if c >= min_train and m < 0:
                        choice = "gesperrt"
            choices.append({"year": y, "group": g, "choice": choice})
            if choice == "gesperrt":
                continue
            sel = test[(test[level] == g) & (test["variant"] == choice)]
            picked.extend(results[choice][k] for k in sel["k"])
    return picked, pd.DataFrame(choices)


def compare(base: list[TradeResult], other: list[TradeResult], first_test_year: int) -> dict:
    """Ø netto je Trade und gepaarte Differenz je Einstiegsmonat in den Testjahren."""
    b = [r for r in base if pd.Timestamp(r.entry_date).year >= first_test_year]
    o = [r for r in other if pd.Timestamp(r.entry_date).year >= first_test_year]
    pdiff = research.paired_diff(b, o)

    def mean(x):
        return float(np.mean([r.net_pct for r in x])) if x else float("nan")
    alpha = (float(np.mean([r.net_pct - r.bench_pct for r in o])) if o else float("nan"))
    return {"trades": len(o), "avg_net_pct": round(mean(o), 2), "alpha_pct": round(alpha, 2),
            "diff_vs_basis_pct": round(pdiff["diff_pct"], 2), "t_diff": round(pdiff["t_diff"], 2),
            "months": pdiff["months"]}


def stability(choices: pd.DataFrame) -> float:
    """Anteil der Gruppen, deren Wahl im Folgejahr gleich bleibt (wenig = Wahl ist eher Zufall)."""
    if choices.empty:
        return float("nan")
    c = choices.sort_values(["group", "year"])
    same = c.groupby("group")["choice"].apply(lambda s: (s == s.shift()).iloc[1:].mean() if len(s) > 1 else np.nan)
    return float(same.mean())


def run_all(conn, markets: list[str], fm: fees.FeeModel, position_eur: float, first_test_year: int = 2012,
            slots: int = 3, capital: float = 1600.0, point_in_time: bool = True, depot: bool = True,
            max_n: int | None = None, log=print) -> dict:
    dfs, mk, sc, bench, shares = research.load(conn, markets, max_n)
    members = None
    if point_in_time:
        try:
            from . import survivorship
            members, _, note = survivorship.prepare(conn, dfs, mk, sc)
            log(note)
        except Exception as e:  # noqa: BLE001 - ohne gespeicherte Historie weiter mit heutigen Listen
            log(f"Zeitpunktgenaue Liste nicht verfügbar ({e}), weiter mit heutigen Indexmitgliedern.")
    first = min(df.index.min() for df in dfs.values())
    log(f"Runde 3 über {len(dfs)} Aktien ab {first.date()}, Position {position_eur:.0f} €, {fm.name}, "
        f"Testjahre ab {first_test_year}.")
    prep = research.prepare(dfs, mk, sc, bench, shares)
    results = {}
    for v in menu():
        log(f"  rechne Regel {v.name}: {v.note}")
        results[v.name] = research.run_variant(prep, v, fm, position_eur, members=members)
    rows = [{"verfahren": "basis (eine Regel, fest)", **compare(results["basis"], results["basis"], first_test_year),
             "stabil": None}]
    picked_all = {}
    for scheme in SCHEMES:
        picked, ch = walk_forward(results, sc, scheme, first_test_year)
        picked_all[scheme] = picked
        rows.append({"verfahren": scheme, **compare(results["basis"], picked, first_test_year),
                     "stabil": round(stability(ch), 2),
                     "gesperrt_anteil": round(float((ch["choice"] == "gesperrt").mean()), 2) if len(ch) else None})
    table = pd.DataFrame(rows)
    # Wie gut ist die Standardregel je Sektor (zur Information, nicht zur Auswahl)?
    df = _frame({"basis": results["basis"]}, sc)
    per_sector = (df.assign(part=np.where(df["year"] < first_test_year, "vorher", "test"))
                  .groupby(["sector", "part"])["net"].agg(["mean", "count"]).round(2).unstack("part"))
    out = {"table": table, "per_sector": per_sector, "results": results, "picked": picked_all}
    if depot:
        out["depot"] = depot_compare(conn, dfs, results["basis"], picked_all, fm, first_test_year, slots, capital, log)
    return out


def depot_compare(conn, dfs, base, picked_all, fm, first_test_year, slots, capital, log=print) -> pd.DataFrame:
    """Depot nach Kosten und Steuern (depotsim) ab dem ersten Testjahr: Median und Spannweite über 100 Läufe mit
    zufälliger Auswahl unter gleichwertigen Signalen, dazu der Welt-ETF."""
    from . import data, depotsim, vergleich
    etf, _ = vergleich.etf_series(conn)
    closes = {tk: df["Close"] for tk, df in dfs.items()}
    fx = data.fx_series(conn)
    cfg = depotsim.DepotConfig(capital=capital, slots=slots)
    start = pd.Timestamp(f"{first_test_year}-01-01")
    rows = []
    for name, res in [("basis", base)] + list(picked_all.items()):
        sel = [r for r in res if pd.Timestamp(r.entry_date) >= start]
        log(f"  Depot-Simulation {name} ({len(sel)} Trades)")
        real = depotsim.simulate(sel, closes, fx, fm, cfg, etf)
        spread = depotsim.spread_runs(sel, closes, fx, fm, cfg, etf, 100, real.get("etf_cagr_after_tax"))
        rows.append({"verfahren": name, "cagr_nach_steuer": _r(real.get("cagr_after_tax")),
                     "max_drawdown": _r(real.get("max_drawdown_pct")),
                     "etf_cagr_nach_steuer": _r(real.get("etf_cagr_after_tax")),
                     "median_100_laeufe": _r((spread or {}).get("cagr_median")),
                     "p10": _r((spread or {}).get("cagr_p10")), "p90": _r((spread or {}).get("cagr_p90")),
                     "schlaegt_etf_pct": _r((spread or {}).get("beat_etf_pct"))})
    return pd.DataFrame(rows)


def _r(x, d=1):
    return round(float(x), d) if x is not None and math.isfinite(float(x)) else None


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.spezial")
    ap.add_argument("--db")
    ap.add_argument("--markt", nargs="+", default=["us", "de"])
    ap.add_argument("--broker", default="tr")
    ap.add_argument("--tarif", default="bestpreis")
    ap.add_argument("--positionsgroesse", type=float, default=530.0)
    ap.add_argument("--plaetze", type=int, default=3)
    ap.add_argument("--kapital", type=float, default=1600.0)
    ap.add_argument("--testjahre-ab", type=int, default=2012)
    ap.add_argument("--heutige-listen", action="store_true", help="ohne zeitpunktgenaue S&P-500-Liste")
    ap.add_argument("--ohne-depot", action="store_true")
    ap.add_argument("--max-aktien", type=int)
    ap.add_argument("--csv")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model(a.broker, a.tarif)
    out = run_all(conn, a.markt, fm, a.positionsgroesse, a.testjahre_ab, a.plaetze, a.kapital,
                  point_in_time=not a.heutige_listen, depot=not a.ohne_depot, max_n=a.max_aktien)
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_rows", 200):
        print("\nWalk-forward je Trade (Testjahre):")
        print(out["table"].to_string(index=False))
        if "depot" in out:
            print("\nDepot nach Kosten und Steuern ab Testbeginn:")
            print(out["depot"].to_string(index=False))
        print("\nStandardregel je Sektor (Ø netto je Trade, Anzahl), vor und in den Testjahren:")
        print(out["per_sector"].to_string())
    if a.csv:
        out["table"].to_csv(a.csv, index=False)


if __name__ == "__main__":
    main()
