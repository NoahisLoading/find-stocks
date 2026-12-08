"""Mehrere Märkte und Währungen (Runde 7): Indexlisten, Devisen, Depot-Simulation, Signal-Scan nur us/de."""
from datetime import date

import numpy as np
import pandas as pd

from find_stocks import data, depotsim, fees, markets, universe
from find_stocks.backtest import TradeResult
from tests.conftest import make_prices


def test_currency_and_market_by_suffix():
    assert markets.currency_of("SHEL.L") == "GBp"
    assert markets.currency_of("NOVO-B.CO") == "DKK"
    assert markets.currency_of("7203.T") == "JPY"
    assert markets.currency_of("0005.HK") == "HKD"
    assert markets.currency_of("SAP.DE") == "EUR"
    assert markets.currency_of("AAPL") == "USD"
    assert markets.currency_of("^FTSE") == ""
    assert markets.market_of_suffix("BHP.AX") == "au"
    assert markets.market_of_suffix("ASML.AS") == "de"
    assert markets.market_of_suffix("MSFT") == "us"


def test_signal_markets_default(home):
    assert markets.signal_keys() == markets.all_keys()   # seit Runde 9 alle Märkte, mit Etikett je Markt
    assert markets.benchmark("us") == "SPY"          # settings.yaml hat Vorrang
    assert markets.benchmark("jp") == "^N225"


def test_parse_foreign_index_tables():
    ftse = pd.DataFrame({"Company": ["3i", "BT Group", "BP", "Some Trust"], "Ticker": ["III", "BT.A", "BP.", "XYZ"],
                         "FTSE industry classification benchmark sector[3]": ["Finance", "Telecom", "Energy",
                                                                               "Investment Trusts"]})
    rows = universe.parse_index_tables([ftse], "uk", suffix=".L")
    assert [r["ticker"] for r in rows] == ["III.L", "BT-A.L", "BP.L"]   # Investment Trust fällt heraus
    obx = pd.DataFrame({"Company": ["Equinor"], "Ticker symbol": ["OSE: EQNR"]})
    assert universe.parse_index_tables([obx], "ch_nord", suffix=".OL")[0]["ticker"] == "EQNR.OL"
    c25 = pd.DataFrame({"Company": ["Novo"], "Ticker symbol": ["NOVO B"]})
    assert universe.parse_index_tables([c25], "ch_nord", suffix=".CO")[0]["ticker"] == "NOVO-B.CO"
    hsi = pd.DataFrame({"Ticker": ["SEHK: 5", "SEHK: 1299"], "Name": ["HSBC", "AIA"]})
    assert [r["ticker"] for r in universe.parse_index_tables([hsi], "asien", suffix=".HK", pad=4)] == \
        ["0005.HK", "1299.HK"]
    sto = pd.DataFrame({"Ticker": ["ABB.ST", "ATCO-A.ST"], "Company": ["ABB", "Atlas"]})
    assert [r["ticker"] for r in universe.parse_index_tables([sto], "ch_nord", suffix=".ST")] == \
        ["ABB.ST", "ATCO-A.ST"]
    jp = pd.DataFrame({"x": [7203, 6758, 9984, 8035, 6501], "社名": list("abcde")})
    got = universe.parse_index_tables([jp], "jp", suffix=".T", code_re=r"\d{3}[0-9A-Z]")
    assert [r["ticker"] for r in got][:2] == ["7203.T", "6758.T"]
    # US-Nebenwerte bleiben in US-Schreibweise
    sp = pd.DataFrame({"Symbol": ["BRK.B", "AAL"], "Security": ["x", "y"]})
    assert [r["ticker"] for r in universe.parse_index_tables([sp], "us")] == ["BRK-B", "AAL"]


def _seed(conn, tk, market, indices):
    conn.execute("INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) "
                 "VALUES (?,?,?,?,?,?,?)", (tk, tk, market, markets.currency_of(tk), "", indices,
                                            date.today().isoformat()))


