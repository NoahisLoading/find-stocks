"""Runde 11: Bullen-/Bärenfilter je Sektor und Land, Makrodaten als Risiko-Ampel (Vorab-Karte in docs/experimente.md).

Teil A (makro):  Makro-Regeln auf den S&P 500 seit 1990, Risiko aus = Bargeld, monatliche Entscheidung.
Teil B (aktien): Kaufsperre der Standardregel nach Sektor-, Markt- und Makro-Regime, Depot nach Kosten und Steuern.
Teil C (aktien): Short-Signale (momentum_down) nur bei Bärenregime von Markt und/oder Sektor.

Die Makroreihen kommen von FRED (fredgraph.csv, ohne Schlüssel) und werden als CSV zwischengespeichert, damit ein
Lauf nachrechenbar bleibt.
"""
from __future__ import annotations

import io
import math
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

from . import fees, research, runde4, runde7
from .backtest import TradeResult, simulate
from .research import Variant

FRED = ["T10Y3M", "BAA10Y", "SAHMREALTIME", "UNRATE", "CPIAUCSL", "TB3MS"]
LAG_LABOR_DAYS = 10     # Arbeitsmarktzahlen eines Monats ab dem 10. Tag des Folgemonats
LAG_CPI_DAYS = 20       # Inflation ab dem 20. Tag des Folgemonats
TAX_GAIN = 0.26375 * 0.7  # Abgeltungsteuer mit Soli auf Aktienfonds nach 30 % Teilfreistellung
TAX_INTEREST = 0.26375
SWITCH_COST = 0.002

RULES_A = ["T0_trend", "M1_zinskurve", "M2_kredit", "M3_arbeitsmarkt", "M4_inflation", "M5_wachstum_trend",
           "M6_ampel"]


# ---------------- Daten ----------------

def fred(series: str, cache: Path) -> pd.Series:
    cache.mkdir(parents=True, exist_ok=True)
    f = cache / f"{series}.csv"
    if not f.exists():
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
        with urllib.request.urlopen(url, timeout=60) as r:
            f.write_bytes(r.read())
    df = pd.read_csv(f)
    s = pd.to_numeric(df.iloc[:, 1], errors="coerce")
    s.index = pd.to_datetime(df.iloc[:, 0])
    return s.dropna()


def yahoo(ticker: str, cache: Path) -> pd.Series:
    cache.mkdir(parents=True, exist_ok=True)
    f = cache / f"{ticker.replace('^', '_')}.csv"
    if not f.exists():
        import yfinance as yf
        d = yf.download(ticker, start="1985-01-01", auto_adjust=False, progress=False)
        c = d["Close"]
        c = c.iloc[:, 0] if isinstance(c, pd.DataFrame) else c
        c.rename("close").to_csv(f)
    s = pd.read_csv(f, index_col=0, parse_dates=True).iloc[:, 0]
    return s.dropna()


def unrate_realtime_flag(cache: Path, start: int = 1989, log=print) -> pd.Series:
    """Arbeitslosenquote über ihrem 12-Monats-Schnitt, so wie es am 10. jedes Monats bekannt war (ALFRED-Stand).
    Index = Datum, ab dem der Wert bekannt war."""
    f = cache / "UNRATE_echtzeit.csv"
    have = pd.read_csv(f, index_col=0, parse_dates=True).iloc[:, 0] if f.exists() else pd.Series(dtype=float)
    today = pd.Timestamp.today()
    dates = [d for d in pd.date_range(f"{start}-01-01", today, freq="MS") + pd.Timedelta(days=9)
             if d <= today and d not in have.index]
    rows = {}
    for d in dates:
        url = f"https://alfred.stlouisfed.org/graph/alfredgraph.csv?id=UNRATE&vintage_date={d.date()}"
        with urllib.request.urlopen(url, timeout=60) as r:
            df = pd.read_csv(io.BytesIO(r.read()))
        u = pd.to_numeric(df.iloc[:, 1], errors="coerce").dropna()
        rows[d] = float(u.iloc[-1] > u.iloc[-12:].mean())
    if rows:
        have = pd.concat([have, pd.Series(rows)]).sort_index()
        have.rename("flag").to_csv(f)
        log(f"  ALFRED: {len(rows)} Monatsstände geladen")
    return have


