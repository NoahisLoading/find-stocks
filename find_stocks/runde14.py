"""Runde 14: Gradient Boosting statt fester Regel (Vorab-Karte in docs/experimente.md).

Ablauf:
  1. Je Markt Merkmale je Aktie und Tag (Kurs als Rang je Markt und Tag, Makro roh, Bilanz nur US) und das Ziel
     (Rang der Überrendite gegen den eigenen Index über 63 Handelstage ab Eröffnung t+1).
  2. Walk-forward: je Testjahr J ein Modell auf allen Stichproben (jeder 5. Handelstag), deren Ziel-Zeitraum mehr
     als EMBARGO Handelstage vor dem 1. 1. J endet. Ein festes Modell ohne Tuning.
  3. Tägliche Vorhersage im Testjahr -> ML-Rang je Markt und Tag -> Kaufregel M1–M3 bzw. Filter F1.
  4. Depot nach Kosten und Steuern gegen den Welt-ETF, Alpha je Trade gegen den eigenen Index, größter Rückgang,
     gesamt und je Zeithälfte; Urteil nach der vorab festgelegten Skala.

    python -m find_stocks.runde14 --db KOPIE.db [--sec sec_facts.csv.gz] [--laeufe 200] [--aus runde14-ergebnis]
"""
from __future__ import annotations

import gc
import math
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, data, edgar, fees, markets, research, runde4, runde7, runde9, survivorship
from .backtest import TradeResult, simulate
from .research import Variant

HORIZON = 63          # Handelstage des Ziels
EMBARGO = 21          # Handelstage Abstand zwischen Ende des Ziel-Zeitraums und Beginn des Testjahrs
SAMPLE_EVERY = 5      # Trainingsstichprobe jeder 5. Handelstag
FIRST_TEST, LAST_TEST, SPLIT = 2012, 2026, 2019
ENTRY_RANK, HOLD_RANK, FILTER_RANK = 0.90, 0.60, 0.50

PRICE_FEATS = ["mom_12_1", "mom_6_1", "mom_3", "ret_1m", "near_high", "near_low", "rsi14", "rsi3", "macd_rel",
               "atr_pct", "vol_ann", "vol60", "vol_ratio", "log_turn", "d_ma50", "d_ma200", "ma50_200",
               "comp_rank", "mom_rank", "mom_vs_index"]
MACRO_FEATS = ["idx_d_ma200", "idx_mom12", "idx_vol20", "vix", "vix_rel", "tnx", "curve", "tnx_chg3m"]
BS_FEATS = [f"bs_{m}" for m in edgar.METRICS]
SETS = {"M1_kurs": PRICE_FEATS, "M2_kurs_makro": PRICE_FEATS + MACRO_FEATS,
        "M3_alles": PRICE_FEATS + MACRO_FEATS + BS_FEATS}
VARIANTS = ["M1_kurs", "M2_kurs_makro", "M3_alles", "F1_ml_filter"]
ALL = ["basis"] + VARIANTS


def model():
    from sklearn.ensemble import HistGradientBoostingRegressor
    return HistGradientBoostingRegressor(learning_rate=0.05, max_iter=300, max_leaf_nodes=31, min_samples_leaf=500,
                                         l2_regularization=1.0, random_state=0)


# ---------------------------------------------------------------- Merkmale

def _rank(df: pd.DataFrame) -> pd.DataFrame:
    return df.rank(axis=1, pct=True)


def macro_frame(conn, bench_close: pd.Series | None, idx: pd.DatetimeIndex) -> pd.DataFrame:
    """Makro je Handelstag des Markts, nur mit Schlusskursen bis einschließlich t."""
    def ser(tk):
        s = data.load_prices(conn, tk)
        return s["Close"].dropna() if len(s) else pd.Series(dtype=float)

    def at(s):
        return s.reindex(s.index.union(idx)).ffill().reindex(idx) if len(s) else pd.Series(np.nan, index=idx)

    vix, tnx, irx = ser("^VIX"), ser("^TNX"), ser("^IRX")
    out = pd.DataFrame(index=idx)
    if bench_close is not None and len(bench_close):
        b = bench_close.dropna()
        out["idx_d_ma200"] = at(b / b.rolling(200).mean() - 1)
        out["idx_mom12"] = at(b / b.shift(252) - 1)
        out["idx_vol20"] = at(b.pct_change().rolling(20).std() * math.sqrt(252))
    else:
        for c in ("idx_d_ma200", "idx_mom12", "idx_vol20"):
            out[c] = np.nan
    out["vix"] = at(vix)
    out["vix_rel"] = at(vix / vix.rolling(252, min_periods=200).median())
    out["tnx"] = at(tnx)
    out["curve"] = at(tnx - irx.reindex(tnx.index).ffill())
    out["tnx_chg3m"] = at(tnx - tnx.shift(63))
    return out


