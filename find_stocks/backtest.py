"""Backtest der Setups mit Gebühren, Spread, Stops, Zielen und Zeitstop.

Methodik (gegen Selbsttäuschung):
- Einstieg erst zum Eröffnungskurs des Folgetags (kein Vorausschau-Fehler)
- Stop-Ausführung bei Kurslücke zum schlechteren Eröffnungskurs
- k = Standardwert des Horizonts (die Kalibrierung pro Aktie würde Zukunftsdaten nutzen)
- Kosten: Ordergebühren des Profils + geschätzter Spread (+ Knock-out-Kosten für Short)
- Kennzahlen getrennt für die letzten 30 % des Zeitraums (Out-of-Sample-Kontrolle)
- t-Statistik der Netto-Rendite mit Monats-Clustern (t_cluster): Trades, die im selben Monat starten, laufen
  gleichzeitig und hängen am selben Markt; sie zählen nicht als unabhängig. Erst ab t > 3 gilt ein Setup als
  belastbar (Harvey/Liu/Zhu). Der alte t-Wert je Trade steht zum Vergleich in t_stat_naiv.
- Deflated Sharpe Ratio (auf den Monatsmitteln, n = Zahl der Monate), Mindest-Tradezahl, Alpha gegen den Index, doppelte Kosten, Jahres-Stabilität
- Veröffentlichte Effekte verlieren nach Publikation ~58 % (McLean/Pontiff): Erwartung halbieren

Grenzen: Die Indexlisten enthalten nur heutige Mitglieder (Überlebens-Verzerrung), daher
sehen Long-Ergebnisse eher zu gut aus. `members` (survivorship.py) schränkt US-Einstiege auf die Tage ein, an denen
die Aktie wirklich im S&P 500 war, und nimmt ausgeschiedene Firmen auf, soweit Yahoo noch Kurse hat.
Steuern, Euro-Kurs, ganze Stücke und begrenzte Plätze rechnet depotsim.py auf Depotebene.
"""
from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd

from statistics import NormalDist

from . import config, factors, fees, macro
from . import markets as markets_mod
from .exits import atr_col, trail_level
from .indicators import features
from .signals import detect_row
from . import sql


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
    cost_pct: float = 0.0
    bench_pct: float = 0.0     # Indexrendite im selben Zeitraum (in Trade-Richtung)
    score: float = float("nan")  # Signal-Score am Einstiegstag (für die Auswahl der besten Signale)
    market: str = "us"
    spread_pct: float = float("nan")      # geschätzter Spread (hin und zurück) in %
    entry_day: pd.Timestamp | None = None   # Kauftag (Eröffnung nach dem Signal)
    exit_day: pd.Timestamp | None = None
    entry_px: float = float("nan")         # Eröffnungskurs am Kauftag in Handelswährung
    sig_horizon: str = ""                  # Standard-Horizont des Setups (für die Depot-Simulation)
    bench_div_pct: float = float("nan")    # wie bench_pct, aber gegen den Index-ETF mit Dividenden (vergleichsindex.py)
    exit_at_open: bool = False             # Verkauf zur Eröffnung des Verkaufstags (sonst im Tagesverlauf/Schluss)


