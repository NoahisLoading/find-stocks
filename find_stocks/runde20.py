"""Runde 20: Nachkaufen, Aufstocken, gestaffelt kaufen und Risiko senken im Mittel-Horizont
(Vorab-Karte in docs/experimente.md).

Alle Varianten nehmen dieselben Trades wie die Standardregel (momentum_trend, Mittel-Horizont, gleiche Einstiege und
Ausstiege) und ändern nur, WIE VIEL vom Budget je Trade wann investiert ist. Das Budget je Trade ist überall gleich
(eine volle Position). Variante mit 50 % Start hält den Rest als Reserve im Depot, bis die Regel sie auslöst.

  basis                 100 % am Kauftag (heute)
  N1_verbilligen_05r    50 %, +50 % wenn Schluss ≤ Einstieg − 0,5 R (R = 4 × ATR22, also −2 ATR)
  N2_verbilligen_10     50 %, +50 % wenn Schluss ≤ Einstieg − 10 %
  S1_gestaffelt_21t     50 %, +50 % am 21. Handelstag, wenn die Position dann noch läuft (erste Halteband-Prüfung)
  P1_aufstocken_1r      50 %, +50 % wenn Schluss ≥ Einstieg + 1 R
  P2_aufstocken_10      50 %, +50 % wenn Schluss ≥ Einstieg + 10 %
  H1_halbieren_05r      100 %, die Hälfte verkaufen, wenn Schluss ≤ Einstieg − 0,5 R
  V1_vol_deckel         Anteil = min(1, Median-Volatilität des Marktes / Volatilität der Aktie), Rest Reserve

Ausführung jeweils zur Eröffnung nach dem Auslöse-Schluss, nur wenn das vor dem Ausstiegstag liegt. Jede zusätzliche
Order kostet die Ordergebühr. Je Trade wird gegen das volle Budget gerechnet. Fürs Depot bekommt jeder Trade eine
eigene Wertreihe (investierter Teil zum Kurs, Reserve als Bargeld), damit der Rückgang stimmt.

    python -m find_stocks.runde20 --db KOPIE.db [--zeitpunktgenau] [--laeufe 200]
"""
from __future__ import annotations

import copy

import numpy as np
import pandas as pd

from . import config, fees, research, runde4
from .backtest import TradeResult
from .research import Variant

NAMES = ("basis", "N1_verbilligen_05r", "N2_verbilligen_10", "S1_gestaffelt_21t", "P1_aufstocken_1r",
         "P2_aufstocken_10", "H1_halbieren_05r", "V1_vol_deckel")


def market_vol_median(prep: research.Prepared, col: str) -> dict[str, pd.Series]:
    """Median von ATR/Kurs je Markt und Tag über alle Aktien (Querschnitt, nur Vergangenheit des Tages)."""
    by_mkt: dict[str, list[pd.Series]] = {}
    for tk, f in prep.feats.items():
        by_mkt.setdefault(prep.markets.get(tk, "us"), []).append((f[col] / f["close"]).rename(tk))
    return {m: pd.concat(v, axis=1, sort=False).median(axis=1, skipna=True) for m, v in by_mkt.items()}


