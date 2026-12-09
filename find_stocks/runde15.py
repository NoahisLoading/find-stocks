"""Runde 15: Analysten-Scoring aus belegten Faktoren, zeitpunktgenau (Vorab-Karte in docs/experimente.md).

Ein quantitativer Analyst bewertet eine Aktie nicht mit festen geschätzten Punkten, sondern mit Kennzahlen, die in
der Forschung über Jahrzehnte und viele Länder eine Mehrrendite gezeigt haben, jeweils im Vergleich zum eigenen
Sektor (z-Werte), gemittelt je Thema und mit gleichem Gewicht über die Themen. Hier wird jeder Baustein zuerst
einzeln im Querschnitt geprüft (Teil A, Faktor-Labor) und der Gesamtscore dann im Depot nach Kosten und Steuern
gegen den Welt-ETF (Teil B).

Themen: V Bewertung, Q Qualität, I Investitionen, R Kapitalrückfluss, E Gewinnüberraschung, M Momentum,
L ruhiger Kurs; nur zur Information D Dividende und G Gewinnwachstum.

Zeitpunktgenau: SEC-Zahlen gelten ab dem Kalendertag nach der Veröffentlichung, höchstens 15 Monate nach dem
Stichtag. Die Kursreaktion auf Quartalszahlen gilt ab dem zweiten Handelstag nach dem Meldetag.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import edgar, factors, fees, research, runde4
from . import markets as markets_mod
from .backtest import TradeResult
from .research import Variant

THEMES = ("V", "Q", "I", "R", "E", "M", "L")
INFO = ("D", "G")
NAMES = {"V": "Bewertung", "Q": "Qualität", "I": "Investitionen", "R": "Kapitalrückfluss",
         "E": "Gewinnüberraschung", "M": "Momentum", "L": "ruhiger Kurs", "D": "Dividende",
         "G": "Gewinnwachstum", "S": "Analysten-Score"}
SPLITS = (2, 3, 4, 5, 6, 7, 8, 10, 15, 20, 1.5, 2.5, 1.25)
MAX_AGE = 456
EAR_VALID = 70          # Handelstage, die eine Kursreaktion als Baustein gilt (~100 Kalendertage)


def variants() -> list[Variant]:
    return [
        Variant("basis", "-", "aktuelle Regel"),
        Variant("B1_score_gewicht", "S", "Analysten-Score mit Gewicht 0,35 im Composite",
                extra_weights={"analyst": 0.35}),
        Variant("B2_score_veto", "S", "Kauf nur bei Analysten-Score > 0", filter_on="analyst"),
    ]


# ---------------------------------------------------------------- SEC-Reihen je Aktie

def split_adjust(inst: pd.DataFrame) -> pd.DataFrame:
    """Aktienzahl auf heutige Basis (wie die split-bereinigten Kurse). Ein Split = runder Sprung der Aktienzahl
    zwischen zwei Stichtagen (Faktor 2, 3, 1,5 ... oder dessen Kehrwert, auf 2,5 % genau)."""
    if inst.empty:
        return inst
    s = inst.sort_values("end").drop_duplicates("end", keep="first").reset_index(drop=True)
    v = s["val"].to_numpy(dtype=float)
    factor = np.ones(len(v))
    for k in range(1, len(v)):
        if not (v[k - 1] > 0 and v[k] > 0):
            continue
        r = v[k] / v[k - 1]
        if 0.77 < r < 1.3:
            continue
        for c in SPLITS:
            for cand in (c, 1 / c):
                if abs(r / cand - 1) < 0.025:
                    factor[:k] *= cand
                    break
            else:
                continue
            break
    s["val"] = v * factor
    # zurück auf die Veröffentlichungen: je filed der Wert mit dem jüngsten Stichtag
    m = dict(zip(s["end"], s["val"]))
    out = inst.copy()
    out["val"] = out["end"].map(m).fillna(out["val"])
    return out


def _known_asof(series: pd.DataFrame, col: str, at: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Letzter bekannter Wert (jüngster Stichtag) je Zeitpunkt `at` (datetime64) und dessen Stichtag."""
    if series is None or series.empty:
        return np.full(len(at), np.nan), np.full(len(at), np.datetime64("NaT", "ns"), dtype="datetime64[ns]")
    s = edgar._running_latest(series)
    pos = np.searchsorted(s["filed"].to_numpy(dtype="datetime64[ns]"), at, side="right") - 1
    vals = s[col].to_numpy(dtype=float)
    ends = s["end"].to_numpy(dtype="datetime64[ns]")
    ok = pos >= 0
    return (np.where(ok, vals[np.clip(pos, 0, None)], np.nan),
            np.where(ok, ends[np.clip(pos, 0, None)], np.datetime64("NaT", "ns")))


