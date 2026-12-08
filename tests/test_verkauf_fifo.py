"""Verkauf bei mehreren Kauflosen desselben Tickers: kein stilles Kürzen, richtiges Kauflos, FIFO über Lose."""
import pytest

from find_stocks import portfolio


def _two_lots(conn):
    portfolio.create_profile(conn, "P", 5000, "tr", "bestpreis")
    a = portfolio.buy(conn, "P", "SAP.DE", 5, 100.0, stop=90)
    b = portfolio.buy(conn, "P", "SAP.DE", 5, 120.0, stop=110)
    return a, b


def test_sell_more_than_oldest_lot_goes_fifo_over_lots(conn):
    _two_lots(conn)
    cash0 = portfolio.get_profile(conn, "P")["cash"]
    res = portfolio.sell(conn, "P", "SAP.DE", 130.0, shares=10)
    assert res["shares"] == pytest.approx(10)          # früher: still auf 5 gekürzt
    assert res["lots"] == 2 and len(res["trade_ids"]) == 2
    assert res["fee"] == pytest.approx(1.0)            # eine Order, eine Gebühr
    assert res["gross"] == pytest.approx(5 * 30 + 5 * 10)
    assert not portfolio.open_positions(conn, "P")
    assert portfolio.get_profile(conn, "P")["cash"] == pytest.approx(cash0 + 1300 - 1.0 - res["tax"])


def test_partial_fifo_leaves_rest_of_second_lot(conn):
    _, b = _two_lots(conn)
    portfolio.sell(conn, "P", "SAP.DE", 130.0, shares=7)
    left = portfolio.open_positions(conn, "P")
    assert len(left) == 1 and left[0]["id"] == b["id"] and left[0]["shares"] == pytest.approx(3)


def test_sell_rejects_more_than_open_and_non_positive(conn):
    _two_lots(conn)
    with pytest.raises(portfolio.ProfileError):
        portfolio.sell(conn, "P", "SAP.DE", 130.0, shares=11)
    with pytest.raises(portfolio.ProfileError):
        portfolio.sell(conn, "P", "SAP.DE", 130.0, shares=0)
    assert sum(p["shares"] for p in portfolio.open_positions(conn, "P")) == pytest.approx(10)


def test_sell_specific_lot_by_id(conn):
    a, b = _two_lots(conn)
    res = portfolio.sell(conn, "P", "SAP.DE", 130.0, position_id=b["id"])
    assert res["gross"] == pytest.approx(5 * 10)       # Einstand des gewählten Loses (120), nicht des ältesten
    left = portfolio.open_positions(conn, "P")
    assert [p["id"] for p in left] == [a["id"]]
    with pytest.raises(portfolio.ProfileError):        # mehr als dieses Los hat
        portfolio.sell(conn, "P", "SAP.DE", 130.0, shares=6, position_id=a["id"])


def test_preview_rejects_more_than_lot(conn):
    a, _ = _two_lots(conn)
    pos = portfolio.find_position(conn, "P", "SAP.DE", a["id"])
    with pytest.raises(portfolio.ProfileError):
        portfolio.preview_sell(conn, pos, 130.0, shares=6)
