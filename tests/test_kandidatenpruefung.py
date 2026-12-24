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


def test_widerspruch_der_kurswaehrung_wird_ausgelassen(conn):
    """Der Scan leitet die Währung aus der Endung ab. Notiert die Aktie laut Yahoo anders, stimmen Kurs und Stop nicht."""
    lade(conn, "AAA.SI", antworten=frisch("AAA.SI", "USD", "USD"))
    r = kp.pruefe(conn, [signal("AAA.SI", currency="SGD")], HEUTE)
    assert r["items"] == [] and r["ausgelassen"][0]["grund"] == "Kurswährung unklar: im Scan SGD, laut Yahoo USD"


def test_kuerzel_mit_und_zeichen(conn):
    assert eins(conn, signal("M&M.NS", currency="INR"))["ticker"] == "M&M.NS"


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


def test_protokoll_haelt_fest_was_es_morgen_nicht_mehr_gibt(conn):
    """Schätzung fürs nächste Jahr, Marktwert, Bilanz-Eckwerte, Ränge des Scans, Fundamentaldaten und Schwellen."""
    antworten = frisch("AAA", financialData={"financialCurrency": "USD", "totalDebt": 5e9, "totalCash": 2e9, "ebitda": 1e9},
                       defaultKeyStatistics={"mostRecentQuarter": 1790726400, "lastSplitFactor": "2:1"})
    res = antworten[("AAA", "schaetzungen")]["quoteSummary"]["result"][0]
    res["price"]["marketCap"] = 9.5e10
    res["earningsTrend"]["trend"].append({"period": "+1y", "endDate": "2027-12-31", "epsTrend": {
        "current": {"raw": 5.5, "fmt": "5.50"}, "90daysAgo": {"raw": 5.0, "fmt": "5.00"}, "epsTrendCurrency": "USD"}})
    fundamental(conn, "AAA", kgv=21.0)
    c = signal(market="us", score=71.5, comp_rank=0.97, factors={"quality": 0.8}, fx=0.86, market_evidence="schwach",
               shares=7, position_eur=533.0, risk_eur=9.0, warnings=["Klumpen mit Depotwert"], reasons=["bereits im Depot"])
    kp.tageslauf(conn, [scan(c)], heute=HEUTE, quelle=Quelle(antworten), pause=0)
    d = kp.protokoll(conn)[0]["daten"]
    assert d["yahoo"]["earningsTrend"]["+1y"]["epsTrend"] == {"current": 5.5, "90daysAgo": 5.0, "epsTrendCurrency": "USD"}
    assert d["yahoo"]["price"]["marketCap"] == 9.5e10 and d["yahoo"]["defaultKeyStatistics"]["lastSplitFactor"] == "2:1"
    assert d["yahoo"]["financialData"] == {"financialCurrency": "USD", "totalDebt": 5e9, "totalCash": 2e9, "ebitda": 1e9}
    assert datetime.fromisoformat(d["yahoo"]["abgerufen"]).tzinfo is not None
    assert d["scan"] == {"market": "us", "score": 71.5, "comp_rank": 0.97, "mom_rank": 0.93, "factors": {"quality": 0.8},
                         "fx": 0.86, "market_evidence": "schwach"}   # nichts über Stückzahl, Betrag oder Depot
    assert d["fundamental"] == {"updated": tag(3), "forward_pe": 21.0}
    assert d["schwellen"] == cr.Thresholds().model_dump()


def test_rohwerte_nur_wenn_zum_stichtag_bekannt_und_frisch(conn):
    lade(conn, "AAA", antworten=frisch("AAA"))
    k = ("AAA", "momentum_trend", "mittel")
    assert kp.zusatz(conn, [signal()], HEUTE)[k]["yahoo"]["quarterly"]
    assert kp.zusatz(conn, [signal()], HEUTE - timedelta(days=1))[k]["yahoo"] == {}
    assert kp.zusatz(conn, [signal()], HEUTE + timedelta(days=ed.MAX_ABRUF_TAGE + 1))[k]["yahoo"] == {}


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


