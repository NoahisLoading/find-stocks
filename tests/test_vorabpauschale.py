"""Vorabpauschale (§ 18 InvStG): Buchung am ersten Werktag, Steuer im neuen Jahr, Abzug beim Verkauf (§ 19)."""
from datetime import date

import pandas as pd
import pytest

from find_stocks import corporate, data, portfolio, tax, trimport, vergleich, vorabpauschale as vp

T = "VWCE.DE"
RATE = tax.combined_rate(0.0)


@pytest.fixture(autouse=True)
def _basiszins(monkeypatch):
    monkeypatch.setattr(vergleich, "basiszins", lambda year: 3.2 if year >= 2018 else 0.0)


def _prices(conn, ticker=T, p0=100.0, p1=120.0, end="2026-12-31", scale=1.0):
    """Bis Ende 2025 konstant p0, 2026 linear bis p1 (am letzten Tag bis `end`)."""
    idx = pd.bdate_range("2025-01-02", "2026-12-31")
    vals = []
    n26 = len([d for d in idx if d.year == 2026])
    i = 0
    for d in idx:
        if d.year < 2026:
            vals.append(p0)
        else:
            i += 1
            vals.append(p0 + (p1 - p0) * i / n26)
    s = pd.Series(vals, index=idx) * scale
    s = s[s.index <= pd.Timestamp(end)]
    df = pd.DataFrame({"Open": s, "High": s, "Low": s, "Close": s, "Volume": 1.0})
    data.store_prices(conn, ticker, df)


def _setup(conn, allowance=1000.0, new_lot=True, cash=10_000):
    portfolio.create_profile(conn, "P", cash, "tr", "bestpreis", allowance=allowance)
    a = portfolio.buy(conn, "P", T, 10, 95.0, instrument="etf", on="2025-03-03", fee=1.0)
    b = portfolio.buy(conn, "P", T, 10, 105.0, instrument="etf", on="2026-04-10", fee=1.0) if new_lot else None
    return a, b


def test_formel():
    assert vp.per_unit(100, 120, 3.2) == pytest.approx(2.24)          # 100 × 3,2 % × 0,7
    assert vp.per_unit(100, 101, 3.2) == pytest.approx(1.0)           # Deckel: Wertzuwachs
    assert vp.per_unit(100, 90, 3.2) == 0.0                           # Verlustjahr
    assert vp.per_unit(100, 120, 3.2, dist=1.0) == pytest.approx(1.24)   # Ausschüttung abgezogen
    assert vp.per_unit(100, 120, 3.2, dist=3.0) == 0.0
    # Deckel mit Ausschüttung: Kurs fällt um 1, Ausschüttung 1,5 -> Mehrbetrag 0,5, minus 1,5 -> 0
    assert vp.per_unit(100, 99, 3.2, dist=1.5) == 0.0
    assert vp.per_unit(100, 120, 0.0) == 0.0
    assert vp.first_workday(2027) == date(2027, 1, 2)   # Samstag zählt als Werktag
    assert vp.first_workday(2028) == date(2028, 1, 3)   # 2.1.2028 ist Sonntag


def test_buchung_zwoelftel_und_idempotenz(conn):
    _prices(conn)
    a, b = _setup(conn)
    assert vp.run(conn, "P", date(2026, 12, 31))["booked"] == []     # 2025 nach Januar: Tageslauf bucht nicht nach
    r = vp.run(conn, "P", date(2026, 12, 31), year=2026)              # noch nicht fällig
    assert r["booked"] == [] and "nicht fällig" in r["status"]
    r = vp.run(conn, "P", date(2027, 1, 2))
    by = {x["position_id"]: x for x in r["booked"]}
    assert by[a["id"]]["vap"] == pytest.approx(22.40)                 # 10 × 2,24
    assert by[b["id"]]["vap"] == pytest.approx(16.80)                 # April: 9/12
    assert all(x["tax"] == 0 and x["date"] == "2027-01-02" for x in r["booked"])
    p = portfolio.get_profile(conn, "P")
    assert tax.summary(conn, p, 2027)["allowance_used"] == pytest.approx(39.20 * 0.7)
    assert tax.summary(conn, p, 2026)["allowance_used"] == 0
    trs = [t for t in portfolio.trades(conn, "P") if t["action"] == "vorabpauschale"]
    assert len(trs) == 2 and {t["reason"] for t in trs} == {"Vorabpauschale 2026"}
    assert sum(t["gross_pnl"] for t in trs) == pytest.approx(39.20) and all(t["net_pnl"] == 0 for t in trs)
    # zweiter Lauf, auch über die CLI: nichts doppelt
    assert vp.run(conn, "P", date(2027, 1, 4))["booked"] == []
    assert vp.run(conn, "P", date(2027, 3, 1), year=2026, force=True)["booked"] == []
    assert len([t for t in portfolio.trades(conn, "P") if t["action"] == "vorabpauschale"]) == 2
    booked = vp.year_booked(conn, "P", 2027)
    assert booked["year"] == 2026 and booked["vap"] == pytest.approx(39.20) and booked["n"] == 2


