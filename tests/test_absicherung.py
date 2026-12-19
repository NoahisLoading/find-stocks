import pytest

from find_stocks.finanzkern import absicherung as ab, rechner


def test_notgroschen_basics():
    r = ab.notgroschen(1800, 3, 2000, 300, 0.0)
    assert r["soll"] == 5400 and r["fehlt"] == 3400 and r["reichweite_monate"] == pytest.approx(2000 / 1800)
    assert r["monate_bis_ziel"] == 12          # 3400 / 300 = 11,3 -> 12
    assert ab.notgroschen(1800, 3, 6000, 0, 0.0)["monate_bis_ziel"] == 0
    assert ab.notgroschen(1800, 3, 0, 0, 0.0)["monate_bis_ziel"] is None


def test_notgroschen_zins_verkuerzt():
    ohne = ab.notgroschen(1800, 6, 1000, 200, 0.0)["monate_bis_ziel"]
    mit = ab.notgroschen(1800, 6, 1000, 200, 0.04)["monate_bis_ziel"]
    assert mit <= ohne


def test_ausfall():
    r = ab.einkommensausfall(2800, 1800, 900, 0, 3000)
    assert r["bedarf"] == 2800 and r["luecke"] == 1900 and r["monate_aus_ruecklage"] == pytest.approx(3000 / 1900)
    assert r["deckung_pct"] == pytest.approx(900 / 2800 * 100)
    voll = ab.einkommensausfall(2000, 1500, 2500, 0, 0)
    assert voll["luecke"] == 0 and voll["deckung_pct"] == 100 and voll["monate_aus_ruecklage"] is None
    assert ab.einkommensausfall(2800, 1800, 0, 0, 0, 0.7)["bedarf"] == pytest.approx(1960)


def test_todesfall_barwert():
    r = ab.todesfall(2000, 10, 500, 100000, 20000, 30000, 0.0)
    assert r["kapital_bedarf"] == pytest.approx(1500 * 120)
    assert r["gesamt"] == pytest.approx(280000) and r["fehlt"] == pytest.approx(230000)
    pos = ab.todesfall(2000, 10, 500, 0, 0, 0, 0.04)
    assert pos["kapital_bedarf"] < 1500 * 120
    assert ab.todesfall(1000, 5, 2000, 0, 0, 0, 0.03)["fehlt"] == 0


@pytest.mark.parametrize("fn,args", [
    (ab.notgroschen, (0, 3, 0, 0, 0)), (ab.notgroschen, (1000, 3, -1, 0, 0)),
    (ab.einkommensausfall, (0, 0, 0, 0, 0)), (ab.einkommensausfall, (1000, 0, 0, 0, 0, 1.5)),
    (ab.todesfall, (1000, 0, 0, 0, 0, 0, 0)),
])
def test_validation(fn, args):
    with pytest.raises(ValueError):
        fn(*args)


def test_payload():
    assert rechner.absicherung_rechner({"fixkosten": "1800"})["soll"] == 5400
    r = rechner.absicherung_rechner({"modus": "ausfall", "netto": "2800", "leistung": "900", "fixkosten": "1800"})
    assert r["luecke"] == 1900 and "empfohlen" in r["haftung"]
    t = rechner.absicherung_rechner({"modus": "todesfall", "bedarf": "2500"})
    assert t["kapital_bedarf"] > 0
    with pytest.raises(ValueError):
        rechner.absicherung_rechner({"modus": "x"})
    with pytest.raises(ValueError):
        rechner.absicherung_rechner({"modus": "notgroschen"})
