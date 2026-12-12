"""Offenlegung zu den Signalen: Ersteller, Methode, Stand und eigene Bestände (Interessenkonflikte).

Die Signale sind für alle gleich und damit keine Anlageberatung, aber womöglich Anlageempfehlungen im Sinne von
Art. 20 MAR. Dazu gehören Angaben, wer sie erstellt, wie sie entstehen, von wann sie sind und ob der Ersteller
die Aktie selbst hält. Welche Profile als Bestand des Erstellers zählen, steht in settings.yaml (offenlegung).
"""
from __future__ import annotations

import sqlite3

from .. import config

METHODE = ("Jedes Signal ist das Ergebnis fester, offengelegter Regeln (Composite-Rang aus Momentum, Nähe zum "
           "52-Wochen-Hoch, Schwankung und Sektor-Trend; Kurs über der 200-Tage-Linie; Stop als Vielfaches der ATR). "
           "Die Regeln wurden an Kursdaten ab 2004 getestet; Ergebnisse und Grenzen stehen unter Screener › Lernen. "
           "Die Liste ist für alle Nutzer gleich und berücksichtigt weder Depot noch Vermögen. Sie ist keine "
           "persönliche Empfehlung. Vergangene Ergebnisse sagen nichts Sicheres über die Zukunft.")


def _cfg() -> dict:
    return config.settings().get("offenlegung") or {}


def ersteller() -> str:
    return str(_cfg().get("ersteller") or "Betreiber dieser App")


def eigenbestand(conn: sqlite3.Connection) -> set[str]:
    """Tickers, die der Ersteller in einem seiner Profile offen hält."""
    names = list(_cfg().get("profile") or [])
    sql = "SELECT DISTINCT ticker FROM positions WHERE open=1"
    if names:
        sql += f" AND profile IN ({','.join('?' * len(names))})"
    return {r[0] for r in conn.execute(sql, names)}


def payload(conn: sqlite3.Connection, scan_time: str | None) -> dict:
    return {"ersteller": ersteller(), "methode": METHODE, "stand": scan_time,
            "konflikte_text": "Hält der Ersteller eine Aktie aus der Liste selbst, steht das beim Signal."}
