"""Kaufen oder Mieten (selbstgenutzte Wohnung) gegen ETF-Sparplan, Deutschland.

Beide Seiten haben dasselbe Geld: das gleiche Eigenkapital zu Beginn und jeden Monat das gleiche Budget
(das jeweils Größere aus Käufer-Kosten und Miete). Wer weniger zahlt, legt den Rest in den ETF-Sparplan.
Vermögen am Ende = Wert der Wohnung minus Restschuld (Käufer, Eigennutzung: Verkauf steuerfrei) plus ETF
nach Steuern. Das ist eine Rechnung mit deinen Annahmen, keine Empfehlung und keine Steuerberatung.

Kredit: feste Rate aus Zins + anfänglicher Tilgung; nach der Zinsbindung gilt der Anschlusszins, die Rate
wird so neu gesetzt, dass die ursprüngliche Laufzeit bleibt.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import kredit, vergleich

# Grunderwerbsteuer je Bundesland (Stand 2026), Anteil am Kaufpreis
GRUNDERWERBSTEUER = {
    "BW": 0.05, "BY": 0.035, "BE": 0.06, "BB": 0.065, "HB": 0.05, "HH": 0.055, "HE": 0.06,
    "MV": 0.06, "NI": 0.05, "NW": 0.065, "RP": 0.05, "SL": 0.065, "SN": 0.055, "ST": 0.05,
    "SH": 0.065, "TH": 0.065,
}


@dataclass
class KaufMiete:
    kaufpreis: float
    eigenkapital: float
    zins: float                      # Sollzins p. a., z. B. 0.036
    tilgung: float                   # anfängliche Tilgung p. a., z. B. 0.02
    miete: float                     # Kaltmiete der Vergleichswohnung pro Monat
    land: str = "NW"
    makler: float = 0.0357           # Käuferanteil inkl. MwSt
    notar_grundbuch: float = 0.02
    wertsteigerung: float = 0.02
    mietsteigerung: float = 0.02
    instandhaltung: float = 0.01     # p. a. vom Wohnungswert
    hausgeld_nicht_umlegbar: float = 0.0   # EUR pro Monat
    inflation: float = 0.02          # für das nicht umlegbare Hausgeld
    etf_rendite: float = 0.06
    jahre: int = 20
    bindung_jahre: int | None = None
    anschlusszins: float | None = None
    kirchensteuer: float = 0.0
    freibetrag: float = 1000.0
    verkaufskosten: float = 0.0      # Anteil am Verkaufswert, falls am Ende verkauft wird


@dataclass
class Ergebnis:
    kaufen: vergleich.Verlauf
    mieten: vergleich.Verlauf
    kaufnebenkosten: float
    darlehen: float
    rate: float
    zinsen_gesamt: float
    hinweise: list[str] = field(default_factory=list)


def nebenkosten_quote(a: KaufMiete) -> float:
    return GRUNDERWERBSTEUER[a.land] + a.makler + a.notar_grundbuch


def rechne(a: KaufMiete) -> Ergebnis:
    if a.land not in GRUNDERWERBSTEUER:
        raise ValueError(f"Unbekanntes Bundesland: {a.land}")
    if a.kaufpreis <= 0 or a.jahre <= 0 or a.eigenkapital < 0:
        raise ValueError("Kaufpreis und Jahre müssen positiv, Eigenkapital darf nicht negativ sein")
    nk = a.kaufpreis * nebenkosten_quote(a)
    darlehen = max(a.kaufpreis + nk - a.eigenkapital, 0.0)
    hinweise: list[str] = []
    if a.eigenkapital < nk:
        hinweise.append("Das Eigenkapital deckt die Kaufnebenkosten nicht; sie sind mitfinanziert.")
    if a.eigenkapital > a.kaufpreis + nk:
        hinweise.append("Das Eigenkapital übersteigt Kaufpreis und Nebenkosten; der Rest liegt im ETF.")
    r = kredit.rate_aus_tilgung(darlehen, a.zins, a.tilgung)
    n_total = len(kredit.plan(darlehen, a.zins, r, 1200)) or 1
    bind = a.bindung_jahre * 12 if a.bindung_jahre else None
    plan = kredit.plan(darlehen, a.zins, r, n_total, bind, a.anschlusszins)
    monate = a.jahre * 12
    kaufen_kosten, mieten_kosten = [], []
    for m in range(monate):
        wert = a.kaufpreis * (1 + a.wertsteigerung) ** (m / 12)
        rate_m = plan[m].zins + plan[m].tilgung if m < len(plan) else 0.0
        hausgeld = a.hausgeld_nicht_umlegbar * (1 + a.inflation) ** (m // 12)
        kaufen_kosten.append(rate_m + wert * a.instandhaltung / 12 + hausgeld)
        mieten_kosten.append(a.miete * (1 + a.mietsteigerung) ** (m // 12))
    budget = [max(k, mi) for k, mi in zip(kaufen_kosten, mieten_kosten)]
    uebrig = max(a.eigenkapital - a.kaufpreis - nk, 0.0)   # Eigenkapital über dem Kaufpreis bleibt im ETF
    etf_k = vergleich.etf_sparplan(uebrig, [b - k for b, k in zip(budget, kaufen_kosten)], a.etf_rendite,
                                   a.kirchensteuer, a.freibetrag)
    etf_m = vergleich.etf_sparplan(a.eigenkapital, [b - mi for b, mi in zip(budget, mieten_kosten)],
                                   a.etf_rendite, a.kirchensteuer, a.freibetrag)
    kaufen = vergleich.Verlauf("Kaufen", eingezahlt=a.eigenkapital + sum(budget))
    for m in range(monate):
        wert = a.kaufpreis * (1 + a.wertsteigerung) ** ((m + 1) / 12)
        rest = plan[m].rest if m < len(plan) else 0.0
        kaufen.monate.append(wert * (1 - a.verkaufskosten) - rest + etf_k.monate[m])
    etf_m.name = "Mieten"
    if monate < n_total:
        hinweise.append("Am Ende des Zeitraums läuft der Kredit noch; die Restschuld ist abgezogen.")
    return Ergebnis(kaufen, etf_m, nk, darlehen, r, sum(x.zins for x in plan[:monate]), hinweise)
