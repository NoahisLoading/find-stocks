"""Kandidaten-Prüfung ohne Sprachmodell: drei Ebenen, Datenlücken und Klumpenrisiko zu den Long-Signalen des Scans,
dazu das Schattenprotokoll für einen späteren Vorwärtstest.

Verbindet drei Teile, die nichts voneinander wissen: Scanner-Kandidaten, Yahoo-Rohdaten (`ertragsdaten`) und die
Prüfregeln (`candidate_review`). Alles hier ist Lesehilfe: kein Kaufsignal, keine Rangfolge, kein Einfluss auf Scan,
Composite, Alarme oder das Papier-Profil.

**Schattenprotokoll** (`pruef_protokoll`): Der Tageslauf hält jeden Tag alle Long-Signale fest, nicht nur gefällige
(sonst wäre die Stichprobe schon ausgewählt). Je Tag, Aktie, Setup, Horizont und Regelversion zählt der erste Eintrag,
er wird nie geändert. Im Vorwärtstest darf ein Kauf frühestens zur ersten Eröffnung nach `erfasst_am` gelten.
`pruef_laeufe` hält jeden Lauf fest, auch ohne Eintrag: Nur so ist „kein Signal“ später von „kein Lauf“ und „Yahoo
gedrosselt“ zu unterscheiden.

**Querschnitt** (`pruef_querschnitt`): Die Signalliste ist klein und schon nach Momentum, Kapital und Depot ausgewählt.
Deshalb kommen jeden Handelstag 24 Aktien des S&P 500 dazu, reihum in fester Zufallsreihenfolge, ohne Bezug zu Scan oder
Depot. Damit ist jede Aktie rund einmal im Monat dran.

Hypothesen, Kriterien und Termine stehen in docs/experimente.md („Runde 33“), vor dem ersten gezählten Tag festgelegt.
Neben den geprüften Werten hält jede Zeile Rohwerte fest, die es später nicht mehr gibt (`zusatz`): Yahoos Schätzungen
für alle vier Perioden, Bilanz-Eckwerte und Marktwert, die Fundamentaldaten und Ränge des Scans, die Schwellen. Keine
Regel liest sie.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from pydantic import ValidationError

from . import candidate_review as cr
from . import ertragsdaten, scanner, sectors, sql

REGELVERSION = f"KP-1/{ertragsdaten.VERSION}"   # Schwellen aus candidate_review.Thresholds + Regeln des Loaders
MAX_KGV_TAGE = 14        # Fundamentaldaten lädt der Tageslauf wöchentlich
QUERSCHNITT_JE_TAG = 24   # rund 500 Aktien in 21 Handelstagen
BEOBACHTUNG_TAGE = 110   # 63 Handelstage nach dem Einstieg plus Feiertage (Kalendertage)

HINWEIS = ("Lesehilfe, keine Kaufempfehlung und keine Qualitätsrangliste: Die Ebenen haben keinen Vorwärtstest bestanden. "
           "Die Reihenfolge ist alphabetisch.")
TREND_HINWEIS = ("Die Trend-Ebene ist bei diesen Signalen fast immer erfüllt, weil der Scanner schon nach Momentum "
                 "auswählt. Sie ist kein zusätzlicher Beleg.")
QUALITAET_HINWEIS = ("Qualität und Bewertung kann heute höchstens „teilweise“ erreichen: Für Nettoschulden/EBITDA und "
                     "EV/EBITDA fehlt eine geprüfte Quelle.")

EBENEN = (("earnings", "Ertragsdynamik"), ("quality_valuation", "Qualität und Bewertung"), ("trend", "Trend"))
FELDNAMEN = {
    "price": "Kurs", "stop_price": "Stop", "dist_ma50_pct": "Abstand 50-Tage-Linie",
    "dist_ma200_pct": "Abstand 200-Tage-Linie", "mom_3m_pct": "Rendite 3 Monate", "rel_strength_rank": "Momentum-Rang",
    "eps_surprise_pct": "Gewinnüberraschung", "eps_revision_90d_pct": "Schätzungsrevision 90 Tage",
    "free_cashflow": "Free Cashflow", "net_debt_to_ebitda": "Nettoschulden/EBITDA", "forward_pe": "KGV erwartet",
    "ev_ebitda": "EV/EBITDA", "next_earnings": "Nächste Zahlen", "data_as_of": "Kursdatum",
}
NICHT_ANGEBUNDEN = "noch keine geprüfte Quelle angebunden"

SCHEMA = """
CREATE TABLE IF NOT EXISTS pruef_protokoll (
    as_of_date TEXT NOT NULL, ticker TEXT NOT NULL, setup TEXT NOT NULL, horizon TEXT NOT NULL, version TEXT NOT NULL,
    erfasst_am TEXT NOT NULL, bar_date TEXT, currency TEXT, price REAL, stop REAL,
    ertrag TEXT, qualitaet TEXT, trend TEXT, data_gaps TEXT NOT NULL, daten TEXT NOT NULL,
    PRIMARY KEY (as_of_date, ticker, setup, horizon, version)
);
CREATE TABLE IF NOT EXISTS pruef_laeufe (
    erfasst_am TEXT NOT NULL, version TEXT NOT NULL, as_of_date TEXT NOT NULL, daten TEXT NOT NULL,
    PRIMARY KEY (erfasst_am, version)
);
CREATE TABLE IF NOT EXISTS pruef_querschnitt (
    as_of_date TEXT NOT NULL, ticker TEXT NOT NULL, version TEXT NOT NULL,
    erfasst_am TEXT NOT NULL, bar_date TEXT, price REAL, revision REAL, data_gaps TEXT NOT NULL, daten TEXT NOT NULL,
    PRIMARY KEY (as_of_date, ticker, version)
);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


