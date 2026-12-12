"""Preise und Rabatte für find-stocks als Abo-App (Stand 11. 12. 2026, Noahs Vorgabe 4,99 €/Monat).

Alle Beträge in Cent, inklusive Umsatzsteuer (Stripe: tax_behavior = inclusive, später nicht änderbar).
Eine Preisänderung heißt: Betrag hier ändern, `find-stocks bezahlung einrichten --ausfuehren`. Stripe legt
dann einen neuen Preis an und hängt die Kennung (lookup_key) um; laufende Abos behalten ihren alten Preis.
"""
from __future__ import annotations

from dataclasses import dataclass, field

WAEHRUNG = "eur"
JAHR, MONAT = "jahr", "monat"
INTERVALLE = (JAHR, MONAT)
STRIPE_INTERVALL = {JAHR: "year", MONAT: "month"}

# Untergrenzen (Plan: „darunter wird nichts verkauft“). Nur das Gründer-Vorverkaufsjahr darf auf 29 €.
UNTERGRENZE_JAHR = 3900
UNTERGRENZE_GRUENDER_ERSTES_JAHR = 2900

EMPFEHLUNG_PROBETAGE = 30       # Geworbener: 1 Monat gratis als Probezeit
EMPFEHLUNG_GUTHABEN_MAX_JE_JAHR = 12   # Werber: höchstens 12 Monats-Guthaben je Kalenderjahr
WIDERRUF_TAGE = 14              # Provision und Empfehlungs-Guthaben erst nach Ablauf der Widerrufsfrist
PROVISION_MONATE = 12           # Provision nur auf Rechnungen der ersten 12 Abo-Monate
PROVISION_MINDESTAUSZAHLUNG = 2500
PROVISION_STANDARDSATZ = 0.25


@dataclass(frozen=True)
class Produkt:
    id: str            # feste Stripe-Produkt-ID, damit die Einrichtung wiederholbar ist
    name: str
    beschreibung: str


@dataclass(frozen=True)
class Preis:
    lookup_key: str
    produkt: str
    betrag: int        # Cent, brutto
    intervall: str | None   # None = Einmal-Zahlung
    nur_einladung: bool = False


@dataclass(frozen=True)
class Gutschein:
    """Stripe-Coupon. Je Intervall ein eigener (Jahr: einmal, Monat: 12 Monate), siehe Plan „Rabatte“."""
    id: str
    name: str
    prozent: float
    dauer: str                  # once | repeating | forever
    monate: int | None = None   # nur bei repeating
    intervall: str | None = None   # für welches Abo-Intervall; None = beide
    produkte: tuple[str, ...] = ("fs_plus", "fs_pro")

    def passt(self, p: "Preis") -> bool:
        return p.produkt in self.produkte and p.intervall is not None and self.intervall in (None, p.intervall)


@dataclass(frozen=True)
class Rabatt:
    """Ein Rabatt aus Sicht der Kaufseite: welcher Gutschein bei welchem Intervall."""
    name: str
    gutschein: dict[str, str] = field(default_factory=dict)   # intervall -> Gutschein-ID


PRODUKTE = (
    Produkt("fs_plus", "find-stocks Plus", "Steuer-Lotse, ETF-Spiegel, Journal, Kern-Planung, Jahresbericht"),
    Produkt("fs_pro", "find-stocks Pro", "Plus und eigene Regeln testen, Alarme für eigene Regeln, KI-Erklärungen"),
    Produkt("fs_gruender_vorverkauf", "find-stocks Gründer-Jahr (Vorverkauf)",
            "Erstes Jahr Plus zum Gründerpreis, danach 39 €/Jahr; Geld zurück, falls die App nicht startet"),
)

PREISE = (
    Preis("plus_jahr", "fs_plus", 4900, JAHR),
    Preis("plus_monat", "fs_plus", 499, MONAT),
    Preis("plus_gruender_jahr", "fs_plus", 3900, JAHR, nur_einladung=True),
    Preis("pro_jahr", "fs_pro", 8900, JAHR),      # offen: Noah entscheidet den Pro-Preis
    Preis("pro_monat", "fs_pro", 899, MONAT),
    Preis("gruender_vorverkauf", "fs_gruender_vorverkauf", 2900, None),
)

GUTSCHEINE = (
    Gutschein("studi20", "Studenten −20 %", 20, "forever"),
    Gutschein("aktion20_j", "Aktion −20 % (erstes Jahr)", 20, "once", intervall=JAHR),
    Gutschein("aktion20_m", "Aktion −20 % (erste 12 Monate)", 20, "repeating", 12, intervall=MONAT),
    Gutschein("creator15_j", "Creator-Code −15 % (erstes Jahr)", 15, "once", intervall=JAHR),
    Gutschein("creator15_m", "Creator-Code −15 % (erste 12 Monate)", 15, "repeating", 12, intervall=MONAT),
)

RABATTE = {
    "studenten": Rabatt("Studenten", {JAHR: "studi20", MONAT: "studi20"}),
    "aktion": Rabatt("Aktion", {JAHR: "aktion20_j", MONAT: "aktion20_m"}),
    "creator": Rabatt("Creator-Code", {JAHR: "creator15_j", MONAT: "creator15_m"}),
}


def preis(lookup_key: str) -> Preis:
    for p in PREISE:
        if p.lookup_key == lookup_key:
            return p
    raise KeyError(f"Unbekannter Preis: {lookup_key}")


def gutschein(gid: str) -> Gutschein:
    for g in GUTSCHEINE:
        if g.id == gid:
            return g
    raise KeyError(f"Unbekannter Gutschein: {gid}")


def rabattiert(betrag: int, prozent: float) -> int:
    """Endbetrag in Cent nach Prozent-Rabatt, gerundet wie Stripe (kaufmännisch auf ganze Cent)."""
    from decimal import ROUND_HALF_UP, Decimal
    rabatt = (Decimal(betrag) * Decimal(str(prozent)) / Decimal(100)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return betrag - int(rabatt)


def euro(cent: int) -> str:
    return f"{cent / 100:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


def jahresbetrag(p: Preis, g: Gutschein | None = None) -> int:
    """Was ein Kunde im ersten Jahr zahlt (Monatsabo: 12 Raten), mit optionalem Gutschein."""
    einzel = rabattiert(p.betrag, g.prozent) if g else p.betrag
    return einzel * 12 if p.intervall == MONAT else einzel


def pruefe_untergrenzen() -> list[str]:
    """Verstöße gegen die Untergrenze im Katalog (leer = in Ordnung). Läuft auch im Test."""
    fehler = []
    for p in PREISE:
        if p.intervall is None:
            continue
        if jahresbetrag(p) < UNTERGRENZE_JAHR:
            fehler.append(f"{p.lookup_key}: {euro(jahresbetrag(p))} im Jahr unter {euro(UNTERGRENZE_JAHR)}")
        if p.nur_einladung:
            continue   # Gründer-Preis bekommt keine weiteren Gutscheine (siehe angebot.py)
        for g in GUTSCHEINE:
            if g.passt(p) and jahresbetrag(p, g) < UNTERGRENZE_JAHR:
                fehler.append(f"{p.lookup_key} mit {g.id}: {euro(jahresbetrag(p, g))} im Jahr unter "
                              f"{euro(UNTERGRENZE_JAHR)}")
    if preis("gruender_vorverkauf").betrag < UNTERGRENZE_GRUENDER_ERSTES_JAHR:
        fehler.append("Gründer-Vorverkauf unter der Gründer-Untergrenze")
    return fehler
