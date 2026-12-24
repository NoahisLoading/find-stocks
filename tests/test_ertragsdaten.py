"""Yahoo-Loader für Gewinnüberraschung, Schätzungsrevision und Free Cashflow. Ohne Netz, alle Antworten erfunden."""
import json
from datetime import date, timedelta

import pytest

from find_stocks import ertragsdaten as ed
from tests.yahoo_attrappe import (JETZT, SPAETER, HttpFehler, Quelle, YFRateLimitError, epoche, quote_summary,
                                  zeitreihe)

HEUTE = JETZT.date()


def lade(conn, tickers=("AAA",), antworten=None, jetzt=JETZT):
    q = Quelle(antworten)
    return q, ed.lade(conn, tickers, quelle=q, jetzt=jetzt, pause=0)


def eins(conn, antworten=None, ticker="AAA", as_of=HEUTE):
    lade(conn, [ticker], antworten)
    return ed.stand(conn, [ticker], as_of)[ticker]


def qs(**kw):
    ticker = kw.pop("ticker", "AAA")
    return {(ticker, "schaetzungen"): quote_summary(ticker, **kw)}


def ts(ticker="AAA", **kw):
    return {(ticker, "cashflow"): zeitreihe(ticker, **kw)}


# --- Erfolgsfall ------------------------------------------------------------------------------------------

def test_erfolg_alle_drei_kennzahlen(conn):
    e = eins(conn)
    assert e.eps_surprise_pct.wert == 10.0 and e.eps_surprise_pct.gemeldet_am == date(2026, 10, 21)
    assert e.eps_surprise_pct.stichtag == date(2026, 9, 30)
    assert e.eps_revision_90d_pct.wert == 10.0
    assert e.eps_revision_90d_pct.roh["aenderung_30_pct"] == 4.76 and e.eps_revision_90d_pct.roh["netto_30"] == 4
    assert (e.free_cashflow.wert, e.free_cashflow.waehrung, e.free_cashflow.stichtag) == (2.5e9, "USD", date(2026, 9, 30))
    assert e.luecken() == {} and e.letzter_fehler is None and e.abgerufen == JETZT
    assert e.felder() == {"eps_surprise_pct": 10.0, "eps_reported_at": date(2026, 10, 21), "eps_revision_90d_pct": 10.0,
                          "free_cashflow": 2.5e9, "free_cashflow_currency": "USD",
                          "free_cashflow_as_of": date(2026, 9, 30)}


def test_nie_geladen_ist_nicht_dasselbe_wie_kein_wert(conn):
    e = ed.stand(conn, ["AAA"], HEUTE)["AAA"]
    assert {getattr(e, f).status for f in ed.FELDER} == {"nicht geladen"}
    assert e.felder() == {} and set(e.luecken()) == set(ed.FELDER)


# --- Fehlende und unbrauchbare Felder ---------------------------------------------------------------------

def test_fehlende_felder_betreffen_nur_ihre_kennzahl(conn):
    e = eins(conn, qs(quartale=[]))
    assert e.eps_surprise_pct.status == "fehlt" and e.eps_surprise_pct.wert is None
    assert e.eps_revision_90d_pct.status == "ok" and e.free_cashflow.status == "ok"


def test_quartal_ohne_ist_wert_wird_nicht_genommen(conn):
    e = eins(conn, qs(quartale=[("2026-12-31", None, None, 0.29)]))
    assert e.eps_surprise_pct.status == "fehlt"


def test_ohne_berichtdatum_kein_wert(conn):
    e = eins(conn, qs(quartale=[("2026-09-30", None, 2.2, 2.0)]))
    assert e.eps_surprise_pct.status == "fehlt" and "Berichtdatum" in e.eps_surprise_pct.grund


@pytest.mark.parametrize("trend,status", [
    ({"vor_90": 0.0}, "fehlt"),              # Yahoo schreibt 0.0, wenn es vor 90 Tagen keine Schätzung gab
    ({"vor_90": None}, "fehlt"), ({"heute": None}, "fehlt"), ({"ende": None}, "fehlt"),
    ({"vor_90": -1.0}, "unplausibel"), ({"vor_90": 0.01}, "unplausibel"),
    ({"heute": 40.0}, "unplausibel"),        # Faktor 10: Split oder Einheit
])
def test_revision_ohne_belastbare_basis(conn, trend, status):
    k = eins(conn, qs(trend=trend)).eps_revision_90d_pct
    assert k.status == status and k.gueltig is None and k.wert is None and k.grund


