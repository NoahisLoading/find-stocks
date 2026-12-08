"""Sektoren vereinheitlichen und Fundamentaldaten (Land, Qualität, Value, Short-Daten) laden.

Wikipedia liefert für den S&P 500 GICS-Sektoren, für DAX/MDAX/SDAX/TecDAX eigene Branchennamen
("Prime Standard Sector"). Yahoo liefert eigene Namen. Alles wird auf die 11 GICS-Sektoren
abgebildet, damit Sektor-Ranglisten, Sektor-Stärke und Klumpenlimits über beide Märkte gleich
funktionieren.

Fundamentaldaten kommen aus yfinance `Ticker.info` (inoffiziell, ohne Gewähr). Sie sind NICHT
zeitpunktgenau (kein Point-in-Time), deshalb nutzt der Backtest sie nicht, nur der Live-Scan.
"""
from __future__ import annotations

import sqlite3
import time
from datetime import date, timedelta

SECTORS = ["Technologie", "Kommunikation", "Zyklischer Konsum", "Basiskonsum", "Gesundheit", "Finanzen",
           "Industrie", "Grundstoffe", "Energie", "Versorger", "Immobilien"]

# Reihenfolge wichtig: spezifische Begriffe zuerst
_KEYWORDS: list[tuple[str, str]] = [
    ("real estate", "Immobilien"), ("immobilien", "Immobilien"), ("reit", "Immobilien"),
    ("communication", "Kommunikation"), ("telecom", "Kommunikation"), ("media", "Kommunikation"),
    ("interactive", "Kommunikation"), ("entertainment", "Kommunikation"),
    ("semiconductor", "Technologie"), ("software", "Technologie"), ("information technology", "Technologie"),
    ("technology", "Technologie"), ("electronic", "Technologie"), ("it services", "Technologie"),
    ("health", "Gesundheit"), ("pharma", "Gesundheit"), ("biotech", "Gesundheit"), ("medical", "Gesundheit"),
    ("bank", "Finanzen"), ("insurance", "Finanzen"), ("financial", "Finanzen"), ("finance", "Finanzen"),
    ("versicherung", "Finanzen"),
    ("utilit", "Versorger"), ("versorger", "Versorger"),
    ("energy", "Energie"), ("oil", "Energie"), ("gas", "Energie"),
    ("chemical", "Grundstoffe"), ("basic material", "Grundstoffe"), ("basic resource", "Grundstoffe"),
    ("materials", "Grundstoffe"), ("steel", "Grundstoffe"), ("metal", "Grundstoffe"), ("mining", "Grundstoffe"),
    ("consumer defensive", "Basiskonsum"), ("consumer staples", "Basiskonsum"), ("food", "Basiskonsum"),
    ("beverage", "Basiskonsum"), ("household", "Basiskonsum"), ("personal", "Basiskonsum"),
    ("consumer cyclical", "Zyklischer Konsum"), ("consumer discretionary", "Zyklischer Konsum"),
    ("automo", "Zyklischer Konsum"), ("retail", "Zyklischer Konsum"), ("consumer", "Zyklischer Konsum"),
    ("textile", "Zyklischer Konsum"), ("apparel", "Zyklischer Konsum"), ("travel", "Zyklischer Konsum"),
    ("leisure", "Zyklischer Konsum"),
    ("industrial", "Industrie"), ("industrie", "Industrie"), ("construction", "Industrie"),
    ("transport", "Industrie"), ("logistic", "Industrie"), ("aerospace", "Industrie"), ("defen", "Industrie"),
    ("machinery", "Industrie"), ("engineering", "Industrie"),
]


def normalize(raw: str | None) -> str:
    """Bildet beliebige Sektor-/Branchennamen auf einen der 11 GICS-Sektoren ab ("" = unbekannt)."""
    if not raw or not isinstance(raw, str) or raw.lower() in ("nan", "none"):
        return ""
    if raw in SECTORS:
        return raw
    low = raw.lower()
    for kw, sector in _KEYWORDS:
        if kw in low:
            return sector
    return ""


SCHEMA = """
CREATE TABLE IF NOT EXISTS fundamentals (
    ticker TEXT PRIMARY KEY, updated TEXT, sector TEXT, industry TEXT, country TEXT,
    market_cap REAL, gross_margin REAL, roa REAL, roe REAL, price_to_book REAL, forward_pe REAL,
    short_ratio REAL, short_pct_float REAL, beta REAL
);
"""
# Für den Filter-Screener (Version 2 der Fundamentaldaten); werden bei bestehenden Datenbanken nachgerüstet
EXTRA_COLS = ("revenue_growth", "earnings_growth", "profit_margin", "operating_margin", "trailing_pe",
              "dividend_yield", "payout_ratio", "debt_to_equity", "free_cashflow", "ev_to_ebitda", "v")


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    have = {r[1] for r in conn.execute("PRAGMA table_info(fundamentals)")}
    for c in EXTRA_COLS:
        if c not in have:
            conn.execute(f"ALTER TABLE fundamentals ADD COLUMN {c} {'INTEGER' if c == 'v' else 'REAL'}")


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None  # NaN -> None


