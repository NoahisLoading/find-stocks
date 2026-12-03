import pytest

from find_stocks import fees
from find_stocks.risk import class_allowed, risk_class, size_position


def test_tr_and_scalable_fees(home):
    assert fees.model("tr", "bestpreis").order_fee(50) == 1.0
    assert fees.model("tr", "direktpreis").order_fee(5000) == 2.0
    assert fees.model("scalable", "free").order_fee(1000) == 0.99
    prime = fees.model("scalable", "prime")
    assert prime.order_fee(249.99) == 0.99
    assert prime.order_fee(250) == 0.0
    assert prime.monthly_fee == 4.99
    assert fees.model("scalable", "free_xetra").order_fee(1000) == 1.99


def test_unknown_broker(home):
    with pytest.raises(ValueError):
        fees.model("xyz", "a")
    with pytest.raises(ValueError):
        fees.model("tr", "gibtsnicht")


def test_min_position_one_percent(home):
    assert fees.model("tr", "bestpreis").min_position(1.0) == 200
    assert fees.model("scalable", "free").min_position(1.0) == 200  # 1,98 € <= 1 % von 200
    assert fees.model("scalable", "prime").min_position(1.0) == 200  # 2 × 0,99 € <= 1 % von 200
    assert fees.model("scalable", "prime").round_trip(250) == 0.0


def test_trade_costs_knockout_more_expensive(home):
    fm = fees.model("tr", "bestpreis")
    stock = fees.trade_costs(fm, 1000, 1e8, "de")
    ko = fees.trade_costs(fm, 1000, 1e8, "de", "knockout", days=30)
    assert ko["total"] > stock["total"]
    assert stock["fees"] == 2.0


def test_risk_class_steps(home):
    assert risk_class(1.0) == "niedrig"
    assert risk_class(2.0) == "mittel"
    assert risk_class(2.0, earnings_soon=True) == "hoch"
    assert risk_class(1.0, instrument="knockout") == "hoch"
    assert risk_class(9.0, gap_p95=5, turnover_eur=1e6) == "sehr hoch"
    assert class_allowed("mittel", "hoch")
    assert not class_allowed("hoch", "mittel")


def test_sizing_by_risk(home):
    fm = fees.model("tr", "bestpreis")
    sz = size_position(10_000, 10_000, entry_eur=100, stop_eur=95, risk_setting="1", cls="mittel", fm=fm)
    assert sz.ok
    assert sz.shares == pytest.approx(20)       # 100 € Risiko / 5 € Abstand
    assert sz.risk_eur == pytest.approx(100)


def test_sizing_caps_and_small_account(home):
    fm = fees.model("tr", "bestpreis")
    sz = size_position(1000, 1000, entry_eur=100, stop_eur=99, risk_setting="2", cls="mittel", fm=fm)
    assert sz.position_value <= 350 + 1e-6       # max. 35 % pro Position
    small = size_position(100, 100, entry_eur=50, stop_eur=45, risk_setting="1", cls="mittel", fm=fm)
    assert not small.ok and "Stop zu weit" in small.reason   # 100 € Mindestposition riskiert 10 % des Depots


def test_sizing_auto_uses_risk_class(home):
    fm = fees.model("tr", "bestpreis")
    calm = size_position(10_000, 10_000, 100, 95, "auto", "niedrig", fm)
    wild = size_position(10_000, 10_000, 100, 95, "auto", "sehr hoch", fm)
    assert calm.risk_eur > wild.risk_eur


def test_whole_shares_without_fractional(home):
    fm = fees.model("tr", "direktpreis")
    sz = size_position(10_000, 10_000, 33.0, 30.0, "1", "mittel", fm)
    assert sz.shares == int(sz.shares)


def test_small_account_bumped_to_min_position(home):
    fm = fees.model("tr", "bestpreis")
    # 1000 €, 1 % Risiko -> 10 € Risiko, Stop 7 % -> ca. 143 € Position < 200 € Mindestgröße
    sz = size_position(1000, 1000, entry_eur=100, stop_eur=93, risk_setting="1", cls="mittel", fm=fm)
    assert sz.ok and sz.position_value == pytest.approx(200)
    assert "Mindestgröße" in sz.reason and sz.risk_pct <= 3.0


def test_tiny_account_one_position(home):
    fm = fees.model("tr", "bestpreis")
    sz = size_position(100, 100, entry_eur=20, stop_eur=19.6, risk_setting="1", cls="mittel", fm=fm)
    assert sz.ok and sz.position_value == pytest.approx(100)  # auf 100 € (Gebühren 2 %) angehoben


def test_small_account_rule_uses_start_capital(home):
    """Depot fällt knapp unter 1000 €: Kleinkonto-Regel hängt am Startkapital, nicht am Depotwert."""
    fm = fees.model("tr", "bestpreis")
    ref = size_position(1000, 1000, entry_eur=100, stop_eur=93, risk_setting="1", cls="mittel", fm=fm)
    dip = size_position(993, 993, entry_eur=100, stop_eur=93, risk_setting="1", cls="mittel", fm=fm, account_size=1000)
    old = size_position(993, 993, entry_eur=100, stop_eur=93, risk_setting="1", cls="mittel", fm=fm)
    assert dip.position_value == pytest.approx(ref.position_value) == pytest.approx(200)
    assert old.position_value < 200          # ohne Startkapital sprang die Größe auf 100 €


def test_half_size_not_bumped_back_to_min_position(home):
    """Earnings/Short-Momentum halbieren die Größe. Die Kleinkonto-Regel darf das nicht wieder auf 200 € heben."""
    fm = fees.model("tr", "bestpreis")
    full = size_position(1000, 1000, entry_eur=100, stop_eur=93, risk_setting="1", cls="mittel", fm=fm)
    half = size_position(1000, 1000, entry_eur=100, stop_eur=93, risk_setting="1", cls="mittel", fm=fm, risk_mult=0.5)
    assert full.ok and full.position_value == pytest.approx(200)
    assert not half.ok and "Mindestgröße" in half.reason


def test_half_size_ok_when_still_above_min_position(home):
    """Großes Konto: halbe Größe bleibt halb und über der Mindestgröße, nichts wird angehoben."""
    fm = fees.model("tr", "bestpreis")
    full = size_position(10_000, 10_000, entry_eur=100, stop_eur=95, risk_setting="1", cls="mittel", fm=fm)
    half = size_position(10_000, 10_000, entry_eur=100, stop_eur=95, risk_setting="1", cls="mittel", fm=fm, risk_mult=0.5)
    assert half.ok and half.position_value == pytest.approx(full.position_value / 2, rel=0.02)


def test_tr_whole_shares_only(home):
    """TR: Bruchstücke ohne Stop-Order -> nur ganze Stücke, Mindestposition aufgerundet."""
    fm = fees.model("tr", "bestpreis")
    assert not fm.fractional
    sz = size_position(1000, 1000, entry_eur=47.3, stop_eur=42.0, risk_setting="auto", cls="mittel", fm=fm)
    assert sz.ok and sz.shares == int(sz.shares) and sz.position_value >= 200
    pricey = size_position(1000, 300, entry_eur=450, stop_eur=400, risk_setting="auto", cls="mittel", fm=fm)
    assert not pricey.ok and "ganze Stücke" in pricey.reason