# ------------------------------------------------------------------ Prüfung

def _hauptwaehrung(w: str | None) -> str | None:
    return "GBP" if w == "GBp" else w


def _kgv(zeile: dict | None, e: ertragsdaten.Ertragsdaten, as_of: date) -> tuple[float | None, str]:
    """Erwartetes KGV nur, wenn Alter und Währung stimmen. (Wert, Grund wenn keiner)"""
    if not zeile or zeile["forward_pe"] is None:
        return None, "fehlt: Yahoo hat kein erwartetes KGV"
    alter = (as_of - date.fromisoformat(zeile["updated"][:10])).days
    if not 0 <= alter <= MAX_KGV_TAGE:
        return None, f"veraltet: Stand {zeile['updated'][:10]}"
    if not e.berichtswaehrung or not e.handelswaehrung:
        return None, "nicht prüfbar: Berichtswährung unbekannt"
    if _hauptwaehrung(e.handelswaehrung) != _hauptwaehrung(e.berichtswaehrung):
        return None, (f"nicht prüfbar: Kurs in {e.handelswaehrung}, Bericht in {e.berichtswaehrung}, Yahoo rechnet nicht "
                      "in jeder Antwort um")
    return zeile["forward_pe"], ""


def _kandidat(c: SimpleNamespace, e: ertragsdaten.Ertragsdaten, kgv_zeile: dict | None,
              as_of: date) -> tuple[cr.CandidateData, dict[str, str]]:
    """Scanner-Signal + geladene Werte -> geprüfte Eingabe und Grund je leerem Feld."""
    from .web.market import COUNTRY   # Yahoo „United States“ und Rückfall „USA“ wären sonst zwei Länder im Klumpen
    if e.handelswaehrung and c.currency and e.handelswaehrung != c.currency:
        raise ValueError(f"Kurswährung unklar: im Scan {c.currency}, laut Yahoo {e.handelswaehrung}")
    extra = e.felder()
    gruende = e.luecken()
    kgv, grund = _kgv(kgv_zeile, e, as_of)
    if kgv is not None:
        extra["forward_pe"] = kgv
    else:
        gruende["forward_pe"] = grund
    termin = getattr(c, "earnings", None)
    if not termin or date.fromisoformat(termin[:10]) < as_of:
        extra["next_earnings"] = None
        gruende["next_earnings"] = "fehlt: kein Termin im Horizont bekannt"
    extra["country"] = COUNTRY.get(c.country, c.country) or None
    d = cr.from_candidate(c, extra)
    return d, {f: gruende.get(f) or (NICHT_ANGEBUNDEN if f in ("net_debt_to_ebitda", "ev_ebitda") else "fehlt im Scan")
               for f in sorted(d.missing())}


