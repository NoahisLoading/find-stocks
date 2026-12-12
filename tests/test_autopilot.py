"""Verwaltetes Papier-Profil: Aufträge zur nächsten Eröffnung, nicht hinterherkaufen, Stop sofort, Journal."""
import pytest

from find_stocks import autopilot, markets, portfolio, push
from find_stocks.web import extras


def _bars(conn, ticker, rows):
    conn.execute("INSERT OR REPLACE INTO securities (ticker, name, market, currency) VALUES (?,?,?,?)",
                 (ticker, ticker, "de", "EUR"))
    for d, o, h, l, c in rows:
        conn.execute("INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?,?,?)", (ticker, d, o, h, l, c, 1e6))
    conn.commit()


@pytest.fixture
def prof(conn, monkeypatch):
    portfolio.create_profile(conn, "Claude", 4000, "tr", "bestpreis")
    autopilot.enable(conn, "Claude")
    monkeypatch.setattr(extras, "buy_check", lambda *a, **k: {"block": [], "warn": []})
    return "Claude"


CAND = {"ticker": "AAA.DE", "side": "long", "sizing_ok": True, "news_veto": False, "warnings": [], "shares": 3,
        "entry_max": 101.0, "stop": 90.0, "k": 5.0, "horizon": "mittel", "setup": "momentum_trend",
        "setup_text": "Momentum", "bar_date": "2026-12-01", "position_eur": 300}


def test_enable_sets_tested_defaults(conn, prof):
    p = portfolio.get_profile(conn, prof)
    assert p["autopilot"] == 1 and p["allow_short"] == 0 and p["market_light"] == 0 and not p["sell_target_r"]


def test_buy_at_next_open_with_journal(conn, prof):
    _bars(conn, "AAA.DE", [("2026-12-01", 99, 100, 98, 100), ("2026-12-02", 100.5, 103, 99, 102)])
    assert autopilot.queue_buys(conn, prof, [CAND, {**CAND, "ticker": "BBB.DE", "warnings": ["Markt nicht belegt"]}])
    assert len(autopilot.orders(conn, prof)) == 1          # Signal mit Warnhinweis wird nicht gekauft
    autopilot.fill_orders(conn, prof)
    pos = portfolio.open_positions(conn, prof)
    assert len(pos) == 1 and pos[0]["entry_price"] == pytest.approx(100.5) and pos[0]["entry_date"] == "2026-12-02"
    tr = conn.execute("SELECT * FROM trades WHERE profile=?", (prof,)).fetchone()
    assert tr["j_grund"] == "Signal der App" and tr["j_plan"] == 1 and "Claude-Verwaltung" in tr["j_notiz"]
    assert autopilot.orders(conn, prof)[0]["status"] == "ausgefuehrt"


def test_no_chasing_above_entry_max(conn, prof):
    _bars(conn, "AAA.DE", [("2026-12-01", 99, 100, 98, 100), ("2026-12-02", 104, 105, 103, 104)])
    autopilot.queue_buys(conn, prof, [CAND])
    autopilot.fill_orders(conn, prof)
    assert not portfolio.open_positions(conn, prof)
    assert autopilot.orders(conn, prof)[0]["status"] == "nicht_ausgefuehrt"


def test_stop_on_buy_day_sells_at_stop(conn, prof):
    _bars(conn, "AAA.DE", [("2026-12-01", 99, 100, 98, 100), ("2026-12-02", 100, 100, 85, 88)])
    autopilot.queue_buys(conn, prof, [CAND])
    autopilot.fill_orders(conn, prof)
    assert not portfolio.open_positions(conn, prof)
    sell = conn.execute("SELECT * FROM trades WHERE profile=? AND action='verkauf'", (prof,)).fetchone()
    assert sell["price"] == pytest.approx(90.0) and sell["j_grund"] == "Stop erreicht"


def test_sell_order_fills_at_next_open(conn, prof):
    _bars(conn, "AAA.DE", [("2026-12-01", 99, 100, 98, 100), ("2026-12-02", 100, 101, 99, 100),
                           ("2026-12-03", 107, 108, 106, 107)])
    pos = portfolio.buy(conn, prof, "AAA.DE", 5, 100.0, stop=90, on="2026-12-01", horizon="mittel")
    autopilot.ensure(conn)
    conn.execute("INSERT INTO autopilot_orders (profile, ticker, action, created, bar_date, shares, position_id, reason) "
                 "VALUES (?,?,?,?,?,?,?,?)", (prof, "AAA.DE", "verkauf", "2026-12-02T23:00:00", "2026-12-02", 5,
                                              pos["id"], "Halteband verlassen"))
    autopilot.fill_orders(conn, prof)
    assert not portfolio.open_positions(conn, prof)
    sell = conn.execute("SELECT * FROM trades WHERE profile=? AND action='verkauf'", (prof,)).fetchone()
    assert sell["price"] == pytest.approx(107) and sell["j_grund"] == "Eigene Regel ausgelöst"


