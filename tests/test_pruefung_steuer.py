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


# ---------------------------------------------------------------- 2. Split: Trades im Maßstab nach dem Split

def _split_depot(conn):
    import numpy as np
    import pandas as pd
    from find_stocks import corporate, data
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET created='2026-01-01' WHERE name='p'")
    conn.commit()
    idx = pd.bdate_range("2026-01-02", "2026-12-11")
    close = np.full(len(idx), 10.0)   # Yahoo-Kurse sind split-bereinigt: vorher 100, jetzt 10
    data.store_prices(conn, "XYZ.DE", pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close,
                                                    "Volume": 1e6}, index=idx))
    pos = portfolio.buy(conn, "p", "XYZ.DE", 10, 100.0, on="2026-02-02", fee=1.0)
    corporate.apply_split(conn, dict(conn.execute("SELECT * FROM positions WHERE id=?", (pos["id"],)).fetchone()),
                          "2026-06-01", 10)
    return pos


def test_split_depotwert_rendite_daily(conn):
    from find_stocks import rendite
    _split_depot(conn)
    d = rendite.daily(conn, portfolio.get_profile(conn, "p"), dt.date(2026, 12, 11))
    assert d["value"].iloc[-1] == pytest.approx(10000 - 1000 - 1 + 100 * 10.0)


def test_split_depot_vs_etf_und_kernplan(conn):
    from unittest import mock

    import pandas as pd
    from find_stocks import vergleich
    from find_stocks.web import kernplan
    _split_depot(conn)
    with mock.patch.object(vergleich, "etf_series", return_value=(pd.Series(dtype=float), [])):
        r = vergleich.depot_vs_etf(conn, "p", pd.Timestamp("2026-12-11"))
    assert r["trades"][0]["pnl"] == pytest.approx(100 * 10.0 - 1000 - 1)
    scr, _ = kernplan._profile_history(conn, portfolio.get_profile(conn, "p"), [pd.Timestamp("2026-12-11")],
                                       [(pd.Timestamp("2026-01-01"), 10000.0)])
    assert scr[0] == pytest.approx(10000 - 1)


def test_split_kerncheck_core_lots(conn):
    from find_stocks import corporate
    from find_stocks.web import kerncheck
    portfolio.create_profile(conn, "p", 10000, "tr", "bestpreis")
    pos = portfolio.buy(conn, "p", "ETF.DE", 10, 100.0, instrument="etf", on="2026-02-02", fee=0.0)
    corporate.apply_split(conn, dict(conn.execute("SELECT * FROM positions WHERE id=?", (pos["id"],)).fetchone()),
                          "2026-06-01", 10)
    (lot,) = kerncheck.core_lots(conn, "p", dt.date(2026, 12, 11))["ETF.DE"]
    assert lot[1] == pytest.approx(100)
    assert lot[2] == pytest.approx(1000)


def test_split_wochenbericht_nicht_doppelt(conn):
    import pandas as pd
    from find_stocks import wochenbericht
    pos = _split_depot(conn)
    r = wochenbericht._position_result(conn, dict(conn.execute("SELECT * FROM positions WHERE id=?",
                                                               (pos["id"],)).fetchone()), pd.Timestamp("2026-01-01"))
    assert r["pnl"] == pytest.approx(100 * 10.0 - 1000 - 1)
