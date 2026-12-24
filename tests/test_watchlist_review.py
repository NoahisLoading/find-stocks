"""Watchlist-Reviewer: Pydantic-Kontrakt, Validatoren und JSON-Schema.

Fixture `fixtures/watchlist/`: Mock-Daten (erfundene Kurse und Meldungen, keine echten Marktdaten).
`eingabe.json` ist die Tool-Eingabe, `antwort.md` eine gültige Modellantwort (Bericht + genau ein json-Block).
"""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from find_stocks import watchlist_review as wr

FIX = Path(__file__).parent / "fixtures" / "watchlist"


@pytest.fixture
def inp():
    return wr.ReviewInput.model_validate_json((FIX / "eingabe.json").read_text(encoding="utf-8"))


@pytest.fixture
def text():
    return (FIX / "antwort.md").read_text(encoding="utf-8")


@pytest.fixture
def out(text):
    return wr.extract_json(text)


def pos(data, ticker):
    return next(p for p in data["positions"] if p["ticker"] == ticker)


def errors(data, inp):
    with pytest.raises(ValidationError) as e:
        wr.validate_output(data, inp)
    return str(e.value)


# --- Gültige Fixture --------------------------------------------------------------------------------------

def test_fixture_ist_gueltig(inp, text):
    res = wr.parse_response(text, inp)
    assert res.final_watchlist == ["GOOGL", "AVGO", "LLY", "COST", "JPM"]
    assert res.stayed_with_prior_list is False
    assert res.replacements[0].in_ == "JPM"
    assert inp.risk_gates.max_per_sector == 2


def test_standardwerte_der_gates():
    g = wr.RiskGates()
    assert (g.watchlist_size, g.max_per_sector, g.max_single_factor_share, g.stale_after_days) == (5, 2, 0.40, 30)


@pytest.mark.parametrize("kapital, groesse, sektor, je_faktor", [
    (200, 3, 1, 1), (800, 3, 1, 1), (2500, 5, 2, 2), (10000, 8, 2, 3), (50000, 10, 3, 3),
])
def test_gates_je_kapital(kapital, groesse, sektor, je_faktor):
    g = wr.RiskGates.fuer_kapital(kapital)
    assert (g.watchlist_size, g.max_per_sector) == (groesse, sektor)
    # genau je_faktor Titel passen, einer mehr nicht
    assert je_faktor / groesse <= g.max_single_factor_share + 1e-9 < (je_faktor + 1) / groesse
    assert g.stale_after_days == 30


def test_gates_je_kapital_mit_abweichung():
    assert wr.RiskGates.fuer_kapital(2500, stale_after_days=14).stale_after_days == 14


def test_ohne_kontext_nur_strukturpruefung(out):
    out["horizon"] = "anderer Horizont"
    wr.ReviewOutput.model_validate(out)  # ohne Eingabe kein Abgleich


def test_json_dump_nutzt_alias_in(inp, out):
    res = wr.validate_output(out, inp)
    dumped = res.model_dump(mode="json", by_alias=True)
    assert dumped["replacements"][0]["in"] == "JPM"
    wr.validate_output(dumped, inp)


# --- JSON-Schema --------------------------------------------------------------------------------------------

def test_schema_dateien_aktuell():
    for path, schema in ((wr.INPUT_SCHEMA_PATH, wr.input_schema()), (wr.OUTPUT_SCHEMA_PATH, wr.output_schema())):
        assert json.loads(path.read_text(encoding="utf-8")) == schema, \
            f"{path.name} veraltet: python -m find_stocks.watchlist_review schema"


def test_schema_inhalt():
    s = wr.output_schema()
    assert s["additionalProperties"] is False
    assert s["$defs"]["Action"]["enum"] == ["KEEP", "WATCH_PULLBACK", "TRIM_OR_EXIT", "REPLACE"]
    assert "in" in s["$defs"]["Replacement"]["properties"]
    assert "published_at" in s["$defs"]["Source"]["required"]
    assert set(s["$defs"]["ThesisStatus"]["enum"]) == {"intact", "challenged", "stale", "extended"}


def test_prompt_vorhanden():
    assert "KEEP" in wr.prompt() and "stayed_with_prior_list" in wr.prompt()


# --- Eingabe-Kontrakt ---------------------------------------------------------------------------------------

def test_eingabe_doppelter_ticker(inp):
    d = inp.model_dump(mode="json")
    d["current_watchlist"].append("GOOGL")
    with pytest.raises(ValidationError, match="doppelt in current_watchlist"):
        wr.ReviewInput.model_validate(d)


