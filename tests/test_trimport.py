"""TR-Abrechnungen einlesen: Parser (altes und neues Layout), Doppelte, Buchung, Steuer, Dividenden."""
from pathlib import Path

import pytest

from find_stocks import corporate, portfolio, tax, trimport

FIX = Path(__file__).parent / "fixtures" / "tr"


def txt(name: str) -> str:
    return (FIX / f"{name}.txt").read_text()


def no_lookup(isin, market):
    return {"US5949181045": "MSFT", "US0378331005": "AAPL"}.get(isin)


def make_pdf(text: str) -> bytes:
    """Kleinstes gültiges PDF mit einer Textzeile je Zeile (Helvetica, WinAnsi), wie es ein Broker erzeugt."""
    lines = text.strip("\n").split("\n")
    esc = lambda s: s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")  # noqa: E731
    ops = ["BT", "/F1 9 Tf", "11 TL", "40 800 Td"] + [f"({esc(ln)}) Tj T*" for ln in lines] + ["ET"]
    stream = "\n".join(ops).encode("cp1252")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


# ---------------- Zahlen und ISIN ----------------

@pytest.mark.parametrize("s,de,v", [("1.234,56", True, 1234.56), ("1,234.56", False, 1234.56), ("0.91", False, 0.91),
                                   ("5.000000", False, 5.0), ("-0,39", True, -0.39), ("1.037", True, 1037.0),
                                   ("38,865", True, 38.865), ("1,037.80", False, 1037.8)])
def test_to_num(s, de, v):
    assert trimport.to_num(s, de) == pytest.approx(v)


def test_isin_checksum():
    assert trimport.isin_ok("DE0007164600") and trimport.isin_ok("US0378331005") and trimport.isin_ok("IE00BK5BQT80")
    assert not trimport.isin_ok("DE0007164601")
    assert not trimport.isin_ok("DE00000000000000000000")


# ---------------- Parser ----------------

def test_parse_buy_old_layout():
    o = trimport.parse_text(txt("kauf_alt"))
    assert (o["kind"], o["isin"], o["name"], o["date"]) == ("kauf", "DE0007164600", "SAP SE", "2025-06-03")
    assert (o["shares"], o["price"], o["gross_eur"], o["fee"], o["net"]) == (3, 251.40, 754.20, 1.0, -755.20)
    assert o["doc_id"] == "1a2b-3c4d" and not o["errors"] and not o["notes"]


def test_parse_sell_with_tax():
    o = trimport.parse_text(txt("verkauf_alt"))
    assert o["kind"] == "verkauf" and o["order_type"] == "Limit-Order"
    assert (o["gross_eur"], o["fee"], o["tax"], o["net"]) == (844.20, 1.0, 23.19, 820.01)
    assert not o["notes"]


def test_parse_savings_plan_fractional():
    o = trimport.parse_text(txt("sparplan_alt"))
    assert o["kind"] == "sparplan" and o["shares"] == pytest.approx(1.2345) and o["fee"] == 0
    assert o["isin"] == "IE00BK5BQT80" and o["net"] == -150.0


def test_parse_dividend_old_layout_usd():
    o = trimport.parse_text(txt("dividende_alt"))
    assert o["kind"] == "dividende" and o["ex_date"] == "2025-05-12" and o["date"] == "2025-05-15"
    assert o["fx_rate"] == pytest.approx(1.13) and o["price"] == 0.26 and o["price_ccy"] == "USD"
    assert (o["tax"], o["withholding"], o["net"]) == (0.16, 0.35, 1.80)
    assert o["gross_eur"] == pytest.approx(2.31)


def test_parse_dividend_new_layout_2026():
    """Seit 2026: Punkt als Dezimaltrenner, 'Stücke', ISIN ohne Präfix, Kurs auf jeder Steuerzeile, Seite 2 ignorieren."""
    o = trimport.parse_text(txt("dividende_neu"))
    assert (o["kind"], o["isin"], o["name"]) == ("dividende", "US5949181045", "Microsoft")
    assert o["ex_date"] == "2026-05-21" and o["date"] == "2026-06-11"
    assert o["shares"] == 5 and o["price"] == 0.91
    assert (o["tax"], o["net"]) == (0.42, 2.93)           # nicht die Zeilen der Bemessungsgrundlage auf Seite 2
    assert o["withholding"] == pytest.approx(0.59)
    assert not o["errors"] and not o["notes"]


