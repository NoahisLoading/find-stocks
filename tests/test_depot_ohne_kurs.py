"""Depot: Positionen ohne prüfbaren Kurs. Kein erfundener Wert, kein „Keine Regel ausgelöst“, solange nichts geprüft wurde."""
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from find_stocks import data, db, portfolio, scanner
from find_stocks.web import server
from tests.conftest import make_prices
from tests.test_integration import seed_universe

APP = (Path(server.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")


def aktie(conn, tk, cur="EUR", markt="de", tage=500, schluss=100.0, letzter=None):
    conn.execute("INSERT INTO securities VALUES (?,?,?,?,?,?,?)", (tk, tk, markt, cur, "Energie", "x", "2026-01-01"))
    if tage:
        df = make_prices(tage, vol=0.01, seed=3)
        f = schluss / df["Close"].iloc[-1]
        df[["Open", "High", "Low", "Close"]] *= f
        df.index = pd.bdate_range(end=letzter or date.today(), periods=tage)
        data.store_prices(conn, tk, df)


@pytest.fixture
def depot(home):
    conn = db.connect()
    conn.executescript(server.ALERTS_SCHEMA)
    seed_universe(conn, 3)
    aktie(conn, "EURUSD=X", "USD", "fx", schluss=1.10)
    aktie(conn, "EURGBP=X", "GBP", "fx", schluss=0.855)
    portfolio.create_profile(conn, "P", 50_000, "tr", "bestpreis")
    yield conn
    conn.close()


def kauf(conn, tk, stueck, kurs, stop, cur="EUR", fx=1.0, **kw):
    portfolio.buy(conn, "P", tk, stueck, kurs, stop=stop, currency=cur, fx=fx, horizon="mittel", **kw)
    return next(p for p in server.positions_payload(conn, "P") if p["ticker"] == tk)


def test_ohne_kurs_kein_wert_statt_pence_als_euro(depot):
    """Früher: 100 Stück × 3.836 Pence = 383.600 € „Wert jetzt“ und +379.000 € Gewinn."""
    aktie(depot, "BBB.L", "GBp", "uk", tage=0)
    p = kauf(depot, "BBB.L", 100, 3836.0, 3510.0, "GBp", 0.0117)
    assert (p["price"], p["value_eur"], p["pnl_pct"]) == (None, None, None)
    assert p["data_issue"] == "keine Kursdaten gespeichert"
    assert p["reason"].startswith("Nicht geprüft") and p["warnings"][0].startswith("Stop nicht geprüft")


def test_boersenneuling_unter_dem_stop_wird_gemeldet(depot):
    """Unter 260 Kurstagen blieb der Stop ungeprüft: „keine Regel ausgelöst“, obwohl der Kurs darunter lag."""
    aktie(depot, "NEU", "USD", "us", tage=200, schluss=90.0)
    # Kauf am Tag der letzten Kerze: am Wochenende gekauft, gäbe es noch keinen neuen Kurs zum Prüfen
    p = kauf(depot, "NEU", 10, 100.0, 95.0, "USD", 0.91, on=pd.bdate_range(end=date.today(), periods=1)[0].date().isoformat())
    assert p["action"] == "verkaufen" and p["reason"] == "Stop bei 95.00 erreicht" and p["preview"]
    assert p["value_eur"] == pytest.approx(10 * 90 / 1.10) and p["data_issue"] is None


@pytest.mark.parametrize("tage", [1, 2, 30, 259])
def test_kurze_historie_sagt_was_nicht_geprueft_ist(depot, tage):
    aktie(depot, "NEU", "USD", "us", tage=tage, schluss=99.0)
    p = kauf(depot, "NEU", 10, 100.0, 50.0, "USD", 0.91)
    assert p["action"] == "halten" and f"Nur der Stop ist geprüft: {tage} Kurstage gespeichert" in " ".join(p["warnings"])
    assert p["price"] == pytest.approx(99.0) and p["new_stop"] is None


def test_alter_kurs_zaehlt_ueberall_gleich(depot):
    """Kurs älter als 10 Tage: Übersicht, Limits und Steuer rechneten mit dem Einstand, ein Verlust verschwand."""
    aktie(depot, "ALT.DE", schluss=30.0, letzter=date.today() - timedelta(days=40))
    p = kauf(depot, "ALT.DE", 50, 50.0, 20.0)
    assert p["value_eur"] == pytest.approx(1500) and "veraltet" in p["data_issue"]
    assert server.overview(depot, "P")["invested"] == pytest.approx(1500)
    assert list(scanner._values(depot, portfolio.open_positions(depot, "P")).values()) == [pytest.approx(1500)]
    assert server.tax_payload(depot, "P")["positions"][0]["value"] == pytest.approx(1500)


def test_alter_kurs_wird_gemeldet_guter_nicht(depot):
    aktie(depot, "ALT.DE", letzter=date.today() - timedelta(days=40))
    alt = kauf(depot, "ALT.DE", 10, 90.0, 50.0)
    gut = kauf(depot, "T02.DE", 1, 1000.0, 1.0)
    assert "veraltet" in alt["data_issue"] and alt["value_eur"] == pytest.approx(1000.0)
    assert gut["data_issue"] is None and gut["value_eur"] == pytest.approx(gut["price"])


def test_short_wert_steigt_wenn_der_kurs_faellt(depot):
    """Wert wie in der Übersicht (Einsatz + Ergebnis). Früher Stück × Kurs: Gewinn von 20 % als −200 € gezeigt."""
    aktie(depot, "T90.DE", schluss=80.0)
    p = kauf(depot, "T90.DE", 10, 100.0, 110.0, side="short")
    assert p["pnl_pct"] == pytest.approx(20.0, abs=0.01) and p["value_eur"] == pytest.approx(1200.0)


def test_app_zeigt_nicht_geprueft():
    assert 'if (p.data_issue) return status("Nicht geprüft", "orange");' in APP
    assert "ohne Kurs, mit dem Einstand gerechnet" in APP and "esc(x.data_issue)" in APP
    assert 'id="h-ungeprueft"' in APP     # Karte „Zu tun“ sagt sonst „nichts offen“