def test_steuer_im_neuen_jahr_mit_freibetrag(conn):
    _prices(conn)
    _setup(conn, allowance=10.0, new_lot=False)
    cash0 = portfolio.get_profile(conn, "P")["cash"]
    r = vp.run(conn, "P", date(2027, 1, 4))
    tx = round((22.40 * 0.7 - 10.0) * RATE, 2)
    assert r["booked"][0]["tax"] == pytest.approx(tx)
    p = portfolio.get_profile(conn, "P")
    assert p["cash"] == pytest.approx(cash0 - tx)
    st = tax.summary(conn, p, 2027)
    assert st["tax_paid"] == pytest.approx(tx, abs=0.01) and st["allowance_used"] == pytest.approx(10.0)


def test_ausschuettung_abgezogen(conn):
    _prices(conn)
    a, _ = _setup(conn, new_lot=False)
    conn.execute("INSERT INTO trades (profile, position_id, ticker, side, instrument, action, shares, price, fee, date, "
                 "gross_pnl, tax, net_pnl, reason) VALUES ('P',?,?,'long','etf','dividende',10,1.5,0,'2026-06-20',15,0,15,"
                 "'Dividende')", (a["id"], T))
    conn.commit()
    r = vp.run(conn, "P", date(2027, 1, 4))
    assert r["booked"][0]["vap"] == pytest.approx(10 * (2.24 - 1.5))


def test_verlustjahr_bucht_null(conn):
    _prices(conn, p1=90.0)
    _setup(conn, new_lot=False)
    r = vp.run(conn, "P", date(2027, 1, 4))
    assert r["booked"][0]["vap"] == 0 and r["booked"][0]["tax"] == 0
    assert not [t for t in portfolio.trades(conn, "P") if t["action"] == "vorabpauschale"]
    assert vp.run(conn, "P", date(2027, 1, 5))["booked"] == []      # trotzdem als erledigt gemerkt


def test_kurs_fehlt_erneut_versuchen_dann_hinweis(conn):
    _prices(conn, end="2026-12-10")
    _setup(conn, new_lot=False)
    r = vp.run(conn, "P", date(2027, 1, 4))
    assert r["booked"] == [] and r["pending"] and "bis Ende Januar" in r["hint"] and not r.get("hint_new")
    r = vp.run(conn, "P", date(2027, 2, 1))
    assert r["booked"] == [] and r.get("hint_new") and "nachholen" in r["hint"]
    assert not vp.run(conn, "P", date(2027, 2, 2)).get("hint_new")   # Hinweis nur einmal
    _prices(conn)                                                      # Kurse nachgeladen
    assert vp.run(conn, "P", date(2027, 2, 3))["booked"] == []        # Tageslauf nach Januar bucht nicht still
    r = vp.run(conn, "P", date(2027, 2, 3), year=2026, force=True)    # CLI holt nach
    assert r["booked"][0]["vap"] == pytest.approx(22.40) and r["booked"][0]["date"] == "2027-01-02"
    assert vp.year_booked(conn, "P", 2027)["missing"] == []


