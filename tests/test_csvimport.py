import pytest

from find_stocks import csvimport, data, portfolio, trimport
from tests.conftest import make_prices

PARQET = """datetime;date;time;price;shares;amount;tax;fee;realizedgains;type;broker;assettype;identifier;wkn;originalcurrency;currency;fxrate;holding;holdingname;holdingnickname;exchange;avgholdingperiod
2025-01-02T09:00:00.000Z;2025-01-02;09:00:00;;;2100,00;0;0;;TransferIn;;Cash;;;;EUR;1;;;;;
2025-01-03T10:00:00.000Z;2025-01-03;10:00:00;100,00;10;1000,00;0;1,00;;Buy;;Security;DE0007164600;716460;;EUR;1;x;SAP;;;
2025-01-04T10:00:00.000Z;2025-01-04;10:00:00;100,00;10;1000,00;0;1,00;;Buy;;Security;IE00BK5BQT80;;;EUR;1;y;Vanguard FTSE All-World;;ETF;
2025-05-15T10:00:00.000Z;2025-05-15;10:00:00;2,50;10;25,00;6,59;0;;Dividend;;Security;DE0007164600;;;EUR;1;x;SAP;;;
2025-06-02T10:00:00.000Z;2025-06-02;10:00:00;120,00;4;480,00;5,27;1,00;80;Sell;;Security;DE0007164600;;;EUR;1;x;SAP;;;
2025-06-03T10:00:00.000Z;2025-06-03;10:00:00;;;3,10;0;0;;Interest;;Cash;;;;EUR;1;;;;;
2025-06-04T10:00:00.000Z;2025-06-04;10:00:00;30000,00;0,01;300,00;0;0;;Buy;;Crypto;BTC;;;EUR;1;;Bitcoin;;;
2025-06-05T10:00:00.000Z;2025-06-05;10:00:00;150,00;1;150,00;0;1;;Buy;;Security;US0378331005;;USD;USD;1,1;;Apple;;;
2025-07-01T10:00:00.000Z;2025-07-01;10:00:00;;;300,00;0;0;;TransferOut;;Cash;;;;EUR;1;;;;;
"""

PP_DE = """Datum;Typ;Wert;Buchungswährung;Bruttobetrag;Steuern;Gebühren;Stück;ISIN;Wertpapiername
02.01.2025;Einlage;1.500,00;EUR;;;;;;
03.01.2025;Kauf;-1.001,00;EUR;1.000,00;;1,00;10;DE0007164600;SAP SE
15.05.2025;Dividende;18,41;EUR;25,00;6,59;;10;DE0007164600;SAP SE
01.07.2025;Entnahme;-200,00;EUR;;;;;;
"""


def test_mapping_recognises_parqet_and_portfolio_performance():
    head = PARQET.split("\n", 1)[0].split(";")
    m = csvimport.mapping(head)
    assert m["isin"] == "identifier" and m["name"] == "holdingname" and m["asset"] == "assettype"
    m = csvimport.mapping(PP_DE.split("\n", 1)[0].split(";"))
    assert (m["amount"], m["gross"], m["shares"], m["fee"], m["tax"]) == ("Wert", "Bruttobetrag", "Stück", "Gebühren", "Steuern")


@pytest.mark.parametrize("raw,val", [("1.234,56", 1234.56), ("1234,56", 1234.56), ("1,234.56", 1234.56), ("-12.5", -12.5),
                                     ("0,01", 0.01), ("", None), ("2.500.000", 2500000.0)])
def test_numbers(raw, val):
    assert csvimport.to_float(raw) == val


def test_parse_parqet_rows_and_skips():
    items = csvimport.parse(PARQET, "parqet.csv")
    kinds = [i.get("kind") for i in items if i.get("kind")]
    assert kinds == ["einzahlung", "kauf", "kauf", "dividende", "verkauf", "auszahlung"]
    buy = items[1]
    assert (buy["gross_eur"], buy["fee"], buy["net"], buy["shares"], buy["isin"]) == (1000, 1, -1001, 10, "DE0007164600")
    div = items[3]
    assert (div["gross_eur"], div["tax"], div["net"]) == (25, 6.59, 18.41)
    sell = items[4]
    assert (sell["gross_eur"], sell["net"]) == (480, 480 - 1 - 5.27)
    skips = " ".join(i["skip"] for i in items if i.get("skip"))
    assert "Zinsen" in skips and "Krypto" in skips and "Fremdwährung" in skips


