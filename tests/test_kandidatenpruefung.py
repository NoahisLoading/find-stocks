"""Kandidaten-Prüfung: Scanner-Signal + Yahoo-Werte -> Ebenen, Lücken, Klumpen, Schattenprotokoll, Seite. Ohne Netz."""
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from find_stocks import candidate_review as cr
from find_stocks import ertragsdaten as ed
from find_stocks import kandidatenpruefung as kp
from find_stocks import mandanten, sectors, sql
from find_stocks.web import pruefung, server
from tests.test_api_contract import PROFILE, api, offline, request  # noqa: F401  Fixtures
from tests.yahoo_attrappe import HttpFehler, Quelle, quote_summary, zeitreihe

JETZT = datetime.now(timezone.utc)
HEUTE = JETZT.astimezone().date()


def tag(minus: int) -> str:
    return (HEUTE - timedelta(days=minus)).isoformat()


def frisch(ticker, waehrung="USD", bericht="USD", **kw):
    """Antworten mit Daten relativ zu heute, damit die Tests nicht altern."""
    kw.setdefault("quartale", [(tag(85), f"{tag(50)}T00:00", 2.2, 2.0)])
    kw["trend"] = {"ende": tag(-30), **kw.get("trend", {})}
    return {(ticker, "schaetzungen"): quote_summary(ticker, waehrung=waehrung, bericht=bericht, **kw),
            (ticker, "cashflow"): zeitreihe(ticker, werte=[(tag(85), 2.5e9)], waehrung=bericht)}


def signal(ticker="AAA", **kw):
    """Kandidat, wie er in STATE.scans liegt (dict)."""
    base = dict(ticker=ticker, name=f"Firma {ticker}", sector="Technologie", country="United States", currency="USD",
                side="long", setup="momentum_trend", horizon="mittel", price=100.0, stop=90.0, comp_rank=0.97,
                mom_rank=0.93, bar_date=tag(1), earnings=None, sizing_note="",
                tech={"dist_ma50": 4.0, "dist_ma200": 15.0, "mom_3": 0.1, "forward_pe": 20.0})
    return {**base, **kw}


def fundamental(conn, ticker, kgv=20.0, alter=3):
    sectors.ensure_table(conn)
    sql.upsert(conn, "fundamentals", (ticker, tag(alter), kgv), ["ticker", "updated", "forward_pe"])
    conn.commit()


def lade(conn, *tickers, antworten=None):
    return ed.lade(conn, tickers, quelle=Quelle(antworten), jetzt=JETZT, pause=0)


def eins(conn, c, as_of=None):
    r = kp.pruefe(conn, [c], as_of or HEUTE)
    assert not r["ausgelassen"], r["ausgelassen"]
    return r["items"][0]


def gruende(x):
    return {g["feld"]: g["grund"] for g in x["data_gaps"]}


# --- Übergabe an candidate_review -------------------------------------------------------------------------

def test_ohne_yahoo_daten_bleibt_die_ertragsebene_keine_daten(conn):
    """Nachweis: Fehlen die Yahoo-Werte, meldet die Prüfung ehrlich „keine Daten“ und nennt die Lücken."""
    x = eins(conn, signal())
    assert x["checks"]["earnings"] == {"status": "keine Daten", "fields_used": [],
                                       "missing": ["eps_revision_90d_pct", "eps_surprise_pct"]}
    assert x["checks"]["quality_valuation"]["status"] == "keine Daten"
    assert x["checks"]["trend"]["status"] == "erfüllt"
    assert set(ed.FELDER) <= set(gruende(x)) and x["lade_status"]["status"] == "offen"
    assert x["eingabe"]["eps_surprise_pct"] is None and x["eingabe"]["free_cashflow"] is None


@pytest.mark.parametrize("exc", [HttpFehler(429), HttpFehler(500), TimeoutError("timed out")])
def test_yahoo_ausfall_bleibt_keine_daten_mit_grund(conn, exc):
    lade(conn, "AAA", antworten={("AAA", t): exc for t in ed.TEILE})
    x = eins(conn, signal())
    assert x["checks"]["earnings"]["status"] == "keine Daten" and x["lade_status"]["status"] == "fehler"
    assert gruende(x)["eps_surprise_pct"].startswith("fehler: ")