def test_trocken_bucht_nichts(conn):
    _prices(conn)
    _setup(conn, new_lot=False)
    r = vp.run(conn, "P", date(2027, 1, 4), dry=True)
    assert r["rows"][0]["vap"] == pytest.approx(22.40) and r["booked"] == []
    assert not [t for t in portfolio.trades(conn, "P") if t["action"] == "vorabpauschale"]


def _taxable_sale(pv, vap):
    return tax.taxable_part(pv["net_before_tax"] - vap, "etf")


def test_verkauf_zieht_ab_teilweise_und_ganz(conn):
    _prices(conn)
    a, _ = _setup(conn, allowance=0.0, new_lot=False)
    vp.run(conn, "P", date(2027, 1, 4))
    pos = portfolio.find_position(conn, "P", T)
    pv = portfolio.preview_sell(conn, pos, 120.0, shares=4, fee=1.0, on="2027-03-01")
    assert pv["vorabpauschale"] == pytest.approx(22.40 * 0.4)
    st = dict(tax.summary(conn, portfolio.get_profile(conn, "P"), 2027))
    expect = tax.apply(st, _taxable_sale(pv, 8.96), False, 0.0).tax
    assert pv["tax"] == pytest.approx(expect) and "Vorabpauschale abgezogen" in pv["tax_note"]
    # ohne Abzug wäre die Steuer höher
    assert pv["tax"] < tax.taxable_part(pv["net_before_tax"], "etf") * RATE - 1
    r = portfolio.sell(conn, "P", T, 120.0, shares=4, fee=1.0, on="2027-03-01")
    assert r["vorabpauschale"] == pytest.approx(8.96) and r["tax"] == pytest.approx(expect)
    row = conn.execute("SELECT * FROM vorabpauschale WHERE position_id=?", (a["id"],)).fetchone()
    assert row["amount_left"] == pytest.approx(13.44) and row["shares_left"] == pytest.approx(6)
    pos = portfolio.find_position(conn, "P", T)
    assert portfolio.preview_sell(conn, pos, 120.0, on="2027-03-01")["vorabpauschale"] == pytest.approx(13.44)
    portfolio.sell(conn, "P", T, 120.0, fee=1.0, on="2027-03-02")
    row = conn.execute("SELECT * FROM vorabpauschale WHERE position_id=?", (a["id"],)).fetchone()
    assert row["amount_left"] == 0 and row["shares_left"] == 0


def test_verkauf_fifo_ueber_lose(conn):
    _prices(conn)
    _setup(conn)
    vp.run(conn, "P", date(2027, 1, 4))
    r = portfolio.sell(conn, "P", T, 120.0, shares=15, fee=1.0, on="2027-03-01")
    assert r["lots"] == 2 and r["vorabpauschale"] == pytest.approx(22.40 + 16.80 / 2)
    left = conn.execute("SELECT SUM(amount_left) FROM vorabpauschale WHERE profile='P'").fetchone()[0]
    assert left == pytest.approx(8.40)


def test_split_nach_der_buchung(conn):
    _prices(conn)
    a, _ = _setup(conn, new_lot=False)
    vp.run(conn, "P", date(2027, 1, 4))
    corporate.apply_split(conn, portfolio.find_position(conn, "P", T), "2027-01-15", 2.0)
    pos = portfolio.find_position(conn, "P", T)
    assert pos["shares"] == 20
    assert portfolio.preview_sell(conn, pos, 60.0, shares=10, on="2027-03-01")["vorabpauschale"] == pytest.approx(11.20)


def test_split_im_jahr_bereinigt(conn):
    # Split 1:2 im Juni 2026: Kurse von Yahoo split-bereinigt (halbe Werte), Kauf-Trade im alten Maßstab
    _prices(conn, scale=0.5)
    a, _ = _setup(conn, new_lot=False)
    corporate.apply_split(conn, portfolio.find_position(conn, "P", T), "2026-06-01", 2.0)
    r = vp.run(conn, "P", date(2027, 1, 4))
    assert r["rows"][0]["shares"] == pytest.approx(20)
    assert r["booked"][0]["vap"] == pytest.approx(22.40)            # 20 × 50 × 3,2 % × 0,7


