"""Runde 8: Trailing Take-Profit im Mittel-Horizont (Vorab-Karte in docs/experimente.md).

Heute hat der Mittel-Horizont kein Kursziel (Halteband, Notfall-Stop 4 × ATR22, Zeitstop 252 Tage). Getestet wird,
ob ein Ziel oder ein erst ab einem Ziel nachgezogener Stop nach Kosten und Steuern mehr bringt. 1 R = 4 × ATR22.

Varianten:
  T1_ziel_3r            festes Ziel +3 R, dort ganz verkaufen
  T2_trail_ab_2r_k3     ab +2 R Chandelier mit 3 × ATR22
  T3_trail_ab_2r_k2     ab +2 R Chandelier mit 2 × ATR22
  T4_trail_ab_3r_k2     ab +3 R Chandelier mit 2 × ATR22
  T5_teil_2r_rest_k3    bei +2 R halbe Position verkaufen, Rest ab dann mit 3 × ATR22
Gemessen wie Runde 4/6: je Trade gepaart gegen die Basis und im Depot nach Kosten und Steuern gegen den Welt-ETF.
"""
from __future__ import annotations

import copy

import numpy as np
import pandas as pd

from . import fees, research, runde4
from .backtest import TradeResult
from .research import Variant


def variants() -> list[Variant]:
    return [
        Variant("basis", "-", "aktuelle Regel (Halteband 60 %, Notfall-Stop 4 ATR, kein Ziel)"),
        Variant("T1_ziel_3r", "T", "festes Ziel +3 R, ganz verkaufen", hz_override={"tp2_r": 3.0}),
        Variant("T2_trail_ab_2r_k3", "T", "ab +2 R Chandelier 3 × ATR22",
                hz_override={"tp_trail_r": 2.0, "tp_trail_k": 3.0}),
        Variant("T3_trail_ab_2r_k2", "T", "ab +2 R Chandelier 2 × ATR22",
                hz_override={"tp_trail_r": 2.0, "tp_trail_k": 2.0}),
        Variant("T4_trail_ab_3r_k2", "T", "ab +3 R Chandelier 2 × ATR22",
                hz_override={"tp_trail_r": 3.0, "tp_trail_k": 2.0}),
        Variant("T5_teil_2r_rest_k3", "T", "bei +2 R halbe Position verkaufen, Rest Chandelier 3 × ATR22",
                hz_override={"tp_trail_r": 2.0, "tp_trail_k": 3.0, "tp_trail_partial": True}),
    ]


def variants_b_mittel() -> list[Variant]:
    """Runde 8b, Teil A (Mittel-Horizont)."""
    return [
        Variant("basis", "-", "aktuelle Regel (Halteband 60 %, Notfall-Stop 4 ATR, kein Ziel)"),
        Variant("T6_trail_atr_k3", "T", "Chandelier 3 × ATR22 ab dem ersten Tag",
                hz_override={"tp_trail_r": 0.0, "tp_trail_k": 3.0}),
        Variant("T7_trail_ab_1r_k3", "T", "ab +1 R Chandelier 3 × ATR22",
                hz_override={"tp_trail_r": 1.0, "tp_trail_k": 3.0}),
        Variant("T8_trail_ab_2r_k4", "T", "ab +2 R Chandelier 4 × ATR22",
                hz_override={"tp_trail_r": 2.0, "tp_trail_k": 4.0}),
    ]


# Runde 8c: Faktor je Aktie statt fest (Vorab-Karte in docs/experimente.md, festgelegt 10. 12. 2026)
_KCACHE: dict = {}


def kalib_k(df: pd.DataFrame, feats: pd.DataFrame, i_signal: int) -> float:
    """MAE-kalibrierter Faktor wie im Live-Scan (exits.calibrate_k), aber nur mit Daten bis zum Signaltag."""
    key = (id(df), i_signal)
    if key not in _KCACHE:
        from .exits import calibrate_k
        _KCACHE[key] = calibrate_k(df.iloc[:i_signal + 1], feats.iloc[:i_signal + 1], "mittel")[0]
    return _KCACHE[key]


