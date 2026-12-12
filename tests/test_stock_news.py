"""Steckbrief, Sparplan und News-Feed (ohne Netz)."""
from datetime import date, datetime, timedelta
import json

import numpy as np
import pandas as pd
import pytest

from find_stocks import data, portfolio
from find_stocks.web import newsfeed, server, stock


def test_wkn_from_isin():
    assert stock.wkn_from_isin("DE0007164600") == "716460"
    assert stock.wkn_from_isin("US0378331005") is None
    assert stock.wkn_from_isin(None) is None


def test_plan_dates_monthly_weekend_shift():
    ds = stock.plan_dates(date(2026, 1, 1), "monatlich", 2, date(2026, 6, 30))
    assert len(ds) == 6
    assert all(d.weekday() < 5 for d in ds)
    assert date(2026, 5, 4) in ds  # 2. Mai 2026 ist ein Samstag
    assert stock.plan_dates(date(2026, 1, 5), "zweiwoechentlich", 0, date(2026, 2, 28)) == [
        date(2026, 1, 5), date(2026, 1, 19), date(2026, 2, 2), date(2026, 2, 16)]
    assert len(stock.plan_dates(date(2026, 1, 1), "vierteljaehrlich", 15, date(2026, 12, 31))) == 4
    # Verschiebung über das Ende hinaus zählt nicht als ausgeführt
    assert stock.plan_dates(date(2026, 5, 2), "monatlich", 2, date(2026, 5, 3)) == []


GOOGLE = """<?xml version="1.0"?><rss><channel>
<item><title>SAP hebt Prognose an - Reuters</title><link>https://news.google.com/a</link>
<pubDate>Tue, 01 Dec 2026 08:00:00 GMT</pubDate><source url="https://reuters.com">Reuters</source></item>
<item><title>SAP hebt Prognose an - Handelsblatt</title><link>https://news.google.com/b</link>
<pubDate>Tue, 01 Dec 2026 09:00:00 GMT</pubDate><source url="https://handelsblatt.com">Handelsblatt</source></item>
</channel></rss>"""


def test_parse_rss_google_strips_source():
    items = newsfeed.parse_rss(GOOGLE, "google:SAP.DE")
    assert items[0]["title"] == "SAP hebt Prognose an" and items[0]["source"] == "Reuters"
    assert items[0]["published"].startswith("2026-12-01T08:00")
    assert newsfeed.parse_rss("kaputt", "x") == []


def test_news_payload_dedupes(home, monkeypatch):
    conn = server._conn()
    portfolio.create_profile(conn, "N", 1000, "tr", "bestpreis")
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency) VALUES ('SAP.DE','SAP SE','de','EUR')")
    monkeypatch.setattr(newsfeed, "_get", lambda url: GOOGLE if "google" in url else "<rss/>")
    r = newsfeed.news_payload(conn, "N", None, ticker="SAP.DE")
    assert len(r["items"]) == 1 and r["items"][0]["ticker"] == "SAP.DE"
    assert r["items"][0]["topic"] == "Prognose"


def test_plans_payload(home):
    conn = server._conn()
    portfolio.create_profile(conn, "S", 1000, "tr", "bestpreis")
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency) VALUES ('EUNL.DE','World','de','EUR')")
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=300)
    px = np.linspace(80, 100, 300)
    data.store_prices(conn, "EUNL.DE", pd.DataFrame({"Open": px, "High": px, "Low": px, "Close": px, "Volume": 1e5}, index=idx))
    start = (pd.Timestamp.today() - pd.DateOffset(months=6)).date().isoformat()
    stock.plan_add(conn, "S", {"ticker": "EUNL.DE", "amount": "50", "rhythm": "monatlich", "day": 2, "start": start})
    r = stock.plans_payload(conn, "S")
    p = r["plans"][0]
    assert 5 <= p["executions"] <= 7 and p["paid"] == 50 * p["executions"]
    assert p["value"] > p["paid"]  # steigende Kurse
    assert p["next"] and r["projection"]["p90"][-1] > r["projection"]["p10"][-1]
    stock.plan_remove(conn, "S", p["id"])
    assert stock.plans_payload(conn, "S")["plans"] == []


