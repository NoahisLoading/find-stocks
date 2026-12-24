"""Der ganze Tageslauf am Stück (server.daily_job), nur die Netzabrufe sind ersetzt.

Alle anderen Tests prüfen einzelne Schritte und ersetzen den Lauf selbst. Hier zählt, dass die Schritte richtig
verdrahtet sind: Stop-Hinweis, Nachziehen, neue Signale, Schattenprotokoll, Push, und dass ein Ausfall die übrigen
Schritte nicht stoppt."""
import socket
import sys
from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from find_stocks import (analystendepot, buffett, data, einordnung, faktorrotation, gewinnwachstum, hebeltrend,
                         macro_eu, portfolio, push, regeln, sectors, trendfolge)
from find_stocks import kandidatenpruefung as kp
from find_stocks import markets as markets_mod
from find_stocks.ertragsdaten import AbrufFehler
from find_stocks.web import server, signale_oeffentlich, snapshot
from tests.test_integration import seed_universe

HALTER, STOPPER, ETF = "T21.DE", "T10.DE", "ETF.DE"


def _netz_aus(*_a, **_k):
    raise OSError("Test ohne Netz")


class _Ticker:
    """yfinance ohne Netz: keine Splits und Dividenden, alles andere fällt aus."""

    def __init__(self, ticker):
        self.splits = self.dividends = pd.Series(dtype=float)

    def __getattr__(self, name):
        raise OSError(f"Yahoo nicht erreichbar ({name})")


@pytest.fixture
def lauf(home, monkeypatch):
    """Datenbank mit synthetischem Markt, Profil P mit drei Positionen und ein Protokoll der ersetzten Abrufe."""
    monkeypatch.delenv("FIND_STOCKS_MODE", raising=False)
    monkeypatch.setattr(server, "STATE", server.State())
    monkeypatch.setattr(socket, "getaddrinfo", _netz_aus)
    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=_Ticker, download=_netz_aus))
    monkeypatch.setattr(server, "warm_up", lambda: None)
    monkeypatch.setattr(server, "_warm_views", lambda *_a: None)
    rufe = SimpleNamespace(kurse=[], push=[], schritte=[], snapshot=[])
    monkeypatch.setattr(data, "update", lambda conn, tickers, **_k: rufe.kurse.extend(tickers) or dict.fromkeys(tickers, 1))
    monkeypatch.setattr(macro_eu, "update", lambda *_a, **_k: {})
    monkeypatch.setattr(sectors, "update", lambda *_a, **_k: 0)
    for modul in (trendfolge, faktorrotation, hebeltrend, analystendepot, einordnung):
        monkeypatch.setattr(modul, "tageslauf", lambda *_a, _n=modul.__name__, **_k: rufe.schritte.append(_n))
    monkeypatch.setattr(buffett, "refresh", lambda *_a, **_k: rufe.schritte.append("buffett"))
    monkeypatch.setattr(gewinnwachstum, "tageslauf", _netz_aus)     # ein Schritt fällt aus, der Rest muss laufen
    monkeypatch.setattr(snapshot, "write", lambda conn, scans, weekly=None: rufe.snapshot.append(scans))
    monkeypatch.setattr(snapshot, "write_public", lambda conn, scans: rufe.snapshot.append(scans))
    monkeypatch.setattr(push, "_sender", lambda _srv, nutzlast: rufe.push.append(nutzlast))

    def gedrosselt(_ticker, _teil):
        raise AbrufFehler("Yahoo drosselt (Test)", gedrosselt=True)
    lade = kp.ertragsdaten.lade
    monkeypatch.setattr(kp.ertragsdaten, "lade", lambda conn, tks, quelle=None, **kw: lade(conn, tks, quelle=gedrosselt,
                                                                                          pause=0))
    conn = server._conn()
    seed_universe(conn)
    heute = date.today().isoformat()
    server._kv_set(conn, "universe_refreshed", heute)
    server._kv_set(conn, "signal_history_markets", ",".join(sorted(markets_mod.signal_keys())))
    server._kv_set(conn, "vergleichsreihen", ",".join(markets_mod.etf_tickers()))
    push.update(conn, {"topic": "nur-fuer-den-test"})
    portfolio.create_profile(conn, "P", 50_000, "tr", "bestpreis")
    regeln.save(conn, "P", {**regeln.EMPTY, "nachziehen": True})
    conn.execute("INSERT INTO securities (ticker, name, market, currency) VALUES (?, 'Welt-ETF', 'de', 'EUR')", (ETF,))
    halter = data.load_prices(conn, HALTER)
    data.store_prices(conn, ETF, halter)
    tag, kurs = halter.index[-30].strftime("%Y-%m-%d"), float(halter["Close"].iloc[-30])
    portfolio.buy(conn, "P", HALTER, 5, kurs, horizon="swing", stop=round(kurs * 0.5, 2), k=2.5, on=tag, currency="EUR")
    tief = float(data.load_prices(conn, STOPPER)["Low"].iloc[-1])
    portfolio.buy(conn, "P", STOPPER, 5, tief * 1.1, horizon="mittel", stop=tief, on=tag, currency="EUR")   # genau berührt
    portfolio.buy(conn, "P", ETF, 5, kurs, horizon="mittel", on=tag, currency="EUR")
    yield conn, rufe
    conn.close()


