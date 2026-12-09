"""Runde 19: Findet Stock-Screener v2 Aktien früher, und taugt seine Auswahl mit besserem Ausstieg?
(Vorab-Karte in docs/experimente.md.)

Hintergrund: Im Vergleich vom 8. 12. 2026 verlor v2 (strict-medium-v5) je Trade −0,56 % gegen den Index, vor allem
durch enge Stops (~11 Tage Haltedauer) und Gebühren. Hier wird nur die AUSWAHL von v2 (Medium-Score
technical-score-v2 + Einstiegsfilter strategy_v3 + Einstiegslage entry_quality v1, nachgebaut aus dem Quellcode)
übernommen und mit anderen Ausstiegen kombiniert:

  - find-stocks-Ausstieg je Horizont: kurz, swing, mittel (backtest.simulate, gleiche Regeln wie die App),
  - feste Haltedauer 21/63/126/252 Handelstage (≈ 1/3/6/12 Monate).

Kontrolle ist die find-stocks-Auswahl (Standardregel momentum_trend: Rang ≥ entry_rank, Kurs > 200-Tage-Linie) mit
denselben Ausstiegen. Dazu die Frage "früher?": Wie oft geht einer find-stocks-Neuaufnahme eine v2-Neuaufnahme
voraus, wie viele Handelstage vorher, und was bringt der Vorlauf (Rendite vom v2- zum find-stocks-Tag gegen Index).

Zwei Universen: heutige Indexlisten aller Märkte und, als Pflicht-Nachtest (Runde 14), USA mit zeitpunktgenauer
S&P-500-Liste (Einstieg nur an Tagen, an denen die Aktie im Index war, ausgeschiedene Firmen mit Kursen dabei).

    python -m find_stocks.runde19 --db KOPIE.db [--laeufe 200] [--aus runde19-ergebnis] [--nur-pit]
"""
from __future__ import annotations

import gc
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import (
    config,
    data,
    fees,
    markets,
    research,
    runde4,
    runde7,
    runde9,
    survivorship,
)
from .backtest import TradeResult, simulate

FIRST_TEST, SPLIT = 2012, 2019
PERIODS = [(f"{FIRST_TEST}-01-01", None), (f"{FIRST_TEST}-01-01", f"{SPLIT}-01-01"), (f"{SPLIT}-01-01", None)]
FS_EXITS = ("kurz", "swing", "mittel")
FIXED = (21, 63, 126, 252)
EXITS = FS_EXITS + tuple(f"fest{h}" for h in FIXED)
HORIZON_OF = {"kurz": "kurz", "fest21": "kurz", "swing": "swing", "mittel": "mittel", "fest63": "mittel",
              "fest126": "mittel", "fest252": "lang"}
NEW_GAP = 20          # Neuaufnahme = Signal nach ≥ 20 Handelstagen ohne Signal
LOOKBACK = 126        # Fenster für "früher": v2-Neuaufnahme bis 126 Handelstage vor der find-stocks-Neuaufnahme
FWD = (21, 63, 126, 252)


# ------------------------------------------------------------------ v2 Medium-Score (zeitreihe)

def _ewm(s: pd.Series, a: float) -> pd.Series:
    return s.ewm(alpha=a, adjust=False).mean()


