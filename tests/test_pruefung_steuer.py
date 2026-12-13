"""Prüfung Steuer und Geld (13. 12. 2026): Tests zu den behobenen Fehlern."""
import datetime as dt

import pytest

from find_stocks import portfolio, tax


class _Jan2027(dt.date):
    @classmethod
    def today(cls):
        return dt.date(2027, 1, 4)


# ---------------------------------------------------------------- 1. Verlusttöpfe über Jahresgrenzen

def test_nachgetragener_verkauf_ins_vorjahr_zieht_folgejahr_mit(conn, monkeypatch):
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    portfolio.buy(conn, "p", "XYZ.DE", 10, 100.0, on="2026-11-02", fee=1.0)
    monkeypatch.setattr(portfolio, "date", _Jan2027)
    prof = portfolio.get_profile(conn, "p")
    tax.summary(conn, prof, 2027)               # Jahr 2027 ist schon angelegt (App am 4. 1. geöffnet)
    portfolio.sell(conn, "p", "XYZ.DE", 50.0, on="2026-12-30", fee=1.0)
    assert tax.summary(conn, prof, 2026)["stock_loss_pot"] == pytest.approx(502)
    assert tax.summary(conn, prof, 2027)["stock_loss_pot"] == pytest.approx(502)


def test_set_state_am_vorjahr_zieht_folgejahre_mit(conn):
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    prof = portfolio.get_profile(conn, "p")
    tax.summary(conn, prof, 2025)
    tax.summary(conn, prof, 2026)
    tax.set_state(conn, prof, 2025, general_loss_pot=300.0, stock_loss_pot=100.0)
    s = tax.summary(conn, prof, 2026)
    assert s["general_loss_pot"] == pytest.approx(300)
    assert s["stock_loss_pot"] == pytest.approx(100)
    tax.set_state(conn, prof, 2025, general_loss_pot=50.0)
    assert tax.summary(conn, prof, 2026)["general_loss_pot"] == pytest.approx(50)


def test_preview_sell_nutzt_jahr_des_verkaufstags(conn):
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis", allowance=0.0)
    pos = portfolio.buy(conn, "p", "XYZ.DE", 10, 100.0, on="2025-11-02", fee=0.0)
    prof = portfolio.get_profile(conn, "p")
    tax.set_state(conn, prof, 2025, stock_loss_pot=1000.0)
    tax.set_state(conn, prof, dt.date.today().year, stock_loss_pot=0.0)   # heute: Topf aufgebraucht
    assert portfolio.preview_sell(conn, pos, 150.0, fee=0.0, on="2025-12-30")["tax"] == 0
    assert portfolio.preview_sell(conn, pos, 150.0, fee=0.0)["tax"] > 0


# ---------------------------------------------------------------- 2. Split: Trades im Maßstab nach dem Split

def _split_depot(conn):
    import numpy as np
    import pandas as pd
    from find_stocks import corporate, data
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET created='2026-01-01' WHERE name='p'")
    conn.commit()
    idx = pd.bdate_range("2026-01-02", "2026-12-11")
    close = np.full(len(idx), 10.0)   # Yahoo-Kurse sind split-bereinigt: vorher 100, jetzt 10
    data.store_prices(conn, "XYZ.DE", pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close,
                                                    "Volume": 1e6}, index=idx))
    pos = portfolio.buy(conn, "p", "XYZ.DE", 10, 100.0, on="2026-02-02", fee=1.0)
    corporate.apply_split(conn, dict(conn.execute("SELECT * FROM positions WHERE id=?", (pos["id"],)).fetchone()),
                          "2026-06-01", 10)
    return pos


def test_split_depotwert_rendite_daily(conn):
    from find_stocks import rendite
    _split_depot(conn)
    d = rendite.daily(conn, portfolio.get_profile(conn, "p"), dt.date(2026, 12, 11))
    assert d["value"].iloc[-1] == pytest.approx(10000 - 1000 - 1 + 100 * 10.0)


