from datetime import date

import pandas as pd
import pytest

from find_stocks import corporate, data, markets, portfolio, vergleich
from find_stocks.web import kernplan
from tests.conftest import make_prices


def _hold(conn, ticker, shares, price, **kwargs):
    portfolio.buy(conn, "P", ticker, shares, price, **kwargs)
    data.store_prices(conn, ticker, make_prices(3, vol=0, start=price))


def test_deposit_keeps_allocation_including_fees_and_aggregates_lots(conn):
    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    _hold(conn, "CORE.DE", 400, 1, instrument="etf")
    _hold(conn, "CORE.DE", 400, 1, instrument="etf")
    _hold(conn, "SAT.DE", 200, 1)
    plan = kernplan.deposit_preview(conn, "P", {"amount": 500, "targets": {"CORE.DE": 80, "SAT.DE": 20}})
    assert [r["value"] for r in plan["rows"]] == [800, 200]
    assert [r["buy_shares"] for r in plan["rows"]] == [399, 99]
    assert (plan["invested"], plan["fees"], plan["remaining"]) == (498, 2, 0)
    assert portfolio.get_profile(conn, "P")["cash"] == 997
    assert len(portfolio.open_positions(conn, "P")) == 3


def test_overweight_position_receives_nothing_and_unused_money_stays_available(conn):
    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    _hold(conn, "CORE.DE", 9, 100, instrument="etf")
    _hold(conn, "SAT.DE", 1, 100)
    plan = kernplan.deposit_preview(conn, "P", {"amount": 150, "targets": {"CORE.DE": 50, "SAT.DE": 50}})
    assert [r["buy_shares"] for r in plan["rows"]] == [0, 1]
    assert plan["remaining"] == 49
    assert plan["rows"][1]["after_pct"] == pytest.approx(200 / 1100 * 100)


def test_deposit_uses_tariff_threshold_and_requires_a_complete_target_allocation(conn):
    portfolio.create_profile(conn, "P", 2000, "scalable", "prime")
    _hold(conn, "CORE.DE", 1, 50)
    plan = kernplan.deposit_preview(conn, "P", {"amount": 250, "targets": {"CORE.DE": 100}})
    assert (plan["rows"][0]["buy_shares"], plan["fees"], plan["remaining"]) == (5, 0, 0)
    with pytest.raises(portfolio.ProfileError, match="100 %"):
        kernplan.deposit_preview(conn, "P", {"amount": 250, "targets": {"CORE.DE": 99}})


def test_missing_fx_blocks_deposit_instead_of_reusing_the_entry_rate(conn):
    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    _hold(conn, "USD", 1, 50, currency="USD", fx=0.9)
    assert kernplan.deposit_positions(conn, "P")[0]["value"] is None
    with pytest.raises(portfolio.ProfileError, match="Wechselkurs"):
        kernplan.deposit_preview(conn, "P", {"amount": 250, "targets": {"USD": 100}})


@pytest.fixture
def monday(monkeypatch):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 7)

    monkeypatch.setattr(kernplan, "date", FixedDate)


def test_history_counts_each_deposit_on_its_date_including_the_etf_benchmark(conn, monday, monkeypatch):
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET created='2026-10-30', capital=1500, cash=1500 WHERE name='P'")
    conn.execute("INSERT INTO deposits (profile,date,amount,source) VALUES ('P','2026-11-20',500,'Test')")
    ref = pd.Series([100.0, 125.0, 150.0, 200.0],
                    index=pd.to_datetime(["2026-10-30", "2026-11-20", "2026-11-30", "2026-12-07"]))
    monkeypatch.setattr(vergleich, "etf_series", lambda _: (ref, []))
    result = kernplan.payload(conn, "P")["history"]
    assert result["dates"] == ["2026-10-30", "2026-10-31", "2026-11-30", "2026-12-07"]
    assert result["screener"] == result["paid"] == [1000, 1000, 1500, 1500]
    assert result["all_etf"] == [1000, 1000, 2100, 2800]


def test_history_includes_dividend_cash_without_counting_it_as_deposit(conn, monday):
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET created='2026-10-30' WHERE name='P'")
    pos = portfolio.buy(conn, "P", "CORE.DE", 1, 100, on="2026-10-30")
    dividend = corporate.credit_dividend(conn, pos, "2026-12-01", 10)
    result = kernplan.payload(conn, "P")["history"]
    assert result["screener"] == [999, 999, 999, 999 + dividend["net"]]
    assert result["paid"] == [1000, 1000, 1000, 1000]


def test_deposit_distinguishes_a_missing_session_from_a_market_holiday(conn, monday):
    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "CORE.DE", 1, 50)
    closed = make_prices(7, vol=0, start=50, end=pd.Timestamp("2026-12-03"))
    data.store_prices(conn, "CORE.DE", closed)
    data.store_prices(conn, markets.benchmark("de"), closed)
    assert kernplan.deposit_positions(conn, "P")[0]["issue"] is None

    recent_index = make_prices(7, vol=0, end=pd.Timestamp("2026-12-07"))
    data.store_prices(conn, markets.benchmark("de"), recent_index)
    data.store_prices(conn, "CORE.DE", make_prices(4, vol=0, start=50, end=pd.Timestamp("2026-11-30")))
    conn.execute("DELETE FROM prices WHERE ticker='CORE.DE' AND date > '2026-11-30'")
    with pytest.raises(portfolio.ProfileError, match="Kurse veraltet"):
        kernplan.deposit_preview(conn, "P", {"amount": 250, "targets": {"CORE.DE": 100}})


