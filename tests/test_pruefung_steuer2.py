"""Prüfung Steuer und Daten, zweite Runde (13. 12. 2026): Quellensteuer nach Sitzland, Quellensteuertopf,
Renten-/Geldmarkt-ETFs ohne Teilfreistellung, Kundentrennung der Kapitalmaßnahmen, Short-Bewertung."""
import pytest

from find_stocks import dividends, tax


def _state(used=0.0, pot=0.0, qst_pot=0.0):
    return {"allowance_used": used, "allowance_stock": 0.0, "stock_loss_pot": 0.0, "general_loss_pot": pot,
            "tax_paid": 0.0, "taxed_stock_base": 0.0, "taxed_other_base": 0.0, "qst_pot": qst_pot}


# ---------------------------------------------------------------- 1. Quellensteuer nach Sitzland (ISIN)

def test_quellensteuer_nach_isin_statt_boersenplatz():
    # Airbus an Xetra: Sitz Niederlande, 15 % Quellensteuer (nicht 0 % wie eine deutsche Aktie)
    assert dividends.withholding("AIR.DE", isin="NL0000235190") == (0.15, 0.15)
    # Shell in Amsterdam: Sitz Großbritannien, keine Quellensteuer
    assert dividends.withholding("SHELL.AS", isin="GB00BP6MXD84") == (0.0, 0.0)
    # Nestlé in Frankfurt: Schweiz 35 %, anrechenbar 15 %
    assert dividends.withholding("NESM.F", isin="CH0038863350") == (0.35, 0.15)
    # ASML an der Nasdaq: Niederlande
    assert dividends.withholding("ASML", isin="NL0010273215") == (0.15, 0.15)
    # Frankreich: anrechenbar 12,8 % (französischer Satz für Privatanleger seit 2018)
    assert dividends.withholding("AI.PA", isin="FR0000120073") == (0.25, 0.128)
    # H-Aktie: China 10 %
    assert dividends.withholding("0939.HK", isin="CNE1000002H1") == (0.10, 0.10)
    # Steueroasen und Luxemburg
    assert dividends.withholding("X", isin="KYG017191142") == (0.0, 0.0)
    assert dividends.withholding("X", isin="LU0569974404") == (0.15, 0.15)
    # ohne ISIN: Börsenplatz wie bisher
    assert dividends.withholding("ALV.DE") == (0.0, 0.0)
    assert dividends.withholding("NESN.SW") == (0.35, 0.15)
    assert dividends.withholding("KO") == (0.15, 0.15)
    # ETF: nie Quellensteuer beim Anleger
    assert dividends.withholding("EUNL.DE", "etf", isin="IE00B4L5Y983") == (0.0, 0.0)


def test_quellensteuer_isin_aus_tr_isin_tabelle(conn):
    from find_stocks import trimport
    trimport.ensure_schema(conn)
    conn.execute("INSERT INTO tr_isin (isin, ticker, name, updated) VALUES (?,?,?,?)",
                 ("NL0000235190", "AIR.DE", "Airbus", "2026-12-01"))
    assert dividends.withholding("AIR.DE", conn=conn) == (0.15, 0.15)
    r = dividends.net_dividend(_state(1000), 100.0, "AIR.DE", "aktie", 1000, conn=conn)
    assert r["withholding"] == 15.0 and r["tax"] == 10.55


def test_quellensteuer_jahresliste_nach_land(conn):
    from find_stocks import portfolio, trimport
    trimport.ensure_schema(conn)
    conn.execute("INSERT INTO tr_isin (isin, ticker, name, updated) VALUES (?,?,?,?)",
                 ("NL0000235190", "AIR.DE", "Airbus", "2026-12-01"))
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    conn.execute("INSERT INTO trades (profile, ticker, side, instrument, action, shares, price, fee, date, gross_pnl) "
                 "VALUES ('p','AIR.DE','long','aktie','dividende',10,2.0,0,'2026-04-20',20.0)")
    r = dividends.withholding_year(conn, "p", 2026)
    assert [c["country"] for c in r["countries"]] == ["Niederlande"]
    assert r["withheld"] == 3.0