def test_split_depot_vs_etf_und_kernplan(conn):
    from unittest import mock

    import pandas as pd
    from find_stocks import vergleich
    from find_stocks.web import kernplan
    _split_depot(conn)
    with mock.patch.object(vergleich, "etf_series", return_value=(pd.Series(dtype=float), [])):
        r = vergleich.depot_vs_etf(conn, "p", pd.Timestamp("2026-12-11"))
    assert r["trades"][0]["pnl"] == pytest.approx(100 * 10.0 - 1000 - 1)
    scr, _ = kernplan._profile_history(conn, portfolio.get_profile(conn, "p"), [pd.Timestamp("2026-12-11")],
                                       [(pd.Timestamp("2026-01-01"), 10000.0)])
    assert scr[0] == pytest.approx(10000 - 1)


def test_split_kerncheck_core_lots(conn):
    from find_stocks import corporate
    from find_stocks.web import kerncheck
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    pos = portfolio.buy(conn, "p", "ETF.DE", 10, 100.0, instrument="etf", on="2026-02-02", fee=0.0)
    corporate.apply_split(conn, dict(conn.execute("SELECT * FROM positions WHERE id=?", (pos["id"],)).fetchone()),
                          "2026-06-01", 10)
    (lot,) = kerncheck.core_lots(conn, "p", dt.date(2026, 12, 11))["ETF.DE"]
    assert lot[1] == pytest.approx(100)
    assert lot[2] == pytest.approx(1000)


def test_split_wochenbericht_nicht_doppelt(conn):
    import pandas as pd
    from find_stocks import wochenbericht
    pos = _split_depot(conn)
    r = wochenbericht._position_result(conn, dict(conn.execute("SELECT * FROM positions WHERE id=?",
                                                               (pos["id"],)).fetchone()), pd.Timestamp("2026-01-01"))
    assert r["pnl"] == pytest.approx(100 * 10.0 - 1000 - 1)


# ---------------------------------------------------------------- 3. ETC: kein Fonds, keine Teilfreistellung

def test_etc_erkennung():
    from find_stocks import rules
    assert rules.instrument_of("4GLD.DE", "WisdomTree Physical Gold ETC") == "etc"
    assert rules.instrument_of("XAD5.DE", "Xtrackers Physical Gold ETC (EUR)") == "etc"
    assert rules.instrument_of("X.DE", "Gold", asset_type="etc") == "etc"
    assert rules.instrument_of("EUNL.DE", "iShares Core MSCI World UCITS ETF") == "etf"
    assert rules.instrument_of("SAP.DE", "SAP SE") == "aktie"


def test_etc_steuer_ohne_teilfreistellung_allgemeiner_topf():
    assert tax.taxable_part(100.0, "etc") == 100.0
    st = {"allowance_used": 0.0, "stock_loss_pot": 0.0, "general_loss_pot": 0.0, "tax_paid": 0.0,
          "taxed_stock_base": 0.0, "taxed_other_base": 0.0, "allowance_stock": 0.0}
    v = tax.depot_view(st, 0.0, [{"ticker": "4GLD.DE", "name": "Gold", "instrument": "etc", "pnl": 100.0}],
                       today=dt.date(2026, 6, 1))
    row = v["positions"][0]
    assert row["is_stock"] is False and row["taxable"] == 100.0
    assert "Teilfreistellung" not in row["note"]


def test_etc_kauf_und_verlust_in_allgemeinen_topf(conn):
    conn.execute("INSERT INTO securities (ticker, name, market, currency) VALUES ('4GLD.DE', "
                 "'WisdomTree Physical Gold ETC', 'de', 'EUR')")
    conn.commit()
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    pos = portfolio.buy(conn, "p", "4GLD.DE", 10, 100.0, fee=0.0)
    assert pos["instrument"] == "etc"
    r = portfolio.sell(conn, "p", "4GLD.DE", 90.0, fee=0.0, securities_only=True)
    assert r["is_stock"] is False
    s = tax.summary(conn, portfolio.get_profile(conn, "p"), dt.date.today().year)
    assert s["general_loss_pot"] == pytest.approx(100) and s["stock_loss_pot"] == 0


def test_csv_etc_wertpapierart_wird_weitergegeben():
    from find_stocks import csvimport
    csv_ = "Datum;Typ;ISIN;Name;Stück;Kurs;Gebühren;Steuern;Wertpapierart\n" \
           "02.12.2026;Kauf;GB00BS840F36;Gold;1;150,00;1,00;0;ETC\n"
    (it,) = csvimport.parse(csv_, "x.csv")
    assert it["asset_type"] == "etc"