def test_mit_yahoo_daten_werden_die_ebenen_gerechnet(conn):
    lade(conn, "AAA", antworten=frisch("AAA"))
    fundamental(conn, "AAA")
    x = eins(conn, signal())
    assert x["checks"]["earnings"]["status"] == "erfüllt" and x["ertrag_vollstaendig"]
    # Nettoschulden/EBITDA und EV/EBITDA haben noch keine Quelle: „erfüllt“ wäre gelogen
    assert x["checks"]["quality_valuation"]["status"] == "teilweise"
    assert x["checks"]["quality_valuation"]["fields_used"] == ["forward_pe", "free_cashflow"]
    assert gruende(x)["ev_ebitda"] == kp.NICHT_ANGEBUNDEN
    assert x["lade_status"]["status"] == "geladen"


def test_teilausfall_ergibt_teilweise(conn):
    antworten = {**frisch("AAA", trend={"vor_90": 0.0})}
    lade(conn, "AAA", antworten=antworten)
    x = eins(conn, signal())
    assert x["checks"]["earnings"]["status"] == "teilweise"
    assert x["checks"]["earnings"]["missing"] == ["eps_revision_90d_pct"] and not x["ertrag_vollstaendig"]


def test_veralteter_wert_geht_nicht_in_die_pruefung(conn):
    lade(conn, "AAA", antworten=frisch("AAA", quartale=[(tag(190), f"{tag(150)}T00:00", 2.2, 2.0)]))
    x = eins(conn, signal())
    assert x["ertrag"]["eps_surprise_pct"]["status"] == "veraltet" and x["ertrag"]["eps_surprise_pct"]["wert"] == 10.0
    assert x["eingabe"]["eps_surprise_pct"] is None and gruende(x)["eps_surprise_pct"].startswith("veraltet: ")


def test_pence_und_fremde_berichtswaehrung(conn):
    """London: Kurs und Stop in Pence, Cashflow in Dollar, das KGV ist nicht prüfbar und bleibt draußen."""
    lade(conn, "SHEL.L", antworten=frisch("SHEL.L", "GBp", "USD"))
    fundamental(conn, "SHEL.L", kgv=638.8)
    x = eins(conn, signal("SHEL.L", currency="GBp", price=2700.0, stop=2500.0))
    assert (x["eingabe"]["currency"], x["eingabe"]["stop_price"]) == ("GBp", 2500.0)
    assert x["eingabe"]["free_cashflow_currency"] == "USD" and x["eingabe"]["forward_pe"] is None
    assert "Kurs in GBp, Bericht in USD" in gruende(x)["forward_pe"]


@pytest.mark.parametrize("kw,bericht,ok", [({}, "GBP", True), ({"alter": 15}, "GBP", False), ({"kgv": None}, "GBP", False)])
def test_kgv_nur_frisch_und_in_gleicher_waehrung(conn, kw, bericht, ok):
    lade(conn, "TSCO.L", antworten=frisch("TSCO.L", "GBp", bericht))   # Pence und Pfund: gleiche Währung
    fundamental(conn, "TSCO.L", **{"kgv": 14.0, **kw})
    x = eins(conn, signal("TSCO.L", currency="GBp", price=400.0, stop=370.0))
    assert x["eingabe"]["forward_pe"] == (14.0 if ok else None) and ("forward_pe" in gruende(x)) != ok


def test_eingabe_besteht_den_vertrag_der_kandidatenpruefung(conn):
    """Die Seite baut dieselbe Eingabe, die auch das Sprachmodell bekäme."""
    lade(conn, "AAA", antworten=frisch("AAA"))
    x = eins(conn, signal(earnings=tag(-20)))
    inp = cr.ReviewInput(as_of_date=HEUTE, universe_note="Test", candidates=[x["eingabe"]])
    assert cr.layer_checks(inp.candidates[0])["earnings"].status == "erfüllt"
    assert {g["feld"] for g in x["data_gaps"]} == inp.candidates[0].missing()


