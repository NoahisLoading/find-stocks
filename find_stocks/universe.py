"""Welche Aktien gescannt werden: US (S&P 500, Nasdaq-100) und Deutschland (DAX, MDAX, SDAX, TecDAX).

Quelle sind die Indexlisten auf Wikipedia, lokal gespeichert. Ohne Internet wird eine
kleine eingebaute Liste genutzt.
"""
from __future__ import annotations

import io
import re
import sqlite3
from datetime import date

import pandas as pd

from .sectors import normalize as normalize_sector

INDEX_SOURCES = {
    "sp500": ("us", "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"),
    "nasdaq100": ("us", "https://en.wikipedia.org/wiki/Nasdaq-100"),
    "dax": ("de", "https://en.wikipedia.org/wiki/DAX"),
    "mdax": ("de", "https://en.wikipedia.org/wiki/MDAX"),
    "sdax": ("de", "https://en.wikipedia.org/wiki/SDAX"),
    "tecdax": ("de", "https://en.wikipedia.org/wiki/TecDAX"),
}

MARKETS = {"us": ["sp500", "nasdaq100"], "de": ["dax", "mdax", "sdax", "tecdax"]}

# Fallback ohne Internet (DAX 40 Auswahl + große US-Werte)
FALLBACK = {
    "de": ["ADS.DE", "AIR.DE", "ALV.DE", "BAS.DE", "BAYN.DE", "BEI.DE", "BMW.DE", "BNR.DE",
           "CBK.DE", "CON.DE", "DB1.DE", "DBK.DE", "DHL.DE", "DTE.DE", "DTG.DE", "ENR.DE",
           "EOAN.DE", "FRE.DE", "HEI.DE", "HEN3.DE", "HNR1.DE", "IFX.DE", "MBG.DE", "MRK.DE",
           "MTX.DE", "MUV2.DE", "P911.DE", "PAH3.DE", "QIA.DE", "RHM.DE", "RWE.DE", "SAP.DE",
           "SHL.DE", "SIE.DE", "SRT3.DE", "SY1.DE", "VNA.DE", "VOW3.DE", "ZAL.DE", "G1A.DE"],
    "us": ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "AVGO", "TSLA", "BRK-B", "JPM",
           "LLY", "V", "UNH", "XOM", "MA", "COST", "HD", "PG", "JNJ", "NFLX", "ABBV", "BAC",
           "CRM", "KO", "AMD", "PEP", "ORCL", "ADBE", "WMT", "MRK", "CVX", "CSCO", "TMO",
           "ACN", "MCD", "LIN", "INTU", "QCOM", "TXN", "GE"],
}

_TICKER_COLS = ("ticker", "symbol", "ticker symbol")
_NAME_COLS = ("security", "company", "name", "company name")
_SECTOR_COLS = ("gics sector", "sector", "industry", "prime standard sector", "icb industry")


def _norm_ticker(raw: str, market: str) -> str | None:
    if not isinstance(raw, str):
        return None
    t = raw.strip().upper()
    t = re.sub(r"\[.*?\]", "", t).strip()
    if not t or " " in t:
        return None
    if market == "us":
        return t.replace(".", "-")
    if t.endswith(".DE"):
        return t
    if "." in t:  # z. B. "XETRA:SAP" oder andere Suffixe
        t = t.split(".")[0]
    t = t.split(":")[-1]
    return f"{t}.DE"


def parse_index_tables(tables: list[pd.DataFrame], market: str) -> list[dict]:
    """Sucht in den Wikipedia-Tabellen die mit Ticker-Spalte und liefert Einträge."""
    best: list[dict] = []
    for tbl in tables:
        cols = {str(c).strip().lower(): c for c in tbl.columns}
        tcol = next((cols[c] for c in _TICKER_COLS if c in cols), None)
        if tcol is None:
            continue
        ncol = next((cols[c] for c in _NAME_COLS if c in cols), None)
        scol = next((cols[c] for c in _SECTOR_COLS if c in cols), None)
        rows = []
        for _, r in tbl.iterrows():
            tk = _norm_ticker(r[tcol], market)
            if tk:
                rows.append({
                    "ticker": tk,
                    "name": str(r[ncol]) if ncol is not None else tk,
                    "sector": str(r[scol]) if scol is not None else "",
                })
        if len(rows) > len(best):
            best = rows
    return best


def fetch_index(index: str) -> list[dict]:
    import requests

    market, url = INDEX_SOURCES[index]
    resp = requests.get(url, timeout=30, headers={"User-Agent": "find-stocks/0.1"})
    resp.raise_for_status()
    tables = pd.read_html(io.StringIO(resp.text))
    return parse_index_tables(tables, market)


def refresh(conn: sqlite3.Connection, markets: list[str], log=print) -> int:
    """Lädt die Indexlisten neu und speichert sie. Gibt die Anzahl Aktien zurück."""
    today = date.today().isoformat()
    found: dict[str, dict] = {}
    for market in markets:
        got_any = False
        for index in MARKETS[market]:
            try:
                rows = fetch_index(index)
            except Exception as exc:  # noqa: BLE001 - Netzwerkfehler sollen den Lauf nicht stoppen
                log(f"[yellow]Index {index} nicht geladen: {exc}[/yellow]")
                continue
            got_any = got_any or bool(rows)
            for row in rows:
                entry = found.setdefault(row["ticker"], {**row, "market": market, "indices": set()})
                entry["indices"].add(index)
                if not entry.get("sector") and row.get("sector"):
                    entry["sector"] = row["sector"]
        if not got_any:
            log(f"[yellow]Nutze eingebaute Liste für {market}[/yellow]")
            for tk in FALLBACK[market]:
                found.setdefault(tk, {"ticker": tk, "name": tk, "sector": "", "market": market,
                                      "indices": {"fallback"}})
    for tk, e in found.items():
        currency = "EUR" if e["market"] == "de" else "USD"
        conn.execute(
            "INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(ticker) DO UPDATE SET name=excluded.name, "
            "market=excluded.market, currency=excluded.currency, "
            "sector=COALESCE(NULLIF(excluded.sector,''), securities.sector), "
            "indices=excluded.indices, updated=excluded.updated",
            (tk, e["name"], e["market"], currency, normalize_sector(e.get("sector", "")), ",".join(sorted(e["indices"])), today),
        )
    conn.commit()
    return len(found)


def load(conn: sqlite3.Connection, markets: list[str]) -> list[dict]:
    q = "SELECT * FROM securities WHERE market IN (%s) ORDER BY ticker" % ",".join("?" * len(markets))
    return [dict(r) for r in conn.execute(q, markets)]


def ensure_security(conn: sqlite3.Connection, ticker: str) -> dict:
    """Legt eine einzelne Aktie an (für 'pruefe' mit Aktien außerhalb des Universums)."""
    row = conn.execute("SELECT * FROM securities WHERE ticker=?", (ticker,)).fetchone()
    if row:
        return dict(row)
    market = "de" if ticker.endswith((".DE", ".F")) else "us"
    currency = "EUR" if market == "de" else "USD"
    conn.execute(
        "INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) VALUES (?,?,?,?,?,?,?)",
        (ticker, ticker, market, currency, "", "manuell", date.today().isoformat()),
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM securities WHERE ticker=?", (ticker,)).fetchone())