def test_heatmap_and_peers(home):
    from find_stocks import sectors
    from find_stocks.web import market
    conn = server._conn()
    sectors.ensure_table(conn)
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=300)
    for i, (tk, ind) in enumerate([("AAA", "Halbleiter"), ("BBB", "Halbleiter"), ("CCC", "Halbleiter"), ("DDD", "Banken")]):
        conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency, sector, indices) VALUES (?,?,?,?,?,?)",
                     (tk, tk, "us", "USD", "Technologie", "sp500"))
        conn.execute("INSERT OR REPLACE INTO fundamentals (ticker, updated, industry, country, market_cap) VALUES (?,?,?,?,?)",
                     (tk, date.today().isoformat(), ind, "United States", 1e9 * (i + 1)))
        px = np.linspace(100, 100 + 10 * (i - 1), 300)
        data.store_prices(conn, tk, pd.DataFrame({"Open": px, "High": px, "Low": px, "Close": px, "Volume": 1e5}, index=idx))
    market._CACHE["key"] = None
    h = market.heatmap_payload(conn, None, "1J", "branche")
    names = {g["name"]: g for g in h["groups"]}
    assert names["Halbleiter"]["n"] == 3 and names["Sonstige"]["n"] == 1
    assert h["groups"][0]["name"] == "Halbleiter"  # größter Marktwert zuerst
    assert names["Sonstige"]["ret"] > 0 and h["n"] == 4
    assert {g["name"] for g in market.heatmap_payload(conn, None, "1T", "land")["groups"]} == {"USA"}
    p = market.peers_payload(conn, "AAA")
    assert p["basis"] == "Branche" and [r["ticker"] for r in p["rows"]] == ["AAA", "CCC", "BBB"]


def test_heatmap_uses_each_tickers_latest_actual_close(home):
    from find_stocks.web import market
    conn = server._conn()
    dates = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=3)
    for ticker, closes in (("AAA", [100, 110, 121]), ("BBB", [50, 45])):
        conn.execute("INSERT INTO securities (ticker, name) VALUES (?, ?)", (ticker, ticker))
        idx = dates if len(closes) == 3 else dates[:-1]
        prices = pd.Series(closes, index=idx, dtype=float)
        data.store_prices(conn, ticker, pd.DataFrame({"Open": prices, "High": prices, "Low": prices,
                                                       "Close": prices, "Volume": 1000}, index=idx))
    market._CACHE.update(t=0, key=None, val=None)
    returns = market._returns(conn)
    assert returns.loc["AAA", "1T"] == pytest.approx(10.0)
    assert returns.loc["BBB", "1T"] == pytest.approx(-10.0)


def test_market_returns_cache_invalidates_when_latest_quote_is_replaced(home):
    from find_stocks.web import market
    conn = server._conn()
    conn.execute("INSERT INTO securities (ticker, name) VALUES ('AAA', 'AAA')")
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=2)
    market._CACHE.update(t=0, key=None, val=None)
    for closes in ([100, 110], [100, 120]):
        prices = pd.Series(closes, index=idx, dtype=float)
        data.store_prices(conn, "AAA", pd.DataFrame({"Open": prices, "High": prices, "Low": prices,
                                                       "Close": prices, "Volume": 1000}, index=idx))
        returns = market._returns(conn)
        if closes[-1] == 110:
            assert returns.loc["AAA", "1T"] == pytest.approx(10.0)
        else:
            assert returns.loc["AAA", "1T"] == pytest.approx(20.0)


def test_stale_prices_are_never_returned_as_current(home):
    from find_stocks.web import market
    conn = server._conn()
    conn.execute("INSERT INTO securities (ticker, name, indices) VALUES ('OLD', 'Old Corp', 'sp500')")
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize() - pd.Timedelta(days=14), periods=3)
    prices = pd.Series([100.0, 110.0, 121.0], index=idx)
    data.store_prices(conn, "OLD", pd.DataFrame({"Open": prices, "High": prices, "Low": prices,
                                                   "Close": prices, "Volume": 1000}, index=idx))
    market._CACHE.update(t=0, key=None, val=None)
    row = market._returns(conn).loc["OLD"]
    assert pd.isna(row["price"]) and pd.isna(row["1T"])
    assert bool(row["price_stale"]) and row["price_date"] == idx[-1].strftime("%Y-%m-%d")


