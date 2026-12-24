"""Zeitpunktgenaue Bilanzdaten aus SEC EDGAR (kostenlos, nur US-Firmen, XBRL ab etwa 2009).

Warum: Die Tabelle `fundamentals` kennt nur den heutigen Stand (Yahoo). Ein Backtest mit Qualitätsregeln würde damit
die Zukunft kennen. EDGAR speichert zu jeder Zahl, **wann** sie veröffentlicht wurde (`filed`). Eine Kennzahl gilt im
Backtest erst ab dem Handelstag nach der Veröffentlichung.

Ablauf:
1. `fetch` lädt je Firma die "companyfacts" (data.sec.gov/api/xbrl/companyfacts/CIK##########.json) und behält nur
   die wenigen Posten, die gebraucht werden (Gewinn, Umsatz, Bruttogewinn, Bilanzsumme, Verbindlichkeiten,
   Eigenkapital, operativer Cashflow). Ergebnis: Tabelle `sec_facts` und optional eine CSV.gz.
2. `pit_metrics` rechnet daraus je Veröffentlichung die Kennzahlen der letzten 12 Monate (TTM) so, wie sie an dem Tag
   bekannt waren: ROA, Bruttomarge, Bruttogewinn je Bilanzsumme, Gewinnwachstum, Umsatzwachstum, Verschuldung,
   Cashflow-Qualität.
3. `daily_frames` macht daraus tägliche Tabellen (Datum × Aktie) für den Backtest.

Grenzen: Nur Firmen mit SEC-Meldungen (US, keine DAX-Werte). XBRL gibt es für große Firmen ab Mitte 2009, für alle ab
2011. Für Firmen, deren Ticker heute nicht mehr bei der SEC geführt wird, wird der Name abgeglichen, das klappt nicht
immer. Banken haben keinen Bruttogewinn (Kennzahl fehlt dann, der Sektor-z-Wert vergleicht nur Firmen mit Wert).
Die SEC verlangt einen User-Agent und höchstens 10 Abrufe pro Sekunde.
"""
from __future__ import annotations

import gzip
import io
import json
import os
import re
import sqlite3
import time
import urllib.request
from datetime import datetime, timezone
from dataclasses import dataclass

import numpy as np
import pandas as pd
from . import sql

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
NAMES_URL = "https://www.sec.gov/Archives/edgar/cik-lookup-data.txt"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
DEFAULT_UA = "find-stocks research script (private, non-commercial)"

