"""Welche Aktien das Universum hat: US (S&P 500, Nasdaq-100, S&P 400, S&P 600), Euro-Raum (DAX-Familie, Euro Stoxx
50, Länderindizes), Großbritannien, Schweiz, Skandinavien, Japan, Australien, Kanada, Hongkong und Singapur, China
(Hongkong-Listings), Indien, Südkorea und Taiwan.

Quelle sind die Indexlisten auf Wikipedia, lokal gespeichert. Ohne Internet wird eine kleine eingebaute Liste
genutzt. Zu welchem Markt eine Liste gehört und ob der Signal-Scan den Markt prüft, steht in markets.py.
"""
from __future__ import annotations

import io
import re
import sqlite3
from datetime import date

import pandas as pd

from . import markets as mk
from .sectors import normalize as normalize_sector

_W = "https://en.wikipedia.org/wiki/"
INDEX_SOURCES = {
    "sp500": ("us", _W + "List_of_S%26P_500_companies"),
    "nasdaq100": ("us", _W + "Nasdaq-100"),   # ohne Mitgliedertabelle -> Nasdaq-API
    "dax": ("de", _W + "DAX"),
    "mdax": ("de", _W + "MDAX"),
    "sdax": ("de", _W + "SDAX"),
    "tecdax": ("de", _W + "TecDAX"),
    # Euro-Großwerte außerhalb Deutschlands (Paris, Amsterdam, Mailand, Madrid, Brüssel, Helsinki ...).
    # Laufen als Markt "de" (Euro, Marktlage über den DAX als Näherung für Europa).
    "eurostoxx50": ("de", _W + "EURO_STOXX_50"),
    # Eigene Märkte (eigenes Ranking, eigener Vergleichsindex), siehe markets.py
    "sp400": ("us_mid", _W + "List_of_S%26P_400_companies"),
    "sp600": ("us_small", _W + "List_of_S%26P_600_companies"),
    "cac40": ("eu", _W + "CAC_40"),
    "aex": ("eu", _W + "AEX_index"),
    "amx": ("eu", _W + "AMX_index"),
    "ftsemib": ("eu", _W + "FTSE_MIB"),
    "ibex35": ("eu", _W + "IBEX_35"),
    "omxh25": ("eu", _W + "OMX_Helsinki_25"),
    "psi": ("eu", _W + "PSI-20"),
    "ftse100": ("uk", _W + "FTSE_100_Index"),
    "ftse250": ("uk", _W + "FTSE_250_Index"),
    "smi": ("ch_nord", _W + "Swiss_Market_Index"),
    "smim": ("ch_nord", _W + "SMI_MID"),
    "omxs30": ("ch_nord", _W + "OMX_Stockholm_30"),
    "omxc25": ("ch_nord", _W + "OMX_Copenhagen_25"),
    "obx": ("ch_nord", _W + "OBX_Index"),
    "nikkei225": ("jp", "https://ja.wikipedia.org/wiki/%E6%97%A5%E7%B5%8C%E5%B9%B3%E5%9D%87%E6%A0%AA%E4%BE%A1"),
    "asx200": ("au", _W + "S%26P/ASX_200"),
    "tsx60": ("ca", _W + "S%26P/TSX_60"),
    "hsi": ("asien", _W + "Hang_Seng_Index"),
    "sti": ("asien", _W + "Straits_Times_Index"),
    "hscei": ("cn", _W + "Hang_Seng_China_Enterprises_Index"),
    "nifty50": ("in", _W + "NIFTY_50"),
    "niftynext50": ("in", _W + "NIFTY_Next_50"),
    "kospi200": ("kr", _W + "KOSPI_200"),
    # en.wikipedia hat keine Mitgliederliste; zh.wikipedia führt den Taiwan 50 in zwei Spaltenblöcken nebeneinander
    "tw50": ("tw", "https://zh.wikipedia.org/wiki/%E8%87%BA%E7%81%A350%E6%8C%87%E6%95%B8"),
}
# Börsen-Endung bei Yahoo je Liste (Tabellen führen das Kürzel ohne Endung). pad: Ziffern-Kürzel auffüllen (HK 0005)
INDEX_SUFFIX = {"amx": ".AS", "psi": ".LS", "ftse100": ".L", "ftse250": ".L", "smi": ".SW", "smim": ".SW",
                "omxs30": ".ST", "omxc25": ".CO", "obx": ".OL", "nikkei225": ".T", "asx200": ".AX", "tsx60": ".TO", "hsi": ".HK", "sti": ".SI",
                "hscei": ".HK", "nifty50": ".NS", "niftynext50": ".NS", "kospi200": ".KS", "tw50": ".TW"}