def _lag_value(series: pd.DataFrame, col: str, at: np.ndarray, ends: np.ndarray, days=(350, 380)) -> np.ndarray:
    """Wert mit Stichtag ein Jahr vor `ends`, wie er bis `at` bekannt war."""
    out = np.full(len(at), np.nan)
    if series is None or series.empty:
        return out
    f = series["filed"].to_numpy(dtype="datetime64[ns]")
    e = series["end"].to_numpy(dtype="datetime64[ns]")
    v = series[col].to_numpy(dtype=float)
    for i, (a, E) in enumerate(zip(at, ends)):
        if np.isnat(E):
            continue
        gap = (E - e) / np.timedelta64(1, "D")
        k = np.where((f <= a) & (gap >= days[0]) & (gap <= days[1]))[0]
        if len(k):
            out[i] = v[k[-1]]
    return out


def sue_series(ttm: pd.DataFrame) -> pd.DataFrame:
    """Gewinnüberraschung je Meldung: Veränderung des 12-Monats-Gewinns zum Vorquartal (= Quartal gegen
    Vorjahresquartal) geteilt durch die Streuung dieser Veränderungen über die letzten 8 Quartale (mind. 4)."""
    if ttm.empty:
        return pd.DataFrame(columns=["filed", "end", "sue"])
    t = ttm.sort_values("end").drop_duplicates("end", keep="first").reset_index(drop=True)
    e = t["end"].to_numpy(dtype="datetime64[ns]")
    v = t["ttm"].to_numpy(dtype=float)
    rows = []
    diffs: list[float] = []
    for k in range(1, len(t)):
        gap = (e[k] - e[k - 1]) / np.timedelta64(1, "D")
        if not 70 <= gap <= 110:
            diffs = []
            continue
        d = v[k] - v[k - 1]
        hist = diffs[-8:]
        if len(hist) >= 4:
            sd = float(np.std(hist, ddof=1))
            if sd > 0:
                rows.append((t["filed"].iat[k], t["end"].iat[k], float(np.clip(d / sd, -5, 5))))
        diffs.append(d)
    return pd.DataFrame(rows, columns=["filed", "end", "sue"])


def firm_events(df: pd.DataFrame) -> pd.DataFrame:
    """Alle Kennzahlen einer Firma je Veröffentlichungsdatum (Spalte known)."""
    ttm = {it: edgar.ttm_series(edgar._pool(df, it)) for it in ("ni", "rev", "ocf", "gp", "cogs", "div", "buyback",
                                                                 "issue")}
    inst = {it: edgar.instant_series(edgar._pool(df, it)) for it in ("assets", "liab", "equity")}
    sh = edgar._pool(df, "shares")
    if sh.empty:
        sh = edgar._pool(df, "shares_bs")
    sh_inst = split_adjust(edgar.instant_series(sh)) if not sh.empty else pd.DataFrame(columns=["filed", "end", "val"])
    sue = sue_series(ttm["ni"])
    dates = set()
    for t in [*ttm.values(), *inst.values(), sh_inst, sue]:
        dates |= set(pd.to_datetime(t["filed"]))
    if not dates:
        return pd.DataFrame()
    idx = pd.DatetimeIndex(sorted(dates))
    at = idx.to_numpy(dtype="datetime64[ns]")
    cur, ends = {}, {}
    for it, t in ttm.items():
        cur[it], ends[it] = _known_asof(t, "ttm", at)
    for it, t in inst.items():
        cur[it], ends[it] = _known_asof(t, "val", at)
    cur["shares"], ends["shares"] = _known_asof(sh_inst, "val", at)
    cur["sue"], ends["sue"] = _known_asof(sue, "sue", at)
    ni_prev = _lag_value(ttm["ni"], "ttm", at, ends["ni"])
    a_prev = _lag_value(inst["assets"], "val", at, ends["assets"])
    s_prev = _lag_value(sh_inst, "val", at, ends["shares"], days=(330, 400))
    A = np.where(cur["assets"] > 0, cur["assets"], np.nan)
    gp = np.where(np.isfinite(cur["gp"]), cur["gp"], cur["rev"] - cur["cogs"])
    liab = np.where(np.isfinite(cur["liab"]), cur["liab"], cur["assets"] - cur["equity"])
    payout = (np.nan_to_num(cur["div"]) + np.nan_to_num(cur["buyback"]) - np.nan_to_num(cur["issue"]))
    payout = np.where(np.isfinite(cur["div"]) | np.isfinite(cur["buyback"]), payout, np.nan)
    sue_age = (at - ends["sue"]) / np.timedelta64(1, "D")
    return pd.DataFrame({
        "known": idx, "end": ends["ni"],
        "ni": cur["ni"], "rev": cur["rev"], "ocf": cur["ocf"], "equity": cur["equity"],
        "div": np.where(np.isfinite(cur["div"]), cur["div"], np.where(np.isfinite(cur["ni"]), 0.0, np.nan)),
        "payout": payout, "shares": cur["shares"],
        "gpa": gp / A, "roa": cur["ni"] / A, "accruals": (cur["ocf"] - cur["ni"]) / A,
        "lowlev": -(liab / A),
        "asset_growth": np.where(a_prev > 0, cur["assets"] / a_prev - 1, np.nan),
        "issuance": np.where(s_prev > 0, cur["shares"] / s_prev - 1, np.nan),
        "ni_growth": (cur["ni"] - ni_prev) / A,
        "sue": np.where(sue_age <= 200, cur["sue"], np.nan),
    })


