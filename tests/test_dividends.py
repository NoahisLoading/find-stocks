from datetime import date, timedelta
import pytest

import pandas as pd

from find_stocks import data, db, dividends, portfolio, tax


def _state(used=0.0, pot=0.0):
    return {"allowance_used": used, "allowance_stock": 0.0, "stock_loss_pot": 0.0, "general_loss_pot": pot,
            "tax_paid": 0.0, "taxed_stock_base": 0.0, "taxed_other_base": 0.0}


def test_net_dividend_withholding_and_credit(home):
    # US: 15 % Quellensteuer voll angerechnet, Freibetrag schon aufgebraucht
    r = dividends.net_dividend(_state(1000), 100.0, "KO", "aktie", 1000)
    assert r["withholding"] == 15.0 and r["tax"] == 10.55 and r["net"] == 74.45 and r["reclaimable"] == 0
    # Schweiz: 35 % einbehalten, nur 15 % angerechnet, 20 % nur per Antrag zurück
    r = dividends.net_dividend(_state(1000), 100.0, "NESN.SW", "aktie", 1000)
    assert r["withholding"] == 35.0 and r["tax"] == 10.55 and r["reclaimable"] == 20.0
    # Deutschland: keine Quellensteuer, volle Abgeltungssteuer
    r = dividends.net_dividend(_state(1000), 100.0, "ALV.DE", "aktie", 1000)
    assert r["withholding"] == 0 and r["tax"] == 26.38 and r["net"] == 73.62
    # ETF: 30 % Teilfreistellung, keine Quellensteuer beim Anleger
    r = dividends.net_dividend(_state(1000), 100.0, "VGWD.DE", "etf", 1000)
    assert r["tax"] == round(70 * 0.26375, 2) and "Teilfreistellung" in r["note"]
    # Freibetrag deckt alles: nur US-Quellensteuer bleibt
    st = _state(0)
    r = dividends.net_dividend(st, 100.0, "KO", "aktie", 1000)
    assert r["tax"] == 0 and r["net"] == 85.0 and st["allowance_used"] == 100
    # allgemeiner Verlusttopf wird vor dem Freibetrag verrechnet
    st = _state(0, pot=40)
    dividends.net_dividend(st, 100.0, "ALV.DE", "aktie", 1000)
    assert st["general_loss_pot"] == 0 and st["allowance_used"] == 60


def test_upcoming_announced_and_projected():
    today = date(2026, 12, 5)
    hist = [("2025-11-28", 0.51), ("2026-03-13", 0.51), ("2026-06-13", 0.51), ("2026-09-12", 0.51)]
    info = {"hist": hist, "ex_date": "2026-12-12", "pay_date": "2026-12-28"}
    ev = dividends.upcoming(info, "KO", today, today + timedelta(days=365))
    assert ev[0] == {"ex_date": "2026-12-12", "pay_date": "2026-12-28", "per_share": 0.51, "confirmed": True,
                     "amount_known": False}
    assert len(ev) == 4 and all(not e["confirmed"] for e in ev[1:])
    # Zahltag-Abstand aus dem angekündigten Termin übernommen
    assert all((date.fromisoformat(e["pay_date"]) - date.fromisoformat(e["ex_date"])).days == 16 for e in ev)
    # Ausgesetzt: letzte Zahlung über ein Jahr her bei Quartalsrhythmus -> nichts fortschreiben
    old = {"hist": hist[:2], "ex_date": None, "pay_date": None}
    assert dividends.upcoming(old, "KO", today, today + timedelta(days=365)) == []
    # Deutsche Aktie: jährlich, Zahltag 3 Tage nach Ex-Tag
    de = {"hist": [("2025-05-08", 11.4), ("2026-05-08", 15.0)], "ex_date": None, "pay_date": None}
    ev = dividends.upcoming(de, "ALV.DE", today, today + timedelta(days=365))
    assert len(ev) == 1 and ev[0]["ex_date"] == "2027-05-08" and ev[0]["pay_date"] == "2027-05-11"
    assert ev[0]["per_share"] == 15.0
    # Ex-Tag vorbei, Geld noch unterwegs
    ev = dividends.upcoming({"hist": hist, "ex_date": "2026-11-28", "pay_date": "2026-12-15"}, "KO", today,
                            today + timedelta(days=30))
    assert ev[0]["ex_date"] == "2026-11-28" and ev[0]["amount_known"] is False