INDEX_PAD = {"hsi": 4, "hscei": 4, "kospi200": 6}
# Listen ohne erkennbare Kürzel-Spalte: Spalte, deren Werte so aussehen (Tokio: 7203, 285A)
INDEX_CODE_RE = {"nikkei225": r"\d{3}[0-9A-Z]"}
# Listen, deren Tabelle mehrere gleich gebaute Spaltenblöcke nebeneinander hat (Kürzel, Name, Kürzel.1, Name.1)
INDEX_STACK = {"tw50"}
# Listen mit Firmennamen nur in Landesschrift (zh.wikipedia): englischen Namen bei Yahoo holen (für Anzeige und den
# Namensabgleich mit Trade Republic)
INDEX_EN_NAMES = {"tw50"}
# Listen, die auf viele Tabellen verteilt sind (ja.wikipedia: Nikkei 225 je Branche eine Tabelle): alle vereinen
INDEX_UNION = {"nikkei225"}
# Fonds in Aktienindizes (FTSE 250: Investment Trusts) sind keine Firmen: nicht ins Universum
_EXCLUDE_SECTOR = re.compile(r"investment trust|closed end|equity investment instruments", re.I)
FOREIGN_MARKETS = {"uk", "ch_nord", "jp", "au", "ca", "asien", "cn", "in", "kr", "tw"}
# Zweitquellen, falls die erste Seite keine verwertbare Tabelle hat (englische SDAX/TecDAX-Seiten haben
# z. B. keine Ticker-Spalte). Deutsche Wikipedia-Tabellen führen meist die ISIN; die wird über Yahoo
# in den Börsenkürzel übersetzt (einmalig, danach gespeichert).
ALT_SOURCES = {
    "sdax": ["https://de.wikipedia.org/wiki/SDAX"],
    "tecdax": ["https://de.wikipedia.org/wiki/TecDAX"],
    "mdax": ["https://de.wikipedia.org/wiki/MDAX"],
    "dax": ["https://de.wikipedia.org/wiki/DAX"],
    "smim": ["https://de.wikipedia.org/wiki/SMI_Mid", "https://fr.wikipedia.org/wiki/SMI_Mid"],
    "nikkei225": [_W + "Nikkei_225"],
}
EXPECTED = {"sp500": 480, "nasdaq100": 90, "dax": 38, "mdax": 45, "sdax": 60, "tecdax": 28, "eurostoxx50": 45,
            "sp400": 380, "sp600": 570, "cac40": 38, "aex": 24, "amx": 24, "ftsemib": 38, "ibex35": 33,
            "omxh25": 24, "psi": 14, "ftse100": 95, "ftse250": 150, "smi": 19, "smim": 28, "omxs30": 29,
            "omxc25": 24, "obx": 24, "nikkei225": 220, "asx200": 195, "tsx60": 58, "hsi": 75,
            "sti": 29, "hscei": 48, "nifty50": 48, "niftynext50": 48, "kospi200": 190, "tw50": 48}

# Indexlisten je Markt (Reihenfolge zählt: Werte in mehreren Listen gehören zum ersten Markt, z. B. Euro-Stoxx-
# Werte aus dem CAC 40 bleiben im Markt "de")
MARKETS = {k: list(m.indices) for k, m in mk.MARKETS.items()}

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