def simulate(df: pd.DataFrame, feats: pd.DataFrame, i_signal: int, side: str, horizon: str,
             k: float | None = None, rank: np.ndarray | None = None,
             max_gap_atr: float | None = None) -> tuple[int, float, str, bool] | None:
    """Simuliert einen Trade ab Signal-Tag mit denselben Regeln wie exits.check_position.

    Stop und Ziel greifen im Tagesverlauf (Lücke: zur Eröffnung). Trendbruch, Zeitstop und Halteband stehen erst mit
    dem Schlusskurs fest und werden zur Eröffnung des nächsten Handelstags verkauft (seit 13. 12. 2026; vorher zum
    Schluss des Signaltags, eine kleine Vorausschau).

    Gibt (Haltetage, Brutto-Rendite, Grund, Teilverkauf?) zurück; Haltetage zählen bis zum Verkaufstag.
    """
    hz = config.horizon(horizon)
    # k_fn / tp_trail_k_fn (Runde 8c, nur im Experiment gesetzt): Faktor je Aktie aus Daten bis zum Signaltag
    k = k or (float(hz["k_fn"](df, feats, i_signal)) if hz.get("k_fn") else float(hz["k_default"]))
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
    # Einstiegsregel wie im Scan: öffnet die Aktie mehr als max_gap_atr × ATR jenseits des Signalkurses,
    # wird nicht hinterhergekauft (Limit greift nicht) -> kein Trade.
    if max_gap_atr is not None and sign * (entry - c[i_signal]) > max_gap_atr * a:
        return None
    r = k * a
    stop = entry - sign * r
    tp1 = entry + sign * hz["tp1_r"] * r if hz.get("tp1_r") else None
    tp2 = entry + sign * hz["tp2_r"] * r if hz.get("tp2_r") else None
    be = hz.get("breakeven_r")
    trail_from = float(hz.get("trail_from_r") or 0)
    lb = int(hz.get("trail_lookback", 22))
    stall, under = hz.get("stall_days"), hz.get("underwater_days")
    band = hz.get("rank_exit")
    band_s = hz.get("rank_exit_short") or band  # Short-Halteband (nicht mit E2 getestet, bleibt bei 80/20)
    check_days = hz.get("rank_check_days", 21)
    min_days = int(hz.get("rank_min_days") or 0)  # Halteband erst ab dieser Haltedauer prüfen (0 = sofort)
    # Trailing Take-Profit (Runde 8, nur im Experiment gesetzt): ab +tp_trail_r R wird mit tp_trail_k × ATR
    # nachgezogen, optional mit Verkauf der halben Position beim Erreichen (tp_trail_partial).
    tt_r = hz.get("tp_trail_r")
    tt_k = (float(hz["tp_trail_k_fn"](df, feats, i_signal)) if hz.get("tp_trail_k_fn")
            else float(hz.get("tp_trail_k") or k))
    tt_part = bool(hz.get("tp_trail_partial"))
    armed = False
    extreme = entry
    part_ret = None  # Rendite der ersten Hälfte, wenn TP1 erreicht

    def at_next_open(j: int, reason: str):
        """Signal mit dem Schlusskurs von Tag j (Trendbruch, Zeitstop, Halteband): verkauft wird zur Eröffnung des
        nächsten Handelstags, wie live (autopilot) und runde9.trailing_exit. Am Datenende zum letzten Schluss."""
        if j + 1 < n and np.isfinite(o[j + 1]) and o[j + 1] > 0:
            return _finish(j + 1 - i, sign * (o[j + 1] / entry - 1), part_ret, reason)
        return _finish(j - i, sign * (c[j] / entry - 1), part_ret, reason)

    last_j = min(n - 1, i + hz["max_days"])
    for j in range(i, last_j + 1):
        held = j - i
        # Stop (Lücke: Ausführung zum Eröffnungskurs)
        if (side == "long" and l[j] <= stop) or (side == "short" and h[j] >= stop):
            fill = min(stop, o[j]) if side == "long" else max(stop, o[j])
            return _finish(held, sign * (fill / entry - 1), part_ret, "Trailing-Ziel" if armed else "Stop")
        if tp2 is not None and ((side == "long" and h[j] >= tp2) or (side == "short" and l[j] <= tp2)):
            fill = max(tp2, o[j]) if side == "long" else min(tp2, o[j])
            return _finish(held, sign * (fill / entry - 1), part_ret, "Ziel")
        if tp1 is not None and part_ret is None and ((side == "long" and h[j] >= tp1) or (side == "short" and l[j] <= tp1)):
            fill = max(tp1, o[j]) if side == "long" else min(tp1, o[j])
            part_ret = sign * (fill / entry - 1)
        extreme = max(extreme, h[j]) if side == "long" else min(extreme, l[j])
        gain_r = sign * (extreme - entry) / r
        if be is not None and gain_r >= be:
            stop = max(stop, entry) if side == "long" else min(stop, entry)
        if tt_r is not None and not armed and gain_r >= tt_r:
            armed = True
            if tt_part and part_ret is None:
                lvl = entry + sign * tt_r * r
                fill = max(lvl, o[j]) if side == "long" else min(lvl, o[j])
                part_ret = sign * (fill / entry - 1)
        if armed and np.isfinite(atr[j]):
            lo_j = max(i, j - lb + 1)
            ch = trail_level(h[lo_j:j + 1], l[lo_j:j + 1], atr[j], tt_k, side)
            stop = max(stop, ch) if side == "long" else min(stop, ch)
        if hz.get("trailing") and np.isfinite(atr[j]) and gain_r >= trail_from:
            lo_j = max(i, j - lb + 1)
            ch = trail_level(h[lo_j:j + 1], l[lo_j:j + 1], atr[j], k, side)
            stop = max(stop, ch) if side == "long" else min(stop, ch)
        if hz.get("trend_exit") and np.isfinite(ma50[j]):
            if (side == "long" and c[j] < ma50[j] and c[j] < entry) or (side == "short" and c[j] > ma50[j] and c[j] > entry):
                return at_next_open(j, "Trendbruch")
        if stall and held >= stall and gain_r < 1:
            return at_next_open(j, "Zeitstop ohne Fortschritt")
        if under and held >= under and sign * (c[j] - entry) < 0:
            return at_next_open(j, "Zeitstop unter Einstieg")
        if band and rank is not None and held > 0 and held >= min_days and held % check_days == 0:
            rv = rank[j]
            if np.isfinite(rv) and ((side == "long" and rv < band) or (side == "short" and rv > 1 - band_s)):
                return at_next_open(j, "Halteband verlassen")
    if last_j == i + hz["max_days"]:   # Haltedauer erreicht: Verkauf zur nächsten Eröffnung
        return at_next_open(last_j, "Zeitstop")
    return _finish(last_j - i, sign * (c[last_j] / entry - 1), part_ret, "Zeitstop")


