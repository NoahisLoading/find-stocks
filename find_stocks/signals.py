"""Long- und Short-Setups.

Grundlage ist die Forschung zu robusten Effekten nach Kosten (siehe factors.py):
- Hauptsignal (2–6 Monate): Composite aus Residual-Momentum, 52W-Hoch, Qualität, Low-Vol, Value,
  Einstieg im obersten Dezil, Halteband bis Top 20 % (Novy-Marx/Velikov: halbiert die Kosten)
- Insider-Cluster-Käufe und Days-to-Cover (Short) als Ereignis-Signale (laut Runde 22/27 nicht belegt)
- Marktfilter: Shorts nur bei Index unter MA200 und nicht in der Erholung nach Bärenmärkten
- Kurzfristiges Reversal allein verliert nach Kosten, daher nur als Pullback IM Trend (Heuristik)
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import config

SETUPS = {
    # name: (Seite, Standard-Horizont, Beschreibung, Evidenz)
    "momentum_trend": ("long", "mittel",
                       "Composite top 10 %: Residual-Momentum, 52W-Hoch, Qualität, Low-Vol, Value",
                       "schwach"),  # Runde 3/9: nur mit heutigen Indexlisten, zeitpunktgenau Alpha je Trade −0,36 %
    "pullback": ("long", "swing", "Rücksetzer im Aufwärtstrend bei Top-Momentum, dreht wieder hoch", "Heuristik"),
    "breakout": ("long", "kurz", "Ausbruch auf neues 52-Wochen-Hoch bei Top-Momentum", "teilweise belegt"),
    "insider_cluster": ("long", "swing", "Mehrere Insider-Käufe (US, Form 4)",
                        "nicht belegt"),  # Runde 27: zeitpunktgenau negativ
    "momentum_down": ("short", "mittel", "Composite unterste 10 % im Abwärtsmarkt (halbe Größe)",
                      "nicht belegt"),  # Runde 11: −8 % je Trade nach Kosten, t −35, in beiden Hälften
    "dtc_short": ("short", "swing", "Hohe Days-to-Cover + negatives Momentum unter MA200",
                  "nicht belegt"),  # Runde 22: keine Short-Regel besteht
    "rebound_fail": ("short", "swing", "Erholung im Abwärtstrend scheitert", "Heuristik"),
    "breakdown": ("short", "kurz", "Bruch des 20-Tage-Tiefs bei negativem Momentum", "Heuristik"),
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

    @property
    def evidence(self) -> str:
        return SETUPS[self.setup][3]


def momentum_score(feats: pd.DataFrame) -> pd.Series:
    """Klassisches Momentum (Mittel aus 12-1 und 6-1) als Zeitreihe (Rückfallebene ohne Residual-Momentum)."""
    return feats[["mom_12_1", "mom_6_1"]].mean(axis=1, skipna=False)


def cross_rank(values: dict[str, float]) -> dict[str, float]:
    """Perzentil-Rang 0..1 innerhalb des Querschnitts (NaN wird ignoriert)."""
    s = pd.Series(values, dtype=float).dropna()
    if s.empty:
        return {}
    return s.rank(pct=True).to_dict()


def _ok(*vals) -> bool:
    return all(v is not None and np.isfinite(v) for v in vals)


def detect_row(ticker: str, cur: pd.Series, prev: pd.Series, ranks, bull: bool,
               allow_short_in_bull: bool = False, extra: dict | None = None) -> list[Signal]:
    """Prüft alle Setups für einen Tag.

    ranks: Zahl (wird für beide Ränge benutzt) oder {"comp": Composite-Rang, "mom": Momentum-Rang}.
    extra: {"rebound": Momentum-Crash-Gefahr, "dtc": Days-to-Cover}
    """
    if isinstance(ranks, dict):
        comp, mom = ranks.get("comp"), ranks.get("mom")
        comp = comp if comp is not None else mom
        mom = mom if mom is not None else comp
    else:
        comp = mom = ranks
    extra = extra or {}
    s = config.settings()
    entry_rank = float(s.get("entry_rank", 0.90))
    out: list[Signal] = []
    if comp is None or mom is None or not _ok(cur["close"], cur["ma50"], cur["ma200"], cur["atr14"]):
        return out
    c = float(cur["close"])
    atr = float(cur["atr14"])
    vol_ratio = float(cur["vol_ratio"]) if _ok(cur["vol_ratio"]) else 1.0
    near_high = float(cur["near_high"]) if _ok(cur["near_high"]) else 0.0
    long_score = round(100 * (0.6 * comp + 0.4 * mom), 1)
    short_score = round(100 * (0.6 * (1 - comp) + 0.4 * (1 - mom)), 1)

    # ---------- Long ----------
    if comp >= entry_rank and c > cur["ma200"]:
        out.append(Signal(ticker, "momentum_trend", "long", "mittel", long_score,
                          [f"Composite-Rang {comp:.0%}", f"Residual-Momentum-Rang {mom:.0%}",
                           f"{near_high:.0%} vom 52W-Hoch"]))
    if bull:
        touched = _ok(prev["ma20"]) and (prev["close"] - prev["ma20"]) <= 0.5 * atr
        oversold = _ok(prev["rsi3"]) and prev["rsi3"] < 30
        turning = c > prev["close"]
        if mom >= 0.80 and c > cur["ma200"] and near_high >= 0.80 and (touched or oversold) and turning:
            out.append(Signal(ticker, "pullback", "long", "swing", long_score,
                              [f"Momentum-Rang {mom:.0%}", "Rücksetzer an MA20" if touched else "RSI(3) überverkauft",
                               "dreht wieder hoch"]))
        prev_high = cur.get("high_252_prev")
        if _ok(prev_high) and c > prev_high and mom >= 0.80 and vol_ratio >= 1.3:
            out.append(Signal(ticker, "breakout", "long", "kurz", long_score,
                              ["neues 52-Wochen-Hoch", f"Volumen {vol_ratio:.1f}x", f"Momentum-Rang {mom:.0%}"]))

    # ---------- Short (nur im Abwärtsmarkt, Daniel/Moskowitz: Shorts crashen in Erholungen) ----------
    if (not bull or allow_short_in_bull) and not extra.get("rebound"):
        strict = 0.05 if bull else 0.10
        if comp <= strict and c < cur["ma200"]:
            out.append(Signal(ticker, "momentum_down", "short", "mittel", short_score,
                              [f"Composite-Rang {comp:.0%}", f"Momentum-Rang {mom:.0%}", "unter MA200"]))
        dtc = extra.get("dtc")
        if _ok(dtc) and s.get("dtc_min", 5) <= dtc <= s.get("dtc_max", 15) and mom <= 0.30 and c < cur["ma200"] \
                and _ok(cur["mom_12_1"]) and cur["mom_12_1"] < 0:
            out.append(Signal(ticker, "dtc_short", "short", "swing", short_score,
                              [f"Days-to-Cover {dtc:.1f}", f"12-1-Momentum {cur['mom_12_1']:.0%}", "unter MA200"]))
        down_trend = c < cur["ma50"] < cur["ma200"]
        touched = _ok(prev["ma20"]) and (prev["ma20"] - prev["close"]) <= 0.5 * atr
        overbought = _ok(prev["rsi3"]) and prev["rsi3"] > 70
        turning = c < prev["close"]
        if mom <= 2 * strict and (touched or overbought) and turning and down_trend:
            out.append(Signal(ticker, "rebound_fail", "short", "swing", short_score,
                              [f"Momentum-Rang {mom:.0%}", "Erholung bis MA20" if touched else "RSI(3) überkauft",
                               "dreht wieder runter"]))
        low20 = cur.get("low_20")
        if _ok(low20) and c < low20 and mom <= 2 * strict and c < cur["ma200"] and vol_ratio >= 1.3:
            out.append(Signal(ticker, "breakdown", "short", "kurz", short_score,
                              ["neues 20-Tage-Tief", f"Volumen {vol_ratio:.1f}x", f"Momentum-Rang {mom:.0%}"]))
    return out


def takeover_pattern(df: pd.DataFrame, lookback: int = 120) -> str | None:
    """Erkennt Übernahmeziele: großer Kurssprung, danach klebt der Kurs am Angebotspreis.

    Momentum ist dann kein Trend mehr, sondern Spread zum Angebot (Merger-Arbitrage).
    """
    cfg = config.settings().get("takeover", {})
    if len(df) < 260:
        return None
    close = df["Close"]
    ret = close.pct_change()
    recent = ret.iloc[-lookback:]
    jump = recent.max()
    if not np.isfinite(jump) or jump * 100 < cfg.get("jump_pct", 15):
        return None
    after = ret.loc[recent.idxmax():].iloc[1:]
    if len(after) < 15:
        return None
    vol_after = after.iloc[-20:].std()
    vol_year = ret.iloc[-260:-lookback].std()
    if vol_year > 0 and vol_after < cfg.get("calm_ratio", 0.35) * vol_year:
        return (f"Übernahme-Muster: Sprung {jump:+.0%} am {recent.idxmax().date()}, seitdem kaum Bewegung "
                "(Kurs hängt vermutlich am Angebotspreis)")
    return None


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
