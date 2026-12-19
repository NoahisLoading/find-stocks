"""Annuitätendarlehen mit Zinsbindung und Anschlusszins (monatlich gerechnet).

Der Zinssatz gilt als Nominalzins p. a., monatlich zinst Zins/12. Die Rate ist über die ganze Laufzeit
gleich, nach der Zinsbindung wird sie bei neuem Zins neu berechnet (Restschuld, Restlaufzeit).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Monat:
    nr: int            # 1-basiert
    zins: float
    tilgung: float
    rest: float        # Restschuld nach der Zahlung


def rate(betrag: float, zins_pa: float, monate: int) -> float:
    """Monatsrate (Annuität) für `betrag` über `monate` Monate."""
    if monate <= 0:
        raise ValueError("Laufzeit muss positiv sein")
    r = zins_pa / 12
    if betrag <= 0:
        return 0.0
    if r == 0:
        return betrag / monate
    return betrag * r / (1 - (1 + r) ** -monate)


def rate_aus_tilgung(betrag: float, zins_pa: float, tilgung_pa: float) -> float:
    """Übliche Bankangabe: anfängliche Tilgung in % p. a. -> feste Monatsrate."""
    return betrag * (zins_pa + tilgung_pa) / 12


def plan(betrag: float, zins_pa: float, monatsrate: float, monate: int,
         bindung_monate: int | None = None, anschluss_zins_pa: float | None = None) -> list[Monat]:
    """Tilgungsplan. Nach `bindung_monate` gilt `anschluss_zins_pa`, die Rate wird für die Restlaufzeit
    neu gesetzt (Laufzeit `monate` bleibt das Ziel). Endet früher, sobald die Schuld getilgt ist."""
    rest = betrag
    z = zins_pa
    r = monatsrate
    out: list[Monat] = []
    for n in range(1, monate + 1):
        if rest <= 1e-9:
            break
        if bindung_monate is not None and n == bindung_monate + 1 and anschluss_zins_pa is not None:
            z = anschluss_zins_pa
            r = rate(rest, z, monate - bindung_monate)
        zins = rest * z / 12
        tilg = min(rest, max(r - zins, 0.0))
        rest -= tilg
        out.append(Monat(n, zins, tilg, rest))
    return out


def restschuld(betrag: float, zins_pa: float, monatsrate: float, nach_monaten: int) -> float:
    p = plan(betrag, zins_pa, monatsrate, nach_monaten)
    return p[-1].rest if p else betrag
