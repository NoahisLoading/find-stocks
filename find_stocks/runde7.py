"""Runde 7: Tragen die Signalregeln auch auf Nebenwerten und weiteren Ländern? (Vorab-Karte in docs/experimente.md)

Gleiche Regel wie im Live-Scan (momentum_trend long, Mittel-Horizont mit den bestehenden Exits: ATR-Stop,
Chandelier-Trailing, Halteband 60 %, Zeitstops), unverändert. Jeder Markt wird für sich gerankt und mit seinem eigenen
Index verglichen, genau wie er in den Scan käme. Die Kontrolle ist der heutige Scan (Märkte "us" und "de").

    python -m find_stocks.runde7 laden            # Indexlisten + 20 Jahre Kurse, Indizes, Devisen (braucht Yahoo)
    python -m find_stocks.runde7 test             # Backtest je Markt, Depot nach Steuern, Urteil
    python -m find_stocks.runde7 laufzeit         # Aufbau des Scan-Kontexts mit allen Märkten stoppen
"""
from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import backtest, data, fees, markets, research, runde4, universe
from .backtest import TradeResult
from .research import Variant

CONTROL = ["us", "de"]
CANDIDATES = [m for m in markets.all_keys() if m not in CONTROL]
START = "2006-12-01"


# ---------------------------------------------------------------- Daten laden

def load_history(conn, keys: list[str], start: str = START, batch: int = 40, log=print) -> dict:
    """Indexlisten der Märkte laden und für alle Werte, Vergleichsindizes und Devisen die volle Historie holen.
    Schneller als data.backfill (40 Werte je Abruf statt einzeln)."""
    n = universe.refresh(conn, None, log=log)   # alle Märkte, damit Werte in mehreren Listen richtig zugeordnet sind
    log(f"Universum: {n} Aktien")
    secs = universe.load_markets(conn, keys)
    tickers = ([x["ticker"] for x in secs] + [markets.benchmark(k) for k in keys]
               + [markets.MARKETS[k].etf for k in keys] + markets.fx_tickers())
    tickers = list(dict.fromkeys(tickers))
    todo = []
    for tk in tickers:
        first = conn.execute("SELECT MIN(date) AS d FROM prices WHERE ticker=?", (tk,)).fetchone()["d"]
        if not first or first > "2007-02-01":
            todo.append(tk)
    log(f"{len(todo)} von {len(tickers)} Werten brauchen die volle Historie ab {start}")
    got, t0 = 0, time.time()
    for i in range(0, len(todo), batch):
        chunk = todo[i:i + batch]
        for tk, df in data.download(chunk, start, log=log).items():
            if df is None or df.empty:
                continue
            conn.execute("DELETE FROM prices WHERE ticker=?", (tk,))
            data.store_prices(conn, tk, df)
            got += 1
        conn.commit()
        log(f"  {min(i + batch, len(todo))}/{len(todo)} ({time.time() - t0:.0f} s)")
        time.sleep(1.0)
    cover = {}
    for k in keys:
        tks = [x["ticker"] for x in secs if x["market"] == k]
        firsts = [conn.execute("SELECT MIN(date) AS d FROM prices WHERE ticker=?", (t,)).fetchone()["d"] for t in tks]
        cover[k] = {"aktien": len(tks), "mit_kursen": sum(1 for f in firsts if f),
                    "ab_2011": sum(1 for f in firsts if f and f <= "2011-01-31")}
    return {"geladen": got, "abdeckung": cover}


# ---------------------------------------------------------------- Test

def _period(res: list[TradeResult], a: str, b: str | None) -> list[TradeResult]:
    ta, tb = pd.Timestamp(a), pd.Timestamp(b) if b else None
    return [r for r in res if pd.Timestamp(r.entry_date) >= ta and (tb is None or pd.Timestamp(r.entry_date) < tb)]


def _r(x, d=1):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, d) if math.isfinite(x) else None


