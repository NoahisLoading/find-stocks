"""News, Earnings-Termine und Insider-Käufe.

Forschungsstand: News-Stimmung wirkt meist nur 1–3 Tage und ist nach Kosten kaum handelbar.
Deshalb nutzt das Tool News als Veto (kein Signal gegen starke Gegen-News) und als Hinweis,
nicht als eigenes Kaufsignal. Ausnahme: Cluster-Insiderkäufe (mehrere Insider kaufen) sind
ein belegtes Signal und werden als eigenes Setup geführt (nur US, SEC Form 4).

Quellen: yfinance-News und -Termine (ohne Key), SEC EDGAR (ohne Key, aber mit
Kontakt-Angabe in SEC_USER_AGENT), optional KI-Bewertung über die Claude-API
(ANTHROPIC_API_KEY).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone

import pandas as pd
from . import sql

EVENT_RULES: list[tuple[str, int, int, tuple[str, ...]]] = [
    # (Ereignis, Richtung, Stärke 1-3, Stichwörter in Kleinschrift)
    ("prognose_hoch", 1, 3, ("raises guidance", "raises outlook", "raises forecast", "hebt prognose", "prognose angehoben", "lifts outlook", "boosts guidance")),
    ("prognose_runter", -1, 3, ("cuts guidance", "lowers guidance", "cuts outlook", "lowers outlook", "profit warning", "gewinnwarnung", "senkt prognose", "prognose gesenkt", "withdraws guidance")),
    ("klage_ermittlung", -1, 3, ("lawsuit", "sued", "investigation", "probe", "subpoena", "fraud", "sec charges", "klage", "ermittlung", "razzia", "class action")),
    ("uebernahme", 1, 3, ("to acquire", "acquired by", "takeover", "buyout", "merger agreement", "übernahme", "übernahmeangebot", "tender offer")),
    ("zahlen_gut", 1, 2, ("beats estimates", "tops estimates", "beat expectations", "record revenue", "record quarter", "übertrifft erwartungen", "rekordumsatz")),
    ("zahlen_schlecht", -1, 2, ("misses estimates", "missed expectations", "falls short", "verfehlt erwartungen", "below expectations")),
    ("analyst_up", 1, 1, ("upgrade", "upgraded", "raises price target", "hochgestuft", "kursziel angehoben", "outperform")),
    ("analyst_down", -1, 1, ("downgrade", "downgraded", "cuts price target", "lowers price target", "abgestuft", "kursziel gesenkt", "underperform")),
    ("insolvenz", -1, 3, ("bankruptcy", "chapter 11", "insolvenz", "going concern", "default")),
    ("kapitalerhoehung", -1, 2, ("share offering", "secondary offering", "kapitalerhöhung", "dilution", "stock offering")),
    ("rueckkauf", 1, 1, ("buyback", "share repurchase", "aktienrückkauf")),
    ("zulassung", 1, 2, ("fda approval", "approved by fda", "zulassung erteilt")),
    ("zulassung_abgelehnt", -1, 3, ("complete response letter", "fda rejects", "zulassung verweigert")),
]


# Endungen, die ein Stichwort am Wortende haben darf (Mehrzahl, Zeitformen, deutsche Endungen).
_ENDUNGEN = r"(?:s|es|d|ed|ing|n|en|e|er)?"


def _muster(wort: str) -> re.Pattern:
    """Stichwort nur an Wortgrenzen: "sued" trifft "sued"/"Sued", nicht "issued".

    Mehrwortige Stichwörter dürfen beliebigen Leerraum zwischen den Wörtern haben. Python-Regex
    arbeitet mit Unicode, Umlaute zählen also als Buchstaben (\b vor "ü" funktioniert)."""
    teile = [re.escape(w) for w in wort.split()]
    if wort in _DEUTSCH_ZUSAMMEN:   # deutsche Komposita: "Sammelklage", "Insolvenzantrag", "Übernahmeofferte"
        return re.compile(r"\w*" + teile[0] + r"\w*")
    return re.compile(r"(?<!\w)" + r"\s+".join(teile) + _ENDUNGEN + r"(?!\w)")


# Deutsche Einzelwörter, die oft in zusammengesetzten Wörtern stehen: dort ohne Wortgrenze suchen.
_DEUTSCH_ZUSAMMEN = {"klage", "ermittlung", "razzia", "übernahme", "übernahmeangebot", "insolvenz", "gewinnwarnung",
                     "kapitalerhöhung", "aktienrückkauf", "rekordumsatz", "hochgestuft", "abgestuft"}


_REGELN = [(e, d, s, tuple(_muster(w) for w in words)) for e, d, s, words in EVENT_RULES]


def classify(title: str) -> tuple[str, int, int]:
    """Einfache, kostenlose Stichwort-Einordnung. Gibt (Ereignis, Richtung, Stärke)."""
    t = (title or "").lower()
    for event, direction, strength, muster in _REGELN:
        if any(m.search(t) for m in muster):
            return event, direction, strength
    return "sonstiges", 0, 0


def classify_llm(titles: list[str], model: str | None = None) -> list[tuple[str, int, int]] | None:
    """Optional: Einordnung mit der Claude-API. None, wenn kein Key gesetzt oder Fehler."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key or not titles:
        return None
    import requests

    model = model or os.environ.get("FIND_STOCKS_LLM_MODEL") or "claude-haiku-5-5"
    events = ", ".join(e for e, *_ in EVENT_RULES) + ", sonstiges"
    prompt = (
        "Ordne jede Finanz-Schlagzeile ein. Antworte nur mit einer JSON-Liste, ein Objekt pro Zeile, "
        f'Felder: "event" (eines von: {events}), "direction" (-1, 0, 1 für Kursrichtung), '
        '"strength" (0-3).\n\n' + "\n".join(f"{i + 1}. {t}" for i, t in enumerate(titles))
    )
    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": model, "max_tokens": 2000, "messages": [{"role": "user", "content": prompt}]},
            timeout=60,
        )
        resp.raise_for_status()
        text = resp.json()["content"][0]["text"]
        data = json.loads(re.search(r"\[.*\]", text, re.S).group(0))
        return [(d.get("event", "sonstiges"), int(d.get("direction", 0)), int(d.get("strength", 0))) for d in data]
    except Exception:  # noqa: BLE001
        return None