def test_trimport_kauf_etc(conn):
    from find_stocks import trimport
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    it = {"kind": "kauf", "ticker": "4GLD.DE", "name": "WisdomTree Physical Gold ETC", "asset_class": "FUND",
          "date": "2026-12-01", "shares": 10.0, "gross_eur": 1000.0, "fee": 1.0}
    r = trimport._book_buy(conn, "p", it, {}, {"name": "WisdomTree Physical Gold", "currency": "EUR"}, "EUR")
    assert conn.execute("SELECT instrument, horizon FROM positions WHERE id=?",
                        (r["position_id"],)).fetchone()["instrument"] == "etc"


# ---------------------------------------------------------------- 4. Dividende: Steuerjahr = Jahr des Zahltags

def test_dividende_steuer_im_jahr_des_zahltags(conn, monkeypatch):
    from find_stocks import corporate, data
    monkeypatch.setattr(data, "fx_rate", lambda *a, **k: 1.0)
    portfolio.create_profile(conn, "p", 20000, "tr", "bestpreis", allowance=0.0)
    pos = portfolio.buy(conn, "p", "SAP.DE", 100, 100.0, on="2026-11-02", fee=1.0)
    prof = portfolio.get_profile(conn, "p")
    r = corporate.credit_dividend(conn, dict(conn.execute("SELECT * FROM positions WHERE id=?", (pos["id"],)).fetchone()),
                                  "2026-12-28", 2.0, pay_day="2027-01-05")
    assert r["tax"] > 0
    assert tax.summary(conn, prof, 2026)["tax_paid"] == 0
    assert tax.summary(conn, prof, 2027)["tax_paid"] == pytest.approx(r["tax"])
    assert conn.execute("SELECT date FROM trades WHERE action='dividende'").fetchone()["date"] == "2027-01-05"


def test_abrechnung_ersetzt_schaetzung_im_anderen_jahr(conn, monkeypatch):
    from unittest import mock

    from find_stocks import corporate, data, trimport
    monkeypatch.setattr(data, "fx_rate", lambda *a, **k: 1.0)
    portfolio.create_profile(conn, "p", 20000, "tr", "bestpreis", allowance=0.0)
    pos = portfolio.buy(conn, "p", "SAP.DE", 100, 100.0, on="2026-11-02", fee=1.0)
    prof = portfolio.get_profile(conn, "p")
    corporate.credit_dividend(conn, dict(conn.execute("SELECT * FROM positions").fetchone()), "2026-12-28", 2.0)
    assert tax.summary(conn, prof, 2026)["tax_paid"] > 0
    it = {"kind": "dividende", "ticker": "SAP.DE", "isin": "DE0007164600", "date": "2027-01-05", "ex_date": "2026-12-28",
          "gross_eur": 200.0, "withholding": 0.0, "tax": 52.75, "net": 147.25, "shares": 100, "price": 2.0,
          "name": "SAP"}
    with mock.patch.object(trimport.universe, "ensure_security", return_value={"currency": "EUR", "name": "SAP"}):
        res = trimport._book_dividend(conn, "p", it, "EUR")
    assert res["replaced"]
    s26, s27 = tax.summary(conn, prof, 2026), tax.summary(conn, prof, 2027)
    assert s26["tax_paid"] == pytest.approx(0, abs=0.01)
    assert s26["taxed_other_base"] == pytest.approx(0, abs=0.01)
    assert s27["tax_paid"] == pytest.approx(52.75)
    assert s27["taxed_other_base"] == pytest.approx(200)
    assert portfolio.get_profile(conn, "p")["cash"] == pytest.approx(20000 - 10001 + 147.25)
    assert pos["id"]