def test_parse_buy_new_layout_thousands():
    o = trimport.parse_text(txt("kauf_neu"))
    assert (o["kind"], o["shares"], o["price"], o["gross_eur"], o["net"]) == ("kauf", 2, 518.40, 1036.80, -1037.80)


def test_skip_cost_information():
    o = trimport.parse_text(txt("kosteninfo"))
    assert o["kind"] is None and "Kosteninformation" in o["skip"]


def test_skip_account_statement():
    # Der Kontoauszug listet Zinsen und Käufe gesammelt; er ist keine Einzelabrechnung
    text = ("TRADE REPUBLIC BANK GMBH\nKONTOÜBERSICHT\nUMSATZÜBERSICHT\n"
            "01 Okt. 2025 Zinszahlung Ihre Zinsen 1,23 EUR\n02 Okt. 2025 Handel Kauf am 02.10.2025 100,00 EUR\n")
    o = trimport.parse_text(text)
    assert o["kind"] is None and "Kontoauszug" in o["skip"]


def test_mismatch_is_flagged():
    o = trimport.parse_text(txt("kauf_alt").replace("-755,20 EUR", "-765,20 EUR"))
    assert any("passen nicht" in n for n in o["notes"])


def test_pdf_roundtrip():
    text = trimport.extract_text(make_pdf(txt("verkauf_alt")))
    o = trimport.parse_text(text)
    assert (o["kind"], o["isin"], o["tax"], o["net"]) == ("verkauf", "DE0007164600", 23.19, 820.01)


# ---------------- Vorschau und Buchung ----------------

def _files(*names):
    return [(f"{n}.pdf", make_pdf(txt(n))) for n in names]


def _csv(*rows):
    head = "date,type,account_type,asset_class,name,symbol,shares,price,amount,fee,tax,currency,transaction_id"
    return ("export.csv", ("\ufeff" + "\n".join((head, *rows))).encode())


_CSV_BUY = "2025-06-03,BUY,DEFAULT,STOCK,SAP,DE0007164600,3,251.40,-754.20,-1,,EUR,csv-sap-buy"
_CSV_SELL = "2025-06-12,SELL,DEFAULT,STOCK,SAP,DE0007164600,3,281.40,844.20,-1,-23.19,EUR,csv-sap-sell"
_CSV_DIV = "2025-06-14,DIVIDEND,DEFAULT,STOCK,SAP,DE0007164600,,,10,,,EUR,csv-sap-div"


@pytest.mark.parametrize("first_csv", [True, False])
def test_csv_pdf_and_reimport_count_once(conn, first_csv):
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    pdf, csv = _files("kauf_alt"), [_csv(_CSV_BUY)]
    first, second = (csv, pdf) if first_csv else (pdf, csv)
    lookup = lambda *_: "SAP.DE"
    initial = trimport.preview(conn, "P", first, lookup=lookup)
    assert portfolio.get_profile(conn, "P")["cash"] == 1000
    assert len(trimport.book(conn, "P", initial["items"])["booked"]) == 1
    again = trimport.preview(conn, "P", second + first, lookup=lookup)
    assert [i["status"] for i in again["items"]] == ["doppelt", "doppelt"]
    assert portfolio.get_profile(conn, "P")["cash"] == pytest.approx(244.80)
    assert portfolio.open_positions(conn, "P")[0]["shares"] == 3


def test_csv_cash_and_holdings_match_the_fixture_statement(conn):
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    skip = "2025-06-12,CARD_TRANSACTION,DEFAULT,,,,,,,-6,,EUR,card123"
    pv = trimport.preview(conn, "P", [_csv(_CSV_SELL, skip, _CSV_DIV, _CSV_BUY)], lookup=lambda *_: "SAP.DE")
    assert pv["bookable"] == 3
    assert any(i["status"] == "übersprungen" for i in pv["items"])
    result = trimport.book(conn, "P", pv["items"])
    assert not result["failed"]
    assert result["cash"] == pytest.approx(1000 - 755.20 + 820.01 + 10)
    assert portfolio.open_positions(conn, "P") == []