EUR_SUFFIXES = mk.EUR_SUFFIXES


_TICKER_COLS = ("ticker", "symbol", "ticker symbol", "kürzel", "börsenkürzel", "handelssymbol", "tickersymbol",
                "stock symbol", "code", "コード", "証券コード", "銘柄コード", "股票代號", "股票代号")
_NAME_COLS = ("security", "company", "name", "company name", "unternehmen", "firma", "銘柄名", "社名", "銘柄",
              "名稱", "名称")
_SECTOR_COLS = ("gics sector", "sector", "industry", "prime standard sector", "icb industry", "branche", "sektor",
                "ftse industry classification benchmark sector", "icb sector", "icb subsector", "sub-index",
                "業種")
_ISIN_COLS = ("isin",)


def _norm_foreign(raw: str, suffix: str, pad: int | None = None) -> str | None:
    """Kürzel einer Auslandsbörse in Yahoo-Form: 'OSE: EQNR' -> EQNR.OL, 'NOVO B' -> NOVO-B.CO, 'SEHK: 5' -> 0005.HK,
    'BT.A' -> BT-A.L, 'BP.' -> BP.L. Steht die Endung schon dran (ABB.ST), bleibt das Kürzel."""
    t = re.sub(r"\[.*?\]", "", raw).replace("：", ":").strip().upper()
    if t.endswith(suffix.upper()):
        return t
    t = t.split(":")[-1].strip().rstrip(".")
    t = re.sub(r"[\s.]+", "-", t)
    if not t or not re.fullmatch(r"[A-Z0-9&-]+", t):
        return None
    if pad and t.isdigit():
        t = t.zfill(pad)
    return t + suffix


def _norm_ticker(raw: str, market: str, suffix: str | None = None, pad: int | None = None) -> str | None:
    if not isinstance(raw, str):
        if isinstance(raw, (int, float)) and raw == raw and suffix:   # Ziffern-Kürzel (Tokio, Hongkong)
            raw = str(int(raw))
        else:
            return None
    if suffix and suffix not in EUR_SUFFIXES:
        return _norm_foreign(raw, suffix, pad)
    t = raw.strip().upper()
    t = re.sub(r"\[.*?\]", "", t).strip()
    if not t or " " in t:
        return None
    if market in ("us", "us_mid", "us_small"):
        return t.replace(".", "-")
    if t.endswith(EUR_SUFFIXES):   # z. B. ASML.AS, MC.PA aus der Euro-Stoxx-Liste
        return t
    if suffix:
        return t.split(":")[-1] + suffix
    if "." in t:  # z. B. "XETRA:SAP" oder andere Suffixe
        t = t.split(".")[0]
    t = t.split(":")[-1]
    return f"{t}.DE"


def _unstack(tbl: pd.DataFrame) -> pd.DataFrame:
    """Spaltenblöcke 'A, B, A.1, B.1' untereinander stellen (zh.wikipedia: Taiwan 50 in zwei Hälften)."""
    base = [c for c in tbl.columns if not re.search(r"\.\d+$", str(c))]
    parts = [tbl[base]]
    for k in range(1, 6):
        cols = [f"{c}.{k}" for c in base]
        if all(c in tbl.columns for c in cols):
            parts.append(tbl[cols].set_axis(base, axis=1))
    return pd.concat(parts, ignore_index=True).dropna(how="all")


