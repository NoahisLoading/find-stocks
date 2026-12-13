"""Prüfung Steuer und Geld (13. 12. 2026): Tests zu den behobenen Fehlern."""
import datetime as dt

import pytest

from find_stocks import portfolio, tax


class _Jan2027(dt.date):
    @classmethod
    def today(cls):
        return dt.date(2027, 1, 4)


# ---------------------------------------------------------------- 1. Verlusttöpfe über Jahresgrenzen

def test_nachgetragener_verkauf_ins_vorjahr_zieht_folgejahr_mit(conn, monkeypatch):
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    portfolio.buy(conn, "p", "XYZ.DE", 10, 100.0, on="2026-11-02", fee=1.0)
    monkeypatch.setattr(portfolio, "date", _Jan2027)
    prof = portfolio.get_profile(conn, "p")
    tax.summary(conn, prof, 2027)               # Jahr 2027 ist schon angelegt (App am 4. 1. geöffnet)
    portfolio.sell(conn, "p", "XYZ.DE", 50.0, on="2026-12-30", fee=1.0)
    assert tax.summary(conn, prof, 2026)["stock_loss_pot"] == pytest.approx(502)
    assert tax.summary(conn, prof, 2027)["stock_loss_pot"] == pytest.approx(502)


def test_set_state_am_vorjahr_zieht_folgejahre_mit(conn):
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    prof = portfolio.get_profile(conn, "p")
    tax.summary(conn, prof, 2025)
    tax.summary(conn, prof, 2026)
    tax.set_state(conn, prof, 2025, general_loss_pot=300.0, stock_loss_pot=100.0)
    s = tax.summary(conn, prof, 2026)
    assert s["general_loss_pot"] == pytest.approx(300)
    assert s["stock_loss_pot"] == pytest.approx(100)
    tax.set_state(conn, prof, 2025, general_loss_pot=50.0)
    assert tax.summary(conn, prof, 2026)["general_loss_pot"] == pytest.approx(50)


def test_preview_sell_nutzt_jahr_des_verkaufstags(conn):
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis", allowance=0.0)
    pos = portfolio.buy(conn, "p", "XYZ.DE", 10, 100.0, on="2025-11-02", fee=0.0)
    prof = portfolio.get_profile(conn, "p")
    tax.set_state(conn, prof, 2025, stock_loss_pot=1000.0)
    tax.set_state(conn, prof, dt.date.today().year, stock_loss_pot=0.0)   # heute: Topf aufgebraucht
    assert portfolio.preview_sell(conn, pos, 150.0, fee=0.0, on="2025-12-30")["tax"] == 0
    assert portfolio.preview_sell(conn, pos, 150.0, fee=0.0)["tax"] > 0
