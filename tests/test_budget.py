import pytest

from find_stocks.finanzkern import budget, rechner


def test_uebersicht_sums():
    u = budget.uebersicht(2800, {"wohnen": 900, "lebensmittel": 350, "freizeit": 250}, 300)
    assert u["ausgaben"] == 1500 and u["notwendig"] == 1250 and u["wuensche"] == 250
    assert u["frei"] == pytest.approx(1000) and u["sparquote_pct"] == pytest.approx(300 / 2800 * 100)
    a = u["anteile_pct"]
    assert sum(a.values()) == pytest.approx(100)


def test_negative_free_amount_is_reported_not_hidden():
    u = budget.uebersicht(1000, {"wohnen": 900, "freizeit": 300}, 0)
    assert u["frei"] == pytest.approx(-200) and u["moegliche_sparquote_pct"] == 0


def test_validation():
    with pytest.raises(ValueError):
        budget.uebersicht(0, {}, 0)
    with pytest.raises(ValueError):
        budget.uebersicht(1000, {"wohnen": -1}, 0)


def test_etf_verlauf_zero_return_and_tax():
    v0 = budget.etf_verlauf(100, 0.0, [10])[0]
    assert v0["wert"] == pytest.approx(12_000) and v0["eingezahlt"] == 12_000
    v = budget.etf_verlauf(100, 0.06, [10])[0]
    assert v["wert"] > v["eingezahlt"]


def test_tilgung_oder_etf_threshold_above_loan_rate():
    low = budget.tilgung_oder_etf(200_000, 0.04, 0.02, 300, 0.02)
    high = budget.tilgung_oder_etf(200_000, 0.04, 0.02, 300, 0.08)
    assert low["unterschied"] > 0 > high["unterschied"]           # niedrige Rendite: Tilgung vorn
    assert 0.04 < low["etf_rendite_schwelle"] < 0.06              # Steuer hebt die Schwelle über den Kreditzins
    assert low["monate_schuldenfrei_mit"] < low["horizont_monate"]


def test_tilgung_oder_etf_at_zero_return_is_the_saved_interest():
    r = budget.tilgung_oder_etf(120_000, 0.05, 0.02, 250, 0.0)
    # ohne Rendite bleibt dem ETF-Weg alles Eingezahlte, dem Tilgungsweg zusätzlich die gesparten Zinsen
    assert r["tilgung"] > r["etf"]


def test_payload():
    r = rechner.budget_rechner({"netto": "2800", "wohnen": "900", "lebensmittel": "350", "freizeit": "250",
                                "sparrate": "300", "darlehen": "100000", "zins": "4", "tilgung": "2"})
    assert r["frei"] == pytest.approx(1000) and [x["jahre"] for x in r["freier_betrag_etf"]] == [10, 20, 30]
    assert r["tilgung_oder_etf"]["etf_rendite_schwelle"] > 4 and "keine Anlage" in r["haftung"]
    r2 = rechner.budget_rechner({"netto": "1000", "wohnen": "1200"})
    assert r2["frei"] < 0 and r2["freier_betrag_etf"] == [] and r2["tilgung_oder_etf"] is None
    with pytest.raises(ValueError, match="netto"):
        rechner.budget_rechner({"wohnen": "100"})