# --- Auswahl, Reihenfolge, Klumpen ------------------------------------------------------------------------

def test_shorts_gesperrte_und_kaputte_kippen_die_liste_nicht(conn):
    r = kp.pruefe(conn, [signal("ZZZ"), signal("AAA"), signal("SHO", side="short", stop=110.0),
                         signal("GAP", sizing_note="Datenproblem"), signal("BAD", stop=120.0)], HEUTE)
    assert [x["ticker"] for x in r["items"]] == ["AAA", "ZZZ"]   # alphabetisch, keine Rangliste
    assert r["shorts"] == 1 and [x["ticker"] for x in r["ausgelassen"]] == ["BAD"]
    assert "keine Kaufempfehlung und keine Qualitätsrangliste" in r["hinweis"]


def test_klumpen_zaehlen_land_und_aktie_nur_einmal(conn):
    r = kp.pruefe(conn, [signal("AAA"), signal("AAA", setup="breakout"), signal("BBB", country="USA"),
                         signal("CCC.DE", country="Germany", currency="EUR", sector="Industrie")], HEUTE)
    assert r["concentration"]["country"] == {"USA": 2, "Deutschland": 1}   # „United States“ und „USA“ sind ein Land
    assert "Land USA: 2 von 3" in r["concentration_warning"] and len(r["items"]) == 4


def test_leerer_scan(conn):
    r = kp.pruefe(conn, [], HEUTE)
    assert r["items"] == [] and r["concentration_warning"] == ""


# --- Schattenprotokoll ------------------------------------------------------------------------------------

def scan(*cands, zeit=None):
    return {"time": f"{zeit or HEUTE.isoformat()}T18:00:00", "cands": list(cands)}


def test_tageslauf_protokolliert_alles_mit_rohwerten(conn):
    q = Quelle({**frisch("AAA"), ("BBB", "schaetzungen"): HttpFehler(500), ("BBB", "cashflow"): HttpFehler(500)})
    r = kp.tageslauf(conn, [scan(signal("AAA"), signal("BBB")), scan(signal("AAA")), scan(signal("ALT"), zeit=tag(1))],
                     heute=HEUTE, quelle=q, pause=0)
    assert r["protokolliert"] == 2 and "ALT" not in {t for t, _ in q.rufe}
    a, b = kp.protokoll(conn)
    assert (a["as_of_date"], a["ticker"], a["stop"], a["ertrag"], a["version"]) == \
        (HEUTE.isoformat(), "AAA", 90.0, "erfüllt", kp.REGELVERSION)
    assert a["daten"]["ertrag"]["eps_surprise_pct"]["roh"] == {"ist": 2.2, "schaetzung": 2.0}
    assert a["daten"]["ertrag"]["eps_revision_90d_pct"]["roh"]["vor_90"] == 4.0
    assert b["ertrag"] == "keine Daten" and set(ed.FELDER) <= set(b["data_gaps"])   # auch der Ausfall wird festgehalten
    assert datetime.fromisoformat(a["erfasst_am"]).tzinfo is not None


def test_protokoll_wird_nie_geaendert(conn):
    kp.tageslauf(conn, [scan(signal())], heute=HEUTE, quelle=Quelle({("AAA", "schaetzungen"): HttpFehler(429)}), pause=0)
    vorher = kp.protokoll(conn)
    lade(conn, "AAA", antworten=frisch("AAA"))
    assert kp.protokolliere(conn, kp.pruefe(conn, [signal(stop=80.0)], HEUTE)) == 0
    assert kp.protokoll(conn) == vorher


def test_protokoll_nicht_rueckwirkend(conn):
    with pytest.raises(ValueError, match="nie rückwirkend"):
        kp.protokolliere(conn, kp.pruefe(conn, [signal(bar_date=tag(9))], HEUTE - timedelta(days=5)))


def test_protokoll_ohne_persoenliche_felder(conn):
    kp.tageslauf(conn, [scan(signal(shares=7, position_eur=533.0, sizing_note="bereits im Depot"))], heute=HEUTE,
                 quelle=Quelle(), pause=0)
    text = json.dumps(kp.protokoll(conn), ensure_ascii=False)
    assert kp.protokoll_stand(conn)["n"] == 1 and "533" not in text and "Depot" not in text and "shares" not in text


