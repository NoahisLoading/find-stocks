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


def test_depot_view_nets_losses_before_gains(home):
    from datetime import date
    st = state()
    items = [{"ticker": "WIN", "instrument": "aktie", "pnl": 1500.0},
             {"ticker": "ETF", "instrument": "etf", "pnl": 1000.0},
             {"ticker": "LOS", "instrument": "aktie", "pnl": -400.0}]
    v = tax.depot_view(st, 1000, items, today=date(2026, 12, 5))
    rows = {r["ticker"]: r for r in v["positions"]}
    # einzeln: 1.500 - 1.000 Freibetrag = 500 steuerpflichtig
    assert rows["WIN"]["tax"] == pytest.approx(500 * 0.26375, abs=0.01)
    # ETF: nur 70 % zählen, 700 € liegen im Freibetrag
    assert rows["ETF"]["taxable"] == 700 and rows["ETF"]["tax"] == 0 and "Teilfreistellung" in rows["ETF"]["note"]
    # alles: Aktienverlust gegen Aktiengewinn (1.100), dann ETF 700 -> 1.800 - 1.000 Freibetrag = 800
    assert v["tax_all"] == pytest.approx(800 * 0.26375, abs=0.02)
    assert v["net_all"] == pytest.approx(2100 - v["tax_all"], abs=0.01)
    assert st["allowance_used"] == 0   # Stand bleibt unverändert
    assert any("31.12." in h for h in v["hints"]) and any("Verlustbescheinigung" in h for h in v["hints"])
    assert v["room"]["aktie"] == 1000 and v["room"]["etf"] == pytest.approx(1000 / 0.7, abs=0.01)


def test_depot_view_refund_hint_and_no_year_end_hint(home):
    from datetime import date
    st = state()
    tax.apply(st, 2000, True, 1000)          # 1.000 € versteuert
    v = tax.depot_view(st, 1000, [{"ticker": "LOS", "instrument": "aktie", "pnl": -300.0}], today=date(2026, 6, 1))
    assert v["positions"][0]["tax"] == pytest.approx(-300 * 0.26375, abs=0.01)
    assert any("Erstattung" in h for h in v["hints"]) and not any("31.12." in h for h in v["hints"])


def test_set_state_corrects_pots(conn):
    from find_stocks import portfolio
    p = portfolio.create_profile(conn, "S", 1000, "tr", "bestpreis", allowance=500)
    s = tax.set_state(conn, p, 2026, stock_loss_pot=250, allowance_used=900)
    assert s["stock_loss_pot"] == 250 and s["allowance_used"] == 500 and s["allowance_left"] == 0
    with pytest.raises(ValueError):
        tax.set_state(conn, p, 2026, general_loss_pot=-1)


def test_stock_loss_frees_allowance_used_by_stock_gains(home):
    st = state()
    tax.apply(st, 600, True, 1000)          # Aktiengewinn im Freibetrag
    tax.apply(st, 200, False, 1000)         # Dividende im Freibetrag
    r = tax.apply(st, -700, True, 1000)     # Aktienverlust: nur die 600 € aus Aktiengewinnen werden wieder frei
    assert st["allowance_used"] == pytest.approx(200) and st["stock_loss_pot"] == pytest.approx(100)
    assert "600,00 € Freibetrag wieder frei" in r.note