def _monthly_available(s: pd.Series, lag_days: int) -> pd.Series:
    """Monatswert (datiert auf den Monatsersten) ab dem lag_days-ten Tag des Folgemonats bekannt."""
    avail = (s.index + pd.offsets.MonthBegin(1)) + pd.Timedelta(days=lag_days - 1)
    return pd.Series(s.to_numpy(), index=avail)


def risk_flags(days: pd.DatetimeIndex, cache: Path, realtime: bool = False) -> pd.DataFrame:
    """Je Handelstag: True = „Risiko aus“ nach jeder Regel, nur mit Daten, die am Morgen dieses Tages bekannt waren."""
    spx = yahoo("^GSPC", cache)
    curve = fred("T10Y3M", cache)
    baa = fred("BAA10Y", cache)
    sahm = fred("SAHMREALTIME", cache)
    unrate = fred("UNRATE", cache)
    cpi = fred("CPIAUCSL", cache)

    def daily_prev(s: pd.Series) -> pd.Series:   # Wert des Vortags
        return s.reindex(s.index.union(days)).ffill().shift(1).reindex(days)

    trend = (spx < spx.rolling(200).mean()).where(spx.rolling(200).mean().notna())
    t0 = daily_prev(trend.astype(float)) > 0.5
    m1 = daily_prev(curve) < 0
    baa_ma = baa.rolling(252, min_periods=200).mean()
    m2 = daily_prev((baa > baa_ma + 0.5).astype(float).where(baa_ma.notna())) > 0.5
    m3 = _monthly_available(sahm >= 0.5, LAG_LABOR_DAYS).astype(float)
    m3 = m3.reindex(m3.index.union(days)).ffill().reindex(days) > 0.5
    u_hi = (unrate > unrate.rolling(12).mean()).astype(float)
    u_hi = unrate_realtime_flag(cache) if realtime else _monthly_available(u_hi, LAG_LABOR_DAYS)
    u_hi = u_hi.reindex(u_hi.index.union(days)).ffill().reindex(days) > 0.5
    yoy = cpi / cpi.shift(12) - 1
    m4 = ((yoy >= 0.04) & (yoy > yoy.shift(6))).astype(float)
    m4 = _monthly_available(m4, LAG_CPI_DAYS)
    m4 = m4.reindex(m4.index.union(days)).ffill().reindex(days) > 0.5
    m5 = u_hi & t0
    m6 = (m1.astype(int) + m2.astype(int) + m3.astype(int) + t0.astype(int)) >= 2
    return pd.DataFrame({"T0_trend": t0, "M1_zinskurve": m1, "M2_kredit": m2, "M3_arbeitsmarkt": m3,
                         "M4_inflation": m4, "M5_wachstum_trend": m5, "M6_ampel": m6}, index=days).fillna(False)


# ---------------- Teil A ----------------

def _rate_available(rate_pa: pd.Series) -> pd.Series:
    """Monatszinsen (FRED: Monatsmittel, datiert auf den 1. des Monats) stehen erst nach Monatsende fest; sie gelten
    daher ab dem Folgemonat (vorher ab dem 1. des eigenen Monats, eine kleine Vorausschau). Tägliche Reihen bleiben."""
    r = rate_pa.dropna()
    if len(r) >= 2 and pd.Series(r.index).diff().dt.days.median() >= 25:
        r = r.copy()
        r.index = r.index + pd.offsets.MonthBegin(1)
    return r