def test_eingabe_ungueltiges_datum(inp):
    d = inp.model_dump(mode="json")
    d["as_of_date"] = "18.12.2026"
    with pytest.raises(ValidationError):
        wr.ReviewInput.model_validate(d)


def test_eingabe_news_zu_unbekanntem_ticker(inp):
    d = inp.model_dump(mode="json")
    d["recent_news"][0]["ticker"] = "XYZ"
    with pytest.raises(ValidationError, match="XYZ"):
        wr.ReviewInput.model_validate(d)


def test_eingabe_news_aus_der_zukunft(inp):
    d = inp.model_dump(mode="json")
    d["recent_news"][0]["published_at"] = "2027-01-02"
    with pytest.raises(ValidationError, match="nach as_of_date"):
        wr.ReviewInput.model_validate(d)


# --- Erlaubte Actions und Form ------------------------------------------------------------------------------

def test_unbekannte_action(inp, out):
    pos(out, "GOOGL")["action"] = "BUY"
    assert "action" in errors(out, inp)


def test_quelle_ohne_datum(inp, out):
    del pos(out, "AVGO")["sources"][0]["published_at"]
    assert "published_at" in errors(out, inp)


def test_zusatzfeld_verboten(inp, out):
    pos(out, "GOOGL")["kursziel"] = 250
    assert "kursziel" in errors(out, inp)


def test_executive_summary_max_drei_saetze(inp, out):
    out["executive_summary"] = "Eins. Zwei. Drei. Vier."
    assert "höchstens 3" in errors(out, inp)


# --- Austausch-Logik ----------------------------------------------------------------------------------------

def test_ersatz_nur_fuer_trim_oder_replace(inp, out):
    pos(out, "TEVA")["action"] = "KEEP"
    assert "ersetzt werden dürfen nur" in errors(out, inp)


def test_replace_ohne_ersatzeintrag(inp, out):
    pos(out, "AVGO")["action"] = "REPLACE"
    assert "AVGO hat Action REPLACE" in errors(out, inp)


def test_ersatz_nicht_aus_universum(inp, out):
    out["replacements"][0]["in"] = "AMZN"
    pos(out, "JPM")["ticker"] = "AMZN"
    msg = errors(out, inp)
    assert "AMZN stammt nicht aus tool_universe" in msg


def test_ersatz_schon_auf_der_liste(inp, out):
    out["replacements"][0]["in"] = "COST"
    out["positions"] = [p for p in out["positions"] if p["ticker"] != "JPM"]
    assert "COST steht schon auf current_watchlist" in errors(out, inp)


def test_bestandsaudit_unvollstaendig(inp, out):
    out["positions"] = [p for p in out["positions"] if p["ticker"] != "COST"]
    assert "keine Position für: COST" in errors(out, inp)


# --- stayed_with_prior_list ---------------------------------------------------------------------------------

def test_stayed_with_prior_list_falsch_true(inp, out):
    out["stayed_with_prior_list"] = True
    assert "stayed_with_prior_list ist true" in errors(out, inp)


def test_stayed_with_prior_list_true_ohne_tausch(inp, out):
    out["positions"] = [p for p in out["positions"] if p["ticker"] != "JPM"]
    out["replacements"] = []
    pos(out, "TEVA")["action"] = "TRIM_OR_EXIT"
    out["stayed_with_prior_list"] = True
    rep = out["risk_gate_report"]
    rep["sector_counts"] = {"Communication Services": 1, "Information Technology": 1, "Health Care": 2,
                            "Consumer Staples": 1}
    rep["factor_shares_approx"] = {"ai_capex": 0.4}
    res = wr.validate_output(out, inp)
    assert res.final_watchlist == inp.current_watchlist


# --- Sektor-Cap ---------------------------------------------------------------------------------------------

def test_sektor_cap_verschwiegen(inp, out):
    # max_per_sector 1: Health Care hätte LLY + NVO, Bericht behauptet trotzdem ok
    d = inp.model_dump(mode="json")
    d["risk_gates"]["max_per_sector"] = 1
    inp1 = wr.ReviewInput.model_validate(d)
    _tausch(out, inp1, "NVO")
    out["risk_gate_report"]["sector_counts"] = {"Communication Services": 1, "Information Technology": 1,
                                                 "Health Care": 2, "Consumer Staples": 1}
    out["risk_gate_report"]["factor_shares_approx"] = {"ai_capex": 0.4, "glp1_pricing": 0.4}
    msg = errors(out, inp1)
    assert "sector_cap_ok ist true" in msg and "Health Care 2" in msg