# Posten -> XBRL-Namen in Reihenfolge der Priorität (Firmen wechseln die Namen, z. B. 2018 bei Umsatz)
CONCEPTS: dict[str, list[str]] = {
    "ni": ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"],
    "rev": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet", "SalesRevenueServicesNet"],
    "gp": ["GrossProfit"],
    "cogs": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold", "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "assets": ["Assets"],
    "liab": ["Liabilities"],
    "equity": ["StockholdersEquity",
               "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
}
FLOWS = ("ni", "rev", "gp", "cogs", "ocf")
INSTANTS = ("assets", "liab", "equity")

# Zusatzposten für das Analysten-Scoring (Runde 15): Bewertung, Kapitalrückfluss, Investitionen, Gewinnüberraschung.
# Je Posten (Taxonomie, Einheit, XBRL-Namen in Prioritätsreihenfolge). Sie ändern die Kennzahlen oben nicht.
EXTRA: dict[str, tuple[str, str, list[str]]] = {
    "shares": ("dei", "shares", ["EntityCommonStockSharesOutstanding"]),
    "shares_bs": ("us-gaap", "shares", ["CommonStockSharesOutstanding"]),
    "shares_dil": ("us-gaap", "shares", ["WeightedAverageNumberOfDilutedSharesOutstanding",
                                         "WeightedAverageNumberOfShareOutstandingBasicAndDiluted"]),
    "eps": ("us-gaap", "USD/shares", ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted",
                                      "EarningsPerShareBasic"]),
    "div": ("us-gaap", "USD", ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends"]),
    "buyback": ("us-gaap", "USD", ["PaymentsForRepurchaseOfCommonStock"]),
    "issue": ("us-gaap", "USD", ["ProceedsFromIssuanceOfCommonStock"]),
    "capex": ("us-gaap", "USD", ["PaymentsToAcquirePropertyPlantAndEquipment"]),
    "opinc": ("us-gaap", "USD", ["OperatingIncomeLoss"]),
    "cash": ("us-gaap", "USD", ["CashAndCashEquivalentsAtCarryingValue",
                                "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"]),
    "ltdebt": ("us-gaap", "USD", ["LongTermDebtNoncurrent", "LongTermDebt"]),
    # Buffett-Check (Runde 23): Kostenstruktur, Zinslast, Bilanzposten
    "sga": ("us-gaap", "USD", ["SellingGeneralAndAdministrativeExpense", "GeneralAndAdministrativeExpense"]),
    "rnd": ("us-gaap", "USD", ["ResearchAndDevelopmentExpense",
                               "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"]),
    "dep": ("us-gaap", "USD", ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
                               "DepreciationAmortizationAndAccretionNet", "Depreciation"]),
    "interest": ("us-gaap", "USD", ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt",
                                    "InterestAndDebtExpense"]),
    "stdebt": ("us-gaap", "USD", ["DebtCurrent", "LongTermDebtCurrent", "ShortTermBorrowings"]),
    "retained": ("us-gaap", "USD", ["RetainedEarningsAccumulatedDeficit"]),
    "treasury": ("us-gaap", "USD", ["TreasuryStockValue", "TreasuryStockCommonValue"]),
    "pref": ("us-gaap", "USD", ["PreferredStockValue", "PreferredStockValueOutstanding"]),
}
EXTRA_FLOWS = ("eps", "div", "buyback", "issue", "capex", "opinc", "shares_dil", "sga", "rnd", "dep", "interest")
EXTRA_INSTANTS = ("shares", "shares_bs", "cash", "ltdebt", "stdebt", "retained", "treasury", "pref")


def concept_names(item: str) -> list[str]:
    return CONCEPTS[item] if item in CONCEPTS else EXTRA[item][2]

SCHEMA = """
CREATE TABLE IF NOT EXISTS sec_facts (
    ticker TEXT, cik INTEGER, item TEXT, concept TEXT, start TEXT, "end" TEXT, val REAL, form TEXT, filed TEXT,
    PRIMARY KEY (ticker, item, concept, start, "end", filed)
);
CREATE TABLE IF NOT EXISTS sec_ciks (ticker TEXT PRIMARY KEY, cik INTEGER, how TEXT, fetched TEXT);
"""


# ---------------- Laden (Netzwerk) ----------------

def _get(url: str, ua: str, retries: int = 4) -> bytes:
    last = None
    for k in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return raw
        except urllib.error.HTTPError as e:   # 404 = keine XBRL-Daten
            if e.code == 404:
                raise
            last = e
        except Exception as e:  # noqa: BLE001  Netzfehler: kurz warten und erneut
            last = e
        time.sleep(1.5 * (k + 1))
    raise last  # type: ignore[misc]