def v2_frame(df: pd.DataFrame, bclose: pd.Series | None) -> pd.DataFrame:
    """Nachbau von v2 (projekt_aktien_v.2/backend: screener.py technical-score-v2, strategy_v3 Einstiegsfilter,
    entry_quality v1) als Zeitreihe. Earnings-Sperre ist historisch nicht nachbildbar und fehlt.
    Identisch mit dem Nachbau aus dem Vergleich vom 8. 12. 2026 (vergleich-screener-v2/vgl_v2.py)."""
    o, h, l, c, v = (df[k].astype(float) for k in ("Open", "High", "Low", "Close", "Volume"))
    v = v.fillna(0.0)
    sma50, sma200 = c.rolling(50).mean(), c.rolling(200).mean()
    ema20, ema50 = c.ewm(span=20, adjust=False).mean(), c.ewm(span=50, adjust=False).mean()
    d = c.diff()
    rsi = 100 - 100 / (1 + _ewm(d.clip(lower=0), 1 / 14) / (_ewm((-d).clip(lower=0), 1 / 14) + 1e-10))
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    atr = _ewm(tr, 1 / 14)
    up, dn = h - h.shift(1), l.shift(1) - l
    pdm = up.where((up > dn) & (up > 0), 0.0)
    mdm = dn.where((dn > up) & (dn > 0), 0.0)
    pdi = 100 * _ewm(pdm, 1 / 14) / (atr + 1e-10)
    mdi = 100 * _ewm(mdm, 1 / 14) / (atr + 1e-10)
    adx = _ewm(100 * (pdi - mdi).abs() / (pdi + mdi + 1e-10), 1 / 14)
    hl = (h - l).replace(0, np.nan)
    mfv = (((c - l) - (h - c)) / hl).fillna(0) * v
    vsum = v.rolling(20).sum().replace(0, np.nan)
    cmf = (mfv.rolling(20).sum() / vsum).fillna(0.0)
    vwap = ((h + l + c) / 3 * v).rolling(20).sum() / vsum
    avgv = v.rolling(20).mean()
    vol_ratio = (v / avgv.replace(0, np.nan)).fillna(1.0)
    ret = c.pct_change()
    m, s = ret.rolling(252, min_periods=60).mean(), ret.rolling(252, min_periods=60).std()
    sharpe = ((m - 0.045 / 252) / s * np.sqrt(252)).fillna(0.0)
    roll_hi = c.rolling(252, min_periods=60).max()
    maxdd = ((c / roll_hi - 1) * 100).rolling(252, min_periods=60).min().fillna(0.0)
    year_high = c.rolling(252, min_periods=1).max()
    from_high = (c / year_high - 1) * 100
    rs = None
    if bclose is not None:
        b = bclose.reindex(c.index).ffill()
        rs = ((c / c.shift(20) - 1) - (b / b.shift(20) - 1)) * 100
    chg = ret * 100
    atr_pct = atr / c * 100

    above200 = c > sma200
    trend = pd.Series(0.0, index=c.index)
    gc_ = sma50 > sma200
    gc_fresh = gc_ & (sma50.shift(19) <= sma200.shift(19))
    trend += np.where(gc_fresh, 30, np.where(gc_, 18, np.where(((sma200 - sma50) / sma200) < 0.015, 10, 0)))
    trend += np.where(above200, 15, 0)
    e_above = ema20 > ema50
    e_cross = e_above & (ema20.shift(9) <= ema50.shift(9))
    trend += np.where(e_cross, 15, np.where(e_above, 8, 0))
    rsg = pd.Series(np.where(adx >= 30, 15, np.where(adx >= 25, 10, np.where(adx >= 20, 5, 0))), index=c.index,
                    dtype=float)
    if rs is not None:
        rsg += np.where(rs >= 5, 10, np.where(rs >= 2, 5, 0))
    mom = pd.Series(np.where((rsi >= 45) & (rsi <= 65), 12,
                             np.where(((rsi >= 40) & (rsi < 45)) | ((rsi > 65) & (rsi <= 72)), 5, 0)),
                    index=c.index, dtype=float)
    mom += np.where(macd > 0, 5, 0)
    brk = pd.Series(np.where(c >= year_high, 8, np.where(from_high >= -3, 2, np.where(from_high >= -8, 1, 0))),
                    index=c.index, dtype=float)
    vdiff = (c / vwap - 1) * 100
    brk += np.where((c > vwap) & (vwap > 0), np.where(vdiff >= 2, 8, 4), 0)
    upd = c > pc
    part = pd.Series(np.where(upd & (vol_ratio >= 1.5), 2, np.where(upd & (vol_ratio >= 1.2), 1, 0)),
                     index=c.index, dtype=float)
    part += np.where(cmf >= 0.15, 3, np.where(cmf >= 0.05, 2, 0))
    caps = {"trend": 35, "rs": 25, "mom": 20, "brk": 15, "part": 5}
    g = {"trend": trend.clip(0, 35), "rs": rsg.clip(0, 25), "mom": mom.clip(0, 20), "brk": brk.clip(0, 15),
         "part": part.clip(0, 5)}
    base = sum(g.values()).round()
    conf = sum((g[k] >= max(1.0, caps[k] * 0.30)).astype(int) for k in caps)
    breadth = conf.map({0: 29, 1: 49, 2: 69, 3: 84}).fillna(97)
    ema_dist = (c - ema20) / ema20
    stretched = (rsi > 70) | (ema_dist > 0.08)
    pen = (np.where(atr_pct >= 8, 12, np.where(atr_pct >= 5, 6, 0))
           + np.where(chg <= -8, 12, np.where(chg <= -5, 7, 0))
           + np.where(stretched, 10, 0) + np.where(sharpe <= 0, 5, 0) + np.where(maxdd <= -45, 6, 0)
           + np.where((atr_pct > 0) & (atr_pct < 0.3), 8, 0))
    pen = np.minimum(35, np.round(pen))
    score = np.maximum(0, np.minimum(np.minimum(97, breadth), base - pen))
    score = np.where(above200, score, np.minimum(score, 40))
    score = np.where(chg <= -8, np.minimum(score, 59), np.where(chg <= -5, np.minimum(score, 69), score))
    score = np.where(atr_pct >= 8, np.minimum(score, 69), score)
    score = pd.Series(score, index=c.index).where(sma200.notna() & rsi.notna(), 0).astype(float)
    overheat = (score >= 75) & stretched

    p20 = h.shift(1).rolling(20).max()
    is_brk = (p20 > 0) & (c >= p20) & (vol_ratio >= 1.2)
    anchor = np.where(is_brk, p20, ema20)
    pref_high = anchor + np.where(is_brk, 0.35, 0.50) * atr
    max_entry = anchor + np.where(is_brk, 0.75, 1.25) * atr
    lower = anchor - 0.75 * atr
    gap = (o - pc) / atr
    loc_ok = (c <= max_entry) & (c >= lower) & (rsi <= 72) & ~((gap > 1.0) & (c > pref_high))

    entry = ((score >= 70) & (c > sma200) & (sma50 > sma200) & (ema20 > ema50) & ~overheat & loc_ok
             & sma200.notna() & atr.notna())
    return pd.DataFrame({"score": score, "entry": entry.fillna(False), "max_entry": max_entry}, index=c.index)


