"""Backtest der Setups mit Gebühren, Spread, Stops, Zielen und Zeitstop.

Methodik (gegen Selbsttäuschung):
- Einstieg erst zum Eröffnungskurs des Folgetags (kein Vorausschau-Fehler)
- Stop-Ausführung bei Kurslücke zum schlechteren Eröffnungskurs
- k = Standardwert des Horizonts (die Kalibrierung pro Aktie würde Zukunftsdaten nutzen)
- Kosten: Ordergebühren des Profils + geschätzter Spread (+ Knock-out-Kosten für Short)
- Kennzahlen getrennt für die letzten 30 % des Zeitraums (Out-of-Sample-Kontrolle)
- t-Statistik der Netto-Rendite: erst ab t > 3 gilt ein Setup als belastbar (Harvey/Liu/Zhu)

Grenzen: Die Indexlisten enthalten nur heutige Mitglieder (Überlebens-Verzerrung), daher
sehen Long-Ergebnisse eher zu gut aus.
"""
from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd

from . import config, fees
from .exits import atr_col, chandelier
from .indicators import features
from .signals import detect_row, momentum_score, regime


@dataclass
class TradeResult:
    ticker: str
    setup: str
    side: str
    horizon: str
    entry_date: pd.Timestamp
    days: int
    gross_pct: float
    net_pct: float
    reason: str


def simulate(df: pd.DataFrame, feats: pd.DataFrame, i_signal: int, side: str, horizon: str,
             k: float | None = None, rank: np.ndarray | None = None) -> tuple[int, float, str, bool] | None:
    """Simuliert einen Trade ab Signal-Tag. Gibt (Haltetage, Brutto-Rendite, Grund, Teilverkauf?)."""
    hz = config.horizon(horizon)
    k = k or float(hz["k_default"])
    n = len(df)
    i = i_signal + 1
    if i >= n:
        return None
    o, h, l, c = (df[col].to_numpy() for col in ("Open", "High", "Low", "Close"))
    atr = feats[atr_col(horizon)].to_numpy()
    ma50 = feats["ma50"].to_numpy()
    a = atr[i_signal]
    if not np.isfinite(a) or a <= 0:
        return None
    entry = o[i]
    sign = 1 if side == "long" else -1
    r = k * a
    stop = entry - sign * r
    tp1 = entry + sign * hz["tp1_r"] * r if hz.get("tp1_r") else None
    tp2 = entry + sign * hz["tp2_r"] * r if hz.get("tp2_r") else None
    extreme = entry
    part_ret = None  # Rendite der ersten Hälfte, wenn TP1 erreicht
    for j in range(i, min(n, i + hz["max_days"] + 1)):
        # Stop (Lücke: Ausführung zum Eröffnungskurs)
        if (side == "long" and l[j] <= stop) or (side == "short" and h[j] >= stop):
            fill = min(stop, o[j]) if side == "long" else max(stop, o[j])
            return _finish(j - i, sign * (fill / entry - 1), part_ret, "Stop")
        if tp2 is not None and ((side == "long" and h[j] >= tp2) or (side == "short" and l[j] <= tp2)):
            fill = max(tp2, o[j]) if side == "long" else min(tp2, o[j])
            return _finish(j - i, sign * (fill / entry - 1), part_ret, "Ziel 2")
        if tp1 is not None and part_ret is None and ((side == "long" and h[j] >= tp1) or (side == "short" and l[j] <= tp1)):
            fill = max(tp1, o[j]) if side == "long" else min(tp1, o[j])
            part_ret = sign * (fill / entry - 1)
        # Trailing, Break-even
        extreme = max(extreme, h[j]) if side == "long" else min(extreme, l[j])
        if sign * (extreme - entry) >= r:
            stop = max(stop, entry) if side == "long" else min(stop, entry)
        if hz.get("trailing") and np.isfinite(atr[j]):
            ch = chandelier(extreme, atr[j], k, side)
            stop = max(stop, ch) if side == "long" else min(stop, ch)
        # Trendbruch
        if hz.get("trend_exit") and np.isfinite(ma50[j]):
            if (side == "long" and c[j] < ma50[j] and c[j] < entry) or (side == "short" and c[j] > ma50[j] and c[j] > entry):
                return _finish(j - i, sign * (c[j] / entry - 1), part_ret, "Trendbruch")
        # Halteband: Momentum-Rang monatlich prüfen
        band = hz.get("rank_exit")
        if band and rank is not None and (j - i) > 0 and (j - i) % hz.get("rank_check_days", 21) == 0:
            rv = rank[j]
            if np.isfinite(rv) and ((side == "long" and rv < band) or (side == "short" and rv > 1 - band)):
                return _finish(j - i, sign * (c[j] / entry - 1), part_ret, "Halteband verlassen")
    j = min(n - 1, i + hz["max_days"])
    return _finish(j - i, sign * (c[j] / entry - 1), part_ret, "Zeitstop")


