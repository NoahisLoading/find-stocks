"""Stop-Loss, Take-Profit, Trailing ATR Stop (Chandelier) und Ausstiegsprüfung.

Der ATR-Multiplikator k wird pro Aktie kalibriert: Wie weit laufen Gewinner-Trades dieser Aktie
typischerweise erst gegen einen (Maximum Adverse Excursion, in ATR gemessen)? Der Stop kommt
knapp jenseits des 95. Perzentils. Die Schätzung wird zum Standardwert des Horizonts gezogen
(Schrumpfung) und auf k_min..k_max begrenzt, damit nichts auf Zufall optimiert wird.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import config


def atr_col(horizon: str) -> str:
    return f"atr{config.horizon(horizon)['atr_period']}"


def calibrate_k(df: pd.DataFrame, feats: pd.DataFrame, horizon: str, side: str = "long",
                step: int = 5) -> tuple[float, int]:
    """Gibt (k, Anzahl Stichproben) zurück."""
    s = config.settings()
    hz = config.horizon(horizon)
    k_default = float(hz["k_default"])
    days = int(hz["max_days"])
    atr = feats[atr_col(horizon)].to_numpy()
    close = df["Close"].to_numpy()
    low = df["Low"].to_numpy()
    high = df["High"].to_numpy()
    ma50 = feats["ma50"].to_numpy()
    ma200 = feats["ma200"].to_numpy()
    maes = []
    for i in range(0, len(df) - days - 1, step):
        if not np.isfinite(atr[i]) or not np.isfinite(ma200[i]) or atr[i] <= 0:
            continue
        if side == "long":
            if not (close[i] > ma50[i] > ma200[i]):
                continue
            win = close[i + days] > close[i]
            mae = (close[i] - low[i + 1:i + days + 1].min()) / atr[i]
        else:
            if not (close[i] < ma50[i] < ma200[i]):
                continue
            win = close[i + days] < close[i]
            mae = (high[i + 1:i + days + 1].max() - close[i]) / atr[i]
        if win:
            maes.append(max(mae, 0.0))
    n = len(maes)
    if n < 10:
        return k_default, n
    k_stock = float(np.percentile(maes, 95)) * 1.05
    w = n / (n + s["k_shrink_n"])
    k = w * k_stock + (1 - w) * k_default
    return round(float(np.clip(k, s["k_min"], s["k_max"])), 2), n


@dataclass
class Levels:
    entry: float
    stop: float
    tp1: float | None
    tp2: float | None
    r: float          # Risiko pro Aktie (Abstand Einstieg - Stop)
    k: float
    atr: float


def initial_levels(entry: float, atr: float, k: float, side: str, horizon: str) -> Levels:
    hz = config.horizon(horizon)
    r = k * atr
    sign = 1 if side == "long" else -1
    stop = entry - sign * r
    tp1 = entry + sign * hz["tp1_r"] * r if hz.get("tp1_r") else None
    tp2 = entry + sign * hz["tp2_r"] * r if hz.get("tp2_r") else None
    return Levels(entry, stop, tp1, tp2, r, k, atr)


def chandelier(extreme: float, atr: float, k: float, side: str) -> float:
    """Trailing-Stop: höchster Kurs seit Einstieg − k·ATR (Short: tiefster Kurs + k·ATR)."""
    return extreme - k * atr if side == "long" else extreme + k * atr


def ratchet(old_stop: float, new_stop: float, side: str) -> float:
    """Stop wird nur in Gewinnrichtung nachgezogen, nie zurück."""
    return max(old_stop, new_stop) if side == "long" else min(old_stop, new_stop)


@dataclass
class ExitCheck:
    action: str          # "halten", "verkaufen", "teilverkauf", "stop_nachziehen"
    reason: str
    new_stop: float | None = None
    price: float | None = None


def check_position(pos: dict, df: pd.DataFrame, feats: pd.DataFrame) -> list[ExitCheck]:
    """Prüft eine offene Position gegen die neuesten Kurse. Kurse in Handelswährung."""
    side = pos["side"]
    horizon = pos["horizon"]
    hz = config.horizon(horizon)
    since = df[df.index >= pd.Timestamp(pos["entry_date"])]
    if since.empty:
        return [ExitCheck("halten", "noch keine neuen Kurse")]
    last = since.iloc[-1]
    f = feats.loc[since.index[-1]]
    atr = float(f[atr_col(horizon)])
    k = float(pos.get("k") or hz["k_default"])
    stop = float(pos["stop"])
    out: list[ExitCheck] = []

    # 1. Stop gerissen?
    if (side == "long" and last["Low"] <= stop) or (side == "short" and last["High"] >= stop):
        fill = min(stop, last["Open"]) if side == "long" else max(stop, last["Open"])
        return [ExitCheck("verkaufen", f"Stop bei {stop:.2f} erreicht", price=float(fill))]

    # 2. Ziele
    tp1, tp2 = pos.get("tp1"), pos.get("tp2")
    hit = (lambda lvl: last["High"] >= lvl) if side == "long" else (lambda lvl: last["Low"] <= lvl)
    if tp2 and hit(tp2):
        return [ExitCheck("verkaufen", f"Ziel 2 bei {tp2:.2f} erreicht", price=float(tp2))]
    if tp1 and not pos.get("tp1_done") and hit(tp1):
        out.append(ExitCheck("teilverkauf", f"Ziel 1 bei {tp1:.2f} erreicht: halbe Position verkaufen",
                             price=float(tp1)))

    # 3. Trailing-Stop und Break-even
    entry = float(pos["entry_price"])
    initial_r = abs(entry - float(pos.get("initial_stop") or stop))
    new_stop = stop
    if side == "long":
        extreme = max(float(pos.get("highest") or entry), float(since["High"].max()))
        if extreme - entry >= initial_r:  # ab +1R: Stop mindestens auf Einstand
            new_stop = ratchet(new_stop, entry, side)
    else:
        extreme = min(float(pos.get("lowest") or entry), float(since["Low"].min()))
        if entry - extreme >= initial_r:
            new_stop = ratchet(new_stop, entry, side)
    if hz.get("trailing") and np.isfinite(atr):
        new_stop = ratchet(new_stop, chandelier(extreme, atr, k, side), side)
    if abs(new_stop - stop) > 1e-9:
        out.append(ExitCheck("stop_nachziehen", f"Stop von {stop:.2f} auf {new_stop:.2f} nachziehen",
                             new_stop=round(float(new_stop), 4)))

    # 4. Trendbruch (nur Swing/Mittel)
    close = float(last["Close"])
    if horizon in ("swing", "mittel") and np.isfinite(f["ma50"]):
        if side == "long" and close < f["ma50"] and close < entry:
            out.append(ExitCheck("verkaufen", "Trend gebrochen: Schluss unter MA50", price=close))
        if side == "short" and close > f["ma50"] and close > entry:
            out.append(ExitCheck("verkaufen", "Trend gebrochen: Schluss über MA50", price=close))

    # 5. Zeitstop
    held = len(since) - 1
    if held >= hz["max_days"]:
        out.append(ExitCheck("verkaufen", f"Zeitstop: {held} Handelstage gehalten (Horizont {hz['max_days']})",
                             price=close))
    if not out:
        out.append(ExitCheck("halten", "alles im Plan"))
    return out
