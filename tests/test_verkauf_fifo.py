"""Verkauf bei mehreren Kauflosen desselben Tickers: kein stilles Kürzen, richtiges Kauflos, FIFO über Lose."""
import threading
from pathlib import Path

import pytest

from find_stocks import db, portfolio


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


@pytest.mark.parametrize("menge", [None, 5])
def test_gleichzeitiger_verkauf_bucht_nur_einmal(home, monkeypatch, menge):
    """Doppelklick oder zwei Geräte: Beide Anfragen haben das Kauflos schon gelesen, gutgeschrieben wird einmal."""
    conn = db.connect()
    portfolio.create_profile(conn, "P", 5000, "tr", "bestpreis")
    pos = portfolio.buy(conn, "P", "SAP.DE", 10.123456, 100.0, stop=90)
    portfolio.buy(conn, "P", "ALV.DE", 1, 100.0, stop=90)
    portfolio.sell(conn, "P", "ALV.DE", 100.0)          # Steuerjahr angelegt
    cash = portfolio.get_profile(conn, "P")["cash"]
    beide_gelesen, buchen, ergebnis = threading.Barrier(2), portfolio._sell_lot, []

    def warten(*a, **k):
        beide_gelesen.wait(10)
        return buchen(*a, **k)

    monkeypatch.setattr(portfolio, "_sell_lot", warten)

    def verkaufen():
        c = db.connect()   # je Thread eine Verbindung, wie im Webserver
        try:
            ergebnis.append(portfolio.sell(c, "P", "SAP.DE", 100.0, shares=menge, position_id=pos["id"]))
        except portfolio.ProfileError as exc:
            ergebnis.append(exc)
        finally:
            c.close()

    threads = [threading.Thread(target=verkaufen) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    ok = [r for r in ergebnis if isinstance(r, dict)]
    abgelehnt = [r for r in ergebnis if isinstance(r, portfolio.ProfileError)]
    assert len(ok) == 1 and len(abgelehnt) == 1 and "gerade schon verkauft" in str(abgelehnt[0])
    assert portfolio.get_profile(conn, "P")["cash"] == pytest.approx(cash + ok[0]["cash_back"] - ok[0]["tax"])
    assert conn.execute("SELECT COUNT(*) FROM trades WHERE ticker='SAP.DE' AND action='verkauf'").fetchone()[0] == 1
    conn.close()


def test_app_schickt_dieselbe_buchung_nicht_doppelt():
    """Teilverkauf: Ein zweiter Klick, solange der erste läuft, wäre auf dem Server ein gültiger zweiter Verkauf."""
    js = (Path(portfolio.__file__).parent / "web" / "static" / "app.js").read_text(encoding="utf-8")
    api = js[js.index("function api(path"):js.index("async function apiFetch(")]
    assert "PENDING_POSTS.has(key)" in api and "return PENDING_POSTS.get(key)" in api
    assert js.count("fetch(path,") == 1   # kein zweiter Weg an der Sperre vorbei


def test_fifo_nach_kaufdatum_nicht_nach_eintragung(conn):
    """Ein nachgetragener älterer Kauf wird zuerst verkauft (§ 20 Abs. 4 Satz 7 EStG)."""
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    neu = portfolio.buy(conn, "P", "SAP.DE", 5, 180.0, stop=90, on="2026-06-01")
    alt = portfolio.buy(conn, "P", "SAP.DE", 5, 80.0, stop=70, on="2025-01-02")
    assert portfolio.find_position(conn, "P", "SAP.DE")["id"] == alt["id"]
    r = portfolio.sell(conn, "P", "SAP.DE", 200.0, shares=5, fee=0.0)
    assert r["net_before_tax"] == pytest.approx(5 * 120 - alt["entry_fee"])
    assert [p["id"] for p in portfolio.open_positions(conn, "P")] == [neu["id"]]


@pytest.mark.parametrize("kurs", [-50.0, float("nan"), float("inf")])
def test_verkauf_nur_zu_einem_echten_kurs(conn, kurs):
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "SAP.DE", 5, 80.0, stop=70)
    with pytest.raises(portfolio.ProfileError):
        portfolio.sell(conn, "P", "SAP.DE", kurs)
    assert portfolio.sell(conn, "P", "SAP.DE", 0.0)["value"] == 0   # wertlos ausgebucht bleibt möglich
