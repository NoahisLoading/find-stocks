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


# ---------------------------------------------------------------- 2. Quellensteuertopf

def test_quellensteuertopf_dividende_im_freibetrag_merkt_quellensteuer():
    st = _state(0)
    r = dividends.net_dividend(st, 100.0, "KO", "aktie", 1000)
    assert r["tax"] == 0 and r["withholding"] == 15.0
    assert st["qst_pot"] == pytest.approx(15.0)          # nicht angerechnet, für später im Jahr gemerkt
    # später im Jahr: Verkaufsgewinn, Freibetrag aufgebraucht -> Topf wird auf die Steuer angerechnet
    st["allowance_used"] = 1000
    res = tax.apply(st, 200.0, True, 1000)
    assert res.tax == pytest.approx(round(200 * 0.26375 - 15 * 0.26375 / 0.25, 2))
    assert st["qst_pot"] == pytest.approx(0.0)


def test_quellensteuertopf_wird_auf_deutsche_dividende_angerechnet():
    st = _state(1000, qst_pot=15.0)
    r = dividends.net_dividend(st, 100.0, "ALV.DE", "aktie", 1000)
    assert r["tax"] == 10.55 and st["qst_pot"] == pytest.approx(0.0)
    # eigene Quellensteuer zuerst, Topf nur bis zur deutschen Steuer
    st = _state(1000, qst_pot=50.0)
    r = dividends.net_dividend(st, 100.0, "KO", "aktie", 1000)
    assert r["tax"] == pytest.approx(0.0) and st["qst_pot"] == pytest.approx(40.0)


def test_quellensteuertopf_im_verlusttopf():
    st = _state(1000, pot=500.0)
    dividends.net_dividend(st, 100.0, "NESN.SW", "aktie", 1000)
    assert st["qst_pot"] == pytest.approx(15.0) and st["general_loss_pot"] == pytest.approx(400.0)


def test_quellensteuertopf_gespeichert_und_verfaellt_am_jahresende(conn):
    from find_stocks import portfolio
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    prof = portfolio.get_profile(conn, "p")
    st = tax._state(conn, "p", 2026, prof["allowance"])
    dividends.net_dividend(st, 100.0, "KO", "aktie", prof["allowance"])
    tax._save(conn, st)
    assert tax.summary(conn, prof, 2026)["qst_pot"] == pytest.approx(15.0)
    assert tax.summary(conn, prof, 2027)["qst_pot"] == 0.0       # kein Vortrag
    tax.set_state(conn, prof, 2026, allowance_used=1000.0)
    r = tax.realize(conn, prof, 2026, 100.0, True)
    assert r.tax == pytest.approx(round(100 * 0.26375 - 15 * 0.26375 / 0.25, 2))
    assert tax.summary(conn, prof, 2026)["qst_pot"] == pytest.approx(0.0)


# ---------------------------------------------------------------- 3. Renten- und Geldmarkt-ETFs: 0 % Teilfreistellung

@pytest.mark.parametrize("name", [
    "iShares Core Euro Govt Bond UCITS ETF", "Xtrackers II EUR Overnight Rate Swap UCITS ETF",
    "Amundi Euro Government Bond 1-3Y UCITS ETF", "iShares USD Treasury Bond 7-10yr UCITS ETF",
    "Vanguard Global Aggregate Bond UCITS ETF", "iShares EUR Corporate Bond UCITS ETF",
    "Lyxor Smart Overnight Return UCITS ETF", "Amundi EUR Overnight Return (€STR) UCITS ETF",
    "iShares EUR Floating Rate Bond ESG UCITS ETF", "Deka Deutsche Börse EUROGOV Germany Money Market UCITS ETF",
    "Xtrackers II Geldmarkt ETF", "iShares Pfandbriefe Anleihen ETF"])
def test_renten_und_geldmarkt_etf_sind_fonds_ohne_teilfreistellung(name):
    from find_stocks import rules
    assert rules.instrument_of("X.DE", name) == "fonds"
    assert tax.taxable_part(100.0, "fonds") == 100.0
    assert tax.FUND_EXEMPTION["fonds"] == 0.0


def test_aktien_etf_und_aktien_mit_rentenwort_bleiben():
    from find_stocks import rules
    assert rules.instrument_of("EUNL.DE", "iShares Core MSCI World UCITS ETF") == "etf"
    assert rules.instrument_of("TWE.AX", "Treasury Wine Estates Ltd") == "aktie"
    assert rules.instrument_of("OFC", "Corporate Office Properties Trust") == "aktie"
    assert rules.instrument_of("4GLD.DE", "WisdomTree Physical Gold ETC") == "etc"


def test_is_fund_instrument():
    from find_stocks import rules
    assert rules.is_fund("etf") and rules.is_fund("fonds")
    assert not rules.is_fund("aktie") and not rules.is_fund("etc") and not rules.is_fund("knockout")
    assert rules.is_fund_instrument("fonds") and not rules.is_fund_instrument("etc")
    # alte Form mit Ticker und Name gilt weiter
    assert rules.is_fund("EUNL.DE", "iShares Core MSCI World UCITS ETF")
    assert not rules.is_fund("SAP.DE", "SAP SE")