def test_universe_load_signal_vs_screener(conn):
    _seed(conn, "AAPL", "us", "sp500")
    _seed(conn, "SAP.DE", "de", "dax")
    _seed(conn, "CROX", "us", "sp400")          # alter Stand: Nebenwert noch im Markt "us"
    _seed(conn, "SHEL.L", "uk", "ftse100")
    _seed(conn, "DECK", "us_mid", "sp400")
    conn.commit()
    _seed(conn, "RY.TO", "ca", "tsx60")
    conn.commit()
    sig = {r["ticker"] for r in universe.load(conn)}
    assert sig == {"AAPL", "SAP.DE", "RY.TO", "SHEL.L", "DECK"}   # alle Märkte seit Runde 9, Altbestand nicht
    assert {r["ticker"] for r in universe.load(conn, screener=True)} == {"AAPL", "SAP.DE", "CROX", "SHEL.L", "DECK", "RY.TO"}
    assert {r["ticker"] for r in universe.load_markets(conn, ["uk"])} == {"SHEL.L"}


def test_refresh_assigns_new_markets(conn, monkeypatch):
    tables = {"sp500": [{"ticker": "AAPL", "name": "Apple", "sector": "Information Technology"}],
              "sp400": [{"ticker": "CROX", "name": "Crocs", "sector": ""}],
              "eurostoxx50": [{"ticker": "MC.PA", "name": "LVMH", "sector": ""}],
              "cac40": [{"ticker": "MC.PA", "name": "LVMH", "sector": ""},
                        {"ticker": "RNO.PA", "name": "Renault", "sector": ""}],
              "ftse100": [{"ticker": "SHEL.L", "name": "Shell", "sector": "Energy"}]}
    monkeypatch.setattr(universe, "fetch_index", lambda idx, log=print: tables.get(idx, []))
    _seed(conn, "CROX", "us", "sp400")
    conn.commit()
    universe.refresh(conn, None, log=lambda *_: None)
    got = {r["ticker"]: (r["market"], r["currency"]) for r in conn.execute("SELECT * FROM securities")}
    assert got["CROX"] == ("us_mid", "USD")
    assert got["MC.PA"] == ("de", "EUR")          # Euro-Stoxx-Wert bleibt im Scan-Markt
    assert got["RNO.PA"] == ("eu", "EUR")
    assert got["SHEL.L"] == ("uk", "GBp")


def _fx_rows(conn, ticker, value, n=30):
    df = make_prices(n=n)
    df[["Open", "High", "Low", "Close"]] = value
    data.store_prices(conn, ticker, df)


def test_fx_rates_per_currency(conn):
    _fx_rows(conn, "EURUSD=X", 1.10)
    _fx_rows(conn, "EURGBP=X", 0.85)
    _fx_rows(conn, "EURJPY=X", 160.0)
    conn.commit()
    assert abs(data.fx_rate(conn, "USD") - 1 / 1.10) < 1e-9
    assert abs(data.fx_rate(conn, "GBp") - 1 / 85.0) < 1e-9       # Pence
    assert abs(data.fx_rate(conn, "JPY") - 1 / 160.0) < 1e-9
    assert data.fx_rate(conn, "EUR") == 1.0
    book = data.fx_book(conn)
    assert set(book) == {"USD", "GBP", "GBp", "JPY"}


def test_depotsim_converts_each_currency():
    idx = pd.bdate_range("2020-01-01", periods=60)
    fx = {"JPY": pd.Series(150.0, index=idx), "USD": pd.Series(1.0, index=idx)}
    assert abs(depotsim._fx_factor(fx, "jp", idx[5], "7203.T") - 1 / 150) < 1e-12
    assert depotsim._fx_factor(fx, "de", idx[5], "SAP.DE") == 1.0
    # bisheriger Aufruf mit der Dollar-Reihe bleibt gleich
    assert depotsim._fx_factor(fx["USD"] * 1.25, "us", idx[5]) == 0.8
    close = pd.Series(np.linspace(3000, 3600, 60), index=idx)   # Yen-Aktie, +20 %
    r = TradeResult("7203.T", "momentum_trend", "long", "mittel", idx[1], 40, 20.0, 19.5, "x", 0.5, 0.0, 50.0, "jp",
                    0.3, idx[2], idx[42], float(close.iloc[2]), "mittel")
    out = depotsim.simulate([r], {"7203.T": close}, fx, fees.model("tr", "bestpreis"),
                            depotsim.DepotConfig(capital=1600, slots=3, with_tax=False))
    # Position 533 € kauft bei 3.020 Yen ≈ 20 € je Stück rund 26 Stück; ohne Umrechnung wäre kein Stück bezahlbar
    assert out["trades"] == 1
    assert out["skipped"]["zu_teuer"] == 0
    assert out["final_pre_tax"] > 1600 + 0.15 * 500


