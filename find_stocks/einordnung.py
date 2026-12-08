"""Analysten-Einordnung je Aktie: Wo steht die Aktie im eigenen Sektor bei Bewertung, Qualität, Wachstum,
Investitionen, Kapitalrückfluss, Gewinnüberraschung, Momentum, ruhigem Kurs und Dividende?

Nur Erklärung, **kein Kaufsignal**: In Runde 15 (docs/experimente.md) brachte keines dieser Themen in den US-Großwerten
2012–2026 eine messbare Mehrrendite, auch nicht als Gesamtscore. Die Einordnung beantwortet „was spricht für, was gegen
diese Aktie, wenn man sie wie ein Analyst ansieht“, mit dem Etikett „nicht belegt“.

Rechnung: je Kennzahl Rang (0–100) unter den Aktien desselben Markts und Sektors (mindestens 5 mit Wert, sonst im
ganzen Markt), Thema = Mittel der Ränge seiner Kennzahlen. Ab 70 „spricht dafür“, bis 30 „spricht dagegen“.
Quellen: Fundamentaldaten von Yahoo (Tabelle fundamentals, heutiger Stand), für US-Aktien zusätzlich SEC EDGAR
(Bilanzwachstum, Aktienzahl, Ausschüttungen, Gewinnüberraschung) und die eigenen Tageskurse.
Berechnet im Tageslauf für alle Werte und gespeichert in der Tabelle `einordnung`.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import sectors as sectors_mod
from . import universe

VERSION = 1
FOR, AGAINST = 70.0, 30.0
THEMES = [
    ("V", "Bewertung", "billig oder teuer im Vergleich zum Sektor"),
    ("Q", "Qualität", "Rendite auf Kapital, Margen, Verschuldung"),
    ("W", "Wachstum", "Gewinn und Umsatz gegenüber dem Vorjahresquartal"),
    ("I", "Investitionen", "wie stark die Bilanz wächst (weniger gilt in Studien als besser)"),
    ("R", "Kapitalrückfluss", "Rückkäufe und Dividenden statt neuer Aktien"),
    ("E", "Gewinnüberraschung", "letzte Quartalszahlen gegenüber dem üblichen Verlauf"),
    ("M", "Momentum", "Kursplus der letzten 12 Monate ohne den letzten Monat"),
    ("L", "Ruhiger Kurs", "Schwankung der letzten 12 Monate"),
    ("D", "Dividende", "Dividendenrendite"),
]
# key, Thema, Bezeichnung, höher ist besser, Format, nur positive Werte
METRICS = [
    ("trailing_pe", "V", "KGV", False, "x", True),
    ("forward_pe", "V", "KGV erwartet", False, "x", True),
    ("price_to_book", "V", "KBV", False, "x", True),
    ("ev_to_ebitda", "V", "EV/EBITDA", False, "x", True),
    ("roe", "Q", "Eigenkapitalrendite", True, "%", False),
    ("roa", "Q", "Gesamtkapitalrendite", True, "%", False),
    ("gross_margin", "Q", "Bruttomarge", True, "%", False),
    ("operating_margin", "Q", "operative Marge", True, "%", False),
    ("debt_to_equity", "Q", "Fremd- zu Eigenkapital", False, "x100", False),
    ("earnings_growth", "W", "Gewinnwachstum", True, "%", False),
    ("revenue_growth", "W", "Umsatzwachstum", True, "%", False),
    ("asset_growth", "I", "Bilanzwachstum 12 Monate", False, "%", False),
    ("issuance", "R", "Veränderung Aktienzahl 12 Monate", False, "%", False),
    ("payout_yield", "R", "Dividenden + Rückkäufe je Börsenwert", True, "%u", False),
    ("sue", "E", "Gewinnüberraschung (SUE)", True, "z", False),
    ("mom", "M", "Kursplus 12-1", True, "%", False),
    ("vol", "L", "Schwankung p. a.", False, "%u", False),
    ("dividend_yield", "D", "Dividendenrendite", True, "%u", False),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS einordnung (ticker TEXT PRIMARY KEY, date TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS einordnung_sec (ticker TEXT PRIMARY KEY, known TEXT, asset_growth REAL, issuance REAL,
    payout REAL, sue REAL);
CREATE TABLE IF NOT EXISTS einordnung_meta (key TEXT PRIMARY KEY, value TEXT);
"""