def test_no_push_for_managed_profile(conn, prof):
    assert push._managed(conn, prof) and not push._managed(conn, "Haupt")


def test_fx_plausible_for_small_currencies():
    assert markets.fx_plausible("HKD", 0.117) and markets.fx_plausible("GBp", 0.0117)
    assert markets.fx_plausible("JPY", 0.0057) and not markets.fx_plausible("USD", 0.09)


def _etf(conn):
    conn.execute("INSERT OR REPLACE INTO securities (ticker, name, market, currency) VALUES (?,?,?,?)",
                 ("VWCE.DE", "Vanguard FTSE All-World", "de", "EUR"))
    for d, px in (("2026-12-01", 100.0), ("2026-12-02", 101.0), ("2026-12-03", 102.0)):
        conn.execute("INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?,?,?)", ("VWCE.DE", d, px, px, px, px, 1e6))
    conn.commit()


def test_rebalance_moves_cash_into_core_and_caps_buys(conn, prof):
    _etf(conn)
    _bars(conn, "AAA.DE", [("2026-12-01", 99, 100, 98, 100), ("2026-12-02", 100, 101, 99, 100)])
    ev = autopilot.rebalance(conn, prof)
    kern = [o for o in autopilot.orders(conn, prof) if o["action"] == "kern"]
    assert len(kern) == 1 and kern[0]["shares"] == pytest.approx(3600, abs=1)   # 90 % von 4.000 €
    assert not autopilot.rebalance(conn, prof)                                  # kein zweiter Auftrag
    # 5 × 100 € = 500 € passen nicht unter 400 € Screener-Budget
    assert not autopilot.queue_buys(conn, prof, [{**CAND, "shares": 5, "position_eur": 500}])
    assert autopilot.queue_buys(conn, prof, [CAND])
    conn.execute("DELETE FROM autopilot_orders WHERE action='kauf'")
    conn.execute("UPDATE autopilot_orders SET bar_date='2026-12-01'")
    autopilot.fill_orders(conn, prof)
    pos = [p for p in portfolio.open_positions(conn, prof) if p["instrument"] == "etf"]
    assert len(pos) == 1 and pos[0]["stop"] is None and pos[0]["entry_price"] == pytest.approx(101)
    assert portfolio.get_profile(conn, prof)["cash"] == pytest.approx(400 - 1, abs=1)
    tr = conn.execute("SELECT * FROM trades WHERE profile=? AND instrument='etf'", (prof,)).fetchone()
    assert tr["j_grund"] == "Langfristig (Kern, Sparplan)"
    assert ev and ev[0]["action"] == "kern_geplant"


def test_hard_brake_sells_biggest_gain(conn, prof):
    _etf(conn)
    _bars(conn, "AAA.DE", [("2026-12-01", 100, 100, 100, 100), ("2026-12-03", 130, 130, 130, 130)])
    _bars(conn, "BBB.DE", [("2026-12-01", 100, 100, 100, 100), ("2026-12-03", 100, 100, 100, 100)])
    portfolio.buy(conn, prof, "AAA.DE", 4, 100.0, stop=80, on="2026-12-01")
    portfolio.buy(conn, prof, "BBB.DE", 4, 100.0, stop=80, on="2026-12-01")
    portfolio.buy(conn, prof, "VWCE.DE", 30, 102.0, stop=None, instrument="etf", on="2026-12-01")
    conn.execute("UPDATE profiles SET cash=0 WHERE name=?", (prof,))
    conn.commit()
    # Aktien 920 € von 3.980 € = 23 % > 10 + 5
    ev = autopilot.rebalance(conn, prof)
    sells = [o for o in autopilot.orders(conn, prof) if o["action"] == "verkauf"]
    assert len(sells) == 1 and sells[0]["ticker"] == "AAA.DE" and "umschichten" in sells[0]["reason"]
    assert any(e["action"] == "verkauf_geplant" for e in ev)