def market_features(conn, prep: research.Prepared, mkt: str, bs: dict[str, pd.DataFrame] | None) -> pd.DataFrame:
    """Lange Tabelle (Datum, Ticker, Merkmale, Ziel) für einen Markt."""
    s = config.settings()
    min_px, min_turn = float(s.get("min_price", 2.0)), float(s.get("min_avg_turnover_eur", 0))
    idx = prep.panel.comp_rank.index
    tks = [tk for tk in prep.feats if tk in prep.panel.comp_rank.columns]
    F = {tk: prep.feats[tk] for tk in tks}

    def col(name, fn=None):
        return pd.DataFrame({tk: (fn(f) if fn else f[name]) for tk, f in F.items()}).reindex(idx)

    close = col("close")
    turn = pd.DataFrame({tk: F[tk]["turnover20"] * markets.approx_eur(markets.currency_of(tk)) for tk in tks}
                        ).reindex(idx)
    mf = prep.market.get(mkt)
    bclose = mf["close"].reindex(idx).ffill() if mf is not None else None
    bmom = (bclose / bclose.shift(252) - 1) if bclose is not None else pd.Series(np.nan, index=idx)
    raw = {
        "mom_12_1": col("mom_12_1"), "mom_6_1": col("mom_6_1"), "mom_3": col("mom_3"), "ret_1m": col("ret_1m"),
        "near_high": col("near_high"), "near_low": col("near_low"), "rsi14": col("rsi14"), "rsi3": col("rsi3"),
        "macd_rel": col(None, lambda f: f["macd_hist"] / f["close"]), "atr_pct": col("atr_pct"),
        "vol_ann": col("vol_ann"), "vol60": col("vol60"), "vol_ratio": col("vol_ratio"),
        "log_turn": np.log1p(turn), "d_ma50": col(None, lambda f: f["close"] / f["ma50"] - 1),
        "d_ma200": col(None, lambda f: f["close"] / f["ma200"] - 1),
        "ma50_200": col(None, lambda f: f["ma50"] / f["ma200"] - 1),
        "mom_vs_index": col("mom_12_1").sub(bmom, axis=0),
    }
    feats = {k: _rank(v) for k, v in raw.items()}
    feats["comp_rank"] = prep.panel.comp_rank.reindex(index=idx, columns=tks)
    feats["mom_rank"] = prep.panel.mom_rank.reindex(index=idx, columns=tks)
    if bs:
        for m in edgar.METRICS:
            feats[f"bs_{m}"] = _rank(bs[m].reindex(index=idx, columns=tks))
    else:
        for m in edgar.METRICS:
            feats[f"bs_{m}"] = pd.DataFrame(np.nan, index=idx, columns=tks)
    # Ziel: Eröffnung t+1 -> Schluss t+HORIZON+1 gegen Index Schluss t -> Schluss t+HORIZON+1
    opn = pd.DataFrame({tk: prep.data[tk]["Open"] for tk in tks}).reindex(idx)
    fut = close.shift(-(HORIZON + 1)) / opn.shift(-1) - 1
    bfut = (bclose.shift(-(HORIZON + 1)) / bclose - 1) if bclose is not None else 0.0
    excess = fut.sub(bfut, axis=0) if bclose is not None else fut
    excess = excess.where((close >= min_px) & (turn >= min_turn) & feats["mom_12_1"].notna())
    label = _rank(excess)
    end_pos = np.arange(len(idx)) + HORIZON + 1
    label_end = pd.Series([idx[p] if p < len(idx) else pd.NaT for p in end_pos], index=idx)
    eligible = (close >= min_px) & (turn >= min_turn) & feats["mom_12_1"].notna()

    long = pd.DataFrame({"date": np.repeat(idx.values, len(tks)), "ticker": np.tile(np.array(tks), len(idx))})
    for k in PRICE_FEATS + BS_FEATS:
        long[k] = feats[k].to_numpy(dtype=np.float32).ravel()
    long["label"] = label.to_numpy(dtype=np.float32).ravel()
    long["excess"] = excess.to_numpy(dtype=np.float32).ravel()
    long["turn_rank"] = _rank(turn.where(eligible)).to_numpy(dtype=np.float32).ravel()
    long["eligible"] = eligible.to_numpy().ravel()
    long["label_end"] = np.repeat(label_end.values, len(tks))
    long["sample"] = np.repeat((np.arange(len(idx)) % SAMPLE_EVERY) == 0, len(tks))
    mac = macro_frame(conn, bclose, idx)
    for k in MACRO_FEATS:
        long[k] = np.repeat(mac[k].to_numpy(dtype=np.float32), len(tks))
    long["markt"] = mkt
    long = long[long["eligible"] & long["date"].ge(pd.Timestamp("2008-01-01"))].drop(columns="eligible")
    return long.reset_index(drop=True)


