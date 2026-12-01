"""Long- und Short-Setups.

Grundlage ist die Forschung zu robusten Effekten nach Kosten:
- Momentum (12-1 und 6-1 Monate) als Rangliste innerhalb des Marktes
- Nähe zum 52-Wochen-Hoch (bzw. -Tief für Short)
- Marktfilter: Long bevorzugt bei Index über MA200, Short nur darunter
- Kurzfristiges Reversal allein verliert nach Kosten, daher nur als Pullback IM Trend
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

SETUPS = {
    # name: (Seite, Standard-Horizont, Beschreibung)
    "momentum_trend": ("long", "mittel", "Momentum-Trend: Top-Momentum nahe 52-Wochen-Hoch"),
    "pullback": ("long", "swing", "Pullback im Aufwärtstrend, dreht wieder hoch"),
    "breakout": ("long", "kurz", "Ausbruch auf 55-Tage-Hoch mit Volumen"),
    "insider_cluster": ("long", "swing", "Mehrere Insider-Käufe (US, Form 4)"),
    "momentum_down": ("short", "mittel", "Abwärts-Momentum nahe 52-Wochen-Tief"),
    "rebound_fail": ("short", "swing", "Erholung im Abwärtstrend scheitert"),
    "breakdown": ("short", "kurz", "Bruch des 55-Tage-Tiefs mit Volumen"),
}


@dataclass
class Signal:
    ticker: str
    setup: str
    side: str
    horizon: str
    score: float
    reasons: list[str] = field(default_factory=list)

    @property
    def description(self) -> str:
        return SETUPS[self.setup][2]


def momentum_score(feats: pd.DataFrame) -> pd.Series:
    """Kombiniertes Momentum (Mittel aus 12-1 und 6-1) als Zeitreihe."""
    return feats[["mom_12_1", "mom_6_1"]].mean(axis=1, skipna=False)


def cross_rank(values: dict[str, float]) -> dict[str, float]:
    """Perzentil-Rang 0..1 innerhalb des Querschnitts (NaN wird ignoriert)."""
    s = pd.Series(values, dtype=float).dropna()
    if s.empty:
        return {}
    return s.rank(pct=True).to_dict()


def _ok(*vals) -> bool:
    return all(v is not None and np.isfinite(v) for v in vals)


def detect_row(ticker: str, cur: pd.Series, prev: pd.Series, mom_rank: float | None, bull: bool,
               allow_short_in_bull: bool = False) -> list[Signal]:
    """Prüft alle Setups für einen Tag. `cur`/`prev` sind Zeilen aus indicators.features()."""
    out: list[Signal] = []
    if mom_rank is None or not _ok(cur["close"], cur["ma50"], cur["ma200"], cur["atr14"]):
        return out
    c = float(cur["close"])
    atr = float(cur["atr14"])
    vol_ratio = float(cur["vol_ratio"]) if _ok(cur["vol_ratio"]) else 1.0
    vol_part = min(vol_ratio / 2.0, 1.0)

    # ---------- Long ----------
    up_trend = c > cur["ma50"] > cur["ma200"]
    near_high = float(cur["near_high"]) if _ok(cur["near_high"]) else 0.0
    long_base = 0.55 * mom_rank + 0.30 * near_high + 0.15 * vol_part
    if bull:
        if mom_rank >= 0.90 and up_trend and near_high >= 0.85:
            out.append(Signal(ticker, "momentum_trend", "long", "mittel", round(100 * long_base, 1),
                              [f"Momentum-Rang {mom_rank:.0%}", f"{near_high:.0%} vom 52W-Hoch", "über MA50 und MA200"]))
        touched = _ok(prev["ma20"]) and (prev["close"] - prev["ma20"]) <= 0.5 * atr
        oversold = _ok(prev["rsi3"]) and prev["rsi3"] < 30
        turning = c > prev["close"]
        if mom_rank >= 0.80 and c > cur["ma200"] and near_high >= 0.80 and (touched or oversold) and turning:
            out.append(Signal(ticker, "pullback", "long", "swing", round(100 * long_base, 1),
                              [f"Momentum-Rang {mom_rank:.0%}", "Rücksetzer an MA20" if touched else "RSI(3) überverkauft",
                               "dreht wieder hoch"]))
        if _ok(cur["high_55"]) and c > cur["high_55"] and vol_ratio >= 1.5 and mom_rank >= 0.70 and c > cur["ma200"]:
            out.append(Signal(ticker, "breakout", "long", "kurz", round(100 * long_base, 1),
                              [f"neues 55-Tage-Hoch", f"Volumen {vol_ratio:.1f}x", f"Momentum-Rang {mom_rank:.0%}"]))

    # ---------- Short ----------
    if not bull or allow_short_in_bull:
        down_trend = c < cur["ma50"] < cur["ma200"]
        near_low = float(cur["near_low"]) if _ok(cur["near_low"]) else 9.0
        inv = 1 - mom_rank
        low_part = max(0.0, 1 - (near_low - 1))  # 1.0 direkt am Tief
        short_base = 0.55 * inv + 0.30 * low_part + 0.15 * vol_part
        strict = 0.05 if (bull and allow_short_in_bull) else 0.10
        if mom_rank <= strict and down_trend and near_low <= 1.15:
            out.append(Signal(ticker, "momentum_down", "short", "mittel", round(100 * short_base, 1),
                              [f"Momentum-Rang {mom_rank:.0%}", f"nahe 52W-Tief", "unter MA50 und MA200"]))
        touched = _ok(prev["ma20"]) and (prev["ma20"] - prev["close"]) <= 0.5 * atr
        overbought = _ok(prev["rsi3"]) and prev["rsi3"] > 70
        turning = c < prev["close"]
        if mom_rank <= 2 * strict and c < cur["ma200"] and (touched or overbought) and turning and down_trend:
            out.append(Signal(ticker, "rebound_fail", "short", "swing", round(100 * short_base, 1),
                              [f"Momentum-Rang {mom_rank:.0%}", "Erholung bis MA20" if touched else "RSI(3) überkauft",
                               "dreht wieder runter"]))
        if _ok(cur["low_55"]) and c < cur["low_55"] and vol_ratio >= 1.5 and mom_rank <= 3 * strict and c < cur["ma200"]:
            out.append(Signal(ticker, "breakdown", "short", "kurz", round(100 * short_base, 1),
                              ["neues 55-Tage-Tief", f"Volumen {vol_ratio:.1f}x", f"Momentum-Rang {mom_rank:.0%}"]))
    return out


def regime(bench_df: pd.DataFrame, ma: int = 200, on: pd.Timestamp | None = None) -> tuple[bool, str]:
    """Marktfilter: Index über seiner 200-Tage-Linie = Bullenmarkt."""
    if bench_df is None or bench_df.empty or len(bench_df) < ma:
        return True, "Marktfilter unbekannt (keine Indexdaten), Long erlaubt"
    close = bench_df["Close"]
    if on is not None:
        close = close[close.index <= on]
    m = close.rolling(ma).mean()
    bull = bool(close.iloc[-1] > m.iloc[-1])
    return bull, f"Index {'über' if bull else 'unter'} MA{ma} ({close.iloc[-1]:.0f} vs {m.iloc[-1]:.0f})"