def test_verkauf_im_jahr_zaehlt_nicht(conn):
    _prices(conn)
    _setup(conn, new_lot=False)
    portfolio.sell(conn, "P", T, 110.0, shares=4, fee=1.0, on="2026-09-01")
    r = vp.run(conn, "P", date(2027, 1, 4))
    assert r["booked"][0]["shares"] == pytest.approx(6) and r["booked"][0]["vap"] == pytest.approx(13.44)


def test_aktien_ohne_vorabpauschale(conn):
    _prices(conn, ticker="SAP.DE")
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "SAP.DE", 10, 95.0, on="2025-03-03", fee=1.0)
    assert vp.run(conn, "P", date(2027, 1, 4))["rows"] == []
    pos = portfolio.find_position(conn, "P", "SAP.DE")
    assert portfolio.preview_sell(conn, pos, 120.0)["vorabpauschale"] == 0


def test_depot_view_mindert_steuer():
    st = {"allowance_used": 0.0, "stock_loss_pot": 0.0, "general_loss_pot": 0.0, "tax_paid": 0.0,
          "taxed_stock_base": 0.0, "taxed_other_base": 0.0, "allowance_stock": 0.0}
    v = tax.depot_view(st, 0.0, [{"ticker": T, "instrument": "etf", "pnl": 100.0, "vap": 20.0}], today=date(2027, 3, 1))
    row = v["positions"][0]
    assert row["taxable"] == pytest.approx(56.0) and row["tax"] == pytest.approx(56.0 * RATE, abs=0.01)
    assert row["net"] == pytest.approx(100 - row["tax"]) and "Vorabpauschale abgezogen" in row["note"]


def test_import_vorabpauschale_ohne_doppelbuchung(conn):
    _prices(conn)
    _setup(conn, new_lot=False)
    vp.run(conn, "P", date(2027, 1, 4))
    trimport.ensure_schema(conn)
    text = ("TRADE REPUBLIC BANK GMBH\nVORABPAUSCHALE\nVanguard FTSE All-World IE00BK5BQT80\n10 Stk.\n"
            "Vorabpauschale 22,40 EUR\nKapitalertragsteuer 0,00 EUR\nVERRECHNUNGSKONTO\n")
    it = trimport.parse_text(text, "vap.pdf")
    assert it["skip"] == trimport.VAP_SKIP
    head = "date,type,account_type,asset_class,name,symbol,shares,price,amount,fee,tax,currency,transaction_id"
    csv_items = trimport.parse_csv(head + "\n2027-01-02,VORABPAUSCHALE,DEFAULT,FUND,VWCE,IE00BK5BQT80,,,0,,-1.2,EUR,x1",
                                   "export.csv")
    res = trimport._check(conn, portfolio.get_profile(conn, "P"), [it, *csv_items])
    assert all(x["status"] == "übersprungen" and not x["on"] for x in res["items"])
    assert all(any("Schon von der App gebucht: 2026: 22,40 €" in n for n in x["notes"]) for x in res["items"])
    cash = portfolio.get_profile(conn, "P")["cash"]
    trimport.book(conn, "P", res["items"])
    assert portfolio.get_profile(conn, "P")["cash"] == cash
    assert len([t for t in portfolio.trades(conn, "P") if t["action"] == "vorabpauschale"]) == 1


def test_steuer_seite_zeigt_gebuchte(conn, monkeypatch):
    from find_stocks.web import server
    _prices(conn)
    _setup(conn, new_lot=False)
    vp.run(conn, "P", date(2027, 1, 4))

    class D(date):
        @classmethod
        def today(cls):
            return date(2027, 1, 5)
    monkeypatch.setattr(server, "date", D)
    out = server.tax_payload(conn, "P")
    assert out["vorabpauschale"]["booked"]["vap"] == pytest.approx(22.40)
    assert out["realized"]["vorabpauschale"]["n"] == 1
    pos = out["positions"][0]
    assert pos["vap"] == pytest.approx(22.40) and "Vorabpauschale abgezogen" in pos["note"]


def test_texte_ohne_alten_hinweis():
    from pathlib import Path
    import find_stocks
    root = Path(find_stocks.__file__).parent
    for f in ("web/static/app.js", "web/kerncheck.py"):
        assert "die App rechnet das in der Vorschau noch nicht" not in (root / f).read_text()