def _finish(days: int, ret: float, part_ret: float | None, reason: str) -> tuple[int, float, str, bool]:
    if part_ret is None:
        return days, ret, reason, False
    return days, 0.5 * part_ret + 0.5 * ret, reason, True


INTRADAY_EXITS = ("Stop", "Ziel", "Trailing-Ziel")


def bench_return(close: pd.Series | None, open_: pd.Series | None, entry_day, exit_day, side: str = "long",
                 exit_at_open: bool = False) -> float:
    """Indexrendite im Zeitraum des Trades in %: ab Eröffnung des Kauftags (wie der Kauf), bis zum Schluss des
    Verkaufstags bzw. bis zur Eröffnung, wenn zur Eröffnung verkauft wurde. Fehlt die Eröffnung des Index (bei
    manchen Yahoo-Reihen 0 oder leer), gilt der Schluss des Vortags; vorher galt der Schluss des Kauftags
    (kleine Vorausschau, Prüfer-Fund 14)."""
    if close is None or close.empty:
        return 0.0
    e_d, x_d = pd.Timestamp(entry_day), pd.Timestamp(exit_day)

    def opened(d):
        if open_ is not None and d in open_.index:
            v = float(open_.loc[d])
            if np.isfinite(v) and v > 0:
                return v
        prev = close[close.index < d]
        return float(prev.iloc[-1]) if len(prev) else float("nan")

    b0 = opened(e_d)
    b1 = opened(x_d) if exit_at_open else float(close.asof(x_d))
    if not (np.isfinite(b0) and np.isfinite(b1) and b0 > 0):
        return 0.0
    return (1 if side == "long" else -1) * (b1 / b0 - 1) * 100


def cost_pct(fm: fees.FeeModel, position_eur: float, turnover: float | None, market: str, side: str,
             days: int, partial: bool, ref_rate_pa: float | None = None) -> float:
    fee = fm.round_trip(position_eur)
    if partial:
        fee += fm.order_fee(position_eur / 2) + fm.order_fee(position_eur / 2) - fm.order_fee(position_eur)
    pct = fee / position_eur * 100 + fees.spread_pct(turnover, market)
    if side == "short":
        pct += fees.knockout_cost_pct(int(days * 1.45), ref_rate_pa)
    return pct