def _finish(days: int, ret: float, part_ret: float | None, reason: str) -> tuple[int, float, str, bool]:
    if part_ret is None:
        return days, ret, reason, False
    return days, 0.5 * part_ret + 0.5 * ret, reason, True


def cost_pct(fm: fees.FeeModel, position_eur: float, turnover: float | None, market: str, side: str,
             days: int, partial: bool) -> float:
    fee = fm.round_trip(position_eur)
    if partial:
        fee += fm.order_fee(position_eur / 2) + fm.order_fee(position_eur / 2) - fm.order_fee(position_eur)
    pct = fee / position_eur * 100 + fees.spread_pct(turnover, market)
    if side == "short":
        pct += fees.knockout_cost_pct(int(days * 1.45))
    return pct


def run(data: dict[str, pd.DataFrame], markets: dict[str, str], benchmarks: dict[str, pd.DataFrame],
        fm: fees.FeeModel, position_eur: float = 1000.0, horizons: list[str] | None = None,
        start: str | None = None, progress=None) -> list[TradeResult]:
    """data: Ticker -> OHLCV; markets: Ticker -> 'us'/'de'; benchmarks: Markt -> OHLCV des Index."""
    horizons = horizons or list(config.settings()["horizons"])
    feats = {tk: features(df) for tk, df in data.items() if len(df) > 260}
    # Querschnitts-Momentum-Rang pro Markt und Tag
    ranks: dict[str, pd.DataFrame] = {}
    for mkt in set(markets.values()):
        cols = {tk: momentum_score(f) for tk, f in feats.items() if markets.get(tk) == mkt}
        if cols:
            ranks[mkt] = pd.DataFrame(cols).rank(axis=1, pct=True)
    regimes: dict[str, pd.Series] = {}
    s = config.settings()
    for mkt, bdf in benchmarks.items():
        if bdf is not None and not bdf.empty:
            regimes[mkt] = bdf["Close"] > bdf["Close"].rolling(s["regime_ma"]).mean()
    results: list[TradeResult] = []
    start_ts = pd.Timestamp(start) if start else None
    for tk, f in feats.items():
        df = data[tk]
        mkt = markets.get(tk, "us")
        rk = ranks.get(mkt)
        reg = regimes.get(mkt)
        busy_until: dict[tuple[str, str], int] = {}
        idx = f.index
        rank_arr = rk[tk].reindex(idx).to_numpy() if rk is not None and tk in rk.columns else None
        for i in range(260, len(f) - 1):
            d = idx[i]
            if start_ts is not None and d < start_ts:
                continue
            mr = rk.at[d, tk] if rk is not None and d in rk.index else np.nan
            if not np.isfinite(mr):
                continue
            bull = bool(reg.asof(d)) if reg is not None and not reg.empty else True
            for sig in detect_row(tk, f.iloc[i], f.iloc[i - 1], float(mr), bull):
                for hz in horizons:
                    key = (sig.setup, hz)
                    if busy_until.get(key, -1) >= i:
                        continue
                    sim = simulate(df, f, i, sig.side, hz, rank=rank_arr)
                    if sim is None:
                        continue
                    days, gross, reason, partial = sim
                    busy_until[key] = i + days + 1
                    c = cost_pct(fm, position_eur, f["turnover20"].iloc[i], mkt, sig.side, days, partial)
                    results.append(TradeResult(tk, sig.setup, sig.side, hz, d, days, gross * 100,
                                               gross * 100 - c, reason))
        if progress:
            progress(1)
    return results


