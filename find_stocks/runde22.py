"""Runde 22: Neue Short-Regeln (Vorab-Karte in docs/experimente.md, festgelegt 9. 12. 2026 vor dem ersten Lauf).

Teil A: Index-Shorts (Turbo Put auf S&P 500 / DAX) bei Abwärtstrend, vier Varianten.
Teil B: Einzelaktien-Shorts im S&P 500, zeitpunktgenau, aus belegten Anomalien (Verwässerung, Gewinnschock,
Lotterie-Aktien) und als Kombi nur im Bärenmarkt. Kosten wie im Backtest inkl. Turbo-Finanzierung.

    python -m find_stocks.runde22 --db KOPIE.db [--heutige-listen] --aus ORDNER
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import edgar, fees, research, runde15
from .backtest import TradeResult, cost_pct

PERIODS = [("2012-01-01", None), ("2012-01-01", "2019-01-01"), ("2019-01-01", None)]
INFO_PERIOD = ("2007-01-01", "2012-01-01")
HOLD = 63
STOP_ATR = 3.0
VARIANTS_A = ["A1_unter_ma200", "A2_ma200_nervoes", "A3_ma200_12m", "A4_ma200_breite"]
VARIANTS_B = ["B1_verwaesserung", "B2_gewinnschock", "B3_lotterie", "B4_belegt_im_baer"]


def _label(a: str, b: str | None) -> str:
    return f"{a[:4]}–{int(b[:4]) - 1 if b else 2026}"


def _sel(res: list[TradeResult], a: str, b: str | None) -> list[TradeResult]:
    ta, tb = pd.Timestamp(a), pd.Timestamp(b) if b else None
    return [r for r in res if r.entry_date >= ta and (tb is None or r.entry_date < tb)]


def _t(x: np.ndarray) -> float:
    n = len(x)
    if n < 3 or x.std(ddof=1) == 0:
        return float("nan")
    return float(x.mean() / (x.std(ddof=1) / math.sqrt(n)))


# ---------------------------------------------------------------- Teil A: Index-Shorts

def index_flags(b: pd.DataFrame, breadth: pd.Series | None) -> dict[str, pd.Series]:
    c = b["Close"]
    below = c < c.rolling(200, min_periods=200).mean()
    vol20 = c.pct_change().rolling(20).std() * math.sqrt(252)
    med = vol20.rolling(252, min_periods=200).median().shift(1)
    nervous = (vol20 >= 1.25 * med) | (vol20 >= 0.25)
    r12 = c / c.shift(252) - 1
    br = breadth.reindex(c.index).ffill() if breadth is not None else pd.Series(np.nan, index=c.index)
    return {"A1_unter_ma200": below, "A2_ma200_nervoes": below & nervous, "A3_ma200_12m": below & (r12 < 0),
            "A4_ma200_breite": below & (br < 0.40)}


def index_trades(b: pd.DataFrame, flag: pd.Series, fm: fees.FeeModel, position_eur: float, mkt: str,
                 name: str) -> list[TradeResult]:
    """Short ab Eröffnung nach dem ersten Signal-Schluss bis Eröffnung nach dem ersten Schluss ohne Signal."""
    o, c = b["Open"].to_numpy(float), b["Close"].to_numpy(float)
    f = flag.reindex(b.index).fillna(False).to_numpy(bool)
    idx = b.index
    out, i, n = [], 0, len(b)
    while i < n - 1:
        if not f[i]:
            i += 1
            continue
        j = i + 1
        while j < n - 1 and f[j]:
            j += 1
        e, x = o[i + 1], o[min(j + 1, n - 1)] if j < n - 1 else c[-1]
        days = max(1, j - i)
        gross = -(x / e - 1) * 100
        cost = cost_pct(fm, position_eur, 1e12, mkt, "short", days, False)
        out.append(TradeResult(name, name, "short", "index", idx[i], days, gross, gross - cost, "Signal aus",
                               cost, gross, float("nan"), mkt, float("nan"), idx[i + 1], idx[min(j + 1, n - 1)],
                               float(e), "index"))
        i = j + 1
    return out


def hedge_stats(b: pd.DataFrame, flag: pd.Series, a: str, bnd: str | None, hedge: float = 0.5) -> dict:
    """Index allein gegen Index + 50 % Short während des Signals (tägliche Rendite, Turbo-Kosten auf den Short)."""
    c = b["Close"]
    r = c.pct_change().fillna(0)
    on = flag.reindex(c.index).fillna(False).shift(1).fillna(False).astype(bool)   # ab Folgetag
    fin = fees.knockout_cost_pct(365) - fees.knockout_cost_pct(0)
    rh = r - on * hedge * (r + fin / 100 / 252)
    m = (c.index >= pd.Timestamp(a)) & ((c.index < pd.Timestamp(bnd)) if bnd else True)

    def st(x):
        x = x[m]
        eq = (1 + x).cumprod()
        yrs = len(x) / 252
        return round((eq.iloc[-1] ** (1 / yrs) - 1) * 100, 1), round(float((eq / eq.cummax() - 1).min()) * 100, 0)
    (ri, di), (rh_, dh) = st(r), st(rh)
    return {"index_pa": ri, "index_rueckgang": di, "mit_short_pa": rh_, "mit_short_rueckgang": dh,
            "tage_short_pct": round(float(on[m].mean()) * 100, 0)}


def run_a(conn, fm, position_eur, log=print) -> tuple[pd.DataFrame, pd.DataFrame]:
    rows, hedge_rows = [], []
    for mkt in ("us", "de"):
        dfs, mk, sc, bench, shares = research.load(conn, [mkt], scan_only=False)
        b = bench[mkt].dropna(subset=["Open", "Close"])
        close = pd.DataFrame({tk: df["Close"] for tk, df in dfs.items()}).reindex(b.index)
        ma = close.rolling(200, min_periods=200).mean()
        breadth = (close > ma).sum(axis=1) / ma.notna().sum(axis=1).replace(0, np.nan)
        log(f"Teil A {mkt}: Index {len(b)} Tage ab {b.index[0].date()}, Breite aus {len(dfs)} Aktien")
        for v, flag in index_flags(b, breadth).items():
            res = index_trades(b, flag, fm, position_eur, mkt, v)
            for a, bnd in [INFO_PERIOD, *PERIODS]:
                sel = _sel(res, a, bnd)
                net = np.array([r.net_pct for r in sel])
                rows.append({"variante": v, "markt": mkt, "zeitraum": _label(a, bnd), "trades": len(sel),
                             "netto_pct": round(float(net.mean()), 2) if len(sel) else None,
                             "summe_pct": round(float(net.sum()), 1) if len(sel) else 0.0,
                             "t": round(_t(net), 1), "treffer": round(float((net > 0).mean()) * 100, 0) if len(sel) else None,
                             "haltetage": round(float(np.mean([r.days for r in sel])), 0) if len(sel) else None})
                hedge_rows.append({"variante": v, "markt": mkt, "zeitraum": _label(a, bnd),
                                   **hedge_stats(b, flag, a, bnd)})
    return pd.DataFrame(rows), pd.DataFrame(hedge_rows)


def judge_a(tab: pd.DataFrame) -> pd.DataFrame:
    out = []
    for (v, mkt), g in tab.groupby(["variante", "markt"], sort=False):
        g = g.set_index("zeitraum")
        h1, h2, full = g.loc["2012–2018"], g.loc["2019–2026"], g.loc["2012–2026"]
        ok = bool((h1["netto_pct"] or -1) > 0 and (h2["netto_pct"] or -1) > 0 and full["summe_pct"] > 0)
        out.append({"variante": v, "markt": mkt, "netto 1. H": h1["netto_pct"], "netto 2. H": h2["netto_pct"],
                    "summe 2012–2026": full["summe_pct"], "bestanden": ok})
    return pd.DataFrame(out)


# ---------------------------------------------------------------- Teil B: Einzelaktien-Shorts

def stock_signals(prep: research.Prepared, facts: pd.DataFrame, members: dict[str, pd.Series] | None,
                  log=print) -> dict[str, pd.DataFrame]:
    idx = prep.panel.comp_rank.index
    cols = [tk for tk in prep.feats if prep.markets.get(tk) == "us"]
    close = pd.DataFrame({tk: prep.feats[tk]["close"] for tk in cols}).reindex(idx)
    ma50 = pd.DataFrame({tk: prep.feats[tk]["ma50"] for tk in cols}).reindex(idx)
    ma200 = pd.DataFrame({tk: prep.feats[tk]["ma200"] for tk in cols}).reindex(idx)
    mom = pd.DataFrame({tk: prep.feats[tk]["mom_12_1"] for tk in cols}).reindex(idx)
    mem = pd.DataFrame({tk: (members[tk] if members and tk in members else pd.Series(True, index=prep.data[tk].index))
                        for tk in cols}).reindex(idx).fillna(False).astype(bool)
    bm = prep.market.get("us")
    bear = ~bm["ma200"].reindex(idx).fillna(True).astype(bool) if bm is not None else pd.Series(False, index=idx)
    # SEC-Kennzahlen, nur was am Tag bekannt war
    ev = {}
    for tk, g in facts[facts["ticker"].isin(cols)].groupby("ticker"):
        e = runde15.firm_events(g)
        if not e.empty:
            ev[tk] = e
    log(f"  SEC-Kennzahlen für {len(ev)} von {len(cols)} Aktien")
    d = runde15.daily(ev, idx, cols, ["issuance", "sue"])
    react = runde15.earnings_reaction(prep.data, facts, idx, cols)
    # erste 5 Handelstage einer neuen Kursreaktion (Wert erscheint erstmals)
    first5 = pd.DataFrame(False, index=idx, columns=cols)
    started = react.notna() & ~(react.shift(1).notna() & (react == react.shift(1)))
    for k in range(5):
        first5 |= started.shift(k).fillna(False).astype(bool)
    # Lotterie: Streuung der Rendite gegen den Index über 60 Tage, Rang unter Mitgliedern
    r = close.pct_change()
    rm = bm["close"].reindex(idx).pct_change() if bm is not None else r.mean(axis=1)
    ivol = r.sub(rm, axis=0).rolling(60, min_periods=50).std()
    ivr = ivol.where(mem).rank(axis=1, pct=True)
    momr = mom.where(mem).rank(axis=1, pct=True)
    below200, below50 = close < ma200, close < ma50
    b1 = (d["issuance"] >= 0.10) & below200
    b2 = (d["sue"] <= -1) & (react <= -0.05) & first5 & below50
    b3 = (ivr >= 0.90) & (momr <= 1 / 3) & below200
    b4 = (b1 | b2) & pd.DataFrame(np.repeat(bear.to_numpy()[:, None], len(cols), 1), index=idx, columns=cols)
    out = {}
    for name, s in zip(VARIANTS_B, (b1, b2, b3, b4)):
        out[name] = (s.fillna(False) & mem).astype(bool)
        log(f"  {name}: {int(out[name].to_numpy().sum())} Signal-Tage")
    return out


def stock_trades(prep: research.Prepared, sig: pd.DataFrame, fm: fees.FeeModel, position_eur: float,
                 name: str) -> list[TradeResult]:
    bm = prep.market.get("us")
    bclose = bm["close"] if bm is not None else None
    out = []
    for tk in sig.columns:
        s = sig[tk]
        if not s.any():
            continue
        df, f = prep.data[tk], prep.feats[tk]
        s = s.reindex(f.index).fillna(False).to_numpy(bool)
        o, h, c = (df[k].reindex(f.index).to_numpy(float) for k in ("Open", "High", "Close"))
        atr = f["atr22"].to_numpy(float)
        turn = f["turnover20"].to_numpy(float)
        idx, n, busy = f.index, len(f), -1
        for i in range(260, n - 2):
            if i <= busy or not s[i] or not (np.isfinite(atr[i]) and c[i] >= 2.0 and np.isfinite(o[i + 1])):
                continue
            e = o[i + 1]
            stop = e + STOP_ATR * atr[i]
            end = min(n - 1, i + HOLD)
            x, reason, j = c[end], "Zeit", end
            for k in range(i + 1, end + 1):
                if o[k] >= stop and k > i + 1:
                    x, reason, j = o[k], "Stop (Lücke)", k
                    break
                if h[k] >= stop:
                    x, reason, j = stop, "Stop", k
                    break
            days = j - i
            gross = -(x / e - 1) * 100
            cost = cost_pct(fm, position_eur, turn[i] if np.isfinite(turn[i]) else None, "us", "short", days, False)
            bench = 0.0
            if bclose is not None:
                b0, b1 = bclose.asof(idx[i + 1]), bclose.asof(idx[j])
                if np.isfinite(b0) and np.isfinite(b1) and b0 > 0:
                    bench = -(b1 / b0 - 1) * 100
            out.append(TradeResult(tk, name, "short", "mittel", idx[i], days, gross, gross - cost, reason, cost, bench,
                                   float("nan"), "us", float("nan"), idx[i + 1], idx[j], float(e), "mittel"))
            busy = j
    return out


def run_b(conn, fm, position_eur, point_in_time=True, log=print) -> tuple[pd.DataFrame, dict]:
    dfs, mk, sc, bench, shares = research.load(conn, ["us"], scan_only=False)
    members = None
    if point_in_time:
        from . import survivorship
        members, _, note = survivorship.prepare(conn, dfs, mk, sc)
        log(note)
    prep = research.prepare(dfs, mk, sc, bench, shares)
    facts = edgar.load_facts(conn)
    sigs = stock_signals(prep, facts, members, log)
    rows, nets = [], {}
    for v in VARIANTS_B:
        res = stock_trades(prep, sigs[v], fm, position_eur, v)
        nets[v] = res
        for a, bnd in [INFO_PERIOD, *PERIODS]:
            sel = _sel(res, a, bnd)
            net = np.array([r.net_pct for r in sel])
            alpha = np.array([r.net_pct - r.bench_pct for r in sel])
            rows.append({"variante": v, "zeitraum": _label(a, bnd), "trades": len(sel),
                         "aktien": len({r.ticker for r in sel}),
                         "netto_pct": round(float(net.mean()), 2) if len(sel) else None, "t": round(_t(net), 1),
                         "alpha_pct": round(float(alpha.mean()), 2) if len(sel) else None,
                         "treffer": round(float((net > 0).mean()) * 100, 0) if len(sel) else None,
                         "stop_pct": round(float(np.mean([r.reason.startswith("Stop") for r in sel])) * 100, 0)
                         if len(sel) else None,
                         "kosten_pct": round(float(np.mean([r.cost_pct for r in sel])), 2) if len(sel) else None})
        log(f"  {v}: {len(res)} Trades")
    return pd.DataFrame(rows), nets


def judge_b(tab: pd.DataFrame) -> pd.DataFrame:
    out = []
    for v, g in tab.groupby("variante", sort=False):
        g = g.set_index("zeitraum")
        h1, h2, full = g.loc["2012–2018"], g.loc["2019–2026"], g.loc["2012–2026"]
        ok = bool((h1["netto_pct"] or -1) > 0 and (h2["netto_pct"] or -1) > 0 and (full["t"] or 0) >= 2
                  and (full["alpha_pct"] or -1) > 0)
        out.append({"variante": v, "netto 1. H": h1["netto_pct"], "netto 2. H": h2["netto_pct"], "t": full["t"],
                    "alpha": full["alpha_pct"], "bestanden": ok})
    return pd.DataFrame(out)


def main(argv: list[str] | None = None) -> None:
    import argparse

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde22")
    ap.add_argument("--db")
    ap.add_argument("--broker", default="tr")
    ap.add_argument("--tarif", default="bestpreis")
    ap.add_argument("--positionsgroesse", type=float, default=530.0)
    ap.add_argument("--heutige-listen", action="store_true", help="Teil B nur zur Information mit heutigen Listen")
    ap.add_argument("--nur", choices=["a", "b"])
    ap.add_argument("--aus", help="Ordner für CSV-Ausgaben")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model(a.broker, a.tarif)
    outdir = Path(a.aus) if a.aus else None
    if outdir:
        outdir.mkdir(parents=True, exist_ok=True)
    tag = "heute" if a.heutige_listen else "pit"
    with pd.option_context("display.width", 250, "display.max_columns", 40, "display.max_rows", 200):
        if a.nur != "b":
            ta, hd = run_a(conn, fm, a.positionsgroesse)
            ja = judge_a(ta)
            print("\nTeil A, Index-Shorts je Trade nach Kosten:\n" + ta.to_string(index=False))
            print("\nTeil A, Absicherung (Index + 50 % Short während Signal):\n" + hd.to_string(index=False))
            print("\nUrteil Teil A:\n" + ja.to_string(index=False))
            if outdir:
                ta.to_csv(outdir / "a_trades.csv", index=False)
                hd.to_csv(outdir / "a_absicherung.csv", index=False)
                ja.to_csv(outdir / "a_urteil.csv", index=False)
        if a.nur != "a":
            tb, _ = run_b(conn, fm, a.positionsgroesse, point_in_time=not a.heutige_listen)
            jb = judge_b(tb)
            print(f"\nTeil B ({tag}), Einzelaktien-Shorts je Trade nach Kosten:\n" + tb.to_string(index=False))
            print(f"\nUrteil Teil B ({tag}):\n" + jb.to_string(index=False))
            if outdir:
                tb.to_csv(outdir / f"b_trades_{tag}.csv", index=False)
                jb.to_csv(outdir / f"b_urteil_{tag}.csv", index=False)


if __name__ == "__main__":
    main()