def plan(name: str, r: TradeResult, df: pd.DataFrame, f: pd.DataFrame, k: float, col: str,
         vol_med: dict[str, pd.Series]) -> dict | None:
    """Wertreihe des Trades je Euro Budget (1,0 = volle Position zum Einstieg) und Zahl der Zusatz-Orders."""
    idx = df.index
    try:
        e, x = idx.get_loc(pd.Timestamp(r.entry_day)), idx.get_loc(pd.Timestamp(r.exit_day))
    except KeyError:
        return None
    p0 = float(r.entry_px)
    if not (np.isfinite(p0) and p0 > 0) or x < e:
        return None
    px_exit = p0 * (1 + r.gross_pct / 100)
    c = df["Close"].to_numpy(dtype=float)
    o = df["Open"].to_numpy(dtype=float)
    atr = float(f[col].iat[e - 1]) if e >= 1 else float("nan")
    r_px = k * atr if np.isfinite(atr) else float("nan")

    a0, add_at, add_px, sell_at, sell_px = 1.0, None, None, None, None
    trigger = None
    if name == "basis":
        pass
    elif name == "V1_vol_deckel":
        own = atr / float(c[e - 1]) if e >= 1 and c[e - 1] > 0 else float("nan")
        med = vol_med.get(r.market)
        m = float(med.asof(idx[e - 1])) if med is not None and e >= 1 else float("nan")
        a0 = min(1.0, m / own) if np.isfinite(own) and own > 0 and np.isfinite(m) else 1.0
    else:
        if name in ("N1_verbilligen_05r", "H1_halbieren_05r"):
            lvl = p0 - 0.5 * r_px
            trigger = (lambda j: c[j] <= lvl) if np.isfinite(lvl) else None
        elif name == "N2_verbilligen_10":
            trigger = lambda j: c[j] <= 0.9 * p0
        elif name == "P1_aufstocken_1r":
            lvl = p0 + r_px
            trigger = (lambda j: c[j] >= lvl) if np.isfinite(lvl) else None
        elif name == "P2_aufstocken_10":
            trigger = lambda j: c[j] >= 1.1 * p0
        elif name == "S1_gestaffelt_21t":
            trigger = lambda j: j - e == 20  # Schluss am 21. Handelstag, Kauf zur Eröffnung danach
        else:
            raise ValueError(name)
        if name != "H1_halbieren_05r":
            a0 = 0.5
        hit = None
        if trigger is not None:
            for j in range(e, x - 1):          # Ausführung j+1 muss vor dem Ausstiegstag liegen
                if trigger(j):
                    hit = j + 1
                    break
        if hit is not None and np.isfinite(o[hit]) and o[hit] > 0:
            if name == "H1_halbieren_05r":
                sell_at, sell_px = hit, float(o[hit])
            else:
                add_at, add_px = hit, float(o[hit])

    vals = []
    for t in range(e, x + 1):
        px = px_exit if t == x else float(c[t])
        if sell_at is not None and t >= sell_at:
            v = 0.5 * px / p0 + 0.5 * sell_px / p0
        else:
            v = a0 * px / p0
            if a0 < 1.0:
                v += (0.5 * px / add_px) if (add_at is not None and t >= add_at) else (1.0 - a0)
        vals.append(v)
    path = pd.Series(vals, index=idx[e:x + 1])
    invested = np.ones(x - e + 1) * a0
    if add_at is not None:
        invested[add_at - e:] = 1.0
    if sell_at is not None:
        invested[sell_at - e:] = 0.5
    return {"path": path, "gross": float(vals[-1] - 1.0), "extra_orders": int(add_at is not None or sell_at is not None),
            "invested": float(invested.mean()), "a0": a0, "triggered": add_at is not None or sell_at is not None}