def daily(events: dict[str, pd.DataFrame], idx: pd.DatetimeIndex, cols: list[str], fields: list[str]) -> dict:
    """Tägliche Tabellen (Datum × Aktie), gültig ab dem Tag nach `known`, höchstens MAX_AGE Tage nach dem Stichtag."""
    out = {c: pd.DataFrame(np.nan, index=idx, columns=cols) for c in fields}
    days = idx.to_numpy(dtype="datetime64[ns]")
    for tk, g in events.items():
        if tk not in out[fields[0]].columns or g.empty:
            continue
        g = g.sort_values("known")
        known = (g["known"] + pd.Timedelta(days=1)).to_numpy(dtype="datetime64[ns]")
        pos = np.searchsorted(known, days, side="right") - 1
        valid = pos >= 0
        ends = g["end"].to_numpy(dtype="datetime64[ns]")
        e = ends[np.clip(pos, 0, None)]
        age = np.where(valid & ~np.isnat(e), (days - e) / np.timedelta64(1, "D"), np.inf)
        ok = valid & (age <= MAX_AGE)
        for c in fields:
            v = g[c].to_numpy(dtype=float)
            out[c][tk] = np.where(ok, v[np.clip(pos, 0, None)], np.nan)
    return out


def market_cap(close: pd.DataFrame, shares: pd.DataFrame, div: pd.DataFrame, now_shares: dict[str, float],
               log=print) -> pd.DataFrame:
    """Börsenwert = Kurs × Aktienzahl. Die Kurse sind dividendenbereinigt (früher zu niedrig); das wird mit der
    eigenen Dividendenrendite zurückgerechnet. Aktien, deren SEC-Aktienzahl heute nicht zum Börsenwert von Yahoo
    passt (Faktor > 1,6, z. B. mehrere Aktiengattungen), bekommen keinen Börsenwert."""
    mc0 = close * shares
    y = (div / mc0).clip(0, 0.15).fillna(0)
    fut = y[::-1].cumsum()[::-1].shift(-1).fillna(0) / 252
    mc = mc0 * np.exp(fut)
    bad = []
    for tk in mc.columns:
        s_last = shares[tk].dropna()
        ref = now_shares.get(tk)
        if len(s_last) and ref and ref > 0:
            r = float(s_last.iloc[-1]) / ref
            if not 1 / 1.6 < r < 1.6:
                bad.append(tk)
    if bad:
        log(f"  Börsenwert verworfen (Aktienzahl passt nicht zu Yahoo): {len(bad)} Aktien")
        mc[bad] = np.nan
    return mc.where(mc > 0)