def test_stale_yahoo_profile_cache_hides_time_sensitive_values(home, monkeypatch):
    conn = server._conn()
    conn.execute("INSERT INTO securities (ticker, name) VALUES ('OLD', 'Old Corp')")
    stock.ensure_schema(conn)
    fetched = (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds")
    conn.execute("INSERT INTO json_cache (key, fetched, body) VALUES (?,?,?)",
                 ("profile:OLD", fetched, json.dumps({"longName": "Old Corp", "marketCap": 123456,
                                                      "trailingPE": 42, "forwardPE": 20, "beta": 1.1})))
    monkeypatch.setattr(stock, "_yf_profile", lambda _ticker: (_ for _ in ()).throw(OSError("offline")))
    payload = stock.profile_payload(conn, "OLD")
    assert payload["profile_stale"] is True and payload["price_stale"] is True
    assert payload["marketCap"] is None and payload["trailingPE"] is None and payload["close"] is None


def test_parse_rss_with_byte_order_mark():
    # Federal Reserve liefert UTF-8 mit BOM ohne charset-Angabe -> früher 0 Meldungen
    xml = "﻿<?xml version=\"1.0\" encoding=\"utf-8\" ?><rss version=\"2.0\"><channel><item><title>Fed press release</title><link>https://example.org/a</link><pubDate>Tue, 25 Nov 2026 14:00:00 GMT</pubDate></item></channel></rss>"
    assert [i["title"] for i in newsfeed.parse_rss(xml, "feed:fed")] == ["Fed press release"]
    mangled = xml.encode("utf-8").decode("latin-1")  # so sah r.text ohne charset aus
    assert len(newsfeed.parse_rss(mangled, "feed:fed")) == 1


def test_isin_lookup_file(home):
    import json
    from find_stocks import config
    (config.home_dir() / "isin.json").write_text(json.dumps({"tickers": {"SAP.DE": {"status": "yes", "isin": "DE0007164600"}}}))
    assert stock.isin_lookup("SAP.DE") == "DE0007164600" and stock.isin_lookup("X") is None
    assert stock.wkn_from_isin(stock.isin_lookup("SAP.DE")) == "716460"


def test_heatmap_share_classes_once(home):
    from find_stocks.web import market
    assert market._base_name("Alphabet Inc. (Class A)") == market._base_name("Alphabet Inc. (Class C)")


def test_screener_payload(home):
    from find_stocks import sectors
    from find_stocks.web import market
    conn = server._conn()
    sectors.ensure_table(conn)
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=300)
    data.store_prices(conn, data.FX_TICKER, pd.DataFrame({"Open": 1.1, "High": 1.1, "Low": 1.1, "Close": 1.1, "Volume": 0}, index=idx))
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency, sector, indices) VALUES ('ZZZ','Z','us','USD','Technologie','sp500')")
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency, sector, indices) VALUES ('MISS','Missing','us','USD','Technologie','sp500')")
    px = np.linspace(50, 110, 300)
    data.store_prices(conn, "ZZZ", pd.DataFrame({"Open": px, "High": px, "Low": px, "Close": px, "Volume": 1e5}, index=idx))
    sectors.store(conn, "ZZZ", sectors.parse_info({"sector": "Technology", "marketCap": 2e9, "revenueGrowth": 0.25,
                                                   "dividendRate": 1.1, "currentPrice": 110, "quoteType": "EQUITY"}))
    market._CACHE["key"] = None
    d = market.screener_payload(conn, None, {"cands": [{"ticker": "ZZZ", "side": "long"}]})
    r = next(x for x in d["rows"] if x["ticker"] == "ZZZ")
    missing = next(x for x in d["rows"] if x["ticker"] == "MISS")
    assert abs(r["price_eur"] - 100) < 1e-6 and r["revenue_growth"] == 0.25 and abs(r["dividend_yield"] - 0.01) < 1e-9
    assert r["signal"] == "long" and abs(r["near_high"] - 100) < 1e-6 and d["fund_v2"] >= 1
    assert abs(r["cap_eur"] - 2e9 / 1.1) < 1
    assert d["universe_n"] == 2 and d["missing_price_count"] == 1
    assert missing["price"] is None and missing["r1d"] is None
    hm = market.heatmap_payload(conn, None, "1T", "sektor")
    assert hm["n"] == 2 and hm["with_data"] == 1 and hm["without_data"] == 1
    assert {x["ticker"] for x in hm["groups"][0]["items"]} == {"ZZZ", "MISS"}