def test_kurse_ausgeschiedener_aktien_werden_weiter_geladen(home, monkeypatch):
    """Aktie steht im Protokoll und fällt danach aus dem Index: Der Tageslauf muss ihre Kurse bis zum Ausstieg laden."""
    from find_stocks import data, db, universe
    conn = db.connect()
    conn.execute("INSERT INTO securities (ticker, name, market, currency, sector, indices) "
                 "VALUES ('WEG', 'Weg AG', 'us', 'USD', '', 'ausgeschieden')")
    kp.tageslauf(conn, [scan(signal("WEG"))], heute=HEUTE, quelle=Quelle(), pause=0)
    assert "WEG" not in {x["ticker"] for x in universe.load(conn, screener=True)}
    assert kp.beobachtet(conn, HEUTE + timedelta(days=kp.BEOBACHTUNG_TAGE)) == ["WEG"]
    assert kp.beobachtet(conn, HEUTE + timedelta(days=kp.BEOBACHTUNG_TAGE + 1)) == []
    conn.close()
    geladen = []

    def update(_conn, tickers, **_kw):
        geladen.extend(tickers)
        raise RuntimeError("genug gesehen")   # der Rest des Tageslaufs gehört nicht hierher
    monkeypatch.setattr(universe, "refresh", lambda *a, **k: 0)
    monkeypatch.setattr(data, "backfill_many", lambda *a, **k: 0)
    monkeypatch.setattr(data, "update", update)
    monkeypatch.setattr(server, "STATE", server.State())
    server.daily_job()
    assert server.STATE.job["error"] == "genug gesehen" and "WEG" in geladen


def test_lauf_ueber_mitternacht_geht_nicht_verloren(conn):
    """Scan um 23:50, Prüfung nach Mitternacht: Die Signale zählen zum neuen Tag. Der alte Scan eines anderen Kunden nicht."""
    start = f"{tag(1)}T23:20:00"
    scans = [{"time": f"{tag(1)}T23:50:00", "cands": [signal("AAA")]}, {"time": f"{tag(1)}T09:00:00", "cands": [signal("ALT")]}]
    r = kp.tageslauf(conn, scans, seit=start, quelle=Quelle(frisch("AAA")), pause=0)
    assert r["protokolliert"] == 1
    (z,) = kp.protokoll(conn)
    assert (z["ticker"], z["as_of_date"], z["ertrag"]) == ("AAA", HEUTE.isoformat(), "erfüllt")


def test_mitternacht_waehrend_des_ladens(conn, monkeypatch):
    """Der Stichtag wird erst nach dem Laden bestimmt, sonst verweigert das Protokoll den ganzen Tag als rückwirkend."""
    class Uhr(kp.date):
        heute = HEUTE - timedelta(days=1)

        @classmethod
        def today(cls):
            return cls.heute

    def quelle(ticker, teil):
        Uhr.heute = HEUTE
        return Quelle(frisch(ticker))(ticker, teil)
    monkeypatch.setattr(kp, "date", Uhr)
    assert kp.tageslauf(conn, [scan(signal("AAA"), zeit=tag(1))], quelle=quelle, pause=0)["protokolliert"] == 1
    assert kp.protokoll(conn)[0]["as_of_date"] == HEUTE.isoformat()


def test_jeder_lauf_hinterlaesst_eine_spur(conn):
    """Ausgelassene, Gesperrte und Drosselung stehen im Lauf, auch wenn kein einziger Eintrag entsteht."""
    s = {**scan(signal("BAD", stop=120.0), signal("GAP", sizing_note="Datenproblem"), signal("SHO", side="short")),
         "info": {"scanned": 1800, "data_warning": None, "dropped": {"dropped_backtest": 12, "dropped_size": 3}}}
    kp.tageslauf(conn, [s], heute=HEUTE, quelle=Quelle({("GAP", "schaetzungen"): HttpFehler(429)}), pause=0)
    (z,) = kp.laeufe(conn)
    d = z["daten"]
    assert (z["as_of_date"], z["version"]) == (HEUTE.isoformat(), kp.REGELVERSION) and kp.protokoll(conn) == []
    assert (d["signale"], d["protokolliert"], d["shorts"], d["gesperrt"]) == (0, 0, 1, 1)
    assert [x["ticker"] for x in d["ausgelassen"]] == ["BAD"] and "drosselt" in d["abbruch"]
    assert d["scans"] == [{"time": s["time"], "scanned": 1800, "data_warning": None, "dropped": {"dropped_backtest": 12}}]
    assert kp.laeufe(conn, tag(-1)) == []


def index(conn, *tickers):
    conn.executemany("INSERT INTO securities (ticker, name, market, currency, sector, indices) VALUES (?, ?, 'us', 'USD', '', ?)",
                     [(tk, tk, "nasdaq100,sp500") for tk in tickers] + [("FREMD", "FREMD", "sp400")])
    conn.commit()