# ------------------------------------------------------------------ Signale je Aktie

def signals(prep: research.Prepared, members: dict[str, pd.Series] | None = None) -> dict[str, dict]:
    """Je Ticker: Tagesindex, v2-Signal, find-stocks-Signal (bool-Arrays, gleiche Länge), v2-Höchstkurs, Rang."""
    s = config.settings()
    entry_rank = float(s.get("entry_rank", 0.90))
    min_px, min_turn = float(s.get("min_price", 2.0)), float(s.get("min_avg_turnover_eur", 0))
    comp_all = prep.panel.comp_rank
    out = {}
    for tk, f in prep.feats.items():
        if tk not in comp_all.columns:
            continue
        df = prep.data[tk]
        idx = f.index
        mf = prep.market.get(prep.markets.get(tk, "us"))
        bclose = mf["close"] if mf is not None else None
        fr = v2_frame(df.reindex(idx), bclose)
        close = f["close"].to_numpy()
        turn = f["turnover20"].to_numpy() * markets.approx_eur(markets.currency_of(tk))
        liquid = (close >= min_px) & (turn >= min_turn)
        comp = comp_all[tk].reindex(idx).to_numpy()
        ma200 = f["ma200"].to_numpy()
        ok_cols = f[["ma50", "atr14"]].notna().all(axis=1).to_numpy()
        fs = np.isfinite(comp) & (comp >= entry_rank) & np.isfinite(ma200) & (close > ma200) & ok_cols & liquid
        v2 = fr["entry"].to_numpy(dtype=bool) & liquid
        if members is not None:
            mem = members.get(tk)
            if mem is None:
                continue
            m = mem.reindex(idx, method="ffill").fillna(False).to_numpy(dtype=bool)
            fs, v2 = fs & m, v2 & m
        fs[:260] = False
        v2[:260] = False
        out[tk] = {"idx": idx, "v2": v2, "fs": fs, "max_entry": fr["max_entry"].to_numpy(), "comp": comp,
                   "v2score": fr["score"].to_numpy(),
                   "turn": turn, "bclose": bclose}
    return out


def new_entries(sig: np.ndarray, gap: int = NEW_GAP) -> np.ndarray:
    """Erster Signaltag nach mindestens `gap` Handelstagen ohne Signal."""
    prev = pd.Series(sig.astype(float)).shift(1).rolling(gap, min_periods=1).max().fillna(0).to_numpy()
    return sig & (prev == 0)


# ------------------------------------------------------------------ Trades

