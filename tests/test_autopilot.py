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


CAND = {"ticker": "AAA.DE", "side": "long", "sizing_ok": True, "news_veto": False, "warnings": [], "shares": 5,
        "entry_max": 101.0, "stop": 90.0, "k": 5.0, "horizon": "mittel", "setup": "momentum_trend",
        "setup_text": "Momentum", "bar_date": "2026-12-01", "position_eur": 500}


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
    assert sell["price"] == pytest.approx(107) and sell["j_grund"] == "Empfehlung der App"


def test_no_push_for_managed_profile(conn, prof):
    assert push._managed(conn, prof) and not push._managed(conn, "Haupt")


def test_fx_plausible_for_small_currencies():
    assert markets.fx_plausible("HKD", 0.117) and markets.fx_plausible("GBp", 0.0117)
    assert markets.fx_plausible("JPY", 0.0057) and not markets.fx_plausible("USD", 0.09)