def run(data: dict[str, pd.DataFrame], markets: dict[str, str], benchmarks: dict[str, pd.DataFrame],
        fm: fees.FeeModel, position_eur: float = 1000.0, horizons: list[str] | None = None,
        start: str | None = None, progress=None, sectors: dict[str, str] | None = None,
        macro_series: dict[str, pd.Series] | None = None, macro_filter: bool = False,
        k_override: float | None = None, timing: str | None = None,
        entry_rule: bool = True, market_light: bool = False,
        members: dict[str, pd.Series] | None = None) -> list[TradeResult]:
    """data: Ticker -> OHLCV; markets: Ticker -> 'us'/'de'; benchmarks: Markt -> OHLCV des Index.

    Ränge kommen aus factors.build (Residual-Momentum, 52W-Hoch, Low-Vol, Sektor-Trend; ohne
    Fundamentaldaten, weil diese nicht zeitpunktgenau vorliegen).
    macro_filter: keine neuen Longs bei Kreditstress (A/B-Test des Zinsfilters).
    timing: A/B-Test klassischer Timing-Indikatoren als Zusatzfilter beim Einstieg:
        "macd" = Long nur bei MACD-Histogramm > 0 (Short < 0),
        "rsi"  = Long nicht bei RSI14 > 80 (überkauft), Short nicht bei RSI14 < 20,
        "beide" = beides.
    entry_rule: Einstieg nur, wenn die Eröffnung nicht weiter als entry.max_gap_atr × ATR wegläuft.
    market_light: Marktampel, keine neuen Longs, solange der Index des Markts unter seiner 200-Tage-Linie liegt
        (gleiche Regel wie Variante N1 in docs/experimente.md).
    members: Ticker -> bool-Reihe "war an diesem Tag im Index" (zeitpunktgenaue Indexliste). Ticker, die fehlen,
        sind unbeschränkt. Die Ränge (factors.build) werden dann nur über die Mitglieder des Tages gebildet.
    """
    horizons = horizons or list(config.settings()["horizons"])
    feats = {tk: features(df) for tk, df in data.items() if len(df) > 260}
    # zeitpunktgenau: Ränge nur über die an dem Tag gültigen Indexmitglieder (sonst ranken spätere Mitglieder mit)
    panel = factors.build(feats, markets, sectors or {}, benchmarks, members=members)
    comp = panel.comp_rank
    mom = panel.mom_rank
    s = config.settings()
    min_px, min_turn = float(s.get("min_price", 2.0)), float(s.get("min_avg_turnover_eur", 0))
    regimes: dict[str, pd.Series] = {}
    rebounds: dict[str, pd.Series] = {}
    bench_close: dict[str, pd.Series] = {}
    bench_open: dict[str, pd.Series] = {}
    for mkt, bdf in benchmarks.items():
        if bdf is not None and not bdf.empty:
            bench_open[mkt] = bdf["Open"] if "Open" in bdf.columns else None
            regimes[mkt] = bdf["Close"] > bdf["Close"].rolling(s["regime_ma"]).mean()
            rebounds[mkt] = factors.rebound_series(bdf)
            bench_close[mkt] = bdf["Close"]
    stress = None
    ms = macro_series or {}
    if macro_filter and len(ms.get("hy", [])) and len(ms.get("ig", [])):
        stress = macro.credit_stress_series(ms["hy"], ms["ig"])
    irx = ms.get("us3m")
    max_gap = float(s.get("entry", {}).get("max_gap_atr", 0.5)) if entry_rule else None
    rsi_setups = s.get("entry", {}).get("rsi_block_setups") or []
    results: list[TradeResult] = []
    start_ts = pd.Timestamp(start) if start else None
    for tk, f in feats.items():
        df = data[tk]
        mkt = markets.get(tk, "us")
        reg = regimes.get(mkt)
        reb = rebounds.get(mkt)
        bc = bench_close.get(mkt)
        bo = bench_open.get(mkt)
        busy_until: dict[tuple[str, str], int] = {}
        idx = f.index
        mem = members.get(tk) if members else None
        mem_arr = (mem.reindex(idx, method="ffill").fillna(False).to_numpy(dtype=bool) if mem is not None else None)
        comp_arr = comp[tk].reindex(idx).to_numpy() if tk in comp.columns else np.full(len(idx), np.nan)
        mom_arr = mom[tk].reindex(idx).to_numpy() if tk in mom.columns else np.full(len(idx), np.nan)
        close_arr = f["close"].to_numpy() if "close" in f.columns else df["Close"].reindex(idx).to_numpy()
        turn_arr = (f["turnover20"].to_numpy() * markets_mod.approx_eur(markets_mod.currency_of(tk))
                    if "turnover20" in f.columns
                    else np.full(len(idx), np.inf))
        for i in range(260, len(f) - 1):
            d = idx[i]
            if start_ts is not None and d < start_ts:
                continue
            cr, mr = comp_arr[i], mom_arr[i]
            if not np.isfinite(mr):
                continue
            # gleiche Liquiditätsregeln wie im Live-Scan: keine Penny-Kurse, keine Tage ohne echten Handel
            if close_arr[i] < min_px or not (turn_arr[i] >= min_turn):
                continue
            if mem_arr is not None and not mem_arr[i]:
                continue   # an diesem Tag nicht im Index: hätte man damals nicht gescannt
            bull = bool(reg.asof(d)) if reg is not None and not reg.empty else True
            extra = {"rebound": bool(reb.asof(d)) if reb is not None and not reb.empty else False}
            sigs = detect_row(tk, f.iloc[i], f.iloc[i - 1],
                              {"comp": float(cr) if np.isfinite(cr) else None, "mom": float(mr)}, bull, extra=extra)
            if market_light and sigs and not bull:
                sigs = [x for x in sigs if x.side != "long"]
            if stress is not None and sigs and bool(stress.asof(d)):
                sigs = [x for x in sigs if x.side != "long"]
            if timing and sigs:
                sigs = [x for x in sigs if timing_ok(f.iloc[i], x.side, timing)]
            elif sigs and rsi_setups:
                sigs = [x for x in sigs if not rsi_blocked(f.iloc[i], x)]
            for sig in sigs:
                for hz in horizons:
                    key = (sig.setup, hz)
                    if busy_until.get(key, -1) >= i:
                        continue
                    sim = simulate(df, f, i, sig.side, hz, k=k_override, rank=comp_arr if hz == "mittel" else mom_arr,
                                   max_gap_atr=max_gap)
                    if sim is None:
                        continue
                    days, gross, reason, partial = sim
                    busy_until[key] = i + days + 1
                    rate = float(irx.asof(d)) if irx is not None and len(irx) and mkt == "us" else None
                    # Spread-Stufe nach Umsatz in Euro (turn_arr), wie research.run_variant; in Handelswährung
                    # wären Yen-, Won- und Pence-Werte viel zu günstig eingestuft.
                    turn_eur = float(turn_arr[i]) if np.isfinite(turn_arr[i]) else None
                    c = cost_pct(fm, position_eur, turn_eur, mkt, sig.side, days, partial, rate)
                    x_i = min(len(idx) - 1, i + 1 + days)
                    at_open = reason not in INTRADAY_EXITS and i + 1 + days < len(idx) - 1
                    bench_ret = bench_return(bc, bo, idx[i + 1], idx[x_i], sig.side, exit_at_open=at_open)
                    sp = fees.spread_pct(turn_eur, mkt)
                    results.append(TradeResult(tk, sig.setup, sig.side, hz, d, days, gross * 100,
                                               gross * 100 - c, reason, c, bench_ret, float(sig.score), mkt, sp,
                                               idx[i + 1], idx[min(len(idx) - 1, i + 1 + days)],
                                               float(df["Open"].iat[i + 1]), sig.horizon, exit_at_open=at_open))
        if progress:
            progress(1)
    return results


