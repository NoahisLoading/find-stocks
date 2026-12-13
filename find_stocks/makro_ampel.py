"""Makro-Ampel „Wachstum + Trend“ für den ETF-Kern (Runde 11, Teil A, docs/experimente.md).

Regel (vorab festgelegt, als einzige von 7 Makro-Regeln bestanden, auch mit damals veröffentlichten Daten):
  Risiko aus, wenn die US-Arbeitslosenquote über ihrem 12-Monats-Schnitt liegt UND der S&P 500 unter seiner
  200-Tage-Linie. Sonst Risiko an. Im Test einmal im Monat geprüft.

Nur Anzeige und Hinweis, kein automatischer Verkauf: Der Vorteil im Test kommt aus den zwei langen Bärenmärkten
2000–2002 und 2008. In schnellen Crashs (2020) reagiert sie zu spät und kostet Rendite; seit 2016 lag sie hinter
Kaufen und Halten. Die übrigen Makrodaten (Zinskurve, Kreditaufschlag, Sahm-Regel, Inflation) werden nur gezeigt;
als Ampel allein haben sie im Test nicht geschützt.
"""
from __future__ import annotations

import sqlite3

import pandas as pd

from . import macro_eu

EVIDENCE = ("Test 1990–2026 (S&P 500, nach Kosten und Steuern): größter Rückgang −35 % statt −55 %, Rendite "
            "9,4 % statt 10,1 % pro Jahr. Der Schutz kam aus 2000–2002 und 2008; 2020 kam sie zu spät, seit 2016 "
            "kostete sie Rendite. Welt-ETF in Euro 2008–2026: Rendite gleich (8,3 %), größter Rückgang −33 % statt "
            "−44 %; 2016–2026 nur 7,5 % statt 10,1 % pro Jahr bei gleichem Rückgang (−33 %). Im Test wurde einmal "
            "im Monat entschieden, nicht täglich.")


def _close(conn: sqlite3.Connection, ticker: str) -> pd.Series:
    df = pd.read_sql_query("SELECT date, close FROM prices WHERE ticker=? ORDER BY date", conn, params=[ticker],
                           parse_dates=["date"])
    return df.set_index("date")["close"].dropna() if not df.empty else pd.Series(dtype=float)


def state(conn: sqlite3.Connection, index_ticker: str = "SPY") -> dict:
    u = macro_eu.series(conn, "FRED:UNRATE")
    px = _close(conn, index_ticker)
    out: dict = {"available": len(u) >= 12 and len(px) >= 200, "evidence": EVIDENCE}
    if out["available"]:
        ma = float(px.iloc[-200:].mean())
        u_mean = float(u.iloc[-12:].mean())
        out.update({
            "unrate": float(u.iloc[-1]), "unrate_month": u.index[-1].strftime("%Y-%m"), "unrate_mean12": u_mean,
            "unrate_rising": bool(u.iloc[-1] > u_mean),
            "index_close": float(px.iloc[-1]), "index_ma200": ma, "index_below": bool(px.iloc[-1] < ma),
        })
        out["risk_off"] = out["unrate_rising"] and out["index_below"]
        out["text"] = ("Risiko aus: Arbeitslosigkeit steigt und der S&P 500 liegt unter seiner 200-Tage-Linie"
                       if out["risk_off"] else
                       "Risiko an" + (" (Arbeitslosigkeit steigt, Kurs noch über der 200-Tage-Linie)"
                                      if out["unrate_rising"] else
                                      " (Kurs unter der 200-Tage-Linie, Arbeitsmarkt stabil)"
                                      if out["index_below"] else ""))
    # Nur zur Information (in Runde 11 allein kein Schutz)
    sahm = macro_eu.series(conn, "FRED:SAHMREALTIME")
    baa = macro_eu.series(conn, "FRED:BAA10Y")
    curve = macro_eu.series(conn, "FRED:T10Y3M")
    out["info"] = {
        "sahm": float(sahm.iloc[-1]) if len(sahm) else None,
        "baa": float(baa.iloc[-1]) if len(baa) else None,
        "baa_vs_1y": float(baa.iloc[-1] - baa.iloc[-252:].mean()) if len(baa) > 200 else None,
        "curve": float(curve.iloc[-1]) if len(curve) else None,
    }
    return out
