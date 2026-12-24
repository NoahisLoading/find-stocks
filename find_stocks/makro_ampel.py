"""Makro-Ampel „Wachstum + Trend“ für den ETF-Kern (Runde 11, Teil A, docs/experimente.md).

Regel (vorab festgelegt, als einzige von 7 Makro-Regeln bestanden, auch mit damals veröffentlichten Daten):
  Risiko aus, wenn die US-Arbeitslosenquote über ihrem 12-Monats-Schnitt liegt UND der S&P 500 unter seiner
  200-Tage-Linie. Sonst Risiko an. Im Test einmal im Monat geprüft; live genauso: entschieden wird am letzten
  Handelstag des Monats (bzw. im ersten Lauf danach), der Zustand gilt bis zum nächsten Monatsende.

Nur Anzeige und Hinweis, kein automatischer Verkauf: Der Vorteil im Test kommt aus den zwei langen Bärenmärkten
2000–2002 und 2008. In schnellen Crashs (2020) reagiert sie zu spät und kostet Rendite; seit 2016 lag sie hinter
Kaufen und Halten. Die übrigen Makrodaten (Zinskurve, Kreditaufschlag, Sahm-Regel, Inflation) werden nur gezeigt;
als Ampel allein haben sie im Test nicht geschützt.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date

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


KV_KEY = "makro_ampel_entscheid"   # gespeicherter Monatsentscheid (app_state, gemeinsam für alle)


def pick_index(conn: sqlite3.Connection) -> str:
    """Runde 11 rechnete mit dem S&P-500-Kursindex ^GSPC. Liegt er nicht mit genug Kursen in der Datenbank,
    nimmt die Ampel SPY (ETF auf denselben Index, 200-Tage-Linie praktisch gleich)."""
    n = conn.execute("SELECT COUNT(*) FROM prices WHERE ticker='^GSPC' AND close IS NOT NULL").fetchone()[0]
    return "^GSPC" if n >= 200 else "SPY"


def decision_bar(px_index: pd.DatetimeIndex, today: date) -> pd.Timestamp | None:
    """Kurstag des gültigen Monatsentscheids: letzter Handelstag des jüngsten abgeschlossenen Monats.

    Ein Monat ist abgeschlossen, wenn sein letzter Börsentag (Mo–Fr) als Kurs vorliegt oder heute schon später ist
    (Feiertag am Monatsende, Lauf ausgefallen: dann entscheidet der erste Lauf danach mit dem letzten Kurs des Monats).
    """
    if not len(px_index):
        return None
    last = px_index[-1]
    month_end = pd.offsets.BMonthEnd().rollforward(last.normalize())
    if last.normalize() >= month_end or pd.Timestamp(today) > month_end:
        return last
    prev = px_index[px_index < last.normalize().replace(day=1)]
    return prev[-1] if len(prev) else None


def _judge(u: pd.Series, px: pd.Series) -> dict | None:
    if len(u) < 12 or len(px) < 200:
        return None
    ma = float(px.iloc[-200:].mean())
    u_mean = float(u.iloc[-12:].mean())
    out = {"unrate": float(u.iloc[-1]), "unrate_month": u.index[-1].strftime("%Y-%m"), "unrate_mean12": u_mean,
           "unrate_rising": bool(u.iloc[-1] > u_mean),
           "index_close": float(px.iloc[-1]), "index_ma200": ma, "index_below": bool(px.iloc[-1] < ma),
           "date": px.index[-1].strftime("%Y-%m-%d")}
    out["risk_off"] = out["unrate_rising"] and out["index_below"]
    return out


def _text(v: dict) -> str:
    if v["risk_off"]:
        return "Warnung: Arbeitslosigkeit steigt und der S&P 500 liegt unter seiner 200-Tage-Linie"
    if v["unrate_rising"]:
        return "Keine Warnung (Arbeitslosigkeit steigt, Kurs noch über der 200-Tage-Linie)"
    if v["index_below"]:
        return "Keine Warnung (Kurs unter der 200-Tage-Linie, Arbeitsmarkt stabil)"
    return "Keine Warnung"


def _saved(conn: sqlite3.Connection) -> dict | None:
    from . import sql
    if "app_state" not in sql.tables(conn):   # Tabelle legt der Server an
        return None
    r = conn.execute("SELECT value FROM app_state WHERE key=?", (KV_KEY,)).fetchone()
    if not r:
        return None
    try:
        return json.loads(r["value"])
    except (TypeError, ValueError):
        return None


def remember(conn: sqlite3.Connection, st: dict) -> None:
    """Monatsentscheid festhalten: bis zum nächsten Monatsende gilt er, auch wenn danach neue Arbeitsmarktzahlen
    oder Kurse eintreffen (wie im Test: einmal im Monat entschieden)."""
    if not st.get("available") or not st.get("decided_on"):
        return
    keep = {k: st[k] for k in ("decided_on", "risk_off", "unrate", "unrate_month", "unrate_mean12", "unrate_rising",
                               "index_close", "index_ma200", "index_below", "index_ticker")}
    from . import sql
    sql.upsert(conn, "app_state", (KV_KEY, json.dumps(keep)))
    conn.commit()


def state(conn: sqlite3.Connection, index_ticker: str | None = None, today: date | None = None) -> dict:
    """Signal = Monatsentscheid (letzter Handelstag des Vormonats bzw. dieses Monats, gehalten bis zum nächsten
    Monatsende). Der heutige Tageswert steht nur zur Information unter "today"."""
    today = today or date.today()
    tk = index_ticker or pick_index(conn)
    u = macro_eu.series(conn, "FRED:UNRATE").dropna()
    px = _close(conn, tk)
    out: dict = {"available": False, "evidence": EVIDENCE, "index_ticker": tk}
    bar = decision_bar(px.index, today)
    dec = None
    if bar is not None:
        saved = _saved(conn)
        if saved and saved.get("decided_on") == bar.strftime("%Y-%m-%d"):
            dec = saved   # schon entschieden: nicht mit später eingetroffenen Daten neu rechnen
        else:
            dec = _judge(u[u.index <= bar] if len(u) else u, px[px.index <= bar])
            if dec:
                dec["decided_on"] = dec.pop("date")
                dec["index_ticker"] = tk
    if dec:
        out.update({k: v for k, v in dec.items() if k != "index_ticker"})
        out["available"] = True
        out["decision"] = "monatlich"
        out["text"] = _text(dec)
        out["next_check"] = pd.offsets.BMonthEnd().rollforward(
            pd.Timestamp(out["decided_on"]) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        daily = _judge(u, px)
        if daily:
            daily["text"] = _text(daily)
            out["today"] = daily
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