def balance_frames(conn, cache: Path | None, idx: pd.DatetimeIndex, tickers: list[str], log=print):
    f = cache / "sec_metrics.pkl" if cache else None
    if f is not None and f.exists():
        met = pd.read_pickle(f)
    else:
        facts = edgar.load_facts(conn)
        if facts.empty:
            log("keine SEC-Daten in der DB")
            return None
        log(f"SEC: {facts['ticker'].nunique()} Firmen, zeitpunktgenaue Kennzahlen rechnen …")
        met = edgar.pit_metrics(facts)
        if f is not None:
            met.to_pickle(f)
    return edgar.daily_frames(met, idx, tickers)


# ---------------------------------------------------------------- Walk-forward

def walk_forward(allf: pd.DataFrame, log=print) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Vorhersage je (Datum, Ticker) für 2012–2026 und Rang-IC je Jahr/Umsatz-Drittel (nur Einordnung)."""
    preds = {name: np.full(len(allf), np.nan, dtype=np.float32) for name in SETS}
    years = allf["date"].dt.year.to_numpy()
    lab_ok = allf["label"].notna().to_numpy()
    samp = allf["sample"].to_numpy()
    ic_rows = []
    for y in range(FIRST_TEST, LAST_TEST + 1):
        start = pd.Timestamp(f"{y}-01-01")
        test = years == y
        if not test.any():
            continue
        # purged + embargoed: Ziel-Zeitraum endet mehr als EMBARGO Handelstage (~ 1,5 × Kalendertage) vor J
        cutoff = start - pd.Timedelta(days=int(EMBARGO * 1.5))
        le = allf["label_end"].to_numpy()
        train = samp & lab_ok & (le < np.datetime64(cutoff))
        for name, cols in SETS.items():
            cols = [c for c in cols if allf.loc[train, c].notna().any()]   # ganz leere Spalten (Bilanz ohne US)
            X = allf.loc[train, cols].to_numpy(dtype=np.float32)
            yv = allf.loc[train, "label"].to_numpy(dtype=np.float32)
            m = model().fit(X, yv)
            preds[name][test] = m.predict(allf.loc[test, cols].to_numpy(dtype=np.float32))
            log(f"  {y} {name}: {train.sum():,} Trainingszeilen (bis {pd.Timestamp(allf.loc[train, 'date'].max()).date()}),"
                f" {test.sum():,} Vorhersagen")
        gc.collect()
    out = allf[["date", "ticker", "markt", "label", "turn_rank", "sample"]].copy()
    for name in SETS:
        out[name] = preds[name]
        out[f"{name}_rang"] = out.groupby(["markt", "date"])[name].rank(pct=True)
    # Einordnung: IC = mittlere Rang-Korrelation je (Markt, Tag), nur Stichprobentage mit bekanntem Ziel
    ev = out[out["sample"] & out["label"].notna() & out["M1_kurs"].notna()].copy()
    ev["jahr"] = ev["date"].dt.year
    ev["groesse"] = pd.cut(ev["turn_rank"], [0, 1 / 3, 2 / 3, 1.0], labels=["klein", "mittel", "groß"],
                           include_lowest=True)
    for name in SETS:
        ev["p"] = ev.groupby(["markt", "date"])[name].rank(pct=True)
        for by in ("jahr", "groesse"):
            g = ev.groupby([by, "markt", "date"], observed=True)[["p", "label"]].corr().xs("p", level=-1)["label"]
            s = g.groupby(level=0, observed=True).agg(["mean", "count"])
            for key, r in s.iterrows():
                ic_rows.append({"modell": name, "gruppe": by, "wert": str(key), "ic": round(float(r["mean"]), 4),
                                "tage": int(r["count"])})
        # Top- minus Flop-Zehntel des Ziels (Überrendite-Rang ist ohne Einheit, daher roh: excess über 63 Tage)
    return out, pd.DataFrame(ic_rows)


# ---------------------------------------------------------------- Trades

def ml_trades(prep: research.Prepared, rank: pd.DataFrame, name: str, fm: fees.FeeModel,
              position_eur: float) -> list[TradeResult]:
    """Kauf bei ML-Rang ≥ ENTRY_RANK und Grundfilter der Regel; Halteband über den ML-Rang (wie Mittel)."""
    s = config.settings()
    min_px, min_turn = float(s.get("min_price", 2.0)), float(s.get("min_avg_turnover_eur", 0))
    max_gap = float(s.get("entry", {}).get("max_gap_atr", 0.5))
    out: list[TradeResult] = []
    for tk, f in prep.feats.items():
        if tk not in rank.columns:
            continue
        df, mkt, idx = prep.data[tk], prep.markets.get(tk, "us"), f.index
        r = rank[tk].reindex(idx).to_numpy(dtype=float)
        close, ma200 = f["close"].to_numpy(), f["ma200"].to_numpy()
        ok_cols = f[["ma50", "atr14"]].notna().all(axis=1).to_numpy()
        turn = f["turnover20"].to_numpy() * markets.approx_eur(markets.currency_of(tk))
        mf = prep.market.get(mkt)
        bclose = mf["close"] if mf is not None else None
        busy, n = -1, len(f)
        with np.errstate(invalid="ignore"):
            cand = np.flatnonzero(r >= ENTRY_RANK)
        for i in cand:
            if i < 260 or i >= n - 1 or busy >= i or not ok_cols[i]:
                continue
            if close[i] < min_px or not (turn[i] >= min_turn):
                continue
            if not (np.isfinite(ma200[i]) and close[i] > ma200[i]):
                continue
            # Halteband: NaN-Rang (z. B. Tag ohne Vorhersage) zählt als „halten“
            sim = simulate(df, f, i, "long", "mittel", rank=np.where(np.isfinite(r), r, 1.0), max_gap_atr=max_gap)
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
            out.append(TradeResult(tk, name, "long", "mittel", idx[i], days, gross * 100, gross * 100 - c, reason, c,
                                   bench, float(r[i]) * 100, mkt, sp, idx[i + 1], idx[min(n - 1, i + 1 + days)],
                                   float(df["Open"].iat[i + 1]), "mittel"))
    return out


# ---------------------------------------------------------------- Lauf

def run(conn, fm: fees.FeeModel, keys: list[str], cache: Path, position_eur: float = 530.0, runs: int = 200,
        log=print) -> dict:
    periods = [(f"{FIRST_TEST}-01-01", None), (f"{FIRST_TEST}-01-01", f"{SPLIT}-01-01"), (f"{SPLIT}-01-01", None)]
    cache.mkdir(parents=True, exist_ok=True)
    us_like = {"us", "us_mid", "us_small"}
    # Pass 1: Merkmale je Markt
    parts, used = [], []
    for k in keys:
        fpk = cache / f"feat-{k}.pkl"
        if fpk.exists():
            parts.append(pd.read_pickle(fpk))
            used.append(k)
            log(f"{k}: Merkmale aus Zwischenspeicher")
            continue
        dfs, mk, sc, bench, shares = research.load(conn, [k], scan_only=False)
        if len(dfs) < 20:
            continue
        prep = research.prepare(dfs, mk, sc, bench, shares)
        bs = None
        if k in us_like:
            bs = balance_frames(conn, cache, prep.panel.comp_rank.index, list(prep.feats), log)
        lf = market_features(conn, prep, k, bs)
        lf.to_pickle(fpk)
        log(f"{k}: {len(dfs)} Aktien, {len(lf):,} Aktien-Tage")
        parts.append(lf)
        used.append(k)
        del prep, dfs, bs
        gc.collect()
    allf = pd.concat(parts, ignore_index=True)
    del parts
    gc.collect()
    log(f"Merkmale gesamt: {len(allf):,} Zeilen, {allf['ticker'].nunique()} Aktien")
    pk = cache / "pred.pkl"
    if pk.exists():
        with open(pk, "rb") as fh:
            pred, ic = pickle.load(fh)
    else:
        pred, ic = walk_forward(allf, log)
        with open(pk, "wb") as fh:
            pickle.dump((pred, ic), fh)
    del allf
    gc.collect()
    # Pass 2: Trades je Markt
    res: dict[str, dict[str, list[TradeResult]]] = {v: {} for v in ALL}
    closes_all: dict[str, pd.Series] = {}
    for k in used:
        dfs, mk, sc, bench, shares = research.load(conn, [k], scan_only=False)
        prep = research.prepare(dfs, mk, sc, bench, shares)
        closes_all.update({tk: df["Close"] for tk, df in dfs.items()})
        pk_ = pred[pred["markt"] == k]
        ranks = {name: pk_.pivot(index="date", columns="ticker", values=f"{name}_rang") for name in SETS}
        res["basis"][k] = research.run_variant(prep, Variant("basis", "-", "Standardregel"), fm, position_eur)
        for name in SETS:
            res[name][k] = ml_trades(prep, ranks[name], name, fm, position_eur)
        r3 = ranks["M3_alles"]
        mem = {tk: (r3[tk] >= FILTER_RANK) for tk in prep.feats if tk in r3.columns}
        res["F1_ml_filter"][k] = research.run_variant(prep, Variant("F1_ml_filter", "-", "Regel + ML-Filter"), fm,
                                                      position_eur, members=mem)
        log(f"{k}: " + ", ".join(f"{v} {len(res[v][k])}" for v in ALL))
        del prep
        gc.collect()
    fx = data.fx_book(conn)
    dfs_proxy = {tk: pd.DataFrame({"Close": s}) for tk, s in closes_all.items()}
    pt_rows, dep_frames = [], []
    for v in ALL:
        groups = {"alle": [x for r in res[v].values() for x in r], "us": res[v].get("us", []),
                  "de": res[v].get("de", [])}
        for g, rr in groups.items():
            for row in runde7.per_trade(g, rr, periods):
                pt_rows.append({"variante": v, **row})
        log(f"Depot {v}")
        dep = runde4.depot(conn, dfs_proxy, {g: r for g, r in groups.items() if r}, fm, periods, 3, 1600.0, runs,
                           log, fx=fx).rename(columns={"variante": "gruppe"})
        dep.insert(0, "variante", v)
        dep_frames.append(dep)
    return {"trades": pd.DataFrame(pt_rows), "depot": pd.concat(dep_frames, ignore_index=True), "ic": ic}


# ---------------------------------------------------------------- Nachtest: S&P 500 zeitpunktgenau

def run_pit(conn, fm: fees.FeeModel, cache: Path, position_eur: float = 530.0, runs: int = 200, log=print) -> dict:
    """Nur USA, Universum = S&P-500-Mitglieder am jeweiligen Tag plus ausgeschiedene Firmen mit Kursen (wie Runde 3).
    Training, Rang und Einstieg nur an Tagen, an denen die Aktie im Index war."""
    periods = [(f"{FIRST_TEST}-01-01", None), (f"{FIRST_TEST}-01-01", f"{SPLIT}-01-01"), (f"{SPLIT}-01-01", None)]
    cache.mkdir(parents=True, exist_ok=True)
    dfs, mk, sc, bench, shares = research.load(conn, ["us"], scan_only=False)
    members, _, text = survivorship.prepare(conn, dfs, mk, sc)
    log(text)
    prep = research.prepare(dfs, mk, sc, bench, shares)
    pk = cache / "pit-pred.pkl"
    if pk.exists():
        with open(pk, "rb") as fh:
            pred, ic = pickle.load(fh)
    else:
        bs = balance_frames(conn, cache, prep.panel.comp_rank.index, list(prep.feats), log)
        lf = market_features(conn, prep, "us", bs)
        mem = pd.concat({tk: s_.astype(bool) for tk, s_ in members.items()}).rename("m")
        mem.index.names = ["ticker", "date"]
        lf = lf.join(mem, on=["ticker", "date"])
        lf = lf[lf["m"].fillna(False).astype(bool)].drop(columns="m").reset_index(drop=True)
        # Ziel-Rang nur unter den Mitgliedern des Tages neu bilden
        lf["label"] = lf.groupby("date")["excess"].rank(pct=True).astype(np.float32)
        log(f"zeitpunktgenau: {len(lf):,} Aktien-Tage, {lf['ticker'].nunique()} Aktien")
        pred, ic = walk_forward(lf, log)
        with open(pk, "wb") as fh:
            pickle.dump((pred, ic), fh)
    res: dict[str, list[TradeResult]] = {}
    res["basis"] = research.run_variant(prep, Variant("basis", "-", "Standardregel"), fm, position_eur,
                                        members=members)
    ranks = {name: pred.pivot(index="date", columns="ticker", values=f"{name}_rang") for name in SETS}
    for name in SETS:
        res[name] = ml_trades(prep, ranks[name], name, fm, position_eur)
    r3 = ranks["M3_alles"]
    memf = {tk: (r3[tk].reindex(members[tk].index) >= FILTER_RANK) & members[tk].astype(bool)
            for tk in members if tk in r3.columns}
    res["F1_ml_filter"] = research.run_variant(prep, Variant("F1_ml_filter", "-", "Regel + ML-Filter"), fm,
                                               position_eur, members=memf)
    log(", ".join(f"{v} {len(r)}" for v, r in res.items()))
    fx = data.fx_book(conn)
    dfs_proxy = {tk: pd.DataFrame({"Close": df["Close"]}) for tk, df in dfs.items()}
    pt_rows, dep_frames = [], []
    for v, rr in res.items():
        for row in runde7.per_trade("alle", rr, periods):
            pt_rows.append({"variante": v, **row})
        dep = runde4.depot(conn, dfs_proxy, {"alle": rr}, fm, periods, 3, 1600.0, runs, log, fx=fx
                           ).rename(columns={"variante": "gruppe"})
        dep.insert(0, "variante", v)
        dep_frames.append(dep)
    return {"trades": pd.DataFrame(pt_rows), "depot": pd.concat(dep_frames, ignore_index=True), "ic": ic}


# ---------------------------------------------------------------- Urteil (vorab festgelegt)

def judge(pt: pd.DataFrame, dep: pd.DataFrame) -> pd.DataFrame:
    full, halves = f"{FIRST_TEST}–2026", [f"{FIRST_TEST}–{SPLIT - 1}", f"{SPLIT}–2026"]
    num = lambda v: float(v) if v is not None and pd.notna(v) else float("-inf")  # noqa: E731
    base = dep[(dep["variante"] == "basis") & (dep["gruppe"] == "alle")].set_index("zeitraum")
    out = []
    for v in VARIANTS:
        p = pt[pt["variante"] == v]
        d = dep[dep["variante"] == v].rename(columns={"gruppe": "markt"})
        if p.empty or d.empty:
            continue
        lab = runde9.label("alle", p, d, full, halves)
        dd = d[d["markt"] == "alle"].set_index("zeitraum")
        over_base = full in dd.index and full in base.index and num(dd.loc[full, "median"]) > num(base.loc[full, "median"])
        out.append({"variante": v, **{k: val for k, val in lab.items() if k != "markt"},
                    "über heutiger Regel": bool(over_base),
                    "bestanden": bool(lab["stufe"] == "belastbar" and over_base)})
    return pd.DataFrame(out)


def main(argv: list[str] | None = None) -> None:
    import argparse

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde14")
    ap.add_argument("--db")
    ap.add_argument("--sec", help="sec_facts.csv.gz, falls die Tabelle in der DB fehlt")
    ap.add_argument("--aus", default="runde14-ergebnis")
    ap.add_argument("--markt", nargs="+", choices=markets.all_keys())
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--zeitpunktgenau", action="store_true", help="Nachtest nur S&P 500 mit Mitgliedszeiten")
    a = ap.parse_args(argv)
    outdir = Path(a.aus)
    outdir.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.max_rows", 300)
    conn = db.connect(Path(a.db) if a.db else None)
    if a.sec and edgar.load_facts(conn).empty:
        print(f"SEC-Daten eingelesen: {edgar.import_csv(conn, a.sec)} Zeilen")
    fm = fees.model("tr", "bestpreis")
    if a.zeitpunktgenau:
        r, tag = run_pit(conn, fm, outdir / "cache", runs=a.laeufe), "pit-"
    else:
        r, tag = run(conn, fm, a.markt or markets.all_keys(), outdir / "cache", runs=a.laeufe), ""
    r["trades"].to_csv(outdir / f"{tag}trades.csv", index=False)
    r["depot"].to_csv(outdir / f"{tag}depot.csv", index=False)
    r["ic"].to_csv(outdir / f"{tag}ic.csv", index=False)
    u = judge(r["trades"], r["depot"])
    u.to_csv(outdir / f"{tag}urteil.csv", index=False)
    print(r["depot"].to_string(index=False))
    print(r["trades"].to_string(index=False))
    print(r["ic"].to_string(index=False))
    print(u.to_string(index=False))


if __name__ == "__main__":
    main()