def per_trade(name: str, res: list[TradeResult], periods: list[tuple[str, str | None]]) -> list[dict]:
    rows = []
    for a, b in periods:
        sel = _period(res, a, b)
        alpha = np.array([r.net_pct - r.bench_pct for r in sel])
        n = len(sel)
        t_naiv = (alpha.mean() / (alpha.std(ddof=1) / math.sqrt(n))) if n > 2 and alpha.std(ddof=1) > 0 else float("nan")
        # t mit Monats-Clustern: Trades je Einstiegsmonat mitteln, t über die Monatsmittel (backtest.t_cluster)
        t, _ = backtest.t_cluster(alpha, [r.entry_date for r in sel]) if n else (float("nan"), 0)
        # Alpha gegen den Index-ETF mit Dividenden, t nach Newey-West (Runde 34); None ohne Vergleichsreihe
        vgl = [r for r in sel if math.isfinite(r.bench_div_pct)]
        alpha_div = np.array([r.net_pct - r.bench_div_pct for r in vgl])
        t_nw, _ = (backtest.t_newey_west(alpha_div, [r.entry_date for r in vgl], float(np.mean([r.days for r in vgl])))
                   if vgl else (float("nan"), 0))
        rows.append({"markt": name, "zeitraum": _label(a, b), "trades": n,
                     "aktien": len({r.ticker for r in sel}),
                     "netto_pct": _r(np.mean([r.net_pct for r in sel]) if n else None, 2),
                     "index_pct": _r(np.mean([r.bench_pct for r in sel]) if n else None, 2),
                     "alpha_pct": _r(alpha.mean() if n else None, 2), "t_alpha": _r(t, 1), "t_alpha_naiv": _r(t_naiv, 1),
                     "mit_vergleich": len(vgl),
                     "alpha_div_pct": _r(alpha_div.mean() if vgl else None, 2), "t_alpha_nw": _r(t_nw, 2),
                     "trefferquote": _r(np.mean([r.net_pct > 0 for r in sel]) * 100 if n else None, 0),
                     "kosten_pct": _r(np.mean([r.cost_pct for r in sel]) if n else None, 2),
                     "haltetage": _r(np.mean([r.days for r in sel]) if n else None, 0)})
    return rows


def _label(a: str, b: str | None) -> str:
    return f"{a[:4]}–{int(b[:4]) - 1 if b else 2026}"


def run_market(conn, keys: list[str], fm: fees.FeeModel, position_eur: float, log=print):
    """Trades der Standardregel über die Märkte `keys` (jeder Markt für sich gerankt)."""
    dfs, mk, sc, bench, shares = research.load(conn, keys, scan_only=False)
    log(f"  {'+'.join(keys)}: {len(dfs)} Aktien mit Kursen")
    if len(dfs) < 20:
        return dfs, []
    prep = research.prepare(dfs, mk, sc, bench, shares)
    res = research.run_variant(prep, Variant("basis", "-", "Standardregel"), fm, position_eur)
    return dfs, res


def judge(name: str, pt: pd.DataFrame, dep: pd.DataFrame, full: str, halves: list[str]) -> dict:
    """Vorab festgelegtes Kriterium (docs/experimente.md, Runde 7)."""
    t = pt[pt["markt"] == name].set_index("zeitraum")
    c = dep[dep["markt"] == "kontrolle"].set_index("zeitraum")
    d = dep[dep["markt"] == name].set_index("zeitraum")
    num = lambda v: float(v) if v is not None and pd.notna(v) else float("-inf")  # noqa: E731
    ok_n = bool(t.loc[full, "trades"] >= 150)
    ok_alpha = all(num(t.loc[h, "alpha_pct"]) > 0 for h in halves)
    ok_full = num(d.loc[full, "median"]) >= num(c.loc[full, "median"]) - 1.0
    ok_halves = all(num(d.loc[h, "median"]) >= num(c.loc[h, "median"]) - 2.0 for h in halves)
    ok_dd = num(d.loc[full, "rueckgang_median"]) >= num(c.loc[full, "rueckgang_median"]) - 5
    return {"markt": name, "≥150 Trades": ok_n, "Alpha > 0 beide Hälften": ok_alpha,
            "Depot ≥ Kontrolle − 1": ok_full, "Hälften ≥ Kontrolle − 2": ok_halves, "Rückgang ≤ +5": ok_dd,
            "schlägt ETF (Median, ganz)": num(d.loc[full, "median"]) > num(d.loc[full, "etf"]),
            "bestanden": bool(ok_n and ok_alpha and ok_full and ok_halves and ok_dd)}


