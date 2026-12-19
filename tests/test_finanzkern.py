import pytest

from find_stocks.finanzkern import kredit, vergleich


def test_rate_matches_hand_calculation():
    # 200.000 € zu 4 % über 20 Jahre: bekannte Annuität ca. 1.211,96 €
    assert kredit.rate(200_000, 0.04, 240) == pytest.approx(1211.96, abs=0.01)


def test_zero_interest():
    assert kredit.rate(120_000, 0.0, 120) == pytest.approx(1000.0)


def test_rate_from_tilgung():
    assert kredit.rate_aus_tilgung(300_000, 0.035, 0.02) == pytest.approx(1375.0)


def test_plan_pays_off_exactly():
    r = kredit.rate(200_000, 0.04, 240)
    p = kredit.plan(200_000, 0.04, r, 240)
    assert len(p) == 240 and p[-1].rest == pytest.approx(0.0, abs=0.01)
    assert p[0].zins == pytest.approx(200_000 * 0.04 / 12)
    assert sum(m.tilgung for m in p) == pytest.approx(200_000, abs=0.01)


def test_higher_follow_up_rate_costs_more_interest():
    r = kredit.rate(200_000, 0.03, 300)
    flat = kredit.plan(200_000, 0.03, r, 300, 120, 0.03)
    hoch = kredit.plan(200_000, 0.03, r, 300, 120, 0.05)
    assert sum(m.zins for m in hoch) > sum(m.zins for m in flat)
    assert hoch[-1].rest == pytest.approx(0.0, abs=0.01)
    assert hoch[130].tilgung + hoch[130].zins > flat[130].tilgung + flat[130].zins


def test_restschuld_decreases():
    r = kredit.rate(100_000, 0.04, 240)
    assert kredit.restschuld(100_000, 0.04, r, 60) < kredit.restschuld(100_000, 0.04, r, 12) < 100_000


def test_invalid_term():
    with pytest.raises(ValueError):
        kredit.rate(1000, 0.04, 0)


def test_etf_no_gain_no_tax_and_tax_reduces_value():
    v0 = vergleich.etf_sparplan(10_000, [0.0] * 120, 0.0)
    assert v0.nach_jahren(10) == pytest.approx(10_000)
    v = vergleich.etf_sparplan(10_000, [200.0] * 120, 0.07)
    brutto = vergleich.etf_sparplan(10_000, [200.0] * 120, 0.07, freibetrag=1e12)
    assert v.nach_jahren(10) < brutto.nach_jahren(10)
    assert v.eingezahlt == pytest.approx(34_000)