def switch_sim(px: pd.Series, risk_off: pd.Series, rate_pa: pd.Series, decision_k: int, a: pd.Timestamp,
               b: pd.Timestamp) -> dict:
    """Ganz im Index oder ganz in Bargeld. Entscheidung am decision_k-ten Handelstag jedes Monats, Wechsel zum
    Schlusskurs des nächsten Handelstags. Steuer auf realisierte Gewinne bei jedem Verkauf (Verlusttopf),
    Zinsen sofort versteuert, am Ende wird alles verkauft und versteuert."""
    p = px[(px.index >= a) & (px.index <= b)]
    days = p.index
    ro = risk_off.reindex(days).fillna(False).to_numpy()
    ra = _rate_available(rate_pa)
    rate = ra.reindex(ra.index.union(days)).ffill().reindex(days).fillna(0).to_numpy() / 100
    month = days.to_period("M")
    pos_in_month = pd.Series(1, index=days).groupby(month).cumsum().to_numpy()
    decide = pos_in_month == decision_k
    v = p.to_numpy()
    invested = not ro[0]
    cash = 0.0 if invested else 1.0
    units = (1.0 * (1 - SWITCH_COST)) / v[0] if invested else 0.0
    basis = 1.0 if invested else 0.0
    pot = 0.0
    switches = 0
    pending = None
    values = np.empty(len(v))
    for i in range(len(v)):
        if i > 0 and not invested:
            dt = (days[i] - days[i - 1]).days
            cash *= 1 + rate[i - 1] * dt / 365 * (1 - TAX_INTEREST)
        if pending is not None and i == pending[0]:
            target = pending[1]
            if target and not invested:
                units = cash * (1 - SWITCH_COST) / v[i]
                basis, cash, invested = cash, 0.0, True
                switches += 1
            elif not target and invested:
                proceeds = units * v[i] * (1 - SWITCH_COST)
                gain = proceeds - basis
                if gain < 0:
                    pot += -gain
                    tax = 0.0
                else:
                    use = min(pot, gain)
                    pot -= use
                    tax = (gain - use) * TAX_GAIN
                cash, units, basis, invested = proceeds - tax, 0.0, 0.0, False
                switches += 1
            pending = None
        values[i] = cash + units * v[i]
        if decide[i] and i + 1 < len(v):
            want_in = not ro[i]
            if want_in != invested:
                pending = (i + 1, want_in)
    final = values[-1]
    if invested:
        proceeds = units * v[-1] * (1 - SWITCH_COST)
        gain = proceeds - basis
        use = min(pot, max(gain, 0))
        final = proceeds - max(gain - use, 0) * TAX_GAIN
    years = (days[-1] - days[0]).days / 365.25
    dd = values / np.maximum.accumulate(values) - 1
    mv = pd.Series(values, index=days).groupby(month).last()
    mr = mv.pct_change().dropna()
    sharpe = float(mr.mean() / mr.std(ddof=1) * np.sqrt(12)) if len(mr) > 12 and mr.std(ddof=1) > 0 else float("nan")
    return {"cagr": (final ** (1 / years) - 1) * 100, "dd": dd.min() * 100, "sharpe": sharpe,
            "aus_pct": float(np.mean(ro)) * 100, "wechsel_pa": switches / years}


def run_makro(cache: Path, log=print, realtime: bool = False) -> dict:
    tr = yahoo("^SP500TR", cache)
    tb = fred("TB3MS", cache)
    flags = risk_flags(tr.index, cache, realtime)
    end = tr.index[-1]
    periods = {"1990–2026": ("1990-01-01", end), "1990–2007": ("1990-01-01", "2007-12-31"),
               "2008–2026": ("2008-01-01", end)}
    rows = []
    never = pd.Series(False, index=tr.index)
    for name in ["kaufen_halten"] + RULES_A:
        ro = never if name == "kaufen_halten" else flags[name]
        for pl, (a, b) in periods.items():
            res = [switch_sim(tr, ro, tb, k, pd.Timestamp(a), pd.Timestamp(b)) for k in range(1, 21)]
            df = pd.DataFrame(res)
            rows.append({"regel": name, "zeitraum": pl, "rendite": round(df["cagr"].median(), 2),
                         "rendite_p10": round(df["cagr"].quantile(0.1), 2),
                         "rendite_p90": round(df["cagr"].quantile(0.9), 2),
                         "rueckgang": round(df["dd"].median(), 1), "risiko_aus_pct": round(df["aus_pct"].median(), 0),
                         "wechsel_pa": round(df["wechsel_pa"].median(), 2)})
        log(f"  {name} fertig")
    tab = pd.DataFrame(rows)
    return {"tabelle": tab, "urteil": judge_a(tab), "flags": flags}


def judge_a(tab: pd.DataFrame) -> pd.DataFrame:
    t = tab.set_index(["regel", "zeitraum"])
    bh = "kaufen_halten"
    out = []
    for r in RULES_A:
        k1 = t.loc[(r, "1990–2026"), "rueckgang"] >= t.loc[(bh, "1990–2026"), "rueckgang"] + 10
        k2 = t.loc[(r, "1990–2026"), "rendite"] >= t.loc[(bh, "1990–2026"), "rendite"] - 1.0
        k3 = all(t.loc[(r, h), "rueckgang"] > t.loc[(bh, h), "rueckgang"]
                 and t.loc[(r, h), "rendite"] >= t.loc[(bh, h), "rendite"] - 2.0 for h in ("1990–2007", "2008–2026"))
        out.append({"regel": r, "rückgang ≥ 10 P. kleiner": bool(k1), "rendite ≥ K&H − 1": bool(k2),
                    "beide Hälften": bool(k3), "bestanden": bool(k1 and k2 and k3)})
    return pd.DataFrame(out)