def stats(results: list[TradeResult], oos_frac: float = 0.3) -> pd.DataFrame:
    if not results:
        return pd.DataFrame()
    df = pd.DataFrame([r.__dict__ for r in results])
    cut = df["entry_date"].quantile(1 - oos_frac)
    rows = []
    for (setup, side, hz), g in df.groupby(["setup", "side", "horizon"]):
        net = g["net_pct"]
        sd = net.std(ddof=1)
        t = float(net.mean() / (sd / math.sqrt(len(net)))) if len(net) > 1 and sd > 0 else 0.0
        oos = g[g["entry_date"] >= cut]["net_pct"]
        rows.append({
            "setup": setup, "side": side, "horizon": hz, "trades": len(g),
            "win_rate": round(float((net > 0).mean() * 100), 1),
            "avg_gross_pct": round(float(g["gross_pct"].mean()), 2),
            "avg_net_pct": round(float(net.mean()), 2), "median_net_pct": round(float(net.median()), 2),
            "t_stat": round(t, 2), "avg_days": round(float(g["days"].mean()), 1),
            "oos_trades": len(oos), "oos_avg_net_pct": round(float(oos.mean()), 2) if len(oos) else None,
            "first_date": str(g["entry_date"].min().date()), "last_date": str(g["entry_date"].max().date()),
        })
    return pd.DataFrame(rows).sort_values(["side", "setup", "horizon"])


def save_stats(conn: sqlite3.Connection, table: pd.DataFrame, broker_key: str) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    for r in table.to_dict("records"):
        conn.execute(
            "INSERT OR REPLACE INTO backtest_stats (setup, side, horizon, broker, trades, win_rate, avg_net_pct, "
            "median_net_pct, t_stat, avg_days, oos_trades, oos_avg_net_pct, first_date, last_date, computed, "
            "avg_gross_pct) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (r["setup"], r["side"], r["horizon"], broker_key, r["trades"], r["win_rate"], r["avg_net_pct"],
             r["median_net_pct"], r["t_stat"], r["avg_days"], r["oos_trades"], r["oos_avg_net_pct"],
             r["first_date"], r["last_date"], now, r["avg_gross_pct"]),
        )
    conn.commit()


def load_stats(conn: sqlite3.Connection, broker_key: str) -> dict[tuple[str, str], dict]:
    rows = conn.execute("SELECT * FROM backtest_stats WHERE broker=?", (broker_key,)).fetchall()
    return {(r["setup"], r["horizon"]): dict(r) for r in rows}


def best_horizon(stats_map: dict[tuple[str, str], dict], setup: str, min_trades: int = 30) -> str | None:
    """Horizont mit der besten Netto-Erwartung für ein Setup (nur mit genug Trades und positivem OOS)."""
    cands = [v for (s, _h), v in stats_map.items() if s == setup and v["trades"] >= min_trades
             and v["avg_net_pct"] > 0 and (v["oos_avg_net_pct"] is None or v["oos_avg_net_pct"] > 0)]
    if not cands:
        return None
    return max(cands, key=lambda v: v["avg_net_pct"] * min(v["t_stat"], 5))["horizon"]


def setup_usable(stats_map: dict[tuple[str, str], dict], setup: str, horizon: str) -> bool | None:
    """None = noch kein Backtest; False = Setup war netto negativ und wird ausgeblendet."""
    v = stats_map.get((setup, horizon))
    if v is None or v["trades"] < 30:
        return None
    return v["avg_net_pct"] > 0 and (v["oos_avg_net_pct"] is None or v["oos_avg_net_pct"] > -0.25)

