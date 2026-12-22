"""Eingaben aus der App: Euro-Beträge mit Tausenderpunkt, klare Meldungen, Stop auf der richtigen Seite."""
import json
import re
import shutil
import subprocess
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from find_stocks import portfolio
from find_stocks.web import extras, server, stock

APP = Path(server.__file__).parent / "static" / "app.js"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FIND_STOCKS_HOME", str(tmp_path))
    return tmp_path


def _conn():
    conn = server._conn()
    portfolio.create_profile(conn, "E", 10_000, "tr", "bestpreis")
    return conn


def _js(expr: str):
    js = APP.read_text(encoding="utf-8")
    src = js[js.index("const parseDe = "):js.index("/* ---------- Depot ---------- */")]
    r = subprocess.run(["node", "-e", f"{src}; console.log(JSON.stringify({expr}))"], text=True,
                       capture_output=True, check=True, timeout=30)
    return json.loads(r.stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="node fehlt")
def test_tausenderpunkt_bei_euro_aber_nicht_bei_kursen():
    texts = ["5.000", "5000", "5.000,50", "1.000.000", "-1.000", "20.000 €", "0,5", "12.5", ""]
    assert _js(f"{json.dumps(texts)}.map(parseEur)") == [5000, 5000, 5000.5, 1_000_000, -1000, 20_000, 0.5, 12.5, None]
    assert _js('["0.913", "1.234"].map(parseDe)') == [0.913, 1.234]   # Stückzahl und Kurs: Punkt bleibt Dezimalzeichen


def test_euro_felder_nutzen_parse_eur():
    js = APP.read_text(encoding="utf-8")
    for field in ("p-cap", "ps-cap", "sp-amt", "tx-al", "tx-used", "tx-sp", "tx-gp"):
        assert f'parseEur($("#{field}").value)' in js, field
    assert not re.search(r"parseDe\((form\.elements\.amount|f\.betrag)", js)


def test_vermoegen_haengt_keine_weiteren_klick_handler_an():
    js = APP.read_text(encoding="utf-8")
    body = js[js.index("async function loadVermoegen("):js.index("async function loadRendite(")]
    assert "box.onclick" in body and 'box.addEventListener("click"' not in body


def test_parse_amount():
    assert portfolio.parse_amount("1.234,5", "Alarm") == 1234.5
    assert portfolio.parse_amount("0.5", "Alarm") == 0.5
    for bad in (None, "", "abc", "nan"):
        with pytest.raises(portfolio.ProfileError, match="Alarm: bitte eine Zahl"):
            portfolio.parse_amount(bad, "Alarm")


def test_check_stop():
    portfolio.check_stop("long", 100, 90)
    portfolio.check_stop("short", 100, 110)
    for side, stop in (("long", 100), ("long", 120), ("short", 90), ("long", -5)):
        with pytest.raises(portfolio.ProfileError):
            portfolio.check_stop(side, 100, stop)


def test_unbekanntes_kuerzel_wird_kein_sparplan(home, monkeypatch):
    conn = _conn()
    monkeypatch.setattr(stock.data, "update", lambda *a, **k: None)
    with pytest.raises(ValueError, match="Keine Kurse für GIBTSNICHT"):
        stock.plan_add(conn, "E", {"ticker": "GIBTSNICHT", "amount": 50, "rhythm": "monatlich", "start": "2026-06-01"})
    assert conn.execute("SELECT COUNT(*) FROM savings_plans").fetchone()[0] == 0


def test_alarm_mit_text_meldet_deutsch(home):
    with pytest.raises(portfolio.ProfileError, match="Alarm: bitte eine Zahl"):
        extras.watch_add(_conn(), "E", "SAP.DE", above="abc")


def test_kauf_ohne_stueckzahl_und_mit_falschem_stop(home):
    from tests.test_web import _post_raw
    conn = _conn()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port, body = srv.server_address[1], {"profil": "E", "ticker": "SAP.DE", "shares": 1, "price": 190, "stop": 170}
        assert _post_raw(port, "/api/buy", body | {"shares": None}) == (400, {"error": "Stück: bitte eine Zahl eintragen"})
        assert _post_raw(port, "/api/buy", body | {"stop": 200}) == (400, {"error": "Der Stop muss unter dem Kaufkurs liegen"})
        code, r = _post_raw(port, "/api/buy", body | {"side": "short"})
        assert code == 400 and "bei Short über" in r["error"]
        code, r = _post_raw(port, "/api/profile", {"name": "X", "capital": None})
        assert code == 400 and "Startkapital" in r["error"]
        assert not portfolio.open_positions(conn, "E")
    finally:
        srv.shutdown()
        srv.server_close()