# ---------------- Teil B und C ----------------

def sector_flags(prep: research.Prepared, sectors: dict[str, str], min_n: int = 5) -> dict[str, pd.Series]:
    """Je Aktie: Sektorindex ihres Markts (gleichgewichtet aus den Aktien des Markts) über seiner MA200.
    True/False, NaN wenn zu wenige Aktien oder zu kurze Historie."""
    close = pd.DataFrame({tk: f["close"] for tk, f in prep.feats.items()})
    ret = close.pct_change(fill_method=None).clip(-0.5, 0.5)
    out = {}
    groups: dict[tuple[str, str], list[str]] = {}
    for tk in close.columns:
        groups.setdefault((prep.markets.get(tk, "us"), sectors.get(tk) or "?"), []).append(tk)
    for (_, sec), tks in groups.items():
        r = ret[tks]
        n = r.notna().sum(axis=1)
        lvl = (1 + r.mean(axis=1).where(n >= min_n).fillna(0)).cumprod()
        ma = lvl.rolling(200).mean()
        valid = (n.rolling(200).min() >= min_n) & ma.notna() & (sec != "?")
        fl = (lvl > ma).astype(float).where(valid)
        for tk in tks:
            out[tk] = fl
    return out


def _as_bool(s: pd.Series | None, idx: pd.DatetimeIndex, default: bool = True) -> pd.Series:
    if s is None:
        return pd.Series(default, index=idx)
    return (s.reindex(idx).astype(float).fillna(1.0 if default else 0.0) > 0.5)


def cut_on_flag(res: list[TradeResult], flags: dict[str, pd.Series], closes: dict[str, pd.Series]) -> list[TradeResult]:
    """B5: offene Position am Schluss des Handelstags nach dem ersten Tag mit Sektor unter MA200 verkaufen."""
    import copy
    out = []
    for r in res:
        fl, c = flags.get(r.ticker), closes.get(r.ticker)
        if fl is None or c is None or r.entry_day is None or r.exit_day is None:
            out.append(r)
            continue
        e, x = pd.Timestamp(r.entry_day), pd.Timestamp(r.exit_day)
        win = fl[(fl.index >= e) & (fl.index < x)]
        bad = win[win == 0.0]
        if bad.empty:
            out.append(r)
            continue
        after = c.index[c.index > bad.index[0]]
        if len(after) == 0 or after[0] >= x:
            out.append(r)
            continue
        d = after[0]
        nr = copy.copy(r)
        nr.exit_day = d
        nr.gross_pct = (float(c.loc[d]) / r.entry_px - 1) * 100
        nr.net_pct = nr.gross_pct - r.cost_pct
        nr.days = int(c.index.get_loc(d) - c.index.get_loc(c.index[c.index >= e][0]))
        nr.reason = "sektor_unter_ma200"
        out.append(nr)
    return out