def test_csv_distinct_ids_with_identical_amounts_are_not_collapsed(conn):
    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    other = _CSV_BUY.replace("csv-sap-buy", "csv-sap-buy-2")
    pv = trimport.preview(conn, "P", [_csv(_CSV_BUY, other, _CSV_BUY)], lookup=lambda *_: "SAP.DE")
    assert pv["bookable"] == 2
    result = trimport.book(conn, "P", pv["items"])
    assert len(result["booked"]) == 2
    assert result["cash"] == pytest.approx(489.60)


def test_mixed_preview_prefers_the_pdf_and_foreign_dividend_requires_pdf(conn):
    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    foreign = _CSV_DIV.replace("DE0007164600", "US0378331005")
    pv = trimport.preview(conn, "P", [_csv(_CSV_BUY, foreign), *_files("kauf_alt")], lookup=lambda *_: "SAP.DE")
    assert pv["bookable"] == 1
    assert next(i for i in pv["items"] if i.get("doc_id"))["on"]
    div = next(i for i in pv["items"] if i.get("kind") == "dividende")
    assert not div["on"] and "PDF-Abrechnung" in div["errors"][0]


def test_csv_failed_receipt_rolls_back_trade_and_funding(conn):
    portfolio.create_profile(conn, "P", 100, "tr", "bestpreis")
    pv = trimport.preview(conn, "P", [_csv(_CSV_BUY)], lookup=lambda *_: "SAP.DE")
    from find_stocks import pg
    if pg.is_pg(conn):
        conn.execute("CREATE FUNCTION reject_receipt() RETURNS trigger LANGUAGE plpgsql AS "
                     "$$BEGIN RAISE EXCEPTION 'Importhistorie nicht schreibbar'; END$$")
        conn.execute("CREATE TRIGGER reject_receipt BEFORE INSERT ON tr_imports "
                     "FOR EACH ROW EXECUTE FUNCTION reject_receipt()")
    else:
        conn.execute("CREATE TRIGGER reject_receipt BEFORE INSERT ON tr_imports "
                     "BEGIN SELECT RAISE(ABORT, 'Importhistorie nicht schreibbar'); END")
    result = trimport.book(conn, "P", pv["items"])
    assert not result["booked"] and len(result["failed"]) == 1
    assert result["cash"] == 100
    assert portfolio.open_positions(conn, "P") == []
    assert conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM deposits").fetchone()[0] == 0


def test_two_concurrent_uploads_book_the_same_csv_once(conn):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import closing
    from threading import Barrier
    from find_stocks import db

    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    pv = trimport.preview(conn, "P", [_csv(_CSV_BUY)], lookup=lambda *_: "SAP.DE")
    path = Path(conn.execute("PRAGMA database_list").fetchone()[2])
    start = Barrier(2, timeout=5)

    def book(_):
        with closing(db.connect(path)) as worker:
            start.wait()
            return trimport.book(worker, "P", pv["items"])

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(book, range(2)))
    assert sorted(len(result["booked"]) for result in results) == [0, 1]
    assert portfolio.get_profile(conn, "P")["cash"] == pytest.approx(1244.80)
    assert len(portfolio.open_positions(conn, "P")) == 1