def test_screener_includes_every_active_share_class(home):
    from find_stocks import sectors
    from find_stocks.web import market
    conn = server._conn()
    sectors.ensure_table(conn)
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=300)
    data.store_prices(conn, data.FX_TICKER, pd.DataFrame({"Open": 1.1, "High": 1.1, "Low": 1.1, "Close": 1.1, "Volume": 0}, index=idx))
    for tk, nm, cap in (("GGA", "Alphabet Inc. (Class A)", 2e12), ("GGC", "Alphabet Inc. (Class C)", 1.9e12)):
        conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency, sector, indices) VALUES (?,?,'us','USD','Technologie','sp500')", (tk, nm))
        px = np.linspace(50, 110, 300)
        data.store_prices(conn, tk, pd.DataFrame({"Open": px, "High": px, "Low": px, "Close": px, "Volume": 1e5}, index=idx))
        sectors.store(conn, tk, sectors.parse_info({"sector": "Technology", "marketCap": cap, "quoteType": "EQUITY"}))
    market._CACHE["key"] = None
    tks = {r["ticker"] for r in market.screener_payload(conn, None, None)["rows"]}
    assert {"GGA", "GGC"} <= tks
    market._CACHE["key"] = None
    tks = {r["ticker"] for r in market.screener_payload(conn, None, {"cands": [{"ticker": "GGC", "side": "long"}]})["rows"]}
    assert {"GGA", "GGC"} <= tks


def test_claude_news_output_must_match_every_headline_and_canonical_score(monkeypatch):
    import json
    import requests
    from find_stocks import news

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    class Response:
        def __init__(self, labels): self.labels = labels
        def raise_for_status(self): pass
        def json(self): return {"content": [{"text": json.dumps(self.labels)}]}

    monkeypatch.setattr(requests, "post", lambda *a, **k: Response([
        {"event": "prognose_hoch", "direction": 1, "strength": 3},
        {"event": "sonstiges", "direction": 0, "strength": 0},
    ]))
    assert news.classify_llm(["raises guidance", "not clear"], model="fake") == [
        ("prognose_hoch", 1, 3), ("sonstiges", 0, 0)]
    monkeypatch.setattr(requests, "post", lambda *a, **k: Response([
        {"event": "prognose_hoch", "direction": 1, "strength": 3},
    ]))
    assert news.classify_llm(["one", "two"], model="fake") is None
    monkeypatch.setattr(requests, "post", lambda *a, **k: Response([
        {"event": "prognose_hoch", "direction": -1, "strength": 1},
    ]))
    assert news.classify_llm(["one"], model="fake") is None


def test_parse_nasdaq_api():
    from find_stocks import universe
    js = {"data": {"data": {"rows": [{"symbol": "AAPL", "companyName": "Apple Inc. Common Stock"},
                                     {"symbol": "BRK.B", "companyName": "X"}, {"symbol": "", "companyName": "leer"}]}}}
    rows = universe.parse_nasdaq_api(js)
    assert rows[0] == {"ticker": "AAPL", "name": "Apple Inc.", "sector": ""} and rows[1]["ticker"] == "BRK-B" and len(rows) == 2


def test_plan_dates_skip_market_holidays():
    from find_stocks.web import stock as st
    # 2027: Karfreitag 26.3., Ostermontag 29.3.; 1.1.2027 ist ein Freitag
    assert st.plan_dates(date(2026, 12, 1), "monatlich", 1, date(2027, 1, 31)) == [date(2026, 12, 1), date(2027, 1, 4)]
    assert st.plan_dates(date(2027, 3, 1), "monatlich", 26, date(2027, 3, 31)) == [date(2027, 3, 30)]
    assert st.plan_dates(date(2026, 12, 1), "monatlich", 24, date(2026, 12, 31)) == [date(2026, 12, 28)]