def norm_name(s: str) -> str:
    s = re.sub(r"\(.*?\)", " ", str(s).upper())
    s = s.replace("&", " AND ")
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    s = re.sub(r"\b(THE|INC|INCORPORATED|CORP|CORPORATION|CO|COMPANY|LTD|LIMITED|PLC|HOLDINGS?|GROUP|NV|SA|AG|LP|"
               r"CLASS [A-Z]|CL [A-Z]|NEW|DE|DEL)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _local_ua() -> str | None:
    """User-Agent aus ~/.find_stocks/sec_user_agent (nur lokal, nie im Repo). Die SEC verlangt eine echte
    Kontaktadresse, z. B. "find-stocks research name@example.com"."""
    p = os.path.expanduser("~/.find_stocks/sec_user_agent")
    try:
        with open(p, encoding="utf-8") as fh:
            return fh.read().strip() or None
    except OSError:
        return None


def ticker_map(ua: str) -> dict[str, int]:
    js = json.loads(_get(TICKERS_URL, ua))
    out = {}
    for v in js.values():
        out[str(v["ticker"]).upper().replace(".", "-")] = int(v["cik_str"])
    return out


def name_map(ua: str) -> dict[str, int]:
    """Alle je bei der SEC gemeldeten Namen -> CIK (für ausgeschiedene Firmen). Nur eindeutige Namen."""
    raw = _get(NAMES_URL, ua).decode("latin-1")
    seen: dict[str, set] = {}
    for line in raw.splitlines():
        parts = line.rstrip(":").rsplit(":", 1)
        if len(parts) != 2 or not parts[1].isdigit():
            continue
        seen.setdefault(norm_name(parts[0]), set()).add(int(parts[1]))
    return {k: next(iter(v)) for k, v in seen.items() if len(v) == 1 and k}


def us_tickers(conn: sqlite3.Connection) -> dict[str, str]:
    """US-Ticker mit Kursen (heutige Mitglieder und ausgeschiedene Firmen) -> Name."""
    names = {r[0]: r[1] for r in conn.execute("SELECT ticker, name FROM securities WHERE market='us'")}
    try:
        for tk, nm in conn.execute("SELECT DISTINCT ticker, name FROM index_changes WHERE ticker IS NOT NULL"):
            names.setdefault(tk, nm)
    except sqlite3.Error:
        pass
    have = {r[0] for r in conn.execute("SELECT DISTINCT ticker FROM prices")}
    return {tk: (nm or "") for tk, nm in names.items() if tk in have and "." not in tk and not tk.startswith("^")}


def extract(facts: dict, extra: bool = True) -> list[dict]:
    """Nur die benötigten Posten aus einer companyfacts-Antwort (10-K/10-Q und Änderungen), mit `extra` auch die
    Zusatzposten für das Analysten-Scoring (Aktienzahl, EPS, Dividenden, Rückkäufe, Investitionen)."""
    rows = []
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    for item, names in CONCEPTS.items():
        for c in names:
            units = (gaap.get(c) or {}).get("units") or {}
            for x in units.get("USD", []):
                form = str(x.get("form", ""))
                if not form.startswith(("10-K", "10-Q", "20-F", "40-F")):
                    continue
                rows.append({"item": item, "concept": c, "start": x.get("start"), "end": x.get("end"),
                             "val": x.get("val"), "form": form, "filed": x.get("filed")})
    if not extra:
        return rows
    for item, (tax, unit, names) in EXTRA.items():
        tx = (facts.get("facts") or {}).get(tax) or {}
        for c in names:
            for x in ((tx.get(c) or {}).get("units") or {}).get(unit, []):
                form = str(x.get("form", ""))
                if not form.startswith(("10-K", "10-Q", "20-F", "40-F")):
                    continue
                rows.append({"item": item, "concept": c, "start": x.get("start"), "end": x.get("end"),
                             "val": x.get("val"), "form": form, "filed": x.get("filed")})
    return rows


def fetch(conn: sqlite3.Connection, ua: str | None = None, csv_out: str | None = None, only: list[str] | None = None,
          pause: float = 0.12, log=print, hints: dict[str, dict] | None = None) -> dict:
    """hints (Runde 17): je Ticker {"name", "cik", "removed"}. Für ausgeschiedene Firmen zuerst die CIK aus der
    Indexliste, dann der Name, erst dann der heutige Ticker (Ticker werden neu vergeben)."""
    ua = ua or os.environ.get("SEC_USER_AGENT") or _local_ua() or DEFAULT_UA
    conn.executescript(SCHEMA)
    tickers = us_tickers(conn)
    hints = hints or {}
    if only:
        tickers = {t: tickers.get(t, "") or (hints.get(t) or {}).get("name", "") for t in only}
    tmap = ticker_map(ua)
    nmap: dict[str, int] | None = None
    stats = {"tickers": len(tickers), "cik_ticker": 0, "cik_name": 0, "cik_liste": 0, "ohne_cik": 0,
             "ohne_daten": 0, "facts": 0}
    by_cik: dict[int, dict] = {}

    def by_name(nm):
        nonlocal nmap
        if not nm:
            return None
        if nmap is None:
            log("Lade SEC-Namensliste für ausgeschiedene Firmen ...")
            nmap = name_map(ua)
        return nmap.get(norm_name(nm))

    for i, (tk, nm) in enumerate(sorted(tickers.items()), 1):
        h = hints.get(tk) or {}
        cik, how = None, "ticker"
        if h.get("cik"):
            cik, how = int(h["cik"]), "liste"
        elif h.get("removed"):
            cik, how = by_name(nm), "name"
            if cik is None:
                cik, how = tmap.get(tk.upper()), "ticker"
        else:
            cik = tmap.get(tk.upper())
            if cik is None:
                cik, how = by_name(nm), "name"
        if cik is None:
            stats["ohne_cik"] += 1
            continue
        stats["cik_" + how] += 1
        if cik not in by_cik:
            time.sleep(pause)
            try:
                by_cik[cik] = {"rows": extract(json.loads(_get(FACTS_URL.format(cik=cik), ua)))}
            except urllib.error.HTTPError:
                by_cik[cik] = {"rows": []}
        rows = by_cik[cik]["rows"]
        if not rows:
            stats["ohne_daten"] += 1
        conn.execute("DELETE FROM sec_facts WHERE ticker=?", (tk,))
        sql.upsert(conn, "sec_facts",
                  [(tk, cik, r["item"], r["concept"], r["start"], r["end"], r["val"], r["form"], r["filed"])
                   for r in rows], many=True)
        sql.upsert(conn, "sec_ciks", (tk, cik, how, datetime.now(timezone.utc).date().isoformat()))
        stats["facts"] += len(rows)
        # Nach jedem Ticker festschreiben: sonst hält der Lauf die Schreibsperre über 50 SEC-Abrufe (Minuten)
        # hinweg, und die Web-App bekommt in der Zeit nur "database is locked".
        conn.commit()
        if i % 50 == 0:
            log(f"  {i}/{len(tickers)} Ticker, {stats['facts']} Zahlen")
    conn.commit()
    if csv_out:
        export_csv(conn, csv_out)
    return stats


def export_csv(conn: sqlite3.Connection, path: str) -> None:
    df = pd.read_sql("SELECT * FROM sec_facts", conn)
    df.to_csv(path, index=False, compression="gzip")


def import_csv(conn: sqlite3.Connection, path: str) -> int:
    conn.executescript(SCHEMA)
    df = pd.read_csv(path)
    conn.execute("DELETE FROM sec_facts")
    df[["ticker", "cik", "item", "concept", "start", "end", "val", "form", "filed"]].to_sql(
        "sec_facts", conn, if_exists="append", index=False, chunksize=50000)
    conn.commit()
    return len(df)


_FACT_COLS = ("ticker", "item", "concept", "start", "end", "val", "filed")


def load_facts(conn: sqlite3.Connection, tickers=None) -> pd.DataFrame:
    """SEC-Zahlen, mit `tickers` nur für diese Aktien (gleiche Zeilenfolge wie ohne Filter).

    Stückweise gelesen, und gleiche Texte (Ticker, Posten, Datum) liegen nur einmal im Speicher. In einem Zug geladen
    belegte die Tabelle mehrere GB und ließ den Container im Tageslauf am Speicherlimit abstürzen (24. 12. 2026)."""
    want = None if tickers is None else set(tickers)
    pool: dict[str, str] = {}
    parts = []
    try:
        for df in pd.read_sql('SELECT ticker, item, concept, start, "end", val, filed FROM sec_facts', conn,
                              chunksize=50_000):
            if want is not None:
                df = df[df["ticker"].isin(want)].copy()
            if df.empty:
                continue
            for c in _FACT_COLS:
                if c != "val":
                    df[c] = pd.Series([pool.setdefault(v, v) for v in df[c]], index=df.index, dtype=df[c].dtype)
            parts.append(df)
    except Exception:  # noqa: BLE001  Tabelle fehlt
        return pd.DataFrame(columns=list(_FACT_COLS))
    if not parts:
        return pd.DataFrame(columns=list(_FACT_COLS))
    return pd.concat(parts, ignore_index=True)


# ---------------- Zeitpunktgenaue Kennzahlen ----------------

def _pool(df: pd.DataFrame, item: str) -> pd.DataFrame:
    """Ein Posten über alle XBRL-Namen: je Zeitraum (start, end) der Wert des wichtigsten Namens, und zwar die
    **erste** Veröffentlichung (spätere Korrekturen kennt der Backtest erst ab ihrem eigenen Datum nicht, das
    ist bewusst vorsichtig und vermeidet Vorausschau)."""
    d = df[df["item"] == item]
    if d.empty:
        return d
    prio = {c: i for i, c in enumerate(concept_names(item))}
    d = d.assign(prio=d["concept"].map(prio).fillna(99))
    d = d.sort_values(["filed", "prio"])
    keys = ["start", "end"] if item in FLOWS or item in EXTRA_FLOWS else ["end"]
    # erst je Name die erste Meldung, dann je Zeitraum den wichtigsten Namen
    d = d.drop_duplicates(keys + ["concept"], keep="first")
    d = d.sort_values(["prio", "filed"]).drop_duplicates(keys, keep="first")
    return d.sort_values("filed")


def ttm_series(d: pd.DataFrame) -> pd.DataFrame:
    """TTM-Werte je Veröffentlichungsdatum: (filed, end, ttm). Jahreswert, sonst Vorjahr + YTD − Vorjahres-YTD."""
    if d.empty:
        return pd.DataFrame(columns=["filed", "end", "ttm"])
    d = d.dropna(subset=["start", "end", "val", "filed"]).copy()
    d["s"] = pd.to_datetime(d["start"])
    d["e"] = pd.to_datetime(d["end"])
    d["f"] = pd.to_datetime(d["filed"])
    d["dur"] = (d["e"] - d["s"]).dt.days
    d = d[(d["dur"] >= 80) & (d["dur"] <= 380)]
    out = []
    have: set = set()
    recs = d.to_dict("records")
    for f in sorted(d["f"].unique()):
        known = [r for r in recs if r["f"] <= f]
        for E in sorted({r["e"] for r in recs if r["f"] == f}):   # auch Vorjahreszahlen derselben Meldung
            if E in have:
                continue
            v = _ttm_at(known, E)
            if v is not None:
                out.append((f, E, v))
                have.add(E)
    return pd.DataFrame(out, columns=["filed", "end", "ttm"])


def _ttm_at(known: list[dict], E) -> float | None:
    ann = [r for r in known if r["e"] == E and 350 <= r["dur"] <= 380]
    if ann:
        return float(ann[0]["val"])
    for y in sorted([r for r in known if r["e"] == E and r["dur"] < 300], key=lambda r: -r["dur"]):
        prev = [r for r in known if abs((y["e"] - r["e"]).days - 365) <= 15 and abs(r["dur"] - y["dur"]) <= 12]
        fy = [r for r in known if 350 <= r["dur"] <= 380 and 0 <= (y["s"] - r["e"]).days <= 12]
        if prev and fy:
            return float(fy[0]["val"]) + float(y["val"]) - float(prev[0]["val"])
    return None


def instant_series(d: pd.DataFrame) -> pd.DataFrame:
    if d.empty:
        return pd.DataFrame(columns=["filed", "end", "val"])
    d = d.dropna(subset=["end", "val", "filed"]).copy()
    d["e"] = pd.to_datetime(d["end"])
    d["f"] = pd.to_datetime(d["filed"])
    out = []
    for f in sorted(d["f"].unique()):
        known = d[d["f"] <= f]
        r = known.loc[known["e"].idxmax()]
        out.append((f, r["e"], float(r["val"])))
    return pd.DataFrame(out, columns=["filed", "end", "val"])


def _asof(series: pd.DataFrame, col: str, dates: pd.DatetimeIndex) -> tuple[np.ndarray, np.ndarray]:
    """Für jedes Datum den letzten bekannten Wert und dessen Stichtag."""
    if series.empty:
        return np.full(len(dates), np.nan), np.full(len(dates), np.datetime64("NaT", "ns"), dtype="datetime64[ns]")
    s = _running_latest(series)
    pos = np.searchsorted(s["filed"].to_numpy(dtype="datetime64[ns]"), dates.to_numpy(dtype="datetime64[ns]"),
                          side="right") - 1
    vals = s[col].to_numpy(dtype=float)
    ends = s["end"].to_numpy(dtype="datetime64[ns]")
    v = np.where(pos >= 0, vals[np.clip(pos, 0, None)], np.nan)
    e = np.where(pos >= 0, ends[np.clip(pos, 0, None)], np.datetime64("NaT", "ns"))
    return v, e


def _running_latest(series: pd.DataFrame) -> pd.DataFrame:
    """Je Veröffentlichungsdatum der Wert mit dem jüngsten Stichtag, der bis dahin bekannt war."""
    s = series.sort_values(["filed", "end"])
    keep, best = [], None
    for i, e in zip(s.index, s["end"]):
        if best is None or e >= best:
            keep.append(i)
            best = e
    return s.loc[keep].drop_duplicates("filed", keep="last")


def _lagged_ttm(ttm: pd.DataFrame, at_filed: pd.Timestamp, end: pd.Timestamp) -> float:
    """TTM-Wert für den Stichtag ein Jahr vor `end`, wie er bis `at_filed` bekannt war."""
    k = ttm[(ttm["filed"] <= at_filed) & ((end - ttm["end"]).dt.days.between(350, 380))]
    return float(k["ttm"].iloc[-1]) if len(k) else np.nan


METRICS = ("roa", "gm", "gpa", "ni_growth", "rev_growth", "leverage", "accruals")


def pit_metrics(facts: pd.DataFrame) -> pd.DataFrame:
    """Kennzahlen je Aktie und Veröffentlichungsdatum (Spalte `known` = Tag, an dem sie bekannt waren)."""
    rows = []
    for tk, df in facts.groupby("ticker"):
        ttm = {it: ttm_series(_pool(df, it)) for it in FLOWS}
        inst = {it: instant_series(_pool(df, it)) for it in INSTANTS}
        dates = sorted(set().union(*[set(t["filed"]) for t in ttm.values()], *[set(t["filed"]) for t in inst.values()]))
        if not dates:
            continue
        idx = pd.DatetimeIndex(dates)
        cur = {}
        for it, t in ttm.items():
            cur[it], cur[it + "_end"] = _asof(t, "ttm", idx)
        for it, t in inst.items():
            cur[it], cur[it + "_end"] = _asof(t, "val", idx)
        ni_prev = np.array([_lagged_ttm(ttm["ni"], f, pd.Timestamp(e)) if not pd.isna(e) else np.nan
                            for f, e in zip(idx, cur["ni_end"])])
        rev_prev = np.array([_lagged_ttm(ttm["rev"], f, pd.Timestamp(e)) if not pd.isna(e) else np.nan
                             for f, e in zip(idx, cur["rev_end"])])
        A = np.where(cur["assets"] > 0, cur["assets"], np.nan)
        gp = np.where(np.isfinite(cur["gp"]), cur["gp"], cur["rev"] - cur["cogs"])
        liab = np.where(np.isfinite(cur["liab"]), cur["liab"], cur["assets"] - cur["equity"])
        rev = np.where(cur["rev"] > 0, cur["rev"], np.nan)
        out = pd.DataFrame({
            "ticker": tk, "known": idx,
            "end": cur["ni_end"],
            "roa": cur["ni"] / A,
            "gm": gp / rev,
            "gpa": gp / A,
            "ni_growth": (cur["ni"] - ni_prev) / A,
            "rev_growth": rev / np.where(rev_prev > 0, rev_prev, np.nan) - 1,
            "leverage": liab / A,
            "accruals": (cur["ocf"] - cur["ni"]) / A,
        })
        rows.append(out)
    if not rows:
        return pd.DataFrame(columns=["ticker", "known", "end", *METRICS])
    m = pd.concat(rows, ignore_index=True)
    # Ausreißer kappen (kleine Bilanzsummen, Sondereffekte)
    for c, lo, hi in (("roa", -1, 1), ("gm", -1, 1), ("gpa", -1, 3), ("ni_growth", -1, 1), ("rev_growth", -0.9, 3),
                      ("leverage", 0, 2), ("accruals", -1, 1)):
        m[c] = m[c].clip(lo, hi)
    return m


def daily_frames(metrics: pd.DataFrame, idx: pd.DatetimeIndex, tickers: list[str], max_age_days: int = 456,
                 lag_days: int = 1) -> dict[str, pd.DataFrame]:
    """Tägliche Tabellen je Kennzahl. Gültig ab `lag_days` Kalendertag(en) nach der Veröffentlichung (Meldungen
    kommen oft nach Börsenschluss), höchstens `max_age_days` nach dem Stichtag (sonst veraltet)."""
    out = {c: pd.DataFrame(np.nan, index=idx, columns=tickers) for c in METRICS}
    if metrics.empty:
        return out
    days = idx.to_numpy(dtype="datetime64[ns]")
    for tk, g in metrics.groupby("ticker"):
        if tk not in out["roa"].columns:
            continue
        g = g.sort_values("known")
        known = (g["known"] + pd.Timedelta(days=lag_days)).to_numpy(dtype="datetime64[ns]")
        pos = np.searchsorted(known, days, side="right") - 1
        valid = pos >= 0
        ends = g["end"].to_numpy(dtype="datetime64[ns]")
        age = np.where(valid, (days - ends[np.clip(pos, 0, None)]) / np.timedelta64(1, "D"), np.inf)
        ok = valid & (age <= max_age_days)
        for c in METRICS:
            v = g[c].to_numpy(dtype=float)
            out[c][tk] = np.where(ok, v[np.clip(pos, 0, None)], np.nan)
    return out


@dataclass
class Coverage:
    tickers: int
    with_data: int
    first: str | None


def coverage(frames: dict[str, pd.DataFrame], year: int) -> float:
    """Anteil der Aktien mit ROA-Wert am ersten Handelstag des Jahres."""
    roa = frames["roa"]
    d = roa.index[roa.index >= pd.Timestamp(f"{year}-01-01")]
    if not len(d):
        return float("nan")
    return float(roa.loc[d[0]].notna().mean())


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.edgar")
    ap.add_argument("aktion", choices=["laden", "import", "export", "info"])
    ap.add_argument("--db")
    ap.add_argument("--csv", help="laden/export: zusätzlich als CSV.gz schreiben; import: Datei einlesen")
    ap.add_argument("--user-agent", help="User-Agent für die SEC (sonst SEC_USER_AGENT oder Standard)")
    ap.add_argument("--nur", nargs="+", help="nur diese Ticker")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    if a.aktion == "laden":
        st = fetch(conn, a.user_agent, a.csv, a.nur)
        print(st)
    elif a.aktion == "import":
        print(import_csv(conn, a.csv), "Zeilen")
    elif a.aktion == "export":
        export_csv(conn, a.csv)
    m = pit_metrics(load_facts(conn))
    print(f"{m['ticker'].nunique()} Firmen mit Kennzahlen, {len(m)} Veröffentlichungen, ab "
          f"{m['known'].min() if len(m) else '-'}")


if __name__ == "__main__":
    main()