def _schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


# ---------------------------------------------------------------- SEC-Teil (nur US)

def sec_values(conn: sqlite3.Connection, tickers: list[str], today: date | None = None, log=print) -> pd.DataFrame:
    """Letzter bekannter Stand je US-Aktie aus SEC EDGAR (wie Runde 15). Leere Tabelle ohne SEC-Daten."""
    from . import edgar, runde15
    facts = edgar.load_facts(conn)
    facts = facts[facts["ticker"].isin(tickers)]
    if facts.empty or not ({"shares", "shares_bs"} & set(facts["item"].unique())):
        return pd.DataFrame(columns=["ticker", "known", "asset_growth", "issuance", "payout", "sue"])
    today = pd.Timestamp(today or date.today())
    rows = []
    for tk, g in facts.groupby("ticker"):
        try:
            ev = runde15.firm_events(g)
        except Exception:  # noqa: BLE001  einzelne kaputte Firma überspringen
            continue
        if ev.empty:
            continue
        last = ev.sort_values("known").iloc[-1]
        end = pd.Timestamp(last["end"]) if pd.notna(last["end"]) else None
        if end is None or (today - end).days > runde15.MAX_AGE:
            continue
        rows.append({"ticker": tk, "known": str(pd.Timestamp(last["known"]).date()),
                     "asset_growth": last["asset_growth"], "issuance": last["issuance"], "payout": last["payout"],
                     "sue": last["sue"]})
    return pd.DataFrame(rows)


def refresh_sec(conn: sqlite3.Connection, log=print) -> int:
    """SEC-Teil neu rechnen, wenn seit dem letzten Mal neue SEC-Zahlen da sind (dauert gut eine Minute)."""
    _schema(conn)
    try:
        newest = conn.execute("SELECT MAX(filed) FROM sec_facts").fetchone()[0]
    except sqlite3.Error:
        return 0
    have = conn.execute("SELECT value FROM einordnung_meta WHERE key='sec_stand'").fetchone()
    if not newest or (have and have[0] == newest):
        return 0
    from . import markets
    keys = [k for k in ("us", "us_mid", "us_small") if k in markets.all_keys()]
    us = [r["ticker"] for r in universe.load(conn, keys, screener=True)]
    df = sec_values(conn, us, log=log)
    conn.execute("DELETE FROM einordnung_sec")
    if len(df):
        conn.executemany("INSERT INTO einordnung_sec VALUES (?,?,?,?,?,?)",
                         [tuple(None if (isinstance(v, float) and not np.isfinite(v)) else v for v in r)
                          for r in df[["ticker", "known", "asset_growth", "issuance", "payout", "sue"]].itertuples(
                              index=False)])
    conn.execute("INSERT OR REPLACE INTO einordnung_meta VALUES ('sec_stand', ?)", (newest,))
    conn.commit()
    return len(df)


# ---------------------------------------------------------------- Kurs-Teil

def price_values(conn: sqlite3.Connection, tickers: list[str], today: date | None = None) -> pd.DataFrame:
    """Momentum 12-1 und Schwankung p. a. aus den gespeicherten Tageskursen (letzte ~13 Monate)."""
    today = today or date.today()
    since = (today - timedelta(days=420)).isoformat()
    out = []
    for i in range(0, len(tickers), 500):
        part = tickers[i:i + 500]
        q = f"SELECT ticker, date, close FROM prices WHERE date>=? AND ticker IN ({','.join('?' * len(part))})"
        df = pd.read_sql(q, conn, params=[since, *part])
        if df.empty:
            continue
        px = df.pivot(index="date", columns="ticker", values="close").sort_index()
        px.index = pd.to_datetime(px.index)
        for tk in px.columns:
            s = px[tk].dropna()
            if len(s) < 200 or s.index[-1] < pd.Timestamp(today) - pd.Timedelta(days=10):
                continue
            n = min(len(s), 253)
            mom = s.iloc[-22] / s.iloc[-n] - 1 if s.iloc[-n] > 0 else np.nan
            r = np.log(s.iloc[-n:]).diff().dropna()
            out.append({"ticker": tk, "mom": float(mom), "vol": float(r.std() * np.sqrt(252))})
    return pd.DataFrame(out, columns=["ticker", "mom", "vol"])