def test_search_payload(home):
    from find_stocks import sectors
    from find_stocks.web import market
    conn = server._conn()
    sectors.ensure_table(conn)
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=300)
    data.store_prices(conn, data.FX_TICKER, pd.DataFrame({"Open": 1.1, "High": 1.1, "Low": 1.1, "Close": 1.1, "Volume": 0}, index=idx))
    for tk, mk, cur, last, vol, cap in (("UPP", "us", "USD", 110, 1e6, 3e9), ("DWN", "us", "USD", 80, 1e4, 1e9),
                                        ("FLT.DE", "de", "EUR", 100, 1e5, 2e9)):
        conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency, sector, indices) VALUES (?,?,?,?,'Technologie','sp500')",
                     (tk, f"{tk} Inc.", mk, cur))
        px = np.full(300, 100.0)
        px[-1] = last
        data.store_prices(conn, tk, pd.DataFrame({"Open": px, "High": px, "Low": px, "Close": px, "Volume": vol}, index=idx))
        sectors.store(conn, tk, sectors.parse_info({"sector": "Technology", "marketCap": cap, "quoteType": "EQUITY"}))
    market._CACHE["key"] = None
    d = market.search_payload(conn, None, {"cands": [{"ticker": "UPP", "side": "long"}]})
    assert d["universe_n"] == len(d["rows"]) == 3 and d["price_count"] == 3 and d["missing_price_count"] == 0
    assert d["movers"][:2] == ["DWN", "UPP"]          # größte Bewegung zuerst, egal welche Richtung
    assert d["gainers"][0] == "UPP" and d["losers"][0] == "DWN"
    assert d["popular"][0] == "UPP"                    # höchster Börsenumsatz
    assert d["largest_us"] == ["UPP", "DWN"] and d["largest_de"] == ["FLT.DE"]
    r = next(x for x in d["rows"] if x["ticker"] == "UPP")
    assert abs(r["r1d"] - 10) < 1e-9 and r["signal"] == "long" and r["turnover_eur"] > 0
    assert d["etfs"] and all("ticker" in e and "r1d" in e for e in d["etfs"])


def test_screener_risk_class(home):
    from find_stocks import sectors
    from find_stocks.web import market
    from tests.conftest import make_prices
    conn = server._conn()
    sectors.ensure_table(conn)
    data.store_prices(conn, data.FX_TICKER, make_prices(300, vol=0.0, start=1.1))
    for tk, vol in (("CALM", 0.004), ("WILD", 0.06)):
        conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency, sector, indices) VALUES (?,?,'de','EUR','Technologie','dax')", (tk, tk))
        data.store_prices(conn, tk, make_prices(300, vol=vol, seed=3, volume=5e6))
    market._CACHE["key"] = market._RCACHE["key"] = None
    rows = {r["ticker"]: r for r in market.screener_payload(conn, None, None)["rows"]}
    assert rows["CALM"]["risk"] == "niedrig" and rows["CALM"]["risk_idx"] == 0
    assert rows["WILD"]["risk"] == "sehr hoch" and rows["WILD"]["atr_pct"] > 5
    s = {r["ticker"]: r for r in market.search_payload(conn, None, None)["rows"]}
    assert s["WILD"]["risk"] == "sehr hoch"


def test_profile_prefers_checked_isin_over_yahoo(conn, home, monkeypatch):
    """Yahoo liefert bei Euro-Börsen teils fremde ISINs (LVMH -> kanadische): die geprüfte Liste gewinnt."""
    import json
    from find_stocks import config
    (config.home_dir() / "isin.json").write_text(json.dumps({"tickers": {"MC.PA": {"isin": "FR0000121014"}}}))
    monkeypatch.setattr(stock, "_yf_profile", lambda t: {"longName": "LVMH", "currency": "EUR", "isin": "CA50244Q1037"})
    assert stock.profile_payload(conn, "MC.PA")["isin"] == "FR0000121014"
    monkeypatch.setattr(stock, "_yf_profile", lambda t: {"longName": "Other", "currency": "USD", "isin": "US0378331005"})
    assert stock.profile_payload(conn, "AAPL")["isin"] == "US0378331005"   # nicht in der Liste -> Yahoo