def trades(prep: research.Prepared, sigs: dict, rule: str, exit_: str, fm: fees.FeeModel,
           position_eur: float) -> list[TradeResult]:
    """Auswahl `rule` (v2 oder fs) mit Ausstieg `exit_`; je Aktie höchstens eine Position (wie run_variant)."""
    max_gap = float(config.settings().get("entry", {}).get("max_gap_atr", 0.5))
    out: list[TradeResult] = []
    for tk, sg in sigs.items():
        df, f = prep.data[tk], prep.feats[tk]
        idx = sg["idx"]
        df = df.reindex(idx)
        O, C = df["Open"].to_numpy(dtype=float), df["Close"].to_numpy(dtype=float)
        atr14 = f["atr14"].to_numpy()
        sig = sg[rule]
        n = len(idx)
        busy = -1
        mkt = prep.markets.get(tk, "us")
        for i in np.flatnonzero(sig):
            if i <= busy or i >= n - 1:
                continue
            e = i + 1
            if not (np.isfinite(O[e]) and O[e] > 0):
                continue
            # Einstiegsprüfung der jeweiligen Auswahl
            if rule == "v2" and np.isfinite(sg["max_entry"][i]) and O[e] > sg["max_entry"][i]:
                continue
            if exit_ in FS_EXITS:
                sim = simulate(df, f, i, "long", exit_, rank=sg["comp"],
                               max_gap_atr=max_gap if rule == "fs" else None)
                if sim is None:
                    continue
                days, gross, reason, _ = sim
            else:
                if rule == "fs" and np.isfinite(atr14[i]) and O[e] - C[i] > max_gap * atr14[i]:
                    continue
                hold = int(exit_[4:])
                x = min(n - 1, e + hold)
                if not np.isfinite(C[x]):
                    continue
                days, gross, reason = x - e, C[x] / O[e] - 1, "Haltedauer" if x == e + hold else "offen"
            busy = i + days + 1
            x = min(n - 1, e + days)
            sp = fees.spread_pct(sg["turn"][i], mkt)
            cost = (fm.order_fee(position_eur) + fm.order_fee(position_eur * (1 + gross))) / position_eur * 100 + sp
            bench = 0.0
            if sg["bclose"] is not None:
                b0, b1 = sg["bclose"].asof(idx[e]), sg["bclose"].asof(idx[x])
                if np.isfinite(b0) and np.isfinite(b1) and b0 > 0:
                    bench = (b1 / b0 - 1) * 100
            out.append(TradeResult(tk, f"{rule}_{exit_}", "long", HORIZON_OF[exit_], idx[i], int(days),
                                   gross * 100, gross * 100 - cost, reason, cost, bench, float("nan"), mkt, sp,
                                   idx[e], idx[x], float(O[e]), HORIZON_OF[exit_]))
    return out


# ------------------------------------------------------------------ Früher? und Rendite nach Neuaufnahme

def _fwd(px: np.ndarray, b: np.ndarray, e: int, x: int) -> tuple[float, float]:
    if x >= len(px) or not (np.isfinite(px[e]) and np.isfinite(px[x]) and px[e] > 0):
        return float("nan"), float("nan")
    r = (px[x] / px[e] - 1) * 100
    br = (b[x] / b[e] - 1) * 100 if np.isfinite(b[e]) and np.isfinite(b[x]) and b[e] > 0 else 0.0
    return r, r - br


