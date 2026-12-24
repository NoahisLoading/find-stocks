"""Klumpen-Ampel unter Depot › Verteilung: zählt den größten Sektor, das größte Land und die größte Fremdwährung.
Früher stand dort „Sektoren: 2 verschieden“ grün, auch wenn neun von zehn Aktien aus demselben Sektor kamen."""
import numpy as np
import pandas as pd

from find_stocks import data, db, portfolio
from find_stocks.web import extras
from tests.test_integration import seed_universe


def _depot(conn, aktien):
    seed_universe(conn, 3)
    portfolio.create_profile(conn, "K", 100_000, "tr", "bestpreis")
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=300)
    rng = np.random.default_rng(1)
    for fx, kurs in (("EURUSD=X", 1.1), ("EURGBP=X", 0.85)):
        data.store_prices(conn, fx, pd.DataFrame({k: kurs for k in ("Open", "High", "Low", "Close")} | {"Volume": 0}, index=idx))
    for i, (tk, name, market, cur, sektor) in enumerate(aktien):
        conn.execute("INSERT INTO securities (ticker, name, market, currency, sector) VALUES (?,?,?,?,?)",
                     (tk, name, market, cur, sektor))
        c = 100 * np.exp(np.cumsum(rng.normal(0, .01, 300)))
        data.store_prices(conn, tk, pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * .99, "Close": c, "Volume": 1e6}, index=idx))
        portfolio.buy(conn, "K", tk, 40, float(c[-1]), stop=float(c[-1]) * .9, currency=cur, horizon="mittel")
    return extras.risk_payload(conn, "K")


def _licht(risk, label):
    return next(x for x in risk["lights"] if x["label"] == label)


def test_neun_von_zehn_im_selben_sektor_sind_nicht_gruen(home):
    risk = _depot(db.connect(), [(f"T{i}X", f"Tech {i}", "us", "USD", "Technologie") for i in range(9)]
                  + [("VERS.DE", "Versicherung", "de", "EUR", "Finanzen")])
    sektor, land, waehrung = (_licht(risk, x) for x in ("Größter Sektor", "Größtes Land", "Größte Fremdwährung"))
    assert (sektor["value"], sektor["color"]) == ("Technologie: 9 von 10", "red")
    assert sektor["hint"].startswith("beim Kauf höchstens ")
    assert (land["value"], land["color"]) == ("USA: 9 von 10", "orange")
    assert (waehrung["value"], waehrung["color"]) == ("USD: 9 von 10", "orange")


def test_gestreut_ist_gruen_und_pence_zaehlen_als_pfund(home):
    risk = _depot(db.connect(), [("A1.DE", "A", "de", "EUR", "Technologie"), ("B1.L", "B", "uk", "GBp", "Energie"),
                                 ("C1.L", "C", "uk", "GBP", "Finanzen"), ("D1", "D", "us", "USD", "Industrie")])
    assert [_licht(risk, x)["color"] for x in ("Größter Sektor", "Größtes Land", "Größte Fremdwährung")] == ["green"] * 3
    assert _licht(risk, "Größte Fremdwährung")["value"] == "GBP: 2 von 4"


def test_fehlender_sektor_gilt_nicht_als_gestreut(home):
    risk = _depot(db.connect(), [("A1.DE", "Alpha AG", "de", "EUR", None), ("B1.DE", "Beta AG", "de", "EUR", None)])
    sektor = _licht(risk, "Größter Sektor")
    assert (sektor["value"], sektor["color"]) == ("keine Daten", "orange") and "2 ohne Angabe" in sektor["hint"]
    assert {p["sector"] for p in risk["positions"]} == {"unbekannt"}      # früher „ETF/ETP“
    assert _licht(risk, "Größte Fremdwährung")["value"] == "keine"


def test_etf_kern_und_leeres_depot_zaehlen_nicht_als_klumpen(home):
    conn = db.connect()
    risk = _depot(conn, [("ETF1.DE", "MSCI World UCITS ETF", "de", "EUR", None), ("ETF2.DE", "S&P 500 UCITS ETF", "de", "EUR", None)])
    for x in ("Größter Sektor", "Größtes Land", "Größte Fremdwährung"):
        assert (_licht(risk, x)["value"], _licht(risk, x)["color"]) == ("–", "green")
    assert {p["sector"] for p in risk["positions"]} == {"ETF/ETP"}