def parse_index_tables(tables: list[pd.DataFrame], market: str, resolve_isin=None, resolve_name=None,
                       suffix: str | None = None, pad: int | None = None, code_re: str | None = None,
                       union: bool = False, stack: bool = False) -> list[dict]:
    """Sucht in den Wikipedia-Tabellen die mit Ticker- (oder ISIN-) Spalte und liefert Einträge."""
    best: list[dict] = []
    for tbl in tables:
        if stack:
            tbl = _unstack(tbl)
        if isinstance(tbl.columns, pd.MultiIndex):
            tbl = tbl.copy()
            tbl.columns = [" ".join(str(x) for x in c if "Unnamed" not in str(x)).strip() for c in tbl.columns]
        cols = {re.sub(r"\[.*?\]", "", str(c)).strip().lower(): c for c in tbl.columns}
        tcol = next((cols[c] for c in _TICKER_COLS if c in cols), None)
        icol = next((cols[c] for c in _ISIN_COLS if c in cols), None)
        ncol = next((cols[c] for c in _NAME_COLS if c in cols), None)
        scol = next((cols[c] for c in _SECTOR_COLS if c in cols), None)
        if tcol is None and code_re and len(tbl) >= 5:   # Kürzel-Spalte am Inhalt erkennen
            for c in tbl.columns:
                vals = tbl[c].dropna().astype(str).str.replace(r"\.0$", "", regex=True).str.strip()
                if len(vals) and vals.str.fullmatch(code_re).mean() >= 0.8:
                    tcol = c
                    tbl = tbl.assign(**{c: tbl[c].astype(str).str.replace(r"\.0$", "", regex=True)})
                    break
        # Letzter Ausweg (z. B. SDAX bei de.wikipedia): nur Firmenname + Branche, Kürzel per Suche
        by_name = (tcol is None and icol is None and resolve_name is not None and ncol is not None
                   and scol is not None and len(tbl) >= 20)
        if tcol is None and (icol is None or resolve_isin is None) and not by_name:
            continue
        rows = []
        for _, r in tbl.iterrows():
            tk = _norm_ticker(r[tcol], market, suffix, pad) if tcol is not None else None
            if tk is None and icol is not None and resolve_isin is not None:
                tk = resolve_isin(str(r[icol]).strip(), market)
            if tk is None and by_name:
                tk = resolve_name(str(r[ncol]).strip(), market)
            if tk and scol is not None and _EXCLUDE_SECTOR.search(str(r[scol])):
                continue
            if tk:
                rows.append({
                    "ticker": tk,
                    "name": str(r[ncol]) if ncol is not None else tk,
                    "sector": str(r[scol]) if scol is not None else "",
                })
        if union:
            seen = {r["ticker"] for r in best}
            best = best + [r for r in rows if r["ticker"] not in seen and not seen.add(r["ticker"])]
        elif len(rows) > len(best):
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
            foreign = market in FOREIGN_MARKETS
            look = "de" if market in ("de", "eu") else "us"   # Euro-Werte: Xetra-Kürzel über ISIN/Name suchen
            rows = parse_index_tables(_fetch_tables(u), look if not foreign else market,
                                        resolve_isin=None if foreign else (lambda i, _m: isin_to_ticker(i, look)),
                                        resolve_name=name_to_ticker if look == "de" and not foreign else None,
                                        suffix=INDEX_SUFFIX.get(index), pad=INDEX_PAD.get(index),
                                        code_re=None if index in INDEX_UNION else INDEX_CODE_RE.get(index),
                                        union=index in INDEX_UNION, stack=index in INDEX_STACK)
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
    if index in INDEX_EN_NAMES:
        for row in best:
            row["name"] = english_name(row["ticker"]) or row["name"]
    return best


def english_name(ticker: str) -> str | None:
    """Firmenname bei Yahoo (shortName/longName); None, wenn Yahoo nichts liefert."""
    try:
        import yfinance as yf
        info = yf.Ticker(ticker).info or {}
        n = info.get("longName") or info.get("shortName")
        return re.sub(r"\s+", " ", n).strip() if n else None
    except Exception:  # noqa: BLE001
        return None