def test_preview_book_and_duplicates(conn):
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    pv = trimport.preview(conn, "P", _files("verkauf_alt", "kauf_alt", "kosteninfo"), lookup=no_lookup)
    st = {i["file"]: i for i in pv["items"]}
    assert st["kauf_alt.pdf"]["ticker"] == "SAP.DE" or st["kauf_alt.pdf"]["ticker"] is None
    for it in pv["items"]:
        if it.get("isin") == "DE0007164600":
            it["ticker"] = "SAP.DE"
    pv = trimport._check(conn, portfolio.get_profile(conn, "P"), pv["items"])
    st = {i["file"]: i for i in pv["items"]}
    assert st["verkauf_alt.pdf"]["status"] == "neu"   # Verkauf nach dem Kauf derselben Auswahl
    assert st["kosteninfo.pdf"]["status"] == "übersprungen"
    st["kauf_alt.pdf"]["journal"] = {"grund": "Eigene Analyse", "gefuehl": "ruhig"}

    res = trimport.book(conn, "P", pv["items"])
    assert len(res["booked"]) == 2 and not res["failed"]
    trs = {t["action"]: t for t in portfolio.trades(conn, "P")}
    assert trs["kauf"]["fee"] == 1.0 and trs["kauf"]["j_grund"] == "Eigene Analyse"
    assert trs["verkauf"]["tax"] == pytest.approx(23.19) and trs["verkauf"]["fee"] == pytest.approx(1.0)
    assert trs["verkauf"]["net_pnl"] == pytest.approx(844.20 - 754.20 - 2 - 23.19)
    assert portfolio.get_profile(conn, "P")["cash"] == pytest.approx(1000 - 755.20 + 820.01)
    assert not portfolio.open_positions(conn, "P")
    assert tax.summary(conn, portfolio.get_profile(conn, "P"), 2025)["tax_paid"] == pytest.approx(23.19)

    again = trimport.preview(conn, "P", _files("kauf_alt", "kauf_alt"), lookup=no_lookup)
    assert [i["status"] for i in again["items"]] == ["doppelt", "doppelt"] and again["bookable"] == 0
    assert "Schon eingelesen" in again["items"][0]["notes"][0]
    # ISIN merkt sich das Kürzel für das nächste Mal
    assert trimport.resolve_ticker(conn, "DE0007164600")[0] == "SAP.DE"


def test_same_file_twice_in_one_batch(conn):
    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    trimport.remember_ticker(conn, "DE0007164600", "SAP.DE")
    pv = trimport.preview(conn, "P", _files("kauf_alt", "kauf_alt"))
    assert [i["status"] for i in pv["items"]] == ["neu", "doppelt"]


def test_sell_without_position_is_error(conn):
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    trimport.remember_ticker(conn, "DE0007164600", "SAP.DE")
    it = trimport.preview(conn, "P", _files("verkauf_alt"))["items"][0]
    assert it["status"] == "fehler" and "keine Stück" in it["errors"][0]


def test_manual_twin_not_booked_twice(conn):
    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "SAP.DE", 3, 251.4, stop=230.0, on="2025-06-03")
    trimport.remember_ticker(conn, "DE0007164600", "SAP.DE")
    it = trimport.preview(conn, "P", _files("kauf_alt"))["items"][0]
    assert it["status"] == "pruefen" and it["on"] is False and "Sieht aus wie dein Eintrag" in it["notes"][-1]
    assert trimport.book(conn, "P", [it])["booked"] == []   # nicht angekreuzt
    it["on"] = True                                          # bewusst als weiterer Kauf
    assert len(trimport.book(conn, "P", [it])["booked"]) == 1


def test_savings_plan_into_core_with_deposit(conn):
    portfolio.create_profile(conn, "P", 100, "tr", "bestpreis")
    pv = trimport.preview(conn, "P", _files("sparplan_alt"))
    it = pv["items"][0]
    assert it["ticker"] == "VWCE.DE" and it["ticker_source"] == "ETF-Liste" and it["on"]
    res = trimport.book(conn, "P", pv["items"])
    assert res["booked"][0]["deposit"] == pytest.approx(50.0)     # Cash reichte nicht: Einzahlung
    p = portfolio.get_profile(conn, "P")
    assert p["capital"] == pytest.approx(150) and p["cash"] == pytest.approx(0)
    pos = portfolio.open_positions(conn, "P")[0]
    assert (pos["instrument"], pos["horizon"], pos["stop"], pos["entry_fee"]) == ("etf", "kern", None, 0.0)
    tr = portfolio.trades(conn, "P")[0]
    assert tr["j_grund"] == "Langfristig (Kern, Sparplan)" and not tr["j_abweichung"]