def test_revision_ins_minus_bleibt_ein_wert(conn):
    assert eins(conn, qs(trend={"heute": -1.0})).eps_revision_90d_pct.wert == -125.0


@pytest.mark.parametrize("ist,schaetzung", [(1.0, -0.5), (0.03, 0.01), (193.0, 1.8), (0.5, 0.0)])
def test_ueberraschung_ohne_belastbare_basis(conn, ist, schaetzung):
    k = eins(conn, qs(quartale=[("2026-09-30", "2026-10-21T20:05", ist, schaetzung)])).eps_surprise_pct
    assert k.status == "unplausibel" and k.wert is None
    assert k.roh == {"ist": ist, "schaetzung": schaetzung}   # Rohwerte bleiben nachprüfbar


def test_leere_cashflow_reihe(conn):
    e = eins(conn, {("AAA", "cashflow"): {"timeseries": {"result": [
        {"meta": {"symbol": ["AAA"], "type": ["trailingFreeCashFlow"]}}]}}})
    assert e.free_cashflow.status == "fehlt" and e.eps_surprise_pct.status == "ok"


# --- Einheiten und Währungen ------------------------------------------------------------------------------

def test_london_pence_kurs_und_dollar_bericht_bleiben_getrennt(conn):
    e = eins(conn, {**qs(ticker="SHEL.L", waehrung="GBp", bericht="USD"), **ts("SHEL.L", waehrung="USD")}, "SHEL.L")
    assert (e.handelswaehrung, e.berichtswaehrung, e.free_cashflow.waehrung) == ("GBp", "USD", "USD")
    assert e.free_cashflow.wert == 2.5e9   # nichts umgerechnet


def test_daenische_kronen(conn):
    e = eins(conn, {**qs(ticker="NOVO-B.CO", waehrung="DKK", bericht="DKK"), **ts("NOVO-B.CO", waehrung="DKK")}, "NOVO-B.CO")
    assert e.felder()["free_cashflow_currency"] == "DKK"


def test_cashflow_ohne_waehrung_gilt_nicht(conn):
    e = eins(conn, ts(waehrung=None))
    assert e.free_cashflow.status == "fehlt" and "Währung" in e.free_cashflow.grund and "free_cashflow" not in e.felder()


# --- Datum, Zeitzone, Look-Ahead --------------------------------------------------------------------------

@pytest.mark.parametrize("ticker,zeit,tag", [
    ("7203.T", "2026-11-04T22:00", date(2026, 11, 5)),    # Tokio ist schon am nächsten Tag
    ("AAPL", "2026-10-30T01:30", date(2026, 10, 29)),     # New York noch am Vortag
    ("AAPL", "2026-07-23T00:00", date(2026, 7, 23)),      # 0 Uhr UTC = Tag ohne Uhrzeit, nicht der Vorabend
    ("SAP.DE", "2026-10-21T00:00", date(2026, 10, 21)),
])
def test_berichtdatum_ist_der_tag_an_der_heimatboerse(ticker, zeit, tag):
    assert ed.boersentag(epoche(zeit), ticker) == tag


def test_frueherer_stichtag_sieht_spaeteren_abruf_nicht(conn):
    e = eins(conn, as_of=HEUTE - timedelta(days=1))
    assert e.felder() == {} and "zum Stichtag nicht bekannt" in e.eps_surprise_pct.grund


def test_berichtdatum_in_der_zukunft_ist_unplausibel(conn):
    e = eins(conn, qs(quartale=[("2026-09-30", "2026-12-30T21:00", 2.2, 2.0)]))
    assert e.eps_surprise_pct.status == "unplausibel"


# --- Veraltet ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("zu_alt", [0, 1])
def test_alter_bericht_ist_veraltet(conn, zu_alt):
    tag = HEUTE - timedelta(days=ed.MAX_BERICHT_TAGE + zu_alt)
    k = eins(conn, qs(quartale=[("2026-06-30", f"{tag}T00:00", 2.2, 2.0)])).eps_surprise_pct
    assert k.wert == 10.0   # auch als alter Wert sichtbar
    assert (k.status, k.gueltig) == (("veraltet", None) if zu_alt else ("ok", 10.0))