def run_all(conn, fm: fees.FeeModel, candidates: list[str] | None = None, position_eur: float = 530.0,
            first_test_year: int = 2012, split_year: int = 2019, slots: int = 3, capital: float = 1600.0,
            runs: int = 200, log=print) -> dict:
    candidates = candidates or CANDIDATES
    periods = [(f"{first_test_year}-01-01", None), (f"{first_test_year}-01-01", f"{split_year}-01-01"),
               (f"{split_year}-01-01", None)]
    full = _label(*periods[0])
    halves = [_label(*p) for p in periods[1:]]
    fx = data.fx_book(conn)
    log(f"Devisen: {', '.join(sorted(fx))}")
    results: dict[str, list[TradeResult]] = {}
    closes_all: dict[str, pd.Series] = {}
    for name, keys in [("kontrolle", CONTROL)] + [(k, [k]) for k in candidates]:
        log(f"rechne {name}")
        dfs, res = run_market(conn, keys, fm, position_eur, log)
        results[name] = res
        closes_all.update({tk: df["Close"] for tk, df in dfs.items()})
    pt = pd.DataFrame([row for name, res in results.items() for row in per_trade(name, res, periods)])
    # Depot je Markt (nur seine Signale) und Kontrolle plus Markt (so, wie der Scan nach der Aufnahme aussähe)
    dep_in = {k: v for k, v in results.items() if v}
    for k in candidates:
        if results.get(k):
            dep_in[f"kontrolle+{k}"] = results["kontrolle"] + results[k]
    dfs_proxy = {tk: pd.DataFrame({"Close": s}) for tk, s in closes_all.items()}
    dep = runde4.depot(conn, dfs_proxy, dep_in, fm, periods, slots, capital, runs, log, fx=fx)
    dep = dep.rename(columns={"variante": "markt"})
    verdict = pd.DataFrame([judge(k, pt, dep, full, halves) for k in candidates if results.get(k)
                            and full in set(pt[pt["markt"] == k]["zeitraum"])
                            and len(dep[dep["markt"] == k]) == len(periods)])
    return {"trades": pt, "depot": dep, "urteil": verdict, "results": results}


# ---------------------------------------------------------------- Laufzeit

def runtime(conn, keys: list[str], log=print) -> dict:
    """Aufbau des Scan-Kontexts (der teuerste Teil des Tageslaufs nach dem Kursabruf) für die Märkte `keys`."""
    from . import scanner
    out = {}
    for label, ks in [("heute", CONTROL), ("mit Kandidaten", keys)]:
        scanner.invalidate_context()
        scanner._LOAD_CACHE.clear()
        secs = universe.load_markets(conn, ks)
        t0 = time.time()
        scanner._build_context(conn, ks, secs, scanner._data_stamp(conn, secs))
        out[label] = {"aktien": len(secs), "sekunden": round(time.time() - t0, 1)}
        log(f"  {label}: {out[label]}")
    return out


def main(argv: list[str] | None = None) -> None:
    import argparse
    import json

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde7")
    ap.add_argument("aktion", choices=["laden", "test", "laufzeit"])
    ap.add_argument("--db")
    ap.add_argument("--markt", nargs="+", choices=CANDIDATES, help="nur diese Kandidaten")
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--aus", default="runde7-ergebnis", help="Ordner für die CSV-Dateien")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    keys = a.markt or CANDIDATES
    if a.aktion == "laden":
        print(json.dumps(load_history(conn, keys), indent=1, ensure_ascii=False))
        return
    if a.aktion == "laufzeit":
        print(json.dumps(runtime(conn, CONTROL + keys), indent=1, ensure_ascii=False))
        return
    out = run_all(conn, fees.model("tr", "bestpreis"), keys, runs=a.laeufe)
    Path(a.aus).mkdir(parents=True, exist_ok=True)
    for k in ("trades", "depot", "urteil"):
        out[k].to_csv(Path(a.aus) / f"{k}.csv", index=False)
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_rows", 300):
        print("\nJe Trade, gegen den eigenen Index (Alpha), netto nach Kosten:")
        print(out["trades"].to_string(index=False))
        print("\nDepot nach Kosten und Steuern, % pro Jahr (Median und 10.–90. Perzentil der Läufe):")
        print(out["depot"].to_string(index=False))
        print("\nUrteil (Vorab-Kriterium):")
        print(out["urteil"].to_string(index=False))


if __name__ == "__main__":
    main()