def test_savings_plan_already_simulated_is_off(conn):
    from find_stocks.web import stock

    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    stock.ensure_schema(conn)
    conn.execute("INSERT INTO savings_plans (profile, name, isin, ticker, amount, rhythm, day, start, created) "
                 "VALUES ('P', 'All-World', 'IE00BK5BQT80', 'VWCE.DE', 150, 'monatlich', 2, '2025-01-01', '2025-01-01')")
    it = trimport.preview(conn, "P", _files("sparplan_alt"))["items"][0]
    assert it["on"] is False and "schon als Sparplan" in it["notes"][-1]


def test_usd_stock_bought_in_euro(conn):
    """MSFT notiert in USD: Kurs der Position in Dollar, Einstand in Euro unverändert."""
    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    conn.executemany("INSERT INTO prices (ticker, date, close) VALUES ('EURUSD=X', ?, ?)",
                     [("2026-09-30", 1.10), ("2026-10-02", 1.12)])
    conn.commit()
    pv = trimport.preview(conn, "P", _files("kauf_neu"), lookup=no_lookup)
    res = trimport.book(conn, "P", pv["items"])
    assert res["booked"], res
    pos = portfolio.open_positions(conn, "P")[0]
    assert pos["ticker"] == "MSFT" and pos["currency"] == "USD"
    assert pos["entry_price"] == pytest.approx(518.40 * 1.12)
    assert pos["shares"] * pos["entry_price"] * pos["fx_entry"] == pytest.approx(1036.80)


def test_dividend_without_estimate(conn):
    portfolio.create_profile(conn, "P", 3000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "AAPL", 10, 170.0, currency="USD", fx=0.9, stop=150, on="2025-01-10")
    cash = portfolio.get_profile(conn, "P")["cash"]
    pv = trimport.preview(conn, "P", _files("dividende_alt"), lookup=no_lookup)
    trimport.book(conn, "P", pv["items"])
    d = [t for t in portfolio.trades(conn, "P") if t["action"] == "dividende"][0]
    assert d["net_pnl"] == pytest.approx(1.80) and d["tax"] == pytest.approx(0.51) and d["date"] == "2025-05-15"
    assert portfolio.get_profile(conn, "P")["cash"] == pytest.approx(cash + 1.80)
    assert tax.summary(conn, portfolio.get_profile(conn, "P"), 2025)["tax_paid"] == pytest.approx(0.16)
    # Der Tageslauf schreibt dieselbe Dividende (Yahoo, Ex-Tag) nicht noch einmal gut
    pos = portfolio.open_positions(conn, "P")[0]
    assert corporate.credit_dividend(conn, pos, "2025-05-12", 0.26) is None
    assert corporate.credit_dividend(conn, pos, "2025-05-09", 0.26) is None   # Yahoo-Tag leicht anders


def test_dividend_replaces_estimate(conn):
    portfolio.create_profile(conn, "P", 3000, "tr", "bestpreis")
    pos = portfolio.buy(conn, "P", "AAPL", 10, 170.0, currency="USD", fx=0.9, stop=150, on="2025-01-10")
    conn.executemany("INSERT INTO prices (ticker, date, close) VALUES ('EURUSD=X', ?, ?)", [("2025-05-12", 1.13)])
    conn.commit()
    est = corporate.credit_dividend(conn, dict(conn.execute("SELECT * FROM positions WHERE id=?", (pos["id"],)).fetchone()),
                                    "2025-05-12", 0.26)
    assert est
    cash = portfolio.get_profile(conn, "P")["cash"]
    pv = trimport.preview(conn, "P", _files("dividende_alt"), lookup=no_lookup)
    assert pv["items"][0]["replaces"] and "geschätzte Gutschrift" in pv["items"][0]["notes"][-1]
    trimport.book(conn, "P", pv["items"])
    divs = [t for t in portfolio.trades(conn, "P") if t["action"] == "dividende"]
    assert len(divs) == 1 and divs[0]["net_pnl"] == pytest.approx(1.80) and "TR-Abrechnung" in divs[0]["reason"]
    assert portfolio.get_profile(conn, "P")["cash"] == pytest.approx(cash - est["net"] + 1.80)


