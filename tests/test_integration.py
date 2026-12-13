import pandas as pd
import pytest

from find_stocks import backtest, cli, config, data, fees, news, portfolio, scanner, universe
from tests.conftest import make_prices


def seed_universe(conn, n=30):
    """Synthetischer Markt: einige starke, einige schwache Aktien plus Index und Wechselkurs."""
    for i in range(n):
        tk = f"T{i:02d}.DE"
        conn.execute("INSERT INTO securities VALUES (?,?,?,?,?,?,?)", (tk, f"Firma {i}", "de", "EUR", "Tech", "dax", "2026-01-01"))
        drift = (i - n / 2) / n * 0.004
        data.store_prices(conn, tk, make_prices(700, drift=drift, vol=0.012, seed=i))
    data.store_prices(conn, "^GDAXI", make_prices(700, drift=0.0008, vol=0.008, seed=99))
    data.store_prices(conn, "SPY", make_prices(700, drift=0.0008, vol=0.008, seed=98))
    conn.commit()


def test_profile_buy_sell_with_fees_and_tax(conn):
    portfolio.create_profile(conn, "Haupt", 1000, "tr", "bestpreis")
    pos = portfolio.buy(conn, "Haupt", "SAP.DE", 2, 100.0, stop=95, tp1=110)
    assert pos["entry_fee"] == 1.0
    assert portfolio.get_profile(conn, "Haupt")["cash"] == pytest.approx(1000 - 201)
    res = portfolio.sell(conn, "Haupt", "SAP.DE", 120.0)
    assert res["gross"] == pytest.approx(40)
    assert res["net_before_tax"] == pytest.approx(38)
    assert res["tax"] == 0  # innerhalb Freibetrag
    assert portfolio.get_profile(conn, "Haupt")["cash"] == pytest.approx(1000 - 201 + 239)
    assert not portfolio.open_positions(conn, "Haupt")


def test_partial_sell_and_cash_check(conn):
    portfolio.create_profile(conn, "Klein", 100, "scalable", "free")
    with pytest.raises(portfolio.ProfileError):
        portfolio.buy(conn, "Klein", "AAPL", 10, 50.0)
    portfolio.buy(conn, "Klein", "AAPL", 1, 50.0, currency="USD", fx=0.9)
    portfolio.sell(conn, "Klein", "AAPL", 60.0, fx=0.9, shares=0.5)
    pos = portfolio.find_position(conn, "Klein", "AAPL")
    assert pos["shares"] == 0.5 and pos["tp1_done"] == 1


@pytest.mark.parametrize("shares,price,fx,fee", [
    (-1, 100, 1, None), (0, 100, 1, None), (float("nan"), 100, 1, None),
    (1, -100, 1, None), (1, float("inf"), 1, None), (1, 100, 0, None),
    (1, 100, -1, None), (1, 100, 1, -200), (1, 100, 1, float("inf")),
])
def test_invalid_purchase_leaves_ledger_intact(conn, shares, price, fx, fee):
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    with pytest.raises(portfolio.ProfileError):
        portfolio.buy(conn, "P", "SAP.DE", shares, price, fx=fx, fee=fee)
    assert portfolio.get_profile(conn, "P")["cash"] == 1000
    assert portfolio.open_positions(conn, "P") == []
    assert conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 0


def test_purchase_rolls_back_if_journal_write_fails(conn, monkeypatch):
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")

    def fail(*args, **kwargs):
        raise RuntimeError("Schreibfehler")

    monkeypatch.setattr(portfolio.tradejournal, "save", fail)
    with pytest.raises(RuntimeError, match="Schreibfehler"):
        portfolio.buy(conn, "P", "SAP.DE", 1, 100)
    assert portfolio.get_profile(conn, "P")["cash"] == 1000
    assert portfolio.open_positions(conn, "P") == []
    assert conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 0


def test_profile_validation(conn):
    with pytest.raises(ValueError):
        portfolio.create_profile(conn, "x", 1000, "tr", "falsch")
    with pytest.raises(portfolio.ProfileError):
        portfolio.create_profile(conn, "x", 1000, "tr", "bestpreis", risk="50")
    portfolio.create_profile(conn, "x", 1000, "tr", "bestpreis")
    with pytest.raises(portfolio.ProfileError):
        portfolio.create_profile(conn, "x", 1000, "tr", "bestpreis")