def vol_klasse_fn(prep: research.Prepared):
    """k nach Schwankungsklasse: ATR22/Kurs der Aktie geteilt durch den Median aller Aktien im Test am Signaltag.
    ruhig (< 0,8) k 5, normal k 4, wild (> 1,25) k 3."""
    ratio = pd.DataFrame({tk: f["atr22"] / f["close"] for tk, f in prep.feats.items()})
    med = ratio.median(axis=1, skipna=True)

    def fn(df, feats, i_signal):
        d = feats.index[i_signal]
        a, c, m = feats["atr22"].iat[i_signal], feats["close"].iat[i_signal], med.get(d, np.nan)
        if not (np.isfinite(a) and np.isfinite(c) and np.isfinite(m) and c > 0 and m > 0):
            return 4.0
        v = a / c / m
        return 5.0 if v < 0.8 else (3.0 if v > 1.25 else 4.0)
    return fn


def variants_c(prep: research.Prepared) -> list[Variant]:
    vk = vol_klasse_fn(prep)
    return [
        Variant("basis", "-", "aktuelle Regel im Backtest (Notfall-Stop fest 4 ATR, kein Nachziehen)"),
        Variant("T8_trail_ab_2r_k4", "T", "Referenz aus Runde 8b: ab +2 R Chandelier fest 4 × ATR22",
                hz_override={"tp_trail_r": 2.0, "tp_trail_k": 4.0}),
        Variant("K0_kalib_stop", "K", "Notfall-Stop mit Faktor je Aktie (MAE, wie live), kein Nachziehen",
                hz_override={"k_fn": kalib_k}),
        Variant("A1_kalib_trail_ab_2r", "A", "ab +2 R Chandelier mit Faktor je Aktie (MAE)",
                hz_override={"tp_trail_r": 2.0, "tp_trail_k_fn": kalib_k}),
        Variant("A2_kalib_trail_start", "A", "ab dem ersten Tag Chandelier mit Faktor je Aktie (MAE)",
                hz_override={"tp_trail_r": 0.0, "tp_trail_k_fn": kalib_k}),
        Variant("A3_volklasse_ab_2r", "A", "ab +2 R Chandelier, Faktor nach Schwankungsklasse 5/4/3",
                hz_override={"tp_trail_r": 2.0, "tp_trail_k_fn": vk}),
    ]


def variants_d() -> list[Variant]:
    """Runde 8d: Trailing-Stop und Trailing-Take-Profit zusammen. Basis ist der Live-Stop (Faktor je Aktie), 1 R also
    der echte Abstand zum Anfangs-Stop. `trailing` nutzt in simulate denselben Faktor k wie der Anfangs-Stop."""
    live = {"k_fn": kalib_k}
    sl = lambda ab: {"trailing": True, "trail_from_r": ab}  # noqa: E731
    tp = {"tp_trail_r": 3.0, "tp_trail_k": 2.0}
    return [
        Variant("basis", "-", "wie live: Notfall-Stop mit Faktor je Aktie, kein Nachziehen", hz_override=live),
        Variant("D1_sl2_tp3", "D", "Trailing-Stop ab +2 R (je Aktie), Trailing-TP ab +3 R (2 × ATR22)",
                hz_override={**live, **sl(2.0), **tp}),
        Variant("D2_sl0_tp3", "D", "Trailing-Stop ab Kauf (je Aktie), Trailing-TP ab +3 R (2 × ATR22)",
                hz_override={**live, **sl(0.0), **tp}),
        Variant("D3_sl2", "D", "nur Trailing-Stop ab +2 R (je Aktie)", hz_override={**live, **sl(2.0)}),
        Variant("D4_tp3", "D", "nur Trailing-TP ab +3 R (2 × ATR22)", hz_override={**live, **tp}),
        Variant("D5_sl0", "D", "nur Trailing-Stop ab Kauf (je Aktie)", hz_override={**live, **sl(0.0)}),
    ]


# Runde 8b, Teil B: (Name, Setup, Horizont, Änderungen am Horizont)
VARIANTS_B_KURZ_SWING = [
    ("K1_kurz_trail_statt_ziel", "breakout", "kurz", {"tp2_r": None, "tp_trail_r": 2.0, "tp_trail_k": 1.5}),
    ("S1_swing_eng_ab_2r", "pullback", "swing", {"tp_trail_r": 2.0, "tp_trail_k": 1.5}),
]


def charge_partial(res: list[TradeResult], fm: fees.FeeModel, position_eur: float) -> tuple[list, list]:
    """Teilverkauf = eine Order mehr. Gibt (je Trade mit Gebühr in cost/net, fürs Depot mit Gebühr im Brutto) zurück.

    research.run_variant rechnet nur Kauf und einen Verkauf; die Depot-Simulation bucht ebenfalls nur zwei Orders.
    Welche Trades einen Teilverkauf hatten, steht im Attribut _partial (siehe _mark_partial).
    """
    extra_pct = fm.order_fee(position_eur / 2) / position_eur * 100
    per_trade, for_depot = [], []
    for r in res:
        if getattr(r, "_partial", False):
            a = copy.copy(r)
            a.cost_pct += extra_pct
            a.net_pct -= extra_pct
            per_trade.append(a)
            b = copy.copy(r)
            b.gross_pct -= extra_pct
            for_depot.append(b)
        else:
            per_trade.append(r)
            for_depot.append(r)
    return per_trade, for_depot