# ---------------------------------------------------------------- Zusammensetzen

def table(conn: sqlite3.Connection, today: date | None = None) -> pd.DataFrame:
    """Rohwerte aller Kennzahlen je Aktie mit Markt und Sektor."""
    _schema(conn)
    secs = universe.load(conn, screener=True)
    funda = sectors_mod.load(conn)
    base = pd.DataFrame([{"ticker": s["ticker"], "name": s.get("name") or "", "market": s["market"],
                          "sector": sectors_mod.normalize((funda.get(s["ticker"]) or {}).get("sector") or s.get("sector"))}
                         for s in secs])
    if base.empty:
        return base
    f = pd.DataFrame.from_dict(funda, orient="index")
    cols = [m[0] for m in METRICS if m[0] in f.columns]
    base = base.merge(f[cols + (["market_cap"] if "market_cap" in f.columns else [])], left_on="ticker",
                      right_index=True, how="left")
    sec = pd.read_sql("SELECT * FROM einordnung_sec", conn)
    if len(sec):
        base = base.merge(sec[["ticker", "asset_growth", "issuance", "payout", "sue"]], on="ticker", how="left")
        mc = pd.to_numeric(base.get("market_cap"), errors="coerce")
        base["payout_yield"] = pd.to_numeric(base["payout"], errors="coerce") / mc.where(mc > 0)
    pv = price_values(conn, base["ticker"].tolist(), today)
    base = base.merge(pv, on="ticker", how="left")
    for m in METRICS:
        if m[0] not in base.columns:
            base[m[0]] = np.nan
        base[m[0]] = pd.to_numeric(base[m[0]], errors="coerce")
    return base


def _ranks(df: pd.DataFrame) -> pd.DataFrame:
    """Rang 0–100 je Kennzahl im Markt+Sektor (≥ 5 Werte), sonst im Markt."""
    out = pd.DataFrame(index=df.index)
    grp = df["market"] + "|" + df["sector"].fillna("")
    for key, _t, _l, higher, _f, positive in METRICS:
        x = df[key].where(df[key] > 0) if positive else df[key]
        x = x if higher else -x
        n_g = x.groupby(grp).transform("count")
        r_g = x.groupby(grp).rank(pct=True)
        r_m = x.groupby(df["market"]).rank(pct=True)
        use_g = (n_g >= 5) & (df["sector"].fillna("") != "")
        out[key] = (r_g.where(use_g, r_m) * 100).round(0)
    return out


def _median(df: pd.DataFrame, key: str, positive: bool) -> pd.Series:
    grp = df["market"] + "|" + df["sector"].fillna("")
    x = df[key].where(df[key] > 0) if positive else df[key]
    n_g = x.groupby(grp).transform("count")
    med_g = x.groupby(grp).transform("median")
    med_m = x.groupby(df["market"]).transform("median")
    return med_g.where((n_g >= 5) & (df["sector"].fillna("") != ""), med_m)


def fmt(v, kind: str) -> str:
    if v is None or not np.isfinite(v):
        return "–"
    if kind == "%u":
        s = f"{v * 100:.1f} %"
    elif kind == "%":
        s = f"{v * 100:+.1f} %" if abs(v) < 10 else f"{v * 100:+.0f} %"
    elif kind == "x":
        s = f"{v:.1f}"
    elif kind == "x100":
        s = f"{v / 100:.2f}"
    else:
        s = f"{v:+.1f}"
    return s.replace(".", ",")