def short_trades(prep: research.Prepared, allow: dict[str, pd.Series], fm: fees.FeeModel,
                 position_eur: float, max_rank: float = 0.10) -> list[TradeResult]:
    """momentum_down short im Mittel-Horizont: Composite-Rang ≤ 10 %, Kurs unter MA200, dazu allow[tk] am Signaltag."""
    from . import markets as markets_mod
    from . import config
    max_gap = float(config.settings().get("entry", {}).get("max_gap_atr", 0.5))
    comp_all = prep.panel.comp_rank
    out = []
    for tk, f in prep.feats.items():
        if tk not in comp_all.columns:
            continue
        df = prep.data[tk]
        mkt = prep.markets.get(tk, "us")
        idx = f.index
        comp = comp_all[tk].reindex(idx).to_numpy()
        ok = allow[tk].reindex(idx).fillna(False).to_numpy(dtype=bool) if tk in allow else np.zeros(len(idx), bool)
        close, ma200 = f["close"].to_numpy(), f["ma200"].to_numpy()
        ok_cols = f[["ma50", "atr14"]].notna().all(axis=1).to_numpy()
        turn = f["turnover20"].to_numpy() * markets_mod.approx_eur(markets_mod.currency_of(tk))
        mf = prep.market.get(mkt)
        bclose = mf["close"] if mf is not None else None
        busy, n = -1, len(f)
        for i in range(260, n - 1):
            if busy >= i or not ok[i] or not ok_cols[i] or not np.isfinite(comp[i]):
                continue
            if close[i] < 2.0 or not (turn[i] >= 0):
                continue
            if not (comp[i] <= max_rank and np.isfinite(ma200[i]) and close[i] < ma200[i]):
                continue
            sim = simulate(df, f, i, "short", "mittel", rank=comp, max_gap_atr=max_gap)
            if sim is None:
                continue
            days, gross, reason, partial = sim
            busy = i + days + 1
            from .backtest import cost_pct
            c = cost_pct(fm, position_eur, turn[i], mkt, "short", days, partial)
            bench = 0.0
            if bclose is not None:
                b0, b1 = bclose.asof(idx[i + 1]), bclose.asof(idx[min(n - 1, i + 1 + days)])
                if np.isfinite(b0) and np.isfinite(b1) and b0 > 0:
                    bench = -(b1 / b0 - 1) * 100
            out.append(TradeResult(tk, "momentum_down", "short", "mittel", idx[i], days, gross * 100,
                                   gross * 100 - c, reason, c, bench, float(1 - comp[i]) * 100, mkt, float("nan"),
                                   idx[i + 1], idx[min(n - 1, i + 1 + days)], float(df["Open"].iat[i + 1]), "mittel"))
    return out


VARIANTS_B = ["basis", "B1_sektor_bulle", "B2_land_bulle", "B3_makro", "B4_sektor_und_land", "B5_sektor_ausstieg"]
VARIANTS_C = ["C0_markt_baer", "C1_sektor_baer", "C2_markt_und_sektor"]