def test_querschnitt_geht_reihum_und_haelt_auch_luecken_fest(conn, monkeypatch):
    monkeypatch.setattr(kp, "QUERSCHNITT_JE_TAG", 2)
    index(conn, "AAA", "BBB", "CCC", "DDD", "EEE")
    conn.execute("INSERT INTO prices (ticker, date, close) VALUES ('AAA', ?, 101.5)", (tag(1),))
    alle = {**{k: v for tk in ("AAA", "BBB", "CCC", "DDD") for k, v in frisch(tk).items()},
            **{("EEE", t): HttpFehler(404) for t in ed.TEILE}}   # EEE kennt Yahoo nicht
    gesehen = []
    for i in range(4, -1, -1):
        lauf = dict(heute=HEUTE - timedelta(days=i), quelle=Quelle(alle), pause=0, jetzt=JETZT - timedelta(days=i))
        assert kp._querschnitt(conn, **lauf)["protokolliert"] == 2
        assert kp._querschnitt(conn, **lauf)["faellig"] == 0   # zweiter Lauf am selben Tag nimmt keine weiteren Aktien
        gesehen += [z["ticker"] for z in kp.querschnitt(conn) if z["as_of_date"] == tag(i)]
    alle5 = {"AAA", "BBB", "CCC", "DDD", "EEE"}                    # FREMD ist nicht im S&P 500
    assert set(gesehen[:5]) == alle5 and set(gesehen[5:]) <= alle5   # erst alle einmal, dann von vorn
    z = {x["ticker"]: x for x in kp.querschnitt(conn)}
    assert z["AAA"]["revision"] == pytest.approx(z["AAA"]["daten"]["ertrag"]["eps_revision_90d_pct"]["wert"])
    assert (z["AAA"]["bar_date"], z["AAA"]["price"]) == (tag(1), 101.5) and z["AAA"]["daten"]["yahoo"]["quarterly"]
    assert z["EEE"]["revision"] is None and "eps_revision_90d_pct" in z["EEE"]["data_gaps"]
    assert z["EEE"]["daten"]["gruende"]["eps_revision_90d_pct"] and z["BBB"]["price"] is None
    assert kp.beobachtet(conn) == ["AAA", "BBB", "CCC", "DDD", "EEE"]


def test_querschnitt_bei_drosselung(conn, monkeypatch):
    """Nicht geladene Aktien bleiben vorn in der Reihe, statt als „keine Daten“ zu zählen. Sind schon die Signale
    gedrosselt, wird gar nicht erst weiter gefragt."""
    monkeypatch.setattr(kp, "QUERSCHNITT_JE_TAG", 3)
    index(conn, "AAA", "BBB", "CCC")
    erste, zweite, dritte = kp.querschnitt_faellig(conn, HEUTE)
    q = Quelle({**frisch(erste), (zweite, "schaetzungen"): HttpFehler(429)})
    kp.tageslauf(conn, [], heute=HEUTE, quelle=q, pause=0)
    assert [z["ticker"] for z in kp.querschnitt(conn)] == [erste] and dritte not in {t for t, _ in q.rufe}
    assert kp.querschnitt_faellig(conn, HEUTE + timedelta(days=1)) == [zweite, dritte, erste]
    r = kp.tageslauf(conn, [scan(signal("ZZZ"))], heute=HEUTE, quelle=Quelle({("ZZZ", "schaetzungen"): HttpFehler(429)}), pause=0)
    assert "querschnitt" not in r and r["abbruch"]


def test_ladereihenfolge_wechselt_taeglich(conn, monkeypatch):
    """Alphabetisch träfe eine Drosselung immer dieselben Aktien."""
    reihen, alle = [], [f"T{i:02d}" for i in range(20)]

    def lade_(_conn, tickers, **_kw):
        reihen.append(tickers)
        raise RuntimeError("genug gesehen")
    monkeypatch.setattr(ed, "lade", lade_)
    for minus in (1, 1, 0):
        with pytest.raises(RuntimeError):
            kp.tageslauf(conn, [scan(*map(signal, alle))], heute=HEUTE - timedelta(days=minus))
    gestern, nochmal, heute = reihen
    assert gestern == nochmal != heute and alle not in reihen and sorted(gestern) == sorted(heute) == alle


def test_tabellen_sind_marktweit_und_werden_zentral_angelegt(conn):
    mandanten.ensure_all_schemas(conn)
    tabellen = {"ertragsdaten", "pruef_protokoll", "pruef_laeufe", "pruef_querschnitt"}
    assert tabellen <= set(sql.tables(conn))
    assert not tabellen & set(mandanten.user_tables(conn))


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