def test_scan_end_to_end(conn):
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    cands, info = scanner.scan(conn, "P", markets=["de"], show_all=True)
    assert info["scanned"] == 30
    for c in cands:
        assert c.side == "long"  # Index im Aufwärtstrend -> keine Shorts
        assert c.stop < c.price
        assert c.costs_eur > 0
        assert c.horizon in config.settings()["horizons"]
    # Journal schreibt Signale
    assert conn.execute("SELECT COUNT(*) FROM signal_journal").fetchone()[0] == len(cands)


def test_scan_only_trade_republic_stocks(conn, home):
    """Mit TR-Liste scannt ein TR-Profil nur handelbare Aktien; ungeprüfte Ticker fallen auch raus."""
    import json
    seed_universe(conn)
    tick = {f"T{i:02d}.DE": {"isin": f"DE{i:010d}", "tradable": i < 10} for i in range(25)}  # T25..T29 fehlen
    (home / "tr_stocks.json").write_text(json.dumps({"generated": "2026-12-02", "tickers": tick}))
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    cands, info = scanner.scan(conn, "P", markets=["de"], show_all=True)
    assert info["scanned"] == 10 and info["dropped_broker"] == 20
    assert all(int(c.ticker[1:3]) < 10 for c in cands)
    portfolio.create_profile(conn, "S", 10_000, "scalable", "free")
    _, info_s = scanner.scan(conn, "S", markets=["de"], show_all=True)
    assert info_s["scanned"] == 30 and info_s["dropped_broker"] == 0


def test_scan_respects_risk_filter(conn):
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis", max_risk_class="niedrig")
    cands, _ = scanner.scan(conn, "P", markets=["de"])
    assert all(c.risk_class == "niedrig" for c in cands)


def test_backtest_and_stats(conn):
    seed_universe(conn, 12)
    dfs = {f"T{i:02d}.DE": data.load_prices(conn, f"T{i:02d}.DE") for i in range(12)}
    res = backtest.run(dfs, {k: "de" for k in dfs}, {"de": data.load_prices(conn, "^GDAXI")},
                       fees.model("tr", "bestpreis"), 1000.0)
    assert res
    table = backtest.stats(res)
    assert {"setup", "horizon", "avg_net_pct", "t_stat", "oos_avg_net_pct"} <= set(table.columns)
    assert all(r.net_pct < r.gross_pct for r in res)  # Kosten werden abgezogen
    backtest.save_stats(conn, table, "tr:bestpreis")
    assert backtest.load_stats(conn, "tr:bestpreis")


def test_check_positions(conn):
    seed_universe(conn, 10)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    df = data.load_prices(conn, "T09.DE")
    entry_date = df.index[-30].strftime("%Y-%m-%d")
    entry = float(df["Open"].iloc[-30])
    portfolio.buy(conn, "P", "T09.DE", 5, entry, horizon="swing", stop=entry * 0.9, tp1=entry * 1.2,
                  tp2=entry * 1.3, k=2.5, on=entry_date)
    checks = scanner.check(conn, "P")
    assert len(checks) == 1
    assert checks[0].actions


def test_news_classify_and_veto():
    assert news.classify("Company raises guidance for 2027")[1] == 1
    assert news.classify("SAP senkt Prognose nach schwachem Quartal")[1] == -1
    assert news.classify("Nothing special")[0] == "sonstiges"
    items = [{"direction": -1, "strength": 3, "event": "klage_ermittlung", "title": "Firm faces SEC investigation"}]
    veto, text = news.assess(items, "long")
    assert veto and "Gegen-News" in text
    assert news.assess(items, "short")[0] is False


def test_parse_yf_news_formats():
    new = {"id": "1", "content": {"title": "A beats estimates", "pubDate": "2026-12-01T10:00:00Z",
                                  "canonicalUrl": {"url": "http://x"}, "provider": {"displayName": "Reuters"}}}
    old = {"uuid": "2", "title": "B downgraded", "providerPublishTime": 1764583200, "link": "http://y", "publisher": "Y"}
    a = news._parse_yf_item(new)
    b = news._parse_yf_item(old)
    assert a["source"] == "Reuters" and a["url"] == "http://x"
    assert b["title"] == "B downgraded" and b["published"].startswith("2025")