def earnings_reaction(data: dict[str, pd.DataFrame], facts: pd.DataFrame, idx: pd.DatetimeIndex,
                      cols: list[str]) -> pd.DataFrame:
    """Kursreaktion auf die Quartalszahlen: Der Meldetag der Zahlen (Pressemitteilung) steht nicht in den SEC-Daten,
    die 10-Q kommt oft Wochen später. Deshalb gilt als Meldetag der Handelstag mit dem höchsten Volumen (gegen den
    50-Tage-Schnitt) zwischen Stichtag + 10 Tagen und dem Tag nach der 10-Q/10-K. Reaktion = Rendite vom Vortag bis
    zum Folgetag minus Gleichgewicht aller Aktien. Gilt ab dem 2. Handelstag nach max(Meldetag, 10-Q) für 70 Tage."""
    close = pd.DataFrame({tk: data[tk]["Close"] for tk in cols if tk in data}).reindex(idx)
    vol = pd.DataFrame({tk: data[tk]["Volume"] for tk in cols if tk in data}).reindex(idx)
    ret3 = close.shift(-1) / close.shift(1) - 1           # Vortag bis Folgetag, Wert am Meldetag
    mret3 = ret3.mean(axis=1)
    relvol = vol / vol.rolling(50, min_periods=20).mean().shift(1)
    out = pd.DataFrame(np.nan, index=idx, columns=cols)
    ni = facts[(facts["item"] == "ni")].dropna(subset=["end", "filed"])
    days = idx.to_numpy(dtype="datetime64[ns]")
    n = len(idx)
    for tk, g in ni.groupby("ticker"):
        if tk not in close.columns:
            continue
        g = g.assign(e=pd.to_datetime(g["end"]), f=pd.to_datetime(g["filed"]))
        first = g.sort_values("f").drop_duplicates("e", keep="first")
        rv = relvol[tk].to_numpy()
        r3 = (ret3[tk] - mret3).to_numpy()
        col = np.full(n, np.nan)
        for e, f in zip(first["e"], first["f"]):
            if (f - e).days > 120:          # spät nachgereichte Vorjahreszahlen
                continue
            a = np.searchsorted(days, np.datetime64(e + pd.Timedelta(days=10)))
            b = np.searchsorted(days, np.datetime64(f), side="right")   # bis einschließlich Tag nach der Meldung
            b = min(b + 1, n - 2)
            if b <= a:
                continue
            w = rv[a:b]
            if not np.isfinite(w).any():
                continue
            k = a + int(np.nanargmax(w))
            fpos = np.searchsorted(days, np.datetime64(f))
            start = max(k, fpos) + 2
            if start >= n or not np.isfinite(r3[k]):
                continue
            col[start:min(n, start + EAR_VALID)] = r3[k]
        out[tk] = col
    return out


# ---------------------------------------------------------------- Bausteine und Score

def build_themes(prep: research.Prepared, facts: pd.DataFrame, sectors: dict[str, str], markets: dict[str, str],
                 now_shares: dict[str, float], log=print) -> tuple[dict[str, pd.DataFrame], dict]:
    idx = prep.panel.comp_rank.index
    cols = list(prep.panel.comp_rank.columns)
    events = {}
    for i, (tk, g) in enumerate(facts[facts["ticker"].isin(cols)].groupby("ticker"), 1):
        ev = firm_events(g)
        if not ev.empty:
            events[tk] = ev
        if i % 100 == 0:
            log(f"  SEC-Kennzahlen {i} Firmen")
    fields = ["ni", "rev", "ocf", "equity", "div", "payout", "shares", "gpa", "roa", "accruals", "lowlev",
              "asset_growth", "issuance", "ni_growth", "sue"]
    d = daily(events, idx, cols, fields)
    close = pd.DataFrame({tk: prep.data[tk]["Close"] for tk in cols}).reindex(idx)
    mc = market_cap(close, d["shares"], d["div"], now_shares, log)

    def z(x):
        return factors.zscore(x.replace([np.inf, -np.inf], np.nan), sectors, markets)

    def theme(parts, need):
        cnt = sum(p.notna().astype(int) for p in parts)
        return (sum(p.fillna(0) for p in parts) / cnt.replace(0, np.nan)).where(cnt >= need)

    ear = earnings_reaction(prep.data, facts, idx, cols)
    raw = {
        "ep": d["ni"] / mc, "bp": (d["equity"] / mc).where(d["equity"] > 0), "sp": d["rev"] / mc,
        "cfp": d["ocf"] / mc, "dy": d["div"] / mc, "shy": d["payout"] / mc,
    }
    zs = {k: z(v) for k, v in raw.items()}
    T = {
        "V": theme([zs["ep"], zs["bp"], zs["sp"], zs["cfp"]], 2),
        "Q": theme([z(d["gpa"]), z(d["roa"]), z(d["accruals"]), z(d["lowlev"])], 2),
        "I": z(-d["asset_growth"].clip(-0.5, 2)),
        "R": theme([z(-d["issuance"].clip(-0.3, 1)), zs["shy"]], 1),
        "E": theme([z(d["sue"]), z(ear)], 1),
        "M": prep.panel.z["momentum"].reindex(index=idx, columns=cols),
        "L": prep.panel.z["lowvol"].reindex(index=idx, columns=cols),
        "D": zs["dy"].where(d["div"].notna()),
        "G": z(d["ni_growth"].clip(-1, 1)),
    }
    cnt = sum(T[k].notna().astype(int) for k in THEMES)
    S = (sum(T[k].fillna(0) for k in THEMES) / cnt.replace(0, np.nan)).where(cnt >= 4)
    T["S"] = S
    cov = {}
    for y in (2010, 2012, 2015, 2019, 2023, 2026):
        dd = idx[idx >= pd.Timestamp(f"{y}-01-02")]
        if len(dd):
            cov[y] = {k: round(float(T[k].loc[dd[0]].notna().mean()) * 100) for k in (*THEMES, "S")}
    return T, cov


