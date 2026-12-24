"""Fundamentaldaten aus yfinance-`info`: halbe Antworten und gemischte Währungen. Ohne Netz, Werte erfunden bzw.
gerundet nach echten Antworten vom 24. 12. 2026."""
from types import SimpleNamespace

import pytest

from find_stocks import sectors

VOLL = {"longName": "Bank", "sector": "Financial Services", "country": "United Kingdom", "marketCap": 2e11,
        "grossMargins": 0.5, "returnOnAssets": 0.01}
HALB = {"longName": "Bank", "marketCap": 2e11, "forwardPE": 8.8}   # quoteSummary gedrosselt, nur der Kurs-Abruf klappte


@pytest.mark.parametrize("info,kgv", [
    ({"currency": "GBp", "financialCurrency": "USD", "currentPrice": 3836.0, "forwardEps": 4.426, "forwardPE": 638.8}, None),
    ({"currency": "GBp", "financialCurrency": "USD", "currentPrice": 3836.0, "forwardEps": 4.426, "forwardPE": 8.67}, 8.67),
    ({"currency": "GBp", "financialCurrency": "GBP", "currentPrice": 1000.0, "forwardEps": 1.0, "forwardPE": 1000.0}, None),
    ({"currency": "NOK", "financialCurrency": "USD", "currentPrice": 384.1, "forwardEps": 47.5, "forwardPE": 75.7}, None),
    ({"currency": "NOK", "financialCurrency": "USD", "forwardPE": 8.1}, 8.1),   # nicht prüfbar, bleibt wie bisher
    ({"currency": "USD", "financialCurrency": "USD", "currentPrice": 100.0, "forwardEps": 4.0, "forwardPE": 20.0}, 20.0),
    ({"currency": "USD"}, None),
])
def test_kgv_muss_bei_gemischten_einheiten_zu_kurs_und_gewinn_passen(info, kgv):
    assert sectors.parse_info(info)["forward_pe"] == kgv


@pytest.mark.parametrize("waehrung,kurs,buchwert,kbv,erwartet", [
    ("GBp", 1230.6, 7.569, 162.6, None), ("GBp", 1230.6, 7.569, 1.63, 1.63), ("NOK", 384.1, 177.2, 2.17, 2.17)])
def test_kbv_nicht_pence_durch_pfund(waehrung, kurs, buchwert, kbv, erwartet):
    info = {"currency": waehrung, "financialCurrency": "USD", "currentPrice": kurs, "bookValue": buchwert, "priceToBook": kbv}
    assert sectors.parse_info(info)["price_to_book"] == erwartet


@pytest.mark.parametrize("handel,bericht,wert", [("NOK", "USD", None), ("GBp", "USD", None), ("GBp", "GBP", 19.0),
                                                 ("EUR", "EUR", 19.0), ("USD", None, 19.0)])
def test_ev_ebitda_nur_in_einer_waehrung(handel, bericht, wert):
    info = {"currency": handel, "financialCurrency": bericht, "enterpriseToEbitda": 19.0}
    assert sectors.parse_info(info)["ev_to_ebitda"] == wert


def _update(conn, monkeypatch, info, max_age=0):
    import yfinance as yf
    gefragt = []
    monkeypatch.setattr(yf, "Ticker", lambda t: (gefragt.append(t), SimpleNamespace(info=info))[1])
    n = sectors.update(conn, ["BANK.L"], max_age_days=max_age, pause=0, log=lambda *_: None)
    return n, gefragt


def test_halbe_antwort_loescht_den_bestand_nicht(conn, monkeypatch):
    sectors.store(conn, "BANK.L", sectors.parse_info(VOLL))
    conn.execute("UPDATE fundamentals SET updated='2026-01-05'")
    n, gefragt = _update(conn, monkeypatch, HALB, max_age=7)
    r = sectors.load(conn)["BANK.L"]
    assert n == 0 and gefragt == ["BANK.L"]
    assert (r["gross_margin"], r["sector"], r["country"]) == (0.5, "Finanzen", "United Kingdom")
    assert r["updated"] == "2026-01-05"   # bleibt als alt erkennbar und wird beim nächsten Lauf wieder gefragt
    n, _ = _update(conn, monkeypatch, VOLL, max_age=7)
    assert n == 1 and sectors.load(conn)["BANK.L"]["updated"] > "2026-01-05"


def test_neue_aktie_ohne_sektor_wird_weiter_gespeichert(conn, monkeypatch):
    assert _update(conn, monkeypatch, HALB)[0] == 1 and sectors.load(conn)["BANK.L"]["market_cap"] == 2e11


def test_nur_leere_antworten_brechen_den_lauf_ab(conn, monkeypatch):
    """HTTP 401 kommt bei yfinance als leeres `info` an, nicht als Fehler."""
    import yfinance as yf
    gefragt, meldungen = [], []
    monkeypatch.setattr(yf, "Ticker", lambda t: (gefragt.append(t), SimpleNamespace(info={"trailingPegRatio": None}))[1])
    n = sectors.update(conn, [f"T{i}" for i in range(100)], pause=0, log=meldungen.append)
    assert n == 0 and len(gefragt) == sectors.MAX_LEER_IN_FOLGE and "leere Antworten" in meldungen[0]


def test_einzelne_leere_antworten_brechen_nicht_ab(conn, monkeypatch):
    import yfinance as yf
    monkeypatch.setattr(yf, "Ticker", lambda t: SimpleNamespace(info=VOLL if t.endswith("0") else {}))
    assert sectors.update(conn, [f"T{i}" for i in range(100)], pause=0, log=lambda *_: None) == 10