def refresh(conn: sqlite3.Connection, markets: list[str] | None = None, log=print, screener: bool = True) -> int:
    """Lädt die Indexlisten neu und speichert sie. Gibt die Anzahl Aktien zurück.

    markets: Markt-Schlüssel (markets.py), Standard alle. screener=False: nur die Märkte des Signal-Scans laden.
    Werte der übrigen Märkte bleiben dann unverändert stehen, statt fälschlich als ausgeschieden zu gelten."""
    today = date.today().isoformat()
    markets = [m for m in mk.all_keys() if m in (markets or mk.all_keys())]   # feste Reihenfolge: us, de zuerst
    if not screener:
        markets = [m for m in markets if m in mk.signal_keys()]
    found: dict[str, dict] = {}
    complete: set[str] = set()   # Indizes, die vollständig geladen wurden
    for market in markets:
        got_any = False
        for index in MARKETS[market]:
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
        if not got_any and market in FALLBACK:
            log(f"[yellow]Nutze eingebaute Liste für {market}[/yellow]")
            for tk in FALLBACK[market]:
                found.setdefault(tk, {"ticker": tk, "name": tk, "sector": "", "market": market,
                                      "indices": {"fallback"}})
    old_market = {r["ticker"]: r["market"] for r in conn.execute("SELECT ticker, market FROM securities")}
    for tk, e in found.items():
        prev = old_market.get(tk)
        if prev in mk.ORIGINAL and prev not in markets and prev != e["market"]:
            continue   # gehört zu einem Markt, der diesmal nicht geladen wurde (z. B. Euro-Stoxx-Wert im CAC 40)
        conn.execute(
            "INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(ticker) DO UPDATE SET name=excluded.name, "
            "market=excluded.market, currency=excluded.currency, "
            "sector=COALESCE(NULLIF(excluded.sector,''), securities.sector), "
            "indices=excluded.indices, updated=excluded.updated",
            (tk, e["name"], e["market"], mk.currency_of(tk), normalize_sector(e.get("sector", "")),
             ",".join(sorted(e["indices"])), today),
        )
    # Aus dem Index ausgeschiedene Werte nicht mehr scannen (Kurse bleiben für offene Positionen erhalten),
    # aber nur, wenn alle ihre bisherigen Indizes vollständig geladen wurden
    for r in conn.execute("SELECT ticker, indices FROM securities WHERE COALESCE(indices,'')<>''").fetchall():
        old = set(str(r["indices"]).split(",")) - {"ausgeschieden"}
        if r["ticker"] not in found and old and old <= complete:
            conn.execute("UPDATE securities SET indices='ausgeschieden' WHERE ticker=?", (r["ticker"],))
            log(f"{r['ticker']} ist aus {', '.join(sorted(old))} ausgeschieden und wird nicht mehr gescannt.")
    conn.commit()
    return len(found)


def fill_from_export(conn: sqlite3.Connection, doc, markets: list[str] | None = None) -> tuple[int, int]:
    """Lücken der Indexlisten aus einem Datenstand füllen (snapshot.json oder public.json, Liste "screener"):
    fehlende Aktien anlegen und leere Sektoren ergänzen. Vorhandene Angaben bleiben unverändert.

    Für Rechner, die nicht alle Listenquellen erreichen (Cloud-Bericht: ohne ja/zh.wikipedia fehlen Japan und Taiwan,
    ohne Fundamentaldaten die Sektoren in Hongkong). Gelesen werden nur Ticker, Name, Markt, Sektor und Indizes.
    Rückgabe: (neue Aktien, ergänzte Sektoren)."""
    keys = [m for m in (markets or mk.all_keys()) if m in mk.MARKETS]
    lists: list[list] = []

    def walk(o, depth: int = 0) -> None:
        if not isinstance(o, dict) or depth > 3:
            return
        if isinstance(o.get("screener"), list):
            lists.append(o["screener"])
            return
        for v in o.values():
            walk(v, depth + 1)

    walk(doc)
    rows = max(lists, key=len, default=[])
    have = {r["ticker"]: r["sector"] or "" for r in conn.execute("SELECT ticker, sector FROM securities")}
    new = filled = 0
    today = date.today().isoformat()
    for r in rows:
        if not isinstance(r, dict):
            continue
        tk, market = r.get("ticker"), r.get("market")
        indices = [i for i in str(r.get("indices") or "").split(",") if i in INDEX_SOURCES]
        if not isinstance(tk, str) or not tk or market not in keys or not indices:
            continue   # einzeln hinzugefügte und ausgeschiedene Werte gehören nicht ins Universum
        sector = normalize_sector(r.get("sector"))
        if tk not in have:
            conn.execute("INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) "
                         "VALUES (?,?,?,?,?,?,?)",
                         (tk, str(r.get("name") or tk), market, mk.currency_of(tk), sector, ",".join(indices), today))
            have[tk] = sector
            new += 1
        elif sector and not normalize_sector(have[tk]):
            conn.execute("UPDATE securities SET sector=? WHERE ticker=?", (sector, tk))
            have[tk] = sector
            filled += 1
    conn.commit()
    return new, filled


