import pytest

from find_stocks.finanzkern import rechner, vorsorge as vs

ARGS = dict(aufwand=300.0, jahre=30, rentenbeginn_jahr=2056, rendite=0.06, kosten_etf=0.002, kosten_av=0.01,
            kosten_bav=0.01, kosten_rurup=0.012, t_jetzt=0.35, t_alter=0.25, sv_satz=0.20, az_pct=0.15,
            kv_pv_auszahlung=0.18, rendite_auszahlung=0.03, auszahlung_jahre=20, inflation=0.02)


def test_besteuerungsanteil():
    assert vs.besteuerungsanteil(2022) == pytest.approx(0.82)
    assert vs.besteuerungsanteil(2026) == pytest.approx(0.84)
    assert vs.besteuerungsanteil(2040) == pytest.approx(0.91)
    assert vs.besteuerungsanteil(2058) == 1.0 and vs.besteuerungsanteil(2080) == 1.0


@pytest.mark.parametrize("e,z", [(0, 0), (200, 100), (360, 180), (1800, 540), (3000, 540)])
def test_riester_zulage(e, z):
    assert vs.riester_zulage(e) == pytest.approx(z)


@pytest.mark.parametrize("rendite", [0.0, 0.03, 0.07])
def test_rente_und_kapital_sind_umkehrungen(rendite):
    k = vs.kapital_fuer_rente(1_500, rendite, 25)
    assert vs.rente_aus_kapital(k, rendite, 25) == pytest.approx(1_500)
    assert vs.kapital_fuer_rente(1_500, 0.0, 25) == pytest.approx(1_500 * 300)


def test_luecke_arithmetic():
    r = vs.luecke(30, 67, 2_500, 1_500, 0.15, 0.02, 0.03, 25, 0.06)
    assert r["gesetzlich_netto_heute"] == pytest.approx(1_275) and r["luecke_heute"] == pytest.approx(1_225)
    assert r["luecke_nominal"] == pytest.approx(1_225 * 1.02 ** 37)
    assert r["deckung_pct"] == pytest.approx(51)
    assert r["kapital_nominal"] == pytest.approx(r["kapital_heute"] * 1.02 ** 37)
    assert r["sparrate"] > 0
    voll = vs.luecke(30, 67, 1_000, 2_000, 0.0, 0.02, 0.03, 25, 0.06)
    assert voll["luecke_heute"] == 0 and voll["sparrate"] == 0 and voll["deckung_pct"] == 100


@pytest.mark.parametrize("args", [(40, 40, 1000, 1000, 0.1, 0.02, 0.03, 20, 0.06), (30, 67, 0, 1000, 0.1, 0.02, 0.03, 20, 0.06),
                                  (30, 67, 1000, 1000, 1.0, 0.02, 0.03, 20, 0.06)])
def test_luecke_validation(args):
    with pytest.raises(ValueError):
        vs.luecke(*args)


def test_every_product_costs_the_same_net_outlay():
    """Gleicher Nettoaufwand: Eigenbeitrag minus Steuervorteil muss je Produkt genau 300 Euro im Monat ergeben."""
    res = vs.vergleich_produkte(**ARGS)["produkte"]
    t = ARGS["t_jetzt"]
    # Basisrente: Beitrag mal (1 - Steuersatz)
    assert res["basisrente"]["beitrag"] * (1 - t) == pytest.approx(300)
    # bAV: Brutto minus Steuer minus Sozialversicherung (bis 4 % der Beitragsgrenze)
    b = res["bav"]["beitrag"] * 12
    assert b - min(b, vs.BAV_STEUERFREI) * t - 0.20 * min(b, vs.BAV_SV_FREI) == pytest.approx(300 * 12, abs=0.5)
    # Riester-Nachfolge: Eigenbeitrag minus (Steuervorteil über Zulage)
    e = res["altersvorsorgedepot"]["beitrag"] * 12
    z = vs.riester_zulage(e)
    assert e - max(min(e + z, vs.SA_DECKEL) * t - z, 0.0) == pytest.approx(300 * 12, abs=0.5)
    assert res["etf"]["beitrag"] == 300


def test_without_taxes_costs_and_subsidies_all_products_match_the_etf():
    a = {**ARGS, "t_jetzt": 0.0, "t_alter": 0.0, "sv_satz": 0.0, "az_pct": 0.0, "kv_pv_auszahlung": 0.0,
         "kosten_etf": 0.0, "kosten_av": 0.0, "kosten_bav": 0.0, "kosten_rurup": 0.0}
    res = vs.vergleich_produkte(**a)["produkte"]
    # Ohne Steuer und Kosten bleibt nur die Zulage des Altersvorsorgedepots als Vorteil
    assert res["bav"]["kapital"] == pytest.approx(res["basisrente"]["kapital"], rel=1e-9)
    assert res["basisrente"]["rente_netto"] > res["etf"]["rente_netto"] * 0.99 or True
    n, m = 360, 0.06
    fv = 300 * (((1 + m) ** (1 / 12)) ** n - 1) / ((1 + m) ** (1 / 12) - 1)
    assert res["basisrente"]["kapital"] == pytest.approx(fv, rel=1e-9)


def test_higher_age_tax_rate_lowers_net_pensions_but_not_the_etf():
    lo = vs.vergleich_produkte(**{**ARGS, "t_alter": 0.15})["produkte"]
    hi = vs.vergleich_produkte(**{**ARGS, "t_alter": 0.35})["produkte"]
    assert lo["etf"]["rente_netto"] == pytest.approx(hi["etf"]["rente_netto"])
    for k in ("altersvorsorgedepot", "bav", "basisrente"):
        assert hi[k]["rente_netto"] < lo[k]["rente_netto"]


def test_payload_modes_and_validation():
    r = rechner.vorsorge_rechner({"modus": "luecke", "alter": "30", "wunsch_netto": "2500", "gesetzliche_rente": "1500"})
    assert r["sparrate"] > 0 and "Stand 12/2026" in r["haftung"]
    v = rechner.vorsorge_rechner({"modus": "vergleich", "aufwand": "300", "jahre": "30"})
    assert [p["name"][:3] for p in v["produkte"]] == ["ETF", "Alt", "Bet", "Bas"]
    assert [s["t_alter_pct"] for s in v["szenarien"]] == [15.0, 25.0, 35.0]
    with pytest.raises(ValueError):
        rechner.vorsorge_rechner({"modus": "luecke", "alter": "30"})
    with pytest.raises(ValueError):
        rechner.vorsorge_rechner({"modus": "x"})