def test_parse_portfolio_performance_without_price_column():
    items = csvimport.parse(PP_DE, "pp.csv")
    buy = next(i for i in items if i["kind"] == "kauf")
    assert (buy["gross_eur"], buy["price"], buy["net"]) == (1000, 100, -1001)
    div = next(i for i in items if i["kind"] == "dividende")
    assert (div["gross_eur"], div["net"]) == (25, 18.41)
    assert [i["net"] for i in items if i["kind"] in ("einzahlung", "auszahlung")] == [1500, -200]


@pytest.mark.parametrize("stueck,betrag,ok", [("1.000", "12.500,00", False), ("1000", "12.500,00", True),
                                              ("1000", "12.490,00", True), ("1.000", "", True)])
def test_tausenderpunkt_in_der_stueckzahl_faellt_auf(stueck, betrag, ok):
    """„1.000“ wurde als 1 Stück gelesen, aus 12.500 € wurden ohne Hinweis 12,50 €. Ohne Betrag nicht prüfbar."""
    (it,) = csvimport.parse(f"Datum;Typ;ISIN;Name;Stück;Kurs;Betrag;Gebühren\n02.12.2026;Kauf;DE0007164600;SAP;{stueck};12,50;{betrag};1,00\n", "x.csv")
    assert (it["errors"] == []) is ok, it["errors"]


def test_unknown_file_is_rejected():
    with pytest.raises(csvimport.CsvError):
        csvimport.parse("a;b\n1;2\n", "x.csv")


def test_book_parqet_export_end_to_end_and_no_double_import(conn):
    portfolio.create_profile(conn, "P", 0.01, "tr", "bestpreis")
    for t in ("SAP.DE", "VWCE.DE"):
        data.store_prices(conn, t, make_prices(5, vol=0, start=100))
    tickers = {"DE0007164600": "SAP.DE", "IE00BK5BQT80": "VWCE.DE"}
    lookup = lambda isin, _m: tickers.get(isin)   # noqa: E731
    raw = PARQET.encode()
    pv = trimport.preview(conn, "P", [("parqet.csv", raw)], lookup=lookup)
    on = [i for i in pv["items"] if i.get("on")]
    assert [i["kind"] for i in on] == ["einzahlung", "kauf", "kauf", "dividende", "verkauf", "auszahlung"]
    res = trimport.book(conn, "P", pv["items"], lookup=lookup)
    assert not res["failed"], res["failed"]
    prof = portfolio.get_profile(conn, "P")
    # 0,01 Start + 2100 Einzahlung − 2002 Käufe + 18,41 Dividende + 473,73 Verkauf − 300 Auszahlung
    assert prof["cash"] == pytest.approx(0.01 + 2100 - 2002 + 18.41 + 473.73 - 300, abs=0.01)
    deps = conn.execute("SELECT amount FROM deposits WHERE profile='P' ORDER BY date").fetchall()
    assert [d[0] for d in deps] == [2100, -300]
    sap = [p for p in portfolio.open_positions(conn, "P") if p["ticker"] == "SAP.DE"]
    assert sum(p["shares"] for p in sap) == pytest.approx(6)
    vw = [p for p in portfolio.open_positions(conn, "P") if p["ticker"] == "VWCE.DE"]
    assert vw and vw[0]["instrument"] == "etf"
    again = trimport.preview(conn, "P", [("parqet.csv", raw)], lookup=lookup)
    assert not [i for i in again["items"] if i.get("on")]
    assert {i["status"] for i in again["items"] if i.get("kind")} == {"doppelt"}


def test_withdrawal_larger_than_cash_fails_cleanly(conn):
    portfolio.create_profile(conn, "P", 100, "tr", "bestpreis")
    pv = trimport.preview(conn, "P", [("pp.csv", "Datum;Typ;Wert\n01.07.2025;Entnahme;-500,00\n".encode())])
    res = trimport.book(conn, "P", pv["items"])
    assert res["failed"] and "Cash" in res["failed"][0]["error"]
    assert portfolio.get_profile(conn, "P")["cash"] == 100