def _div_yield(info: dict) -> float | None:
    """Dividendenrendite als Anteil (0,025 = 2,5 %): Dividende je Aktie / Kurs.
    yfinances Feld dividendYield wechselt je nach Version zwischen Anteil und Prozent, daher selbst rechnen."""
    rate = _num(info.get("dividendRate")) or _num(info.get("trailingAnnualDividendRate"))
    px = _num(info.get("currentPrice")) or _num(info.get("regularMarketPrice")) or _num(info.get("previousClose"))
    if rate and px:
        return rate / px
    if info.get("quoteType") == "EQUITY" and px and not rate:
        return 0.0   # zahlt keine Dividende
    return None


def parse_info(info: dict) -> dict:
    return {
        "sector": normalize(info.get("sector") or info.get("industry")),
        "industry": info.get("industry") or "",
        "country": info.get("country") or "",
        "market_cap": _num(info.get("marketCap")),
        "gross_margin": _num(info.get("grossMargins")),
        "roa": _num(info.get("returnOnAssets")),
        "roe": _num(info.get("returnOnEquity")),
        "price_to_book": _num(info.get("priceToBook")),
        "forward_pe": _num(info.get("forwardPE")),
        "short_ratio": _num(info.get("shortRatio")),          # Days-to-Cover (nur US)
        "short_pct_float": _num(info.get("shortPercentOfFloat")),
        "beta": _num(info.get("beta")),
        "revenue_growth": _num(info.get("revenueGrowth")),        # Quartal ggü. Vorjahresquartal, Anteil
        "earnings_growth": _num(info.get("earningsGrowth")),
        "profit_margin": _num(info.get("profitMargins")),
        "operating_margin": _num(info.get("operatingMargins")),
        "trailing_pe": _num(info.get("trailingPE")),
        # Rendite aus Dividende je Aktie / Kurs (das Feld dividendYield wechselt je yfinance-Version die Einheit)
        "dividend_yield": _div_yield(info),
        "payout_ratio": _num(info.get("payoutRatio")),
        "debt_to_equity": _num(info.get("debtToEquity")),
        "free_cashflow": _num(info.get("freeCashflow")),
        "ev_to_ebitda": _num(info.get("enterpriseToEbitda")),
    }


def store(conn: sqlite3.Connection, ticker: str, rec: dict) -> None:
    ensure_table(conn)
    cols = ["sector", "industry", "country", "market_cap", "gross_margin", "roa", "roe", "price_to_book", "forward_pe",
            "short_ratio", "short_pct_float", "beta"] + [c for c in EXTRA_COLS if c != "v"]
    conn.execute(
        f"INSERT OR REPLACE INTO fundamentals (ticker, updated, v, {', '.join(cols)}) "
        f"VALUES (?,?,2,{','.join('?' * len(cols))})",
        (ticker, date.today().isoformat(), *[rec.get(c) for c in cols]),
    )
    if rec["sector"]:
        conn.execute("UPDATE securities SET sector=? WHERE ticker=?", (rec["sector"], ticker))
    conn.commit()


def update(conn: sqlite3.Connection, tickers: list[str], max_age_days: int = 30, pause: float = 0.3,
           log=print, progress=None) -> int:
    """Lädt Fundamentaldaten für Ticker, deren Daten älter als max_age_days sind."""
    import yfinance as yf

    ensure_table(conn)
    cutoff = (date.today() - timedelta(days=max_age_days)).isoformat()
    # Leere Zeilen (weder Sektor noch Land noch Marktwert) stammen von gedrosselten Yahoo-Antworten: nach einem Tag
    # neu versuchen statt 30 Tage zu warten (Japan und Hongkong standen so wochenlang ohne Branche und Land da)
    retry = (date.today() - timedelta(days=1)).isoformat()
    fresh = {r["ticker"] for r in conn.execute(
        "SELECT ticker FROM fundamentals WHERE updated>=? AND v>=2 AND (IFNULL(sector,'')<>'' OR IFNULL(country,'')<>'' "
        "OR market_cap IS NOT NULL OR updated>=?)", (cutoff, retry))}
    n = 0
    fails = 0
    for tk in tickers:
        if tk in fresh:
            if progress:
                progress(1)
            continue
        try:
            info = yf.Ticker(tk).info or {}
            if _usable(info):
                store(conn, tk, parse_info(info))
                n += 1
            fails = 0
        except Exception as exc:  # noqa: BLE001
            fails += 1
            if fails >= 5:
                log(f"[yellow]Fundamentaldaten abgebrochen (Yahoo-Limit?): {exc}[/yellow]")
                break
            time.sleep(2 * fails)
        time.sleep(pause)
        if progress:
            progress(1)
    return n


def _usable(info: dict) -> bool:
    """Echte Antwort statt Drossel-Rest ({'trailingPegRatio': None}): mindestens Name, Sektor, Land oder Marktwert."""
    return bool(info) and any(info.get(k) for k in ("longName", "shortName", "sector", "country", "marketCap"))


def load(conn: sqlite3.Connection) -> dict[str, dict]:
    ensure_table(conn)
    return {r["ticker"]: dict(r) for r in conn.execute("SELECT * FROM fundamentals")}


def normalize_universe(conn: sqlite3.Connection) -> None:
    """Vereinheitlicht die gespeicherten Sektornamen im Universum."""
    rows = conn.execute("SELECT ticker, sector FROM securities").fetchall()
    for r in rows:
        norm = normalize(r["sector"])
        if norm != (r["sector"] or ""):
            conn.execute("UPDATE securities SET sector=? WHERE ticker=?", (norm, r["ticker"]))
    conn.commit()
