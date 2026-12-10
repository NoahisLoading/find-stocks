"""Runde 24: Oliver Kells Regeln und die „Bad stocks“-Warnzeichen (Vorab-Karte in docs/experimente.md).

Teil A, Kell: eigene Regel neben der Standardregel. Einstieg Base'n'Break oder Wedge Pop über der 10- und 20-Tage-EMA
mit starkem Volumen, Stop unter dem Tief des Signaltags, Verkauf bei Schluss unter beiden EMAs, in der vollen
Variante zusätzlich halber Verkauf bei Überdehnung (Exhaustion Extension). Je Markt (us, de, ca) gegen den eigenen
Index und im Depot nach Kosten und Steuern gegen den Welt-ETF, dazu USA zeitpunktgenau (S&P 500 mit
ausgeschiedenen Firmen) und eine Depot-Variante mit Kells Positionsgröße (1 % Risiko je Trade).

Teil B, Warnzeichen: sechs Kennzahlen aus der Infografik „How to spot bad stocks“, zeitpunktgenau aus SEC EDGAR
(nur USA): Bruttomarge < 10 %, Umsatzwachstum < 2 %, Nettogewinn > operativer Cashflow, EBITDA-Marge < 3 %,
Nettomarge < 1 %, Zinsdeckung < 1,5. Frage: Verbessert es die Standardsignale, Firmen mit Warnzeichen auszuschließen?
Dazu ein Labor: laufen Aktien mit Warnzeichen im Folgemonat wirklich schlechter?

    python -m find_stocks.runde24 kell --db KOPIE.db --aus runde24
    python -m find_stocks.runde24 kell --db KOPIE.db --aus runde24 --zeitpunktgenau
    python -m find_stocks.runde24 warn --db KOPIE.db --aus runde24 [--zeitpunktgenau]
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, data, edgar, factors, fees, markets, research, runde4, runde7
from .backtest import TradeResult
from .indicators import features
from .research import Variant

SETUP = "kell"
MARKETS = ["us", "de", "ca"]

# ---------------------------------------------------------------- Teil A: Regeln (vorab festgelegt)

BASE_DAYS = 15          # Base'n'Break: Basis = die 15 Handelstage vor dem Signal
BASE_MAX_RANGE = 0.15   # höchstes Hoch / tiefstes Tief der Basis höchstens +15 %
WEDGE_DAYS = 10         # Wedge Pop: Keil = die 10 Handelstage vor dem Signal
WEDGE_MAX_ATR = 4.0     # Spanne des Keils höchstens 4 × ATR14
VOL_MULT = 1.5          # Volumen am Signaltag mindestens 1,5 × Ø der 50 Tage davor
EXHAUST_ATR = 3.0       # Überdehnung: Schluss mindestens 3 × ATR14 über der 10-Tage-EMA
RISK_PCT = 1.0          # Kells Positionsgröße: 1 % des Depots Risiko bis zum Stop
RISK_SLOTS = 6          # dabei höchstens 6 Positionen, keine größer als ein Drittel des Depots

RULES = {
    "K1_base_break": {"base": True, "wedge": False, "exhaust": False},
    "K2_wedge_pop": {"base": False, "wedge": True, "exhaust": False},
    "K3_kell_voll": {"base": True, "wedge": True, "exhaust": True},
}


def kell_frame(df: pd.DataFrame, f: pd.DataFrame) -> pd.DataFrame:
    """EMAs, Volumen-Schnitt und die beiden Einstiegsmuster je Tag (nur Daten bis einschließlich des Tages)."""
    close, high, low = df["Close"], df["High"], df["Low"]
    vol = df["Volume"].astype(float)
    ema10 = close.ewm(span=10, adjust=False).mean()
    ema20 = close.ewm(span=20, adjust=False).mean()
    avgvol = vol.rolling(50, min_periods=40).mean().shift(1)
    loud = vol >= VOL_MULT * avgvol
    above = (close > ema10) & (close > ema20)
    # Base'n'Break: enge Basis, Schluss über ihrem Hoch, EMAs steigend geordnet
    b_hi = high.shift(1).rolling(BASE_DAYS, min_periods=BASE_DAYS).max()
    b_lo = low.shift(1).rolling(BASE_DAYS, min_periods=BASE_DAYS).min()
    base = (b_hi / b_lo - 1 <= BASE_MAX_RANGE) & (close > b_hi) & above & (ema10 > ema20) & loud
    # Wedge Pop: vorher unter/an den EMAs, fallende Hochs, enge Spanne, dann Schluss über beiden EMAs
    half = WEDGE_DAYS // 2
    hi_early = high.shift(half + 1).rolling(WEDGE_DAYS - half, min_periods=WEDGE_DAYS - half).max()
    hi_late = high.shift(1).rolling(half, min_periods=half).max()
    w_hi = high.shift(1).rolling(WEDGE_DAYS, min_periods=WEDGE_DAYS).max()
    w_lo = low.shift(1).rolling(WEDGE_DAYS, min_periods=WEDGE_DAYS).min()
    was_below = (close.shift(1) <= np.maximum(ema10.shift(1), ema20.shift(1)))
    wedge = (above & was_below & (hi_late < hi_early) & (w_hi - w_lo <= WEDGE_MAX_ATR * f["atr14"]) & loud)
    return pd.DataFrame({"ema10": ema10, "ema20": ema20, "base": base.fillna(False), "wedge": wedge.fillna(False)},
                        index=df.index)


def exit_path(opn, high, low, close, ema10, ema20, atr, e: int, stop: float, exhaust: bool):
    """Ausstieg ab Kauftag e (Kauf zur Eröffnung). Gibt (Ausstiegstag, Durchschnittskurs, Grund, Teilverkauf) zurück.

    - Stop: Tief des Signaltags. Tagestief am oder unter dem Stop → Verkauf zum Stop, bei Kurslücke zur Eröffnung.
    - Trend vorbei: Schluss unter 10- und 20-Tage-EMA → Verkauf zur nächsten Eröffnung (Kells Trailing).
    - nur mit `exhaust`: erster Schluss ≥ EMA10 + 3 × ATR14 → halber Verkauf zur nächsten Eröffnung, Rest wie oben.
    """
    n = len(close)
    part = None            # (Kurs) der ersten Hälfte
    for j in range(e, n):
        if np.isfinite(low[j]) and low[j] <= stop:
            px = stop if j == e or not (np.isfinite(opn[j]) and opn[j] < stop) else opn[j]
            return j, (px if part is None else (part + px) / 2), "stop", part is not None
        c = close[j]
        if not np.isfinite(c):
            continue
        if j + 1 < n and c < ema10[j] and c < ema20[j]:
            px = opn[j + 1]
            return j + 1, (px if part is None else (part + px) / 2), "ema", part is not None
        if exhaust and part is None and j + 1 < n and np.isfinite(atr[j]) and c >= ema10[j] + EXHAUST_ATR * atr[j]:
            part = opn[j + 1]
    px = close[n - 1]
    return n - 1, (px if part is None else (part + px) / 2), "offen", part is not None


def kell_trades(dfs: dict[str, pd.DataFrame], mk: dict[str, str], bench: dict[str, pd.DataFrame], fm: fees.FeeModel,
                position_eur: float, rule: str, feats: dict | None = None,
                members: dict[str, pd.Series] | None = None, stops: dict | None = None) -> list[TradeResult]:
    """Trades der Kell-Regel, je Aktie höchstens eine Position. `stops` sammelt (Ticker, Kauftag) → Abstand zum
    Stop in % des Kaufkurses (für Kells Positionsgröße im Depot)."""
    cfg = RULES[rule]
    s = config.settings()
    min_px, min_turn = float(s.get("min_price", 2.0)), float(s.get("min_avg_turnover_eur", 0))
    out: list[TradeResult] = []
    for tk, df in dfs.items():
        f = feats.get(tk) if feats else None
        if f is None:
            if len(df) <= 260:
                continue
            f = features(df)
        idx = f.index
        df = df.reindex(idx)
        k = kell_frame(df, f)
        opn, high, low = (df[c].to_numpy(dtype=float) for c in ("Open", "High", "Low"))
        close = f["close"].to_numpy(dtype=float)
        atr = f["atr14"].to_numpy(dtype=float)
        e10, e20 = k["ema10"].to_numpy(dtype=float), k["ema20"].to_numpy(dtype=float)
        mkt = mk.get(tk, "us")
        turn = f["turnover20"].to_numpy(dtype=float) * markets.approx_eur(markets.currency_of(tk))
        sig = np.zeros(len(idx), dtype=bool)
        if cfg["base"]:
            sig |= k["base"].to_numpy(dtype=bool)
        if cfg["wedge"]:
            sig |= k["wedge"].to_numpy(dtype=bool)
        sig &= (close >= min_px) & (turn >= min_turn) & np.isfinite(atr)
        mem = members.get(tk) if members else None
        if members is not None and mkt == "us":
            if mem is None:
                continue
            sig &= mem.reindex(idx, method="ffill").fillna(False).to_numpy(dtype=bool)
        b = bench.get(mkt)
        bclose = b["Close"] if b is not None and not b.empty else None
        n = len(idx)
        free_from = 260
        mom = f["mom_12_1"].to_numpy(dtype=float)
        for i in np.flatnonzero(sig):
            if i < free_from or i + 1 >= n:
                continue
            e = i + 1
            entry_px, stop = opn[e], low[i]
            if not (np.isfinite(entry_px) and np.isfinite(stop) and entry_px > stop > 0):
                continue           # Eröffnung schon unter dem Stop: Kell kauft nicht
            x, px, reason, partial = exit_path(opn, high, low, close, e10, e20, atr, e, stop, cfg["exhaust"])
            if not np.isfinite(px):
                continue
            free_from = x + 1
            gross = px / entry_px - 1
            sp = fees.spread_pct(turn[i], mkt)
            sells = fm.order_fee(position_eur * (1 + gross) / (2 if partial else 1)) * (2 if partial else 1)
            cost = (fm.order_fee(position_eur) + sells) / position_eur * 100 + sp
            bench_ret = 0.0
            if bclose is not None:
                b0, b1 = bclose.asof(idx[e]), bclose.asof(idx[x])
                if np.isfinite(b0) and np.isfinite(b1) and b0 > 0:
                    bench_ret = (b1 / b0 - 1) * 100
            if stops is not None:
                stops[(tk, idx[e])] = (entry_px - stop) / entry_px * 100
            out.append(TradeResult(tk, SETUP, "long", "swing", idx[i], int(x - e), gross * 100, gross * 100 - cost,
                                   reason, cost, bench_ret, float(mom[i] * 100) if np.isfinite(mom[i]) else 0.0,
                                   mkt, sp, idx[e], idx[x], float(entry_px), "swing"))
    return out


def risk_size_fn(stops: dict):
    """Kells Positionsgröße: 1 % des Depots Risiko bis zum Stop, höchstens ein Drittel des Depots."""
    def fn(r: TradeResult) -> float:
        dist = stops.get((r.ticker, pd.Timestamp(r.entry_day)))
        if not dist or dist <= 0:
            return 1.0 / RISK_SLOTS
        return min(RISK_PCT / dist, 1.0 / 3)
    return fn


def judge_kell(name: str, pt: pd.DataFrame, dep: pd.DataFrame, full: str, halves: list[str]) -> dict:
    """Vorab-Kriterium Teil A (docs/experimente.md, Runde 24)."""
    t = pt[pt["markt"] == name].set_index("zeitraum")
    d = dep[dep["markt"] == name].set_index("zeitraum")
    b = dep[dep["markt"] == "basis:" + name.split(":")[-1]].set_index("zeitraum") if ":" in name else None
    num = lambda v: float(v) if v is not None and pd.notna(v) else float("-inf")  # noqa: E731
    ok_n = full in t.index and t.loc[full, "trades"] >= 100
    ok_alpha = ok_n and all(h in t.index and num(t.loc[h, "alpha_pct"]) > 0 for h in halves) \
        and num(t.loc[full, "t_alpha"]) >= 2
    ok_dep = full in d.index and num(d.loc[full, "median"]) > num(d.loc[full, "etf"]) \
        and all(h in d.index and num(d.loc[h, "median"]) > num(d.loc[h, "etf"]) for h in halves) \
        and num(d.loc[full, "schlaegt_etf_pct"]) >= 60
    ok_base = b is not None and full in b.index and full in d.index \
        and num(d.loc[full, "median"]) > num(b.loc[full, "median"])
    return {"markt": name, "≥100 Trades": bool(ok_n), "Alpha beide Hälften, t≥2": bool(ok_alpha),
            "Depot über ETF (ganz, Hälften, ≥60 %)": bool(ok_dep), "Depot über Standardregel": bool(ok_base),
            "bestanden": bool(ok_n and ok_alpha and ok_dep and ok_base)}


def run_kell(conn, fm: fees.FeeModel, keys: list[str] | None = None, position_eur: float = 530.0,
             first_test_year: int = 2012, split_year: int = 2019, slots: int = 3, capital: float = 1600.0,
             runs: int = 200, point_in_time: bool = False, log=print) -> dict:
    keys = keys or (["us"] if point_in_time else MARKETS)
    periods = [(f"{first_test_year}-01-01", None), (f"{first_test_year}-01-01", f"{split_year}-01-01"),
               (f"{split_year}-01-01", None)]
    full = runde7._label(*periods[0])
    halves = [runde7._label(*p) for p in periods[1:]]
    fx = data.fx_book(conn)
    per: dict[str, list[TradeResult]] = {}
    stops: dict = {}
    closes_all: dict[str, pd.Series] = {}
    for k in keys:
        log(f"rechne {k}")
        dfs, mk, sc, bench, shares = research.load(conn, [k], scan_only=False)
        members = None
        if point_in_time and k == "us":
            from . import survivorship
            members, _, note = survivorship.prepare(conn, dfs, mk, sc)
            log(note)
        log(f"  {len(dfs)} Aktien mit Kursen")
        if len(dfs) < 20:
            continue
        closes_all.update({tk: df["Close"] for tk, df in dfs.items()})
        prep = research.prepare(dfs, mk, sc, bench, shares)
        per[f"basis:{k}"] = research.run_variant(prep, Variant("basis", "-", "Standardregel"), fm, position_eur,
                                                 members=members)
        for r in RULES:
            per[f"{r}:{k}"] = kell_trades(dfs, mk, bench, fm, position_eur, r, prep.feats, members, stops)
        log("  Trades: " + ", ".join(f"{n.split(':')[0]} {len(v)}" for n, v in per.items() if n.endswith(":" + k)))
    for r in ["basis", *RULES]:
        per[f"{r}:alle"] = [x for n, v in list(per.items()) if n.startswith(r + ":") and not n.endswith(":alle")
                            for x in v]
    pt = pd.DataFrame([row for n, res in per.items() for row in runde7.per_trade(n, res, periods)])
    pt["gründe"] = pt["markt"].map(lambda n: _reasons(per[n], periods[0][0]))
    dfs_proxy = {tk: pd.DataFrame({"Close": s}) for tk, s in closes_all.items()}
    log("Depot")
    dep = runde4.depot(conn, dfs_proxy, {n: v for n, v in per.items() if v}, fm, periods, slots, capital, runs,
                       log, fx=fx).rename(columns={"variante": "markt"})
    # Kells Positionsgröße (1 % Risiko) nur für die volle Regel
    risk = {f"K3r_risiko1:{n.split(':')[1]}": v for n, v in per.items() if n.startswith("K3_kell_voll:") and v}
    if risk:
        dr = runde4.depot(conn, dfs_proxy, risk, fm, periods, RISK_SLOTS, capital, runs, log, fx=fx,
                          trade_size_fn=risk_size_fn(stops)).rename(columns={"variante": "markt"})
        dep = pd.concat([dep, dr], ignore_index=True)
        for n, v in risk.items():
            pt = pd.concat([pt, pd.DataFrame(runde7.per_trade(n, v, periods))], ignore_index=True)
    verdict = pd.DataFrame([judge_kell(n, pt, dep, full, halves) for n in dep["markt"].unique()
                            if not n.startswith("basis:")])
    return {"trades": pt, "depot": dep, "urteil": verdict, "results": per}


def _reasons(res: list[TradeResult], start: str) -> str:
    sel = [r.reason for r in res if pd.Timestamp(r.entry_date) >= pd.Timestamp(start)]
    if not sel:
        return ""
    s = pd.Series(sel).value_counts(normalize=True)
    return ", ".join(f"{k} {v * 100:.0f} %" for k, v in s.items())


# ---------------------------------------------------------------- Teil B: Warnzeichen (vorab festgelegt)

WARN = {
    "w_bruttomarge": "Bruttomarge < 10 %",
    "w_umsatzwachstum": "Umsatzwachstum < 2 %",
    "w_gewinn_ueber_cashflow": "Nettogewinn > operativer Cashflow",
    "w_ebitda_marge": "EBITDA-Marge < 3 %",
    "w_nettomarge": "Nettomarge < 1 %",
    "w_zinsdeckung": "Zinsdeckung (EBIT / Zinsen) < 1,5",
}
NOT_CHECKED = {"Financial Services", "Real Estate", "Utilities"}   # Banken, Versicherer, Immobilien, Versorger
# Posten, die es in edgar.CONCEPTS/EXTRA (noch) nicht gibt
LOCAL_FLOWS = {
    "dep": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
            "DepreciationAmortizationAndAccretionNet", "Depreciation"],
    "interest": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt", "InterestAndDebtExpense"],
}


def _pool(df: pd.DataFrame, item: str) -> pd.DataFrame:
    if item not in LOCAL_FLOWS or item in edgar.EXTRA:
        return edgar._pool(df, item)
    d = df[df["item"] == item]
    if d.empty:
        return d
    prio = {c: i for i, c in enumerate(LOCAL_FLOWS[item])}
    d = d.assign(prio=d["concept"].map(prio).fillna(99)).sort_values(["filed", "prio"])
    d = d.drop_duplicates(["start", "end", "concept"], keep="first")
    d = d.sort_values(["prio", "filed"]).drop_duplicates(["start", "end"], keep="first")
    return d.sort_values("filed")


def warn_metrics(facts: pd.DataFrame) -> pd.DataFrame:
    """Je Aktie und Veröffentlichungstag die sechs Warnzeichen (1 = Warnung, 0 = keine, NaN = nicht prüfbar) und
    ihre Zahl. Alles TTM, so wie es am Tag der Meldung bekannt war."""
    rows = []
    for tk, df in facts.groupby("ticker"):
        ttm = {it: edgar.ttm_series(_pool(df, it)) for it in ("ni", "rev", "gp", "cogs", "ocf", "opinc", "dep",
                                                               "interest")}
        dates = sorted(set().union(*[set(t["filed"]) for t in ttm.values()]))
        if not dates:
            continue
        idx = pd.DatetimeIndex(dates)
        cur = {}
        for it, t in ttm.items():
            cur[it], cur[it + "_end"] = edgar._asof(t, "ttm", idx)
        rev_prev = np.array([edgar._lagged_ttm(ttm["rev"], f, pd.Timestamp(e)) if not pd.isna(e) else np.nan
                             for f, e in zip(idx, cur["rev_end"])])
        rev = np.where(cur["rev"] > 0, cur["rev"], np.nan)
        same = lambda a: cur[a + "_end"] == cur["rev_end"]  # noqa: E731  gleicher Stichtag wie der Umsatz
        gp = np.where(np.isfinite(cur["gp"]) & same("gp"), cur["gp"],
                      np.where(same("cogs"), cur["rev"] - cur["cogs"], np.nan))
        ni = np.where(same("ni"), cur["ni"], np.nan)
        ocf = np.where(cur["ocf_end"] == cur["ni_end"], cur["ocf"], np.nan)
        op = np.where(same("opinc"), cur["opinc"], np.nan)
        dep = np.where(same("dep"), cur["dep"], np.nan)
        it_ = np.where(cur["interest_end"] == cur["opinc_end"], cur["interest"], np.nan)

        def flag(cond, valid):
            return np.where(valid, cond.astype(float), np.nan)

        with np.errstate(invalid="ignore", divide="ignore"):
            gm, growth = gp / rev, rev / np.where(rev_prev > 0, rev_prev, np.nan) - 1
            ebitda_m, net_m = (op + dep) / rev, ni / rev
            cover = op / np.where(it_ > 0, it_, np.nan)
            w = {
                "w_bruttomarge": flag(gm < 0.10, np.isfinite(gm)),
                "w_umsatzwachstum": flag(growth < 0.02, np.isfinite(growth)),
                "w_gewinn_ueber_cashflow": flag(ni > ocf, np.isfinite(ni) & np.isfinite(ocf)),
                "w_ebitda_marge": flag(ebitda_m < 0.03, np.isfinite(ebitda_m)),
                "w_nettomarge": flag(net_m < 0.01, np.isfinite(net_m)),
                # ohne Zinsaufwand keine Warnung; mit Zinsen, aber ohne EBIT nicht prüfbar
                "w_zinsdeckung": np.where(np.isfinite(op) & (np.nan_to_num(it_) <= 0) & np.isfinite(rev), 0.0,
                                          flag(cover < 1.5, np.isfinite(cover))),
            }
        out = pd.DataFrame({"ticker": tk, "known": idx, "end": cur["rev_end"], **w})
        wf = out[list(WARN)]
        out["geprueft"] = wf.notna().sum(axis=1)
        out["warnungen"] = wf.sum(axis=1, min_count=1)
        rows.append(out)
    if not rows:
        return pd.DataFrame(columns=["ticker", "known", "end", *WARN, "geprueft", "warnungen"])
    return pd.concat(rows, ignore_index=True)


def warn_daily(m: pd.DataFrame, idx: pd.DatetimeIndex, tickers: list[str], sectors: dict[str, str],
               max_age_days: int = 456, min_checked: int = 4) -> dict[str, pd.DataFrame]:
    """Tägliche Tabellen: Zahl der Warnzeichen (NaN, wenn weniger als `min_checked` prüfbar oder Sektor ohne Prüfung)
    und jedes Zeichen einzeln. Gültig ab dem Tag nach der Meldung, höchstens 456 Tage nach dem Stichtag."""
    cols = ["warnungen", *WARN]
    out = {c: pd.DataFrame(np.nan, index=idx, columns=tickers) for c in cols}
    if m.empty:
        return out
    days = idx.to_numpy(dtype="datetime64[ns]")
    for tk, g in m.groupby("ticker"):
        if tk not in out["warnungen"].columns or sectors.get(tk) in NOT_CHECKED:
            continue
        g = g.sort_values("known")
        known = (g["known"] + pd.Timedelta(days=1)).to_numpy(dtype="datetime64[ns]")
        pos = np.searchsorted(known, days, side="right") - 1
        valid = pos >= 0
        ends = pd.to_datetime(g["end"]).to_numpy(dtype="datetime64[ns]")
        age = np.where(valid, (days - ends[np.clip(pos, 0, None)]) / np.timedelta64(1, "D"), np.inf)
        ok = valid & (age <= max_age_days)
        enough = g["geprueft"].to_numpy() >= min_checked
        for c in cols:
            v = g[c].to_numpy(dtype=float)
            vv = v[np.clip(pos, 0, None)]
            if c == "warnungen":
                vv = np.where(enough[np.clip(pos, 0, None)], vv, np.nan)
            out[c][tk] = np.where(ok, vv, np.nan)
    return out


def block_frame(count: pd.DataFrame, at_least: int) -> pd.DataFrame:
    """+1 = Kauf erlaubt (weniger Warnzeichen oder nicht prüfbar), −1 = gesperrt."""
    return pd.DataFrame(np.where(count.notna() & (count >= at_least), -1.0, 1.0), index=count.index,
                        columns=count.columns)


def warn_variants() -> list[Variant]:
    return [
        Variant("basis", "-", "aktuelle Regel"),
        Variant("W1_ein_zeichen", "W", "kein Kauf bei mindestens 1 Warnzeichen", filter_on="warn1"),
        Variant("W2_zwei_zeichen", "W", "kein Kauf bei mindestens 2 Warnzeichen", filter_on="warn2"),
    ]


def warn_lab(D: dict[str, pd.DataFrame], close: pd.DataFrame, first_year: int, split_year: int,
             members: dict[str, pd.Series] | None = None) -> pd.DataFrame:
    """Monatlich: Folgemonatsrendite der Aktien mit Warnzeichen minus Ø aller geprüften Aktien (in % p. a.).
    Negativ = Warnzeichen trennen schlechte Aktien ab. t über Monate, beide Hälften getrennt."""
    me = close.index.to_series().groupby(close.index.to_period("M")).max()
    me = pd.DatetimeIndex(me.values)
    me = me[me >= pd.Timestamp(f"{first_year - 1}-12-01")]
    px = close.loc[me]
    fwd = px.shift(-1) / px - 1
    elig = px >= 2.0
    if members:
        mem = pd.DataFrame({tk: s.reindex(me, method="ffill") for tk, s in members.items()}).reindex(
            index=me, columns=px.columns).fillna(False).astype(bool)
        elig &= mem
    tests = {"≥ 1 Warnzeichen": (D["warnungen"], 1), "≥ 2 Warnzeichen": (D["warnungen"], 2),
             "≥ 3 Warnzeichen": (D["warnungen"], 3), **{WARN[k]: (D[k], 1) for k in WARN}}
    rows = []
    for name, (X, thr) in tests.items():
        x = X.reindex(index=me, columns=px.columns)
        recs = []
        for d in me[:-1]:
            if d < pd.Timestamp(f"{first_year}-01-01") - pd.Timedelta(days=40):
                continue
            m = elig.loc[d] & x.loc[d].notna() & fwd.loc[d].notna()
            if m.sum() < 30:
                continue
            bad = x.loc[d][m] >= thr
            if bad.sum() < 3:
                continue
            r = fwd.loc[d][m]
            recs.append((d, float(r[bad].mean() - r.mean()), float(bad.mean())))
        s = pd.DataFrame(recs, columns=["d", "diff", "share"]).set_index("d")
        row = {"test": name, "monate": len(s), "Anteil betroffen %": round(float(s["share"].mean()) * 100)
               if len(s) else None}
        for lab_, a, b in (("", None, None), (" 1. H", None, f"{split_year}-01-01"),
                           (" 2. H", f"{split_year}-01-01", None)):
            ss = s
            if a:
                ss = ss[ss.index >= pd.Timestamp(a)]
            if b:
                ss = ss[ss.index < pd.Timestamp(b)]
            n = len(ss)
            mu = ss["diff"].mean() if n else np.nan
            sd = ss["diff"].std(ddof=1) if n > 2 else np.nan
            row["Mehrrendite % p.a." + lab_] = round(float(mu) * 1200, 1) if n else None
            row["t" + lab_] = round(float(mu / (sd / math.sqrt(n))), 1) if n > 2 and sd > 0 else None
        row["trennt schlechte ab"] = bool((row.get("t") or 0) < -2 and (row.get("Mehrrendite % p.a. 1. H") or 0) < 0
                                          and (row.get("Mehrrendite % p.a. 2. H") or 0) < 0)
        rows.append(row)
    return pd.DataFrame(rows)


def run_warn(conn, fm: fees.FeeModel, position_eur: float = 530.0, first_test_year: int = 2012,
             split_year: int = 2019, slots: int = 3, capital: float = 1600.0, runs: int = 200,
             point_in_time: bool = False, max_n: int | None = None, depot_runs: bool = True, log=print) -> dict:
    dfs, mk, sc, bench, shares = research.load(conn, ["us"], max_n)
    members = None
    if point_in_time:
        from . import survivorship
        members, _, note = survivorship.prepare(conn, dfs, mk, sc)
        log(note)
    facts = edgar.load_facts(conn)
    facts = facts[facts["ticker"].isin(dfs.keys())]
    need = {"opinc", "dep", "interest"}
    have = need & set(facts["item"].unique())
    if facts.empty or have != need:
        raise SystemExit(f"SEC-Daten ohne {sorted(need - have)}: zuerst die SEC-Datei aus Runde 23 einlesen "
                         "(python -m find_stocks.edgar import --csv .../runde23/sec_facts_r23.csv.gz).")
    log(f"Runde 24 B über {len(dfs)} US-Aktien, {facts['ticker'].nunique()} mit SEC-Zahlen, Test ab "
        f"{first_test_year}.")
    prep = research.prepare(dfs, mk, sc, bench, shares)
    idx = prep.panel.comp_rank.index
    cols = list(prep.panel.comp_rank.columns)
    m = warn_metrics(facts)
    D = warn_daily(m, idx, cols, sc)
    dist = {}
    for y in (2012, 2016, 2019, 2023, 2026):
        dd = idx[idx >= pd.Timestamp(f"{y}-01-02")]
        if len(dd):
            v = D["warnungen"].loc[dd[0]].dropna()
            dist[y] = {"geprüft": len(v), "0": int((v == 0).sum()), "1": int((v == 1).sum()), "≥2": int((v >= 2).sum())}
    log(f"Verteilung der Warnzeichen am Jahresanfang: {dist}")
    close = pd.DataFrame({tk: prep.data[tk]["Close"] for tk in cols}).reindex(idx)
    out = {"labor": warn_lab(D, close, first_test_year, split_year, members), "verteilung": dist}
    if not depot_runs:
        return out
    prep.extra_z["warn1"] = block_frame(D["warnungen"], 1)
    prep.extra_z["warn2"] = block_frame(D["warnungen"], 2)
    results = {}
    for v in warn_variants():
        log(f"  rechne {v.name}: {v.note}")
        results[v.name] = research.run_variant(prep, v, fm, position_eur, members=members)
    # Wie viele Standard-Trades hätten die Filter gesperrt, und wie liefen diese?
    start = pd.Timestamp(f"{first_test_year}-01-01")
    blocked = []
    for thr in (1, 2):
        W = D["warnungen"]
        sel = [r for r in results["basis"] if r.entry_date >= start]
        hit = [r for r in sel if r.ticker in W.columns and np.isfinite(W.at[r.entry_date, r.ticker])
               and W.at[r.entry_date, r.ticker] >= thr]
        hid = {id(r) for r in hit}
        rest = [r for r in sel if id(r) not in hid]
        blocked.append({"Schwelle": f"≥ {thr}", "Standard-Trades": len(sel), "gesperrt": len(hit),
                        "gesperrt Ø netto %": runde4._r(np.mean([r.net_pct for r in hit]) if hit else None, 2),
                        "gesperrt Alpha %": runde4._r(np.mean([r.net_pct - r.bench_pct for r in hit]) if hit else None, 2),
                        "übrige Ø netto %": runde4._r(np.mean([r.net_pct for r in rest]) if rest else None, 2)})
    trade_table = runde4.per_trade(results, start)
    periods = [(f"{first_test_year}-01-01", None), (f"{first_test_year}-01-01", f"{split_year}-01-01"),
               (f"{split_year}-01-01", None)]
    dep = runde4.depot(conn, dfs, results, fm, periods, slots, capital, runs, log)
    full = f"{first_test_year}–2026"
    hl = [x for x in dep["zeitraum"].unique() if x != full]
    urteil = runde4.judge(dep, full, hl).merge(trade_table[["variante", "t_diff"]], on="variante", how="left")
    urteil["je Trade t > 2"] = [(x or 0) > 2 for x in urteil["t_diff"]]
    urteil["bestanden"] = urteil["bestanden"] & urteil["je Trade t > 2"]
    out.update({"gesperrt": pd.DataFrame(blocked), "trades": trade_table, "depot": dep, "urteil": urteil,
                "results": results})
    return out


# ---------------------------------------------------------------- Kommandozeile

def main(argv: list[str] | None = None) -> None:
    import argparse

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde24")
    ap.add_argument("teil", choices=["kell", "warn"])
    ap.add_argument("--db")
    ap.add_argument("--markt", nargs="+", choices=markets.all_keys())
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--zeitpunktgenau", action="store_true")
    ap.add_argument("--nur-labor", action="store_true")
    ap.add_argument("--max-aktien", type=int)
    ap.add_argument("--aus", default="runde24")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model("tr", "bestpreis")
    tag = f"{a.teil}-{'pit' if a.zeitpunktgenau else 'heute'}"
    if a.teil == "kell":
        out = run_kell(conn, fm, a.markt, runs=a.laeufe, point_in_time=a.zeitpunktgenau)
        keys = ("trades", "depot", "urteil")
    else:
        out = run_warn(conn, fm, runs=a.laeufe, point_in_time=a.zeitpunktgenau, max_n=a.max_aktien,
                       depot_runs=not a.nur_labor)
        keys = ("labor", "gesperrt", "trades", "depot", "urteil")
    p = Path(a.aus)
    p.mkdir(parents=True, exist_ok=True)
    with pd.option_context("display.width", 250, "display.max_columns", 40, "display.max_rows", 500):
        for k in keys:
            if k in out:
                print(f"\n{k}:")
                print(out[k].to_string(index=False))
                out[k].to_csv(p / f"{tag}-{k}.csv", index=False)


if __name__ == "__main__":
    main()
