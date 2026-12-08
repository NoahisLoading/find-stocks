"""Runde 13: VIX-Positionsgröße und ICT-Muster aus dem alten Scanner v82 (Vorab-Karte in docs/experimente.md).

Teil A: VIX-Kaufsperre (V1) und VIX-Positionsgröße (V2) auf die Standardregel.
Teil B: ICT-Muster (Fair Value Gap, Order Block, Liquidity Sweep, ICT-Score) als eigene Kaufregel, Ausstieg wie
        Mittel-Horizont.
Teil C: ICT-Score > 0 als Filter der Standardregel.

    python -m find_stocks.runde13 --db KOPIE.db [--nur V1_vix_sperre I1_fvg …] [--laeufe 200]
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import config, data, fees, markets, research, runde4, runde7, runde9
from .backtest import TradeResult, simulate
from .research import Variant

VARIANTS_A = ["V1_vix_sperre", "V2_vix_skala"]
VARIANTS_B = ["I1_fvg", "I2_order_block", "I3_sweep", "I4_ict_score"]
VARIANTS_C = ["C1_ict_filter"]
ALL = ["basis"] + VARIANTS_A + VARIANTS_B + VARIANTS_C

VIX_HIGH, VIX_EXTREME = 25.0, 35.0


# ---------------------------------------------------------------- VIX (v82: sc_market.get_vix_risiko_scaler)

def vix_factor(v: float) -> float:
    if not np.isfinite(v):
        return 1.0
    if v < 15:
        return 1.20
    if v < VIX_HIGH:
        return 1.00
    if v < VIX_EXTREME:
        return max(0.70, round(1.00 - 0.30 * (v - VIX_HIGH) / (VIX_EXTREME - VIX_HIGH), 2))
    return 0.40


def size_fn_from(vix: pd.Series):
    """Faktor für den Kauftag d: VIX-Schluss des letzten Handelstags vor d (= Signaltag)."""
    def f(d) -> float:
        s = vix[vix.index < pd.Timestamp(d)]
        return vix_factor(float(s.iloc[-1])) if len(s) else 1.0
    return f


# ---------------------------------------------------------------- ICT (v82: sc_scoring.py)

def _sh(x: np.ndarray, k: int) -> np.ndarray:
    """x[t - k] an Stelle t (NaN davor)."""
    out = np.full_like(x, np.nan, dtype=float)
    if k < len(x):
        out[k:] = x[:len(x) - k] if k > 0 else x
    return out


def ict_frame(df: pd.DataFrame, lookback: int = 20, ob_lookback: int = 50, swing_pct: float = 0.015) -> pd.DataFrame:
    """Je Tag t die Muster so, wie v82 sie mit den Kerzen bis einschließlich t sieht."""
    h, l, c = (df[k].to_numpy(dtype=float) for k in ("High", "Low", "Close"))
    o = df["Open"].to_numpy(dtype=float) if "Open" in df.columns else c
    with np.errstate(invalid="ignore"):
        # Fair Value Gap: erste Kerze i in [t-19, t-2], dritte Kerze i+2
        bull_fvg = np.zeros(len(c), bool)
        bear_fvg = np.zeros(len(c), bool)
        for k in range(2, lookback):
            h1, l1, h3, l3 = _sh(h, k), _sh(l, k), _sh(h, k - 2), _sh(l, k - 2)
            bull_fvg |= (l3 > h1) & (c >= h1) & (c <= l3)
            bear_fvg |= (h3 < l1) & (c >= h3) & (c <= l1)
        # Order Block: Kerze i in [t-49, t-3], Bewegung Schluss i+1 -> i+3
        bull_ob = np.zeros(len(c), bool)
        bear_ob = np.zeros(len(c), bool)
        for k in range(3, ob_lookback):
            ci, oi, c1, c3 = _sh(c, k), _sh(o, k), _sh(c, k - 1), _sh(c, k - 3)
            move = np.where(c1 != 0, (c3 - c1) / c1, np.nan)
            bull_ob |= (ci < oi) & (move > swing_pct) & (c >= ci) & (c <= oi)
            bear_ob |= (ci > oi) & (move < -swing_pct) & (c >= oi) & (c <= ci)
        # Liquidity Sweep an Tag s gegen die 20 Tage davor; v82 wertet s = t-1 und t-2
        rl = pd.Series(l).shift(1).rolling(lookback, min_periods=lookback).min().to_numpy()
        rh = pd.Series(h).shift(1).rolling(lookback, min_periods=lookback).max().to_numpy()
        sw_b = (l < rl) & (c > rl)
        sw_s = (h > rh) & (c < rh)
        sweep_bull_today = sw_b
        sweep_bull = (_sh(sw_b.astype(float), 1) == 1) | (_sh(sw_b.astype(float), 2) == 1)
        sweep_bear = (_sh(sw_s.astype(float), 1) == 1) | (_sh(sw_s.astype(float), 2) == 1)
        # Break of Structure
        bos_bull = c > rh
        bos_bear = c < rl
    score = (2 * bull_fvg.astype(int) - 2 * bear_fvg.astype(int) + 2 * bull_ob.astype(int) - 2 * bear_ob.astype(int)
             + sweep_bull.astype(int) - sweep_bear.astype(int) + bos_bull.astype(int) - bos_bear.astype(int))
    return pd.DataFrame({"bull_fvg": bull_fvg, "bull_ob": bull_ob, "sweep_today": sweep_bull_today,
                         "score": score}, index=df.index)


def _events(ict: pd.DataFrame, v: str) -> np.ndarray:
    prev = lambda a: np.concatenate([[False], a[:-1]])  # noqa: E731
    if v == "I1_fvg":
        a = ict["bull_fvg"].to_numpy(bool)
        return a & ~prev(a)
    if v == "I2_order_block":
        a = ict["bull_ob"].to_numpy(bool)
        return a & ~prev(a)
    if v == "I3_sweep":
        return ict["sweep_today"].to_numpy(bool)
    if v == "I4_ict_score":
        a = ict["score"].to_numpy() >= 3
        return a & ~prev(a)
    raise ValueError(v)


def ict_trades(prep: research.Prepared, icts: dict[str, pd.DataFrame], v: str, fm: fees.FeeModel,
               position_eur: float) -> list[TradeResult]:
    s = config.settings()
    min_px, min_turn = float(s.get("min_price", 2.0)), float(s.get("min_avg_turnover_eur", 0))
    max_gap = float(s.get("entry", {}).get("max_gap_atr", 0.5))
    comp_all = prep.panel.comp_rank
    out: list[TradeResult] = []
    for tk, f in prep.feats.items():
        if tk not in comp_all.columns or tk not in icts:
            continue
        df = prep.data[tk]
        mkt = prep.markets.get(tk, "us")
        idx = f.index
        comp = comp_all[tk].reindex(idx).to_numpy()
        ev = _events(icts[tk].reindex(idx).fillna(False), v)
        close, ma200 = f["close"].to_numpy(), f["ma200"].to_numpy()
        ok_cols = f[["ma50", "atr14"]].notna().all(axis=1).to_numpy()
        turn = f["turnover20"].to_numpy() * markets.approx_eur(markets.currency_of(tk))
        mf = prep.market.get(mkt)
        bclose = mf["close"] if mf is not None else None
        busy, n = -1, len(f)
        for i in np.flatnonzero(ev):
            if i < 260 or i >= n - 1 or busy >= i or not ok_cols[i]:
                continue
            if close[i] < min_px or not (turn[i] >= min_turn):
                continue
            if not (np.isfinite(ma200[i]) and close[i] > ma200[i]):
                continue
            sim = simulate(df, f, i, "long", "mittel", rank=comp, max_gap_atr=max_gap)
            if sim is None:
                continue
            days, gross, reason, _ = sim
            busy = i + days + 1
            sp = fees.spread_pct(turn[i], mkt)
            c = (fm.order_fee(position_eur) + fm.order_fee(position_eur * (1 + gross))) / position_eur * 100 + sp
            bench = 0.0
            if bclose is not None:
                b0, b1 = bclose.asof(idx[i + 1]), bclose.asof(idx[min(n - 1, i + 1 + days)])
                if np.isfinite(b0) and np.isfinite(b1) and b0 > 0:
                    bench = (b1 / b0 - 1) * 100
            out.append(TradeResult(tk, v, "long", "mittel", idx[i], days, gross * 100, gross * 100 - c, reason, c,
                                   bench, float("nan"), mkt, sp, idx[i + 1], idx[min(n - 1, i + 1 + days)],
                                   float(df["Open"].iat[i + 1]), "mittel"))
    return out


# ---------------------------------------------------------------- Lauf

def run(conn, fm: fees.FeeModel, keys: list[str], position_eur: float = 530.0, runs: int = 200,
        only: list[str] | None = None, log=print) -> dict:
    periods = [("2012-01-01", None), ("2012-01-01", "2019-01-01"), ("2019-01-01", None)]
    want = [v for v in ALL if not only or v in only or v == "basis"]
    vix = data.load_prices(conn, "^VIX")["Close"].dropna()
    log(f"VIX {vix.index[0].date()}–{vix.index[-1].date()}, Tage > 35 ab 2012: "
        f"{(vix[vix.index >= '2012-01-01'] > 35).mean() * 100:.1f} %")
    res: dict[str, dict[str, list[TradeResult]]] = {v: {} for v in want}
    closes_all: dict[str, pd.Series] = {}
    stats = []
    for k in keys:
        dfs, mk, sc, bench, shares = research.load(conn, [k], scan_only=False)
        log(f"{k}: {len(dfs)} Aktien")
        if len(dfs) < 20:
            continue
        closes_all.update({tk: df["Close"] for tk, df in dfs.items()})
        prep = research.prepare(dfs, mk, sc, bench, shares)
        base = Variant("basis", "-", "Standardregel")
        need_ict = any(v in want for v in VARIANTS_B + VARIANTS_C)
        icts = {tk: ict_frame(df) for tk, df in dfs.items()} if need_ict else {}
        if icts:
            st = pd.Timestamp("2012-01-01")
            allsc = pd.concat([x["score"][x.index >= st] for x in icts.values()])
            stats.append({"markt": k, "ict_score_pos_pct": round(float((allsc > 0).mean()) * 100, 0),
                          "ict_score_ge3_pct": round(float((allsc >= 3).mean()) * 100, 1)})
        res["basis"][k] = research.run_variant(prep, base, fm, position_eur)
        if "V2_vix_skala" in want:
            res["V2_vix_skala"][k] = res["basis"][k]   # gleiche Trades, nur die Positionsgröße ändert sich
        if "V1_vix_sperre" in want:
            ok = (vix <= VIX_EXTREME)
            mem = {tk: ok.reindex(f.index, method="ffill").fillna(True) for tk, f in prep.feats.items()}
            res["V1_vix_sperre"][k] = research.run_variant(prep, base, fm, position_eur, members=mem)
        if "C1_ict_filter" in want:
            mem = {tk: (icts[tk]["score"] > 0) for tk in prep.feats if tk in icts}
            res["C1_ict_filter"][k] = research.run_variant(prep, base, fm, position_eur, members=mem)
        for v in VARIANTS_B:
            if v in want:
                res[v][k] = ict_trades(prep, icts, v, fm, position_eur)
        log("  " + ", ".join(f"{v} {len(res[v].get(k, []))}" for v in want))
    fx = data.fx_book(conn)
    dfs_proxy = {tk: pd.DataFrame({"Close": s}) for tk, s in closes_all.items()}
    pt_rows, dep_frames = [], []
    size_fn = size_fn_from(vix)
    for v in want:
        groups = {"alle": [x for r in res[v].values() for x in r], "us": res[v].get("us", []),
                  "de": res[v].get("de", [])}
        for g, rr in groups.items():
            for row in runde7.per_trade(g, rr, periods):
                pt_rows.append({"variante": v, **row})
        log(f"Depot {v}")
        dep = runde4.depot(conn, dfs_proxy, {g: r for g, r in groups.items() if r}, fm, periods, 3, 1600.0, runs,
                           log, fx=fx, size_fn=size_fn if v == "V2_vix_skala" else None
                           ).rename(columns={"variante": "gruppe"})
        dep.insert(0, "variante", v)
        dep_frames.append(dep)
    return {"trades": pd.DataFrame(pt_rows), "depot": pd.concat(dep_frames, ignore_index=True),
            "ict": pd.DataFrame(stats)}


# ---------------------------------------------------------------- Urteil (vorab festgelegt)

def _num(v) -> float:
    return float(v) if v is not None and pd.notna(v) else float("-inf")


def judge(pt: pd.DataFrame, dep: pd.DataFrame) -> pd.DataFrame:
    full, halves = "2012–2026", ["2012–2018", "2019–2026"]
    d = dep[dep["gruppe"] == "alle"].set_index(["variante", "zeitraum"])
    have = set(d.index.get_level_values(0))
    out = []

    def x(v, col, p):
        return _num(d.loc[(v, p), col]) if (v, p) in d.index and col in d.columns else float("-inf")

    def rendite_weg(v):
        return (x(v, "median", full) > x("basis", "median", full) and x(v, "median", full) > x(v, "etf", full)
                and x(v, "schlaegt_etf_pct", full) >= 60 and all(x(v, "median", h) > x(v, "etf", h) for h in halves))

    for v in VARIANTS_A:
        if v not in have:
            continue
        risiko = (x(v, "rueckgang_median", full) >= x("basis", "rueckgang_median", full) + 5
                  and x(v, "median", full) >= x("basis", "median", full) - 1
                  and x(v, "median", full) >= x(v, "etf", full) - 1
                  and all(x(v, "rueckgang_median", h) > x("basis", "rueckgang_median", h)
                          and x(v, "median", h) >= x("basis", "median", h) - 2 for h in halves))
        r = rendite_weg(v)
        out.append({"variante": v, "risiko_weg": bool(risiko), "rendite_weg": bool(r), "bestanden": bool(risiko or r)})
    for v in VARIANTS_B:
        if v not in have:
            continue
        p = pt[(pt["variante"] == v)].copy()
        dd = dep[dep["variante"] == v].rename(columns={"gruppe": "markt"})
        lab = runde9.label("alle", p, dd, full, halves)
        out.append({"variante": v, **{k: val for k, val in lab.items() if k != "markt"},
                    "bestanden": lab["stufe"] == "belastbar"})
    for v in VARIANTS_C:
        if v not in have:
            continue
        out.append({"variante": v, "rendite_weg": bool(rendite_weg(v)), "bestanden": bool(rendite_weg(v))})
    return pd.DataFrame(out)


def main(argv: list[str] | None = None) -> None:
    import argparse

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde13")
    ap.add_argument("--db")
    ap.add_argument("--aus", default="runde13-ergebnis")
    ap.add_argument("--markt", nargs="+", choices=markets.all_keys())
    ap.add_argument("--nur", nargs="+", choices=ALL)
    ap.add_argument("--laeufe", type=int, default=200)
    a = ap.parse_args(argv)
    outdir = Path(a.aus)
    outdir.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.max_rows", 300)
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model("tr", "bestpreis")
    r = run(conn, fm, a.markt or markets.all_keys(), runs=a.laeufe, only=a.nur)
    tag = "-".join(a.nur) if a.nur else "alle"
    r["trades"].to_csv(outdir / f"trades-{tag}.csv", index=False)
    r["depot"].to_csv(outdir / f"depot-{tag}.csv", index=False)
    r["ict"].to_csv(outdir / f"ict-{tag}.csv", index=False)
    u = judge(r["trades"], r["depot"])
    u.to_csv(outdir / f"urteil-{tag}.csv", index=False)
    print(r["depot"].to_string(index=False))
    print(r["trades"].to_string(index=False))
    print(r["ict"].to_string(index=False))
    print(u.to_string(index=False))


if __name__ == "__main__":
    main()