def test_sektor_cap_offen_gemeldet_ist_gueltig(inp, out):
    d = inp.model_dump(mode="json")
    d["risk_gates"]["max_per_sector"] = 1
    inp1 = wr.ReviewInput.model_validate(d)
    _tausch(out, inp1, "NVO")
    rep = out["risk_gate_report"]
    rep["sector_cap_ok"] = False
    rep["sector_counts"] = {"Communication Services": 1, "Information Technology": 1, "Health Care": 2,
                            "Consumer Staples": 1}
    rep["factor_shares_approx"] = {"ai_capex": 0.4, "glp1_pricing": 0.4}
    rep["violations_or_notes"] = ["Health Care mit 2 Titeln über dem Cap von 1."]
    wr.validate_output(out, inp1)


def test_gate_false_ohne_begruendung(inp, out):
    out["risk_gate_report"]["sector_cap_ok"] = False
    out["risk_gate_report"]["violations_or_notes"] = []
    assert "violations_or_notes ist leer" in errors(out, inp)


def test_sector_counts_falsch(inp, out):
    out["risk_gate_report"]["sector_counts"]["Health Care"] = 2
    assert "sector_counts" in errors(out, inp)


# --- Faktor-Anteil ------------------------------------------------------------------------------------------

def test_faktor_klumpen_verschwiegen(inp, out):
    _tausch(out, inp, "MSFT")  # ai_capex dann 3 von 5 = 60 %
    out["risk_gate_report"]["sector_counts"] = {"Communication Services": 1, "Information Technology": 2,
                                                 "Health Care": 1, "Consumer Staples": 1}
    out["risk_gate_report"]["factor_shares_approx"] = {"ai_capex": 0.6, "cloud": 0.4}
    msg = errors(out, inp)
    assert "factor_concentration_ok ist true" in msg and "ai_capex 60%" in msg


def test_faktor_anteil_falsch_gerechnet(inp, out):
    out["risk_gate_report"]["factor_shares_approx"]["ai_capex"] = 0.2
    assert "factor_shares_approx[ai_capex]" in errors(out, inp)


def test_faktor_genau_am_limit_ist_ok(inp, out):
    res = wr.validate_output(out, inp)
    shares = wr.factor_shares([p for p in res.positions if p.ticker in res.final_watchlist])
    assert shares["ai_capex"] == pytest.approx(0.4)
    assert res.risk_gate_report.factor_concentration_ok


# --- Watchlist-Größe ----------------------------------------------------------------------------------------

def test_watchlist_groesse_verschwiegen(inp, out):
    # TEVA raus ohne Ersatz-Position -> nur 4 Titel
    out["positions"] = [p for p in out["positions"] if p["ticker"] != "JPM"]
    out["replacements"] = []
    pos(out, "TEVA")["action"] = "TRIM_OR_EXIT"
    inp4 = wr.ReviewInput.model_validate({**inp.model_dump(mode="json"),
                                          "risk_gates": {**inp.risk_gates.model_dump(), "watchlist_size": 6}})
    out["stayed_with_prior_list"] = True
    out["risk_gate_report"]["sector_counts"] = {"Communication Services": 1, "Information Technology": 1,
                                                 "Health Care": 2, "Consumer Staples": 1}
    out["risk_gate_report"]["factor_shares_approx"] = {"ai_capex": 0.4}
    assert "watchlist_size_ok ist true" in errors(out, inp4)


# --- Closed World und Datenlücken ---------------------------------------------------------------------------

def test_erfundener_kurs(inp, out):
    pos(out, "GOOGL")["price_snapshot"]["price"] = 199.0
    assert "weicht vom Universum" in errors(out, inp)


def test_fehlender_snapshot_wert_muss_in_data_gaps(inp, out):
    _tausch(out, inp, "NEE")  # NEE: Kurs und Deltas fehlen im Universum
    out["risk_gate_report"]["sector_counts"] = {"Communication Services": 1, "Information Technology": 1,
                                                 "Health Care": 1, "Consumer Staples": 1, "Utilities": 1}
    out["risk_gate_report"]["factor_shares_approx"] = {"ai_capex": 0.4, "rates_credit": 0.2}
    msg = errors(out, inp)
    assert "NEE: price fehlt im Universum, gehört in data_gaps" in msg
    pos(out, "NEE")["data_gaps"] = ["price", "delta_1m_pct", "delta_ytd_pct"]
    wr.validate_output(out, inp)
    pos(out, "NEE")["price_snapshot"]["price"] = 70.0
    assert "price_snapshot.price = 70.0 steht nicht im Universum" in errors(out, inp)


