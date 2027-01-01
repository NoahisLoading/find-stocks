from datetime import date

import numpy as np
import pandas as pd
import pytest

from find_stocks import data, portfolio, rendite


def _series(values, start="2025-01-01"):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype=float)


def test_ttwror_ignores_deposits_and_chains_daily_returns():
    # 1000 € steigen um 10 %, dann kommen 1000 € dazu, danach −10 %: TTWROR = 1,1 × 0,9 − 1 = −1 %
    v = _series([1000, 1100, 2100, 1890])
    f = _series([1000, 0, 1000, 0])
    assert rendite.ttwror(v, f) == pytest.approx(-0.01)


def test_xirr_matches_known_cases():
    one_year = [(pd.Timestamp("2025-01-01"), -1000), (pd.Timestamp("2026-01-01"), 1100)]
    assert rendite.xirr(one_year) == pytest.approx(0.10, abs=1e-6)
    # Zwei Zahlungen: 1000 am Anfang, 1000 nach einem halben Jahr, Endwert 2150 nach einem Jahr
    cfs = [(pd.Timestamp("2025-01-01"), -1000), (pd.Timestamp("2025-07-02"), -1000), (pd.Timestamp("2026-01-01"), 2150)]
    r = rendite.xirr(cfs)
    years = [0, (pd.Timestamp("2025-07-02") - pd.Timestamp("2025-01-01")).days / 365, 1]
    assert sum(a / (1 + r) ** t for (_, a), t in zip(cfs, years)) == pytest.approx(0, abs=1e-6)
    assert 0.09 < r < 0.11
    assert rendite.xirr([(pd.Timestamp("2025-01-01"), -1000)]) is None
    # Totalverlust bleibt lösbar
    assert rendite.xirr([(pd.Timestamp("2025-01-01"), -1000), (pd.Timestamp("2026-01-01"), 1)]) == \
        pytest.approx(-0.999, abs=1e-3)


def test_timing_separates_ttwror_from_irr():
    # Kurs: 100, 200, 100. Wenig Geld beim Anstieg, viel Geld vor dem Fall.
    v = _series([100, 200, 10100, 5050])
    f = _series([100, 0, 9900, 0])
    w = rendite.window(v, f, v.index[0], v.index[-1])
    assert w["ttwror"] == pytest.approx(0.0)        # Anlage selbst: +100 %, dann −50 %
    assert w["gain"] == pytest.approx(5050 - 10000)
    assert w["irr_period"] < -0.4                    # das eingezahlte Geld hat fast die Hälfte verloren


def test_grosser_zufluss_verzerrt_ttwror_nicht():
    # 50 € Sparplan, dann 4.000 € Startkapital, am selben Tag angelegt: 4 € Kosten sind −0,1 %, nicht −8 %
    v = _series([50, 50, 4046, 4046])
    f = _series([50, 0, 4000, 0])
    assert rendite.ttwror(v, f) == pytest.approx(4046 / 4050 - 1)
    # Erstes Geld auf ein leeres Depot: Kosten des ersten Tages zählen mit
    assert rendite.ttwror(_series([0, 990, 1089]), _series([0, 1000, 0])) == pytest.approx(0.089)


def test_shadow_buys_and_sells_with_flows():
    flows = _series([1000, 0, 500, 0, -300])
    etf = _series([10, 11, 12, 12, 15])
    sh = rendite.shadow(flows, etf)
    units = 100 + 500 / 12 - 300 / 15
    assert sh.iloc[-1] == pytest.approx(units * 15)
    assert sh.iloc[1] == pytest.approx(1100)


def _prices(conn, ticker, closes, start):
    idx = pd.bdate_range(start, periods=len(closes))
    df = pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes,
                       "Volume": np.full(len(closes), 1e6)}, index=idx)
    data.store_prices(conn, ticker, df)
    return idx