def _mark_partial(res: list[TradeResult], prep: research.Prepared, v: Variant) -> None:
    """Merkt an jedem Trade (Attribut _partial), ob simulate einen Teilverkauf gebucht hat. run_variant gibt das
    nicht weiter, darum wird der Trade mit denselben Einstellungen noch einmal simuliert."""
    if not v.hz_override.get("tp_trail_partial"):
        return
    from . import config
    from .backtest import simulate
    s = config.settings()
    max_gap = float(s.get("entry", {}).get("max_gap_atr", 0.5))
    comp_all = prep.comp(v.extra_weights)
    backup = copy.deepcopy(s["horizons"]["mittel"])
    s["horizons"]["mittel"].update(v.hz_override)
    try:
        for r in res:
            f = prep.feats[r.ticker]
            i = f.index.get_loc(r.entry_date)
            rank = comp_all[r.ticker].reindex(f.index).to_numpy()
            sim = simulate(prep.data[r.ticker], f, i, "long", "mittel", rank=rank, max_gap_atr=max_gap)
            assert sim is not None and sim[0] == r.days
            r._partial = bool(sim[3])
    finally:
        s["horizons"]["mittel"] = backup


def exit_mix(res: list[TradeResult]) -> dict:
    if not res:
        return {}
    s = pd.Series([r.reason for r in res]).value_counts(normalize=True) * 100
    return {k: round(float(v), 0) for k, v in s.items()}


def run_all(conn, markets, fm, position_eur=530.0, first_test_year=2012, split_year=2019, slots=3, capital=1600.0,
            runs=200, max_n=None, log=print, variant_list=None, point_in_time=False) -> dict:
    dfs, mk, sc, bench, shares = research.load(conn, markets, max_n)
    members = None
    if point_in_time:   # Runde 8c Nachtest: S&P 500 mit Mitgliedszeiten (survivorship.prepare)
        from . import survivorship
        members, _, note = survivorship.prepare(conn, dfs, mk, sc)
        log(note)
    log(f"Runde 8 über {len(dfs)} Aktien, Position {position_eur:.0f} €, {fm.name}, Test ab {first_test_year}.")
    prep = research.prepare(dfs, mk, sc, bench, shares)
    if callable(variant_list):
        variant_list = variant_list(prep)
    from . import config
    cut0 = pd.Timestamp(f"{first_test_year}-01-01")
    results, depot_in, info = {}, {}, {}
    for v in variant_list or variants():
        log(f"  rechne {v.name}: {v.note}")
        res = research.run_variant(prep, v, fm, position_eur, members=members)
        assert "tp_trail_r" not in config.horizon("mittel"), "Variante hat die Einstellungen verändert"
        _mark_partial(res, prep, v)
        results[v.name], depot_in[v.name] = charge_partial(res, fm, position_eur)
        sel = [r for r in res if pd.Timestamp(r.entry_date) >= cut0]
        info[v.name] = {"Ø Tage": round(float(np.mean([r.days for r in sel])), 0) if sel else None,
                        "Teilverkauf %": round(100 * float(np.mean([getattr(r, "_partial", False) for r in sel])), 0)
                        if sel else None, "Ausstiege %": exit_mix(sel)}
    trade_table = runde4.per_trade(results, cut0)
    halves = {}
    for a, b in ((f"{first_test_year}-01-01", f"{split_year}-01-01"), (f"{split_year}-01-01", None)):
        sub = {k: [r for r in v if pd.Timestamp(r.entry_date) >= pd.Timestamp(a)
                   and (b is None or pd.Timestamp(r.entry_date) < pd.Timestamp(b))] for k, v in results.items()}
        halves[f"{a[:4]}–{int(b[:4]) - 1 if b else 2026}"] = runde4.per_trade(sub, pd.Timestamp(a))
    periods = [(f"{first_test_year}-01-01", None), (f"{first_test_year}-01-01", f"{split_year}-01-01"),
               (f"{split_year}-01-01", None)]
    dep = runde4.depot(conn, dfs, depot_in, fm, periods, slots, capital, runs, log)
    full = f"{first_test_year}–2026"
    hl = [x for x in dep["zeitraum"].unique() if x != full]
    urteil = runde4.judge(dep, full, hl).merge(
        trade_table[["variante", "diff_vs_basis", "t_diff"]], on="variante", how="left")
    urteil["je Trade t > 2"] = urteil["t_diff"].fillna(0) > 2
    urteil["bestanden"] = urteil["bestanden"] & urteil["je Trade t > 2"]
    return {"trades": trade_table, "haelften": halves, "depot": dep, "urteil": urteil, "info": info,
            "results": results}


