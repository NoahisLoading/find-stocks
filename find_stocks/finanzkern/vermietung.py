"""Vermietete Immobilie als Geldanlage gegen ETF-Sparplan, Deutschland.

Monatlich: Kaltmiete (minus Leerstand) minus Kredit-Rate, Instandhaltung und nicht umlegbare Kosten, dazu
die Steuer auf die Einkünfte (Miete minus Kosten, Zinsen und AfA) mit deinem Grenzsteuersatz. Negative
Einkünfte mindern vereinfacht sofort die Steuer. Ein negativer Cashflow ist ein Nachschuss aus der eigenen
Tasche, ein positiver wandert in den ETF-Sparplan. Die ETF-Alternative bekommt dasselbe Eigenkapital und
dieselben Nachschüsse. Verkauf innerhalb von 10 Jahren: Gewinn über den um die AfA gekürzten
Anschaffungskosten wird mit dem Grenzsteuersatz besteuert, danach steuerfrei.
Eine Rechnung mit deinen Annahmen, keine Empfehlung und keine Steuerberatung.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import immobilie, kredit, vergleich


@dataclass
class Vermietung:
    kaufpreis: float
    eigenkapital: float
    zins: float
    tilgung: float
    kaltmiete: float                      # pro Monat
    land: str = "NW"
    makler: float = 0.0357
    notar_grundbuch: float = 0.02
    wertsteigerung: float = 0.02
    mietsteigerung: float = 0.02
    leerstand: float = 0.03               # Anteil der Miete
    instandhaltung: float = 0.01          # p. a. vom Wohnungswert
    nicht_umlegbar: float = 0.0           # EUR pro Monat (Verwaltung, Hausgeld-Anteil)
    inflation: float = 0.02
    gebaeudeanteil: float = 0.80          # Anteil des Kaufpreises, der abgeschrieben wird
    afa_satz: float = 0.02                # 2 % Standard, 2,5 % Altbau vor 1925, 3 % Neubau ab 2023
    grenzsteuersatz: float = 0.35         # dein persönlicher Satz inkl. Soli/Kirchensteuer
    etf_rendite: float = 0.06
    jahre: int = 20
    bindung_jahre: int | None = None
    anschlusszins: float | None = None
    kirchensteuer: float = 0.0
    freibetrag: float = 1000.0
    verkaufskosten: float = 0.0


@dataclass
class Ergebnis:
    immobilie: vergleich.Verlauf
    etf: vergleich.Verlauf
    kaufnebenkosten: float
    darlehen: float
    rate: float
    kaufpreisfaktor: float                # Kaufpreis / Jahreskaltmiete
    mietrendite_brutto: float             # Jahreskaltmiete / Kaufpreis
    mietrendite_netto: float              # (Miete - Leerstand - Kosten ohne Kredit) / (Kaufpreis + Nebenkosten)
    cashflow_monat1: float                # nach Steuer, im ersten Monat
    nachschuss_gesamt: float
    hinweise: list[str] = field(default_factory=list)


def rechne(a: Vermietung) -> Ergebnis:
    if a.land not in immobilie.GRUNDERWERBSTEUER:
        raise ValueError(f"Unbekanntes Bundesland: {a.land}")
    if a.kaufpreis <= 0 or a.kaltmiete <= 0 or a.jahre <= 0 or a.eigenkapital < 0:
        raise ValueError("Kaufpreis, Miete und Jahre müssen positiv, Eigenkapital darf nicht negativ sein")
    nk = a.kaufpreis * (immobilie.GRUNDERWERBSTEUER[a.land] + a.makler + a.notar_grundbuch)
    darlehen = max(a.kaufpreis + nk - a.eigenkapital, 0.0)
    r = kredit.rate_aus_tilgung(darlehen, a.zins, a.tilgung)
    n_total = len(kredit.plan(darlehen, a.zins, r, 1200)) or 1
    bind = a.bindung_jahre * 12 if a.bindung_jahre else None
    plan = kredit.plan(darlehen, a.zins, r, n_total, bind, a.anschlusszins)
    monate = a.jahre * 12
    afa_m = (a.kaufpreis + nk) * a.gebaeudeanteil * a.afa_satz / 12   # Nebenkosten zählen anteilig zum Gebäude
    pos, neg = [], []
    cf1 = 0.0
    afa_summe = 0.0
    for m in range(monate):
        miete = a.kaltmiete * (1 + a.mietsteigerung) ** (m // 12) * (1 - a.leerstand)
        wert = a.kaufpreis * (1 + a.wertsteigerung) ** (m / 12)
        zins_m = plan[m].zins if m < len(plan) else 0.0
        rate_m = plan[m].zins + plan[m].tilgung if m < len(plan) else 0.0
        kosten = wert * a.instandhaltung / 12 + a.nicht_umlegbar * (1 + a.inflation) ** (m // 12)
        afa_summe += afa_m
        steuer = (miete - kosten - zins_m - afa_m) * a.grenzsteuersatz
        cf = miete - kosten - rate_m - steuer
        if m == 0:
            cf1 = cf
        pos.append(max(cf, 0.0))
        neg.append(max(-cf, 0.0))
    uebrig = max(a.eigenkapital - a.kaufpreis - nk, 0.0)   # Eigenkapital über dem Kaufpreis bleibt im ETF
    etf_i = vergleich.etf_sparplan(uebrig, pos, a.etf_rendite, a.kirchensteuer, a.freibetrag)
    etf_a = vergleich.etf_sparplan(a.eigenkapital, neg, a.etf_rendite, a.kirchensteuer, a.freibetrag,
                                   name="ETF-Sparplan")
    ver = vergleich.Verlauf("Vermietung", eingezahlt=a.eigenkapital + sum(neg))
    for m in range(monate):
        wert = a.kaufpreis * (1 + a.wertsteigerung) ** ((m + 1) / 12)
        rest = plan[m].rest if m < len(plan) else 0.0
        erloes = wert * (1 - a.verkaufskosten)
        steuer_vk = 0.0
        if (m + 1) <= 120:
            gewinn = erloes - (a.kaufpreis + nk - afa_m * (m + 1))
            steuer_vk = max(gewinn, 0.0) * a.grenzsteuersatz
        ver.monate.append(erloes - steuer_vk - rest + etf_i.monate[m])
    jahresmiete = a.kaltmiete * 12
    netto = (jahresmiete * (1 - a.leerstand) - (a.kaufpreis * a.instandhaltung + a.nicht_umlegbar * 12)) \
        / (a.kaufpreis + nk)
    hinweise = []
    if monate < n_total:
        hinweise.append("Am Ende des Zeitraums läuft der Kredit noch; die Restschuld ist abgezogen.")
    if cf1 < 0:
        hinweise.append("Der Cashflow ist anfangs negativ: du zahlst monatlich aus eigener Tasche dazu.")
    return Ergebnis(ver, etf_a, nk, darlehen, r, a.kaufpreis / jahresmiete, jahresmiete / a.kaufpreis,
                    netto, cf1, sum(neg), hinweise)
