"""Ansichten der App: überall Namen statt nur Kürzel, deutsche Länder, einzelne Hinweise abhaken, gemeinsame Begriffe."""
import re
from pathlib import Path

import pytest

from find_stocks import config, data, portfolio, rules
from find_stocks.web import kernplan, market, server, signale_oeffentlich
from tests.conftest import make_prices
from tests.test_web import _get, _post

STATIC = Path(__file__).resolve().parent.parent / "find_stocks" / "web" / "static"
APP = (STATIC / "app.js").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")


@pytest.fixture
def app(home):
    """Laufender Server auf eigener Datenbank, liefert (Port, Verbindung)."""
    import threading
    from http.server import ThreadingHTTPServer
    conn = server._conn()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1], conn
    httpd.shutdown()
    httpd.server_close()


def test_anzeige_name_nimmt_die_sparplan_liste_wenn_nur_das_kuerzel_gespeichert_ist():
    etf = config.settings()["savings"]["etfs"][0]
    assert market.anzeige_name("Siemens AG", "SIE.DE") == "Siemens AG"
    assert market.anzeige_name(etf["ticker"], etf["ticker"]) == etf["name"]
    assert market.anzeige_name(None, etf["ticker"]) == etf["name"]
    assert market.anzeige_name(None, "UNBEKANNT") == "UNBEKANNT"   # nie leer


def test_mit_namen_ergaenzt_zeilen_und_vertraegt_eine_leere_liste(conn):
    conn.execute("INSERT INTO securities (ticker, name, market, currency) VALUES ('SIE.DE', 'Siemens AG', 'de', 'EUR')")
    assert server.mit_namen(conn, []) == []
    rows = server.mit_namen(conn, [{"ticker": "SIE.DE"}, {"ticker": "NEU.DE"}, {"ticker": "ALT.DE", "name": "Alt AG"}])
    assert [r["name"] for r in rows] == ["Siemens AG", "NEU.DE", "Alt AG"]


def test_einzahlung_und_verteilung_nennen_den_namen(app):
    port, conn = app
    portfolio.create_profile(conn, "P", 5000, "tr", "bestpreis")
    conn.execute("INSERT INTO securities (ticker, name, market, currency) VALUES ('SIE.DE', 'Siemens AG', 'de', 'EUR')")
    data.store_prices(conn, "SIE.DE", make_prices(60, vol=0, start=100))
    portfolio.buy(conn, "P", "SIE.DE", 5, 100, stop=90)
    conn.commit()
    assert [p["name"] for p in _get(port, "/api/kernplan?profil=P")["deposit_positions"]] == ["Siemens AG"]
    risiko = _get(port, "/api/risk?profil=P")
    assert [p["name"] for p in risiko["positions"]] == ["Siemens AG"]
    # Die Grenzen kommen als Zahlen, die App setzt den Satz selbst
    assert risiko["limits_detail"]["max_positions"] >= 1 and risiko["limits_detail"]["level"] in ("bull_calm", "bull_nervous", "bear")


def test_ein_einzelner_hinweis_laesst_sich_abhaken(app):
    port, conn = app
    for name in ("P", "Q"):
        portfolio.create_profile(conn, name, 1000, "tr", "bestpreis")
    for titel, profil in (("eins", "P"), ("zwei", "P"), ("allgemein", None), ("fremd", "Q")):
        server.add_alert(conn, "test", titel, profile=profil, quiet=True)
    ids = {r["title"]: r["id"] for r in conn.execute("SELECT id, title FROM alerts")}
    offen = lambda: {r["title"] for r in conn.execute("SELECT title FROM alerts WHERE seen=0")}
    _post(port, "/api/alerts/seen", {"profil": "P", "id": ids["eins"]})
    assert offen() == {"zwei", "allgemein", "fremd"}
    _post(port, "/api/alerts/seen", {"profil": "P", "id": ids["fremd"]})   # Hinweis eines anderen Profils bleibt
    assert offen() == {"zwei", "allgemein", "fremd"}
    _post(port, "/api/alerts/seen", {"profil": "P"})
    assert offen() == {"fremd"}


