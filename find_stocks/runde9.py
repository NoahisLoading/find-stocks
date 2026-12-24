"""Runde 9: Neue Regel „Trendfolge am 52-Wochen-Hoch“ und Belastbarkeit je Markt (Vorab-Karte in docs/experimente.md).

Frage A: Die neue Regel (Varianten TF10, TF6) je Markt, nach Kosten und Steuern gegen den Welt-ETF.
Frage B: Dieselbe Skala für die Standardregel (momentum_trend long, Mittel-Horizont, unverändert), je Markt.
Die Etiketten (belastbar / schwach / nicht belegt) schreibt `etiketten` nach config/signal_evidence.yaml; die App
zeigt sie an jedem Signal.

    python -m find_stocks.runde7 laden --db KOPIE.db   # 20 Jahre Kurse aller Märkte (braucht Yahoo)
    python -m find_stocks.runde9 --db KOPIE.db          # Test, Tabellen nach runde9-ergebnis/
    python -m find_stocks.runde9 --db KOPIE.db --etiketten   # zusätzlich die Etiketten für die App schreiben
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import backtest, config, data, fees, markets, research, runde4, runde7, vergleichsindex
from .backtest import TradeResult
from .indicators import features
from .research import Variant

SETUP = "trend_hoch"
VARIANTS = {"TF10": 10.0, "TF6": 6.0}
MAIN = "TF10"
MIN_TRADES = 100


# ---------------------------------------------------------------- Regel

def entry_flags(f: pd.DataFrame) -> np.ndarray:
    """Neues 52-Wochen-Schlusshoch, Kurs über MA200, MA50 über MA200 (ohne Umsatzfilter)."""
    close = f["close"]
    prior_max = close.shift(1).rolling(252, min_periods=252).max()
    ok = (close > prior_max) & (close > f["ma200"]) & (f["ma50"] > f["ma200"])
    return ok.fillna(False).to_numpy(dtype=bool)


def trailing_exit(close: np.ndarray, atr: np.ndarray, e: int, entry_px: float, k: float) -> int | None:
    """Tag j, an dessen Schluss der Kurs unter dem Nachzieh-Stop liegt (Verkauf am Folgetag), sonst None.
    Stop = höchster Schluss seit Kauf − k × ATR22 (vom jeweiligen Tag), steigt nur; Anfangs-Stop vom Kaufkurs."""
    a0 = atr[e - 1] if np.isfinite(atr[e - 1]) else atr[e]
    stop = entry_px - k * a0
    hi = -np.inf
    for j in range(e, len(close)):
        c = close[j]
        if not np.isfinite(c):
            continue
        if c < stop:
            return j
        hi = max(hi, c)
        if np.isfinite(atr[j]):
            stop = max(stop, hi - k * atr[j])
    return None


def trend_trades(dfs: dict[str, pd.DataFrame], mk: dict[str, str], bench: dict[str, pd.DataFrame],
                 fm: fees.FeeModel, position_eur: float, k: float, feats: dict | None = None) -> list[TradeResult]:
    s = config.settings()
    min_px, min_turn = float(s.get("min_price", 2.0)), float(s.get("min_avg_turnover_eur", 0))
    out: list[TradeResult] = []
    for tk, df in dfs.items():
        f = feats.get(tk) if feats else None
        if f is None:
            if len(df) <= 260:
                continue
            f = features(df)
        mkt = mk.get(tk, "us")
        idx = f.index
        close = f["close"].to_numpy(dtype=float)
        atr = f["atr22"].to_numpy(dtype=float)
        turn = f["turnover20"].to_numpy(dtype=float) * markets.approx_eur(markets.currency_of(tk))
        sig = entry_flags(f) & (close >= min_px) & (turn >= min_turn) & np.isfinite(atr)
        n = len(idx)
        free_from = 260
        for i in np.flatnonzero(sig):
            if i < free_from or i + 1 >= n:
                continue
            r = trade_ab(tk, df, f, i, mkt, bench.get(mkt), fm, position_eur, k)
            if r is None:
                continue
            free_from = i + 1 + r.days + 1   # neuer Kauf erst nach dem Verkauf und mit neuem Hoch
            out.append(r)
    return out


def trade_ab(tk: str, df: pd.DataFrame, f: pd.DataFrame, i: int, mkt: str, b: pd.DataFrame | None, fm: fees.FeeModel,
             position_eur: float, k: float) -> TradeResult | None:
    """Ein Trade mit Signal an Zeile i von f: Kauf zur nächsten Eröffnung, Verkauf nach dem Nachzieh-Stop."""
    idx, n = f.index, len(f)
    close = f["close"].to_numpy(dtype=float)
    atr = f["atr22"].to_numpy(dtype=float)
    opn = df["Open"].reindex(idx).to_numpy(dtype=float)
    e = i + 1
    entry_px = opn[e]
    if not (np.isfinite(entry_px) and entry_px > 0):
        return None
    j = trailing_exit(close, atr, e, entry_px, k)
    if j is not None and j + 1 < n and np.isfinite(opn[j + 1]):
        x, exit_px, reason = j + 1, opn[j + 1], "trailing"
    else:
        x, exit_px, reason = n - 1, close[n - 1], "offen"
    gross = exit_px / entry_px - 1
    sp = fees.spread_pct(f["turnover20"].iat[i] * markets.approx_eur(markets.currency_of(tk)), mkt)
    cost = (fm.order_fee(position_eur) + fm.order_fee(position_eur * (1 + gross))) / position_eur * 100 + sp
    bench_ret = 0.0
    if b is not None and not b.empty:
        b0, b1 = b["Close"].asof(idx[e]), b["Close"].asof(idx[x])
        if np.isfinite(b0) and np.isfinite(b1) and b0 > 0:
            bench_ret = (b1 / b0 - 1) * 100
    mom = f["mom_12_1"].iat[i]
    return TradeResult(tk, SETUP, "long", "mittel", idx[i], int(x - e), gross * 100, gross * 100 - cost,
                       reason, cost, bench_ret, float(mom * 100) if np.isfinite(mom) else float("nan"),
                       mkt, sp, idx[e], idx[x], float(entry_px), "mittel")


# ---------------------------------------------------------------- Einstufung

ALPHA_KURSINDEX = ("alpha_pct", "t_alpha")       # bis 24. 12. 2026: Index meist ohne Dividenden, t mit Monats-Clustern
ALPHA_DIVIDENDEN = ("alpha_div_pct", "t_alpha_nw")   # seit Runde 34: Index-ETF mit Dividenden, t nach Newey-West


def label(name: str, pt: pd.DataFrame, dep: pd.DataFrame, full: str, halves: list[str],
          alpha: tuple[str, str] = ALPHA_KURSINDEX) -> dict:
    """Vorab festgelegte Skala (docs/experimente.md, Runde 9), Schwelle t ≥ 2. `alpha` wählt Vergleichsindex und t-Wert
    aus runde7.per_trade: Die Etiketten der App nutzen ALPHA_DIVIDENDEN (Runde 34), ältere Runden zum Nachrechnen den
    Kursindex. Ohne Vergleichsreihe (weniger als 90 % der Trades) ist das Alpha nicht belegt."""
    a_col, t_col = alpha
    t = pt[pt["markt"] == name].set_index("zeitraum")
    d = dep[dep["markt"] == name].set_index("zeitraum")
    num = lambda v: float(v) if v is not None and pd.notna(v) else float("-inf")  # noqa: E731
    has = full in t.index and all(h in t.index for h in halves)
    ok_n = has and t.loc[full, "trades"] >= MIN_TRADES
    ok_alpha = (has and a_col in t.columns and all(num(t.loc[h, a_col]) > 0 for h in halves)
                and num(t.loc[full, t_col]) >= 2)
    if alpha == ALPHA_DIVIDENDEN and has:
        ok_alpha = ok_alpha and t.loc[full, "mit_vergleich"] >= backtest.INDEX_MIN_ANTEIL * t.loc[full, "trades"]
    dhas = full in d.index and all(h in d.index for h in halves) and "median" in d.columns
    ok_dep = dhas and (num(d.loc[full, "median"]) > num(d.loc[full, "etf"])
                       and all(num(d.loc[h, "median"]) > num(d.loc[h, "etf"]) for h in halves)
                       and num(d.loc[full, "schlaegt_etf_pct"]) >= 60)
    ok_dd = dhas and num(d.loc[full, "rueckgang_median"]) >= num(d.loc[full, "etf_rueckgang"]) - 5
    stufe = "belastbar" if (ok_n and ok_alpha and ok_dep and ok_dd) else "schwach" if (ok_n and ok_alpha) \
        else "nicht belegt"
    return {"markt": name, "≥100 Trades": bool(ok_n), "Alpha beide Hälften, t≥2": bool(ok_alpha),
            "Depot über ETF (ganz, Hälften, ≥60 %)": bool(ok_dep), "Rückgang ≤ ETF+5": bool(ok_dd), "stufe": stufe}


# ---------------------------------------------------------------- Depot je Zeitraum

def depot(conn, dfs, results: dict[str, list[TradeResult]], fm: fees.FeeModel, periods: list[tuple[str, str | None]],
          slots: int = 3, capital: float = 1600.0, runs: int = 200, log=print, fx=None) -> pd.DataFrame:
    """Wie runde4.depot, aber Depot und ETF über das ganze Zeitfenster des Zeitraums (Periodenanfang bis -ende,
    depotsim.DepotConfig.start/end), nicht ab dem ersten Trade der Variante (Prüfer-Fund 5). Der ETF nutzt den
    Freibetrag jährlich wie das Depot (DepotConfig.etf_harvest)."""
    from . import depotsim, vergleich
    etf, segs = vergleich.etf_series(conn)
    log(f"ETF-Reihe: {vergleich.label(segs)}")
    closes = {tk: df["Close"] for tk, df in dfs.items()}
    fx = data.fx_series(conn) if fx is None else fx
    last_day = max((c.index[-1] for c in closes.values() if len(c)), default=None)
    rows = []
    for p0, p1 in periods:
        a = pd.Timestamp(p0)
        b = pd.Timestamp(p1) if p1 else None
        w_end = (b - pd.Timedelta(days=1)) if b is not None else last_day
        cfg = depotsim.DepotConfig(capital=capital, slots=slots, start=a, end=w_end)
        for name, res in results.items():
            sel = [r for r in res if pd.Timestamp(r.entry_date) >= a and (b is None or pd.Timestamp(r.entry_date) < b)]
            if b is not None:   # Zeitraum hart beenden: Trades, die darüber hinaus laufen, am Ende bewerten
                sel = [runde4._cut(r, b, closes) for r in sel]
            lbl = runde7._label(p0, p1)
            log(f"  Depot {lbl} {name} ({len(sel)} Trades)")
            if not sel:
                rows.append({"zeitraum": lbl, "variante": name})
                continue
            real = depotsim.simulate(sel, closes, fx, fm, cfg, etf)
            if not real.get("trades"):
                rows.append({"zeitraum": lbl, "variante": name})
                continue
            sp = depotsim.spread_runs(sel, closes, fx, fm, cfg, etf, runs, real.get("etf_cagr_after_tax"))
            rows.append({"zeitraum": lbl, "variante": name,
                         "median": runde7._r((sp or {}).get("cagr_median")), "p10": runde7._r((sp or {}).get("cagr_p10")),
                         "p90": runde7._r((sp or {}).get("cagr_p90")),
                         "etf": runde7._r(real.get("etf_cagr_after_tax")),
                         "schlaegt_etf_pct": runde7._r((sp or {}).get("beat_etf_pct"), 0),
                         "rueckgang_median": runde7._r((sp or {}).get("dd_median"), 0),
                         "etf_rueckgang": runde7._r(real.get("etf_max_drawdown_pct"), 0),
                         "steuer": runde7._r(real.get("tax_total"), 0), "gebuehren": runde7._r(real.get("fees_total"), 0)})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- Lauf

def run_all(conn, fm: fees.FeeModel, keys: list[str] | None = None, position_eur: float = 530.0,
            first_test_year: int = 2012, split_year: int = 2019, slots: int = 3, capital: float = 1600.0,
            runs: int = 200, log=print, rules: list[str] | None = None) -> dict:
    keys = keys or markets.all_keys()
    periods = [(f"{first_test_year}-01-01", None), (f"{first_test_year}-01-01", f"{split_year}-01-01"),
               (f"{split_year}-01-01", None)]
    full = runde7._label(*periods[0])
    halves = [runde7._label(*p) for p in periods[1:]]
    fx = data.fx_book(conn)
    rules = rules or ["standard"] + list(VARIANTS)
    results: dict[str, dict[str, list[TradeResult]]] = {r: {} for r in rules}
    closes_all: dict[str, pd.Series] = {}
    for k in keys:
        log(f"rechne {k}")
        dfs, mk, sc, bench, shares = research.load(conn, [k], scan_only=False)
        log(f"  {len(dfs)} Aktien mit Kursen")
        closes_all.update({tk: df["Close"] for tk, df in dfs.items()})
        if len(dfs) < 20:
            continue
        prep = research.prepare(dfs, mk, sc, bench, shares)
        if "standard" in rules:
            results["standard"][k] = research.run_variant(prep, Variant("basis", "-", "Standardregel"), fm,
                                                          position_eur)
        for v, kk in VARIANTS.items():
            if v in rules:
                results[v][k] = trend_trades(dfs, mk, bench, fm, position_eur, kk, prep.feats)
                for t in results[v][k]:
                    t.exit_at_open = t.reason == "trailing"   # Nachzieh-Stop: Verkauf zur nächsten Eröffnung
        vgl, info = vergleichsindex.reihe(conn, k)
        log(f"  Vergleich mit Dividenden: {info['ticker']} ab {info['ab']}, {info['verworfen']} Tage verworfen")
        for r in rules:
            vergleichsindex.ergaenzen(results[r][k], {k: vgl})
        log("  Trades: " + ", ".join(f"{r} {len(results[r][k])}" for r in rules))
    pt_rows, dep_frames, verdicts = [], [], []
    dfs_proxy = {tk: pd.DataFrame({"Close": s}) for tk, s in closes_all.items()}
    for r in rules:
        per = dict(results[r])
        per["alle"] = [x for res in results[r].values() for x in res]
        for name, res in per.items():
            for row in runde7.per_trade(name, res, periods):
                pt_rows.append({"regel": r, **row})
        log(f"Depot {r}")
        dep = depot(conn, dfs_proxy, {n: v for n, v in per.items() if v}, fm, periods, slots, capital, runs,
                    log, fx=fx).rename(columns={"variante": "markt"})
        dep.insert(0, "regel", r)
        dep_frames.append(dep)
    pt = pd.DataFrame(pt_rows)
    dep = pd.concat(dep_frames, ignore_index=True)
    for r in rules:
        for name in list(results[r]) + ["alle"]:
            sel = pt[pt["regel"] == r], dep[dep["regel"] == r], full, halves
            verdicts.append({"regel": r, **label(name, *sel, alpha=ALPHA_DIVIDENDEN),
                             "stufe_kursindex": label(name, *sel)["stufe"]})
    return {"trades": pt, "depot": dep, "urteil": pd.DataFrame(verdicts), "results": results}


def chosen_variant(verdict: pd.DataFrame) -> str | None:
    """Vorab: die Variante mit mehr belastbaren Märkten (ohne „alle“), bei Gleichstand TF10; keine, wenn nirgends."""
    v = verdict[(verdict["markt"] != "alle") & (verdict["stufe"] == "belastbar")]
    counts = {name: int((v["regel"] == name).sum()) for name in VARIANTS}
    best = max(counts.values())
    if best == 0:
        return None
    return MAIN if counts[MAIN] == best else max(counts, key=counts.get)


def write_labels(verdict: pd.DataFrame, path: Path, stand: str) -> dict:
    """Etiketten je Regel und Markt für die App (markets.evidence)."""
    import yaml
    tf = chosen_variant(verdict)
    keep: dict = {}
    if path.exists():   # Etiketten anderer Runden (z. B. momentum_down aus Runde 11) nicht überschreiben
        keep = {k: v for k, v in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).items()
                if k not in ("stand", "quelle", "trend_variante", "trend_k", "momentum_trend", SETUP)}
    out: dict = {"stand": stand, "quelle": "Runde 9, docs/experimente.md", "trend_variante": tf,
                 "trend_k": VARIANTS.get(tf) if tf else None, "momentum_trend": {}, SETUP: {}}
    for _, row in verdict.iterrows():
        if row["markt"] == "alle":
            continue
        if row["regel"] == "standard":
            out["momentum_trend"][row["markt"]] = row["stufe"]
        elif row["regel"] == tf:
            out[SETUP][row["markt"]] = row["stufe"]
    out.update(keep)
    path.write_text("# Erzeugt von python -m find_stocks.runde9 --etiketten. Nicht von Hand ändern.\n"
                    + yaml.safe_dump(out, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> None:
    import argparse
    from datetime import date

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde9")
    ap.add_argument("--db")
    ap.add_argument("--markt", nargs="+", choices=markets.all_keys())
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--aus", default="runde9-ergebnis")
    ap.add_argument("--etiketten", action="store_true", help="Etiketten nach config/signal_evidence.yaml schreiben")
    ap.add_argument("--regel", nargs="+", choices=["standard"] + list(VARIANTS), help="nur diese Regeln (parallel)")
    ap.add_argument("--urteile", nargs="+", help="nur Etiketten aus vorhandenen urteil.csv schreiben (Teilläufe)")
    a = ap.parse_args(argv)
    if a.urteile:
        verdict = pd.concat([pd.read_csv(f) for f in a.urteile], ignore_index=True)
        print(write_labels(verdict, Path(__file__).parent / "config" / "signal_evidence.yaml", date.today().isoformat()))
        return
    conn = db.connect(Path(a.db) if a.db else None)
    out = run_all(conn, fees.model("tr", "bestpreis"), a.markt, runs=a.laeufe, rules=a.regel)
    Path(a.aus).mkdir(parents=True, exist_ok=True)
    for k in ("trades", "depot", "urteil"):
        out[k].to_csv(Path(a.aus) / f"{k}.csv", index=False)
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_rows", 500):
        print("\nJe Trade, gegen den eigenen Index (Alpha), netto nach Kosten:")
        print(out["trades"].to_string(index=False))
        print("\nDepot nach Kosten und Steuern, % pro Jahr:")
        print(out["depot"].to_string(index=False))
        print("\nUrteil (Vorab-Skala):")
        print(out["urteil"].to_string(index=False))
    if a.etiketten:
        path = Path(__file__).parent / "config" / "signal_evidence.yaml"
        print(write_labels(out["urteil"], path, date.today().isoformat()))


if __name__ == "__main__":
    main()
