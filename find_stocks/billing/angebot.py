"""Welcher Preis und welcher Rabatt gilt für einen Kauf? Reine Logik, ohne Stripe.

Regeln aus dem Konfigurationsplan:
- ein Rabatt je Kauf (Code, Studenten oder Aktion); dazu darf nur die Empfehlungs-Probezeit kommen
- Gründer-Preis nur per Einladung, ohne weiteren Rabatt, nur Plus im Jahr
- Creator-Codes nur für Erstkunden
- kein Angebot unter der Untergrenze (katalog.UNTERGRENZE_JAHR)
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from . import katalog as k
from .speicher import ensure_schema


class AngebotFehler(ValueError):
    pass


@dataclass(frozen=True)
class Angebot:
    preis: str                      # lookup_key
    intervall: str
    betrag: int                     # Listenpreis in Cent
    endbetrag: int                  # erste Zahlung nach Rabatt
    gutschein: str | None = None    # Coupon-ID, direkt gesetzt (Studenten, Aktion)
    promo: str | None = None        # Stripe-Aktionscode-ID (Creator), zählt für die Provision
    creator: str | None = None
    probetage: int = 0
    hinweis: str = ""

    @property
    def endbetrag_text(self) -> str:
        return k.euro(self.endbetrag)


CODE_RE = re.compile(r"^[A-Z0-9]{3,20}$")


def normalisiere_code(code: str | None) -> str | None:
    if not code:
        return None
    c = code.strip().upper()
    if not CODE_RE.match(c):
        raise AngebotFehler("Code ungültig: nur Buchstaben und Ziffern, 3 bis 20 Zeichen.")
    return c


def creator_zu_code(conn: sqlite3.Connection, code: str) -> dict | None:
    ensure_schema(conn)
    cur = conn.execute("SELECT code, creator, satz, promo_jahr, promo_monat FROM billing_creator "
                       "WHERE code=? AND aktiv=1", (code,))
    row = cur.fetchone()
    return dict(zip([d[0] for d in cur.description], row)) if row else None


def berechne(conn: sqlite3.Connection | None, produkt: str = "plus", intervall: str = k.JAHR, *,
             code: str | None = None, student: bool = False, aktion: bool = False, gruender: bool = False,
             geworben: bool = False, erstkunde: bool = True) -> Angebot:
    if produkt not in ("plus", "pro"):
        raise AngebotFehler("Produkt muss plus oder pro sein.")
    if intervall not in k.INTERVALLE:
        raise AngebotFehler("Intervall muss jahr oder monat sein.")
    code = normalisiere_code(code)
    gewaehlt = [n for n, an in (("Code", bool(code)), ("Studenten", student), ("Aktion", aktion),
                                ("Gründer", gruender)) if an]
    if len(gewaehlt) > 1:
        raise AngebotFehler(f"Nur ein Rabatt je Kauf ({' und '.join(gewaehlt)} gewählt).")

    probetage = k.EMPFEHLUNG_PROBETAGE if geworben else 0
    if gruender:
        if produkt != "plus" or intervall != k.JAHR:
            raise AngebotFehler("Der Gründer-Preis gilt nur für Plus im Jahresabo.")
        p = k.preis("plus_gruender_jahr")
        # Erstes Jahr ist im Vorverkauf bezahlt: Abo startet mit 365 Tagen Probezeit, danach 39 €.
        return Angebot(p.lookup_key, intervall, p.betrag, 0, probetage=365,
                       hinweis=f"Erstes Jahr bezahlt, danach {k.euro(p.betrag)} im Jahr")

    p = k.preis(f"{produkt}_{intervall}")
    gid = promo = creator = None
    if student:
        gid = k.RABATTE["studenten"].gutschein[intervall]
    elif aktion:
        gid = k.RABATTE["aktion"].gutschein[intervall]
    elif code:
        row = creator_zu_code(conn, code) if conn is not None else None
        if row is None:
            raise AngebotFehler("Diesen Code gibt es nicht (mehr).")
        if not erstkunde:
            raise AngebotFehler("Creator-Codes gelten nur beim ersten Abo.")
        promo = row["promo_jahr"] if intervall == k.JAHR else row["promo_monat"]
        if not promo:
            raise AngebotFehler("Der Code ist in Stripe noch nicht angelegt.")
        gid, creator = k.RABATTE["creator"].gutschein[intervall], row["creator"]

    g = k.gutschein(gid) if gid else None
    if g and not g.passt(p):
        raise AngebotFehler(f"Rabatt {g.name} passt nicht zu {p.lookup_key}.")
    end = k.rabattiert(p.betrag, g.prozent) if g else p.betrag
    if k.jahresbetrag(p, g) < k.UNTERGRENZE_JAHR:   # Schutz, falls der Katalog falsch geändert wird
        raise AngebotFehler("Angebot läge unter der Untergrenze; Katalog prüfen.")
    hinweis = ""
    if g and g.dauer != "forever":
        hinweis = f"Im ersten Jahr, danach {k.euro(p.betrag)} je {'Jahr' if intervall == k.JAHR else 'Monat'}"
    elif g:
        hinweis = "Solange der Studierenden-Nachweis gilt (jährlich neu bestätigen)"
    if probetage:
        hinweis = (hinweis + "; " if hinweis else "") + "erster Monat gratis (Empfehlung)"
    return Angebot(p.lookup_key, intervall, p.betrag, end, gutschein=None if promo else gid, promo=promo,
                   creator=creator, probetage=probetage, hinweis=hinweis)
