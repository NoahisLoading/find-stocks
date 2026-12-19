import pytest

from find_stocks.finanzkern import kredit, kredit_rechner as kr, rechner


def test_lauf_matches_annuity():
    rate = kredit.rate(200_000, 0.04, 240)
    r = kr.lauf(200_000, 0.04, rate)
    assert r.monate == 240 and r.zinsen == pytest.approx(rate * 240 - 200_000, abs=0.5)


def test_sondertilgung_shortens_and_saves_interest():
    r = kr.sondertilgung(300_000, 0.036, 0.02, 5_000)
    assert r["mit"]["monate"] < r["ohne"]["monate"] and r["zinsersparnis"] > 0
    assert kr.sondertilgung(300_000, 0.036, 0.02, 0)["zinsersparnis"] == pytest.approx(0.0)


def test_rate_below_interest_is_rejected():
    with pytest.raises(ValueError, match="Zinsen"):
        kr.lauf(100_000, 0.06, 100)


def test_umschuldung_cheaper_rate_and_costs():
    u = kr.umschuldung(200_000, 0.05, 1_500, 0.035, 4_000)
    assert u["ersparnis"] > 0 and u["monate_kuerzer"] > 0 and u["gewinnschwelle_monate"] > 0
    teuer = kr.umschuldung(200_000, 0.05, 1_500, 0.049, 40_000)
    assert teuer["ersparnis"] < 0
    assert kr.umschuldung(200_000, 0.05, 1_500, 0.05, 0)["ersparnis"] == pytest.approx(0.0, abs=1e-6)


def test_ratenkredit_breakeven_depends_on_etf_return():
    low = kr.ratenkredit_gegen_etf(10_000, 0.06, 3, 30_000, 20_000, 0.03)
    high = kr.ratenkredit_gegen_etf(10_000, 0.06, 3, 30_000, 20_000, 0.09)
    assert low["unterschied"] < 0 < high["unterschied"]
    assert 0.06 < low["etf_rendite_schwelle"] < 0.08       # Steuer hebt die Schwelle über den Kreditzins
    assert low["kreditkosten"] == pytest.approx(low["rate"] * 36 - 10_000)
    with pytest.raises(ValueError):
        kr.ratenkredit_gegen_etf(10_000, 0.06, 3, 5_000, 5_000, 0.06)


def test_payload_modes_and_errors():
    r = rechner.kredit_rechner({"modus": "ratenkredit", "betrag": "10000", "kredit_zins": "6", "jahre": "3",
                                "etf_wert": "30000", "etf_kosten": "20000"})
    assert r["etf_rendite_schwelle"] == pytest.approx(6.6, abs=0.2) and "keine Anlage" in r["haftung"]
    s = rechner.kredit_rechner({"modus": "sondertilgung", "darlehen": "300000", "zins": "3.6", "tilgung": "2",
                                "sonder_pa": "5000"})
    assert [p["jahr"] for p in s["restschuld_mit"]] == [5, 10, 15]
    with pytest.raises(ValueError):
        rechner.kredit_rechner({"modus": "umschuldung", "restschuld": "100000"})
    with pytest.raises(ValueError):
        rechner.kredit_rechner({"modus": "x"})
