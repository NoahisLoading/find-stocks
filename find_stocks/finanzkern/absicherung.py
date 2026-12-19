"""Notgroschen und Absicherungsbedarf. Reine Rechnung mit eigenen Zahlen, keine Produkt- oder Anbieterempfehlung.

Notgroschen: monatliche Fixkosten mal gewählte Monate, abzüglich schon vorhandener Rücklage.
Einkommensausfall: was monatlich fehlt, wenn das Einkommen wegfällt und nur die eingetragenen Leistungen bleiben.
Todesfall: Kapital, das für die Hinterbliebenen den eingetragenen Bedarf über die gewählten Jahre deckt.
Nicht gerechnet: Steuer auf Leistungen, Inflation des Bedarfs, Leistungshöhe konkreter Verträge.
"""
from __future__ import annotations

def _nn(**kw: float) -> None:
    for k, v in kw.items():
        if v < 0:
            raise ValueError(f"{k} darf nicht negativ sein")


def notgroschen(fixkosten: float, monate: float, vorhanden: float, sparrate: float, zins: float) -> dict:
    _nn(fixkosten=fixkosten, monate=monate, vorhanden=vorhanden, sparrate=sparrate, zins=zins)
    if fixkosten <= 0 or monate <= 0:
        raise ValueError("Fixkosten und Monate müssen positiv sein")
    soll = fixkosten * monate
    fehlt = max(soll - vorhanden, 0.0)
    out = {"soll": soll, "vorhanden": vorhanden, "fehlt": fehlt,
           "reichweite_monate": vorhanden / fixkosten, "monate_bis_ziel": None}
    if fehlt == 0:
        out["monate_bis_ziel"] = 0
    elif sparrate > 0 or (zins > 0 and vorhanden > 0):
        m, v, r = 0, vorhanden, (1 + zins) ** (1 / 12) - 1
        while v < soll and m < 1200:
            v = v * (1 + r) + sparrate
            m += 1
        out["monate_bis_ziel"] = m if v >= soll else None
    return out


def einkommensausfall(netto: float, fixkosten: float, leistung: float, rente_sonst: float,
                      ruecklage: float, bedarf_anteil: float = 1.0) -> dict:
    """Monatliche Lücke bei dauerhaftem Wegfall des Einkommens (z. B. Erwerbsunfähigkeit)."""
    _nn(netto=netto, fixkosten=fixkosten, leistung=leistung, rente_sonst=rente_sonst, ruecklage=ruecklage)
    if netto <= 0:
        raise ValueError("Das Nettoeinkommen muss positiv sein")
    if not 0 < bedarf_anteil <= 1:
        raise ValueError("Der Bedarfsanteil muss zwischen 0 und 100 % liegen")
    bedarf = max(fixkosten, netto * bedarf_anteil)
    abgesichert = leistung + rente_sonst
    luecke = max(bedarf - abgesichert, 0.0)
    return {"bedarf": bedarf, "abgesichert": abgesichert, "luecke": luecke,
            "deckung_pct": min(abgesichert / bedarf * 100, 100.0),
            "monate_aus_ruecklage": (ruecklage / luecke) if luecke > 0 else None}


def todesfall(bedarf_monat: float, jahre: float, einkommen_hinterbliebene: float, schulden: float,
              vermoegen: float, leistungen: float, rendite: float) -> dict:
    """Kapital, das den Bedarf der Hinterbliebenen über die Jahre deckt, abzüglich Vorhandenem."""
    _nn(bedarf_monat=bedarf_monat, jahre=jahre, einkommen_hinterbliebene=einkommen_hinterbliebene,
        schulden=schulden, vermoegen=vermoegen, leistungen=leistungen, rendite=rendite)
    if jahre <= 0:
        raise ValueError("Die Jahre müssen positiv sein")
    luecke_m = max(bedarf_monat - einkommen_hinterbliebene, 0.0)
    n = int(round(jahre * 12))
    kap = _barwert(luecke_m, rendite, n)
    brutto = kap + schulden
    return {"luecke_monat": luecke_m, "kapital_bedarf": kap, "schulden": schulden, "gesamt": brutto,
            "vorhanden": vermoegen + leistungen, "fehlt": max(brutto - vermoegen - leistungen, 0.0)}


def _barwert(rate: float, rendite: float, n: int) -> float:
    if rate == 0 or n == 0:
        return 0.0
    r = (1 + rendite) ** (1 / 12) - 1
    return rate * n if r == 0 else rate * (1 - (1 + r) ** -n) / r