def _gesperrt(c: dict) -> bool:
    """Signale, deren Regel heute für alle nicht greift (Datenproblem, Übernahme, Marktampel), wie im Signal-Journal."""
    return (c.get("sizing_note") or "") in ("Übernahme-Muster", "Datenproblem", scanner.MARKET_LIGHT_NOTE)


def _long(cands: Iterable[dict]) -> dict[tuple, dict]:
    """Geprüfte Long-Signale, je Aktie, Setup und Horizont das erste."""
    out: dict[tuple, dict] = {}
    for c in cands:
        if c.get("side") == "long" and not _gesperrt(c):
            out.setdefault((c["ticker"], c["setup"], c["horizon"]), c)
    return out


def pruefe(conn: sqlite3.Connection, cands: Iterable[dict], as_of: date) -> dict:
    """Alle Long-Signale prüfen, nur aus gespeicherten Daten. Ein kaputter Kandidat steht unter `ausgelassen`."""
    cands = list(cands)
    long, ausgelassen = _long(cands), []
    shorts = sum(c.get("side") != "long" for c in cands)
    tickers = sorted({k[0] for k in long})
    ertrag = ertragsdaten.stand(conn, tickers, as_of)
    sectors.ensure_table(conn)
    kgv = {}
    for tk in tickers:
        r = conn.execute("SELECT forward_pe, updated FROM fundamentals WHERE ticker=?", (tk,)).fetchone()
        kgv[tk] = dict(r) if r and r["updated"] else None
    items, daten = [], []
    for (tk, _, _), c in sorted(long.items()):
        e = ertrag[tk]
        try:
            d, luecken = _kandidat(SimpleNamespace(**c), e, kgv[tk], as_of)
            cr.ReviewInput(as_of_date=as_of, universe_note="Scan", candidates=[d])   # Blick in die Zukunft?
        except (ValidationError, ValueError) as exc:
            text = exc.errors()[0]["msg"] if isinstance(exc, ValidationError) else str(exc)
            ausgelassen.append({"ticker": tk, "name": c.get("name") or tk, "grund": text})
            continue
        checks = cr.layer_checks(d)
        daten.append(d)
        items.append({
            "ticker": tk, "name": d.name or tk, "setup": d.setup, "horizon": d.horizon,
            "eingabe": d.model_dump(mode="json"),
            "checks": {k: v.model_dump() for k, v in checks.items()},
            "data_gaps": [{"feld": f, "name": FELDNAMEN[f], "grund": g} for f, g in luecken.items()],
            "ertrag": e.model_dump(mode="json"), "lade_status": _lade_status(e),
            "ertrag_vollstaendig": not e.luecken(),
        })
    eindeutig = list({d.ticker: d for d in daten}.values())   # zwei Setups derselben Aktie sind kein Klumpen
    return {"as_of_date": as_of.isoformat(), "version": REGELVERSION, "items": items, "ausgelassen": ausgelassen,
            "shorts": shorts, "concentration": cr.concentration(eindeutig),
            "concentration_warning": cr.concentration_warning(eindeutig) if eindeutig else "",
            "hinweis": HINWEIS, "trend_hinweis": TREND_HINWEIS,
            "qualitaet_hinweis": QUALITAET_HINWEIS, "querschnitt_je_tag": QUERSCHNITT_JE_TAG, "ebenen": [list(x) for x in EBENEN]}


def _lade_status(e: ertragsdaten.Ertragsdaten) -> dict:
    """Stand des Abrufs je Ticker, getrennt von der Frage, ob die Werte reichen."""
    if e.abgerufen is None:
        return {"status": "fehler", "text": e.letzter_fehler} if e.letzter_fehler else \
            {"status": "offen", "text": "noch nicht geladen"}
    if e.letzter_fehler:
        return {"status": "fehler", "text": f"letzter Abruf gescheitert: {e.letzter_fehler}"}
    return {"status": "geladen", "text": ""}


# ------------------------------------------------------------------ Schattenprotokoll

