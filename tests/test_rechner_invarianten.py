"""Unabhängige Gegenrechnung der Rechner: Buchhaltungs-Identitäten bei 0 % Rendite und Zufallsparameter.

Die Rechner selbst bauen auf Tilgungsplan und ETF-Verlauf auf. Hier wird das Ergebnis aus Summen
(Zinsen, Tilgung, Miete, Kosten) neu zusammengesetzt und mit der Ausgabe verglichen. Weicht eine Seite ab,
stimmt eine der beiden Rechnungen nicht."""
import random

import pytest

from find_stocks.finanzkern import immobilie as im, kredit, kredit_rechner as kr, vermietung as vm, ziel


def _zufall(seed):
    r = random.Random(seed)
    return dict(kaufpreis=r.choice([150_000, 320_000, 640_000]), eigenkapital=r.choice([20_000, 90_000, 250_000]),
                zins=r.choice([0.0, 0.021, 0.04, 0.065]), tilgung=r.choice([0.01, 0.02, 0.035]),
                jahre=r.choice([5, 12, 25]), land=r.choice(["BY", "NW", "BE"]),
                bindung_jahre=r.choice([None, 10]), anschlusszins=None)


@pytest.mark.parametrize("seed", range(12))
def test_kaufen_minus_mieten_ist_summe_der_posten(seed):
    p = _zufall(seed)
    p.update(miete=r_miete(seed), mietsteigerung=0.02, instandhaltung=0.01, hausgeld_nicht_umlegbar=80,
             wertsteigerung=0.0, etf_rendite=0.0)
    if p["bindung_jahre"]:
        p["anschlusszins"] = p["zins"] + 0.02
    a = im.KaufMiete(**p)
    e = im.rechne(a)
    monate = p["jahre"] * 12
    # unabhängig: Tilgungsplan neu bauen
    nk = p["kaufpreis"] * im.nebenkosten_quote(a)
    darlehen = max(p["kaufpreis"] + nk - p["eigenkapital"], 0.0)
    rate = kredit.rate_aus_tilgung(darlehen, p["zins"], p["tilgung"])
    n_total = len(kredit.plan(darlehen, p["zins"], rate, 1200)) or 1
    bind = p["bindung_jahre"] * 12 if p["bindung_jahre"] else None
    plan = kredit.plan(darlehen, p["zins"], rate, n_total, bind, p["anschlusszins"])
    zins = sum(m.zins for m in plan[:monate])
    miete = sum(p["miete"] * 1.02 ** (m // 12) for m in range(monate))
    inst = p["kaufpreis"] * 0.01 * monate / 12
    haus = sum(80 * 1.02 ** (m // 12) for m in range(monate))
    erwartet = -nk - zins + miete - inst - haus
    ist = e.kaufen.monate[-1] - e.mieten.monate[-1]
    assert ist == pytest.approx(erwartet, abs=1.0)


def r_miete(seed):
    return random.Random(seed + 99).choice([600, 1100, 1900])


@pytest.mark.parametrize("seed", range(12))
def test_vermietung_ohne_steuer_und_rendite_ist_summe_der_posten(seed):
    p = _zufall(seed)
    p.update(kaltmiete=r_miete(seed), mietsteigerung=0.015, leerstand=0.04, instandhaltung=0.008, nicht_umlegbar=60,
             wertsteigerung=0.0, etf_rendite=0.0, grenzsteuersatz=0.0)
    if p["bindung_jahre"]:
        p["anschlusszins"] = p["zins"] + 0.03
    a = vm.Vermietung(**p)
    e = vm.rechne(a)
    monate = p["jahre"] * 12
    nk = e.kaufnebenkosten
    plan = kredit.plan(e.darlehen, p["zins"], e.rate, len(kredit.plan(e.darlehen, p["zins"], e.rate, 1200)) or 1,
                       p["bindung_jahre"] * 12 if p["bindung_jahre"] else None, p["anschlusszins"])
    rest = plan[monate - 1].rest if monate <= len(plan) else 0.0
    raten = sum(m.zins + m.tilgung for m in plan[:monate])
    miete = sum(p["kaltmiete"] * 1.015 ** (m // 12) * 0.96 for m in range(monate))
    kosten = p["kaufpreis"] * 0.008 * monate / 12 + sum(60 * 1.02 ** (m // 12) for m in range(monate))
    uebrig = max(p["eigenkapital"] - p["kaufpreis"] - nk, 0.0)
    erwartet = p["kaufpreis"] - rest - p["eigenkapital"] + uebrig + miete - kosten - raten
    assert e.immobilie.monate[-1] - e.etf.monate[-1] == pytest.approx(erwartet, abs=1.0)
    assert nk > 0


@pytest.mark.parametrize("betrag,zins,jahre", [(5_000, 0.0, 2), (12_000, 0.049, 4), (30_000, 0.099, 6)])
def test_ratenkredit_ohne_rendite_kostet_genau_die_zinsen(betrag, zins, jahre):
    r = kr.ratenkredit_gegen_etf(betrag, zins, jahre, 60_000, 60_000, 0.0)
    assert r["unterschied"] == pytest.approx(-r["kreditkosten"], abs=0.01)
    assert r["kreditkosten"] == pytest.approx(r["rate"] * jahre * 12 - betrag)


@pytest.mark.parametrize("seed", range(8))
def test_sondertilgung_spart_exakt_die_gesparten_zinsen(seed):
    r = random.Random(seed)
    darlehen, zins, tilg, sonder = r.choice([150_000, 400_000]), r.choice([0.02, 0.045]), r.choice([0.015, 0.03]), r.choice([2_000, 10_000])
    out = kr.sondertilgung(darlehen, zins, tilg, sonder)
    # Summe aller Zahlungen: ohne = Darlehen + Zinsen, mit = Darlehen + Zinsen, jeweils bis auf die Endrate
    rate = out["rate"]
    zahl_ohne = rate * out["ohne"]["monate"]
    zahl_mit = rate * out["mit"]["monate"] + out["eingesetzt"]
    assert zahl_ohne - darlehen == pytest.approx(out["ohne"]["zinsen"], abs=rate)
    assert zahl_mit - darlehen == pytest.approx(out["mit"]["zinsen"], abs=rate + sonder)
    assert out["zinsersparnis"] > 0 and out["monate_kuerzer"] > 0


@pytest.mark.parametrize("rendite", [0.0, 0.03, 0.07])
def test_ziel_ohne_steuerpfad_stimmt_mit_formel(rendite):
    # Ohne Gewinn-Steuer (Freibetrag riesig) gilt die Sparplan-Formel mit Monatszins
    rate = ziel.rate_fuer_ziel(120_000, 10_000, rendite, 20, freibetrag=1e12)
    m = (1 + rendite) ** (1 / 12) - 1
    n = 240
    fv = 10_000 * (1 + m) ** n + (rate * n if m == 0 else rate * ((1 + m) ** n - 1) / m)
    assert fv == pytest.approx(120_000, rel=1e-6)


def test_fehlende_prozentfelder_nehmen_die_vorgabe_in_prozent():
    """Leeres Feld = Vorgabe, und die gilt in Prozent (6 = 6 %), nicht als 600 %."""
    from find_stocks.finanzkern import rechner
    mit = rechner.ziel_rechner({"modus": "rate", "ziel": "100000", "jahre": "15", "rendite": "6"})
    ohne = rechner.ziel_rechner({"modus": "rate", "ziel": "100000", "jahre": "15"})
    assert ohne["rate"] == mit["rate"]
    b1 = rechner.budget_rechner({"netto": "2800", "wohnen": "900", "rendite": "6"})
    b2 = rechner.budget_rechner({"netto": "2800", "wohnen": "900"})
    assert b1["freier_betrag_etf"] == b2["freier_betrag_etf"]
    k1 = rechner.kredit_rechner({"modus": "ratenkredit", "betrag": "5000", "kredit_zins": "6", "jahre": "3",
                                 "etf_wert": "30000", "etf_rendite": "6"})
    k2 = rechner.kredit_rechner({"modus": "ratenkredit", "betrag": "5000", "kredit_zins": "6", "jahre": "3",
                                 "etf_wert": "30000"})
    assert k1["unterschied"] == k2["unterschied"]