# ---------------------------------------------------------------- Teil A: Faktor-Labor

def month_ends(idx: pd.DatetimeIndex) -> pd.DatetimeIndex:
    s = pd.Series(idx, index=idx)
    return pd.DatetimeIndex(s.groupby(idx.to_period("M")).max().values)


def factor_lab(T: dict[str, pd.DataFrame], close: pd.DataFrame, first_year: int, split_year: int,
               members: dict[str, pd.Series] | None = None) -> pd.DataFrame:
    me = month_ends(close.index)
    me = me[me >= pd.Timestamp(f"{first_year - 1}-12-01")]
    px = close.loc[me]
    fwd = px.shift(-1) / px - 1
    elig = px >= 2.0
    if members:
        mem = pd.DataFrame({tk: s.reindex(me, method="ffill") for tk, s in members.items()}).reindex(
            index=me, columns=px.columns).fillna(False).astype(bool)
        elig &= mem
    rows = []
    for k, X in T.items():
        x = X.reindex(index=me, columns=px.columns)
        ics, spreads, dates = [], [], []
        for d in me[:-1]:
            m = elig.loc[d] & x.loc[d].notna() & fwd.loc[d].notna()
            if m.sum() < 30:
                continue
            xs, rs = x.loc[d][m], fwd.loc[d][m]
            ics.append(xs.rank().corr(rs.rank()))
            top = xs >= xs.quantile(0.8)
            spreads.append(float(rs[top].mean() - rs.mean()))
            dates.append(d)
        s = pd.DataFrame({"ic": ics, "spread": spreads}, index=pd.DatetimeIndex(dates))
        row = {"baustein": k, "thema": NAMES[k], "monate": len(s)}
        for lab, a, b in (("", None, None), (" 1. H", None, f"{split_year}-01-01"), (" 2. H", f"{split_year}-01-01", None)):
            ss = s
            if a:
                ss = ss[ss.index >= pd.Timestamp(a)]
            if b:
                ss = ss[ss.index < pd.Timestamp(b)]
            ss = ss[ss.index >= pd.Timestamp(f"{first_year}-01-01") - pd.Timedelta(days=40)]
            n = len(ss)
            ic_m = ss["ic"].mean() if n else np.nan
            ic_t = ic_m / (ss["ic"].std(ddof=1) / math.sqrt(n)) if n > 2 and ss["ic"].std() > 0 else np.nan
            row["IC" + lab] = round(float(ic_m), 3) if n else None
            row["t" + lab] = round(float(ic_t), 1) if np.isfinite(ic_t) else None
            row["Top20 % p.a." + lab] = round(float(ss["spread"].mean()) * 1200, 1) if n else None
        row["trägt"] = bool((row.get("t") or 0) > 2 and (row.get("IC 1. H") or 0) > 0 and (row.get("IC 2. H") or 0) > 0)
        rows.append(row)
    return pd.DataFrame(rows)


def theme_correlation(T: dict[str, pd.DataFrame], close: pd.DataFrame) -> pd.DataFrame:
    """Mittlere Querschnitts-Korrelation der Themen (wie stark messen sie dasselbe?)."""
    me = month_ends(close.index)
    keys = [*THEMES, "D", "G"]
    acc = np.zeros((len(keys), len(keys)))
    n = 0
    for d in me[::3]:
        df = pd.DataFrame({k: T[k].loc[d] for k in keys if d in T[k].index})
        if df.notna().sum().max() < 50:
            continue
        acc += df.rank().corr(min_periods=30).reindex(index=keys, columns=keys).fillna(0).to_numpy()
        n += 1
    return pd.DataFrame(acc / max(n, 1), index=keys, columns=keys).round(2)


