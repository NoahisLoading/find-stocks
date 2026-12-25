"""Neues Steuerjahr: Die erste Abfrage legt den Jahresstand an, auch wenn mehrere gleichzeitig kommen (App und Handy)."""
import threading

import pytest

from find_stocks import db, portfolio, tax


class _Dazwischen:
    """Verbindung, bei der eine zweite das Jahr anlegt, nachdem die erste es nicht gefunden hat."""

    def __init__(self, conn, tun):
        self._conn, self._tun = conn, tun

    def execute(self, sql, *args):
        if sql.startswith("INSERT INTO tax_state") and self._tun:
            tun, self._tun = self._tun, None
            tun()
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


@pytest.fixture
def prof(conn):
    portfolio.create_profile(conn, "P", 5000, "tr", "bestpreis")
    tax.set_state(conn, portfolio.get_profile(conn, "P"), 2026, stock_loss_pot=120.0, general_loss_pot=30.0)
    return portfolio.get_profile(conn, "P")


def test_zweite_abfrage_uebernimmt_den_schon_angelegten_stand(conn, prof, home):
    def handy():
        other = db.connect(home / "test.db")
        try:
            tax.realize(other, prof, 2027, 200.0, True)   # 120 € gegen den Verlusttopf, 50 € Rest nach allgemeinem Topf
        finally:
            other.close()

    st = tax.summary(_Dazwischen(conn, handy), prof, 2027)
    assert st["stock_loss_pot"] == 0 and st["general_loss_pot"] == 0
    assert st["allowance_used"] == pytest.approx(50.0)
    assert conn.execute("SELECT COUNT(*) FROM tax_state WHERE profile='P' AND year=2027").fetchone()[0] == 1


def test_viele_gleichzeitige_erste_abfragen(conn, prof, home):
    start, fehler, staende = threading.Barrier(8), [], []

    def abfrage():
        c = db.connect(home / "test.db")
        try:
            start.wait(10)
            staende.append(tax.summary(c, prof, 2027)["stock_loss_pot"])
        except Exception as e:   # noqa: BLE001 - der Test sammelt jeden Fehler
            fehler.append(repr(e))
        finally:
            c.close()

    threads = [threading.Thread(target=abfrage) for _ in range(8)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert not fehler and staende == [120.0] * 8


def test_neues_jahr_traegt_verlusttoepfe_vor_aber_nicht_den_freibetrag(conn, prof):
    tax.set_state(conn, prof, 2026, allowance_used=400.0)
    st = tax.summary(conn, prof, 2027)
    assert (st["stock_loss_pot"], st["general_loss_pot"], st["allowance_used"], st["qst_pot"]) == (120.0, 30.0, 0.0, 0.0)