def test_alter_cashflow_ist_veraltet(conn):
    e = eins(conn, ts(werte=[("2025-06-30", 4.7e10)]))
    assert e.free_cashflow.status == "veraltet" and e.free_cashflow.wert == 4.7e10 and "free_cashflow" not in e.felder()


def test_cashflow_hinkt_dem_gemeldeten_quartal_hinterher(conn):
    e = eins(conn, ts(werte=[("2026-06-20", 1e9)]))   # 186 Tage alt, aber Q3 ist gemeldet
    assert e.free_cashflow.status == "veraltet" and "Quartal" in e.free_cashflow.grund


def test_halbjahresmelder_ohne_quartal_gilt_weiter(conn):
    e = eins(conn, {**qs(quartale=[]), **ts(werte=[("2026-06-30", 1e9)])})
    assert e.free_cashflow.status == "ok"


def test_alte_schaetzung_fuers_vorletzte_jahr(conn):
    assert eins(conn, qs(trend={"ende": "2026-06-30"})).eps_revision_90d_pct.status == "veraltet"


def test_lange_nicht_erneuerte_rohdaten_gelten_nicht_mehr(conn):
    lade(conn)
    ok = ed.stand(conn, ["AAA"], HEUTE + timedelta(days=ed.MAX_ABRUF_TAGE))["AAA"]
    alt = ed.stand(conn, ["AAA"], HEUTE + timedelta(days=ed.MAX_ABRUF_TAGE + 1))["AAA"]
    assert ok.luecken() == {} and set(alt.luecken()) == set(ed.FELDER)
    assert all(getattr(alt, f).status == "veraltet" for f in ed.FELDER)


# --- Rate-Limit, Ausfall, kaputte Antworten ---------------------------------------------------------------

@pytest.mark.parametrize("exc", [HttpFehler(429), HttpFehler(401), YFRateLimitError("Too Many Requests")])
def test_drosselung_bricht_die_reihe_ab(conn, exc):
    q, r = lade(conn, ["AAA", "BBB", "CCC"], {("BBB", "schaetzungen"): exc})
    assert q.rufe == [("AAA", "schaetzungen"), ("AAA", "cashflow"), ("BBB", "schaetzungen")]
    assert r["abbruch"] and (r["geladen"], r["fehler"]) == (2, 4)
    st = ed.stand(conn, ["AAA", "BBB", "CCC"], HEUTE)
    assert st["AAA"].luecken() == {}
    for tk in ("BBB", "CCC"):
        assert st[tk].felder() == {} and st[tk].eps_surprise_pct.status == "fehler" and "drosselt" in st[tk].letzter_fehler


def test_ein_ausfall_betrifft_nur_ticker_und_teil(conn):
    _, r = lade(conn, ["AAA", "BBB"], {("AAA", "cashflow"): TimeoutError("timed out")})
    st = ed.stand(conn, ["AAA", "BBB"], HEUTE)
    assert r["abbruch"] is None and st["BBB"].luecken() == {}
    assert set(st["AAA"].luecken()) == {"free_cashflow"} and "Zeitüberschreitung" in st["AAA"].free_cashflow.grund


def test_abbruch_nach_mehreren_fehlern_in_folge(conn):
    fehler = {(t, teil): HttpFehler(500) for t in "ABC" for teil in ed.TEILE}
    q, r = lade(conn, ["A", "B", "C"], fehler)
    assert len(q.rufe) == ed.MAX_FEHLER_IN_FOLGE and r["fehler"] == 6


@pytest.mark.parametrize("antwort", [{}, {"quoteSummary": {"result": None}}, {"quoteSummary": {"result": []}}, None, []])
def test_leere_antwort_ist_ein_fehler_kein_fehlender_wert(conn, antwort):
    _, r = lade(conn, antworten={("AAA", "schaetzungen"): antwort if antwort is not None else {"quoteSummary": None}})
    assert r["fehler"] == 1 and ed.stand(conn, ["AAA"], HEUTE)["AAA"].eps_surprise_pct.status == "fehler"