def test_dividend_new_layout_books(conn):
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    pv = trimport.preview(conn, "P", _files("dividende_neu"), lookup=no_lookup)
    assert pv["items"][0]["status"] == "neu"
    res = trimport.book(conn, "P", pv["items"])
    assert res["booked"][0]["amount"] == pytest.approx(2.93) and res["booked"][0]["position_id"] is None
    assert corporate.dividends_received(conn, "P", 2026) == pytest.approx(2.93)


def test_unknown_ticker_needs_input(conn):
    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    it = trimport.preview(conn, "P", _files("kauf_alt"), lookup=lambda i, m: None)["items"][0]
    assert it["status"] == "pruefen" and it["ticker"] is None and it["on"] is False
    it["on"] = True
    assert trimport.book(conn, "P", [it], lookup=lambda i, m: None)["failed"]   # angekreuzt, ohne Kürzel (offline)
    it["ticker"] = "sap.de"
    assert trimport.book(conn, "P", [it])["booked"][0]["ticker"] == "SAP.DE"


def test_decode_upload_data_url():
    import base64

    name, raw = trimport.decode_upload({"name": "a.pdf", "data": "data:application/pdf;base64," + base64.b64encode(b"%PDF").decode()})
    assert (name, raw) == ("a.pdf", b"%PDF")


def test_dividend_replaces_estimates_of_all_buys(conn):
    """Zwei Käufe derselben Aktie: der Tageslauf schätzt je Kauf, die Abrechnung ersetzt beide (#33)."""
    portfolio.create_profile(conn, "P", 3000, "tr", "bestpreis")
    p1 = portfolio.buy(conn, "P", "AAPL", 5, 170.0, currency="USD", fx=0.9, stop=150, on="2025-01-10")
    p2 = portfolio.buy(conn, "P", "AAPL", 5, 175.0, currency="USD", fx=0.9, stop=150, on="2025-02-10")
    conn.executemany("INSERT INTO prices (ticker, date, close) VALUES ('EURUSD=X', ?, ?)", [("2025-05-12", 1.13)])
    conn.commit()
    ests = [corporate.credit_dividend(conn, dict(conn.execute("SELECT * FROM positions WHERE id=?", (p["id"],)).fetchone()),
                                      "2025-05-12", 0.26) for p in (p1, p2)]
    assert all(ests)
    cash = portfolio.get_profile(conn, "P")["cash"]
    pv = trimport.preview(conn, "P", _files("dividende_alt"), lookup=no_lookup)
    assert "2 geschätzte Gutschriften" in pv["items"][0]["notes"][-1]
    trimport.book(conn, "P", pv["items"])
    divs = [t for t in portfolio.trades(conn, "P") if t["action"] == "dividende"]
    assert len(divs) == 1 and divs[0]["net_pnl"] == pytest.approx(1.80)
    assert portfolio.get_profile(conn, "P")["cash"] == pytest.approx(cash - sum(e["net"] for e in ests) + 1.80)
    assert corporate.dividends_received(conn, "P", 2025) == pytest.approx(1.80)
    # Der Tageslauf schreibt für keinen der beiden Käufe noch einmal gut
    for p in portfolio.open_positions(conn, "P"):
        assert corporate.credit_dividend(conn, p, "2025-05-09", 0.26) is None


def test_buy_with_outside_money_records_deposit(conn):
    portfolio.create_profile(conn, "P", 500, "tr", "bestpreis")
    conn.executemany("INSERT INTO prices (ticker, date, close) VALUES ('EURUSD=X', ?, ?)", [("2026-10-02", 1.12)])
    conn.commit()
    pv = trimport.preview(conn, "P", _files("kauf_neu"), lookup=no_lookup)
    res = trimport.book(conn, "P", pv["items"])
    assert res["booked"], res
    rows = conn.execute("SELECT date, amount FROM deposits WHERE profile='P'").fetchall()
    assert len(rows) == 1 and rows[0]["amount"] > 500