@pytest.mark.parametrize("index_end,index_days", [("2026-11-30", 7), ("2026-12-07", 1)])
def test_deposit_rejects_an_old_feed_when_benchmark_history_is_insufficient(conn, monday, index_end, index_days):
    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "CORE.DE", 1, 50)
    old = make_prices(7, vol=0, start=50, end=pd.Timestamp("2026-11-30"))
    data.store_prices(conn, "CORE.DE", old)
    data.store_prices(conn, markets.benchmark("de"),
                      make_prices(index_days, vol=0, end=pd.Timestamp(index_end)))
    with pytest.raises(portfolio.ProfileError, match="Kurs veraltet"):
        kernplan.deposit_preview(conn, "P", {"amount": 250, "targets": {"CORE.DE": 100}})


def test_deposit_blocks_a_stale_fx_rate_even_when_the_stock_price_is_current(conn, monday):
    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "USD", 1, 50, currency="USD", fx=0.9)
    data.store_prices(conn, "USD", make_prices(7, vol=0, start=50, end=pd.Timestamp("2026-12-07")))
    data.store_prices(conn, "EURUSD=X", make_prices(7, vol=0, start=1.1, end=pd.Timestamp("2026-11-30")))
    with pytest.raises(portfolio.ProfileError, match="Wechselkurs veraltet"):
        kernplan.deposit_preview(conn, "P", {"amount": 250, "targets": {"USD": 100}})


# ------------------------------------------------------------------ Kern-Check

from find_stocks.web import kerncheck, stock  # noqa: E402


def _flat(conn, ticker, start, end, p0, p1):
    """Kurs p0 bis Jahresende 2025, danach p1 (keine Wochenenden nötig, asof genügt)."""
    idx = pd.to_datetime([start, "2025-12-31", "2026-01-02", end])
    df = pd.DataFrame({"Open": [p0, p0, p1, p1], "High": [p0, p0, p1, p1], "Low": [p0, p0, p1, p1],
                       "Close": [p0, p0, p1, p1], "Volume": [1e6] * 4}, index=idx)
    data.store_prices(conn, ticker, df)


def test_vorabpauschale_prorates_purchases_and_caps_at_the_gain(conn):
    portfolio.create_profile(conn, "P", 5000, "tr", "bestpreis")
    _flat(conn, "EUNL.DE", "2025-01-02", "2026-12-07", 100, 110)
    portfolio.buy(conn, "P", "EUNL.DE", 10, 100, instrument="etf", on="2025-06-02")
    portfolio.buy(conn, "P", "EUNL.DE", 12, 110, instrument="etf", on="2026-07-01")
    v = kerncheck.vorabpauschale(conn, "P", date(2026, 12, 7))
    per_unit = 100 * 0.032 * 0.7                     # 2,24 € je Anteil, Zuwachs 10 € deckelt nicht
    assert v["basiszins_pct"] == pytest.approx(3.2)
    assert v["vap"] == pytest.approx(per_unit * (10 + 12 * 6 / 12), abs=0.01)
    assert v["taxable"] == pytest.approx(v["vap"] * 0.7, abs=0.01)
    _flat(conn, "EUNL.DE", "2025-01-02", "2026-12-07", 100, 101)
    assert kerncheck.vorabpauschale(conn, "P", date(2026, 12, 7))["vap"] == pytest.approx(1 * 16, abs=0.01)


def test_checks_flag_single_buys_quarterly_plan_and_harvest_in_december(conn):
    portfolio.create_profile(conn, "P", 2000, "tr", "bestpreis")
    _flat(conn, "EUNL.DE", "2024-01-02", "2026-12-07", 100, 160)
    portfolio.buy(conn, "P", "EUNL.DE", 1, 100, instrument="etf", on="2026-02-02")
    portfolio.buy(conn, "P", "EUNL.DE", 10, 100, instrument="etf", on="2025-03-03")
    stock.ensure_schema(conn)
    conn.execute("INSERT INTO savings_plans (profile,name,isin,ticker,amount,rhythm,day,start,created) VALUES "
                 "('P','iShares Core MSCI World','IE00B4L5Y983','EUNL.DE',30,'vierteljaehrlich',2,'2026-11-02','2026-11-01')")
    prof = portfolio.get_profile(conn, "P")
    plans = {"plans": [{"name": "iShares Core MSCI World", "ticker": "EUNL.DE", "rhythm": "vierteljaehrlich", "day": 2,
                        "value": 0.0, "per_month": 10.0}], "monthly": 10.0}
    now = {"core": 1760.0, "screener": 0.0, "total": 1760.0, "screener_pct": 0.0}
    out = {c["key"]: c for c in kerncheck.checks(conn, prof, plans, now, {}, date(2026, 12, 7))}
    assert out["sparplan"]["status"] == "achtung"          # 1 € auf 100 € = 1 %
    assert out["rhythmus"]["status"] == "tipp"
    assert out["saveback"]["status"] == "tipp"              # 10 € im Monat < 50 €
    assert out["ter"]["status"] == "tipp"                   # 0,20 % gegen 0,12 %
    assert out["freibetrag"]["status"] == "tipp"            # 660 € Buchgewinn, Freibetrag frei, Dezember
    assert "Vorabpauschale" in out["vorabpauschale"]["title"]


def test_missing_allowance_is_flagged(conn):
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET allowance=0 WHERE name='P'")
    prof = portfolio.get_profile(conn, "P")
    out = kerncheck.checks(conn, prof, {"plans": [], "monthly": 0.0},
                           {"core": 0.0, "screener": 1000.0, "total": 1000.0, "screener_pct": 100.0}, {}, date(2026, 12, 7))
    assert [c["key"] for c in out] == ["fsa"]