def test_payload_and_calendar(home):
    from find_stocks.web import extras
    conn = db.connect()
    portfolio.create_profile(conn, "D", 10000, "tr", "bestpreis")
    idx = pd.bdate_range(end=pd.Timestamp.today(), periods=10)
    data.store_prices(conn, data.FX_TICKER, pd.DataFrame({"Open": 1.25, "High": 1.25, "Low": 1.25, "Close": 1.25,
                                                          "Volume": 0}, index=idx))
    for tk, cur in (("KO", "USD"), ("ALV.DE", "EUR"), ("NEU", "USD")):
        conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency) VALUES (?,?,?,?)",
                     (tk, tk + " AG", "us" if cur == "USD" else "de", cur))
    today = date.today()
    portfolio.buy(conn, "D", "KO", 100, 60, horizon="mittel", stop=50, currency="USD", fx=0.8,
                  on=(today - timedelta(days=60)).isoformat())
    portfolio.buy(conn, "D", "ALV.DE", 10, 300, horizon="mittel", stop=250, currency="EUR",
                  on=(today - timedelta(days=60)).isoformat())
    # gestern gekauft: verpasst den Ex-Tag von gestern
    portfolio.buy(conn, "D", "NEU", 10, 10, horizon="mittel", stop=8, currency="USD", fx=0.8,
                  on=today.isoformat())
    ex = today + timedelta(days=10)
    dividends.store(conn, "KO", {"hist": [((ex - timedelta(days=91 * k)).isoformat(), 0.5) for k in (4, 3, 2, 1)],
                                 "ex_date": ex.isoformat(), "pay_date": (ex + timedelta(days=14)).isoformat()})
    dividends.store(conn, "NEU", {"hist": [((today - timedelta(days=91 * k)).isoformat(), 1.0) for k in (2, 1)],
                                  "ex_date": (today - timedelta(days=1)).isoformat(),
                                  "pay_date": (today + timedelta(days=5)).isoformat()})
    tax.set_state(conn, portfolio.get_profile(conn, "D"), today.year, allowance_used=990)
    p = dividends.payload(conn, "D")
    assert p["missing"] == ["ALV.DE"] and any("ALV.DE" in h for h in p["hints"])
    first = p["items"][0]
    assert first["ticker"] == "KO" and first["ex_date"] == ex.isoformat() and first["status"] == "angekündigt"
    # 100 × 0,50 $ × 0,8 = 40 € brutto, 6 € Quellensteuer; Netto hängt am Freibetrag (10 € übrig, falls Zahltag im Jahr)
    assert first["gross"] == 40.0 and first["withholding"] == 6.0
    assert first["net"] == round(40 - 6 - first["tax"], 2) and first["tax"] >= 0
    assert all(r["ex_date"] > today.isoformat() for r in p["items"] if r["ticker"] == "NEU")
    assert len([r for r in p["items"] if r["ticker"] == "KO"]) == 4
    assert p["total"]["count"] == len(p["items"]) and abs(p["total"]["net"] - sum(r["net"] for r in p["items"])) < 0.02
    cal = extras.calendar_payload(conn, "D", None)
    d = [c for c in cal if c["kind"] == "Dividende"]
    assert len(d) == 1 and d[0]["date"] == ex.isoformat() and d[0]["net"] == first["net"] and d[0]["group"] == "depot"


def test_refresh_uses_cache(home):
    conn = db.connect()
    calls = []
    fetch = lambda t: calls.append(t) or {"hist": [("2026-01-01", 1.0)], "ex_date": None, "pay_date": None}  # noqa: E731
    assert dividends.refresh(conn, ["A", "B", "A"], fetch=fetch) == 2
    assert dividends.refresh(conn, ["A"], fetch=fetch) == 0 and calls == ["A", "B"]
    assert dividends.refresh(conn, ["A"], max_age_days=0, fetch=fetch) == 1