def select_top(results: list[TradeResult], max_positions: int = 2) -> list[TradeResult]:
    """Nur die Trades, die man real nehmen würde: je Horizont höchstens `max_positions` gleichzeitig offen,
    an jedem Tag mit freiem Platz die Signale mit dem höchsten Score zuerst (ein Signal je Aktie).

    Prüft den Einwand "man nimmt ja nicht jeden Trade": Ist die Auswahl nach Score besser als der Schnitt?
    Haltedauer in Handelstagen wird mit 1,45 in Kalendertage umgerechnet (wie im Journal).
    """
    out: list[TradeResult] = []
    by_hz: dict[str, list[TradeResult]] = {}
    for r in results:
        by_hz.setdefault(r.horizon, []).append(r)
    for hz, rs in by_hz.items():
        by_day: dict[pd.Timestamp, list[TradeResult]] = {}
        for r in rs:
            by_day.setdefault(pd.Timestamp(r.entry_date), []).append(r)
        open_until: list[pd.Timestamp] = []
        for d in sorted(by_day):
            open_until = [x for x in open_until if x > d]
            free = max_positions - len(open_until)
            if free <= 0:
                continue
            seen: set[str] = set()
            for r in sorted(by_day[d], key=lambda x: -(x.score if np.isfinite(x.score) else -1e9)):
                if r.ticker in seen:
                    continue
                seen.add(r.ticker)
                out.append(r)
                open_until.append(d + pd.Timedelta(days=int(r.days * 1.45) + 1))
                free -= 1
                if free <= 0:
                    break
    return out


def rsi_blocked(row, sig) -> bool:
    """Standardregel: überkaufte Ausbrüche (RSI14 > rsi_block_level) nicht kaufen (Short gespiegelt)."""
    ent = config.settings().get("entry", {})
    if sig.setup not in (ent.get("rsi_block_setups") or []):
        return False
    lvl = float(ent.get("rsi_block_level", 80))
    r = row.get("rsi14", np.nan)
    return bool(np.isfinite(r) and (r > lvl if sig.side == "long" else r < 100 - lvl))


def timing_ok(row, side: str, mode: str) -> bool:
    """Zusatzfilter aus RSI/MACD (nur für A/B-Tests und als Anzeige, nicht im Standard-Ranking)."""
    hist, rsi14 = row.get("macd_hist", np.nan), row.get("rsi14", np.nan)
    long = side == "long"
    if mode in ("macd", "beide") and np.isfinite(hist) and (hist <= 0 if long else hist >= 0):
        return False
    if mode in ("rsi", "beide") and np.isfinite(rsi14) and (rsi14 > 80 if long else rsi14 < 20):
        return False
    return True


def month_means(values, dates) -> pd.Series:
    """Mittel je Einstiegsmonat (die Beobachtungen für den t-Wert mit Monats-Clustern)."""
    s = pd.Series(np.asarray(values, dtype=float), index=pd.to_datetime(pd.Series(list(dates)))).dropna()
    if s.empty:
        return pd.Series(dtype=float)
    return s.groupby(s.index.to_period("M")).mean()


def t_cluster(values, dates) -> tuple[float, int]:
    """t-Wert mit Monats-Clustern: erst die Werte je Einstiegsmonat mitteln, dann t über die Monatsmittel
    (wie runde15.alpha_t / runde19._tclust). Gleichzeitig laufende Trades teilen Markt- und Faktorbewegungen und
    sind keine unabhängigen Beobachtungen; der t-Wert je Trade wäre dann zu groß (Prüfer-Fund 5: ohne echten
    Effekt |t| > 3 in rund jedem dritten Lauf statt 0,3 %).

    Gibt (t, Zahl der Monate) zurück; t = nan bei weniger als 3 Monaten oder ohne Streuung."""
    m = month_means(values, dates)
    n = len(m)
    sd = float(m.std(ddof=1)) if n > 1 else 0.0
    if n < 3 or not np.isfinite(sd) or sd <= 0:
        return float("nan"), n
    return float(m.mean() / (sd / math.sqrt(n))), n


