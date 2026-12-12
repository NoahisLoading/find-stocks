"""Zinsen auf Cash: je Tag min(Cash, Grenze) × Satz / 365, Gutschrift am Ersten des Folgemonats, mit Steuer."""
from datetime import date

import pytest

from find_stocks import cashzinsen, portfolio, tax


def test_aus_bucht_nichts(conn):
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    assert cashzinsen.accrue(conn, "P", date(2026, 12, 20)) == []
    assert cashzinsen.get(conn, "P")["on"] is False


def test_monat_gutschrift_mit_grenze_und_freibetrag(conn):
    portfolio.create_profile(conn, "P", 60_000, "tr", "bestpreis")
    cashzinsen.configure(conn, "P", True, 2.0, 50_000, today=date(2026, 11, 30))
    cashzinsen.accrue(conn, "P", date(2026, 12, 15))
    assert cashzinsen.get(conn, "P")["accrued"] == pytest.approx(50_000 * 0.02 / 365 * 15, abs=0.01)
    booked = cashzinsen.accrue(conn, "P", date(2027, 1, 2))
    assert len(booked) == 1 and booked[0]["month"] == "2026-12" and booked[0]["date"] == "2027-01-01"
    assert booked[0]["gross"] == pytest.approx(50_000 * 0.02 / 365 * 31, abs=0.01)
    assert booked[0]["tax"] == 0                       # im Freibetrag 2027
    p = portfolio.get_profile(conn, "P")
    assert p["cash"] == pytest.approx(60_000 + booked[0]["net"])
    assert tax.summary(conn, p, 2027)["allowance_used"] == pytest.approx(booked[0]["gross"])
    assert cashzinsen.year_total(conn, "P", 2027)["n"] == 1
    assert cashzinsen.get(conn, "P")["accrued"] == pytest.approx(2 * 50_000 * 0.02 / 365, abs=0.01)   # 1. und 2. Januar


def test_steuer_mit_kirchensteuer_ohne_freibetrag(conn):
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis", church_tax=0.09, allowance=0)
    cashzinsen.configure(conn, "P", True, 3.65, None, today=date(2026, 5, 31))
    b = cashzinsen.accrue(conn, "P", date(2026, 7, 1))
    assert [x["month"] for x in b] == ["2026-06"]
    assert b[0]["gross"] == pytest.approx(30.0, abs=0.01)
    assert b[0]["tax"] == pytest.approx(30.0 * 0.279951, abs=0.01)


def test_grenzen(conn):
    portfolio.create_profile(conn, "P", 1_000, "tr", "bestpreis")
    with pytest.raises(ValueError):
        cashzinsen.configure(conn, "P", True, 12.0)
    with pytest.raises(ValueError):
        cashzinsen.configure(conn, "P", True, 2.0, -5)
