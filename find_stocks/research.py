"""Vorab festgelegte Experimente für den Mittel-Horizont (momentum_trend, long).

Jede Idee hat eine Vorab-Karte (docs/experimente.md): Hypothese, Gegenpartei, Varianten, Erfolgskriterium.
Alle Varianten laufen auf denselben Aktien und Tagen wie die heutige Regel ("basis") und werden
gepaart verglichen. Jede gerechnete Variante zählt als Versuch für die Deflated Sharpe Ratio.

Ideen:
  A  Kauf über den kostenlosen Sparplan: Einstieg nur zu den Sparplan-Terminen (erster Handelstag ab dem
     2. und ab dem 16. des Monats), Kaufgebühr 0 €, keine Limit-Regel (ein Sparplan kennt kein Limit).
  B  Momentum-Qualität (Frog in the Pan, Da/Gurun/Warachka 2014): Information Discreteness
     ID = sign(Rendite 12-1) · (Anteil negativer Tage − Anteil positiver Tage); kleiner = gleichmäßiger.
  E  Seltener verkaufen: breiteres Halteband und Mindesthaltedauer vor der ersten Halteband-Prüfung.

Zeitliche Trennung: Entwicklung bis `dev_end`, danach Lock-box, die erst ganz am Ende ausgewertet wird.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import config, factors, fees
from .backtest import TradeResult, deflated_sharpe, select_top, simulate
from .indicators import features


@dataclass
class Variant:
    name: str
    idea: str
    note: str
    plan_entry: bool = False        # A: nur zu Sparplan-Terminen einsteigen
    buy_fee_zero: bool = False      # A: Kauf ohne Ordergebühr
    plan_lag: int = 1               # A: Signal so viele Handelstage vor dem Sparplan-Termin prüfen
    plan_price: str = "open"        # A: "open" oder "close" des Sparplan-Tags als Ausführungskurs
    fip_weight: float = 0.0         # B: Gewicht der Momentum-Qualität im Composite
    fip_filter: bool = False        # B: nur Aktien mit überdurchschnittlich gleichmäßigem Momentum
    hz_override: dict = field(default_factory=dict)  # E: Änderungen am Mittel-Horizont


def variants() -> list[Variant]:
    """Die vorab festgelegten Varianten (Reihenfolge = Versuchsprotokoll). Nicht nachträglich ergänzen,
    ohne die Versuchszahl in der Auswertung mitzuzählen."""
    return [
        Variant("basis", "-", "heutige Regel: Einstieg täglich, Limit-Regel, 1 € je Order"),
        Variant("A1_sparplan", "A", "Sparplan-Termine, Kauf 0 €, Kurs = Eröffnung", plan_entry=True, buy_fee_zero=True),
        Variant("A0_nur_termine", "A", "Sparplan-Termine, aber Kauf 1 € (misst nur den Zeitversatz)",
                plan_entry=True),
        Variant("A2_sparplan_lag3", "A", "wie A1, Signal 3 Handelstage vor dem Termin (Vorlauf beim Anlegen)",
                plan_entry=True, buy_fee_zero=True, plan_lag=3),
        Variant("B1_fip_gewicht", "B", "Momentum-Qualität mit Gewicht 0,15 im Composite", fip_weight=0.15),
        Variant("B2_fip_filter", "B", "nur Einstieg, wenn Momentum gleichmäßiger als der Marktschnitt",
                fip_filter=True),
        Variant("E1_band70", "E", "Halteband 70 % statt 80 %", hz_override={"rank_exit": 0.70}),
        Variant("E2_band60", "E", "Halteband 60 % statt 80 %", hz_override={"rank_exit": 0.60}),
        Variant("E3_min63", "E", "Halteband erst nach 63 Handelstagen prüfen", hz_override={"rank_min_days": 63}),
    ]


# ---------------- Bausteine ----------------

def plan_days(index: pd.DatetimeIndex, days: tuple[int, ...] = (2, 16)) -> np.ndarray:
    """Bool-Array: True am ersten Handelstag ab dem 2. bzw. 16. eines Monats (Sparplan-Ausführung)."""
    idx = pd.DatetimeIndex(index)
    out = np.zeros(len(idx), dtype=bool)
    if len(idx) == 0:
        return out
    periods = idx.to_period("M")
    for d in days:
        target = periods.to_timestamp() + pd.Timedelta(days=d - 1)
        ok = idx >= target
        key = pd.Series(ok, index=idx).groupby(periods.astype(str))
        first = key.transform(lambda s: s & ~s.shift(1, fill_value=False))
        out |= first.to_numpy()
    return out


def information_discreteness(close: pd.Series, window: int = 231, skip: int = 21) -> pd.Series:
    """ID nach Da, Gurun & Warachka (2014) über die Monate 12 bis 2 (letzter Monat ausgelassen).

    ID = sign(PRET) · (%neg − %pos); negativ = viele kleine Schritte in Trendrichtung (gleichmäßig).
    """
    r = close.pct_change(fill_method=None)
    pos = (r > 0).astype(float).where(r.notna())
    neg = (r < 0).astype(float).where(r.notna())
    pct_pos = pos.rolling(window, min_periods=int(window * 0.8)).mean().shift(skip)
    pct_neg = neg.rolling(window, min_periods=int(window * 0.8)).mean().shift(skip)
    pret = close.shift(skip) / close.shift(skip + window) - 1
    return np.sign(pret) * (pct_neg - pct_pos)


def composite_with(panel: factors.Panel, extra: dict[str, pd.DataFrame], extra_weights: dict[str, float],
                   markets: dict[str, str]) -> pd.DataFrame:
    """Composite-Rang wie factors.build, mit zusätzlichen z-Bausteinen."""
    w = dict(config.settings().get("composite_weights", {}))
    w.update(extra_weights)
    z = {**panel.z, **extra}
    base = panel.z["momentum"]
    idx, cols = base.index, base.columns
    num = pd.DataFrame(0.0, index=idx, columns=cols)
    den = pd.DataFrame(0.0, index=idx, columns=cols)
    for k, zk in z.items():
        wk = w.get(k, 0)
        if not wk:
            continue
        zk = zk.reindex(index=idx, columns=cols)
        num += zk.fillna(0) * wk
        den += zk.notna() * wk
    comp = (num / den.replace(0, np.nan)).where(base.notna())
    return factors.rank_by_market(comp, markets)


@dataclass
class Prepared:
    data: dict[str, pd.DataFrame]
    feats: dict[str, pd.DataFrame]
    markets: dict[str, str]
    panel: factors.Panel
    fip_z: pd.DataFrame
    comp_fip: pd.DataFrame


def prepare(data: dict[str, pd.DataFrame], markets: dict[str, str], sectors: dict[str, str],
            benchmarks: dict[str, pd.DataFrame]) -> Prepared:
    feats = {tk: features(df) for tk, df in data.items() if len(df) > 260}
    panel = factors.build(feats, markets, sectors, benchmarks)
    idx = panel.comp_rank.index
    fip = pd.DataFrame({tk: information_discreteness(f["close"]) for tk, f in feats.items()}).reindex(idx)
    fip_z = factors.zscore(-fip, sectors, markets)  # hoch = gleichmäßiger
    comp_fip = composite_with(panel, {"fip": fip_z}, {"fip": 0.15}, markets)
    return Prepared(data, feats, markets, panel, fip_z, comp_fip)


def run_variant(p: Prepared, v: Variant, fm: fees.FeeModel, position_eur: float,
                start: str | None = None) -> list[TradeResult]:
    """momentum_trend long im Mittel-Horizont mit denselben Regeln wie backtest.run, plus Variante."""
    s = config.settings()
    entry_rank = float(s.get("entry_rank", 0.90))
    min_px, min_turn = float(s.get("min_price", 2.0)), float(s.get("min_avg_turnover_eur", 0))
    max_gap = None if v.plan_entry else float(s.get("entry", {}).get("max_gap_atr", 0.5))
    hz_backup = copy.deepcopy(s["horizons"]["mittel"])
    s["horizons"]["mittel"].update(v.hz_override)
    comp_all = p.comp_fip if v.fip_weight else p.panel.comp_rank
    mom_all = p.panel.mom_rank
    start_ts = pd.Timestamp(start) if start else None
    out: list[TradeResult] = []
    try:
        for tk, f in p.feats.items():
            df = p.data[tk]
            mkt = p.markets.get(tk, "us")
            idx = f.index
            comp = comp_all[tk].reindex(idx).to_numpy() if tk in comp_all.columns else None
            mom = mom_all[tk].reindex(idx).to_numpy() if tk in mom_all.columns else None
            if comp is None or mom is None:
                continue
            fipz = p.fip_z[tk].reindex(idx).to_numpy() if tk in p.fip_z.columns else np.full(len(idx), np.nan)
            close = f["close"].to_numpy()
            ma200 = f["ma200"].to_numpy()
            ok_cols = f[["ma50", "atr14"]].notna().all(axis=1).to_numpy()
            turn = f["turnover20"].to_numpy() * (1.0 if mkt == "de" else 0.9)
            plan = plan_days(idx) if v.plan_entry else None
            busy_until = -1
            n = len(f)
            for i in range(260, n - 1):
                if start_ts is not None and idx[i] < start_ts:
                    continue
                if v.plan_entry:
                    e = i + v.plan_lag          # Ausführungstag
                    if e >= n or not plan[e]:
                        continue
                    sim_i = e - 1               # simulate steigt am Folgetag von sim_i ein
                else:
                    sim_i = i
                if busy_until >= sim_i:
                    continue
                cr, mr = comp[i], mom[i]
                if not (np.isfinite(cr) and np.isfinite(mr)) or not ok_cols[i]:
                    continue
                if close[i] < min_px or not (turn[i] >= min_turn):
                    continue
                if not (cr >= entry_rank and np.isfinite(ma200[i]) and close[i] > ma200[i]):
                    continue
                if v.fip_filter and not (np.isfinite(fipz[i]) and fipz[i] > 0):
                    continue
                d0 = df
                if v.plan_entry and v.plan_price == "close":
                    d0 = df.copy()
                    d0.iloc[sim_i + 1, d0.columns.get_loc("Open")] = d0["Close"].iloc[sim_i + 1]
                sim = simulate(d0, f, sim_i, "long", "mittel", rank=comp, max_gap_atr=max_gap)
                if sim is None:
                    continue
                days, gross, reason, partial = sim
                busy_until = sim_i + days + 1
                buy_fee = 0.0 if v.buy_fee_zero else fm.order_fee(position_eur)
                sell_fee = fm.order_fee(position_eur * (1 + gross))
                c = (buy_fee + sell_fee) / position_eur * 100 + fees.spread_pct(f["turnover20"].iloc[i], mkt)
                score = round(100 * (0.6 * cr + 0.4 * mr), 1)
                out.append(TradeResult(tk, "momentum_trend", "long", "mittel", idx[sim_i], days, gross * 100,
                                       gross * 100 - c, reason, c, 0.0, score))
    finally:
        s["horizons"]["mittel"] = hz_backup
    return out


# ---------------- Auswertung ----------------

def _summary(res: list[TradeResult], slots: int) -> dict:
    if not res:
        return {"trades": 0}
    df = pd.DataFrame([r.__dict__ for r in res])
    net = df["net_pct"]
    sd = net.std(ddof=1)
    t = float(net.mean() / (sd / math.sqrt(len(net)))) if len(net) > 1 and sd > 0 else 0.0
    taken = pd.DataFrame([r.__dict__ for r in select_top(res, slots)])
    years = taken.groupby(taken["entry_date"].dt.year)["net_pct"].sum() / slots if len(taken) else pd.Series(dtype=float)
    return {
        "trades": len(df), "avg_net_pct": float(net.mean()), "t_stat": t, "sharpe": float(net.mean() / sd) if sd else 0.0,
        "avg_days": float(df["days"].mean()), "avg_cost_pct": float(df["cost_pct"].mean()),
        "skew": float(net.skew()) if len(net) > 2 else 0.0, "kurt": float(net.kurt()) + 3 if len(net) > 3 else 3.0,
        "port_trades": len(taken), "port_pa_pct": float(years.mean()) if len(years) else float("nan"),
        "port_years": {int(k): round(float(v), 1) for k, v in years.items()},
    }


def paired_diff(base: list[TradeResult], var: list[TradeResult], months: int = 1) -> dict:
    """Gepaarter Vergleich: Ø Netto je Einstiegsmonat (gleichgewichtet über Aktien), Differenz Variante − Basis."""
    def monthly(res):
        if not res:
            return pd.Series(dtype=float)
        df = pd.DataFrame([r.__dict__ for r in res])
        return df.groupby(df["entry_date"].dt.to_period("M"))["net_pct"].mean()
    b, v = monthly(base), monthly(var)
    both = pd.concat([b, v], axis=1, keys=["b", "v"]).dropna()
    if len(both) < 3:
        return {"months": len(both), "diff_pct": float("nan"), "t_diff": float("nan")}
    d = both["v"] - both["b"]
    sd = d.std(ddof=1)
    return {"months": len(both), "diff_pct": float(d.mean()),
            "t_diff": float(d.mean() / (sd / math.sqrt(len(d)))) if sd > 0 else 0.0}


def evaluate(results: dict[str, list[TradeResult]], split: str, slots: int = 4) -> pd.DataFrame:
    """Kennzahlen je Variante getrennt für Entwicklung (< split) und Lock-box (>= split)."""
    cut = pd.Timestamp(split)
    rows = []
    for part in ("dev", "lockbox"):
        sel = {k: [r for r in v if (r.entry_date < cut) == (part == "dev")] for k, v in results.items()}
        summ = {k: _summary(v, slots) for k, v in sel.items()}
        sharpes = [x.get("sharpe", 0.0) for x in summ.values() if x.get("trades")]
        for k, x in summ.items():
            if not x.get("trades"):
                rows.append({"part": part, "variant": k, "trades": 0})
                continue
            pd_ = paired_diff(sel["basis"], sel[k]) if k != "basis" else {"diff_pct": 0.0, "t_diff": float("nan"),
                                                                            "months": None}
            rows.append({
                "part": part, "variant": k, "trades": x["trades"], "avg_net_pct": round(x["avg_net_pct"], 2),
                "t_stat": round(x["t_stat"], 2), "avg_days": round(x["avg_days"], 0),
                "avg_cost_pct": round(x["avg_cost_pct"], 2),
                "diff_vs_basis_pct": round(pd_["diff_pct"], 2), "t_diff": round(pd_["t_diff"], 2),
                "dsr": round(deflated_sharpe(x["sharpe"], x["trades"], x["skew"], x["kurt"], sharpes), 3),
                "port_trades": x["port_trades"], "port_pa_pct": round(x["port_pa_pct"], 1),
                "port_years": x["port_years"],
            })
    return pd.DataFrame(rows)


# ---------------- Laden und Kommandozeile ----------------

def load(conn, markets: list[str], max_n: int | None = None):
    """Kurse, Märkte, Sektoren und Benchmarks wie im Backtest-Befehl."""
    from . import data, sectors, universe
    secs = universe.load(conn, markets)
    if max_n:
        secs = secs[:max_n]
    funda = sectors.load(conn)
    dfs, mk, sc = {}, {}, {}
    for sec in secs:
        df = data.load_prices(conn, sec["ticker"])
        if len(df) > 300:
            dfs[sec["ticker"]] = df
            mk[sec["ticker"]] = sec["market"]
            sc[sec["ticker"]] = sectors.normalize((funda.get(sec["ticker"]) or {}).get("sector") or sec.get("sector"))
    s = config.settings()
    bench = {m: data.load_prices(conn, s["benchmarks"][m]) for m in markets}
    return dfs, mk, sc, bench


def run_all(conn, markets: list[str], fm: fees.FeeModel, position_eur: float, lockbox: str, slots: int = 4,
            only: list[str] | None = None, start: str | None = None, max_n: int | None = None, log=print):
    dfs, mk, sc, bench = load(conn, markets, max_n)
    first = min(df.index.min() for df in dfs.values())
    log(f"Experimente über {len(dfs)} Aktien ab {first.date()}, Position {position_eur:.0f} €, {fm.name}, "
        f"Lock-box ab {lockbox}.")
    prep = prepare(dfs, mk, sc, bench)
    results = {}
    for v in variants():
        if only and v.name not in only and v.name != "basis":
            continue
        log(f"  rechne {v.name}: {v.note}")
        results[v.name] = run_variant(prep, v, fm, position_eur, start=start)
    return evaluate(results, lockbox, slots=slots), results


def main(argv: list[str] | None = None) -> None:
    import argparse
    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.research")
    ap.add_argument("--db", help="Pfad zur Datenbank (Standard: ~/.find_stocks/find_stocks.db)")
    ap.add_argument("--markt", nargs="+", default=["us", "de"])
    ap.add_argument("--broker", default="tr")
    ap.add_argument("--tarif", default="bestpreis")
    ap.add_argument("--positionsgroesse", type=float, default=200.0)
    ap.add_argument("--plaetze", type=int, default=4)
    ap.add_argument("--lockbox", default="2019-01-01")
    ap.add_argument("--lockbox-zeigen", action="store_true")
    ap.add_argument("--varianten", nargs="+")
    ap.add_argument("--max-aktien", type=int)
    ap.add_argument("--csv")
    a = ap.parse_args(argv)
    from pathlib import Path
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model(a.broker, a.tarif)
    table, _ = run_all(conn, a.markt, fm, a.positionsgroesse, a.lockbox, a.plaetze, a.varianten, max_n=a.max_aktien)
    if not a.lockbox_zeigen:
        table = table[table["part"] == "dev"]
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_colwidth", 90):
        print(table.to_string(index=False))
    if a.csv:
        table.to_csv(a.csv, index=False)


if __name__ == "__main__":
    main()
