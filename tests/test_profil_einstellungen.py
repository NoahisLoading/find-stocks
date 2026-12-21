"""Profil-Einstellungen in der App und Kauf trotz gerissener Limits (wie „find-stocks kauf --trotzdem“)."""
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from find_stocks import db, portfolio
from find_stocks.web import server
from tests.test_web import _post, _post_raw


@pytest.fixture
def app(home):
    conn = db.connect()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield conn, httpd.server_address[1]
    httpd.shutdown()
    conn.close()


def test_einstellungen_speichern(app):
    conn, port = app
    portfolio.create_profile(conn, "E", 1000, "tr", "bestpreis")
    portfolio.create_profile(conn, "F", 500, "tr", "bestpreis")
    with server.STATE.lock:
        server.STATE.scans["E"] = {"cands": []}
        server.STATE.hscans[("E", "swing")] = {"cands": []}
    p = _post(port, "/api/profile/settings", {"profil": "E", "risk": "1.5", "allow_short": False, "horizon": "swing",
                                              "max_risk_class": "hoch", "broker": "scalable", "tariff": "free",
                                              "church_tax": 0.09, "capital": 1500})
    assert (p["risk"], p["allow_short"], p["horizon"], p["max_risk_class"]) == ("1.5", 0, "swing", "hoch")
    assert (p["broker"], p["tariff"]) == ("scalable", "free")
    assert p["capital"] == 1500 and p["cash"] == pytest.approx(1500)
    assert p["church_tax"] == pytest.approx(0.09)
    assert portfolio.get_profile(conn, "F")["church_tax"] == pytest.approx(0.09)   # gilt für die Person
    with server.STATE.lock:   # Signale mit den neuen Werten neu rechnen
        assert "E" not in server.STATE.scans and ("E", "swing") not in server.STATE.hscans
    p = _post(port, "/api/profile/settings", {"profil": "E", "risk": "auto", "allow_short": True})
    assert p["risk"] == "auto" and p["allow_short"] == 1 and p["horizon"] == "swing"   # Rest bleibt


@pytest.mark.parametrize("bad", [{"risk": "12"}, {"risk": "abc"}, {"max_risk_class": "extrem"}, {"horizon": "lang"},
                                 {"church_tax": 0.05}, {"broker": "tr", "tariff": "gibtsnicht"}, {"capital": 0}])
def test_ungueltige_werte_aendern_nichts(app, bad):
    conn, port = app
    portfolio.create_profile(conn, "E", 1000, "tr", "bestpreis")
    before = portfolio.get_profile(conn, "E")
    code, r = _post_raw(port, "/api/profile/settings", {"profil": "E", "capital": 2000, "risk": "2", **bad})
    assert code == 400 and r["error"]
    assert portfolio.get_profile(conn, "E") == before


def test_startkapital_verschiebt_cash(home):
    conn = db.connect()
    portfolio.create_profile(conn, "E", 1000, "tr", "bestpreis")
    conn.execute("UPDATE profiles SET cash=200 WHERE name='E'")   # 800 € stecken in Positionen
    conn.commit()
    p = portfolio.set_capital(conn, "E", 1200)
    assert p["capital"] == 1200 and p["cash"] == pytest.approx(400)
    with pytest.raises(portfolio.ProfileError, match="negativ"):
        portfolio.set_capital(conn, "E", 700)
    assert portfolio.get_profile(conn, "E")["cash"] == pytest.approx(400)
    conn.close()


def test_kauf_trotz_limit_nur_als_bereits_ausgefuehrt(app, monkeypatch):
    from find_stocks.web import extras
    conn, port = app
    monkeypatch.setattr(extras, "buy_check", lambda *a, **k: {"block": ["Schon 3 Positionen offen."], "warn": []})
    portfolio.create_profile(conn, "L", 1000, "tr", "bestpreis")
    conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency, sector) "
                 "VALUES ('AAA','AAA','de','EUR','Industrials')")
    conn.commit()
    body = {"profil": "L", "ticker": "AAA", "shares": 1, "price": 100, "stop": 90}
    code, r = _post_raw(port, "/api/buy", body | {"confirm": True})
    assert code == 409 and r["blocked"]
    assert portfolio.open_positions(conn, "L") == []
    code, r = _post_raw(port, "/api/buy", body | {"bereits_ausgefuehrt": True})
    assert code == 200
    assert len(portfolio.open_positions(conn, "L")) == 1
    trade = conn.execute("SELECT * FROM trades WHERE profile='L'").fetchone()
    assert "Schon 3 Positionen offen." in json.dumps(dict(trade), ensure_ascii=False)
