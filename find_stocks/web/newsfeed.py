"""News-Tab: Schlagzeilen aus kostenlosen RSS-Feeds, je Aktie und allgemein.

Quellen (in settings.yaml unter news_feeds änderbar):
- Google News RSS-Suche je Aktie und für Markt-Themen. Liefert auch Reuters-, Bloomberg-, CNN-, FT-Schlagzeilen;
  die Quelle steht im <source>-Feld. Nur Überschrift und Link, der Artikel öffnet beim Verlag.
- Yahoo Finance RSS je Ticker.
- Redaktions-Feeds (CNBC, MarketWatch, Tagesschau, Handelsblatt, ...).
- SEC EDGAR 8-K je US-Aktie (nur mit SEC_USER_AGENT, wie beim Insider-Signal).
Artikeltexte werden nicht kopiert: gespeichert werden Überschrift, Quelle, Zeit und Link.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

from .. import config, news, portfolio, universe
from .. import sql

SCHEMA = """
CREATE TABLE IF NOT EXISTS news_items (
    id TEXT PRIMARY KEY, ticker TEXT, feed TEXT NOT NULL, source TEXT, title TEXT NOT NULL, link TEXT,
    published TEXT NOT NULL, event TEXT, direction INTEGER, strength INTEGER, fetched TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS news_items_t ON news_items (ticker, published);
CREATE TABLE IF NOT EXISTS news_fetch (feed TEXT PRIMARY KEY, fetched TEXT NOT NULL);
"""

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) find-stocks/0.1 private RSS reader"
TOPIC = {"prognose_hoch": "Prognose", "prognose_runter": "Prognose", "klage_ermittlung": "Recht",
         "uebernahme": "Übernahme", "zahlen_gut": "Zahlen", "zahlen_schlecht": "Zahlen", "analyst_up": "Analyst",
         "analyst_down": "Analyst", "insolvenz": "Insolvenz", "kapitalerhoehung": "Kapital", "rueckkauf": "Rückkauf",
         "zulassung": "Zulassung", "zulassung_abgelehnt": "Zulassung", "sonstiges": ""}


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def _clean_name(name: str) -> str:
    n = re.sub(r"\b(Inc\.?|Corp\.?|Corporation|AG|SE|N\.V\.|plc|Ltd\.?|Co\.|KGaA|& Co\.?|Holding[s]?|Group|Class [A-C])\b", "",
               name or "", flags=re.I)
    return re.sub(r"\s+", " ", n).strip(" ,.-")


def feeds_for(conn: sqlite3.Connection, ticker: str | None) -> list[tuple[str, str, str]]:
    """(Feed-Schlüssel, URL, Ticker oder '') für eine Aktie oder den allgemeinen Markt."""
    cfg = config.settings().get("news_feeds", {})
    out = []
    if ticker:
        sec = universe.ensure_security(conn, ticker)
        name = _clean_name(sec.get("name") or ticker)
        de = sec["market"] == "de"
        q = f'"{name}" Aktie' if de else f'"{name}" stock'
        g = cfg.get("google", "https://news.google.com/rss/search?q={q}&hl={hl}&gl={gl}&ceid={gl}:{lang}")
        hl, gl, lang = ("de", "DE", "de") if de else ("en-US", "US", "en")
        out.append((f"google:{ticker}", g.format(q=quote_plus(q + " when:14d"), hl=hl, gl=gl, lang=lang), ticker))
        y = cfg.get("yahoo", "https://feeds.finance.yahoo.com/rss/2.0/headline?s={t}&region=US&lang=en-US")
        out.append((f"yahoo:{ticker}", y.format(t=ticker), ticker))
    else:
        for key, url in (cfg.get("general") or {}).items():
            out.append((f"feed:{key}", url, ""))
        g = cfg.get("google", "https://news.google.com/rss/search?q={q}&hl={hl}&gl={gl}&ceid={gl}:{lang}")
        for q, (hl, gl, lang) in ((cfg.get("market_query_de", "Börse DAX Zinsen when:2d"), ("de", "DE", "de")),
                                  (cfg.get("market_query_us", "stock market Fed when:2d"), ("en-US", "US", "en"))):
            out.append((f"google:markt:{gl}", g.format(q=quote_plus(q), hl=hl, gl=gl, lang=lang), ""))
    return out


def parse_rss(xml_text: str, feed: str) -> list[dict]:
    """RSS 2.0 und Atom. Gibt title, link, published (UTC ISO), source."""
    items = []
    # Byte-Order-Mark (z. B. Federal Reserve) bricht sonst den XML-Parser: 0 Meldungen.
    xml_text = (xml_text or "").lstrip("\ufeff").lstrip("\u00ef\u00bb\u00bf").lstrip()
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return items
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        src_el = it.find("source")
        source = (src_el.text or "").strip() if src_el is not None else ""
        pub = it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date") or ""
        if source and title.endswith(" - " + source):  # Google-News-Stil, auch für feed:cnn
            title = title[: -len(source) - 3]
        items.append({"title": title, "link": link, "published": _ts(pub), "source": source})
    for it in root.findall("a:entry", ns):
        link_el = it.find("a:link", ns)
        items.append({"title": (it.findtext("a:title", default="", namespaces=ns) or "").strip(),
                      "link": link_el.get("href") if link_el is not None else "",
                      "published": _ts(it.findtext("a:updated", default="", namespaces=ns)), "source": ""})
    return [i for i in items if i["title"]]


def _ts(s: str) -> str:
    s = (s or "").strip()
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            d = datetime.now(timezone.utc)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat(timespec="seconds")


def _source_label(feed: str, source: str) -> str:
    if source:
        return source
    labels = config.settings().get("news_feeds", {}).get("labels", {})
    key = feed.split(":")[1] if ":" in feed else feed
    return labels.get(key, {"yahoo": "Yahoo Finance"}.get(feed.split(":")[0], key))


def _get(url: str) -> str:
    import requests

    r = requests.get(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, text/xml"},
                     timeout=15)
    r.raise_for_status()
    if "charset=" in (r.headers.get("content-type") or "").lower():
        return r.text
    return r.content.decode("utf-8-sig", errors="replace")  # ohne Angabe rät requests Latin-1


def refresh(conn: sqlite3.Connection, tickers: list[str], general: bool = True, max_age_min: int = 30,
            log=lambda *_: None) -> int:
    """Feeds holen, die älter als max_age_min sind. Parallel, Fehler einzelner Feeds werden übersprungen."""
    ensure_schema(conn)
    jobs = []
    for tk in dict.fromkeys(tickers):
        jobs += feeds_for(conn, tk)
    if general:
        jobs += feeds_for(conn, None)
    cutoff = (datetime.now() - timedelta(minutes=max_age_min)).isoformat()
    fresh = {r["feed"] for r in conn.execute("SELECT feed FROM news_fetch WHERE fetched>=?", (cutoff,))}
    jobs = [j for j in jobs if j[0] not in fresh]
    if not jobs:
        return 0

    def work(j):
        key, url, tk = j
        try:
            return key, tk, parse_rss(_get(url), key), None
        except Exception as exc:  # noqa: BLE001
            return key, tk, [], str(exc)

    n = 0
    now = datetime.now().isoformat(timespec="seconds")
    # Erst alle Feeds laden, dann in einem kurzen Schreibvorgang speichern: Vorher lief die Schreibsperre über die
    # ganzen Netzabrufe, und andere Schreiber (Tageslauf, App) bzw. der Commit liefen in "database is locked".
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(work, jobs))
    for key, tk, items, err in results:
        if err:
            log(f"News-Feed {key}: {err}")
            continue
        if not tk:   # allgemeine Feeds: nur Markt-/Wirtschaftsthemen oder bekannte Firmen, keine Ratgeber-Spalten
            names = _universe_names(conn)
            items = [i for i in items if not _ADVICE.search(i["title"]) and _relevant(i["title"], names)]
        for i in items[:40]:
            ev, d, st = news.classify(i["title"])
            hid = hashlib.sha1(f"{tk}|{_norm_title(i['title'])}".encode()).hexdigest()[:20]
            cur = sql.insert_ignore(conn, "news_items",
                               (hid, tk or None, key, _source_label(key, i["source"]), i["title"][:300],
                                i["link"][:1000], i["published"], ev, d, st, now))
            n += cur.rowcount
        sql.upsert(conn, "news_fetch", (key, now))
    conn.commit()
    # aufräumen: älter als 60 Tage
    conn.execute("DELETE FROM news_items WHERE published < ?",
                 ((datetime.now(timezone.utc) - timedelta(days=60)).isoformat(),))
    conn.commit()
    return n


_ADVICE = re.compile(r"\b(my|I'm|I’m|I am|I have|I've|should I|can I|we're|our (?:son|daughter|kids))\b|\?\s*$|"
                     r"\b(retirement|Rente mit|Erbe|Ratgeber|horoscope|recipe)\b", re.I)


_MARKET = re.compile(
    r"aktie|börse|boerse|dax|mdax|sdax|tecdax|dow|s&p|nasdaq|zins|leitzins|fed\b|ezb|notenbank|inflation|anleihe|rendite|"
    r"ölpreis|oelpreis|\böl\b|gold|dollar|euro\b|konjunktur|wirtschaft|rezession|arbeitsmarkt|arbeitslos|bip\b|zoll|"
    r"quartal|umsatz|gewinn|prognose|übernahme|fusion|insolvenz|ifo|zew|stock|shares|market|wall street|rates?\b|yield|"
    r"treasur|bond|inflation|economy|economic|gdp|jobs|payroll|tariff|recession|earnings|revenue|profit|guidance|"
    r"merger|acquisition|bankrupt|ipo\b|ecb|federal reserve|powell|lagarde|crude|oil|bitcoin|crypto|investor|analyst",
    re.I)
_NAMES: dict = {"t": 0.0, "names": []}


def _universe_names(conn: sqlite3.Connection) -> list[str]:
    import time
    if time.time() - _NAMES["t"] > 3600:
        ns = []
        for (n,) in conn.execute("SELECT name FROM securities WHERE COALESCE(indices,'') NOT IN ('', 'ausgeschieden')"):
            c = _clean_name(n or "")
            if len(c) >= 4:
                ns.append(c.lower())
        _NAMES.update(t=time.time(), names=ns)
    return _NAMES["names"]


def _relevant(title: str, names: list[str]) -> bool:
    if _MARKET.search(title):
        return True
    low = title.lower()
    return any(n in low for n in names)


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9äöüß]+", " ", (t or "").lower()).strip()[:120]


def groups(conn: sqlite3.Connection, profile: str, scan: dict | None) -> dict[str, set[str]]:
    own = {p["ticker"] for p in portfolio.open_positions(conn, profile)}
    try:
        watch = {r["ticker"] for r in conn.execute("SELECT ticker FROM watchlist WHERE profile=?", (profile,))}
    except sqlite3.OperationalError:
        watch = set()
    sig = {c["ticker"] for c in (scan or {}).get("cands", [])[:15]}
    return {"depot": own, "watch": watch, "signal": sig}


def news_payload(conn: sqlite3.Connection, profile: str, scan: dict | None, flt: str = "alle",
                 ticker: str | None = None, source: str | None = None, topic: str | None = None,
                 refresh_now: bool = True, limit: int = 120) -> dict:
    ensure_schema(conn)
    g = groups(conn, profile, scan)
    if ticker:
        tickers = [ticker]
    else:
        tickers = list(g["depot"] | g["watch"] | g["signal"])
    errors = []
    if refresh_now:
        refresh(conn, tickers, general=not ticker, log=errors.append)
    q = "SELECT * FROM news_items WHERE published >= ?"
    args: list = [(datetime.now(timezone.utc) - timedelta(days=21)).isoformat()]
    if ticker:
        q += " AND ticker=?"
        args.append(ticker)
    elif flt in ("depot", "watch", "signal"):
        ts = sorted(g[flt]) or ["-"]
        q += " AND ticker IN (%s)" % ",".join("?" * len(ts))
        args += ts
    elif flt == "markt":
        q += " AND ticker IS NULL"
    q += " ORDER BY published DESC LIMIT 600"
    rows = [dict(r) for r in conn.execute(q, args)]
    seen, out = set(), []
    names = {}
    for r in rows:
        k = _norm_title(r["title"])[:80]
        if k in seen:
            continue
        seen.add(k)
        if source and source.lower() not in (r["source"] or "").lower():
            continue
        if topic and TOPIC.get(r["event"] or "", "") != topic:
            continue
        if not r["ticker"] and (_ADVICE.search(r["title"] or "") or not _relevant(r["title"] or "", _universe_names(conn))):
            continue
        tk = r["ticker"]
        if tk and tk not in names:
            names[tk] = universe.ensure_security(conn, tk).get("name") or tk
        r["name"] = names.get(tk)
        r["topic"] = TOPIC.get(r["event"] or "", "")
        r["group"] = ("depot" if tk in g["depot"] else "watch" if tk in g["watch"] else
                      "signal" if tk in g["signal"] else ("markt" if not tk else ""))
        out.append(r)
        if len(out) >= limit:
            break
    sources: dict[str, int] = {}
    for r in out:
        sources[r["source"]] = sources.get(r["source"], 0) + 1
    return {"items": out, "sources": sorted(sources, key=lambda s: -sources[s])[:14],
            "topics": sorted({r["topic"] for r in out if r["topic"]}), "errors": errors[:5]}
