import pytest

from find_stocks.finanzkern import vermietung as vm


def _a(**kw):
    base = dict(kaufpreis=300_000, eigenkapital=80_000, zins=0.036, tilgung=0.02, kaltmiete=1_100, land="NW")
    base.update(kw)
    return vm.Vermietung(**base)


def test_kennzahlen():
    e = vm.rechne(_a())
    assert e.kaufpreisfaktor == pytest.approx(300_000 / 13_200)
    assert e.mietrendite_brutto == pytest.approx(13_200 / 300_000)
    assert e.mietrendite_netto < e.mietrendite_brutto


def test_negative_cashflow_flag_and_more_rent_helps():
    schwach = vm.rechne(_a(kaltmiete=700))
    assert schwach.cashflow_monat1 < 0 and schwach.nachschuss_gesamt > 0
    assert any("negativ" in h for h in schwach.hinweise)
    stark = vm.rechne(_a(kaltmiete=1_500))
    assert stark.immobilie.nach_jahren(20) > schwach.immobilie.nach_jahren(20)


def test_afa_lowers_tax_so_cashflow_higher():
    mit = vm.rechne(_a(afa_satz=0.03)).cashflow_monat1
    ohne = vm.rechne(_a(afa_satz=0.0)).cashflow_monat1
    assert mit > ohne


def test_speculation_tax_within_ten_years_only():
    kurz = vm.rechne(_a(wertsteigerung=0.05, jahre=9))
    steuerfrei = vm.rechne(_a(wertsteigerung=0.05, jahre=9, grenzsteuersatz=0.0))
    assert steuerfrei.immobilie.nach_jahren(9) > kurz.immobilie.nach_jahren(9)
    # Monat 121: die Verkaufssteuer entfällt, das Vermögen springt über den normalen Monatszuwachs hinaus
    m = vm.rechne(_a(wertsteigerung=0.05, jahre=11)).immobilie.monate
    assert m[120] - m[119] > 10_000 and m[119] - m[118] < 10_000


def test_follow_up_rate_and_validation():
    flat = vm.rechne(_a(bindung_jahre=10, anschlusszins=0.036)).immobilie.nach_jahren(20)
    hoch = vm.rechne(_a(bindung_jahre=10, anschlusszins=0.07)).immobilie.nach_jahren(20)
    assert hoch < flat
    with pytest.raises(ValueError):
        vm.rechne(_a(kaltmiete=0))
    with pytest.raises(ValueError):
        vm.rechne(_a(land="XX"))