def evaluate(results: dict[str, list[TradeResult]], conn, dfs, fm, first_test_year, split_year, slots, capital, runs,
             log=print) -> dict:
    """Je Trade gepaart, Hälften, Depot und Urteil wie in run_all, für fertige Trade-Listen (Teil B)."""
    cut0 = pd.Timestamp(f"{first_test_year}-01-01")
    trade_table = runde4.per_trade(results, cut0)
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
    info = {k: {"Ø Tage": round(float(np.mean([r.days for r in v if r.entry_date >= cut0])), 0),
                "Ausstiege %": exit_mix([r for r in v if r.entry_date >= cut0])} for k, v in results.items()}
    return {"trades": trade_table, "haelften": halves, "depot": dep, "urteil": urteil, "info": info}


def run_kurz_swing(conn, markets, fm, position_eur=530.0, first_test_year=2012, split_year=2019, slots=3,
                   capital=1600.0, runs=200, max_n=None, log=print) -> dict:
    """Teil B: breakout (Kurz) und pullback (Swing) mit denselben Signalen wie backtest.run, je Variante ein Lauf."""
    from . import backtest, config
    dfs, mk, sc, bench, _shares = research.load(conn, markets, max_n)
    s = config.settings()
    out = {}
    for name, setup, hz, override in VARIANTS_B_KURZ_SWING:
        res = {}
        for label, ov in (("basis", {}), (name, override)):
            backup = copy.deepcopy(s["horizons"][hz])
            s["horizons"][hz].update(ov)
            try:
                log(f"  rechne {setup}/{hz} {label}")
                trades = backtest.run(dfs, mk, bench, fm, position_eur, horizons=[hz], sectors=sc)
            finally:
                s["horizons"][hz] = backup
            res[label] = [r for r in trades if r.setup == setup and r.side == "long"]
        out[f"{setup}/{hz}"] = evaluate(res, conn, dfs, fm, first_test_year, split_year, slots, capital, runs, log)
    return out


def _print(out: dict) -> None:
    print("\nJe Trade ab Testbeginn (gepaart gegen basis):")
    print(out["trades"].to_string(index=False))
    for k, v in out["haelften"].items():
        print(f"\nJe Trade {k}:")
        print(v.to_string(index=False))
    print("\nHaltedauer und Ausstiege ab Testbeginn:")
    for k, v in out["info"].items():
        print(f"  {k}: {v}")
    print("\nDepot nach Kosten und Steuern, % pro Jahr:")
    print(out["depot"].to_string(index=False))
    print("\nUrteil (Vorab-Kriterium):")
    print(out["urteil"].to_string(index=False))


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde8")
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
    ap.add_argument("--max-aktien", type=int)
    ap.add_argument("--zeitpunktgenau", action="store_true", help="S&P 500 mit Mitgliedszeiten (nur --teil c)")
    ap.add_argument("--teil", choices=["a", "b-mittel", "b-kurz-swing", "c", "d"], default="a",
                    help="a = Runde 8, b-mittel / b-kurz-swing = Runde 8b, c = Runde 8c, d = Runde 8d")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model(a.broker, a.tarif)
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_rows", 200):
        if a.teil == "b-kurz-swing":
            for k, v in run_kurz_swing(conn, a.markt, fm, a.positionsgroesse, a.testjahre_ab, a.teilung, a.plaetze,
                                       a.kapital, a.laeufe, a.max_aktien).items():
                print(f"\n===== {k} =====")
                _print(v)
            return
        out = run_all(conn, a.markt, fm, a.positionsgroesse, a.testjahre_ab, a.teilung, a.plaetze, a.kapital,
                      a.laeufe, a.max_aktien, variant_list={"b-mittel": variants_b_mittel(), "c": variants_c, "d": variants_d()}.get(a.teil),
                      point_in_time=a.zeitpunktgenau)
        _print(out)


if __name__ == "__main__":
    main()