def run_aktien(conn, fm: fees.FeeModel, macro_off: pd.Series, keys: list[str], position_eur: float = 530.0,
               runs: int = 200, only: list[str] | None = None, log=print) -> dict:
    """macro_off: Tagesreihe True = Makro „Risiko aus“ (für B3)."""
    from . import data
    periods = [("2012-01-01", None), ("2012-01-01", "2019-01-01"), ("2019-01-01", None)]
    want_b = [v for v in VARIANTS_B if not only or v in only or v == "basis"]
    want_c = [v for v in VARIANTS_C if not only or v in only]
    res_b: dict[str, dict[str, list[TradeResult]]] = {v: {} for v in want_b}
    res_c: dict[str, dict[str, list[TradeResult]]] = {v: {} for v in want_c}
    closes_all: dict[str, pd.Series] = {}
    sperre = []
    for k in keys:
        dfs, mk, sc, bench, shares = research.load(conn, [k], scan_only=False)
        log(f"{k}: {len(dfs)} Aktien")
        if len(dfs) < 20:
            continue
        closes_all.update({tk: df["Close"] for tk, df in dfs.items()})
        prep = research.prepare(dfs, mk, sc, bench, shares)
        sflag = sector_flags(prep, sc)
        mf = prep.market.get(k)
        base = Variant("basis", "-", "Standardregel")
        for v in want_b:
            if v == "B5_sektor_ausstieg":
                continue
            mem = {}
            for tk, f in prep.feats.items():
                idx = f.index
                s_ok = _as_bool(sflag.get(tk), idx)
                m_ok = _as_bool(mf["ma200"] if mf is not None else None, idx)
                mac_ok = ~_as_bool(macro_off, idx, default=False)
                mem[tk] = {"basis": pd.Series(True, index=idx), "B1_sektor_bulle": s_ok, "B2_land_bulle": m_ok,
                           "B3_makro": mac_ok, "B4_sektor_und_land": s_ok & m_ok}[v]
            res_b[v][k] = research.run_variant(prep, base, fm, position_eur, members=mem)
        if "B5_sektor_ausstieg" in want_b:
            b1 = res_b.get("B1_sektor_bulle", {}).get(k)
            if b1 is None:
                mem = {tk: _as_bool(sflag.get(tk), f.index) for tk, f in prep.feats.items()}
                b1 = research.run_variant(prep, base, fm, position_eur, members=mem)
            res_b["B5_sektor_ausstieg"][k] = cut_on_flag(b1, sflag, {tk: df["Close"] for tk, df in dfs.items()})
        # Teil C
        for v in want_c:
            allow = {}
            for tk, f in prep.feats.items():
                idx = f.index
                m_bear = ~_as_bool(mf["ma200"] if mf is not None else None, idx)
                s_bear = ~_as_bool(sflag.get(tk), idx)
                allow[tk] = {"C0_markt_baer": m_bear, "C1_sektor_baer": s_bear,
                             "C2_markt_und_sektor": m_bear & s_bear}[v]
            res_c[v][k] = short_trades(prep, allow, fm, position_eur)
        # Wie oft sperren die Filter (ab 2012, Anteil Aktien-Tage)?
        st = pd.Timestamp("2012-01-01")
        s_frac = np.nanmean([(1 - sflag[tk][sflag[tk].index >= st]).mean() for tk in sflag if sflag[tk] is not None])
        m_frac = float((~mf["ma200"][mf.index >= st]).mean()) if mf is not None else float("nan")
        sperre.append({"markt": k, "sektor_sperre_pct": round(s_frac * 100, 0), "markt_sperre_pct": round(m_frac * 100, 0)})
        log("  B: " + ", ".join(f"{v} {len(res_b[v][k])}" for v in want_b) +
            " | C: " + ", ".join(f"{v} {len(res_c[v][k])}" for v in want_c))
    fx = data.fx_book(conn)
    dfs_proxy = {tk: pd.DataFrame({"Close": s}) for tk, s in closes_all.items()}
    pt_rows, dep_frames = [], []
    for v in want_b:
        groups = {"alle": [x for r in res_b[v].values() for x in r], "us": res_b[v].get("us", []),
                  "de": res_b[v].get("de", [])}
        for g, res in groups.items():
            for row in runde7.per_trade(g, res, periods):
                pt_rows.append({"variante": v, **row})
        log(f"Depot {v}")
        dep = runde4.depot(conn, dfs_proxy, {g: r for g, r in groups.items() if r}, fm, periods, 3, 1600.0, runs,
                           log, fx=fx).rename(columns={"variante": "gruppe"})
        dep.insert(0, "variante", v)
        dep_frames.append(dep)
    c_rows = []
    for v in want_c:
        allr = [x for r in res_c[v].values() for x in r]
        for a, b in periods:
            sel = runde7._period(allr, a, b)
            net = np.array([r.net_pct for r in sel])
            n = len(net)
            t = net.mean() / (net.std(ddof=1) / math.sqrt(n)) if n > 2 and net.std(ddof=1) > 0 else float("nan")
            alpha = np.array([r.net_pct - r.bench_pct for r in sel])
            c_rows.append({"variante": v, "zeitraum": runde7._label(a, b), "trades": n,
                           "netto_pct": round(float(net.mean()), 2) if n else None, "t": round(float(t), 1),
                           "alpha_pct": round(float(alpha.mean()), 2) if n else None,
                           "trefferquote": round(float((net > 0).mean()) * 100, 0) if n else None,
                           "kosten_pct": round(float(np.mean([r.cost_pct for r in sel])), 2) if n else None,
                           "haltetage": round(float(np.mean([r.days for r in sel])), 0) if n else None})
    out = {"trades": pd.DataFrame(pt_rows), "depot": pd.concat(dep_frames, ignore_index=True) if dep_frames else None,
           "shorts": pd.DataFrame(c_rows), "sperre": pd.DataFrame(sperre),
           "short_netto": {v: [x.net_pct for r in res_c[v].values() for x in r
                               if pd.Timestamp(x.entry_date) >= pd.Timestamp("2012-01-01")] for v in want_c}}
    return out


def judge_b(dep: pd.DataFrame) -> pd.DataFrame:
    d = dep[dep["gruppe"] == "alle"].set_index(["variante", "zeitraum"])
    full, halves = "2012–2026", ["2012–2018", "2019–2026"]
    num = lambda v: float(v) if v is not None and pd.notna(v) else float("-inf")  # noqa: E731
    out = []
    for v in d.index.get_level_values(0).unique():
        if v == "basis":
            continue
        b = lambda col, p: num(d.loc[("basis", p), col])  # noqa: E731
        x = lambda col, p: num(d.loc[(v, p), col])  # noqa: E731
        k1 = x("rueckgang_median", full) >= b("rueckgang_median", full) + 5
        k2 = x("median", full) >= b("median", full) - 1 and x("median", full) >= x("etf", full) - 1
        k3 = all(x("rueckgang_median", h) > b("rueckgang_median", h) and x("median", h) >= b("median", h) - 2
                 for h in halves)
        out.append({"variante": v, "rückgang ≥ 5 P. kleiner": bool(k1), "rendite ok": bool(k2),
                    "beide Hälften": bool(k3), "bestanden": bool(k1 and k2 and k3)})
    return pd.DataFrame(out)