def t_newey_west(values, dates, haltetage: float) -> tuple[float, int]:
    """t-Wert der Monatsmittel wie t_cluster, der Standardfehler aber nach Newey-West (1987, Bartlett-Gewichte).

    t_cluster behandelt die Einstiegsmonate als unabhängig. Trades, die im Schnitt 100 Handelstage laufen, teilen mit
    den Trades der nächsten Monate aber dieselbe Marktbewegung; ohne echten Effekt lag |t| dann in 14 bis 24 % statt in
    5 % der Fälle über 2 (Prüfung 24. 12. 2026). Verzögerungen: mittlere Haltedauer in Monaten (haltetage / 21,
    aufgerundet) + 1. Auch damit bleiben 10 bis 12 %, der Wert ist also weiter eher zu groß als zu klein
    (docs/experimente.md, Runde 34). Monate ohne Einstieg tragen nichts bei, zählen aber als Abstand.

    Gibt (t, Zahl der Monate) zurück; t = nan bei weniger als 3 Monaten oder ohne Streuung."""
    m = month_means(values, dates)
    n = len(m)
    if n < 3 or not np.isfinite(haltetage):
        return float("nan"), n
    lags = math.ceil(max(float(haltetage), 0.0) / 21) + 1
    u = (m - m.mean()).reindex(pd.period_range(m.index.min(), m.index.max(), freq="M")).fillna(0.0).to_numpy()
    s = float(u @ u)
    if s <= 1e-18:
        return float("nan"), n
    for k in range(1, min(lags, len(u) - 1) + 1):
        s += 2 * (1 - k / (lags + 1)) * float(u[k:] @ u[:-k])
    if s <= 1e-18:
        return float("nan"), n
    return float(m.mean() / (math.sqrt(s * n / (n - 1)) / n)), n


def t_naive(values) -> float:
    """Bisheriger t-Wert je Trade (jeder Trade eine unabhängige Beobachtung); nur noch zum Vergleich."""
    x = pd.Series(np.asarray(values, dtype=float)).dropna()
    sd = float(x.std(ddof=1)) if len(x) > 1 else 0.0
    return float(x.mean() / (sd / math.sqrt(len(x)))) if len(x) > 1 and sd > 0 else 0.0


def deflated_sharpe(sr: float, n_obs: int, skew: float, kurt: float, sr_trials: list[float],
                    same_basis: bool = False) -> float:
    """Deflated Sharpe Ratio (Bailey & López de Prado 2014): Wahrscheinlichkeit, dass die echte Sharpe Ratio
    > 0 ist, nachdem für die Zahl der getesteten Varianten (N) und nicht-normale Renditen korrigiert wurde.

    SR0 = sqrt(V) · …  mit V = 1/(T−1) (Null-Varianz) bzw. Var[SR_trials] bei vergleichbaren Trials;
    SR0 = sqrt(V) · ((1−γ)·Φ⁻¹(1−1/N) + γ·Φ⁻¹(1−1/(N·e))),  γ ≈ 0,5772 (Euler-Mascheroni)
    DSR = Φ( (SR − SR0)·sqrt(T−1) / sqrt(1 − skew·SR + (kurt−1)/4·SR²) )
    """
    nd = NormalDist()
    n_trials = max(len(sr_trials), 1)
    if n_obs < 3:
        return 0.0
    if n_trials > 1:
        # Varianz der SR-Schätzer unter der Nullhypothese (≈ 1/(T−1)). Die Streuung der beobachteten
        # Trial-Sharpes taugt hier nicht: die Trials mischen Long/Short und 8- bis 70-Tage-Trades, deren
        # Je-Trade-Sharpes nicht vergleichbar sind; das blähte SR0 auf und drückte die DSR immer auf 0.
        var = 1.0 / (n_obs - 1)
        if same_basis:  # Trials auf gleicher Basis (z. B. Varianten eines Setups): echte Streuung, mind. Null-Varianz
            var = max(float(np.var(sr_trials, ddof=1)), var)
        g = 0.5772156649
        sr0 = math.sqrt(var) * ((1 - g) * nd.inv_cdf(1 - 1 / n_trials) + g * nd.inv_cdf(1 - 1 / (n_trials * math.e)))
    else:
        sr0 = 0.0
    denom = 1 - skew * sr + (kurt - 1) / 4 * sr ** 2
    if denom <= 0:
        return 0.0
    return float(nd.cdf((sr - sr0) * math.sqrt(n_obs - 1) / math.sqrt(denom)))