def test_fonds_steuer_allgemeiner_topf_ohne_teilfreistellung():
    st = _state(1000)
    r = dividends.net_dividend(st, 100.0, "IS0L.DE", "fonds", 1000)
    assert r["withholding"] == 0 and r["tax"] == 26.38 and "Teilfreistellung" not in r["note"]
    room = tax.tax_free_room(_state(900, pot=50.0), 1000)
    assert room["fonds"] == room["sonstige"] == 150.0
    view = tax.depot_view(_state(0), 1000, [{"ticker": "IS0L.DE", "name": "x", "instrument": "fonds", "pnl": 2000.0}])
    p = view["positions"][0]
    assert p["taxable"] == 2000.0 and p["is_stock"] is False and "Teilfreistellung" not in p["note"]


def test_kauf_erkennt_renten_etf_am_namen(conn):
    from find_stocks import portfolio
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    conn.execute("INSERT INTO securities (ticker, name) VALUES ('XEON.DE', 'Xtrackers II EUR Overnight Rate Swap UCITS ETF 1C')")
    conn.execute("INSERT INTO securities (ticker, name) VALUES ('EUNL.DE', 'iShares Core MSCI World UCITS ETF')")
    assert portfolio.buy(conn, "p", "XEON.DE", 10, 140.0)["instrument"] == "fonds"
    assert portfolio.buy(conn, "p", "EUNL.DE", 1, 100.0)["instrument"] == "etf"
    assert portfolio.buy(conn, "p", "SAP.DE", 1, 100.0)["instrument"] == "aktie"
    # Verkauf aus dem TR-Import findet die Fonds-Position
    assert portfolio.find_position(conn, "p", "XEON.DE", securities_only=True)["instrument"] == "fonds"


def test_migration_altbestand_fonds_und_etc(conn):
    from find_stocks import portfolio, rules
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    for tk, name, instr in (("XEON.DE", "Xtrackers II EUR Overnight Rate Swap UCITS ETF 1C", "etf"),
                            ("4GLD.DE", "Xetra-Gold", "aktie"), ("EUNL.DE", "iShares Core MSCI World UCITS ETF", "etf"),
                            ("SAP.DE", "SAP SE", "aktie"), ("IS0L.DE", "iShares Euro Govt Bond 1-3yr UCITS ETF", "aktie")):
        conn.execute("INSERT INTO securities (ticker, name) VALUES (?,?)", (tk, name))
        pid = conn.execute("INSERT INTO positions (profile, ticker, side, instrument, shares, entry_price, entry_fee, "
                           "entry_date, horizon) VALUES ('p',?,'long',?,1,100,1,'2026-01-02','kern')", (tk, instr)).lastrowid
        conn.execute("INSERT INTO trades (profile, position_id, ticker, side, instrument, action, shares, price, fee, date) "
                     "VALUES ('p',?,?,'long',?,'kauf',1,100,1,'2026-01-02')", (pid, tk, instr))
    log = rules.migrate_instruments(conn, force=True)   # db.connect hat den Lauf auf der leeren Datenbank schon gemerkt
    got = {r["ticker"]: r["instrument"] for r in conn.execute("SELECT ticker, instrument FROM positions")}
    assert got == {"XEON.DE": "fonds", "4GLD.DE": "etc", "EUNL.DE": "etf", "SAP.DE": "aktie", "IS0L.DE": "fonds"}
    trs = {r["ticker"]: r["instrument"] for r in conn.execute("SELECT ticker, instrument FROM trades")}
    assert trs == got
    assert sorted(x["ticker"] for x in log) == ["4GLD.DE", "IS0L.DE", "XEON.DE"]
    assert rules.migrate_instruments(conn) == []      # idempotent


# ---------------------------------------------------------------- 4. Kapitalmaßnahmen je Kunde (Postgres)

PG = __import__("os").environ.get("FIND_STOCKS_TEST_PG")


@pytest.mark.skipif(not PG, reason="nur mit Postgres")
def test_corp_actions_kundengetrennt(home):
    from find_stocks import corporate, db, mandanten, sql
    from tests.test_mandanten import _seed
    a = _seed(db.connect(), "kunde-a")
    b = _seed(db.connect(), "kunde-b")
    assert "corp_actions" in mandanten.user_tables(a)
    for conn in (a, b):
        pos = portfolio_open(conn)[0]
        assert corporate.apply_split(conn, pos, "2026-06-01", 2.0)
    for conn, me in ((a, "kunde-a"), (b, "kunde-b")):
        rows = conn.execute("SELECT user_id FROM corp_actions").fetchall()
        assert [r[0] for r in rows] == [me]
        assert len(corporate.splits(conn)) == 1
    # Schreiben für einen anderen Kunden wird abgewiesen
    with pytest.raises(Exception):
        a.execute("INSERT INTO corp_actions (user_id, position_id, kind, day, created) "
                  "VALUES ('kunde-b', 1, 'split', '2026-07-01', 'x')")
    assert sql.primary_key(a, "corp_actions")[0] == "user_id"


