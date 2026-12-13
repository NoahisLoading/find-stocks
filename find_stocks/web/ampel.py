"""Technik-Ampel im Steckbrief: sieben einfache Lampen aus den echten Tageskursen.

Beschreibt den Kurszustand, ist kein Kaufsignal. Die Schwellen folgen dem, was der Scanner selbst nutzt:
Trend über MA200, 12-1-Momentum, Nähe zum 52-Wochen-Hoch, Schwankung (ATR) und die RSI-80-Sperre bei Ausbrüchen.
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .. import config, data, indicators, markets, universe

GREEN, ORANGE, RED = "green", "orange", "red"


def _v(s: pd.Series):
    if s is None or s.empty:
        return None
    x = s.iloc[-1]
    return float(x) if x is not None and np.isfinite(x) else None


def _de(v: float, d: int = 1) -> str:
    return f"{v:,.{d}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def lights(f: pd.DataFrame, bench: pd.DataFrame | None) -> list[dict]:
    """Lampen aus den Indikator-Spalten (indicators.features). Fehlt ein Wert, fällt die Lampe weg."""
    out: list[dict] = []
    close, ma50, ma200 = _v(f["close"]), _v(f["ma50"]), _v(f["ma200"])
    if close is not None and ma200 is not None and ma50 is not None:
        above, cross = close > ma200, ma50 > ma200
        col = GREEN if above and cross else (ORANGE if above or cross else RED)
        txt = ("Kurs und MA50 über MA200" if col == GREEN else
               "Kurs über MA200, MA50 noch darunter" if above else
               "Kurs unter MA200, MA50 noch darüber" if cross else "Kurs und MA50 unter MA200")
        out.append({"key": "trend", "label": "Trend", "color": col, "value": f"{_de((close / ma200 - 1) * 100)} % zu MA200",
                    "text": txt})
    mom = _v(f["mom_12_1"])
    if mom is not None:
        col = GREEN if mom > 0.10 else (ORANGE if mom >= 0 else RED)
        out.append({"key": "momentum", "label": "Momentum 12-1", "color": col, "value": f"{'+' if mom > 0 else ''}{_de(mom * 100)} %",
                    "text": "Kursplus der letzten 12 Monate ohne den letzten Monat"})
        if bench is not None and not bench.empty:
            bm = _v(bench["mom_12_1"])
            if bm is not None:
                d = (mom - bm) * 100
                col = GREEN if d > 5 else (ORANGE if d >= -5 else RED)
                out.append({"key": "relative", "label": "Stärke zum Markt", "color": col,
                            "value": f"{'+' if d > 0 else ''}{_de(d)} Pkt.", "text": "Momentum 12-1 minus Index"})
    nh = _v(f["near_high"])
    if nh is not None:
        below = (1 - nh) * 100
        col = GREEN if below <= 10 else (ORANGE if below <= 25 else RED)
        out.append({"key": "high", "label": "52-Wochen-Hoch", "color": col, "value": f"{_de(below)} % darunter",
                    "text": "Nah am Hoch ist im Backtest besser als weit darunter"})
    atr = _v(f["atr_pct"])
    if atr is not None:
        col = GREEN if atr <= 2.5 else (ORANGE if atr <= 4.5 else RED)
        out.append({"key": "vola", "label": "Schwankung", "color": col, "value": f"{_de(atr)} % am Tag",
                    "text": "ATR 14: je höher, desto weiter muss der Stop weg und desto kleiner die Position"})
    rsi = _v(f["rsi14"])
    if rsi is not None:
        col = RED if rsi > 80 else (ORANGE if rsi > 70 or rsi < 30 else GREEN)
        txt = ("überhitzt, Ausbrüche über 80 kauft der Scanner nicht" if rsi > 80 else
               "heiß gelaufen" if rsi > 70 else "stark gefallen" if rsi < 30 else "normaler Bereich")
        out.append({"key": "rsi", "label": "RSI 14", "color": col, "value": _de(rsi, 0), "text": txt})
    if bench is not None and not bench.empty:
        bc, b200 = _v(bench["close"]), _v(bench["ma200"])
        if bc is not None and b200 is not None:
            out.append({"key": "market", "label": "Gesamtmarkt", "color": GREEN if bc > b200 else RED,
                        "value": f"{_de((bc / b200 - 1) * 100)} % zu MA200",
                        "text": "Index über MA200" if bc > b200 else "Index unter MA200"})
    return out


def payload(conn: sqlite3.Connection, ticker: str) -> dict:
    sec = universe.ensure_security(conn, ticker)
    start = (date.today() - timedelta(days=500)).isoformat()
    df = data.load_prices(conn, sec["ticker"], start)
    if df.empty or len(df) < 60:
        return {"ticker": sec["ticker"], "lights": [], "note": "Zu wenig Kursdaten für die Ampel."}
    f = indicators.features(df)
    mkt = sec.get("market") or "us"
    # Vergleichsindex des Markts (markets.benchmark: settings.yaml, sonst Index des Markts wie ^N225)
    bt = markets.benchmark(mkt) if mkt in markets.MARKETS else (config.settings().get("benchmarks") or {}).get(mkt)
    bench = None
    if bt:
        bdf = data.load_prices(conn, bt, start)
        bench = indicators.features(bdf) if len(bdf) >= 60 else None
    ls = lights(f, bench)
    n = {c: sum(1 for x in ls if x["color"] == c) for c in (GREEN, ORANGE, RED)}
    overall = GREEN if n[RED] == 0 and n[GREEN] >= len(ls) - 1 else (RED if n[RED] >= 3 else ORANGE)
    return {"ticker": sec["ticker"], "date": df.index[-1].strftime("%Y-%m-%d"), "benchmark": bt, "lights": ls,
            "count": n, "overall": overall}