def build(prep: research.Prepared, base: list[TradeResult], fm: fees.FeeModel, position_eur: float,
          names=NAMES) -> tuple[dict, dict, dict]:
    """Je Variante: Trades je Euro Budget (für die Auswertung je Trade), Depot-Trades mit eigener Wertreihe, Info."""
    hz = config.horizon("mittel")
    k = float(hz["k_default"])
    col = f"atr{hz['atr_period']}"
    vol_med = market_vol_median(prep, col)
    per_trade, depot_in, closes, info = {}, {}, {}, {}
    for name in names:
        pt, dp, inv, trig, a0s = [], [], [], [], []
        for r in base:
            df, f = prep.data[r.ticker], prep.feats[r.ticker]
            p = plan(name, r, df, f, k, col, vol_med)
            if p is None:
                continue
            sp = r.spread_pct if np.isfinite(r.spread_pct) else 0.2
            first = position_eur * p["a0"]
            buy = fm.order_fee(first) + (fm.order_fee(position_eur * 0.5) if p["extra_orders"] else 0.0)
            sell = fm.order_fee(position_eur * (1 + p["gross"]))
            cost = (buy + sell) / position_eur * 100 + sp * p["invested"]
            g = p["gross"] * 100
            a = copy.copy(r)
            a.gross_pct, a.cost_pct, a.net_pct = g, cost, g - cost
            pt.append(a)
            # Depot: eigene Wertreihe; die Depot-Simulation bucht Kauf und Verkauf selbst, die Zusatz-Order hier
            key = f"{r.ticker}#{pd.Timestamp(r.entry_day):%Y%m%d}"
            closes[key] = p["path"] * r.entry_px
            extra = fm.order_fee(position_eur * 0.5) / position_eur * 100 if p["extra_orders"] else 0.0
            b = copy.copy(r)
            b.ticker, b.gross_pct = key, g - extra
            dp.append(b)
            inv.append(p["invested"])
            trig.append(p["triggered"])
            a0s.append(p["a0"])
        per_trade[name], depot_in[name] = pt, dp
        info[name] = {"Ø investiert %": round(100 * float(np.mean(inv)), 0) if inv else None,
                      "ausgelöst %": round(100 * float(np.mean(trig)), 0) if trig else None,
                      "Ø Startanteil %": round(100 * float(np.mean(a0s)), 0) if a0s else None}
    return per_trade, depot_in, {"closes": closes, "info": info}


def risk_table(results: dict[str, list[TradeResult]], start: pd.Timestamp) -> pd.DataFrame:
    rows = []
    for name, res in results.items():
        n = np.array([r.net_pct for r in res if pd.Timestamp(r.entry_date) >= start])
        if not len(n):
            continue
        rows.append({"variante": name, "trades": len(n), "Ø netto %": round(float(n.mean()), 2),
                     "Median %": round(float(np.median(n)), 2), "schlechteste 5 % bis": round(float(np.percentile(n, 5)), 1),
                     "Verlust > 10 % Budget (Anteil %)": round(100 * float((n < -10).mean()), 1),
                     "Trefferquote %": round(100 * float((n > 0).mean()), 0)})
    return pd.DataFrame(rows)


def judge_risk(dep: pd.DataFrame, full: str, halves: list[str]) -> pd.DataFrame:
    """Zweites, vorab festgelegtes Kriterium „Risiko senken“: Rückgang (Median der Läufe) mindestens 5 Punkte
    kleiner als basis, gesamt und in beiden Hälften, bei höchstens 0,5 Punkten weniger Jahresrendite gesamt."""
    out = []
    b = dep[dep["variante"] == "basis"].set_index("zeitraum")
    for name in dep["variante"].unique():
        if name == "basis":
            continue
        d = dep[dep["variante"] == name].set_index("zeitraum")
        try:
            dd_ok = all(d.loc[z, "rueckgang_median"] >= b.loc[z, "rueckgang_median"] + 5 for z in [full, *halves])
            ret_ok = d.loc[full, "median"] >= b.loc[full, "median"] - 0.5
        except (KeyError, TypeError):
            dd_ok = ret_ok = False
        out.append({"variante": name, "Rückgang −5 Punkte überall": bool(dd_ok),
                    "Rendite höchstens −0,5": bool(ret_ok), "Risiko-Kriterium": bool(dd_ok and ret_ok)})
    return pd.DataFrame(out)