def test_form4_purchase_parse():
    xml = """<ownershipDocument><reportingOwner><reportingOwnerId><rptOwnerName>Doe John</rptOwnerName></reportingOwnerId></reportingOwner>
    <nonDerivativeTable>
      <nonDerivativeTransaction><transactionDate><value>2026-11-20</value></transactionDate>
        <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
        <transactionAmounts><transactionShares><value>1000</value></transactionShares></transactionAmounts></nonDerivativeTransaction>
      <nonDerivativeTransaction><transactionDate><value>2026-11-21</value></transactionDate>
        <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
        <transactionAmounts><transactionShares><value>500</value></transactionShares></transactionAmounts></nonDerivativeTransaction>
    </nonDerivativeTable></ownershipDocument>"""
    assert news.parse_form4_purchases(xml) == [("Doe John", "2026-11-20", 1000.0)]


def test_universe_parse_tables():
    sp = pd.DataFrame({"Symbol": ["AAPL", "BRK.B"], "Security": ["Apple", "Berkshire"], "GICS Sector": ["IT", "Fin"]})
    rows = universe.parse_index_tables([pd.DataFrame({"x": [1]}), sp], "us")
    assert [r["ticker"] for r in rows] == ["AAPL", "BRK-B"]
    dax = pd.DataFrame({"Ticker": ["SAP", "ADS.DE"], "Company": ["SAP", "Adidas"]})
    assert [r["ticker"] for r in universe.parse_index_tables([dax], "de")] == ["SAP.DE", "ADS.DE"]


def test_cli_profile_and_scan(home, capsys):
    assert cli.main(["profil", "neu", "Test", "--kapital", "1000", "--broker", "scalable", "--tarif", "prime"]) == 0
    assert cli.main(["profil", "liste"]) == 0
    assert cli.main(["tarife"]) == 0
    assert cli.main(["profil", "neu", "Kaputt", "--kapital", "1000", "--tarif", "gibtsnicht"]) == 1
    assert cli.main(["scan", "--profil", "Test"]) == 0
    assert cli.main(["depot", "--profil", "Test"]) == 0
    out = capsys.readouterr().out
    assert "Profil 'Test' angelegt" in out
    assert "daten update" in out  # Hinweis bei leerer Datenbank


def test_mittel_exits_on_rank_band(home):
    import numpy as np
    from find_stocks.indicators import features
    df = make_prices(400, drift=0.001, vol=0.01, seed=11)
    f = features(df)
    rank = np.full(len(df), 0.95)
    i = 300
    rank[i + 1 + 21:] = 0.5  # fällt nach einem Monat aus dem Halteband
    days, _ret, reason, _ = backtest.simulate(df, f, i, "long", "mittel", rank=rank)
    assert reason in ("Halteband verlassen", "Stop")
    if reason == "Halteband verlassen":
        assert days == 22   # Signal mit dem Schluss von Tag 21, Verkauf zur Eröffnung von Tag 22


def test_db_migration_adds_column(home):
    import sqlite3
    from find_stocks import db
    path = home / "old.db"
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE backtest_stats (setup TEXT, side TEXT, horizon TEXT, broker TEXT, trades INTEGER, "
              "win_rate REAL, avg_net_pct REAL, median_net_pct REAL, t_stat REAL, avg_days REAL, oos_trades INTEGER, "
              "oos_avg_net_pct REAL, first_date TEXT, last_date TEXT, computed TEXT, PRIMARY KEY (setup, side, horizon, broker))")
    c.commit(); c.close()
    conn = db.connect(path)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(backtest_stats)")}
    assert "avg_gross_pct" in cols


def test_parse_index_tables_isin_fallback():
    tbl = pd.DataFrame({"Unternehmen": ["Hensoldt", "Sixt"], "ISIN": ["DE000HAG0005", "DE0007231326"],
                        "Branche": ["Rüstung", "Mobilität"]})
    res = universe.parse_index_tables([tbl], "de", resolve_isin=lambda isin, m: {"DE000HAG0005": "HAG.DE"}.get(isin))
    assert [r["ticker"] for r in res] == ["HAG.DE"] and res[0]["name"] == "Hensoldt"
    assert universe.parse_index_tables([tbl], "de") == []
