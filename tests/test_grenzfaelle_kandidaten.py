"""Kandidaten-Prüfung an den Rändern: Schwellen genau getroffen, leere, zu lange und abgeschnittene Texte,
verschwiegener Stop, Termin am Stichtag. Kein Modell, kein Netz."""
import copy
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from find_stocks import candidate_review as cr
from find_stocks import kandidatenpruefung as kp
from find_stocks import scanner
from tests.test_candidate_review import errors, good_output, make_input
from tests.test_kandidatenpruefung import signal


def _ebene(feld, wert):
    """Status des einen Feldes: True/False, None = zählt als Lücke."""
    checks = cr.layer_checks(cr.CandidateData(ticker="AAA", **{feld: wert}))
    (treffer,) = [c for c in checks.values() if feld in c.fields_used + c.missing]
    return None if feld in treffer.missing else treffer.status != "nicht erfüllt"


@pytest.mark.parametrize("feld,wert,ok", [
    ("eps_surprise_pct", 0.0, False), ("eps_surprise_pct", 0.01, True),
    ("eps_revision_90d_pct", 1.0, True), ("eps_revision_90d_pct", 0.99, False),
    ("free_cashflow", 0.0, False), ("free_cashflow", 1.0, True),
    ("net_debt_to_ebitda", 2.5, False), ("net_debt_to_ebitda", 2.49, True), ("net_debt_to_ebitda", -1.0, True),
    ("forward_pe", 30.0, False), ("forward_pe", 29.9, True), ("forward_pe", 0.0, False), ("forward_pe", -8.0, False),
    ("ev_ebitda", 30.0, False), ("ev_ebitda", 29.9, True), ("ev_ebitda", -3.0, False),
    ("dist_ma50_pct", 0.0, False), ("dist_ma200_pct", 0.0, False),
    ("rel_strength_rank", 0.5, True), ("rel_strength_rank", 0.49, False),
    ("forward_pe", None, None), ("free_cashflow", None, None)])
def test_schwelle_genau_getroffen(feld, wert, ok):
    """Ein Verlust (negatives KGV oder EV/EBITDA) ist nicht günstig, und 0 ist kein positiver Cashflow."""
    assert _ebene(feld, wert) is ok


def _mit(**felder):
    d = copy.deepcopy(good_output())
    d["candidates"][0].update(felder)
    return d


@pytest.mark.parametrize("feld", ["thesis_summary", "bear_case", "invalidation_note"])
@pytest.mark.parametrize("text", ["", "  \n "])
def test_leerer_text_faellt_durch(feld, text):
    assert f"AAA: {feld} ist leer" in errors(_mit(**{feld: text}), make_input())


@pytest.mark.parametrize("feld,maximum", [("thesis_summary", 400), ("bear_case", 400), ("invalidation_note", 300)])
def test_laengengrenze_einschliesslich(feld, maximum):
    cr.validate_output(_mit(**{feld: "x" * maximum}), make_input())
    assert f"{feld} hat {maximum + 1} Zeichen" in errors(_mit(**{feld: "x" * (maximum + 1)}), make_input())


def test_stop_darf_nicht_verschwiegen_werden():
    assert "stop_price None statt 92.5" in errors(_mit(stop_price=None), make_input())


def test_stop_toleranz_nur_fuer_rundung():
    cr.validate_output(_mit(stop_price=92.5 * (1 + 1e-7)), make_input())       # Rundung in der JSON-Zahl
    assert "aus der Eingabe" in errors(_mit(stop_price=92.51), make_input())   # ein Cent ist ein anderer Stop


def test_unendlicher_stop_im_modelltext_faellt_durch():
    text = cr.ModelOutput.model_validate(good_output()).model_dump_json().replace("92.5,", "Infinity,", 1)
    assert "Infinity" in text
    with pytest.raises(ValidationError):
        cr.validate_output(text, make_input())


def test_kaputtes_json_ist_ein_fehler():
    with pytest.raises(ValidationError):
        cr.validate_output('{"as_of_date": "2026-12-21", "candidates": [', make_input())


def test_leere_antwort_nennt_alle_fehlenden():
    text = errors({"as_of_date": "2026-12-21", "candidates": []}, make_input())
    assert "Ticker fehlen: AAA, BBB.DE" in text


class _Client:
    """Modellersatz: liefert eine Antwort oder wirft den Fehler."""

    def __init__(self, antwort):
        self.antwort, self.aufrufe = antwort, 0
        self.messages = self

    def parse(self, **_kw):
        self.aufrufe += 1
        if isinstance(self.antwort, Exception):
            raise self.antwort
        return self.antwort


def test_abgeschnittene_antwort_wird_nicht_verwendet():
    """max_tokens: auch eine formal gültige Antwort kann mitten im Text enden."""
    c = _Client(SimpleNamespace(stop_reason="max_tokens", model="m", content=[],
                                parsed_output=cr.ModelOutput.model_validate(good_output())))
    with pytest.raises(cr.ReviewError, match="abgeschnitten"):
        cr.review(make_input(), client=c, model="m")
    assert c.aufrufe == 1


def test_modellausfall_liefert_kein_ergebnis():
    c = _Client(TimeoutError("API nicht erreichbar"))
    with pytest.raises(TimeoutError):
        cr.review(make_input(), client=c, model="m")
    assert c.aufrufe == 1


def test_termin_am_stichtag_gilt_noch():
    """Zahlen heute Abend sind ein Termin, Zahlen von gestern sind keiner."""
    roh = make_input().model_dump(mode="json")
    roh["candidates"][0]["next_earnings"] = "2026-12-21"
    assert "next_earnings" not in cr.ReviewInput.model_validate(roh).candidates[0].missing()
    roh["candidates"][0]["next_earnings"] = "2026-12-20"
    with pytest.raises(ValidationError):
        cr.ReviewInput.model_validate(roh)


@pytest.mark.parametrize("notiz,drin", [
    ("Übernahme-Muster", False), ("Datenproblem", False), (scanner.MARKET_LIGHT_NOTE, False),
    ("", True), ("bereits im Depot", True), ("Depot voll: 5 von 5 Positionen", True)])
def test_protokoll_haengt_nicht_am_eigenen_depot(conn, notiz, drin):
    """Gesperrt für alle zählt nicht als Signal. Gründe aus dem eigenen Depot dürfen den Vorwärtstest nicht verzerren."""
    from datetime import date
    r = kp.pruefe(conn, [signal(sizing_note=notiz)], date.today())
    assert [x["ticker"] for x in r["items"]] == (["AAA"] if drin else []) and not r["ausgelassen"]