def test_vertauschte_antwort_wird_verworfen(conn):
    e = eins(conn, {("AAA", "schaetzungen"): quote_summary("BBB"), ("AAA", "cashflow"): zeitreihe("BBB")})
    assert e.felder() == {} and "gehört zu BBB" in e.letzter_fehler


@pytest.mark.parametrize("kaputt", ["2.2", True, float("nan"), float("inf")])
def test_strenge_typen_ein_feld_kippt_nicht_alles(conn, kaputt):
    e = eins(conn, qs(quartale=[("2026-09-30", "2026-10-21T20:05", kaputt, 2.0)]))
    assert e.eps_surprise_pct.status == "fehler" and "Format" in e.eps_surprise_pct.grund
    assert e.eps_revision_90d_pct.status == "ok"


def test_404_ist_kein_drosseln(conn):
    _, r = lade(conn, ["AAA", "BBB"], {("AAA", "schaetzungen"): HttpFehler(404)})
    assert r["abbruch"] is None and "404" in ed.stand(conn, ["AAA"], HEUTE)["AAA"].letzter_fehler


def test_yahoo_uebersetzt_fehler_und_fragt_beide_adressen(monkeypatch):
    import yfinance.data as yd
    rufe = []

    class Sitzung:
        def get_raw_json(self, url, params=None, timeout=None):
            rufe.append((url, params["symbol"], timeout))
            if "timeseries" in url:
                raise HttpFehler(429)
            return {"ok": 1}

    monkeypatch.setattr(yd, "YfData", Sitzung)
    assert ed.yahoo("SAP.DE", "schaetzungen") == {"ok": 1}
    with pytest.raises(ed.AbrufFehler) as e:
        ed.yahoo("SAP.DE", "cashflow")
    assert e.value.gedrosselt and all(r[1] == "SAP.DE" and r[2] == ed.TIMEOUT_S for r in rufe)


# --- Speicher ---------------------------------------------------------------------------------------------

def test_speicher_schuetzt_vor_wiederholten_abrufen(conn):
    lade(conn)
    q, r = lade(conn, jetzt=JETZT + timedelta(hours=ed.FRISCH_STUNDEN - 1))
    assert q.rufe == [] and r["abrufe"] == 0
    q, _ = lade(conn, jetzt=JETZT + timedelta(hours=ed.FRISCH_STUNDEN))
    assert len(q.rufe) == 2


def test_nach_fehler_kurze_sperre_dann_neuer_versuch(conn):
    lade(conn, antworten={("AAA", "schaetzungen"): HttpFehler(429)})
    q, _ = lade(conn, jetzt=JETZT + timedelta(minutes=5))
    assert q.rufe == []
    q, _ = lade(conn, jetzt=SPAETER)
    assert len(q.rufe) == 2 and ed.stand(conn, ["AAA"], HEUTE)["AAA"].luecken() == {}


def test_fehlschlag_behaelt_alten_stand_und_sagt_es(conn):
    lade(conn)
    morgen = JETZT + timedelta(days=1)
    lade(conn, antworten={("AAA", t): HttpFehler(500) for t in ed.TEILE}, jetzt=morgen)
    e = ed.stand(conn, ["AAA"], morgen.date())["AAA"]
    assert e.luecken() == {} and e.abgerufen == JETZT and "500" in e.letzter_fehler


def test_altes_speicherformat_ist_ein_fehler(conn):
    lade(conn)
    conn.execute("UPDATE ertragsdaten SET daten=? WHERE teil='cashflow'", (json.dumps({"fremd": 1}),))
    assert ed.stand(conn, ["AAA"], HEUTE)["AAA"].free_cashflow.status == "fehler"


def test_kennzahl_kann_nicht_luegen():
    for kw in ({"status": "ok"}, {"status": "fehlt"}, {"status": "fehlt", "grund": "x", "wert": 1.0},
               {"status": "ok", "wert": float("nan")}):
        with pytest.raises(ValueError):
            ed.Kennzahl(**kw)


def test_auswertung_haengt_nur_an_zeilen_und_stichtag(conn):
    lade(conn)
    a, b = (ed.stand(conn, ["AAA"], HEUTE)["AAA"].model_dump_json() for _ in range(2))
    assert a == b