def test_abrechnung_findet_schaetzung_auf_zahltag(conn, monkeypatch):
    from unittest import mock

    from find_stocks import corporate, data, trimport
    monkeypatch.setattr(data, "fx_rate", lambda *a, **k: 1.0)
    portfolio.create_profile(conn, "p", 20000, "tr", "bestpreis", allowance=0.0)
    portfolio.buy(conn, "p", "SAP.DE", 100, 100.0, on="2026-11-02", fee=1.0)
    corporate.credit_dividend(conn, dict(conn.execute("SELECT * FROM positions").fetchone()), "2026-11-20", 2.0,
                              pay_day="2026-12-10")
    it = {"kind": "dividende", "ticker": "SAP.DE", "isin": "DE0007164600", "date": "2026-12-10", "ex_date": "2026-11-20",
          "gross_eur": 200.0, "withholding": 0.0, "tax": 52.75, "net": 147.25, "shares": 100, "price": 2.0,
          "name": "SAP"}
    with mock.patch.object(trimport.universe, "ensure_security", return_value={"currency": "EUR", "name": "SAP"}):
        assert trimport._book_dividend(conn, "p", it, "EUR")["replaced"]
    assert conn.execute("SELECT COUNT(*) n FROM trades WHERE action='dividende'").fetchone()["n"] == 1


# ---------------------------------------------------------------- 5. CSV: Depotübertrag, Vorzeichen der Steuer

def test_csv_auslieferung_kein_verkauf_und_steuer_positiv():
    from find_stocks import csvimport
    csv_ = ("Datum;Typ;ISIN;Name;Stück;Kurs;Gebühren;Steuern\n"
            "02.12.2026;Auslieferung;DE0007164600;SAP;10;150,00;0;0\n"
            "02.12.2026;Delivery (Outbound);DE0007164600;SAP;10;150,00;0;0\n"
            "03.12.2026;Verkauf;DE0007164600;SAP;1;150,00;-1,00;-12,50\n")
    items = csvimport.parse(csv_, "x.csv")
    sells = [i for i in items if i.get("kind") == "verkauf"]
    assert len(sells) == 1
    assert sells[0]["tax"] == 12.5 and sells[0]["fee"] == 1.0
    assert sells[0]["net"] == pytest.approx(150 - 1 - 12.5)
    assert any("Depotübertrag" in (i.get("skip") or "") for i in items)


# ---------------------------------------------------------------- 6./7. Kapital 0, Einzahlungen im ETF-Vergleich

def test_kapital_null_kein_absturz(conn):
    import pandas as pd
    from find_stocks import rendite, vergleich
    from find_stocks.web import server
    portfolio.create_profile(conn, "p", 1000, "tr", "bestpreis")
    rendite.book_cash_flow(conn, "p", -1000)
    assert portfolio.get_profile(conn, "p")["capital"] == 0
    conn.executescript(server.ALERTS_SCHEMA)
    assert server.overview(conn, "p")["pnl_pct"] is None
    etf = pd.Series([100.0, 110.0], index=pd.to_datetime(["2020-01-02", "2030-01-02"]))
    conn.execute("UPDATE profiles SET created='2020-01-02' WHERE name='p'")
    w = vergleich.whole_depot_vs_etf(conn, "p", etf, pd.Timestamp("2030-01-02"))
    assert w["pct"] is None and w["etf_pct"] is None