def test_spread_extra_for_foreign_markets(home):
    base = fees.spread_pct(60_000_000, "de")
    assert fees.spread_pct(60_000_000, "jp") == base + 0.25
    assert fees.spread_pct(60_000_000, "us") == base + 0.05


def test_tr_match_by_name():
    from find_stocks import tr_universe as tu
    tr = tu.read_tr_list("CA7800871021\tRoyal Bank of Canada\nCA82509L1076;Shopify Inc. Class A\n"
                         "US7800871021\tRoyal Bank Holdings\nJP3633400001\tToyota Motor Corp.\nCA0000000001\tToyota Co")
    assert tu.match_by_name("Royal Bank of Canada", tr, ("CA",)) == "CA7800871021"
    assert tu.match_by_name("Shopify", tr, ("CA",)) == "CA82509L1076"
    assert tu.match_by_name("Toyota Motor Corporation", tr, ("JP",)) == "JP3633400001"
    assert tu.match_by_name("Unknown Mining", tr, ("CA",)) is None


def test_asian_markets_currency_suffix_and_index_tables():
    assert markets.currency_of("RELIANCE.NS") == "INR"
    assert markets.currency_of("005930.KS") == "KRW"
    assert markets.currency_of("2330.TW") == "TWD"
    assert markets.market_of_suffix("2330.TW") == "tw" and markets.market_of_suffix("005930.KS") == "kr"
    assert all(c in markets.FX_TICKERS for c in ("INR", "KRW", "TWD"))
    assert markets.all_keys().index("cn") < markets.all_keys().index("asien")   # H-Aktien im HSI zählen zu China
    # zh.wikipedia: Taiwan 50 in zwei Spaltenblöcken, Kürzel mit vollbreitem Doppelpunkt
    tw = pd.DataFrame({"股票代號": ["臺證所：2330", "臺證所：2317"], "名稱": ["台積電", "鴻海"], "比重(%)": [40.0, 5.0],
                       "股票代號.1": ["臺證所：2454", None], "名稱.1": ["聯發科", None], "比重(%).1": [4.0, None]})
    rows = universe.parse_index_tables([tw], "tw", suffix=".TW", stack=True)
    assert [r["ticker"] for r in rows] == ["2330.TW", "2317.TW", "2454.TW"]
    # KOSPI 200: Ziffern-Kürzel mit führenden Nullen
    ks = pd.DataFrame({"Company": ["Samsung Electronics", "Amorepacific"], "Symbol": [5930, "090430"],
                       "GICS Sector": ["Information Technology", "Consumer Staples"]})
    rows = universe.parse_index_tables([ks], "kr", suffix=".KS", pad=6)
    assert [r["ticker"] for r in rows] == ["005930.KS", "090430.KS"]


def test_tr_match_marks_country_without_any_tr_listing(home, monkeypatch):
    from find_stocks import tr_universe as tu
    tr = tu.read_tr_list("CNE1000003G1\tICBC\nKYG8167W1380\tSino Biopharmaceutical\n")
    secs = [{"ticker": "1398.HK", "name": "ICBC", "market": "cn"},
            {"ticker": "RELIANCE.NS", "name": "Reliance Industries", "market": "in"},
            {"ticker": "0883.HK", "name": "CNOOC Limited", "market": "cn"}]
    got, miss = tu.match(secs, tr, log=lambda *_: None)
    assert got["1398.HK"]["tradable"] and got["1398.HK"]["isin"] == "CNE1000003G1"
    assert got["RELIANCE.NS"]["tradable"] is False   # TR führt keine einzige indische Aktie
    assert miss == ["0883.HK"]                        # China gibt es bei TR, CNOOC nicht gefunden: ungeprüft


def test_withholding_asia():
    from find_stocks import dividends
    assert dividends.withholding("D05.SI") == (0.0, 0.0)
    assert dividends.withholding("0700.HK") == (0.0, 0.0)
    assert dividends.withholding("005930.KS") == (0.22, 0.15)
    assert dividends.withholding("2330.TW") == (0.21, 0.10)
    assert dividends.withholding("RELIANCE.NS")[1] == 0.10


def test_fundamentals_throttled_answer_is_not_stored():
    from find_stocks import sectors
    assert not sectors._usable({"trailingPegRatio": None})
    assert sectors._usable({"longName": "Toyota Motor Corporation", "country": "Japan"})