# ---------------------------------------------------------------- Teil B3: eigenes Score-Depot

def score_depot(prep: research.Prepared, S: pd.DataFrame, fm: fees.FeeModel, position_eur: float,
                bench: pd.DataFrame | None, start: str, members: dict[str, pd.Series] | None = None,
                top_in: float = 0.90, keep: float = 0.80, market: str = "us") -> list[TradeResult]:
    """Am Monatsende kaufen, was im obersten Zehntel des Scores steht; verkaufen am Monatsende, wenn es unter das
    oberste Fünftel fällt. Kauf und Verkauf zur Eröffnung des nächsten Handelstags."""
    s = config_settings()
    min_px, min_turn = float(s.get("min_price", 2.0)), float(s.get("min_avg_turnover_eur", 0))
    idx = S.index
    me = month_ends(idx)
    me = me[me >= pd.Timestamp(start) - pd.Timedelta(days=31)]
    opens = pd.DataFrame({tk: prep.data[tk]["Open"] for tk in S.columns}).reindex(idx)
    close = pd.DataFrame({tk: prep.data[tk]["Close"] for tk in S.columns}).reindex(idx)
    turn = pd.DataFrame({tk: prep.feats[tk]["turnover20"] for tk in S.columns if tk in prep.feats}).reindex(
        index=idx, columns=S.columns)
    bclose = bench["Close"] if bench is not None and not bench.empty else None
    pos = {d: i for i, d in enumerate(idx)}
    held: dict[str, tuple[int, float]] = {}
    out: list[TradeResult] = []

    def close_trade(tk, i_sig, e_px, j, reason):
        if j >= len(idx):
            j = len(idx) - 1
        x_px = float(opens[tk].iat[j]) if np.isfinite(opens[tk].iat[j]) else float(close[tk].iat[j])
        if not (np.isfinite(x_px) and e_px > 0):
            return
        gross = x_px / e_px - 1
        e_day, x_day = idx[i_sig + 1], idx[j]
        tv = turn[tk].iat[i_sig] if np.isfinite(turn[tk].iat[i_sig]) else 0.0
        sp = fees.spread_pct(tv * markets_mod.approx_eur(markets_mod.currency_of(tk)), market)
        c = (fm.order_fee(position_eur) + fm.order_fee(position_eur * (1 + gross))) / position_eur * 100 + sp
        b = 0.0
        if bclose is not None:
            b0, b1 = bclose.asof(e_day), bclose.asof(x_day)
            if np.isfinite(b0) and np.isfinite(b1) and b0 > 0:
                b = (b1 / b0 - 1) * 100
        sc = float(rank.get(tk, np.nan)) * 100 if tk in rank.index else float("nan")
        out.append(TradeResult(tk, "analyst", "long", "mittel", idx[i_sig], j - i_sig - 1, gross * 100,
                               gross * 100 - c, reason, c, b, scores.get(tk, sc), market, sp, e_day, x_day, e_px,
                               "mittel"))

    scores: dict[str, float] = {}
    rank = pd.Series(dtype=float)
    for d in me:
        i = pos[d]
        if i + 1 >= len(idx):
            break
        row = S.loc[d]
        ok = row.notna() & (close.loc[d] >= min_px) & (turn.loc[d].fillna(0) * markets_mod.approx_eur("USD") >= min_turn)
        if members:
            ok &= pd.Series({tk: bool(members[tk].asof(d)) if tk in members and len(members[tk]) else False
                             for tk in row.index})
        rank = row[ok].rank(pct=True)
        for tk in list(held):
            r = rank.get(tk, np.nan)
            if not (np.isfinite(r) and r >= keep):
                i_sig, e_px = held.pop(tk)
                close_trade(tk, i_sig, e_px, i + 1, "Score gefallen")
        if d < pd.Timestamp(start):
            continue
        for tk, r in rank[rank >= top_in].items():
            if tk in held:
                continue
            e_px = float(opens[tk].iat[i + 1])
            if np.isfinite(e_px) and e_px > 0:
                held[tk] = (i, e_px)
                scores[tk] = float(r) * 100
    for tk, (i_sig, e_px) in held.items():
        close_trade(tk, i_sig, e_px, len(idx) - 1, "Ende")
    # Score je Trade = Rang am Einstiegstag (für die Auswahl bei knappen Plätzen)
    return out