def run_all(conn, markets, fm, position_eur=530.0, first_test_year=2012, split_year=2019, slots=3, capital=1600.0,
            runs=200, point_in_time=False, max_n=None, log=print) -> dict:
    dfs, mk, sc, bench, shares = research.load(conn, markets, max_n)
    members = None
    if point_in_time:
        from . import survivorship
        members, _, note = survivorship.prepare(conn, dfs, mk, sc)
        log(note)
    log(f"Runde 20 über {len(dfs)} Aktien, Position {position_eur:.0f} €, {fm.name}, Test ab {first_test_year}.")
    prep = research.prepare(dfs, mk, sc, bench, shares)
    base = research.run_variant(prep, Variant("basis", "-", "Standardregel"), fm, position_eur, members=members)
    log(f"  {len(base)} Trades der Standardregel")
    per_trade, depot_in, extra = build(prep, base, fm, position_eur)
    cut0 = pd.Timestamp(f"{first_test_year}-01-01")
    trade_table = runde4.per_trade(per_trade, cut0)
    halves_t = {}
    for a, b in ((f"{first_test_year}-01-01", f"{split_year}-01-01"), (f"{split_year}-01-01", None)):
        sub = {k: [r for r in v if pd.Timestamp(r.entry_date) >= pd.Timestamp(a)
                   and (b is None or pd.Timestamp(r.entry_date) < pd.Timestamp(b))] for k, v in per_trade.items()}
        halves_t[f"{a[:4]}–{int(b[:4]) - 1 if b else 2026}"] = runde4.per_trade(sub, pd.Timestamp(a))
    periods = [(f"{first_test_year}-01-01", None), (f"{first_test_year}-01-01", f"{split_year}-01-01"),
               (f"{split_year}-01-01", None)]
    # Depot: je Trade die eigene Wertreihe statt des Aktienkurses
    dep = runde4.depot(conn, {k: pd.DataFrame({"Close": v}) for k, v in extra["closes"].items()},
                       depot_in, fm, periods, slots, capital, runs, log)
    full = f"{first_test_year}–2026"
    hl = [x for x in dep["zeitraum"].unique() if x != full]
    urteil = runde4.judge(dep, full, hl).merge(trade_table[["variante", "diff_vs_basis", "t_diff"]], on="variante",
                                               how="left")
    urteil["je Trade t > 2"] = urteil["t_diff"].fillna(0) > 2
    urteil["bestanden"] = urteil["bestanden"] & urteil["je Trade t > 2"]
    return {"trades": trade_table, "haelften": halves_t, "risiko_je_trade": risk_table(per_trade, cut0),
            "depot": dep, "urteil": urteil, "risiko_urteil": judge_risk(dep, full, hl), "info": extra["info"]}


def _print(out: dict) -> None:
    print("\nJe Trade ab Testbeginn, % des Budgets (gepaart gegen basis):")
    print(out["trades"].to_string(index=False))
    for k, v in out["haelften"].items():
        print(f"\nJe Trade {k}:")
        print(v.to_string(index=False))
    print("\nRisiko je Trade ab Testbeginn:")
    print(out["risiko_je_trade"].to_string(index=False))
    print("\nInvestiert und ausgelöst:")
    for k, v in out["info"].items():
        print(f"  {k}: {v}")
    print("\nDepot nach Kosten und Steuern, % pro Jahr, Rückgang = Median der Läufe:")
    print(out["depot"].to_string(index=False))
    print("\nUrteil Rendite (Vorab-Kriterium wie Runde 8):")
    print(out["urteil"].to_string(index=False))
    print("\nUrteil Risiko (Vorab-Kriterium Runde 20):")
    print(out["risiko_urteil"].to_string(index=False))


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde20")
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
    ap.add_argument("--zeitpunktgenau", action="store_true")
    ap.add_argument("--max-aktien", type=int)
    ap.add_argument("--aus", help="Ordner für CSVs")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model(a.broker, a.tarif)
    out = run_all(conn, a.markt, fm, a.positionsgroesse, a.testjahre_ab, a.teilung, a.plaetze, a.kapital, a.laeufe,
                  a.zeitpunktgenau, a.max_aktien)
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_rows", 200):
        _print(out)
    if a.aus:
        d = Path(a.aus)
        d.mkdir(parents=True, exist_ok=True)
        tag = "pit-" if a.zeitpunktgenau else ""
        for key in ("trades", "risiko_je_trade", "depot", "urteil", "risiko_urteil"):
            out[key].to_csv(d / f"{tag}{key}.csv", index=False)


if __name__ == "__main__":
    main()