def lead_rows(prep: research.Prepared, sigs: dict, universe: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(1) je Neuaufnahme (v2 und fs): Folgerendite 21/63/126/252 Tage ab Eröffnung t+1 gegen eigenen Index,
    ob die andere Auswahl vorher (≤126 T) oder nachher (≤126 T) dieselbe Aktie aufnahm.
    (2) je fs-Neuaufnahme mit v2-Vorläufer: Vorlauf in Handelstagen und Vorlauf-Rendite (v2-Tag → fs-Tag)."""
    ev, pairs = [], []
    for tk, sg in sigs.items():
        df = prep.data[tk].reindex(sg["idx"])
        idx = sg["idx"]
        O = df["Open"].to_numpy(dtype=float)
        b = (sg["bclose"].reindex(idx).ffill().to_numpy(dtype=float) if sg["bclose"] is not None
             else np.full(len(idx), np.nan))
        nv, nf = new_entries(sg["v2"]), new_entries(sg["fs"])
        pv, pf = np.flatnonzero(nv), np.flatnonzero(nf)
        mkt = prep.markets.get(tk, "us")
        for rule, pos, other in (("v2", pv, pf), ("fs", pf, pv)):
            for t in pos:
                before = other[(other <= t) & (other >= t - LOOKBACK)]
                after = other[(other > t) & (other <= t + LOOKBACK)]
                row = {"universum": universe, "markt": mkt, "ticker": tk, "auswahl": rule, "datum": idx[t],
                       "andere_vorher": len(before) > 0, "andere_nachher": len(after) > 0,
                       "vorlauf_tage": int(t - before[-1]) if len(before) else np.nan}
                for h in FWD:
                    r, a = _fwd(O, b, t + 1, t + 1 + h)
                    row[f"r{h}"], row[f"a{h}"] = r, a
                ev.append(row)
        for t in pf:
            before = pv[(pv <= t) & (pv >= t - LOOKBACK)]
            if not len(before):
                continue
            p = before[-1]
            r, a = _fwd(O, b, p + 1, t + 1)
            pairs.append({"universum": universe, "markt": mkt, "ticker": tk, "v2_datum": idx[p], "fs_datum": idx[t],
                          "vorlauf_tage": int(t - p), "vorlauf_r": r, "vorlauf_a": a})
    return pd.DataFrame(ev), pd.DataFrame(pairs)


def _tclust(df: pd.DataFrame, col: str, date_col: str) -> tuple[float, float, int]:
    """Mittel und t-Wert mit Monats-Clustern (erst je Einstiegsmonat mitteln, dann t über Monate)."""
    d = df[[date_col, col]].dropna()
    if d.empty:
        return float("nan"), float("nan"), 0
    mon = d.groupby(pd.to_datetime(d[date_col]).dt.to_period("M"))[col].mean()
    if len(mon) < 3 or mon.std(ddof=1) == 0:
        return float(d[col].mean()), float("nan"), len(d)
    return float(d[col].mean()), float(mon.mean() / (mon.std(ddof=1) / math.sqrt(len(mon)))), len(d)


def _periods_df(df: pd.DataFrame, date_col: str):
    for a, b in PERIODS:
        dt = pd.to_datetime(df[date_col])
        sel = df[(dt >= a) & ((dt < b) if b else True)]
        yield runde7._label(a, b), sel


def summarize_events(ev: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (uni, rule), g in ev.groupby(["universum", "auswahl"]):
        subsets = {"alle": g, "andere_danach": g[g["andere_nachher"] & ~g["andere_vorher"]],
                   "andere_nie": g[~g["andere_nachher"] & ~g["andere_vorher"]]}
        for sub, gs in subsets.items():
            for per, gp in _periods_df(gs, "datum"):
                row = {"universum": uni, "auswahl": rule, "teil": sub, "zeitraum": per, "neuaufnahmen": len(gp),
                       "andere_vorher_pct": round(100 * gp["andere_vorher"].mean(), 1) if len(gp) else np.nan,
                       "andere_nachher_pct": round(100 * gp["andere_nachher"].mean(), 1) if len(gp) else np.nan}
                for h in FWD:
                    m, t, _n = _tclust(gp, f"a{h}", "datum")
                    row[f"alpha{h}"], row[f"t{h}"] = round(m, 2), round(t, 1)
                    row[f"netto{h}"] = round(gp[f"r{h}"].mean(), 2) if len(gp) else np.nan
                rows.append(row)
    return pd.DataFrame(rows)


def summarize_pairs(pairs: pd.DataFrame, ev: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for uni, g in pairs.groupby("universum"):
        fs_n = ev[(ev["universum"] == uni) & (ev["auswahl"] == "fs")]
        for per, gp in _periods_df(g, "fs_datum"):
            fp = next(x for p_, x in _periods_df(fs_n, "datum") if p_ == per)
            m, t, n = _tclust(gp, "vorlauf_a", "fs_datum")
            rows.append({"universum": uni, "zeitraum": per, "fs_neuaufnahmen": len(fp), "mit_v2_vorher": n,
                         "anteil_pct": round(100 * n / max(1, len(fp)), 1),
                         "vorlauf_median_tage": float(gp["vorlauf_tage"].median()) if n else np.nan,
                         "vorlauf_0_tage_pct": round(100 * (gp["vorlauf_tage"] == 0).mean(), 1) if n else np.nan,
                         "vorlauf_rendite": round(gp["vorlauf_r"].mean(), 2) if n else np.nan,
                         "vorlauf_alpha": round(m, 2), "t_clust": round(t, 1)})
    return pd.DataFrame(rows)


def base_rate(sigs_by_uni: dict[str, dict], rule: str = "v2") -> dict[str, float]:
    """Zufallserwartung für 'v2 vorher': Anteil Aktien-Tage, an denen in den 126 T davor eine v2-Neuaufnahme lag."""
    out = {}
    for uni, sigs in sigs_by_uni.items():
        hit = tot = 0
        for sg in sigs.values():
            nv = new_entries(sg[rule]).astype(float)
            w = pd.Series(nv).rolling(LOOKBACK + 1, min_periods=1).max().to_numpy()
            valid = np.arange(len(nv)) >= 260 + LOOKBACK
            hit += int(w[valid].sum())
            tot += int(valid.sum())
        out[uni] = 100 * hit / max(1, tot)
    return out


# ------------------------------------------------------------------ Lauf

def _per_market_trades(prep, sigs, fm, position_eur, res, key):
    for rule in ("v2", "fs"):
        for ex in EXITS:
            res.setdefault(f"{rule}_{ex}", {})[key] = trades(prep, sigs, rule, ex, fm, position_eur)


_CTX: dict = {}


def _depot_job(job):
    from . import db
    uni, v, groups = job
    c = _CTX
    conn = db.connect(Path(c["db"]))
    dep = runde4.depot(conn, c["dfs"], groups, c["fm"], PERIODS, 3, 1600.0, c["runs"], lambda *x: None, fx=c["fx"]
                       ).rename(columns={"variante": "markt"})
    dep.insert(0, "variante", v)
    dep.insert(0, "universum", uni)
    return dep


def _depots(db_path, dfs_proxy, fx, fm, runs, jobs, workers, log, cache=None) -> list[pd.DataFrame]:
    """Depot-Simulation je Variante, parallel über Prozesse (fork, Daten geteilt). Fertige Varianten werden in
    `cache` abgelegt und beim nächsten Lauf übernommen."""
    import multiprocessing as mp
    _CTX.update(db=db_path, dfs=dfs_proxy, fx=fx, fm=fm, runs=runs)
    out, todo = [], []
    for j in jobs:
        f = cache / f"depot-{j[0]}-{j[1]}.csv" if cache else None
        if f is not None and f.exists():
            out.append(pd.read_csv(f))
        else:
            todo.append(j)
    log(f"Depot: {len(out)} aus Zwischenspeicher, {len(todo)} zu rechnen")
    with mp.get_context("fork").Pool(workers, maxtasksperchild=1) as pool:
        for dep in pool.imap_unordered(_depot_job, todo):
            uni, v = dep["universum"].iat[0], dep["variante"].iat[0]
            if cache is not None:
                dep.to_csv(cache / f"depot-{uni}-{v}.csv", index=False)
            log(f"Depot fertig: {uni} {v}")
            out.append(dep)
    return out


def run(conn, fm: fees.FeeModel, keys: list[str], position_eur: float = 530.0, runs: int = 200, pit: bool = True,
        heute: bool = True, log=print, db_path: str | None = None, workers: int = 4, cache: Path | None = None) -> dict:
    import pickle
    ck = cache / "phase1.pkl" if cache else None
    if ck is not None and ck.exists():
        with open(ck, "rb") as fh:
            res_today, res_pit, ev, pairs, br, closes_all = pickle.load(fh)
        log("Signale/Trades aus Zwischenspeicher")
    else:
        res_today, res_pit, ev, pairs, br, closes_all = _phase1(conn, fm, keys, position_eur, pit, heute, log)
        if ck is not None:
            ck.parent.mkdir(parents=True, exist_ok=True)
            with open(ck, "wb") as fh:
                pickle.dump((res_today, res_pit, ev, pairs, br, closes_all), fh)
    return _phase2(conn, fm, runs, log, db_path, workers, cache, res_today, res_pit, ev, pairs, br, closes_all)


def _phase1(conn, fm, keys, position_eur, pit, heute, log):
    res_today: dict[str, dict[str, list[TradeResult]]] = {}
    res_pit: dict[str, dict[str, list[TradeResult]]] = {}
    evs, prs, closes_all = [], [], {}
    sigs_base: dict[str, dict] = {}
    if heute:
        for k in keys:
            dfs, mk, sc, bench, shares = research.load(conn, [k], scan_only=False)
            if len(dfs) < 20:
                continue
            prep = research.prepare(dfs, mk, sc, bench, shares)
            sigs = signals(prep)
            closes_all.update({tk: df["Close"] for tk, df in dfs.items()})
            _per_market_trades(prep, sigs, fm, position_eur, res_today, k)
            e, p = lead_rows(prep, sigs, "heute")
            evs.append(e), prs.append(p)
            sigs_base[f"heute-{k}"] = {tk: {"v2": s_["v2"]} for tk, s_ in sigs.items()}
            log(f"{k}: {len(sigs)} Aktien, v2-Signaltage {sum(int(s_['v2'].sum()) for s_ in sigs.values()):,}, "
                f"fs-Signaltage {sum(int(s_['fs'].sum()) for s_ in sigs.values()):,}")
            del prep, dfs
            gc.collect()
    if pit:
        dfs, mk, sc, bench, shares = research.load(conn, ["us"], scan_only=False)
        members, _, text = survivorship.prepare(conn, dfs, mk, sc)
        log(text)
        prep = research.prepare(dfs, mk, sc, bench, shares)
        sigs = signals(prep, members)
        closes_all.update({tk: df["Close"] for tk, df in dfs.items()})
        _per_market_trades(prep, sigs, fm, position_eur, res_pit, "sp500_pit")
        e, p = lead_rows(prep, sigs, "sp500_pit")
        evs.append(e), prs.append(p)
        sigs_base["sp500_pit"] = {tk: {"v2": s_["v2"]} for tk, s_ in sigs.items()}
        del prep
        gc.collect()
    ev = pd.concat(evs, ignore_index=True)
    pairs = pd.concat(prs, ignore_index=True) if any(len(p) for p in prs) else pd.DataFrame()
    br = base_rate(sigs_base)
    return res_today, res_pit, ev, pairs, br, closes_all


def _phase2(conn, fm, runs, log, db_path, workers, cache, res_today, res_pit, ev, pairs, br, closes_all):
    fx = data.fx_book(conn)
    dfs_proxy = {tk: pd.DataFrame({"Close": s}) for tk, s in closes_all.items()}
    pt_rows, jobs = [], []
    for uni, res in (("heute", res_today), ("sp500_pit", res_pit)):
        for v, per in res.items():
            groups = dict(per)
            if uni == "heute":
                groups["alle"] = [x for r in per.values() for x in r]
            for g, rr in groups.items():
                for row in runde7.per_trade(g, rr, PERIODS):
                    pt_rows.append({"universum": uni, "variante": v, **row})
            depot_groups = {g: groups[g] for g in (("alle",) if uni == "heute" else ("sp500_pit",)) if groups.get(g)}
            jobs.append((uni, v, depot_groups))
    dep_frames = _depots(db_path, dfs_proxy, fx, fm, runs, jobs, workers, log, cache)
    return {"trades": pd.DataFrame(pt_rows), "depot": pd.concat(dep_frames, ignore_index=True), "events": ev,
            "pairs": pairs, "base": br}


# ---------------------------------------------------------------- Urteil (vorab festgelegt)

def judge(pt: pd.DataFrame, dep: pd.DataFrame) -> pd.DataFrame:
    """H1 je Ausstieg: v2-Auswahl besteht, wenn (a) heutige Listen, alle Märkte: Stufe 'belastbar' (runde9.label),
    (b) S&P 500 zeitpunktgenau: Alpha je Trade > 0 in beiden Hälften und t ≥ 2 gesamt,
    (c) Depot-Median (heute, alle, 2012–2026) über der find-stocks-Auswahl mit demselben Ausstieg."""
    full = runde7._label(*PERIODS[0])
    halves = [runde7._label(*p) for p in PERIODS[1:]]
    num = lambda v: float(v) if v is not None and pd.notna(v) else float("-inf")
    out = []
    for ex in EXITS:
        row = {"ausstieg": ex, "horizont": HORIZON_OF[ex]}
        for rule in ("v2", "fs"):
            v = f"{rule}_{ex}"
            p = pt[(pt["universum"] == "heute") & (pt["variante"] == v)]
            d = dep[(dep["universum"] == "heute") & (dep["variante"] == v)]
            lab = runde9.label("alle", p, d, full, halves) if not p.empty and not d.empty else {"stufe": "-"}
            pp = pt[(pt["universum"] == "sp500_pit") & (pt["variante"] == v)].set_index("zeitraum")
            pit_ok = (not pp.empty and all(num(pp.loc[h, "alpha_pct"]) > 0 for h in halves if h in pp.index)
                      and num(pp.loc[full, "t_alpha"]) >= 2) if full in pp.index else False
            dd = d[d["markt"] == "alle"].set_index("zeitraum")
            row[f"{rule}_stufe"] = lab["stufe"]
            row[f"{rule}_pit_alpha_t2"] = bool(pit_ok)
            row[f"{rule}_depot"] = num(dd.loc[full, "median"]) if full in dd.index else float("nan")
        row["v2_über_fs"] = row["v2_depot"] > row["fs_depot"]
        row["bestanden"] = bool(row["v2_stufe"] == "belastbar" and row["v2_pit_alpha_t2"] and row["v2_über_fs"])
        out.append(row)
    return pd.DataFrame(out)


def judge_early(ps: pd.DataFrame, base: dict[str, float]) -> pd.DataFrame:
    """H2 'früher': ≥ 50 % der fs-Neuaufnahmen haben eine v2-Neuaufnahme in den 126 T davor, Median-Vorlauf ≥ 10 T,
    Anteil ≥ 1,5 × Zufallserwartung. H3 'Vorlauf lohnt': Vorlauf-Alpha > 0 in beiden Hälften, t (Monats-Cluster)
    ≥ 2 gesamt. Beides in beiden Universen (heute alle Märkte, S&P 500 zeitpunktgenau)."""
    full = runde7._label(*PERIODS[0])
    halves = [runde7._label(*p) for p in PERIODS[1:]]
    out = []
    for uni, g in ps.groupby("universum"):
        g = g.set_index("zeitraum")
        b = np.mean([v for k, v in base.items() if k.startswith(uni)]) if uni == "heute" else base.get(uni, np.nan)
        h2 = bool(g.loc[full, "anteil_pct"] >= 50 and g.loc[full, "vorlauf_median_tage"] >= 10
                  and g.loc[full, "anteil_pct"] >= 1.5 * b)
        h3 = bool(all(g.loc[h, "vorlauf_alpha"] > 0 for h in halves) and g.loc[full, "t_clust"] >= 2)
        out.append({"universum": uni, "anteil_pct": g.loc[full, "anteil_pct"], "zufall_pct": round(b, 1),
                    "vorlauf_median_tage": g.loc[full, "vorlauf_median_tage"], "H2_früher": h2,
                    "vorlauf_alpha": g.loc[full, "vorlauf_alpha"], "t": g.loc[full, "t_clust"], "H3_lohnt": h3})
    return pd.DataFrame(out)


def judge_h3b(es: pd.DataFrame) -> pd.DataFrame:
    """H3b (Nachtrag nach Probelauf, ersetzt H3): Folge-Alpha ALLER v2-Neuaufnahmen je Horizont (1/3/6/12 M) > 0 in
    beiden Hälften und t (Monats-Cluster) ≥ 2 gesamt, in beiden Universen. Ohne Wissen, ob find-stocks später folgt."""
    full = runde7._label(*PERIODS[0])
    halves = [runde7._label(*p) for p in PERIODS[1:]]
    out = []
    for h in FWD:
        row = {"folge_tage": h}
        ok_all = True
        for uni in ("heute", "sp500_pit"):
            g = es[(es["universum"] == uni) & (es["auswahl"] == "v2") & (es["teil"] == "alle")].set_index("zeitraum")
            f = es[(es["universum"] == uni) & (es["auswahl"] == "fs") & (es["teil"] == "alle")].set_index("zeitraum")
            if g.empty:
                ok_all = False
                continue
            ok = bool(all(g.loc[x, f"alpha{h}"] > 0 for x in halves) and g.loc[full, f"t{h}"] >= 2)
            row[f"{uni}_v2_alpha"] = g.loc[full, f"alpha{h}"]
            row[f"{uni}_v2_t"] = g.loc[full, f"t{h}"]
            row[f"{uni}_fs_alpha"] = f.loc[full, f"alpha{h}"] if not f.empty else np.nan
            ok_all = ok_all and ok
        row["H3b_bestanden"] = ok_all
        out.append(row)
    return pd.DataFrame(out)


def main(argv: list[str] | None = None) -> None:
    import argparse

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde19")
    ap.add_argument("--db")
    ap.add_argument("--aus", default="runde19-ergebnis")
    ap.add_argument("--markt", nargs="+", choices=markets.all_keys())
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--nur-pit", action="store_true")
    ap.add_argument("--prozesse", type=int, default=4, help="parallele Depot-Simulationen")
    a = ap.parse_args(argv)
    out = Path(a.aus)
    out.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    pd.set_option("display.max_rows", 400)
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model("tr", "bestpreis")
    r = run(conn, fm, a.markt or markets.all_keys(), runs=a.laeufe, heute=not a.nur_pit,
            log=lambda *x: print(*x, flush=True), db_path=a.db, workers=a.prozesse, cache=out / "cache")
    r["trades"].to_csv(out / "trades.csv", index=False)
    r["depot"].to_csv(out / "depot.csv", index=False)
    r["events"].to_csv(out / "neuaufnahmen.csv.gz", index=False)
    if not r["pairs"].empty:
        r["pairs"].to_csv(out / "vorlauf.csv.gz", index=False)
    es = summarize_events(r["events"])
    es.to_csv(out / "neuaufnahmen_zusammen.csv", index=False)
    ps = summarize_pairs(r["pairs"], r["events"]) if not r["pairs"].empty else pd.DataFrame()
    ps.to_csv(out / "vorlauf_zusammen.csv", index=False)
    pd.Series(r["base"]).to_csv(out / "zufall.csv")
    u = judge(r["trades"], r["depot"]) if not a.nur_pit else pd.DataFrame()
    u.to_csv(out / "urteil.csv", index=False)
    ue = judge_early(ps, r["base"]) if not ps.empty else pd.DataFrame()
    ue.to_csv(out / "urteil_frueh.csv", index=False)
    u3 = judge_h3b(es)
    u3.to_csv(out / "urteil_h3b.csv", index=False)
    for name, df in (("Depot", r["depot"]), ("Trades", r["trades"]), ("Neuaufnahmen", es), ("Vorlauf", ps),
                     ("Urteil", u), ("Urteil früh", ue), ("Urteil H3b", u3)):
        print(f"\n== {name}\n{df.to_string(index=False)}")


if __name__ == "__main__":
    main()