# Scan-Werte ohne Depotbezug. Ränge und Faktoren hängen an Fundamentaldaten, die der Wochenlauf überschreibt. Stückzahl,
# Betrag, Größen-Hinweis, Warnungen und Gründe fehlen absichtlich: Sie verraten das Depot.
SCAN_FELDER = ("market", "price_eur", "fx", "score", "comp_rank", "mom_rank", "factors", "evidence", "market_evidence",
               "atr_pct", "k", "tp1", "tp2", "entry_limit", "entry_max", "land_trend", "sektor_trend")


def _los(*teile: str) -> str:
    """Feste Zufallsreihenfolge: gleicher Text, gleiches Los, auf jedem Rechner."""
    return hashlib.sha256("|".join(teile).encode()).hexdigest()


def _fundamental(conn: sqlite3.Connection, tk: str) -> dict:
    """Gespeicherte Fundamentaldaten ohne leere Felder (der Wochenlauf überschreibt sie)."""
    r = conn.execute("SELECT * FROM fundamentals WHERE ticker=?", (tk,)).fetchone()
    return {f: v for f, v in dict(r).items() if v is not None and f != "ticker"
            and not (isinstance(v, float) and not math.isfinite(v))} if r else {}


def zusatz(conn: sqlite3.Connection, cands: Iterable[dict], as_of: date) -> dict[tuple, dict]:
    """Rohwerte je Signal, die nur heute bekannt sind: (Ticker, Setup, Horizont) -> scan, fundamental, yahoo."""
    long = _long(cands)
    tickers = {k[0] for k in long}
    yahoo = ertragsdaten.archiv(conn, sorted(tickers), as_of)
    sectors.ensure_table(conn)
    fund = {tk: _fundamental(conn, tk) for tk in tickers}
    return {(tk, setup or "", hz or ""): {"scan": {f: c[f] for f in SCAN_FELDER if c.get(f) is not None},
                                          "fundamental": fund[tk], "yahoo": yahoo[tk]}
            for (tk, setup, hz), c in long.items()}