def test_ganzes_depot_einzahlung_erst_ab_ihrem_tag(conn):
    import pandas as pd
    from find_stocks import rendite, vergleich
    portfolio.create_profile(conn, "p", 1000, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET created='2026-01-02' WHERE name='p'")
    conn.commit()
    rendite.book_cash_flow(conn, "p", 1000, on="2026-07-01")
    etf = pd.Series([100.0, 200.0, 200.0], index=pd.to_datetime(["2026-01-02", "2026-07-01", "2026-12-01"]))
    cfg = vergleich.settings()
    w = vergleich.whole_depot_vs_etf(conn, "p", etf, pd.Timestamp("2026-12-01"))
    keep = 1 - cfg["spread_pct"] / 100
    # 1000 ab Start (verdoppelt), 1000 erst ab Juli (unverändert)
    assert w["etf_value"] == pytest.approx(2000 * keep + 1000 * keep - 2 * cfg["kauf_gebuehr"])


# ---------------------------------------------------------------- 8. /api/tax/state

def test_api_tax_state_pauschbetrag_kirchensteuer_jahr(home):
    import threading
    from http.server import ThreadingHTTPServer

    from find_stocks import db
    from find_stocks.web import server
    from tests.test_web import _post, _post_raw
    conn = db.connect()
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    portfolio.create_profile(conn, "Q", 10_000, "tr", "bestpreis")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        # allein veranlagt: höchstens 1.000 € je Depot
        code, _ = _post_raw(port, "/api/tax/state", {"profil": "P", "allowance": 1500})
        assert code == 400
        # Kirchensteuer gilt für alle Depots
        _post(port, "/api/tax/state", {"profil": "P", "church_tax": 0.09})
        assert {r["church_tax"] for r in conn.execute("SELECT church_tax FROM profiles")} == {0.09}
        # Vorjahr korrigierbar, gezahlte Steuer wird übernommen
        last = dt.date.today().year - 1
        st = _post(port, "/api/tax/state", {"profil": "P", "year": last, "general_loss_pot": 70, "tax_paid": 12.5})
        assert st["year"] == last and st["general_loss_pot"] == 70 and st["tax_paid"] == 12.5
        code, _ = _post_raw(port, "/api/tax/state", {"profil": "P", "year": dt.date.today().year + 1})
        assert code == 400
    finally:
        httpd.shutdown()
        conn.close()


# ---------------------------------------------------------------- 9. Kleinkram

def test_apply_ohne_minus_null():
    st = {"allowance_used": 0.0, "stock_loss_pot": 0.0, "general_loss_pot": 0.0, "tax_paid": 0.0,
          "taxed_stock_base": 0.0, "taxed_other_base": 0.0, "allowance_stock": 0.0}
    assert str(tax.apply(st, -100.0, True, 0.0).tax) == "0.0"


def test_szenario_etf_mit_teilfreistellung(home, monkeypatch):
    from find_stocks import data
    from find_stocks.web import server, szenario
    from tests.conftest import make_prices
    conn = server._conn()
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    conn.execute("INSERT INTO securities (ticker, name, market, currency) VALUES "
                 "('EUNL.DE','iShares Core MSCI World UCITS ETF','de','EUR')")
    data.store_prices(conn, "EUNL.DE", make_prices(1500, drift=0.0004, seed=2))
    calls = []
    real = tax.estimate
    monkeypatch.setattr(szenario.tax, "estimate", lambda c, p, y, pnl, is_stock: calls.append((pnl, is_stock))
                        or real(c, p, y, pnl, is_stock))
    r = szenario.payload(conn, "P", "EUNL.DE", months=3, amount=1000)
    assert calls and all(s is False for _, s in calls)
    good = r["good"]
    assert calls[-1][0] == pytest.approx((good["gross"] - good["costs"]) * 0.7, abs=0.05)


def _plan_setup(conn, close_fn):
    import numpy as np
    import pandas as pd
    from find_stocks import data
    from find_stocks.web import stock
    portfolio.create_profile(conn, "S", 1000, "tr", "bestpreis")
    conn.execute("INSERT INTO securities (ticker, name, market, currency) VALUES ('EUNL.DE','World','de','EUR')")
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=600)
    jan1 = pd.Timestamp(pd.Timestamp.today().year, 1, 1)
    px = np.array([close_fn(d >= jan1) for d in idx], dtype=float)
    data.store_prices(conn, "EUNL.DE", pd.DataFrame({"Open": px, "High": px, "Low": px, "Close": px, "Volume": 1e5},
                                                    index=idx))
    start = (pd.Timestamp.today() - pd.DateOffset(months=18)).date().isoformat()
    stock.plan_add(conn, "S", {"ticker": "EUNL.DE", "amount": "100", "rhythm": "monatlich", "day": 2, "start": start})
    return stock.plans_payload(conn, "S")


def test_sparplan_vorabpauschale_ohne_wertzuwachs_null(home):
    from find_stocks.web import server
    r = _plan_setup(server._conn(), lambda this_year: 100.0)
    assert r["vorabpauschale_taxable"] == pytest.approx(0)


def test_sparplan_vorabpauschale_wert_am_jahresanfang(home):
    from find_stocks import vergleich
    from find_stocks.web import server
    year = dt.date.today().year
    r = _plan_setup(server._conn(), lambda this_year: 200.0 if this_year else 100.0)
    bz = vergleich.basiszins(year) / 100
    assert r["basiszins_pct"] == pytest.approx(bz * 100)
    units = sum(x["shares"] * (1.0 if int(x["date"][:4]) < year else (13 - int(x["date"][5:7])) / 12)
                for x in r["plans"][0]["runs"])
    assert r["vorabpauschale_taxable"] == pytest.approx(units * 100.0 * bz * 0.7 * 0.7, rel=1e-6)
