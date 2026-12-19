"""Eingabe und Ausgabe der Immobilien-Rechner für die Oberfläche (reine Rechnung, keine Empfehlung).

Prozentwerte kommen als Prozent (3.6 = 3,6 %), Beträge in Euro. Fehlende Werte nehmen die Vorgaben der
Dataclasses. Zinsszenarien: Anschlusszins nach der Zinsbindung bei +0, +2 und +4 Prozentpunkten.
"""
from __future__ import annotations

from dataclasses import fields

from . import immobilie, vermietung

PROZENT = {"zins", "tilgung", "wertsteigerung", "mietsteigerung", "instandhaltung", "inflation", "etf_rendite",
           "makler", "notar_grundbuch", "kirchensteuer", "verkaufskosten", "leerstand", "gebaeudeanteil",
           "afa_satz", "grenzsteuersatz", "anschlusszins"}
GANZ = {"jahre", "bindung_jahre"}
TEXT = {"land"}
STUFEN = (0.0, 2.0, 4.0)       # Prozentpunkte auf den Zins nach der Bindung
HAFTUNG = ("Rechnung mit deinen Annahmen, keine Anlage-, Kauf- oder Steuerberatung. Wertentwicklung, Mieten und "
           "Zinsen sind frei gewählt und können anders kommen.")


def _kwargs(cls, q: dict) -> dict:
    erlaubt = {f.name for f in fields(cls)}
    out: dict = {}
    for k, v in q.items():
        if k not in erlaubt or v in (None, ""):
            continue
        try:
            if k in TEXT:
                out[k] = str(v)
            elif k in GANZ:
                out[k] = int(float(v))
            elif k in PROZENT:
                out[k] = float(v) / 100
            else:
                out[k] = float(v)
        except ValueError:
            raise ValueError(f"Ungültiger Wert für {k}")
    return out


def _punkte(v, jahre: int) -> list[dict]:
    return [{"jahr": j, "wert": round(v.nach_jahren(j), 2)} for j in (5, 10, 15, 20, 25, 30) if j <= jahre]


def _stufen(cls, rechne, kw: dict, namen: tuple[str, str]) -> list[dict]:
    """Zinsszenarien; ohne Zinsbindung im Eingabewert entfällt das Szenario."""
    if not kw.get("bindung_jahre"):
        return []
    basis = kw.get("anschlusszins", kw["zins"])
    out = []
    for pp in STUFEN:
        e = rechne(cls(**{**kw, "anschlusszins": basis + pp / 100}))
        a, b = (getattr(e, n) for n in namen)
        out.append({"anschlusszins_pct": round((basis + pp / 100) * 100, 2), "plus_punkte": pp,
                    "a": round(a.monate[-1], 2), "b": round(b.monate[-1], 2)})
    return out


def kaufen_mieten(q: dict) -> dict:
    kw = _kwargs(immobilie.KaufMiete, q)
    for pflicht in ("kaufpreis", "eigenkapital", "zins", "tilgung", "miete"):
        if pflicht not in kw:
            raise ValueError(f"Es fehlt: {pflicht}")
    a = immobilie.KaufMiete(**kw)
    e = immobilie.rechne(a)
    return {"modus": "kaufen_mieten", "jahre": a.jahre, "haftung": HAFTUNG, "hinweise": e.hinweise,
            "kaufnebenkosten": round(e.kaufnebenkosten, 2), "darlehen": round(e.darlehen, 2),
            "rate": round(e.rate, 2), "zinsen_gesamt": round(e.zinsen_gesamt, 2),
            "kaufen": _punkte(e.kaufen, a.jahre), "mieten": _punkte(e.mieten, a.jahre),
            "ende": {"kaufen": round(e.kaufen.monate[-1], 2), "mieten": round(e.mieten.monate[-1], 2)},
            "zinsszenarien": _stufen(immobilie.KaufMiete, immobilie.rechne, kw, ("kaufen", "mieten"))}


def vermieten(q: dict) -> dict:
    kw = _kwargs(vermietung.Vermietung, q)
    for pflicht in ("kaufpreis", "eigenkapital", "zins", "tilgung", "kaltmiete"):
        if pflicht not in kw:
            raise ValueError(f"Es fehlt: {pflicht}")
    a = vermietung.Vermietung(**kw)
    e = vermietung.rechne(a)
    return {"modus": "vermietung", "jahre": a.jahre, "haftung": HAFTUNG, "hinweise": e.hinweise,
            "kaufnebenkosten": round(e.kaufnebenkosten, 2), "darlehen": round(e.darlehen, 2),
            "rate": round(e.rate, 2), "kaufpreisfaktor": round(e.kaufpreisfaktor, 1),
            "mietrendite_brutto": round(e.mietrendite_brutto * 100, 2),
            "mietrendite_netto": round(e.mietrendite_netto * 100, 2),
            "cashflow_monat1": round(e.cashflow_monat1, 2), "nachschuss_gesamt": round(e.nachschuss_gesamt, 2),
            "immobilie": _punkte(e.immobilie, a.jahre), "etf": _punkte(e.etf, a.jahre),
            "ende": {"immobilie": round(e.immobilie.monate[-1], 2), "etf": round(e.etf.monate[-1], 2)},
            "zinsszenarien": _stufen(vermietung.Vermietung, vermietung.rechne, kw, ("immobilie", "etf"))}