def judge_c(shorts: pd.DataFrame, nets: dict[str, list[float]]) -> pd.DataFrame:
    s = shorts.set_index(["variante", "zeitraum"])
    out = []
    for v in shorts["variante"].unique():
        g = lambda col, p: s.loc[(v, p), col]  # noqa: E731
        ok_abs = (all((g("netto_pct", h) or -1) > 0 for h in ("2012–2018", "2019–2026"))
                  and (g("t", "2012–2026") or 0) >= 2)
        tw = float("nan")
        if v != "C0_markt_baer" and "C0_markt_baer" in nets and nets[v] and nets["C0_markt_baer"]:
            a, b = np.array(nets[v]), np.array(nets["C0_markt_baer"])
            tw = (a.mean() - b.mean()) / math.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
        ok_rel = v == "C0_markt_baer" or (np.isfinite(tw) and tw >= 2)
        out.append({"variante": v, "netto > 0 beide Hälften, t ≥ 2": bool(ok_abs),
                    "welch_t_vs_C0": round(tw, 1) if np.isfinite(tw) else None,
                    "bestanden": bool(ok_abs and ok_rel)})
    return pd.DataFrame(out)


def main(argv: list[str] | None = None) -> None:
    import argparse
    import json

    from . import db, markets
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde11")
    ap.add_argument("teil", choices=["makro", "aktien"])
    ap.add_argument("--db")
    ap.add_argument("--cache", default=str(Path.home() / ".find_stocks" / "makro"))
    ap.add_argument("--aus", default="runde11-ergebnis")
    ap.add_argument("--markt", nargs="+", choices=markets.all_keys())
    ap.add_argument("--nur", nargs="+", help="nur diese Varianten (Teil B/C, für parallele Teilläufe)")
    ap.add_argument("--makro-regel", default="M6_ampel", choices=RULES_A, help="Regel für B3")
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--echtzeit", action="store_true", help="Arbeitslosenquote mit damals bekannten Werten (ALFRED)")
    a = ap.parse_args(argv)
    cache, outdir = Path(a.cache), Path(a.aus)
    outdir.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.max_rows", 300)
    if a.teil == "makro":
        r = run_makro(cache, realtime=a.echtzeit)
        tag = "-echtzeit" if a.echtzeit else ""
        r["tabelle"].to_csv(outdir / f"makro{tag}.csv", index=False)
        r["urteil"].to_csv(outdir / f"makro_urteil{tag}.csv", index=False)
        print(r["tabelle"].to_string(index=False))
        print(r["urteil"].to_string(index=False))
        return
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model("tr", "bestpreis")
    spx = yahoo("^GSPC", cache)
    days = pd.bdate_range("1990-01-01", pd.Timestamp.today().normalize())
    macro_off = risk_flags(days.union(spx.index), cache, a.echtzeit)[a.makro_regel]
    r = run_aktien(conn, fm, macro_off, a.markt or markets.all_keys(), runs=a.laeufe, only=a.nur)
    tag = "-".join(a.nur) if a.nur else "alle"
    r["trades"].to_csv(outdir / f"trades-{tag}.csv", index=False)
    r["shorts"].to_csv(outdir / f"shorts-{tag}.csv", index=False)
    r["sperre"].to_csv(outdir / f"sperre-{tag}.csv", index=False)
    (outdir / f"short_netto-{tag}.json").write_text(json.dumps(r["short_netto"]))
    if r["depot"] is not None:
        r["depot"].to_csv(outdir / f"depot-{tag}.csv", index=False)
        print(r["depot"].to_string(index=False))
    print(r["trades"].to_string(index=False))
    print(r["shorts"].to_string(index=False))
    print(r["sperre"].to_string(index=False))


if __name__ == "__main__":
    main()