def test_daily_value_from_bookings_and_cash_flow_booking(conn, monkeypatch):
    class D(date):
        @classmethod
        def today(cls):
            return cls(2025, 1, 10)
    monkeypatch.setattr(rendite, "date", D)
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET created='2025-01-01' WHERE name='P'")
    idx = _prices(conn, "AAA.DE", [10, 10, 11, 12, 12, 12, 12, 12], "2025-01-01")
    portfolio.buy(conn, "P", "AAA.DE", 50, 10, on="2025-01-02", fee=0)
    res = rendite.book_cash_flow(conn, "P", 200, on="2025-01-06")
    assert res["cash"] == pytest.approx(700)
    with pytest.raises(portfolio.ProfileError, match="Cash"):
        rendite.book_cash_flow(conn, "P", -800, on="2025-01-07")
    rendite.book_cash_flow(conn, "P", -100, on="2025-01-07")
    prof = portfolio.get_profile(conn, "P")
    df = rendite.daily(conn, prof, date(2025, 1, 10))
    assert df["flow"].sum() == pytest.approx(1100)
    assert df["value"].iloc[0] == pytest.approx(1000)
    assert df.loc[idx[3], "value"] == pytest.approx(500 + 50 * 12 + 200)
    assert df["value"].iloc[-1] == pytest.approx(600 + 50 * 12)
    # Ein- und Auszahlungen ändern die zeitgewichtete Rendite nicht: nur der Kursanstieg 10 → 12 auf 500 € zählt
    assert rendite.ttwror(df["value"], df["flow"]) == pytest.approx(0.10)
    out = rendite.payload(conn, "P", date(2025, 1, 10))
    start = next(p for p in out["periods"] if p["key"] == "start")
    assert start["ttwror"] == pytest.approx(0.10)
    assert start["gain"] == pytest.approx(100)
    assert [f["amount"] for f in out["flows"]] == [-100, 200]


@pytest.mark.parametrize("ticker, currency, fx_ticker, fx, je_euro", [
    ("2319.HK", "HKD", "EURHKD=X", 9.0, 9.0),
    ("UKW.L", "GBp", "EURGBP=X", 0.85, 85.0),     # London notiert in Pence
    ("IEX", "USD", "EURUSD=X", 1.10, 1.10)])
def test_depotwert_rechnet_mit_der_handelswaehrung(conn, ticker, currency, fx_ticker, fx, je_euro):
    """Jede Fremdwährung wurde mit dem Dollarkurs umgerechnet: Hongkong-Aktien zählten rund achtfach, Londoner
    hundertfach, das Depot „gewann“ am Kauftag Tausende Prozent."""
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET created='2025-01-01' WHERE name='P'")
    conn.execute("INSERT INTO securities (ticker, name, market, currency, indices) VALUES (?,?,'x',?,'x')",
                 (ticker, ticker, currency))
    _prices(conn, "EURUSD=X", [1.10] * 8, "2025-01-01")
    if fx_ticker != "EURUSD=X":
        _prices(conn, fx_ticker, [fx] * 8, "2025-01-01")
    _prices(conn, ticker, [100.0] * 8, "2025-01-01")
    portfolio.buy(conn, "P", ticker, 5, 100.0, currency=currency, fx=1 / je_euro, on="2025-01-02", fee=0)
    prof = portfolio.get_profile(conn, "P")
    df = rendite.daily(conn, prof, date(2025, 1, 10))
    assert df["value"].to_numpy() == pytest.approx(np.full(len(df), 1000.0))   # Kurse unverändert: Wert unverändert
    assert rendite.ttwror(df["value"], df["flow"]) == pytest.approx(0.0)


@pytest.mark.parametrize("amount", ["x", 0, float("nan")])
def test_cash_flow_rejects_bad_amounts(conn, amount):
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    with pytest.raises(portfolio.ProfileError):
        rendite.book_cash_flow(conn, "P", amount)


def test_window_reports_yearly_irr_only_from_one_year():
    idx = pd.bdate_range("2024-01-01", "2025-06-30")
    v = pd.Series(np.linspace(1000, 1150, len(idx)), index=idx)
    f = pd.Series(0.0, index=idx)
    f.iloc[0] = 1000
    whole = rendite.window(v, f, idx[0], idx[-1])
    assert whole["irr_period"] == pytest.approx(0.15, abs=1e-6)
    assert whole["irr_pa"] == pytest.approx(1.15 ** (365 / whole["days"]) - 1, abs=1e-6)
    short = rendite.window(v, f, idx[-60], idx[-1])
    assert short["irr_pa"] is None and short["irr_period"] > 0
