"""Seite „Prüfung“ unter Aktien-Ideen: Anbindung der Kandidaten-Prüfung an Scan, Jobs und App.

GET liest nur gespeicherte Daten. Yahoo wird ausschließlich im Hintergrund-Job (Knopf „Kennzahlen laden“) und im
Tageslauf gefragt, nie beim Öffnen der Seite.
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime

from .. import ertragsdaten, kandidatenpruefung


def tickers(scan: dict | None) -> list[str]:
    return sorted({c["ticker"] for c in (scan or {}).get("cands", []) if c.get("side") == "long"})


def payload(conn: sqlite3.Connection, scan: dict | None, laden_erlaubt: bool = True, heute: date | None = None) -> dict:
    res = kandidatenpruefung.pruefe(conn, (scan or {}).get("cands", []), heute or date.today())
    return {**res, "pending": scan is None, "scan_time": (scan or {}).get("time"), "laden_erlaubt": laden_erlaubt,
            "protokoll": kandidatenpruefung.protokoll_stand(conn)}


def lade_job(tks: list[str], verbinde, state, quelle: ertragsdaten.Quelle = ertragsdaten.yahoo, **kw) -> None:
    """Kennzahlen laden und Fortschritt im Jobstatus melden. Teilausfälle sind ein Hinweis, kein Fehler."""
    conn = None
    try:
        conn = verbinde()
        r = ertragsdaten.lade(conn, tks, quelle=quelle, fortschritt=lambda i, n: state.set_job(
            step=f"Kennzahlen von Yahoo laden: {i} von {n} Abrufen", progress={"done": i, "total": n}), **kw)
        if r["abbruch"]:
            warnung = f"Abgebrochen: {r['abbruch']}. Nicht geladene Werte bleiben „keine Daten“."
        elif r["fehler"]:
            warnung = f"{r['fehler']} von {r['abrufe']} Abrufen gescheitert, Details je Aktie auf der Seite."
        else:
            warnung = None
        state.set_job(step=f"{r['geladen']} Abrufe gespeichert" if r["abrufe"] or r["fehler"]
                      else "Alles aktuell, kein Abruf nötig", warning=warnung)
    except Exception as exc:  # noqa: BLE001  im Jobstatus anzeigen
        state.set_job(step="Kennzahlen nicht geladen", error=str(exc))
    finally:
        if conn is not None:
            conn.close()
        state.set_job(running=False, progress=None, finished=datetime.now().isoformat(timespec="seconds"))
