"""Runde 4: Nur bei Marktstärke kaufen, Momentum plus Qualität (Vorab-Karte in docs/experimente.md).

Gemessen wird, was im Depot nach Kosten und Steuern übrig bleibt, gegen den Welt-ETF (depotsim), nicht nur der
Ø je Trade: Ein Marktfilter verbessert vor allem das Depot (weniger Absturz, Bargeld statt Aktien), je Trade kaum.

Varianten:
  R1_ampel200             Kauf nur, wenn der Index über seiner 200-Tage-Linie liegt
  R2_breite               Kauf nur, wenn mehr als die Hälfte der Aktien des Marktes über ihrer 200-Tage-Linie liegt
  R3_abs_momentum         Kauf nur, wenn der Index in 12 Monaten gestiegen ist
  Q1_risiko_momentum      Momentum je Volatilität mit Gewicht 0,15
  Q2_ruhige_aktien        Kauf nur bei Aktien, die weniger schwanken als ihr Sektor
  K1_ampel_plus_qualitaet R1 + Q1
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import fees, research
from .backtest import TradeResult
from .research import Variant


def variants() -> list[Variant]:
    return [
        Variant("basis", "-", "aktuelle Regel (Halteband 60 %, Einstieg ab Rang 90 %)"),
        Variant("R1_ampel200", "R", "Kauf nur, wenn der Index über seiner 200-Tage-Linie liegt", market_filter="ma200"),
        Variant("R2_breite", "R", "Kauf nur, wenn mehr als 50 % der Aktien des Marktes über ihrer MA200 liegen",
                market_filter="breite"),
        Variant("R3_abs_momentum", "R", "Kauf nur, wenn der Index in 12 Monaten gestiegen ist",
                market_filter="abs12"),
        Variant("Q1_risiko_momentum", "Q", "Momentum je Volatilität mit Gewicht 0,15", extra_weights={"riskmom": 0.15}),
        Variant("Q2_ruhige_aktien", "Q", "Kauf nur, wenn die Aktie weniger schwankt als ihr Sektor",
                filter_on="lowvol"),
        Variant("K1_ampel_plus_qualitaet", "K", "R1 und Q1 zusammen", market_filter="ma200",
                extra_weights={"riskmom": 0.15}),
    ]


def add_market_flags(prep: research.Prepared) -> dict[str, pd.Series]:
    """Ergänzt je Markt die Spalten "breite" (Anteil Aktien über MA200 > 50 %) und "abs12" (Index 12 Monate > 0).
    Gibt den Anteil der Aktien über MA200 je Markt zurück (zur Information)."""
    share = {}
    for mkt, mf in prep.market.items():
        tks = [tk for tk, m in prep.markets.items() if m == mkt and tk in prep.feats]
        above = pd.DataFrame({tk: (prep.feats[tk]["close"] > prep.feats[tk]["ma200"]).where(
            prep.feats[tk]["ma200"].notna()) for tk in tks})
        valid = above.notna().sum(axis=1)
        frac = (above.fillna(0).sum(axis=1) / valid.replace(0, np.nan)).where(valid >= 20)
        frac = frac.reindex(mf.index, method="ffill")
        mf["breite"] = (frac > 0.5).where(frac.notna(), True).astype(bool)
        c = mf["close"]
        r12 = c / c.shift(252) - 1
        mf["abs12"] = (r12 > 0).where(r12.notna(), True).astype(bool)
        share[mkt] = frac
    prep.extra_z["lowvol"] = prep.panel.z["lowvol"]
    return share


def per_trade(results: dict[str, list[TradeResult]], start: pd.Timestamp) -> pd.DataFrame:
    base = [r for r in results["basis"] if pd.Timestamp(r.entry_date) >= start]
    rows = []
    for name, res in results.items():
        sel = [r for r in res if pd.Timestamp(r.entry_date) >= start]
        pdiff = research.paired_diff(base, sel) if name != "basis" else {"diff_pct": float("nan"),
                                                                        "t_diff": float("nan")}
        rows.append({"variante": name, "trades": len(sel),
                     "avg_net_pct": _r(np.mean([r.net_pct for r in sel]) if sel else None, 2),
                     "alpha_pct": _r(np.mean([r.net_pct - r.bench_pct for r in sel]) if sel else None, 2),
                     "diff_vs_basis": _r(pdiff["diff_pct"], 2), "t_diff": _r(pdiff["t_diff"], 1)})
    return pd.DataFrame(rows)


def depot(conn, dfs, results: dict[str, list[TradeResult]], fm: fees.FeeModel, periods: list[tuple[str, str | None]],
          slots: int = 3, capital: float = 1600.0, runs: int = 200, log=print, fx=None,
          size_fn=None, trade_size_fn=None) -> pd.DataFrame:
    """fx: Devisen für die Depot-Simulation, Standard EUR/USD (data.fx_book für Aktien in mehreren Währungen)."""
    """Depot nach Kosten und Steuern je Variante und Zeitraum (Einstieg im Zeitraum), Median über `runs` Läufe."""
    from . import data, depotsim, vergleich
    etf, segs = vergleich.etf_series(conn)
    log(f"ETF-Reihe: {vergleich.label(segs)}")
    closes = {tk: df["Close"] for tk, df in dfs.items()}
    fx = data.fx_series(conn) if fx is None else fx
    cfg = depotsim.DepotConfig(capital=capital, slots=slots, size_fn=size_fn, trade_size_fn=trade_size_fn)
    rows = []
    for p0, p1 in periods:
        a = pd.Timestamp(p0)
        b = pd.Timestamp(p1) if p1 else None
        for name, res in results.items():
            sel = [r for r in res if pd.Timestamp(r.entry_date) >= a and (b is None or pd.Timestamp(r.entry_date) < b)]
            if b is not None:   # Zeitraum hart beenden: Trades, die darüber hinaus laufen, am Ende bewerten
                sel = [_cut(r, b, closes) for r in sel]
            label = f"{p0[:4]}–{int(p1[:4]) - 1 if p1 else 2026}"
            log(f"  Depot {label} {name} ({len(sel)} Trades)")
            if not sel:
                rows.append({"zeitraum": label, "variante": name})
                continue
            real = depotsim.simulate(sel, closes, fx, fm, cfg, etf)
            sp = depotsim.spread_runs(sel, closes, fx, fm, cfg, etf, runs, real.get("etf_cagr_after_tax"))
            rows.append({"zeitraum": label, "variante": name,
                         "median": _r((sp or {}).get("cagr_median")), "p10": _r((sp or {}).get("cagr_p10")),
                         "p90": _r((sp or {}).get("cagr_p90")),
                         "etf": _r(real.get("etf_cagr_after_tax")),
                         "schlaegt_etf_pct": _r((sp or {}).get("beat_etf_pct"), 0),
                         "rueckgang_median": _r((sp or {}).get("dd_median"), 0),
                         "etf_rueckgang": _r(real.get("etf_max_drawdown_pct"), 0),
                         "steuer": _r(real.get("tax_total"), 0), "gebuehren": _r(real.get("fees_total"), 0)})
    return pd.DataFrame(rows)


def _cut(r: TradeResult, end: pd.Timestamp, closes: dict[str, pd.Series]) -> TradeResult:
    """Trade, der nach `end` endet, am letzten Handelstag vor `end` zum Schlusskurs beenden."""
    if r.exit_day is None or pd.Timestamp(r.exit_day) < end:
        return r
    s = closes.get(r.ticker)
    s = s[s.index < end] if s is not None else None
    if s is None or s.empty or not np.isfinite(r.entry_px) or r.entry_px <= 0:
        return r
    import copy
    c = copy.copy(r)
    c.exit_day = s.index[-1]
    c.gross_pct = (float(s.iloc[-1]) / r.entry_px - 1) * 100
    return c


def judge(dep: pd.DataFrame, full: str, halves: list[str]) -> pd.DataFrame:
    """Vorab festgelegtes Kriterium je Variante."""
    out = []
    for name in dep["variante"].unique():
        if name == "basis":
            continue
        d = dep[dep["variante"] == name].set_index("zeitraum")
        b = dep[dep["variante"] == "basis"].set_index("zeitraum")
        ok_full = d.loc[full, "median"] > d.loc[full, "etf"] and d.loc[full, "median"] > b.loc[full, "median"]
        ok_beat = d.loc[full, "schlaegt_etf_pct"] >= 60
        ok_halves = all(d.loc[h, "median"] > d.loc[h, "etf"] for h in halves)
        out.append({"variante": name, "über ETF und Basis": bool(ok_full), "≥ 60 % der Läufe": bool(ok_beat),
                    "beide Hälften": bool(ok_halves), "bestanden": bool(ok_full and ok_beat and ok_halves)})
    return pd.DataFrame(out)


def _r(x, d=1):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, d) if math.isfinite(x) else None


def run_all(conn, markets, fm, position_eur=530.0, first_test_year=2012, split_year=2019, slots=3, capital=1600.0,
            runs=200, point_in_time=False, max_n=None, log=print) -> dict:
    dfs, mk, sc, bench, shares = research.load(conn, markets, max_n)
    members = None
    if point_in_time:
        from . import survivorship
        members, _, note = survivorship.prepare(conn, dfs, mk, sc)
        log(note)
    log(f"Runde 4 über {len(dfs)} Aktien, Position {position_eur:.0f} €, {fm.name}, Test ab {first_test_year}.")
    prep = research.prepare(dfs, mk, sc, bench, shares)
    breadth = add_market_flags(prep)
    results = {}
    for v in variants():
        log(f"  rechne {v.name}: {v.note}")
        results[v.name] = research.run_variant(prep, v, fm, position_eur, members=members)
    start = pd.Timestamp(f"{first_test_year}-01-01")
    trade_table = per_trade(results, start)
    periods = [(f"{first_test_year}-01-01", None), (f"{first_test_year}-01-01", f"{split_year}-01-01"),
               (f"{split_year}-01-01", None)]
    dep = depot(conn, dfs, results, fm, periods, slots, capital, runs, log)
    labels = sorted(dep["zeitraum"].unique())
    full = f"{first_test_year}–2026"
    halves = [x for x in labels if x != full]
    # Wie oft ist die Kaufsperre aktiv (Anteil Handelstage ab Testbeginn)?
    sperre = {}
    for mkt, mf in prep.market.items():
        m = mf[mf.index >= start]
        sperre[mkt] = {k: round(float((~m[k].astype(bool)).mean()) * 100, 0) for k in ("ma200", "breite", "abs12")}
    return {"trades": trade_table, "depot": dep, "urteil": judge(dep, full, halves), "sperre": sperre,
            "results": results, "breadth": breadth}


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde4")
    ap.add_argument("--db")
    ap.add_argument("--markt", nargs="+", default=["us", "de"])
    ap.add_argument("--broker", default="tr")
    ap.add_argument("--tarif", default="bestpreis")
    ap.add_argument("--positionsgroesse", type=float, default=530.0)
    ap.add_argument("--plaetze", type=int, default=3)
    ap.add_argument("--kapital", type=float, default=1600.0)
    ap.add_argument("--testjahre-ab", type=int, default=2012)
    ap.add_argument("--teilung", type=int, default=2019)
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--zeitpunktgenau", action="store_true", help="zeitpunktgenaue S&P-500-Liste (nach "
                    "find-stocks daten ausgeschiedene)")
    ap.add_argument("--max-aktien", type=int)
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model(a.broker, a.tarif)
    out = run_all(conn, a.markt, fm, a.positionsgroesse, a.testjahre_ab, a.teilung, a.plaetze, a.kapital, a.laeufe,
                  a.zeitpunktgenau, a.max_aktien)
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_rows", 200):
        print("\nJe Trade ab Testbeginn (gepaart gegen basis):")
        print(out["trades"].to_string(index=False))
        print("\nDepot nach Kosten und Steuern, % pro Jahr (Median und 10.–90. Perzentil der Läufe):")
        print(out["depot"].to_string(index=False))
        print("\nKaufsperre aktiv, % der Handelstage:", out["sperre"])
        print("\nUrteil (Vorab-Kriterium):")
        print(out["urteil"].to_string(index=False))


if __name__ == "__main__":
    main()
