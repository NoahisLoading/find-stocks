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


def _zahl(q: dict, k: str, default: float | None = None, prozent: bool = False) -> float:
    v = q.get(k)
    if v in (None, ""):
        if default is None:
            raise ValueError(f"Es fehlt: {k}")
        return default / 100 if prozent else default
    try:
        x = float(v)
    except ValueError:
        raise ValueError(f"Ungültiger Wert für {k}")
    return x / 100 if prozent else x


def kredit_rechner(q: dict) -> dict:
    """Modus: sondertilgung, umschuldung oder ratenkredit."""
    from . import kredit_rechner as kr
    modus = q.get("modus") or "sondertilgung"
    z = _zahl
    if modus == "sondertilgung":
        r = kr.sondertilgung(z(q, "darlehen"), z(q, "zins", prozent=True), z(q, "tilgung", prozent=True),
                             z(q, "sonder_pa", 0.0))
        r["restschuld_ohne"] = [{"jahr": j, "wert": round(v, 2)} for j, v in r["restschuld_ohne"].items() if j % 5 == 0]
        r["restschuld_mit"] = [{"jahr": j, "wert": round(v, 2)} for j, v in r["restschuld_mit"].items() if j % 5 == 0]
    elif modus == "umschuldung":
        r = kr.umschuldung(z(q, "restschuld"), z(q, "zins_alt", prozent=True), z(q, "rate"),
                           z(q, "zins_neu", prozent=True), z(q, "kosten", 0.0))
    elif modus == "ratenkredit":
        wert = z(q, "etf_wert")
        r = kr.ratenkredit_gegen_etf(z(q, "betrag"), z(q, "kredit_zins", prozent=True), int(z(q, "jahre")), wert,
                                     z(q, "etf_kosten", wert), z(q, "etf_rendite", 6.0, True),
                                     z(q, "kirchensteuer", 0.0, True))
        if r["etf_rendite_schwelle"] is not None:
            r["etf_rendite_schwelle"] = round(r["etf_rendite_schwelle"] * 100, 2)
    else:
        raise ValueError("Unbekannter Modus")
    return {"modus": modus, "haftung": HAFTUNG, **_runden(r)}


