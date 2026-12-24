"""Eigene Regeln je Profil: welche Ausstiegs-Regeln die App für die Positionen prüft.

Rechtlicher Umbau (Plan „find-stocks rechtlich sicher umbauen“): Die App meldet nur, wenn eine Regel ausgelöst ist,
die der Nutzer selbst eingeschaltet hat. Neue Profile starten ohne aktive Regel (nur der selbst gesetzte Stop wird
geprüft, er liegt ohnehin als Order beim Broker). Profile, die es beim Anlegen dieser Tabelle schon gab, bekommen
einmal die Vorlage, damit sich für sie nichts ändert.

Die Vorlage zeigt die getesteten Werte der App; übernommen wird sie nur durch eigenes Einschalten.
Backtests und das Papier-Profil rufen exits.check_position ohne Regeln auf und rechnen wie bisher.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date

SCHEMA = """CREATE TABLE IF NOT EXISTS user_rules (
    user_id TEXT NOT NULL DEFAULT 'local', profile TEXT NOT NULL, body TEXT NOT NULL, updated TEXT NOT NULL,
    PRIMARY KEY (user_id, profile)
);"""

# Schlüssel, Titel, Erklärung mit Testergebnis. Reihenfolge = Reihenfolge in der App.
RULES = [
    ("ziel", "Eigenes Kursziel", "Meldung, wenn der Kurs ein bei der Position eingetragenes Ziel erreicht: beim ersten "
                                 "Ziel für die Hälfte, beim zweiten für alles. Im mittleren Horizont kostete ein "
                                 "festes Ziel im Test 1,8 % je Trade (Runde 8)."),
    ("nachziehen", "Stop nachziehen", "Der Stop folgt dem Kurs, aber nur in Gewinnrichtung: erst auf den Einstieg, "
                                      "danach mit dem Abstand der Vorlage. Im mittleren Horizont getestet schlechter "
                                      "(Runde 8)."),
    ("trendbruch", "Trendbruch", "Meldung, wenn der Schlusskurs unter der 50-Tage-Linie und unter dem Einstieg liegt. "
                                 "Gilt nur für Horizonte, deren Vorlage das vorsieht. Nicht getestet."),
    ("zeitstop", "Zeitstop", "Meldung nach der Höchstdauer des Horizonts oder wenn die Position nach einer Frist "
                             "keinen Fortschritt zeigt. Nicht einzeln getestet, läuft im Backtest als Teil "
                             "der Standardregel mit."),
    ("halteband", "Halteband", "Meldung, wenn die Aktie bei der Monatsprüfung in der Rangliste unter die Grenze fällt. "
                               "Gilt im mittleren Horizont, getestet mit 60 % (Runde E2)."),
    ("depotlimits", "Depot-Limits beim Kauf", "Sperrt einen eingetragenen Kauf, der Positionszahl, Sektor-Grenze "
                                              "oder Gesamtrisiko bis zu den Stops überschreitet, und fragt bei stark "
                                              "gleichlaufenden Aktien nach. Die Grenzen wachsen mit dem Depot. "
                                              "Nicht getestet, außer der Zahl der Aktien: 5 statt 3 senkten "
                                              "im Backtest den größten Rückgang (Runde 35)."),
]
TEMPLATE = {"ziel": True, "nachziehen": True, "trendbruch": True, "zeitstop": True, "halteband": True,
            "depotlimits": True, "halteband_grenze": None}          # None = Grenze aus der Vorlage des Horizonts
EMPTY = {k: False for k, _t, _x in RULES} | {"halteband_grenze": None}


def ensure(conn: sqlite3.Connection) -> None:
    """Tabelle anlegen. Beim ersten Anlegen bestehende Profile einmal mit der Vorlage füllen."""
    from . import sql
    existed = "user_rules" in sql.tables(conn)
    conn.executescript(SCHEMA)
    if existed:
        return
    from . import mandanten
    mandanten.protect(conn, "user_rules")   # Server: Kunden-Trennung (auf SQLite ohne Wirkung)
    today = date.today().isoformat()
    for (name,) in conn.execute("SELECT name FROM profiles").fetchall():
        conn.execute("INSERT INTO user_rules (profile, body, updated) VALUES (?, ?, ?) "
                     "ON CONFLICT (user_id, profile) DO NOTHING", (name, json.dumps(TEMPLATE), today))
    conn.commit()


# user_id setzt die Datenbank: auf dem Mac 'local' (Standardwert), auf dem Server die Kunden-Nummer der Sitzung
# (mandanten.py, Row-Level-Security). Abfragen filtern deshalb nur nach dem Profil.
def load(conn: sqlite3.Connection, profile: str) -> dict:
    ensure(conn)
    row = conn.execute("SELECT body FROM user_rules WHERE profile=?", (profile,)).fetchone()
    out = dict(EMPTY)
    if row:
        try:
            body = json.loads(row[0])
            # Regeln, die nach dem Speichern dazukamen, stehen nicht im Body: dann gilt der Wert der Vorlage,
            # damit sich für bestehende Profile nichts ändert (neue Profile ohne Zeile bleiben leer).
            out.update({k: body[k] if k in body else TEMPLATE[k] for k in out})
        except ValueError:
            pass
    return out


def save(conn: sqlite3.Connection, profile: str, body: dict) -> dict:
    ensure(conn)
    new = {k: bool(body.get(k)) for k, _t, _x in RULES}
    g = body.get("halteband_grenze")
    if g in (None, ""):
        new["halteband_grenze"] = None
    else:
        try:
            g = float(str(g).replace(",", "."))
        except ValueError:
            raise ValueError("Halteband-Grenze: keine Zahl") from None
        if not 1 <= g <= 99:
            raise ValueError("Halteband-Grenze muss zwischen 1 und 99 % liegen")
        new["halteband_grenze"] = g
    conn.execute("INSERT INTO user_rules (profile, body, updated) VALUES (?,?,?) "
                 "ON CONFLICT (user_id, profile) DO UPDATE SET body=excluded.body, updated=excluded.updated",
                 (profile, json.dumps(new), date.today().isoformat()))
    conn.commit()
    return new


def payload(conn: sqlite3.Connection, profile: str) -> dict:
    return {"rules": load(conn, profile), "catalog": [{"key": k, "title": t, "text": x} for k, t, x in RULES],
            "template": TEMPLATE}
