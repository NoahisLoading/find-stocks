"""Kredit-Rechner: Sondertilgung, Umschuldung und Ratenkredit gegen ETF. Reine Rechnung, keine Empfehlung.

Alle Zinsen sind Nominalzinsen p. a., monatlich gerechnet. Steuer auf ETF-Gewinne wie in vergleich.py
(Abgeltungssteuer, 30 % Teilfreistellung); der Sparer-Pauschbetrag bleibt hier unberücksichtigt, weil er auf
beiden Seiten gleich oft gebraucht wird.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .. import tax
from . import kredit


@dataclass
class Lauf:
    monate: int
    zinsen: float
    restschuld_nach: dict[int, float] = field(default_factory=dict)   # Jahre -> Restschuld


def lauf(betrag: float, zins_pa: float, monatsrate: float, sonder_pa: float = 0.0, max_monate: int = 1200) -> Lauf:
    """Tilgung mit fester Rate und einer Sondertilgung jeweils im 12. Monat jedes Jahres."""
    rest, zinsen, n = betrag, 0.0, 0
    out = Lauf(0, 0.0)
    while rest > 0.005 and n < max_monate:
        n += 1
        z = rest * zins_pa / 12
        tilg = monatsrate - z
        if tilg <= 0:
            raise ValueError("Die Rate deckt nicht einmal die Zinsen")
        tilg = min(tilg, rest)
        rest -= tilg
        zinsen += z
        if n % 12 == 0 and rest > 0 and sonder_pa > 0:
            rest -= min(sonder_pa, rest)
        if n % 12 == 0:
            out.restschuld_nach[n // 12] = max(rest, 0.0)
    out.monate, out.zinsen = n, zinsen
    return out


def sondertilgung(darlehen: float, zins: float, tilgung: float, sonder_pa: float) -> dict:
    if darlehen <= 0 or zins < 0 or tilgung <= 0:
        raise ValueError("Darlehen und Tilgung müssen positiv sein")
    rate = kredit.rate_aus_tilgung(darlehen, zins, tilgung)
    ohne, mit = lauf(darlehen, zins, rate), lauf(darlehen, zins, rate, sonder_pa)
    return {"rate": rate, "ohne": {"monate": ohne.monate, "zinsen": ohne.zinsen},
            "mit": {"monate": mit.monate, "zinsen": mit.zinsen},
            "zinsersparnis": ohne.zinsen - mit.zinsen, "monate_kuerzer": ohne.monate - mit.monate,
            "eingesetzt": sonder_pa * (mit.monate // 12), "restschuld_ohne": ohne.restschuld_nach,
            "restschuld_mit": mit.restschuld_nach}


def umschuldung(restschuld: float, zins_alt: float, rate: float, zins_neu: float, kosten: float) -> dict:
    """Weiter zum alten Zins gegen Wechsel zum neuen Zins bei gleicher Rate. `kosten` = Vorfälligkeitsentschädigung
    plus Gebühren (einmalig, in Euro)."""
    if restschuld <= 0 or rate <= 0 or kosten < 0:
        raise ValueError("Restschuld und Rate müssen positiv, Kosten dürfen nicht negativ sein")
    alt, neu = lauf(restschuld, zins_alt, rate), lauf(restschuld, zins_neu, rate)
    ersparnis = alt.zinsen - neu.zinsen - kosten
    # Gleiche Rate, kürzere Laufzeit: das gesparte Geld steckt in den früher wegfallenden Raten.
    raten_alt, raten_neu = rate * alt.monate, rate * neu.monate + kosten
    be = None
    a_rest, n_rest, a_z, n_z = restschuld, restschuld, 0.0, kosten
    for m in range(1, 601):
        za, zn = a_rest * zins_alt / 12, n_rest * zins_neu / 12
        a_z += za if a_rest > 0 else 0
        n_z += zn if n_rest > 0 else 0
        a_rest = max(a_rest - (rate - za), 0.0) if a_rest > 0 else 0.0
        n_rest = max(n_rest - (rate - zn), 0.0) if n_rest > 0 else 0.0
        if be is None and a_z > n_z:
            be = m
    return {"alt": {"monate": alt.monate, "zinsen": alt.zinsen}, "neu": {"monate": neu.monate, "zinsen": neu.zinsen},
            "kosten": kosten, "ersparnis": ersparnis, "monate_kuerzer": alt.monate - neu.monate,
            "gesamt_alt": raten_alt, "gesamt_neu": raten_neu, "gewinnschwelle_monate": be}


def _netto(wert: float, kosten: float, church: float) -> float:
    return wert - max(tax.taxable_part(wert - kosten, "etf"), 0.0) * tax.combined_rate(church)


def ratenkredit_gegen_etf(betrag: float, kredit_zins: float, jahre: int, etf_wert: float, etf_kosten: float,
                          etf_rendite: float, church: float = 0.0) -> dict:
    """Anschaffung für `betrag` Euro. A: Ratenkredit, der ETF bleibt liegen und wächst. B: bar aus dem ETF
    (Verkauf samt Steuer), die Kreditrate spart man stattdessen monatlich in den ETF. Verglichen wird das
    Vermögen nach Steuern am Ende der Laufzeit."""
    if betrag <= 0 or jahre <= 0 or etf_wert < betrag:
        raise ValueError("Der ETF-Wert muss mindestens so hoch wie die Anschaffung sein")
    if etf_kosten > etf_wert:
        etf_kosten = etf_wert
    n = jahre * 12
    rate = kredit.rate(betrag, kredit_zins, n)

    def ende(r: float) -> tuple[float, float]:
        m = (1 + r) ** (1 / 12) - 1
        a = _netto(etf_wert * (1 + r) ** jahre, etf_kosten, church)
        g = (etf_wert - etf_kosten) / etf_wert
        satz = tax.combined_rate(church) * (1 - tax.FUND_EXEMPTION["etf"])
        s = betrag / (1 - g * satz)                      # Verkaufsbetrag, damit netto `betrag` bleibt
        rest_w, rest_k = etf_wert - s, etf_kosten * (etf_wert - s) / etf_wert
        w = rest_w * (1 + r) ** jahre
        spar, eingez = 0.0, 0.0
        for _ in range(n):
            spar = spar * (1 + m) + rate
            eingez += rate
        b = _netto(w, rest_k, church) + _netto(spar, eingez, church)
        return a, b

    a, b = ende(etf_rendite)
    lo, hi, schwelle = 0.0, 0.30, None
    if ende(hi)[0] - ende(hi)[1] > 0 and ende(lo)[0] - ende(lo)[1] < 0:
        for _ in range(40):
            mid = (lo + hi) / 2
            if ende(mid)[0] - ende(mid)[1] > 0:
                hi = mid
            else:
                lo = mid
        schwelle = (lo + hi) / 2
    return {"rate": rate, "kreditkosten": rate * n - betrag, "kredit": a, "bar": b, "unterschied": a - b,
            "etf_rendite_schwelle": schwelle}