def test_qualitaetspruefung_verlangt_bilanzluecken(inp, out):
    pos(out, "JPM")["data_gaps"] = []
    wr.validate_output(out, inp)  # ohne Flag nur Snapshot-Felder
    d = inp.model_dump(mode="json")
    d["risk_gates"]["min_fcf_or_quality_check"] = True
    msg = errors(out, wr.ReviewInput.model_validate(d))
    assert "JPM: Qualitätsprüfung verlangt, fcf_yield_pct fehlt" in msg


def test_fremder_faktor_tag(inp, out):
    pos(out, "COST")["factor_tags"].append("ai_capex")
    assert "factor_tags ai_capex stehen nicht im Universum" in errors(out, inp)


def test_quelle_nicht_in_news(inp, out):
    pos(out, "AVGO")["sources"][0]["headline"] = "Erfundene Meldung"
    assert "steht nicht in recent_news" in errors(out, inp)


def test_quelle_falsches_datum(inp, out):
    pos(out, "AVGO")["sources"][0]["published_at"] = "2026-12-12"
    assert "recent_news sagt 2026-12-11" in errors(out, inp)


def test_veraltete_quelle_ohne_stale_flag(inp, out):
    pos(out, "TEVA")["sources"][1]["stale_flag"] = False
    assert "94 Tage alt" in errors(out, inp)


def test_keep_mit_zu_vielen_veralteten_quellen(inp, out):
    d = inp.model_dump(mode="json")
    d["risk_gates"]["max_stale_sources_per_position"] = 0
    inp0 = wr.ReviewInput.model_validate(d)
    assert "GOOGL: KEEP mit 1 veralteten Quellen" in errors(out, inp0)
    out["risk_gate_report"]["violations_or_notes"].append("GOOGL: Q3-Bericht älter als 30 Tage.")
    wr.validate_output(out, inp0)


# --- Gesamte Antwort (Markdown + JSON) ----------------------------------------------------------------------

def test_genau_ein_json_block(text):
    with pytest.raises(wr.ReviewResponseError, match="gefunden: 2"):
        wr.extract_json(text + "\n```json\n{}\n```\n")
    with pytest.raises(wr.ReviewResponseError, match="gefunden: 0"):
        wr.extract_json("nur Text")


def test_tabelle_passt_nicht_zum_json(inp, text):
    bad = text.replace("| AVGO | WATCH_PULLBACK |", "| AVGO | KEEP |", 1)
    with pytest.raises(wr.ReviewResponseError, match="AVGO KEEP gegen WATCH_PULLBACK"):
        wr.parse_response(bad, inp)


def test_tabelle_fehlt_ticker(inp, text):
    bad = "\n".join(line for line in text.splitlines() if not line.startswith("| JPM |"))
    with pytest.raises(wr.ReviewResponseError, match="nur im JSON: JPM"):
        wr.parse_response(bad, inp)


def test_cli_check(capsys):
    assert wr.main(["check", str(FIX / "eingabe.json"), str(FIX / "antwort.md")]) == 0
    assert "GOOGL, AVGO, LLY, COST, JPM" in capsys.readouterr().out


# --- Hilfen -------------------------------------------------------------------------------------------------

def _tausch(out, inp, neu):
    """TEVA gegen `neu` aus dem Universum tauschen (Position aus den Universumsdaten bauen)."""
    u = inp.universe[neu]
    jpm = pos(out, "JPM")
    jpm.update({
        "ticker": neu, "sector": u.sector, "factor_tags": list(u.factor_tags),
        "price_snapshot": {"price": u.price, "currency": u.currency,
                           "delta_1m_pct": u.delta_1m_pct, "delta_ytd_pct": u.delta_ytd_pct},
        "data_gaps": [], "sources": [],
    })
    out["replacements"][0]["in"] = neu


def test_londoner_pence_sind_eine_gueltige_waehrung():
    assert wr.UniverseItem(ticker="SHEL.L", price=2700.0, currency="GBp").currency == "GBp"
    with pytest.raises(ValidationError):
        wr.UniverseItem(ticker="SHEL.L", price=2700.0, currency="gbp")