def test_received_per_year_and_source(conn):
    portfolio.create_profile(conn, "R", 1000, "tr", "bestpreis")
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency) VALUES ('KO','Coca-Cola','us','USD')")
    ins = ("INSERT INTO trades (profile, ticker, side, instrument, action, shares, price, fee, date, gross_pnl, tax, "
           "net_pnl, reason) VALUES ('R',?, 'long','aktie','dividende',10,0.5,0,?,?,?,?,?)")
    conn.execute(ins, ("KO", "2025-04-01", 5.0, 0.75, 4.25, "Dividende (TR-Abrechnung)"))
    conn.execute(ins, ("KO", "2026-04-01", 6.0, 0.9, 5.1, "Dividende (TR-Abrechnung)"))
    conn.execute(ins, ("KO", "2026-07-01", 6.0, 0.9, 5.1, "Dividende"))
    # Kauf zählt nicht als Dividende
    conn.execute("INSERT INTO trades (profile, ticker, side, instrument, action, shares, price, fee, date) "
                 "VALUES ('R','KO','long','aktie','kauf',10,60,1,'2025-01-02')")
    r = dividends.received(conn, "R", today=date(2026, 10, 15))
    assert r["count"] == 3 and [y["year"] for y in r["years"]] == [2026, 2025]
    y26, y25 = r["years"]
    assert y26["net"] == 10.2 and y26["estimated"] == 1 and y26["months"] == 10 and y26["per_month"] == 1.02
    assert y25["net"] == 4.25 and y25["per_month"] == round(4.25 / 12, 2) and y25["estimated"] == 0
    assert r["items"][0]["date"] == "2026-07-01" and r["items"][0]["source"] == "App"
    assert r["items"][0]["name"] == "Coca-Cola" and r["items"][1]["source"] == "Abrechnung"


def _plan_setup(conn, today):
    from find_stocks.web import stock
    stock.ensure_schema(conn)
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    idx = pd.bdate_range(end=pd.Timestamp(today), periods=400)
    df = pd.DataFrame({"Open": 50.0, "High": 50.0, "Low": 50.0, "Close": 50.0, "Volume": 1e6}, index=idx)
    data.store_prices(conn, "VGWD.DE", df)
    conn.execute("INSERT OR REPLACE INTO securities (ticker,name,market,currency) VALUES ('VGWD.DE','High Div','de','EUR')")
    conn.execute("INSERT INTO savings_plans (profile,name,ticker,amount,rhythm,day,start,active,created) "
                 "VALUES ('P','High Div','VGWD.DE',100,'monatlich',1,?,1,?)",
                 ((today - timedelta(days=95)).isoformat(), today.isoformat()))
    # quartalsweise 0,40 € je Anteil
    hist = [((today - timedelta(days=d)).isoformat(), 0.4) for d in (300, 209, 118, 27)]
    dividends.store(conn, "VGWD.DE", {"hist": hist, "ex_date": None, "pay_date": None})
    conn.commit()


def test_plan_shares_up_to_ex_date_months_and_yield_on_cost(conn):
    today = date(2026, 12, 7)
    _plan_setup(conn, today)
    d = dividends.payload(conn, "P", 365, today)
    plan = [r for r in d["items"] if r["source"] == "sparplan"]
    assert plan, d
    first = plan[0]
    # bis zum nächsten Ex-Tag (in rund 64 Tagen) kommen zu den 3 gezahlten Raten noch 2 dazu, je 2 Anteile
    assert first["shares"] > 6 and first["future_shares"] > 0
    assert first["shares"] == sum(sh for d_, sh, _, _ in dividends.plan_executions(conn, "P", date.fromisoformat(first["ex_date"]), today)["VGWD.DE"]
                                  if d_.isoformat() < first["ex_date"])
    assert len(d["months"]) == 12 and d["months"][0]["month"] == "2026-12"
    assert round(sum(m["net"] for m in d["months"]), 2) == d["total"]["net"]
    # Einstand: 3 ausgeführte Raten à 100 € (Okt., Nov., Dez.); Rendite auf Einstand nur aus heute gehaltenen 6 Anteilen
    assert d["per_ticker"][0]["cost"] == 300
    assert d["yield_on_cost"] == pytest.approx(6 * 0.4 * 4 / 300 * 100, rel=0.01)
    assert not [r for r in dividends.payload(conn, "P", 365, today, plans=False)["items"] if r["source"] == "sparplan"]
    assert "VGWD.DE" in dividends.held_tickers(conn, "P")


def test_ical_feed_and_token(conn):
    today = date(2026, 12, 7)
    _plan_setup(conn, today)
    token = dividends.ical_token(conn, "P")
    assert dividends.ical_token(conn, "P") == token and dividends.profile_for_token(conn, token) == "P"
    assert dividends.profile_for_token(conn, "x" * 32) is None
    ics = dividends.ical(conn, "P", today)
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert ics.count("BEGIN:VEVENT") == ics.count("END:VEVENT") > 0
    assert "SUMMARY:Ex-Tag VGWD.DE" in ics and "DTSTART;VALUE=DATE:" in ics
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    new = dividends.ical_token(conn, "P", renew=True)
    assert new != token and dividends.profile_for_token(conn, token) is None