def _hinweise(conn, kind):
    return [dict(r) for r in conn.execute("SELECT * FROM alerts WHERE kind=? ORDER BY id", (kind,))]


def test_tageslauf_von_kursen_bis_protokoll(lauf, capfd):
    conn, rufe = lauf
    server.daily_job()
    job = server.STATE.job
    assert job["error"] is None and job["running"] is False and job["step"] == "fertig"
    assert {HALTER, STOPPER, ETF, "^GDAXI", data.FX_TICKER} <= set(rufe.kurse)      # Depot, Index und Devisen

    # Stop genau berührt: ein Verkaufshinweis, auch aufs Handy. Der ETF ohne Stop bekommt keinen.
    assert [(a["ticker"], a["level"]) for a in _hinweise(conn, "verkauf")] == [(STOPPER, "sell")]
    assert any(STOPPER in str(n) for n in rufe.push)
    # Nachziehen: Stop in der Datenbank nur nach oben, Hinweis zum Anpassen beim Broker
    pos = {p["ticker"]: p for p in portfolio.open_positions(conn, "P")}
    assert pos[HALTER]["stop"] > pos[HALTER]["initial_stop"] and pos[ETF]["stop"] is None
    assert [a["ticker"] for a in _hinweise(conn, "stop")] == [HALTER]
    assert len(pos) == 3      # die App verkauft nichts selbst

    # Neue Signale: genau die Kandidaten, die die Regel erfüllen und nicht schon im Depot liegen
    cands = server.STATE.scans["P"]["cands"]
    assert cands, "Der synthetische Markt soll Signale liefern"
    neu = {c["ticker"] for c in cands if signale_oeffentlich.rule_ok(c)} - set(pos)
    assert neu and {a["ticker"] for a in _hinweise(conn, "signal")} == neu

    # Schattenprotokoll: alle ungesperrten Long-Signale von heute, bei gedrosseltem Yahoo ehrlich „keine Daten“
    zeilen = kp.protokoll(conn)
    erwartet = {(c["ticker"], c["setup"], c["horizon"]) for c in cands if c["side"] == "long" and not kp._gesperrt(c)}
    assert erwartet and {(z["ticker"], z["setup"], z["horizon"]) for z in zeilen} == erwartet
    assert {z["as_of_date"] for z in zeilen} == {date.today().isoformat()}
    assert {z["ertrag"] for z in zeilen} == {"keine Daten"}
    assert all("eps_surprise_pct" in z["data_gaps"] for z in zeilen)

    # Gewinnwachstum ist ausgefallen: die späteren Schritte liefen trotzdem, der Lauf gilt als erledigt
    assert len(rufe.schritte) == 6 and len(rufe.snapshot) == 2
    assert "Test ohne Netz" in capfd.readouterr().err
    assert server._kv_get(conn, "last_auto")[:10] == date.today().isoformat()


def test_zweiter_lauf_am_selben_tag_meldet_und_protokolliert_nichts_doppelt(lauf):
    conn, rufe = lauf
    server.daily_job()
    vorher = conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
    protokoll, stop = kp.protokoll(conn), portfolio.open_positions(conn, "P")
    rufe.push.clear()
    server.daily_job()
    assert server.STATE.job["error"] is None
    assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == vorher
    assert kp.protokoll(conn) == protokoll
    assert [p["stop"] for p in portfolio.open_positions(conn, "P")] == [p["stop"] for p in stop]
    assert not any(STOPPER in str(n) for n in rufe.push)


def test_kursabruf_faellt_aus_lauf_gilt_als_gescheitert(lauf, monkeypatch):
    """Kein Haken an einem Tag ohne Kurse: Fehler steht im Job, last_auto bleibt leer, der Planer versucht es erneut."""
    conn, _ = lauf
    monkeypatch.setattr(data, "update", _netz_aus)
    server.daily_job()
    assert "Test ohne Netz" in server.STATE.job["error"] and server.STATE.job["running"] is False
    assert not server._kv_get(conn, "last_auto")
    assert not _hinweise(conn, "verkauf") and not kp.protokoll(conn)