def _parse_yf_item(item: dict) -> dict | None:
    c = item.get("content", item)
    title = c.get("title")
    if not title:
        return None
    pub = c.get("pubDate") or c.get("displayTime")
    if not pub and item.get("providerPublishTime"):
        pub = datetime.fromtimestamp(item["providerPublishTime"], tz=timezone.utc).isoformat()
    url = (c.get("canonicalUrl") or {}).get("url") if isinstance(c.get("canonicalUrl"), dict) else c.get("link")
    source = (c.get("provider") or {}).get("displayName") if isinstance(c.get("provider"), dict) else c.get("publisher")
    uid = item.get("id") or c.get("id") or hashlib.sha1(title.encode()).hexdigest()[:16]
    return {"uid": str(uid), "title": title, "published": pub, "url": url, "source": source or "Yahoo"}


def fetch_news(conn: sqlite3.Connection, ticker: str, use_llm: bool = False) -> list[dict]:
    """Lädt aktuelle News (yfinance), ordnet sie ein und speichert sie (mit Zeitpunkt des Abrufs)."""
    import yfinance as yf

    try:
        raw = yf.Ticker(ticker).news or []
    except Exception:  # noqa: BLE001
        raw = []
    items = [x for x in (_parse_yf_item(i) for i in raw) if x]
    labels = classify_llm([i["title"] for i in items]) if use_llm else None
    seen = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for i, it in enumerate(items):
        ev, d, s = labels[i] if labels and i < len(labels) else classify(it["title"])
        sql.insert_ignore(
            conn, "news", (ticker, it["uid"], it["published"], seen, it["source"], it["title"], it["url"], ev, d, s),
            ("ticker", "uid", "published", "seen", "source", "title", "url", "event", "direction", "strength"),
        )
    conn.commit()
    return recent(conn, ticker)


def recent(conn: sqlite3.Connection, ticker: str, days: int = 5) -> list[dict]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = conn.execute(
        "SELECT * FROM news WHERE ticker=? AND COALESCE(published, seen) >= ? ORDER BY COALESCE(published, seen) DESC",
        (ticker, since[:19]),
    ).fetchall()
    return [dict(r) for r in rows]


def assess(items: list[dict], side: str) -> tuple[bool, str]:
    """(Veto?, Kurztext). Veto, wenn starke Gegen-News (Stärke >= 2) vorliegen."""
    relevant = [i for i in items if i.get("direction")]
    if not relevant:
        return False, "keine relevanten News"
    want = 1 if side == "long" else -1
    takeover = [i for i in relevant if i.get("event") == "uebernahme"]
    relevant = [i for i in relevant if i.get("event") != "uebernahme"]
    against = [i for i in relevant if i["direction"] == -want and i["strength"] >= 2]
    pro = [i for i in relevant if i["direction"] == want]
    if takeover and side == "short":
        return True, f"Übernahme-News (Short gefährlich): {takeover[0]['title'][:60]}"
    if takeover and not against:
        return False, (f"Übernahme-News – prüfen, ob die Aktie selbst Ziel ist (dann hängt der Kurs am Angebot): "
                       f"{takeover[0]['title'][:60]}")
    if against:
        top = against[0]
        return True, f"Gegen-News: {top['event'].replace('_', ' ')} – {top['title'][:70]}"
    if pro:
        top = max(pro, key=lambda i: i["strength"])
        return False, f"passend: {top['event'].replace('_', ' ')} – {top['title'][:60]}"
    return False, "News gemischt/neutral"