def test_kernplan_payload(home):
    """ETF-Kern (Sparplan) und Screener-Teil (Profil): Ist-Stand, Entwicklung bis heute, Plan und Hinweise."""
    from find_stocks.web import kernplan

    from .conftest import make_prices
    conn = server._conn()
    portfolio.create_profile(conn, "S", 1000, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET created=? WHERE name='S'",
                  ((pd.Timestamp.today() - pd.DateOffset(months=8)).isoformat(),))
    for tk in ("EUNL.DE", "VWCE.DE", "SAP.DE"):
        conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency) VALUES (?,?,'de','EUR')", (tk, tk))
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=300)
    px = np.linspace(80, 100, 300)
    for tk in ("EUNL.DE", "VWCE.DE"):
        data.store_prices(conn, tk, pd.DataFrame({"Open": px, "High": px, "Low": px, "Close": px, "Volume": 1e5}, index=idx))
    data.store_prices(conn, "SAP.DE", make_prices(300, drift=0.001))
    start = (pd.Timestamp.today() - pd.DateOffset(months=6)).date().isoformat()
    stock.plan_add(conn, "S", {"ticker": "EUNL.DE", "amount": "200", "rhythm": "monatlich", "day": 2, "start": start})
    portfolio.buy(conn, "S", "SAP.DE", 2, 100, on=(pd.Timestamp.today() - pd.DateOffset(months=4)).date().isoformat(), stop=90)
    r = kernplan.payload(conn, "S")
    n, h = r["now"], r["history"]
    assert n["core"] > 0 and n["screener"] > 0 and abs(n["total"] - n["core"] - n["screener"]) < 1e-6
    # nachgerechnete Entwicklung endet beim heutigen Stand
    assert abs(h["core"][-1] - n["core"]) < 1 and abs(h["screener"][-1] - n["screener"]) < 1
    assert h["paid"][-1] > 1000 and h["all_etf"][-1] > 0
    assert r["monthly"]["total"] == 200 and r["monthly"]["screener"] == 0
    assert any("über deiner Grenze" in x["text"] for x in r["hints"])   # Screener ~45 % > 10 %
    p = r["projection"]
    assert p["screener_p50"][-1] <= p["total_p50"][-1] * 0.2   # Grenze schichtet in den Kern um
    assert p["total_p90"][-1] > p["total_p50"][-1] > p["total_p10"][-1]
    kernplan.save_settings(conn, "S", {"monthly_total": "300", "screener_monthly": "50", "max_pct": "15", "mu_core": "7"})
    r2 = kernplan.payload(conn, "S")
    assert r2["monthly"]["core"] == 250 and r2["assumptions"]["mu_core"] == 7
    assert any("geplant sind 250" in x["text"] for x in r2["hints"])
    with pytest.raises(portfolio.ProfileError):
        kernplan.save_settings(conn, "S", {"monthly_total": "10", "screener_monthly": "50"})


def test_ampel_lights_trend_and_rsi():
    import numpy as np
    import pandas as pd
    from find_stocks import indicators
    from find_stocks.web import ampel
    idx = pd.bdate_range("2024-01-01", periods=320)
    up = pd.Series(np.linspace(50, 150, 320), index=idx)
    df = pd.DataFrame({"Open": up, "High": up * 1.01, "Low": up * 0.99, "Close": up, "Volume": 1e6})
    f = indicators.features(df)
    ls = {x["key"]: x for x in ampel.lights(f, f)}
    assert ls["trend"]["color"] == "green" and ls["momentum"]["color"] == "green"
    assert ls["high"]["color"] == "green" and ls["market"]["color"] == "green"
    assert ls["relative"]["color"] == "orange"          # gleich stark wie der "Index"
    assert ls["rsi"]["color"] == "red"                    # nur steigende Kurse -> RSI 100
    down = df.iloc[::-1].set_axis(idx)
    ld = {x["key"]: x for x in ampel.lights(indicators.features(down), None)}
    assert ld["trend"]["color"] == "red" and ld["momentum"]["color"] == "red" and "market" not in ld