def _runden(x):
    if isinstance(x, float):
        return round(x, 2)
    if isinstance(x, dict):
        return {k: _runden(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_runden(v) for v in x]
    return x


def ziel_rechner(q: dict) -> dict:
    """Modus: rate (Sparrate für Ziel und Dauer) oder dauer (Dauer für Ziel und Sparrate)."""
    from . import ziel as zl
    z = _zahl
    modus = q.get("modus") or "rate"
    ziel, start = z(q, "ziel"), z(q, "start", 0.0)
    rendite, dyn = z(q, "rendite", 6.0, True), z(q, "dynamik", 0.0, True)
    infl, kirche = z(q, "inflation", 0.0, True), z(q, "kirchensteuer", 0.0, True)
    stufen = sorted({max(rendite - 0.04, 0.0), max(rendite - 0.02, 0.0), rendite})
    out: dict = {"modus": modus, "haftung": HAFTUNG, "ziel": ziel, "szenarien": []}
    if modus == "rate":
        jahre = int(z(q, "jahre"))
        for r in stufen:
            rate = zl.rate_fuer_ziel(ziel, start, r, jahre, dyn, infl, kirche)
            out["szenarien"].append({"rendite_pct": round(r * 100, 2), "rate": round(rate, 2),
                                     "eingezahlt": round(zl.eingezahlt(start, rate, jahre * 12, dyn), 2)})
        main = out["szenarien"][-1]
        out.update(rate=main["rate"], eingezahlt=main["eingezahlt"], jahre=jahre,
                   ziel_nominal=round(zl.ziel_nominal(ziel, jahre, infl), 2),
                   ertrag=round(zl.ziel_nominal(ziel, jahre, infl) - main["eingezahlt"], 2))
    elif modus == "dauer":
        rate = z(q, "rate")
        for r in stufen:
            m = zl.dauer_fuer_ziel(ziel, start, rate, r, dyn, infl, kirche)
            out["szenarien"].append({"rendite_pct": round(r * 100, 2), "monate": m,
                                     "eingezahlt": None if m is None else round(zl.eingezahlt(start, rate, m, dyn), 2)})
        main = out["szenarien"][-1]
        out.update(rate=rate, monate=main["monate"], eingezahlt=main["eingezahlt"])
    else:
        raise ValueError("Unbekannter Modus")
    return out


def budget_rechner(q: dict) -> dict:
    """Einnahmen und Ausgaben je Monat; optional Kredit für den Vergleich Tilgung gegen ETF."""
    from . import budget as bd
    z = _zahl
    einnahmen = z(q, "netto") + z(q, "sonstige_einnahmen", 0.0)
    posten = {k: z(q, k, 0.0) for k in (*bd.NOTWENDIG, *bd.WUENSCHE)}
    sparrate = z(q, "sparrate", 0.0)
    rendite, kirche = z(q, "rendite", 6.0, True), z(q, "kirchensteuer", 0.0, True)
    out = {"haftung": HAFTUNG, **bd.uebersicht(einnahmen, posten, sparrate)}
    out["freier_betrag_etf"] = bd.etf_verlauf(out["frei"], rendite, [10, 20, 30], kirche) if out["frei"] > 0 else []
    out["sparrate_etf"] = bd.etf_verlauf(sparrate, rendite, [10, 20, 30], kirche) if sparrate > 0 else []
    out["tilgung_oder_etf"] = None
    if z(q, "darlehen", 0.0) > 0 and out["frei"] > 0:
        out["tilgung_oder_etf"] = bd.tilgung_oder_etf(z(q, "darlehen"), z(q, "zins", prozent=True),
                                                      z(q, "tilgung", 2.0, True), out["frei"], rendite, kirche)
        s = out["tilgung_oder_etf"]["etf_rendite_schwelle"]
        if s is not None:
            out["tilgung_oder_etf"]["etf_rendite_schwelle"] = round(s * 100, 2)
    return _runden(out)


def vorsorge_rechner(q: dict) -> dict:
    """Modus: luecke (Rentenlücke und nötige Sparrate) oder vergleich (ETF gegen Altersvorsorgedepot, bAV, Basisrente)."""
    from datetime import date

    from . import vorsorge as vs
    z = _zahl
    modus = q.get("modus") or "luecke"
    p = lambda k, d: z(q, k, d, True)   # noqa: E731
    out: dict = {"modus": modus, "haftung": HAFTUNG + " Steuer- und Förderregeln ändern sich; hier gilt der Stand 12/2026 (siehe Annahmen)."}
    if modus == "luecke":
        r = vs.luecke(int(z(q, "alter")), int(z(q, "rentenalter", 67.0)), z(q, "wunsch_netto"), z(q, "gesetzliche_rente"),
                      p("abzug", 15.0), p("inflation", 2.0), p("rendite_auszahlung", 3.0),
                      int(z(q, "auszahlung_jahre", 25.0)), p("rendite", 6.0), p("kirchensteuer", 0.0),
                      z(q, "start", 0.0), p("dynamik", 0.0))
        out.update(r)
    elif modus == "vergleich":
        jahre = int(z(q, "jahre"))
        beginn = int(z(q, "rentenbeginn_jahr", float(date.today().year + jahre)))

        def lauf(t_alter: float) -> dict:
            return vs.vergleich_produkte(z(q, "aufwand"), jahre, beginn, p("rendite", 6.0), p("kosten_etf", 0.2),
                                         p("kosten_av", 1.0), p("kosten_bav", 1.0), p("kosten_rurup", 1.2),
                                         p("t_jetzt", 35.0), t_alter, p("sv_satz", 20.0), p("az_pct", 15.0),
                                         p("kv_pv", 18.0), p("rendite_auszahlung", 3.0),
                                         int(z(q, "auszahlung_jahre", 20.0)), p("inflation", 2.0), p("kirchensteuer", 0.0))
        t_alt = p("t_alter", 25.0)
        basis = lauf(t_alt)
        out["produkte"] = list(basis["produkte"].values())
        out["rentenbeginn_jahr"] = beginn
        out["jahre"] = jahre
        out["szenarien"] = []
        for t in sorted({max(t_alt - 0.10, 0.0), t_alt, min(t_alt + 0.10, 0.6)}):
            res = lauf(t)["produkte"]
            out["szenarien"].append({"t_alter_pct": round(t * 100, 1),
                                     "netto_heute": {k: round(v["rente_netto_heute"], 2) for k, v in res.items()}})
    else:
        raise ValueError("Unbekannter Modus")
    return _runden(out)


def absicherung_rechner(q: dict) -> dict:
    """Modus: notgroschen, ausfall (Einkommensausfall) oder todesfall. Rechnung, keine Produktempfehlung."""
    from . import absicherung as ab
    z = _zahl
    modus = q.get("modus") or "notgroschen"
    out: dict = {"modus": modus, "haftung": HAFTUNG + " Es werden keine Versicherungen oder Anbieter empfohlen; die Zahlen zeigen nur den Bedarf."}
    if modus == "notgroschen":
        out.update(ab.notgroschen(z(q, "fixkosten"), z(q, "monate", 3.0), z(q, "vorhanden", 0.0), z(q, "sparrate", 0.0),
                                  z(q, "zins", 2.0, True)))
    elif modus == "ausfall":
        out.update(ab.einkommensausfall(z(q, "netto"), z(q, "fixkosten", 0.0), z(q, "leistung", 0.0),
                                        z(q, "rente_sonst", 0.0), z(q, "ruecklage", 0.0), z(q, "bedarf_pct", 100.0, True)))
    elif modus == "todesfall":
        out.update(ab.todesfall(z(q, "bedarf"), z(q, "jahre", 10.0), z(q, "einkommen_hinterbliebene", 0.0),
                                z(q, "schulden", 0.0), z(q, "vermoegen", 0.0), z(q, "leistungen", 0.0), z(q, "rendite", 3.0, True)))
    else:
        raise ValueError("Unbekannter Modus")
    return _runden(out)
