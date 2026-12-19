import pytest

from find_stocks.finanzkern import rechner

KM = dict(kaufpreis="400000", eigenkapital="100000", zins="3.6", tilgung="2", miete="1300")


def test_percent_inputs_and_zinsszenarien():
    r = rechner.kaufen_mieten({**KM, "bindung_jahre": "10", "jahre": "20"})
    assert [s["plus_punkte"] for s in r["zinsszenarien"]] == [0.0, 2.0, 4.0]
    assert [s["anschlusszins_pct"] for s in r["zinsszenarien"]] == [3.6, 5.6, 7.6]
    a = [s["a"] for s in r["zinsszenarien"]]
    assert a[0] > a[1] > a[2]            # höherer Anschlusszins, weniger Vermögen beim Käufer
    assert r["rate"] == pytest.approx(r["darlehen"] * 0.056 / 12, abs=0.01)
    assert [p["jahr"] for p in r["kaufen"]] == [5, 10, 15, 20]


def test_no_scenarios_without_binding_period():
    assert rechner.kaufen_mieten(KM)["zinsszenarien"] == []


def test_vermietung_payload():
    r = rechner.vermieten({"kaufpreis": "300000", "eigenkapital": "80000", "zins": "3.6", "tilgung": "2",
                           "kaltmiete": "1100", "grenzsteuersatz": "42"})
    assert r["mietrendite_brutto"] == pytest.approx(4.4)
    assert "keine Anlage" in r["haftung"] and r["ende"]["etf"] > 0


def test_missing_and_invalid_input():
    with pytest.raises(ValueError, match="miete"):
        rechner.kaufen_mieten({k: v for k, v in KM.items() if k != "miete"})
    with pytest.raises(ValueError):
        rechner.kaufen_mieten({**KM, "zins": "abc"})