def fetch_earnings_date(conn: sqlite3.Connection, ticker: str) -> str | None:
    """Nächster Earnings-Termin (yfinance), gespeichert in events."""
    import yfinance as yf

    try:
        cal = yf.Ticker(ticker).calendar
    except Exception:  # noqa: BLE001
        return None
    dates = []
    if isinstance(cal, dict):
        dates = cal.get("Earnings Date") or []
    elif isinstance(cal, pd.DataFrame) and "Earnings Date" in cal.index:
        dates = list(cal.loc["Earnings Date"].values)
    dates = [pd.Timestamp(d).date() for d in dates if d is not None]
    future = sorted(d for d in dates if d >= date.today())
    if not future:
        return None
    d = future[0].isoformat()
    sql.upsert(conn, "events", (ticker, "earnings", d, ""))
    conn.commit()
    return d


def next_earnings(conn: sqlite3.Connection, ticker: str) -> str | None:
    row = conn.execute("SELECT MIN(date) AS d FROM events WHERE ticker=? AND kind='earnings' AND date>=?",
                       (ticker, date.today().isoformat())).fetchone()
    return row["d"] if row else None


def earnings_within(conn: sqlite3.Connection, ticker: str, trading_days: int) -> str | None:
    d = next_earnings(conn, ticker)
    if not d:
        return None
    cal_days = int(trading_days * 1.45) + 1
    return d if pd.Timestamp(d).date() <= date.today() + timedelta(days=cal_days) else None


# ---------------- SEC EDGAR: Insider-Käufe (Form 4) ----------------

_SEC_TICKERS: dict[str, int] | None = None


def _sec_get(url: str):
    import requests

    ua = os.environ.get("SEC_USER_AGENT")
    if not ua:
        raise RuntimeError("SEC_USER_AGENT nicht gesetzt (z. B. 'Vorname Nachname mail@example.com')")
    time.sleep(0.15)  # SEC erlaubt max. 10 Anfragen pro Sekunde
    r = requests.get(url, headers={"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}, timeout=30)
    r.raise_for_status()
    return r


def _cik(ticker: str) -> int | None:
    global _SEC_TICKERS
    if _SEC_TICKERS is None:
        data = _sec_get("https://www.sec.gov/files/company_tickers.json").json()
        _SEC_TICKERS = {v["ticker"].upper().replace(".", "-"): int(v["cik_str"]) for v in data.values()}
    return _SEC_TICKERS.get(ticker.upper())


def parse_form4_purchases(xml: str) -> list[tuple[str, str, float]]:
    """Liefert (Insider, Datum, Stückzahl) für Käufe am Markt (Transaktionscode P)."""
    import xml.etree.ElementTree as ET

    root = ET.fromstring(xml)
    owner = root.findtext(".//reportingOwner/reportingOwnerId/rptOwnerName") or "?"
    out = []
    for tx in root.findall(".//nonDerivativeTable/nonDerivativeTransaction"):
        code = tx.findtext("./transactionCoding/transactionCode")
        if code != "P":
            continue
        d = tx.findtext("./transactionDate/value") or ""
        sh = tx.findtext("./transactionAmounts/transactionShares/value") or "0"
        out.append((owner, d, float(sh)))
    return out


def insider_cluster(conn: sqlite3.Connection, ticker: str, days: int = 10, min_insiders: int = 2) -> str | None:
    """Prüft, ob mehrere Insider in den letzten `days` Tagen am Markt gekauft haben. Nur US."""
    if ticker.endswith(".DE"):
        return None
    cik = _cik(ticker)
    if not cik:
        return None
    sub = _sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()
    rec = sub.get("filings", {}).get("recent", {})
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    buyers: dict[str, float] = {}
    for form, fdate, acc, doc in zip(rec.get("form", []), rec.get("filingDate", []),
                                     rec.get("accessionNumber", []), rec.get("primaryDocument", [])):
        if form != "4" or fdate < cutoff:
            continue
        raw_doc = doc.split("/")[-1]
        url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{raw_doc}"
        try:
            for owner, _d, sh in parse_form4_purchases(_sec_get(url).text):
                buyers[owner] = buyers.get(owner, 0) + sh
        except Exception:  # noqa: BLE001
            continue
    if len(buyers) >= min_insiders:
        detail = f"{len(buyers)} Insider kauften: " + ", ".join(list(buyers)[:3])
        sql.upsert(conn, "events", (ticker, "insider_cluster", date.today().isoformat(), detail))
        conn.commit()
        return detail
    return None


def recent_insider_cluster(conn: sqlite3.Connection, ticker: str, days: int = 10) -> str | None:
    row = conn.execute("SELECT detail FROM events WHERE ticker=? AND kind='insider_cluster' AND date>=? "
                       "ORDER BY date DESC LIMIT 1",
                       (ticker, (date.today() - timedelta(days=days)).isoformat())).fetchone()
    return row["detail"] if row else None