def stats(results: list[TradeResult], oos_frac: float = 0.3) -> pd.DataFrame:
    """Kennzahlen je Setup/Horizont nach dem Backtest-Protokoll der Recherche.

    - t-Statistik mit Monats-Clustern (t_cluster; Harvey/Liu/Zhu: erst t > 3 gilt als belastbar),
      t_stat_naiv = alter t-Wert je Trade zum Vergleich
    - Deflated Sharpe Ratio mit ehrlichem N (alle getesteten Setup/Horizont-Kombinationen), gerechnet auf den
      Monatsmitteln mit effektivem n = Zahl der Einstiegsmonate (statt Zahl der Trades)
    - Mindestzahl Trades n ≥ 9·(sd/Ø)² (eigene Ableitung: t ≈ 3)
    - Alpha = Ø (Rendite − Indexrendite im selben Zeitraum), vor Kosten, meist gegen einen Kursindex ohne Dividenden
    - alpha_div_pct / t_alpha = dasselbe nach Kosten gegen den Index-ETF mit Dividenden (vergleichsindex.py), t nach
      Newey-West; None, wenn die Vergleichsreihe fehlt. alpha_trades = Trades mit Vergleichsreihe
    - Netto bei doppelten Kosten (Kostensensitivität)
    - positive Kalenderjahre (Stabilität über die Zeit), letzte 30 % als Out-of-Sample-Kontrolle
    - Ø Gewinn / Ø Verlust für die Kelly-Obergrenze
    """
    if not results:
        return pd.DataFrame()
    df = pd.DataFrame([r.__dict__ for r in results])
    cut = df["entry_date"].quantile(1 - oos_frac)
    groups = list(df.groupby(["setup", "side", "horizon"]))
    sharpes, msharpes, months = [], [], []
    for _, g in groups:
        sd = g["net_pct"].std(ddof=1)
        sharpes.append(float(g["net_pct"].mean() / sd) if len(g) > 1 and sd > 0 else 0.0)
        m = month_means(g["net_pct"], g["entry_date"])
        msd = m.std(ddof=1) if len(m) > 1 else 0.0
        months.append(m)
        msharpes.append(float(m.mean() / msd) if len(m) > 1 and msd > 0 else 0.0)
    rows = []
    for ((setup, side, hz), g), sr, msr, m in zip(groups, sharpes, msharpes, months):
        net = g["net_pct"]
        sd = net.std(ddof=1)
        mean = float(net.mean())
        t, n_months = t_cluster(net, g["entry_date"])
        t = t if np.isfinite(t) else 0.0
        oos = g[g["entry_date"] >= cut]["net_pct"]
        years = g.groupby(g["entry_date"].dt.year)["net_pct"].mean()
        wins, losses = net[net > 0], net[net <= 0]
        mskew = float(m.skew()) if len(m) > 2 else 0.0
        mkurt = float(m.kurt()) + 3 if len(m) > 3 else 3.0
        n_min = 9 * (sd / mean) ** 2 if mean and np.isfinite(sd) else float("inf")
        vgl = g[g["bench_div_pct"].notna()]
        alpha = vgl["net_pct"] - vgl["bench_div_pct"]
        t_a, _ = t_newey_west(alpha, vgl["entry_date"], float(vgl["days"].mean())) if len(vgl) else (float("nan"), 0)
        rows.append({
            "setup": setup, "side": side, "horizon": hz, "trades": len(g),
            "win_rate": round(float((net > 0).mean() * 100), 1),
            "avg_gross_pct": round(float(g["gross_pct"].mean()), 2),
            "avg_net_pct": round(mean, 2), "median_net_pct": round(float(net.median()), 2),
            "t_stat": round(t, 2), "t_stat_naiv": round(t_naive(net), 2), "months": n_months,
            "avg_days": round(float(g["days"].mean()), 1),
            "oos_trades": len(oos), "oos_avg_net_pct": round(float(oos.mean()), 2) if len(oos) else None,
            "first_date": str(g["entry_date"].min().date()), "last_date": str(g["entry_date"].max().date()),
            "alpha_pct": round(float((g["gross_pct"] - g["bench_pct"]).mean()), 2),
            "alpha_div_pct": round(float(alpha.mean()), 2) if len(vgl) else None,
            "t_alpha": round(t_a, 2) if np.isfinite(t_a) else None, "alpha_trades": len(vgl),
            "net_2x_pct": round(float((g["gross_pct"] - 2 * g["cost_pct"]).mean()), 2),
            "sharpe": round(sr, 3),
            "dsr": round(deflated_sharpe(msr, n_months, mskew, mkurt, msharpes), 3),
            "n_min": round(min(n_min, 1e7), 0),
            "pos_years": f"{int((years > 0).sum())}/{len(years)}",
            "avg_win_pct": round(float(wins.mean()), 2) if len(wins) else 0.0,
            "avg_loss_pct": round(float(-losses.mean()), 2) if len(losses) else 0.0,
        })
    return pd.DataFrame(rows).sort_values(["side", "setup", "horizon"])


