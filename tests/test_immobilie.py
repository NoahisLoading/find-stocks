import pytest

from find_stocks.finanzkern import immobilie as im


def _a(**kw):
    base = dict(kaufpreis=400_000, eigenkapital=100_000, zins=0.036, tilgung=0.02, miete=1_300, land="NW")
    base.update(kw)
    return im.KaufMiete(**base)


def test_nebenkosten_by_state():
    assert im.nebenkosten_quote(_a(land="BY")) == pytest.approx(0.035 + 0.0357 + 0.02)
    assert im.nebenkosten_quote(_a(land="NW")) > im.nebenkosten_quote(_a(land="BY"))


def test_loan_and_rate():
    e = im.rechne(_a())
    assert e.kaufnebenkosten == pytest.approx(400_000 * (0.065 + 0.0357 + 0.02))
    assert e.darlehen == pytest.approx(400_000 + e.kaufnebenkosten - 100_000)
    assert e.rate == pytest.approx(e.darlehen * 0.056 / 12)


def test_appreciation_helps_buyer_and_zero_growth_hurts():
    gut = im.rechne(_a(wertsteigerung=0.04)).kaufen.nach_jahren(20)
    schlecht = im.rechne(_a(wertsteigerung=0.0)).kaufen.nach_jahren(20)
    assert gut > schlecht
    assert im.rechne(_a(wertsteigerung=0.0)).mieten.nach_jahren(20) > schlecht


def test_higher_follow_up_rate_lowers_buyer():
    flat = im.rechne(_a(bindung_jahre=10, anschlusszins=0.036)).kaufen.nach_jahren(25)
    hoch = im.rechne(_a(bindung_jahre=10, anschlusszins=0.06)).kaufen.nach_jahren(25)
    assert hoch < flat


def test_debt_free_buyer_keeps_value_without_costs():
    e = im.rechne(_a(eigenkapital=400_000 * 1.1207, miete=0.0, wertsteigerung=0.0, instandhaltung=0.0))
    assert e.darlehen == pytest.approx(0.0, abs=1e-6)
    assert e.kaufen.nach_jahren(10) == pytest.approx(400_000, rel=1e-6)


def test_open_loan_hint_and_validation():
    e = im.rechne(_a(tilgung=0.01, jahre=10))
    assert any("Restschuld" in h for h in e.hinweise)
    with pytest.raises(ValueError):
        im.rechne(_a(land="XX"))
    with pytest.raises(ValueError):
        im.rechne(_a(kaufpreis=0))


def test_equity_above_price_stays_in_etf_for_the_buyer():
    e = im.rechne(_a(kaufpreis=100_000, eigenkapital=300_000, wertsteigerung=0.0, etf_rendite=0.0, miete=0.0,
                     instandhaltung=0.0))
    assert e.darlehen == 0.0
    assert any("übersteigt" in h for h in e.hinweise)
    assert e.kaufen.nach_jahren(10) == pytest.approx(300_000 - e.kaufnebenkosten)   # Haus plus Rest im ETF