def config_settings():
    from . import config
    return config.settings()


def alpha_t(res: list[TradeResult], a: str | None = None, b: str | None = None) -> dict:
    """Alpha je Trade gegen den eigenen Markt, t über Einstiegsmonate (Trades im selben Monat sind abhängig)."""
    sel = [r for r in res if (a is None or pd.Timestamp(r.entry_date) >= pd.Timestamp(a))
           and (b is None or pd.Timestamp(r.entry_date) < pd.Timestamp(b))]
    if not sel:
        return {"trades": 0}
    df = pd.DataFrame({"m": [pd.Timestamp(r.entry_date).to_period("M") for r in sel],
                       "a": [r.net_pct - r.bench_pct for r in sel]})
    m = df.groupby("m")["a"].mean()
    t = m.mean() / (m.std(ddof=1) / math.sqrt(len(m))) if len(m) > 2 and m.std() > 0 else float("nan")
    return {"trades": len(sel), "alpha": round(float(df["a"].mean()), 2), "t": round(float(t), 1),
            "median_alpha": round(float(df["a"].median()), 2)}


# ---------------------------------------------------------------- Ablauf

def run_all(conn, fm, position_eur=530.0, first_test_year=2012, split_year=2019, slots=3, capital=1600.0,
            runs=200, point_in_time=False, max_n=None, depot_runs=True, log=print) -> dict:
    dfs, mk, sc, bench, shares = research.load(conn, ["us"], max_n)
    members = None
    if point_in_time:
        from . import survivorship
        members, _, note = survivorship.prepare(conn, dfs, mk, sc)
        log(note)
    return evaluate(conn, fm, dfs, mk, sc, bench, shares, members, "us", position_eur, first_test_year, split_year,
                    slots, capital, runs, depot_runs, log, label="Runde 15")