def test_signale_nennen_das_land_auf_deutsch():
    assert signale_oeffentlich.public({"ticker": "X", "country": "Germany"})["country"] == "Deutschland"
    assert signale_oeffentlich.public({"ticker": "X", "country": "Atlantis"})["country"] == "Atlantis"
    assert signale_oeffentlich.public({"ticker": "X"})["country"] is None


def test_app_nutzt_ein_wort_je_sache():
    """Eine Sache heißt auf allen Seiten gleich; die alten Wörter stehen höchstens noch in Code-Namen."""
    texte = "\n".join(re.sub(r"^\s*//.*|/\*.*?\*/|\s//\s.*", "", z) for z in APP.splitlines())
    for alt in ("Marktampel", "Makro-Ampel", "ETF-Kern", "Aktien-Ideen › Auswertung", "Depot › Aktivität", "Screener ›"):
        assert alt not in texte, alt
    assert '["aktivitaet", "Buchungen"]' in APP and '["lernen", "Regeltests"]' in APP


def test_gruen_und_rot_nur_fuer_gewinn_und_verlust():
    """AGENTS.md: Schalter, Etiketten und Hinweise bleiben neutral, Warnungen sind orange."""
    for auswahl in (".sw", ".tag", ".warn-line", ".opt-row"):
        for regel in re.findall(rf"(?m)^{re.escape(auswahl)}[^{{\n]*{{[^}}]*}}", CSS):
            assert not re.search(r"var\(--(green|red|up|down)\)", regel), regel


def test_einstellungen_haben_vier_unterteile():
    block = APP.split("const EINST = ")[1].split(";\n")[0]
    assert re.findall(r'\["(\w+)", "[^"]+"\]', block) == ["profil", "regeln", "push", "app"]


def test_gruppensummen_laufen_mit_den_live_kursen_mit():
    """Oben im Depot lief die Summe live mit, in der Kopfzeile der Tabelle darunter stand der alte Wert."""
    live = APP.split("function applyLiveQuotes")[1].split("\nfunction ")[0]
    assert "[data-live-gruppe]" in live and "gruppenWert(" in live
    assert APP.count('data-live-gruppe="${art}"') == 1


def test_gold_zaehlt_ueberall_zur_etf_basis_gehebelte_etcs_nicht(conn):
    """Früher zählte Gold in der Depot-Tabelle zur ETF-Basis, unter Heute und Planen aber zu den Einzelaktien."""
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    for tk, name in (("4GLD.DE", "Xetra-Gold"), ("3GOL.L", "WisdomTree Gold 3x Daily Leveraged")):
        conn.execute("INSERT INTO securities (ticker, name, market, currency) VALUES (?, ?, 'de', 'EUR')", (tk, name))
        data.store_prices(conn, tk, make_prices(60, vol=0, start=100))
        portfolio.buy(conn, "P", tk, 10, 100, stop=None if tk == "4GLD.DE" else 80, instrument="etc")
    prof = portfolio.get_profile(conn, "P")
    now = kernplan.current_state(conn, prof, {"value": 0.0})
    assert now["core"] == pytest.approx(1000) and now["screener"] == pytest.approx(prof["cash"] + 1000)
    assert rules.zur_basis("etf", "EUNL.DE") and rules.zur_basis("fonds", "X.DE") and not rules.zur_basis("aktie", "SAP.DE")
    assert rules.zur_basis("etc", "4GLD.DE") and not rules.is_leveraged("4GLD.DE", None)   # Xetra-Gold auch ohne Namen
    assert rules.is_leveraged("3GOL.L", None) and not rules.zur_basis("etc", "3GOL.L")
    assert not rules.is_fund_instrument("etc")   # die Steuer rechnet Gold weiter nicht als Fonds
    assert 'p.instrument === "etc" && p.role !== "hebel"' in APP   # dieselbe Regel in der Depot-Tabelle