def protokolliere(conn: sqlite3.Connection, pruefung: dict, jetzt: datetime | None = None,
                  rohwerte: dict[tuple, dict] | None = None) -> int:
    """Prüfung unveränderlich festhalten, mit den Rohwerten aus `zusatz`. Liefert die Zahl neuer Einträge
    (Wiederholungen am selben Tag zählen nicht)."""
    ensure_schema(conn)
    jetzt = (jetzt or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if jetzt.astimezone().date().isoformat() != pruefung["as_of_date"]:
        raise ValueError("Protokolliert wird nur der heutige Tag, nie rückwirkend.")
    neu, schwellen = 0, cr.Thresholds().model_dump()
    for x in pruefung["items"]:
        d, ch = x["eingabe"], x["checks"]
        cur = sql.insert_ignore(conn, "pruef_protokoll", (
            pruefung["as_of_date"], x["ticker"], x["setup"] or "", x["horizon"] or "", pruefung["version"],
            jetzt.isoformat(timespec="seconds"), d["data_as_of"], d["currency"], d["price"], d["stop_price"],
            ch["earnings"]["status"], ch["quality_valuation"]["status"], ch["trend"]["status"],
            json.dumps([g["feld"] for g in x["data_gaps"]]),
            json.dumps({"eingabe": d, "ertrag": x["ertrag"], "checks": ch, "schwellen": schwellen,
                        "gruende": {g["feld"]: g["grund"] for g in x["data_gaps"]},
                        **(rohwerte or {}).get((x["ticker"], x["setup"] or "", x["horizon"] or ""), {})},
                       ensure_ascii=False, sort_keys=True)))
        neu += max(cur.rowcount, 0)
    conn.commit()
    return neu


def protokoll(conn: sqlite3.Connection, seit: str | None = None) -> list[dict]:
    """Einträge des Schattenprotokolls für den Export, älteste zuerst."""
    ensure_schema(conn)
    out = []
    for r in conn.execute("SELECT * FROM pruef_protokoll WHERE as_of_date>=? ORDER BY as_of_date, ticker, setup, horizon",
                          (seit or "",)):
        z = dict(r)
        out.append({**z, "data_gaps": json.loads(z["data_gaps"]), "daten": json.loads(z["daten"])})
    return out


def beobachtet(conn: sqlite3.Connection, heute: date | None = None) -> list[str]:
    """Aktien, deren Kurse der Vorwärtstest noch braucht. Der Tageslauf lädt sie weiter, auch wenn sie inzwischen aus dem
    Index gefallen oder übernommen sind: Yahoo löscht die Reihen verschwundener Aktien, dann fehlt genau deren Ausgang."""
    ensure_schema(conn)
    ab = ((heute or date.today()) - timedelta(days=BEOBACHTUNG_TAGE)).isoformat()
    return [r[0] for r in conn.execute(
        "SELECT ticker FROM pruef_protokoll WHERE as_of_date>=? UNION SELECT ticker FROM pruef_querschnitt "
        "WHERE as_of_date>=? ORDER BY ticker", (ab, ab))]


def querschnitt_faellig(conn: sqlite3.Connection, heute: date) -> list[str]:
    """Die nächsten Aktien des S&P 500: am längsten nicht erfasst zuerst, bei Gleichstand das Los. Fällt ein Tag aus,
    rückt die Reihe nur auf, keine Aktie wird übersprungen. Ein zweiter Lauf am selben Tag füllt höchstens auf."""
    ensure_schema(conn)
    zuletzt = {r[0]: r[1] for r in conn.execute("SELECT ticker, MAX(as_of_date) FROM pruef_querschnitt WHERE version=? "
                                                "GROUP BY ticker", (REGELVERSION,))}
    mitglieder = [r[0] for r in conn.execute("SELECT ticker, indices FROM securities")
                  if "sp500" in (r[1] or "").split(",")]
    offen = [tk for tk in mitglieder if zuletzt.get(tk) != heute.isoformat()]
    frei = QUERSCHNITT_JE_TAG - sum(t == heute.isoformat() for t in zuletzt.values())
    return sorted(offen, key=lambda tk: (zuletzt.get(tk, ""), _los(REGELVERSION, tk)))[:max(frei, 0)]


def _querschnitt(conn: sqlite3.Connection, heute: date | None, quelle: ertragsdaten.Quelle, **lade_kw) -> dict:
    """Querschnitt eines Tages laden und unveränderlich festhalten. Drosselt Yahoo, bleiben die nicht geladenen Aktien
    vorn in der Reihe (kein Eintrag). Hat Yahoo zu einer Aktie nichts, steht das mit Grund im Eintrag."""
    faellig = querschnitt_faellig(conn, heute or date.today())
    r = ertragsdaten.lade(conn, faellig, quelle=quelle, **lade_kw)
    stichtag = heute or date.today()
    ertrag = ertragsdaten.stand(conn, faellig, stichtag)
    roh = ertragsdaten.archiv(conn, faellig, stichtag)
    sectors.ensure_table(conn)
    jetzt, neu = datetime.now(timezone.utc).isoformat(timespec="seconds"), 0
    for tk in faellig:
        e = ertrag[tk]
        if r["abbruch"] and e.letzter_fehler:
            continue
        kerze = conn.execute("SELECT date, close FROM prices WHERE ticker=? AND close IS NOT NULL AND date<=? "
                             "ORDER BY date DESC LIMIT 1", (tk, stichtag.isoformat())).fetchone()
        luecken = e.luecken()
        cur = sql.insert_ignore(conn, "pruef_querschnitt", (
            stichtag.isoformat(), tk, REGELVERSION, jetzt, kerze[0] if kerze else None, kerze[1] if kerze else None,
            e.felder().get("eps_revision_90d_pct"), json.dumps(sorted(luecken)),
            json.dumps({"ertrag": e.model_dump(mode="json"), "gruende": luecken, "yahoo": roh[tk],
                        "fundamental": _fundamental(conn, tk)}, ensure_ascii=False, sort_keys=True)))
        neu += max(cur.rowcount, 0)
    conn.commit()
    return {**r, "faellig": len(faellig), "protokolliert": neu}


def querschnitt(conn: sqlite3.Connection, seit: str | None = None) -> list[dict]:
    """Einträge des Querschnitts für den Export, älteste zuerst."""
    ensure_schema(conn)
    return [{**dict(r), "data_gaps": json.loads(r["data_gaps"]), "daten": json.loads(r["daten"])} for r in conn.execute(
        "SELECT * FROM pruef_querschnitt WHERE as_of_date>=? ORDER BY as_of_date, ticker", (seit or "",))]


def laeufe(conn: sqlite3.Connection, seit: str | None = None) -> list[dict]:
    """Läufe des Schattenprotokolls für den Export, älteste zuerst."""
    ensure_schema(conn)
    return [{**dict(r), "daten": json.loads(r["daten"])} for r in conn.execute(
        "SELECT * FROM pruef_laeufe WHERE as_of_date>=? ORDER BY erfasst_am", (seit or "",))]


def _merke_lauf(conn: sqlite3.Connection, pruefung: dict, scans: list[dict], ergebnis: dict, gesperrt: int) -> None:
    """Einen Lauf festhalten: was der Scan gesehen und verworfen hat (ohne `dropped_size`, das hängt am Depot), was
    ausgelassen wurde und wie der Abruf bei Yahoo ausging."""
    info = [s.get("info") or {} for s in scans]
    daten = {**ergebnis, "signale": len(pruefung["items"]), "shorts": pruefung["shorts"], "gesperrt": gesperrt,
             "ausgelassen": [{"ticker": x["ticker"], "grund": x["grund"]} for x in pruefung["ausgelassen"]],
             "scans": [{"time": s.get("time"), "scanned": i.get("scanned"), "data_warning": i.get("data_warning"),
                        "dropped": {k: v for k, v in (i.get("dropped") or {}).items() if k != "dropped_size"}}
                       for s, i in zip(scans, info)]}
    sql.insert_ignore(conn, "pruef_laeufe", (datetime.now(timezone.utc).isoformat(timespec="milliseconds"), pruefung["version"],
                                             pruefung["as_of_date"], json.dumps(daten, ensure_ascii=False, sort_keys=True)))
    conn.commit()


def protokoll_stand(conn: sqlite3.Connection) -> dict:
    ensure_schema(conn)
    r = conn.execute("SELECT COUNT(*) AS n, COUNT(DISTINCT as_of_date) AS tage, MIN(as_of_date) AS von, "
                     "MAX(as_of_date) AS bis FROM pruef_protokoll").fetchone()
    return dict(r)


def tageslauf(conn: sqlite3.Connection, scans: Iterable[dict], heute: date | None = None,
              quelle: ertragsdaten.Quelle = ertragsdaten.yahoo, seit: str | None = None, **lade_kw) -> dict:
    """Schritt im Tageslauf: Kennzahlen der Long-Signale laden, prüfen, protokollieren, danach der Querschnitt.

    `seit`: Beginn des Tageslaufs (Ortszeit, ISO). Es zählen die Scans dieses Laufs, auch wenn inzwischen Mitternacht
    vorbei ist; ältere (z. B. eines Kunden, dessen Scan heute scheiterte) nicht. Ohne `seit` zählen die Scans von heute.
    Stichtag ist der Tag, an dem die Kennzahlen fertig geladen sind. So liegt nie ein Wert nach dem Stichtag."""
    ab = seit or (heute or date.today()).isoformat()
    scans = [s for s in scans if str(s.get("time") or "") >= ab]
    cands = [c for s in scans for c in s.get("cands", [])]
    # Reihenfolge täglich neu gelost: Alphabetisch träfe eine Drosselung immer dieselben Aktien am Ende
    tag = (heute or date.today()).isoformat()
    tickers = sorted({c["ticker"] for c in cands if c.get("side") == "long"}, key=lambda tk: _los(tag, tk))
    geladen = ertragsdaten.lade(conn, tickers, quelle=quelle, **lade_kw)
    stichtag = heute or date.today()   # erst jetzt: Mitternacht kann während des Ladens vergangen sein
    pruefung = pruefe(conn, cands, stichtag)
    neu = protokolliere(conn, pruefung, rohwerte=zusatz(conn, cands, stichtag))
    ergebnis = {**geladen, "protokolliert": neu}
    if not geladen["abbruch"]:   # gedrosselt: nicht noch mehr abfragen
        ergebnis["querschnitt"] = _querschnitt(conn, heute, quelle, **lade_kw)
    gesperrt = len({c["ticker"] for c in cands if c.get("side") == "long" and _gesperrt(c)})
    _merke_lauf(conn, pruefung, scans, ergebnis, gesperrt)
    return ergebnis
