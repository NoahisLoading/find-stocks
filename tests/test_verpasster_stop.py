"""Stop an einem Tag gerissen, an dem weder Tageslauf noch Stop-Wächter lief, und danach wieder darüber."""
from datetime import date, timedelta

import pandas as pd
import pytest

from find_stocks import corporate, data, portfolio, push, scanner
from find_stocks.exits import STOP_RUECKBLICK, stop_gilt_seit, verpasster_stop
from find_stocks.web import server


def kurse(tiefs, ende="2026-12-23"):
    idx = pd.bdate_range(end=ende, periods=len(tiefs))
    return pd.DataFrame({"Open": 48.0, "High": 50.0, "Low": tiefs, "Close": 49.0, "Volume": 1e6}, index=idx)


def pos(df, **kw):
    return {"side": "long", "entry_date": str(df.index[0].date()), "stop": 45.48, "initial_stop": 45.48, "stop_since": None, **kw}


def test_tief_an_einem_verpassten_tag_wird_gefunden():
    df = kurse([48, 47, 47, 45.25, 47, 48])
    assert verpasster_stop(pos(df), df) == (df.index[3], 45.25)


@pytest.mark.parametrize("tiefs", [[48, 47, 47, 47, 45.0], [45.0, 47, 47, 47, 48], [48, 47, 45.49, 47, 48], [45.0]])
def test_letzte_kerze_einstiegstag_und_knapp_darueber_zaehlen_nicht(tiefs):
    df = kurse(tiefs)   # letzte Kerze prüft check_position; am Einstiegstag kann das Tief vor dem Kauf gelegen haben
    assert verpasster_stop(pos(df), df) is None


def test_genau_am_stop_zaehlt():
    df = kurse([48, 47, 45.48, 47])
    assert verpasster_stop(pos(df), df)[0] == df.index[2]


def test_nur_tage_an_denen_dieser_stop_galt():
    df = kurse([48, 47, 45.25, 47, 45.3, 48])
    assert verpasster_stop(pos(df, stop_since=str(df.index[2].date())), df)[0] == df.index[4]
    assert verpasster_stop(pos(df, stop_since=str(df.index[4].date())), df) is None
    assert verpasster_stop(pos(df, initial_stop=44.0), df) is None   # nachgezogen, Tag unbekannt: keine Behauptung
    assert stop_gilt_seit(pos(df, initial_stop=44.0)) is None
    assert verpasster_stop(pos(df, stop=None), df) is None


def test_bereinigte_dividende_ist_kein_gerissener_stop():
    df = kurse([48, 47, 45.40, 47, 48])   # gehandelt 45,60, danach 0,20 Dividende abgeschlagen
    ex = str(df.index[3].date())
    assert verpasster_stop(pos(df), df) and verpasster_stop(pos(df), df, {ex: 0.20}) is None
    assert verpasster_stop(pos(df), df, {str(df.index[1].date()): 0.20})   # Ex-Tag davor ändert nichts


def test_short_und_rueckblick():
    df = kurse([48] * 6)
    df.loc[df.index[3], "High"] = 55.0
    assert verpasster_stop(pos(df, side="short", stop=54.0, initial_stop=54.0), df) == (df.index[3], 55.0)
    alt = kurse([48, 45.0] + [48] * (STOP_RUECKBLICK + 1))
    assert verpasster_stop(pos(alt), alt) is None


@pytest.fixture
def depot(conn):
    """Kauf vor zwei Wochen, Stop vor vier Handelstagen berührt, seither darüber."""
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=300)
    df = pd.DataFrame({"Open": 48.0, "High": 50.0, "Low": 47.5, "Close": 49.0, "Volume": 1e6}, index=idx)
    df.loc[idx[-5], "Low"] = 45.25
    data.store_prices(conn, "AAA.DE", df)
    p = portfolio.buy(conn, "P", "AAA.DE", 10, 49.0, horizon="mittel", setup="momentum_trend", stop=45.48, currency="EUR", fx=1.0,
                      on=str(idx[-12].date()))
    conn.execute("UPDATE positions SET stop_since=NULL")   # Bestand vor Einführung der Spalte
    conn.commit()
    return conn, p, idx


def _hinweise(conn):
    return [w for w in scanner.check(conn, "P", apply_stops=False)[0].warnings if w.startswith(scanner.MISSED_STOP_PREFIX)]


def test_position_zeigt_den_verpassten_stop(depot):
    conn, p, idx = depot
    c = scanner.check(conn, "P", apply_stops=False)[0]
    assert all(a.action != "verkaufen" or not a.reason.startswith("Stop") for a in c.actions)   # Aktion bleibt, nur Hinweis
    assert len(_hinweise(conn)) == 1
    assert f"{idx[-5]:%d.%m.%Y} erreicht: Tief 45,25, Stop 45,48 EUR" in _hinweise(conn)[0]


def test_dividende_aus_dem_depot_wird_zurueckgerechnet(depot):
    conn, p, idx = depot
    corporate.ensure_schema(conn)
    conn.execute("INSERT INTO corp_actions (position_id, kind, day, value, created) VALUES (?,?,?,?,?)",
                 (p["id"], "dividende", str(idx[-3].date()), 0.5, "x"))
    assert _hinweise(conn) == []


def test_neuer_stop_gilt_erst_ab_heute(depot):
    conn, p, _ = depot
    portfolio.update_stop(conn, p["id"], 45.48)   # unverändert: Hinweis bleibt
    assert len(_hinweise(conn)) == 1
    portfolio.update_stop(conn, p["id"], 47.8)    # nachgezogen: ältere Tiefs von 47,5 lagen nie unter einem gültigen Stop
    r = conn.execute("SELECT stop, stop_since FROM positions").fetchone()
    assert (r["stop"], r["stop_since"]) == (47.8, date.today().isoformat())
    assert _hinweise(conn) == []


def test_kauf_nachgetragen_gilt_ab_dem_eintrag(conn):
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    alt = (date.today() - timedelta(days=30)).isoformat()
    p = portfolio.buy(conn, "P", "AAA.DE", 10, 49.0, stop=45.48, currency="EUR", fx=1.0, on=alt)
    assert p["entry_date"] == alt and p["stop_since"] == date.today().isoformat()


def test_meldung_kommt_einmal_und_erinnert_einmal(depot, monkeypatch):
    conn, p, _ = depot
    conn.executescript(server.ALERTS_SCHEMA)
    ereignis = iter(["neu", "still", "erinnern", "still"])
    gepusht = []
    monkeypatch.setattr(push, "stop_event", lambda *a, **k: next(ereignis))
    monkeypatch.setattr(push, "notify", lambda c, kind, title, detail, *a: gepusht.append((title, detail)))
    text = _hinweise(conn)[0]
    for tag in range(4):   # vier Tagesläufe
        server.missed_stop_alert(conn, "P", {**p, "ticker": "AAA.DE"}, text)
        conn.execute("UPDATE alerts SET created=?", (f"2026-01-0{tag + 1}T22:00:00",))
    assert len(gepusht) == 2 and gepusht[0][0].startswith("AAA.DE: Stop war am") and gepusht[1][1].startswith("Erinnerung")
    assert conn.execute("SELECT COUNT(*) AS n FROM alerts").fetchone()["n"] == 2
