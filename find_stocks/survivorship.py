"""Überlebens-Verzerrung (Survivorship-Bias) im Backtest verkleinern, soweit es kostenlos geht.

Problem: Die Indexlisten enthalten nur die heutigen Mitglieder. Der Backtest handelt damit 2008 Firmen, die erst
später groß geworden sind (Tesla kam 2020 in den S&P 500), und kennt die Verlierer nicht, die zwischendurch
rausgeflogen oder pleite gegangen sind. Beides lässt Long-Ergebnisse zu gut aussehen.

Was kostenlos machbar ist (nur S&P 500):
1. Zeitpunktgenaue Mitgliedschaft aus Wikipedia: Spalte "Date added" der heutigen Mitglieder und die Tabelle
   der Änderungen ("Historical components of the S&P 500"). Der Backtest kauft eine Aktie nur an Tagen, an denen
   sie wirklich im Index war. Das entfernt den Vorausschau-Fehler "heute groß, also damals schon gekauft".
2. Ausgeschiedene Firmen: deren Ticker werden bei Yahoo nachgeladen ('find-stocks daten ausgeschiedene') und mit
   ihrer Mitgliedszeit in den Backtest genommen.

Grenzen (ehrlich):
- Yahoo löscht übernommene und pleitegegangene Firmen fast immer (Lehman, SVB, Twitter, Activision: keine Kurse).
  Verfügbar sind meist nur Firmen, die wegen gesunkenen Börsenwerts in kleinere Indizes abgestiegen sind.
- Wiederverwendete Ticker (z. B. "WB", "EMC", "Q") zeigen bei Yahoo heute eine andere Firma. Kursreihen, die erst
  nach dem Ausscheiden beginnen oder bei Übernahmen weit danach weiterlaufen, werden verworfen.
- Die Wikipedia-Liste der Änderungen ist vor etwa 2011 lückenhaft (8 bis 13 statt üblich 20 bis 40 je Jahr).
- Für DAX, MDAX, SDAX, TecDAX und Euro Stoxx 50 gibt es keine kostenlose, maschinenlesbare Änderungsliste.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date

import pandas as pd
from . import sql

SP500_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
SP500_CHANGES_URL = "https://en.wikipedia.org/wiki/Historical_components_of_the_S%26P_500"
_GONE = re.compile(r"acqui|merg|bankrupt|chapter 11|spun|spin|delist|went private|taken private", re.IGNORECASE)


def norm(t) -> str | None:
    if not isinstance(t, str):
        return None
    t = re.sub(r"\[.*?\]", "", t).strip().upper()
    if not t or t in ("NAN", "—", "-"):
        return None
    return t.replace(".", "-")


def _date(v) -> str | None:
    try:
        d = pd.to_datetime(str(v)[:30], errors="coerce")
    except (ValueError, TypeError):
        return None
    return None if pd.isna(d) else d.strftime("%Y-%m-%d")


def parse_changes(tables: list[pd.DataFrame]) -> list[dict]:
    """Änderungstabelle (Effective Date | Added Ticker, Security | Removed Ticker, Security | Reason)."""
    for tbl in tables:
        cols = [" ".join(str(x) for x in c) if isinstance(c, tuple) else str(c) for c in tbl.columns]
        low = [c.lower() for c in cols]
        if not any("added" in c for c in low) or not any("removed" in c for c in low):
            continue
        dcol = next(i for i, c in enumerate(low) if "date" in c)
        acol = next(i for i, c in enumerate(low) if "added" in c and "ticker" in c)
        rcol = next(i for i, c in enumerate(low) if "removed" in c and "ticker" in c)
        why = next((i for i, c in enumerate(low) if "reason" in c), None)
        out = []
        for row in tbl.itertuples(index=False):
            d = _date(row[dcol])
            if not d:
                continue
            out.append({"date": d, "added": norm(row[acol]), "removed": norm(row[rcol]),
                        "reason": str(row[why]) if why is not None and isinstance(row[why], str) else ""})
        return out
    return []


def parse_added(tables: list[pd.DataFrame]) -> dict[str, str]:
    """Heutige Mitglieder mit Aufnahmedatum (Spalte "Date added")."""
    for tbl in tables:
        cols = {str(c).strip().lower(): c for c in tbl.columns}
        if "symbol" in cols and "date added" in cols:
            out = {}
            for tk, d in zip(tbl[cols["symbol"]], tbl[cols["date added"]]):
                t, dd = norm(tk), _date(d)
                if t:
                    out[t] = dd or "1900-01-01"
            return out
    return {}


def fetch_sp500(conn: sqlite3.Connection, log=print) -> tuple[int, int]:
    """Lädt Aufnahmedaten und Änderungen des S&P 500 von Wikipedia und speichert sie (Tabelle index_changes)."""
    from .universe import _fetch_tables
    added = parse_added(_fetch_tables(SP500_URL))
    changes = parse_changes(_fetch_tables(SP500_CHANGES_URL))
    if not added or not changes:
        raise RuntimeError("Wikipedia-Tabellen zum S&P 500 nicht gefunden (Seite umgebaut?)")
    store(conn, added, changes)
    log(f"S&P 500: {len(added)} heutige Mitglieder mit Aufnahmedatum, {len(changes)} Änderungen seit "
        f"{min(c['date'] for c in changes)[:4]}.")
    return len(added), len(changes)


def store(conn: sqlite3.Connection, added: dict[str, str], changes: list[dict]) -> None:
    conn.execute("DELETE FROM index_changes WHERE idx='sp500'")
    sql.insert_ignore(conn, "index_changes", [("sp500", d, tk, None, "heute im Index") for tk, d in added.items()],
                     many=True)
    sql.insert_ignore(conn, "index_changes", [("sp500", c["date"], c["added"], c["removed"], c["reason"])
                                             for c in changes], many=True)
    conn.commit()


def load(conn: sqlite3.Connection) -> tuple[dict[str, str], list[dict]]:
    rows = [dict(r) for r in conn.execute("SELECT * FROM index_changes WHERE idx='sp500'")]
    added = {r["added"]: r["date"] for r in rows if r["reason"] == "heute im Index"}
    changes = [r for r in rows if r["reason"] != "heute im Index"]
    return added, changes


def intervals(current_added: dict[str, str], changes: list[dict], today: str | None = None) -> dict[str, list[list]]:
    """Mitgliedszeiten je Ticker [[von, bis], ...] (von None = schon vor Beginn der Liste, bis None = heute).

    Rückwärts von der heutigen Liste: jede Aufnahme beendet (rückwärts gesehen) eine Mitgliedschaft, jedes
    Ausscheiden beginnt eine. Für heutige Mitglieder begrenzt zusätzlich das Aufnahmedatum.
    """
    today = today or date.today().isoformat()
    open_end: dict[str, str | None] = {tk: None for tk in current_added}   # ticker -> Ende der laufenden Zeit
    out: dict[str, list[list]] = {}
    for c in sorted(changes, key=lambda x: x["date"], reverse=True):
        a, r, d = c.get("added"), c.get("removed"), c["date"]
        if a and a in open_end:
            out.setdefault(a, []).append([d, open_end.pop(a)])
        if r and r != a and r not in open_end:
            open_end[r] = d
    for tk, end in open_end.items():
        start = current_added.get(tk) if end is None else None
        out.setdefault(tk, []).append([start if start and start > "1900-12-31" else None, end])
    for tk in out:
        out[tk].sort(key=lambda x: x[0] or "")
    return out


def removed_info(changes: list[dict]) -> dict[str, dict]:
    """Ausgeschiedene Ticker mit letztem Ausscheidungsdatum und ob die Firma übernommen/aufgelöst wurde."""
    out: dict[str, dict] = {}
    for c in sorted(changes, key=lambda x: x["date"]):
        r = c.get("removed")
        if r:
            out[r] = {"date": c["date"], "gone": bool(_GONE.search(c.get("reason") or ""))}
    return out


def valid_history(df: pd.DataFrame, removed_on: str, gone: bool) -> str | None:
    """None = Kursreihe passt zur ausgeschiedenen Firma, sonst der Grund für das Verwerfen."""
    if df is None or df.empty:
        return "keine Kurse bei Yahoo"
    first, last = df.index[0], df.index[-1]
    rd = pd.Timestamp(removed_on)
    if first > rd - pd.Timedelta(days=365):
        return "Kurse beginnen erst kurz vor oder nach dem Ausscheiden (Ticker wohl neu vergeben)"
    if gone and last > rd + pd.Timedelta(days=60):
        return "übernommen, aber Kurse laufen weiter (Ticker wohl neu vergeben)"
    return None


def member_series(iv: list[list], index: pd.DatetimeIndex) -> pd.Series:
    m = pd.Series(False, index=index)
    for a, b in iv:
        lo = pd.Timestamp(a) if a else index[0]
        hi = pd.Timestamp(b) - pd.Timedelta(days=1) if b else index[-1]
        m[(index >= lo) & (index <= hi)] = True
    return m


def removed_tickers(conn: sqlite3.Connection, since: str = "2006-01-01") -> list[str]:
    _, changes = load(conn)
    return sorted({c["removed"] for c in changes if c.get("removed") and c["date"] >= since})


def prepare(conn: sqlite3.Connection, dfs: dict, mk: dict, sc: dict) -> tuple[dict[str, pd.Series], dict, str]:
    """Für 'backtest --zeitpunktgenau': US-Universum = S&P 500 mit Mitgliedszeiten plus ausgeschiedene Firmen mit
    brauchbaren Kursen. US-Aktien ohne S&P-500-Historie (nur Nasdaq-100 usw.) fallen raus, DE bleibt wie bisher.
    Ändert dfs/mk/sc direkt. Gibt (members, Statistik, Text) zurück."""
    from . import data, sectors
    added, changes = load(conn)
    if not added:
        raise RuntimeError("Keine S&P-500-Historie gespeichert. Zuerst: find-stocks daten ausgeschiedene")
    iv = intervals(added, changes)
    info = removed_info(changes)
    first_day = min(df.index[0] for df in dfs.values()) if dfs else pd.Timestamp("2006-12-01")
    stats = {"removed_total": 0, "removed_used": 0, "dropped_us_non_sp500": 0, "reasons": {}}
    for tk in [t for t in list(dfs) if mk.get(t) == "us" and t not in iv]:
        dfs.pop(tk), mk.pop(tk, None), sc.pop(tk, None)
        stats["dropped_us_non_sp500"] += 1
    funda = sectors.load(conn)
    for tk, meta in info.items():
        if meta["date"] < first_day.strftime("%Y-%m-%d") or tk in added:
            continue
        stats["removed_total"] += 1
        if tk in dfs:
            df = dfs[tk]
        else:
            df = data.load_prices(conn, tk)
        why = valid_history(df, meta["date"], meta["gone"])
        if why is None and len(df) <= 300:
            why = "zu kurze Kursreihe"
        if why:
            stats["reasons"][why] = stats["reasons"].get(why, 0) + 1
            dfs.pop(tk, None)
            continue
        dfs[tk] = df
        mk[tk] = "us"
        sc[tk] = sectors.normalize((funda.get(tk) or {}).get("sector") or "")
        stats["removed_used"] += 1
    members = {tk: member_series(iv[tk], dfs[tk].index) for tk in dfs if mk.get(tk) == "us" and tk in iv}
    reasons = ", ".join(f"{n} {k}" for k, n in sorted(stats["reasons"].items(), key=lambda x: -x[1]))
    text = (f"Zeitpunktgenau (S&P 500): {len(members)} US-Werte mit Mitgliedszeiten, davon {stats['removed_used']} von "
            f"{stats['removed_total']} seit {first_day.year} ausgeschiedenen Firmen mit brauchbaren Kursen "
            f"(verworfen: {reasons or 'keine'}). {stats['dropped_us_non_sp500']} US-Werte ohne S&P-500-Historie "
            "nicht getestet. Alle anderen Indizes (Deutschland, übriges Europa, Asien, Kanada, Australien) haben "
            "keine Änderungsliste, dort weiter heutige Mitglieder.")
    return members, stats, text
