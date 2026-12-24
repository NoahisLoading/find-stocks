"""Signalseite, Suche und Watchlist sagen, von wann die Kurse sind. Alte Kurse stehen nie unmarkiert unter „Heute“."""
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from find_stocks import data, db, portfolio
from find_stocks.web import extras, signale_oeffentlich
from tests.conftest import make_prices
from tests.test_integration import seed_universe

APP = (Path(extras.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
MI = date(2026, 12, 9)   # Mittwoch ohne Feiertage davor


def scan(*tage, zeit="2026-12-09T22:41:00"):
    return {"time": zeit, "cands": [{"ticker": f"A{i}", "bar_date": t} for i, t in enumerate(tage)], "info": {}}


def test_datenstand_altert_auch_wenn_der_scan_im_speicher_bleibt():
    s = scan("2026-12-08", "2026-12-09")
    assert signale_oeffentlich.datenstand(s, MI) == {"von": "2026-12-08", "bis": "2026-12-09", "alt": False}
    # Tageslauf fällt eine Woche aus: derselbe Scan, dieselbe (leere) Datenwarnung, aber veraltet
    assert signale_oeffentlich.datenstand(s, MI + timedelta(days=7))["alt"] is True


@pytest.mark.parametrize("letzter,heute,alt", [
    ("2026-12-23", "2026-12-28", False), ("2026-12-30", "2027-01-04", False), ("2027-03-25", "2027-03-31", False),
    ("2026-12-23", "2026-12-31", True), ("2026-12-09", "2026-12-14", True), ("2026-12-09", "2026-12-11", False)])
def test_feiertage_machen_kurse_nicht_alt(letzter, heute, alt):
    """Schlusskurs vom 23. 12. (Xetra) ist am 28. 12. der neueste, den es geben kann."""
    assert data.quote_is_stale(date.fromisoformat(letzter), date.fromisoformat(heute)) is alt


def test_datenstand_ohne_signale_und_ohne_datum():
    assert signale_oeffentlich.datenstand(scan(), MI) == {"von": None, "bis": None, "alt": False}
    assert signale_oeffentlich.datenstand(scan(), MI + timedelta(days=7))["alt"] is True   # Scanzeit zählt
    assert signale_oeffentlich.datenstand({"cands": [{"bar_date": ""}]}, MI)["alt"] is False


def test_public_scan_liefert_den_stand():
    assert signale_oeffentlich.public_scan(scan("2026-01-05"))["stand"]["alt"] is True


def test_watchlist_nennt_alten_kurs_und_laesst_heute_leer(home):
    conn = db.connect()
    seed_universe(conn, 3)
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    conn.execute("INSERT INTO securities VALUES ('ALT.DE','Alt','de','EUR','Tech','x','2026-01-01')")
    df = make_prices(300, vol=0.02, seed=4)
    letzter = pd.bdate_range(end=date.today() - timedelta(days=40), periods=300)
    df.index = letzter
    data.store_prices(conn, "ALT.DE", df)
    for tk in ("ALT.DE", "T02.DE"):
        extras.watch_add(conn, "P", tk)
    w = {x["ticker"]: x for x in extras.watch_payload(conn, "P", None)}
    assert w["ALT.DE"]["price_stale"] and w["ALT.DE"]["price_date"] == letzter[-1].date().isoformat()
    assert w["ALT.DE"]["change_pct"] is None and w["ALT.DE"]["price"] is not None
    assert not w["T02.DE"]["price_stale"] and w["T02.DE"]["change_pct"] is not None
    conn.close()


def test_app_zeigt_stand_und_stuerzt_ohne_standard_scan_nicht_ab():
    assert "list.innerHTML = signalStand(scan)" in APP and "function signalStand" in APP
    karte = APP.split("function signalRow")[1].split("\nfunction ")[0]
    assert "S.scan" not in karte   # bei gewähltem Horizont ist S.scan oft leer: „Scan fehlgeschlagen: Cannot read …“
    assert 'data-l="Kurs">${num(c.price)}' in karte and 'data-l="Stop">${num(c.stop)}' in karte
    assert 'S.scan ? "Kein aktuelles Signal" : "Signale noch nicht geladen"' in APP
    assert APP.count("${kursAlt(w)}") == 2