@pytest.mark.skipif(not PG, reason="nur mit Postgres")
def test_corp_actions_altbestand_bekommt_kunden_der_position(home):
    from find_stocks import db, mandanten
    conn = db.connect()
    conn.execute("ALTER TABLE corp_actions DISABLE ROW LEVEL SECURITY")
    conn.execute("DROP POLICY IF EXISTS eigene_zeilen ON corp_actions")
    conn.execute("ALTER TABLE corp_actions DROP COLUMN user_id CASCADE")
    conn.execute("ALTER TABLE corp_actions ADD PRIMARY KEY (position_id, kind, day)")
    for uid, pid in (("kunde-a", 101), ("kunde-b", 102)):
        conn.set_user(uid)
        conn.execute("INSERT INTO positions (id, profile, ticker, side, shares, entry_price, entry_fee, entry_date, horizon) "
                     "VALUES (?, 'Haupt', 'SAP.DE', 'long', 1, 100, 1, '2026-01-02', 'swing')", (pid,))
        conn.execute("INSERT INTO corp_actions (position_id, kind, day, value, created) VALUES (?, 'split', '2026-06-01', 2, 'x')",
                     (pid,))
    conn.execute("INSERT INTO corp_actions (position_id, kind, day, value, created) VALUES (999, 'split', '2026-06-01', 2, 'x')")
    conn.set_user("local")
    assert "corp_actions" in mandanten.apply(conn)
    conn.execute("ALTER TABLE corp_actions NO FORCE ROW LEVEL SECURITY")   # Besitzer sieht alles (Prüfung)
    got = {r[0]: r[1] for r in conn.execute("SELECT position_id, user_id FROM corp_actions")}
    conn.execute("ALTER TABLE corp_actions FORCE ROW LEVEL SECURITY")
    assert got == {101: "kunde-a", 102: "kunde-b", 999: "local"}
    forced = conn.execute("SELECT relforcerowsecurity FROM pg_class WHERE relname='positions'").fetchone()[0]
    assert forced    # Row-Level-Security der Positionen nach dem Nachrüsten wieder erzwungen


def portfolio_open(conn):
    from find_stocks import portfolio
    return portfolio.open_positions(conn, "Haupt")


# ---------------------------------------------------------------- 5. Einzahlungen ohne rowid

def test_cash_flows_ohne_rowid(conn):
    import inspect

    from find_stocks import portfolio, rendite
    assert "rowid" not in inspect.getsource(rendite.cash_flows)
    portfolio.create_profile(conn, "p", 1000, "tr", "bestpreis")
    for d, a in (("2026-03-01", 100.0), ("2026-03-01", 250.0), ("2026-01-15", 50.0)):
        conn.execute("INSERT INTO deposits (profile, date, amount, source) VALUES ('p',?,?,'x')", (d, a))
    assert [(r["date"], r["amount"]) for r in rendite.cash_flows(conn, "p")] == [
        ("2026-03-01", 250.0), ("2026-03-01", 100.0), ("2026-01-15", 50.0)]


# ---------------------------------------------------------------- 7. Shorts mit aktuellem Kurs bewerten

def _short_depot(conn):
    import pandas as pd

    from find_stocks import data, portfolio
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET created='2020-01-01'")
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=30)
    close = [100.0] * 29 + [80.0]
    df = pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": 1e6}, index=idx)
    data.store_prices(conn, "XYZ.DE", df)
    conn.execute("INSERT INTO securities (ticker, name, currency) VALUES ('XYZ.DE', 'XYZ AG', 'EUR')")
    portfolio.buy(conn, "p", "XYZ.DE", 10, 100.0, side="short", stop=110.0, fee=0.0,
                  on=idx[0].date().isoformat())
    return portfolio.get_profile(conn, "p")


def test_short_wert_mit_kurs():
    from find_stocks import rules
    assert rules.position_value_eur("short", 10, 100.0, 80.0) == 1200.0
    assert rules.position_value_eur("short", 10, 100.0, 250.0) == 0.0
    assert rules.position_value_eur("short", 10, 100.0, None) == 1000.0
    assert rules.position_value_eur("long", 10, 100.0, 80.0) == 800.0


def test_short_bewertung_wochenbericht_kernplan_rendite_vergleich(conn):
    import pandas as pd

    from find_stocks import rendite, vergleich, wochenbericht
    from find_stocks.web import kernplan
    prof = _short_depot(conn)
    cash = prof["cash"]
    assert wochenbericht._equity(conn, prof) == pytest.approx(cash + 1200.0)
    st = kernplan.current_state(conn, prof, {"value": 0.0})
    assert st["screener"] == pytest.approx(cash + 1200.0)
    df = rendite.daily(conn, prof)
    assert float(df["value"].iloc[-1]) == pytest.approx(cash + 1200.0)
    etf = pd.Series(1.0, index=pd.bdate_range("2019-12-01", pd.Timestamp.today().normalize()))
    r = vergleich.whole_depot_vs_etf(conn, "p", etf, pd.Timestamp.today().normalize())
    assert r["equity"] == pytest.approx(cash + 1200.0)