def robust(r: dict) -> bool:
    """Annahmekriterien: positiv, t ≥ 3 (mit Monats-Clustern), DSR > 0,95, genug Trades, Mehrheit der Jahre positiv, OOS positiv."""
    try:
        pos, total = (int(x) for x in str(r.get("pos_years") or "0/0").split("/"))
    except ValueError:
        pos, total = 0, 0
    return (r["avg_net_pct"] > 0 and r["t_stat"] >= 3 and (r.get("dsr") or 0) > 0.95
            and r["trades"] >= max(100, r.get("n_min") or 0) and (total == 0 or pos * 2 > total)
            and (r.get("oos_avg_net_pct") is None or r["oos_avg_net_pct"] > 0))


INDEX_MIN_ANTEIL = 0.9   # so viele Trades müssen eine Vergleichsreihe haben, sonst kein Urteil (Runde 34)


def gegen_index(r: dict) -> str:
    """Verdient das Setup mehr als der Index-ETF mit Dividenden? „ja“, „nicht belegt“ oder „keine Daten“.

    Getrennt von robust(): „robust“ heißt nach Kosten verlässlich im Plus, und das gelingt in einem steigenden Markt
    auch Zufallskäufen. Schwelle t ≥ 2 wie bei den Markt-Etiketten. Reine Anzeige, ändert weder Score noch Auswahl."""
    a, t, n = r.get("alpha_div_pct"), r.get("t_alpha"), r.get("alpha_trades") or 0
    if a is None or t is None or not n or n < INDEX_MIN_ANTEIL * (r.get("trades") or 0):
        return "keine Daten"
    return "ja" if a > 0 and t >= 2 else "nicht belegt"


_STAT_COLS = ["setup", "side", "horizon", "broker", "trades", "win_rate", "avg_net_pct", "median_net_pct", "t_stat",
              "avg_days", "oos_trades", "oos_avg_net_pct", "first_date", "last_date", "computed", "avg_gross_pct",
              "alpha_pct", "dsr", "n_min", "pos_years", "avg_win_pct", "avg_loss_pct", "net_2x_pct", "sharpe",
              "alpha_div_pct", "t_alpha", "alpha_trades"]


def save_stats(conn: sqlite3.Connection, table: pd.DataFrame, broker_key: str) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute("DELETE FROM backtest_stats WHERE broker=?", (broker_key,))
    for r in table.to_dict("records"):
        r = {**r, "broker": broker_key, "computed": now}
        sql.upsert(conn, "backtest_stats", [r.get(c) for c in _STAT_COLS], _STAT_COLS)
    conn.commit()


_REQUIRED = ("setup", "side", "horizon", "trades", "avg_net_pct", "t_stat")


def stats_from_export(doc, broker_key: str) -> list[dict]:
    """Trefferquoten aus einem Datenstand lesen: snapshot.json oder public.json (je Profil ein Feld 'backtest',
    so wie /api/backtest sie liefert) oder eine bloße Liste solcher Zeilen. Nur Zeilen mit passendem Broker-Tarif
    (z. B. 'tr:bestpreis'), jede Kombination Setup, Seite, Horizont einmal."""
    if isinstance(doc, list):
        groups = [doc]
    elif isinstance(doc, dict) and isinstance(doc.get("profiles"), dict):
        groups = [p.get("backtest") or [] for p in doc["profiles"].values() if isinstance(p, dict)]
    elif isinstance(doc, dict):
        groups = [doc.get("backtest") or []]
    else:
        groups = []
    seen: dict[tuple, dict] = {}
    for rows in groups:
        for r in rows if isinstance(rows, list) else []:
            if not isinstance(r, dict) or r.get("broker") != broker_key or any(r.get(k) is None for k in _REQUIRED):
                continue
            key = (r["setup"], r["side"], r["horizon"])
            # mehrere Profile mit gleichem Tarif: den jüngsten Lauf nehmen
            if key not in seen or str(r.get("computed") or "") > str(seen[key].get("computed") or ""):
                seen[key] = r
    return list(seen.values())


def import_stats(conn: sqlite3.Connection, rows: list[dict], broker_key: str) -> int:
    """Übernommene Trefferquoten (stats_from_export) speichern wie save_stats, mit dem Rechendatum des Originals.
    Ersetzt die bisherigen Zeilen dieses Tarifs. Ohne Zeilen bleibt alles unverändert."""
    if not rows:
        return 0
    conn.execute("DELETE FROM backtest_stats WHERE broker=?", (broker_key,))
    for r in rows:
        r = {**r, "broker": broker_key}
        sql.upsert(conn, "backtest_stats", [r.get(c) for c in _STAT_COLS], _STAT_COLS)
    conn.commit()
    return len(rows)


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

