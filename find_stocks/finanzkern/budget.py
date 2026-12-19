"""Budget: Einnahmen und Ausgaben je Monat, Sparquote und was frei bleibt. Reine Rechnung, keine Empfehlung.

Die 50/30/20-Aufteilung (Notwendiges / Wünsche / Sparen) ist eine verbreitete Faustregel zum Vergleichen,
kein Maßstab für dich. Der freie Betrag lässt sich in den ETF-Sparplan oder in die Tilgung eines Kredits stecken;
beides wird nach Steuern über dieselbe Laufzeit verglichen.
"""
from __future__ import annotations

from . import kredit, vergleich

NOTWENDIG = ("wohnen", "lebensmittel", "mobilitaet", "versicherungen", "schuldenraten")
WUENSCHE = ("freizeit", "abos", "sonstiges")


def uebersicht(einnahmen: float, posten: dict[str, float], sparrate: float) -> dict:
    if einnahmen <= 0:
        raise ValueError("Die Einnahmen müssen positiv sein")
    if any(v < 0 for v in posten.values()) or sparrate < 0:
        raise ValueError("Beträge dürfen nicht negativ sein")
    notw = sum(posten.get(k, 0.0) for k in NOTWENDIG)
    wunsch = sum(posten.get(k, 0.0) for k in WUENSCHE) + sum(
        v for k, v in posten.items() if k not in NOTWENDIG and k not in WUENSCHE)
    ausgaben = notw + wunsch
    frei = einnahmen - ausgaben - sparrate
    return {"einnahmen": einnahmen, "ausgaben": ausgaben, "notwendig": notw, "wuensche": wunsch,
            "sparrate": sparrate, "frei": frei, "sparquote_pct": sparrate / einnahmen * 100,
            "moegliche_sparquote_pct": (sparrate + max(frei, 0.0)) / einnahmen * 100,
            "anteile_pct": {"notwendig": notw / einnahmen * 100, "wuensche": wunsch / einnahmen * 100,
                            "sparen": sparrate / einnahmen * 100, "frei": frei / einnahmen * 100},
            "faustregel_pct": {"notwendig": 50, "wuensche": 30, "sparen": 20}}


def etf_verlauf(monatlich: float, rendite: float, jahre: list[int], church: float = 0.0) -> list[dict]:
    """Vermögen nach Steuern, wenn der Betrag jeden Monat in den ETF geht."""
    n = max(jahre) * 12
    v = vergleich.etf_sparplan(0.0, [monatlich] * n, rendite, church)
    return [{"jahre": j, "wert": v.nach_jahren(j), "eingezahlt": monatlich * j * 12} for j in jahre]


def _ende(darlehen: float, zins: float, rate: float, frei: float, rendite: float, church: float,
          horizont: int) -> tuple[float, float, int]:
    """(Vermögen mit freiem Betrag im ETF, Vermögen mit freiem Betrag als Sondertilgung, Monate bis schuldenfrei)."""
    r_etf = [frei] * horizont
    a = vergleich.etf_sparplan(0.0, r_etf, rendite, church).monate[-1]
    rest, n_mit = darlehen, 0
    zahlt_etf = []
    for m in range(horizont):
        if rest > 0.005:
            z = rest * zins / 12
            tilg = min(max(rate - z, 0.0) + frei, rest)
            rest -= tilg
            zahlt_etf.append(0.0)
            n_mit = m + 1
        else:
            zahlt_etf.append(rate + frei)       # Kredit ist weg: Rate und freier Betrag gehen in den ETF
    b = vergleich.etf_sparplan(0.0, zahlt_etf, rendite, church).monate[-1]
    return a, b, n_mit


def tilgung_oder_etf(darlehen: float, zins: float, tilgung: float, frei: float, rendite: float,
                     church: float = 0.0) -> dict:
    """Freien Monatsbetrag in den ETF oder als Sondertilgung. Verglichen wird das Vermögen nach Steuern bei der
    Laufzeit des Kredits ohne Sondertilgung. Auf der ETF-Seite läuft der Kredit normal weiter (Rate aus dem Einkommen,
    in beiden Fällen gleich)."""
    if darlehen <= 0 or frei <= 0 or tilgung <= 0:
        raise ValueError("Darlehen, Tilgung und freier Betrag müssen positiv sein")
    rate = kredit.rate_aus_tilgung(darlehen, zins, tilgung)
    plan = kredit.plan(darlehen, zins, rate, 1200)
    horizont = len(plan)
    a, b, n_mit = _ende(darlehen, zins, rate, frei, rendite, church, horizont)
    lo, hi, schwelle = 0.0, 0.30, None
    f = lambda r: (lambda x: x[0] - x[1])(_ende(darlehen, zins, rate, frei, r, church, horizont))   # noqa: E731
    if f(lo) < 0 < f(hi):
        for _ in range(35):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if f(mid) < 0 else (lo, mid)
        schwelle = (lo + hi) / 2
    return {"horizont_monate": horizont, "monate_schuldenfrei_mit": n_mit, "rate": rate, "etf": a, "tilgung": b,
            "unterschied": b - a, "etf_rendite_schwelle": schwelle}