def evaluate(conn, fm, dfs, mk, sc, bench, shares, members, bench_key="us", position_eur=530.0,
             first_test_year=2012, split_year=2019, slots=3, capital=1600.0, runs=200, depot_runs=True, log=print,
             label="Runde 15", end_year=2026) -> dict:
    """Teil A und B für ein fertig geladenes Universum (Runde 17 nutzt das für S&P 400 und 600)."""
    facts = edgar.load_facts(conn)
    if facts.empty:
        raise SystemExit("Keine SEC-Daten: zuerst `python -m find_stocks.edgar laden` (oder `import --csv`).")
    facts = facts[facts["ticker"].isin(dfs.keys())]
    have_extra = set(facts["item"].unique()) & set(edgar.EXTRA)
    log(f"{label} über {len(dfs)} US-Aktien, {facts['ticker'].nunique()} mit SEC-Zahlen, "
        f"Zusatzposten: {sorted(have_extra) or 'keine (Bewertung/Rückfluss fehlen)'}")
    prep = research.prepare(dfs, mk, sc, bench, shares)
    T, cov = build_themes(prep, facts, sc, mk, shares, log)
    log(f"Abdeckung am Jahresanfang (%): {cov}")
    close = pd.DataFrame({tk: prep.data[tk]["Close"] for tk in prep.panel.comp_rank.columns}).reindex(
        prep.panel.comp_rank.index)
    lab = factor_lab(T, close, first_test_year, split_year, members)
    corr = theme_correlation(T, close)
    out = {"labor": lab, "korrelation": corr, "abdeckung": cov, "themes": T}
    if not depot_runs:
        return out
    prep.extra_z["analyst"] = factors.zscore(T["S"], sc, mk)
    results = {}
    for v in variants():
        log(f"  rechne {v.name}: {v.note}")
        results[v.name] = research.run_variant(prep, v, fm, position_eur, members=members)
    log("  rechne B3_score_depot: eigenes Score-Depot")
    results["B3_score_depot"] = score_depot(prep, T["S"], fm, position_eur, bench.get(bench_key),
                                            f"{first_test_year}-01-01", members, market=bench_key)
    start = pd.Timestamp(f"{first_test_year}-01-01")
    trade_table = runde4.per_trade(results, start)
    sp = f"{split_year}-01-01"
    trade_table["alpha_t"] = [alpha_t(results[v], f"{first_test_year}-01-01").get("t") for v in trade_table["variante"]]
    trade_table["alpha 1. H"] = [alpha_t(results[v], f"{first_test_year}-01-01", sp).get("alpha")
                                 for v in trade_table["variante"]]
    trade_table["alpha 2. H"] = [alpha_t(results[v], sp).get("alpha") for v in trade_table["variante"]]
    trade_table["median_alpha"] = [alpha_t(results[v], f"{first_test_year}-01-01").get("median_alpha")
                                   for v in trade_table["variante"]]
    halves = {}
    for a, b in ((f"{first_test_year}-01-01", sp), (sp, None)):
        sub = {k: [r for r in v if pd.Timestamp(r.entry_date) >= pd.Timestamp(a)
                   and (b is None or pd.Timestamp(r.entry_date) < pd.Timestamp(b))] for k, v in results.items()}
        halves[f"{a[:4]}–{int(b[:4]) - 1 if b else end_year}"] = runde4.per_trade(sub, pd.Timestamp(a))
    periods = [(f"{first_test_year}-01-01", None), (f"{first_test_year}-01-01", sp), (sp, None)]
    dep = runde4.depot(conn, dfs, results, fm, periods, slots, capital, runs, log)
    full = f"{first_test_year}–{end_year}"
    hl = [x for x in dep["zeitraum"].unique() if x != full]
    urteil = runde4.judge(dep, full, hl).merge(trade_table[["variante", "t_diff", "alpha_t"]], on="variante",
                                               how="left")
    urteil["je Trade t > 2"] = [(r["alpha_t"] or 0) > 2 if r["variante"] == "B3_score_depot" else (r["t_diff"] or 0) > 2
                                for _, r in urteil.iterrows()]
    # B3 hat andere Trades als die Basis: Punkt "über der Basis" zählt dort nicht, nur über dem ETF
    for i, r in urteil.iterrows():
        if r["variante"] == "B3_score_depot":
            d = dep[(dep["variante"] == "B3_score_depot") & (dep["zeitraum"] == full)].iloc[0]
            urteil.at[i, "über ETF und Basis"] = bool(d["median"] > d["etf"])
    urteil["bestanden"] = (urteil["über ETF und Basis"] & urteil["≥ 60 % der Läufe"] & urteil["beide Hälften"]
                           & urteil["je Trade t > 2"])
    out.update({"trades": trade_table, "haelften": halves, "depot": dep, "urteil": urteil, "results": results})
    return out


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde15")
    ap.add_argument("--db")
    ap.add_argument("--broker", default="tr")
    ap.add_argument("--tarif", default="bestpreis")
    ap.add_argument("--positionsgroesse", type=float, default=530.0)
    ap.add_argument("--plaetze", type=int, default=3)
    ap.add_argument("--kapital", type=float, default=1600.0)
    ap.add_argument("--testjahre-ab", type=int, default=2012)
    ap.add_argument("--teilung", type=int, default=2019)
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--zeitpunktgenau", action="store_true")
    ap.add_argument("--nur-labor", action="store_true", help="nur Teil A (Faktor-Labor)")
    ap.add_argument("--max-aktien", type=int)
    ap.add_argument("--csv", help="Ordner für CSV-Ausgaben")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model(a.broker, a.tarif)
    out = run_all(conn, fm, a.positionsgroesse, a.testjahre_ab, a.teilung, a.plaetze, a.kapital, a.laeufe,
                  a.zeitpunktgenau, a.max_aktien, depot_runs=not a.nur_labor)
    with pd.option_context("display.width", 250, "display.max_columns", 40, "display.max_rows", 200):
        print("\nTeil A, Faktor-Labor (IC = Rang-Korrelation mit der Rendite des Folgemonats):")
        print(out["labor"].to_string(index=False))
        print("\nMittlere Korrelation der Themen:")
        print(out["korrelation"].to_string())
        if "trades" in out:
            print("\nJe Trade ab Testbeginn:")
            print(out["trades"].to_string(index=False))
            for k, v in out["haelften"].items():
                print(f"\nJe Trade {k}:")
                print(v.to_string(index=False))
            print("\nDepot nach Kosten und Steuern, % pro Jahr:")
            print(out["depot"].to_string(index=False))
            print("\nUrteil (Vorab-Kriterium):")
            print(out["urteil"].to_string(index=False))
    if a.csv:
        p = Path(a.csv)
        p.mkdir(parents=True, exist_ok=True)
        for k in ("labor", "trades", "depot", "urteil"):
            if k in out:
                out[k].to_csv(p / f"runde15-{k}.csv", index=False)
        out["korrelation"].to_csv(p / "runde15-korrelation.csv")


if __name__ == "__main__":
    main()
