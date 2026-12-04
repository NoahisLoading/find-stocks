"""Welche Aktien gescannt werden: US (S&P 500, Nasdaq-100) und Euro-Raum (DAX, MDAX, SDAX, TecDAX, Euro Stoxx 50).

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
    "nasdaq100": ("us", "https://en.wikipedia.org/wiki/Nasdaq-100"),   # ohne Mitgliedertabelle -> Nasdaq-API
    "dax": ("de", "https://en.wikipedia.org/wiki/DAX"),
    "mdax": ("de", "https://en.wikipedia.org/wiki/MDAX"),
    "sdax": ("de", "https://en.wikipedia.org/wiki/SDAX"),
    "tecdax": ("de", "https://en.wikipedia.org/wiki/TecDAX"),
    # Euro-Großwerte außerhalb Deutschlands (Paris, Amsterdam, Mailand, Madrid, Brüssel, Helsinki ...).
    # Laufen als Markt "de" (Euro, Marktlage über den DAX als Näherung für Europa).
    "eurostoxx50": ("de", "https://en.wikipedia.org/wiki/EURO_STOXX_50"),
    # Nur für Screener, Suche und Heatmap (nicht für Signale: der Backtest gilt für die großen Werte oben).
    # US-Nebenwerte (S&P MidCap 400, SmallCap 600) und Euro-Länderindizes (alle in Euro gehandelt).
    "sp400": ("us", "https://en.wikipedia.org/wiki/List_of_S%26P_400_companies"),
    "sp600": ("us", "https://en.wikipedia.org/wiki/List_of_S%26P_600_companies"),
    "cac40": ("de", "https://en.wikipedia.org/wiki/CAC_40"),
    "aex": ("de", "https://en.wikipedia.org/wiki/AEX_index"),
    "amx": ("de", "https://en.wikipedia.org/wiki/AMX_index"),
    "ftsemib": ("de", "https://en.wikipedia.org/wiki/FTSE_MIB"),
    "ibex35": ("de", "https://en.wikipedia.org/wiki/IBEX_35"),
    "omxh25": ("de", "https://en.wikipedia.org/wiki/OMX_Helsinki_25"),
    "psi": ("de", "https://en.wikipedia.org/wiki/PSI-20"),
}
# Börsenkürzel ohne Suffix in der Tabelle: Heimatbörse anhängen (Amsterdam, Lissabon)
INDEX_SUFFIX = {"amx": ".AS", "psi": ".LS"}
# Zweitquellen, falls die erste Seite keine verwertbare Tabelle hat (englische SDAX/TecDAX-Seiten haben
# z. B. keine Ticker-Spalte). Deutsche Wikipedia-Tabellen führen meist die ISIN; die wird über Yahoo
# in den Börsenkürzel übersetzt (einmalig, danach gespeichert).
ALT_SOURCES = {
    "sdax": ["https://de.wikipedia.org/wiki/SDAX"],
    "tecdax": ["https://de.wikipedia.org/wiki/TecDAX"],
    "mdax": ["https://de.wikipedia.org/wiki/MDAX"],
    "dax": ["https://de.wikipedia.org/wiki/DAX"],
}
EXPECTED = {"sp500": 480, "nasdaq100": 90, "dax": 38, "mdax": 45, "sdax": 60, "tecdax": 28, "eurostoxx50": 45,
            "sp400": 380, "sp600": 570, "cac40": 38, "aex": 24, "amx": 24, "ftsemib": 38, "ibex35": 33,
            "omxh25": 24, "psi": 14}

MARKETS = {"us": ["sp500", "nasdaq100"], "de": ["dax", "mdax", "sdax", "tecdax", "eurostoxx50"]}
# Zusätzliche Indizes nur für Screener und Suche
SCREENER_MARKETS = {"us": ["sp400", "sp600"], "de": ["cac40", "aex", "amx", "ftsemib", "ibex35", "omxh25", "psi"]}
SCREENER_ONLY = {i for v in SCREENER_MARKETS.values() for i in v}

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

EUR_SUFFIXES = (".DE", ".F", ".MU", ".SG", ".DU", ".HM", ".BE", ".HA", ".MI", ".PA", ".AS", ".BR", ".MC",
                ".VI", ".LS", ".HE", ".IR")


_TICKER_COLS = ("ticker", "symbol", "ticker symbol", "kürzel", "börsenkürzel", "handelssymbol", "tickersymbol")
_NAME_COLS = ("security", "company", "name", "company name", "unternehmen", "firma")
_SECTOR_COLS = ("gics sector", "sector", "industry", "prime standard sector", "icb industry", "branche", "sektor")
_ISIN_COLS = ("isin",)


def _norm_ticker(raw: str, market: str, suffix: str | None = None) -> str | None:
    if not isinstance(raw, str):
        return None
    t = raw.strip().upper()
    t = re.sub(r"\[.*?\]", "", t).strip()
    if not t or " " in t:
        return None
    if market == "us":
        return t.replace(".", "-")
    if t.endswith(EUR_SUFFIXES):   # z. B. ASML.AS, MC.PA aus der Euro-Stoxx-Liste
        return t
    if suffix:
        return t.split(":")[-1] + suffix
    if "." in t:  # z. B. "XETRA:SAP" oder andere Suffixe
        t = t.split(".")[0]
    t = t.split(":")[-1]
    return f"{t}.DE"


def parse_index_tables(tables: list[pd.DataFrame], market: str, resolve_isin=None, resolve_name=None,
                       suffix: str | None = None) -> list[dict]:
    """Sucht in den Wikipedia-Tabellen die mit Ticker- (oder ISIN-) Spalte und liefert Einträge."""
    best: list[dict] = []
    for tbl in tables:
        if isinstance(tbl.columns, pd.MultiIndex):
            tbl = tbl.copy()
            tbl.columns = [" ".join(str(x) for x in c if "Unnamed" not in str(x)).strip() for c in tbl.columns]
        cols = {re.sub(r"\[.*?\]", "", str(c)).strip().lower(): c for c in tbl.columns}
        tcol = next((cols[c] for c in _TICKER_COLS if c in cols), None)
        icol = next((cols[c] for c in _ISIN_COLS if c in cols), None)
        ncol = next((cols[c] for c in _NAME_COLS if c in cols), None)
        scol = next((cols[c] for c in _SECTOR_COLS if c in cols), None)
        # Letzter Ausweg (z. B. SDAX bei de.wikipedia): nur Firmenname + Branche, Kürzel per Suche
        by_name = (tcol is None and icol is None and resolve_name is not None and ncol is not None
                   and scol is not None and len(tbl) >= 20)
        if tcol is None and (icol is None or resolve_isin is None) and not by_name:
            continue
        rows = []
        for _, r in tbl.iterrows():
            tk = _norm_ticker(r[tcol], market, suffix) if tcol is not None else None
            if tk is None and icol is not None and resolve_isin is not None:
                tk = resolve_isin(str(r[icol]).strip(), market)
            if tk is None and by_name:
                tk = resolve_name(str(r[ncol]).strip(), market)
            if tk:
                rows.append({
                    "ticker": tk,
                    "name": str(r[ncol]) if ncol is not None else tk,
                    "sector": str(r[scol]) if scol is not None else "",
                })
        if len(rows) > len(best):
            best = rows
    return best


_ISIN_CACHE: dict[str, str | None] = {}


def isin_to_ticker(isin: str, market: str) -> str | None:
    """ISIN -> Yahoo-Kürzel (Xetra bevorzugt). Ergebnis wird im Prozess zwischengespeichert."""
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", isin or ""):
        return None
    if isin in _ISIN_CACHE:
        return _ISIN_CACHE[isin]
    sym = None
    try:
        import yfinance as yf

        quotes = yf.Search(isin, max_results=10).quotes or []
        syms = [q.get("symbol", "") for q in quotes]
        pref = [".DE", ".F"] if market == "de" else [""]
        for suf in pref:
            sym = next((x for x in syms if (x.endswith(suf) if suf else "." not in x)), None)
            if sym:
                break
        if sym and sym.endswith(".F"):
            sym = sym[:-2] + ".DE"
    except Exception:  # noqa: BLE001
        sym = None
    _ISIN_CACHE[isin] = sym
    return sym


# Namenssuche trifft bei zwei Gattungen manchmal die falsche; im Index steht die liquide Vorzugsaktie
NAME_OVERRIDES = {"KSB": "KSB3.DE", "KSB SE & CO. KGAA": "KSB3.DE"}


def name_to_ticker(name: str, market: str) -> str | None:
    """Firmenname -> Yahoo-Kürzel (nur Aktien, Xetra bevorzugt). Für Indexseiten ohne Kürzel- und ISIN-Spalte."""
    name = re.sub(r"\[.*?\]", "", name or "").strip()
    if not name or name.lower() == "nan":
        return None
    if name.upper() in NAME_OVERRIDES:
        return NAME_OVERRIDES[name.upper()]
    key = f"name:{market}:{name}"
    if key in _ISIN_CACHE:
        return _ISIN_CACHE[key]
    sym = None
    try:
        import yfinance as yf

        quotes = [q for q in (yf.Search(name, max_results=10).quotes or []) if q.get("quoteType") == "EQUITY"]
        syms = [q.get("symbol", "") for q in quotes]
        if market == "de":
            sym = next((x for x in syms if x.endswith(".DE")), None)
            if sym is None:
                f = next((x for x in syms if x.endswith(".F")), None)
                sym = f[:-2] + ".DE" if f else None
        else:
            sym = next((x for x in syms if "." not in x), None)
    except Exception:  # noqa: BLE001
        sym = None
    _ISIN_CACHE[key] = sym
    return sym


def _fetch_tables(url: str) -> list[pd.DataFrame]:
    import requests

    resp = requests.get(url, timeout=30, headers={"User-Agent": "find-stocks/0.1 (private screener)"})
    resp.raise_for_status()
    return pd.read_html(io.StringIO(resp.text))


NASDAQ_API = "https://api.nasdaq.com/api/quote/list-type/nasdaq100"


def parse_nasdaq_api(js: dict) -> list[dict]:
    """Offizielle Nasdaq-100-Liste (api.nasdaq.com, JSON): data.data.rows[{symbol, companyName}]."""
    rows = (((js or {}).get("data") or {}).get("data") or {}).get("rows") or []
    out = []
    for r in rows:
        tk = _norm_ticker(str(r.get("symbol") or ""), "us")
        if tk:
            name = re.sub(r"\s+(Common Stock|Class [A-C] .*|American Depositary Shares.*|Ordinary Shares.*)$", "",
                          str(r.get("companyName") or tk)).strip()
            out.append({"ticker": tk, "name": name or tk, "sector": ""})
    return out


def _fetch_nasdaq_api() -> list[dict]:
    import requests

    resp = requests.get(NASDAQ_API, timeout=30, headers={
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) Safari/605.1.15",
        "Accept": "application/json, text/plain, */*", "Origin": "https://www.nasdaq.com",
        "Referer": "https://www.nasdaq.com/"})
    resp.raise_for_status()
    return parse_nasdaq_api(resp.json())


def fetch_index(index: str, log=print) -> list[dict]:
    market, url = INDEX_SOURCES[index]
    want = EXPECTED.get(index, 1)
    best: list[dict] = []
    for u in [url] + ALT_SOURCES.get(index, []):
        try:
            rows = parse_index_tables(_fetch_tables(u), market, resolve_isin=isin_to_ticker,
                                        resolve_name=name_to_ticker if market == "de" else None,
                                        suffix=INDEX_SUFFIX.get(index))
        except Exception as exc:  # noqa: BLE001
            log(f"[yellow]{index}: {u} nicht lesbar ({exc})[/yellow]")
            continue
        if len(rows) > len(best):
            best = rows
        if len(best) >= want:
            break
    if index == "nasdaq100" and len(best) < want:   # Wikipedia-Seite umbenannt/umgebaut: offizielle Nasdaq-Liste
        try:
            rows = _fetch_nasdaq_api()
            if len(rows) > len(best):
                best = rows
        except Exception as exc:  # noqa: BLE001
            log(f"[yellow]nasdaq100: {NASDAQ_API} nicht lesbar ({exc})[/yellow]")
    if len(best) < want:
        log(f"[yellow]{index}: nur {len(best)} Werte gefunden (erwartet ca. {want}).[/yellow]")
    return best


def refresh(conn: sqlite3.Connection, markets: list[str], log=print, screener: bool = True) -> int:
    """Lädt die Indexlisten neu und speichert sie. Gibt die Anzahl Aktien zurück.

    screener: auch die Zusatzindizes für Screener und Suche (SCREENER_MARKETS) laden. Ohne sie bleiben deren
    Werte unverändert stehen, statt fälschlich als ausgeschieden zu gelten."""
    today = date.today().isoformat()
    found: dict[str, dict] = {}
    complete: set[str] = set()   # Indizes, die vollständig geladen wurden
    for market in markets:
        got_any = False
        for index in MARKETS[market] + (SCREENER_MARKETS.get(market, []) if screener else []):
            try:
                rows = fetch_index(index, log=log)
            except Exception as exc:  # noqa: BLE001 - Netzwerkfehler sollen den Lauf nicht stoppen
                log(f"[yellow]Index {index} nicht geladen: {exc}[/yellow]")
                continue
            got_any = got_any or bool(rows)
            if len(rows) >= 0.8 * EXPECTED.get(index, 1):
                complete.add(index)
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
    # Aus dem Index ausgeschiedene Werte nicht mehr scannen (Kurse bleiben für offene Positionen erhalten),
    # aber nur, wenn alle ihre bisherigen Indizes vollständig geladen wurden
    for r in conn.execute("SELECT ticker, indices FROM securities WHERE market IN (%s) AND IFNULL(indices,'')<>''"
                          % ",".join("?" * len(markets)), markets).fetchall():
        old = set(str(r["indices"]).split(",")) - {"ausgeschieden"}
        if r["ticker"] not in found and old and old <= complete:
            conn.execute("UPDATE securities SET indices='ausgeschieden' WHERE ticker=?", (r["ticker"],))
            log(f"{r['ticker']} ist aus {', '.join(sorted(old))} ausgeschieden und wird nicht mehr gescannt.")
    conn.commit()
    return len(found)


def _screener_only(indices) -> bool:
    got = {i for i in str(indices or "").split(",") if i}
    return bool(got) and got <= SCREENER_ONLY


def load(conn: sqlite3.Connection, markets: list[str], screener: bool = False) -> list[dict]:
    """Aktien des Universums. Standard: nur die, die gescannt werden (Signale, Backtest).
    screener=True: zusätzlich die Werte, die nur in Screener, Suche und Heatmap erscheinen."""
    q = ("SELECT * FROM securities WHERE market IN (%s) AND IFNULL(indices,'') NOT IN ('', 'ausgeschieden') "
         "ORDER BY ticker" % ",".join("?" * len(markets)))
    rows = [dict(r) for r in conn.execute(q, markets)]
    return rows if screener else [r for r in rows if not _screener_only(r["indices"])]


def ensure_security(conn: sqlite3.Connection, ticker: str) -> dict:
    """Legt eine einzelne Aktie an (für 'pruefe' mit Aktien außerhalb des Universums)."""
    row = conn.execute("SELECT * FROM securities WHERE ticker=?", (ticker,)).fetchone()
    if row:
        return dict(row)
    # Euro-Börsen (Xetra, Frankfurt, Mailand, Paris, Amsterdam, ...) handeln in EUR. Vorher galt nur .DE/.F
    # als Euro, z. B. 3GOL.MI wurde als US-Dollar geführt und Kurs, Gewinn und Kauf falsch umgerechnet.
    market = "de" if ticker.upper().endswith(EUR_SUFFIXES) else "us"
    currency = "EUR" if market == "de" else "USD"
    conn.execute(
        "INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) VALUES (?,?,?,?,?,?,?)",
        (ticker, ticker, market, currency, "", "manuell", date.today().isoformat()),
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM securities WHERE ticker=?", (ticker,)).fetchone())
