import pytest

from find_stocks import tax


def state():
    return {"allowance_used": 0.0, "stock_loss_pot": 0.0, "general_loss_pot": 0.0, "tax_paid": 0.0,
            "taxed_stock_base": 0.0, "taxed_other_base": 0.0}


def test_combined_rates():
    assert tax.combined_rate(0) == pytest.approx(0.26375)
    assert tax.combined_rate(0.09) == pytest.approx(0.279951, abs=1e-5)
    assert tax.combined_rate(0.08) == pytest.approx(0.278186, abs=1e-5)


def test_allowance_then_tax(home):
    st = state()
    r = tax.apply(st, 1500, True, 1000)
    assert r.allowance_used == 1000
    assert r.tax == pytest.approx(500 * 0.26375, abs=0.01)


def test_stock_loss_only_against_stock_gains(home):
    st = state()
    tax.apply(st, -300, True, 0)            # Aktienverlust -> Aktientopf
    assert st["stock_loss_pot"] == 300
    r = tax.apply(st, 200, False, 0)        # Knock-out-Gewinn: Aktientopf darf nicht genutzt werden
    assert r.tax == pytest.approx(200 * 0.26375, abs=0.01)
    r2 = tax.apply(st, 500, True, 0)        # Aktiengewinn nutzt den Topf
    assert r2.taxable == 200
    assert st["stock_loss_pot"] == 0


def test_general_loss_offsets_everything_and_refunds(home):
    st = state()
    tax.apply(st, 1000, True, 0)
    paid = st["tax_paid"]
    r = tax.apply(st, -400, False, 0)       # Knock-out-Verlust: Erstattung im selben Jahr
    assert r.tax == pytest.approx(-400 * 0.26375, abs=0.01)
    assert st["tax_paid"] == pytest.approx(paid - 400 * 0.26375, abs=0.01)


def test_restriction_switch(home, monkeypatch):
    monkeypatch.setattr(tax, "STOCK_LOSS_RESTRICTION", False)
    st = state()
    tax.apply(st, -300, True, 0)
    assert st["general_loss_pot"] == 300


def test_carry_forward_pots(conn):
    prof = {"name": "p", "allowance": 1000.0, "church_tax": 0.0}
    tax.realize(conn, prof, 2025, -500, True)
    s = tax.summary(conn, prof, 2026)
    assert s["stock_loss_pot"] == 500
    assert s["allowance_used"] == 0


def test_etf_partial_exemption_and_general_pot(conn):
    """Aktien-ETF: 30 % Teilfreistellung, Verluste in den allgemeinen Topf (nicht Aktien-Topf). ETP: voll, allgemein."""
    from find_stocks import portfolio, tax
    assert tax.taxable_part(100.0, "etf") == 70.0 and tax.taxable_part(100.0, "etp") == 100.0
    portfolio.create_profile(conn, "E", 10_000, "tr", "bestpreis")
    pos = portfolio.buy(conn, "E", "EUNL.DE", 10, 100.0, horizon="mittel")
    assert portfolio.find_position(conn, "E", "EUNL.DE")["instrument"] == "etf"
    pv = portfolio.preview_sell(conn, portfolio.find_position(conn, "E", "EUNL.DE"), 80.0)
    assert pv["is_stock"] is False and pv["net_before_tax"] == -202.0
    portfolio.sell(conn, "E", "EUNL.DE", 80.0)
    st = tax.summary(conn, portfolio.get_profile(conn, "E"), __import__("datetime").date.today().year)
    assert st["stock_loss_pot"] == 0 and abs(st["general_loss_pot"] - 202.0 * 0.7) < 1e-6