def build(conn: sqlite3.Connection, today: date | None = None) -> dict[str, dict]:
    df = table(conn, today).reset_index(drop=True)
    if df.empty:
        return {}
    rk = _ranks(df)
    meds = {m[0]: _median(df, m[0], m[5]) for m in METRICS}
    out = {}
    for i, row in df.iterrows():
        themes = []
        for code, name, what in THEMES:
            parts = []
            for key, t, label, higher, kind, positive in METRICS:
                if t != code or not np.isfinite(rk.at[i, key]):
                    continue
                parts.append({"key": key, "label": label, "rang": int(rk.at[i, key]), "wert": fmt(row[key], kind),
                              "sektor": fmt(meds[key].iat[i], kind), "hoeher_besser": higher})
            # Verlust: KGV fehlt, das ist bei der Bewertung ein Minuspunkt, kein fehlender Wert
            if code == "V" and np.isfinite(row["trailing_pe"]) and row["trailing_pe"] <= 0:
                parts.append({"key": "trailing_pe", "label": "KGV", "rang": 0, "wert": "Verlust", "sektor":
                              fmt(meds["trailing_pe"].iat[i], "x"), "hoeher_besser": False})
            if not parts:
                continue
            score = float(np.mean([p["rang"] for p in parts]))
            verdict = "dafür" if score >= FOR else ("dagegen" if score <= AGAINST else "neutral")
            themes.append({"code": code, "name": name, "was": what, "rang": round(score), "urteil": verdict,
                           "kennzahlen": parts})
        if not themes:
            continue
        core = [t for t in themes if t["code"] != "D"]
        out[row["ticker"]] = {
            "ticker": row["ticker"], "markt": row["market"], "sektor": row["sector"] or "",
            "vergleich": "Sektor" if row["sector"] else "Markt",
            "dafuer": [t["name"] for t in core if t["urteil"] == "dafür"],
            "dagegen": [t["name"] for t in core if t["urteil"] == "dagegen"],
            "themen": themes,
        }
    return out


def tageslauf(conn: sqlite3.Connection, log=print) -> int:
    """Für den Tageslauf: SEC-Teil bei neuen Zahlen auffrischen, dann alle Werte neu einordnen und speichern."""
    _schema(conn)
    try:
        n = refresh_sec(conn, log)
        if n:
            log(f"Einordnung: SEC-Kennzahlen für {n} US-Aktien neu")
    except Exception as exc:  # noqa: BLE001  ohne SEC weiter mit Yahoo und Kursen
        log(f"Einordnung: SEC-Teil übersprungen ({exc})")
    res = build(conn)
    d = date.today().isoformat()
    conn.execute("DELETE FROM einordnung")
    conn.executemany("INSERT INTO einordnung VALUES (?,?,?)",
                     [(tk, d, json.dumps(v, ensure_ascii=False)) for tk, v in res.items()])
    conn.commit()
    return len(res)


EVIDENCE = ("Nicht belegt, kein Kaufsignal: In Runde 15 brachte keines dieser Themen in US-Großwerten 2012–2026 "
            "messbar Mehrrendite, auch nicht zusammen als Score. Die Einordnung erklärt nur, wo die Aktie im "
            "Vergleich steht.")


def payload(conn: sqlite3.Connection, ticker: str) -> dict:
    _schema(conn)
    r = conn.execute("SELECT date, data FROM einordnung WHERE ticker=?", (ticker,)).fetchone()
    if not r:
        return {"ticker": ticker, "leer": True, "hinweis": EVIDENCE}
    return {**json.loads(r[1]), "date": r[0], "hinweis": EVIDENCE, "version": VERSION}


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.einordnung")
    ap.add_argument("--db")
    ap.add_argument("ticker", nargs="*")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    if not a.ticker:
        print(tageslauf(conn), "Aktien eingeordnet")
    for tk in a.ticker:
        print(json.dumps(payload(conn, tk), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