# Listen, die früher im Markt "us"/"de" nur für Screener und Suche geladen wurden. Bis zum nächsten Laden der
# Indexlisten stehen ihre Werte noch mit dem alten Markt in der Datenbank und dürfen nicht in den Signal-Scan.
_LEGACY_SCREENER_ONLY = {"sp400", "sp600", "cac40", "aex", "amx", "ftsemib", "ibex35", "omxh25", "psi"}


def _screener_only(indices) -> bool:
    got = {i for i in str(indices or "").split(",") if i}
    return bool(got) and got <= _LEGACY_SCREENER_ONLY


def load(conn: sqlite3.Connection, markets: list[str] | None = None, screener: bool = False) -> list[dict]:
    """Aktien des Universums. Standard: nur die, die der Signal-Scan prüft (Signale, Backtest), also Märkte aus
    `signal_markets`. screener=True: alle Werte der angegebenen Märkte (Screener, Suche, Heatmap).

    markets=None heißt: alle Märkte (screener=True) bzw. alle Signal-Märkte."""
    keys = markets or mk.all_keys()
    q = ("SELECT * FROM securities WHERE market IN (%s) AND COALESCE(indices,'') NOT IN ('', 'ausgeschieden') "
         "ORDER BY ticker" % ",".join("?" * len(keys)))
    rows = [dict(r) for r in conn.execute(q, keys)]
    if screener:
        return rows
    sig = set(mk.signal_keys())
    # Altbestand: nur Werte, die noch unter "us"/"de" stehen, aber nur aus Nebenwert-Listen kommen (S&P 400 unter
    # us_mid ist dagegen richtig zugeordnet und gehört seit Runde 9 in den Scan)
    return [r for r in rows if r["market"] in sig
            and not (r["market"] in mk.ORIGINAL and _screener_only(r["indices"]))]


def load_markets(conn: sqlite3.Connection, markets: list[str]) -> list[dict]:
    """Alle Werte der angegebenen Märkte, unabhängig vom Signal-Scan (für Tests wie Runde 7)."""
    return load(conn, markets, screener=True)


def ensure_security(conn: sqlite3.Connection, ticker: str, *, commit: bool = True) -> dict:
    """Legt eine einzelne Aktie an (für 'pruefe' mit Aktien außerhalb des Universums)."""
    row = conn.execute("SELECT * FROM securities WHERE ticker=?", (ticker,)).fetchone()
    if row:
        return dict(row)
    # Euro-Börsen (Xetra, Frankfurt, Mailand, Paris, Amsterdam, ...) handeln in EUR. Vorher galt nur .DE/.F
    # als Euro, z. B. 3GOL.MI wurde als US-Dollar geführt und Kurs, Gewinn und Kauf falsch umgerechnet.
    # London, Zürich, Stockholm, Tokio usw. haben eigene Währungen (markets.SUFFIX_CURRENCY).
    market = mk.market_of_suffix(ticker)
    currency = mk.currency_of(ticker)
    conn.execute(
        "INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) VALUES (?,?,?,?,?,?,?)",
        (ticker, ticker, market, currency, "", "manuell", date.today().isoformat()),
    )
    if commit:
        conn.commit()
    return dict(conn.execute("SELECT * FROM securities WHERE ticker=?", (ticker,)).fetchone())