def test_tabellen_sind_marktweit_und_werden_zentral_angelegt(conn):
    mandanten.ensure_all_schemas(conn)
    assert {"ertragsdaten", "pruef_protokoll"} <= set(sql.tables(conn))
    assert not {"ertragsdaten", "pruef_protokoll"} & set(mandanten.user_tables(conn))


# --- Seite und Job ----------------------------------------------------------------------------------------

class Status:
    def __init__(self):
        self.job = {}

    def set_job(self, **kw):
        self.job.update(kw)


def _job(home, antworten, tickers=("AAA", "BBB")):
    from find_stocks import db
    st = Status()
    pruefung.lade_job(list(tickers), db.connect, st, quelle=Quelle(antworten), pause=0)
    return st.job


def test_job_meldet_erfolg_teilausfall_und_abbruch(home):
    assert _job(home, {("AAA", "cashflow"): HttpFehler(500)})["warning"].startswith("1 von 4 Abrufen gescheitert")
    job = _job(home, {("CCC", "schaetzungen"): HttpFehler(429)}, ("CCC", "DDD"))
    assert "drosselt" in job["warning"] and "keine Daten" in job["warning"] and not job.get("error") and not job["running"]
    job = _job(home, {}, ("BBB",))
    assert job["step"] == "Alles aktuell, kein Abruf nötig" and job["warning"] is None


def test_job_meldet_datenbankfehler():
    def kaputt():
        raise OSError("Datenbank weg")
    st = Status()
    pruefung.lade_job(["AAA"], kaputt, st)
    assert st.job["error"] == "Datenbank weg" and st.job["running"] is False


def test_seite_zeigt_stand_ohne_yahoo_zu_fragen(api, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ed, "yahoo", lambda *a: pytest.fail("Seite darf nicht laden"))
    pfad = f"/api/kandidaten-pruefung?profil={PROFILE}"
    status, d = request(api, "GET", pfad)
    assert status == 200 and d["pending"] is True and d["items"] == []
    server.STATE.scans[PROFILE] = scan(signal("AAA"))
    status, d = request(api, "GET", pfad)
    x = d["items"][0]
    assert d["pending"] is False and d["scan_time"].startswith(HEUTE.isoformat()) and d["laden_erlaubt"] is True
    assert x["checks"]["earnings"]["status"] == "keine Daten" and x["lade_status"]["text"] == "noch nicht geladen"
    assert d["protokoll"]["n"] == 0


def test_laden_ueber_die_app(api, monkeypatch):  # noqa: F811
    gestartet = []
    monkeypatch.setattr(pruefung, "lade_job", lambda t, *a: (gestartet.append(t), server.STATE.set_job(running=False)))
    pfad, body = "/api/run/pruefung", {"profil": PROFILE}
    assert request(api, "POST", pfad, body)[0] == 400   # noch kein Scan
    server.STATE.scans[PROFILE] = scan(signal("BBB"), signal("AAA"), signal("SHO", side="short", stop=110.0))
    assert request(api, "POST", pfad, body) == (200, {"ok": True})
    for _ in range(100):
        if gestartet:
            break
        time.sleep(0.02)
    assert gestartet == [["AAA", "BBB"]]
    server.STATE.set_job(running=True)
    assert request(api, "POST", pfad, body)[0] == 409


def test_auf_dem_server_laedt_nur_der_tageslauf(api, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server, "multi_mode", lambda: True)
    assert request(api, "POST", "/api/run/pruefung", {"profil": PROFILE})[0] == 403


def test_app_kennt_jeden_status():
    """Neue Status im Python-Code müssen in der App ein Zeichen und einen Namen haben."""
    js = (Path(server.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
    zeichen = re.search(r"const EBENE_ZEICHEN = \{(.+?)\}", js).group(1)
    assert set(re.findall(r'"([^"]+)":', zeichen)) == set(cr.Status.__args__)
    assert set(kp.FELDNAMEN) == set(cr.DATA_FIELDS)
    assert "pruefung: renderPruefung" in js
