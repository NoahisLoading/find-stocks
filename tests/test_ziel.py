import pytest

from find_stocks.finanzkern import rechner, ziel


def test_rate_and_duration_are_inverse():
    rate = ziel.rate_fuer_ziel(100_000, 0, 0.06, 15)
    assert ziel.dauer_fuer_ziel(100_000, 0, rate, 0.06) == 180
    assert ziel.dauer_fuer_ziel(100_000, 0, rate * 0.9, 0.06) > 180


def test_start_capital_lowers_rate_and_zero_rate_if_already_there():
    assert ziel.rate_fuer_ziel(100_000, 30_000, 0.06, 15) < ziel.rate_fuer_ziel(100_000, 0, 0.06, 15)
    assert ziel.rate_fuer_ziel(10_000, 50_000, 0.06, 5) == 0.0


def test_inflation_and_lower_return_raise_the_rate():
    base = ziel.rate_fuer_ziel(100_000, 0, 0.06, 15)
    assert ziel.rate_fuer_ziel(100_000, 0, 0.06, 15, inflation=0.02) > base
    assert ziel.rate_fuer_ziel(100_000, 0, 0.03, 15) > base


def test_dynamic_raises_shorten_time():
    assert ziel.dauer_fuer_ziel(200_000, 0, 300, 0.06, dynamik=0.05) < ziel.dauer_fuer_ziel(200_000, 0, 300, 0.06)


def test_unreachable_goal_and_validation():
    assert ziel.dauer_fuer_ziel(1_000_000, 0, 10, 0.0) is None
    with pytest.raises(ValueError):
        ziel.rate_fuer_ziel(0, 0, 0.06, 10)


def test_payload_modes():
    r = rechner.ziel_rechner({"modus": "rate", "ziel": "100000", "jahre": "15", "rendite": "6"})
    assert [s["rendite_pct"] for s in r["szenarien"]] == [2.0, 4.0, 6.0]
    assert r["szenarien"][0]["rate"] > r["szenarien"][-1]["rate"] == r["rate"]
    assert r["ertrag"] == pytest.approx(100_000 - r["eingezahlt"], abs=0.02)
    d = rechner.ziel_rechner({"modus": "dauer", "ziel": "100000", "rate": "373.3", "rendite": "6"})
    assert d["monate"] == pytest.approx(180, abs=1)
    with pytest.raises(ValueError):
        rechner.ziel_rechner({"modus": "dauer", "ziel": "100000"})
    with pytest.raises(ValueError):
        rechner.ziel_rechner({"ziel": "100000", "modus": "x"})
