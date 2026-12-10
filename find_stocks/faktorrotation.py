"""Faktor-Rotation (R1 aus Runde 25) als reine Beobachtung im Live-Betrieb (Vorab-Karte: docs/experimente.md,
„Runde 25b“).

Regel: Am Ende jedes Monats wird der Faktor-ETF mit der höchsten Rendite der letzten 12 Monate gewählt
(Small-Cap-Value, Value, Momentum, Qualität) und im Folgemonat als 20-%-Beimischung zum Welt-ETF gehalten.
In Runde 25 bestand das formal, war aber nicht robust (Vorsprung hängt am letzten Monat). Deshalb nur beobachten:

1. Jede Monatswahl ab `START` steht eingefroren in `fr_monate` (Monat, gewählter Faktor, 12-Monats-Werte).
2. `auswertung` vergleicht die Rendite des Rotationsteils (nach 0,10 % Spread je Seite bei Wechseln) mit dem
   Welt-ETF und mit einer festen, gleich gewichteten Mischung der vier Faktoren.

Nichts davon ändert Kern-Plan, Sparpläne oder Signale der App.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import date, datetime

import pandas as pd

from . import data

VERSION = "R1-25b"
START = "2027-01"              # erster gehaltener Monat (Wahl am Monatsende Dezember 2026)
CHECK = "2028-01-10"           # erste Auswertung nach 12 Monaten (Zwischenstand)
CHECK_2 = "2029-01-10"         # zweite Auswertung nach 24 Monaten (entscheidet)
LOOKBACK = 12
SPREAD = 0.001
FAKTOREN = {
    "scv": ("Small-Cap-Value", ["ZPRV.DE", "ZPRX.DE"], "SPDR MSCI USA + Europe Small Cap Value Weighted, je zur Hälfte"),
    "value": ("Value", ["IS3S.DE"], "iShares Edge MSCI World Value Factor (IE00BP3QZB59)"),
    "mom": ("Momentum", ["IS3R.DE"], "iShares Edge MSCI World Momentum Factor (IE00BP3QZ825)"),
    "quality": ("Qualität", ["IS3Q.DE"], "iShares Edge MSCI World Quality Factor (IE00BP3QZ601)"),
}
REGEL = ("Am Monatsende den Faktor-ETF mit der höchsten 12-Monats-Rendite wählen (Small-Cap-Value, Value, Momentum, "
         "Qualität) und im Folgemonat als 20-%-Beimischung zum Welt-ETF halten. Wechsel nur, wenn ein anderer Faktor "
         "vorne liegt")

SCHEMA = """
CREATE TABLE IF NOT EXISTS fr_monate (monat TEXT PRIMARY KEY, wahl TEXT NOT NULL, signal TEXT, logged TEXT);
CREATE TABLE IF NOT EXISTS fr_state (key TEXT PRIMARY KEY, value TEXT);
"""


def tickers() -> list[str]:
    return [t for _, tks, _ in FAKTOREN.values() for t in tks]


def _schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def _state_get(conn: sqlite3.Connection, key: str):
    _schema(conn)
    r = conn.execute("SELECT value FROM fr_state WHERE key=?", (key,)).fetchone()
    return json.loads(r[0]) if r else None


def _state_set(conn: sqlite3.Connection, key: str, value) -> None:
    _schema(conn)
    conn.execute("INSERT OR REPLACE INTO fr_state VALUES (?,?)", (key, json.dumps(value, default=str)))
    conn.commit()


def _num(x, d: int = 2):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, d) if math.isfinite(x) else None


# ------------------------------------------------------------------ Monatsrenditen

def monatsrenditen(closes: dict[str, pd.Series], welt: pd.Series) -> pd.DataFrame:
    """Renditen abgeschlossener Monate (Index = Monatsende): Spalte w und je Faktor. Ein Monat gilt als
    abgeschlossen, wenn es Kurse aus einem späteren Monat gibt. Mehrere ETFs je Faktor: gleich gewichtet."""
    last = max(s.index.max() for s in [welt, *closes.values()] if len(s))
    cut = pd.Timestamp(last).to_period("M").start_time

    def m(s: pd.Series) -> pd.Series:
        s = s[s.index < cut].dropna()
        return s.resample("ME").last().pct_change().iloc[1:]

    out = {"w": m(welt)}
    for k, (_, tks, _) in FAKTOREN.items():
        parts = [m(closes[t]) for t in tks if t in closes and len(closes[t])]
        if len(parts) == len(tks):
            out[k] = pd.concat(parts, axis=1).dropna().mean(axis=1)
    return pd.DataFrame(out).dropna()


def wahl_fuer(r: pd.DataFrame, monatsende: pd.Timestamp) -> tuple[str, dict] | None:
    """Faktor für den Monat nach `monatsende`, aus den 12 Monaten bis einschließlich `monatsende`."""
    fak = [c for c in r.columns if c != "w"]
    win = r[r.index <= monatsende].tail(LOOKBACK)
    if len(win) < LOOKBACK or win.index[-1] != monatsende or len(fak) < len(FAKTOREN):
        return None
    mom = (1 + win).prod() - 1
    return str(mom[fak].idxmax()), {k: _num(v * 100) for k, v in mom.items()}


# ------------------------------------------------------------------ Lauf

def _laden(conn: sqlite3.Connection) -> tuple[dict[str, pd.Series], pd.Series]:
    from . import vergleich
    closes = {}
    for t in tickers():
        df = data.load_prices(conn, t)
        if not df.empty:
            closes[t] = df["Close"].astype(float)
    wdf = data.load_prices(conn, vergleich.settings()["etf"])
    return closes, (wdf["Close"].astype(float) if not wdf.empty else pd.Series(dtype=float))


def update(conn: sqlite3.Connection, log=print, now: datetime | None = None,
           closes: dict[str, pd.Series] | None = None, welt: pd.Series | None = None) -> dict:
    """Schreibt jede neue Monatswahl ab START eingefroren ins Protokoll und merkt sich die aktuelle Wahl."""
    _schema(conn)
    if closes is None or welt is None:
        closes, welt = _laden(conn)
    fehlt = [t for t in tickers() if t not in closes] + ([] if len(welt) else ["Welt-ETF"])
    if fehlt:
        info = {"fehlt": fehlt}
        _state_set(conn, "letzter_lauf", info)
        return info
    r = monatsrenditen(closes, welt)
    stamp = (now or datetime.now()).isoformat(timespec="seconds")
    neu = 0
    for me in r.index:
        held = (me + pd.offsets.MonthEnd(1)).strftime("%Y-%m")
        if held < START:
            continue
        w = wahl_fuer(r, me)
        if w is None:
            continue
        cur = conn.execute("INSERT OR IGNORE INTO fr_monate VALUES (?,?,?,?)",
                           (held, w[0], json.dumps(w[1]), stamp))
        neu += cur.rowcount
    conn.commit()
    aktuell = wahl_fuer(r, r.index[-1]) if len(r) else None
    info = {"lauf": stamp, "letzter_monat": r.index[-1].strftime("%Y-%m") if len(r) else None, "neue_monate": neu,
            "aktuell": {"monat": (r.index[-1] + pd.offsets.MonthEnd(1)).strftime("%Y-%m"), "wahl": aktuell[0],
                        "zwoelf_monate": aktuell[1]} if aktuell else None}
    _state_set(conn, "letzter_lauf", info)
    log(f"Faktor-Rotation: {neu} neue Monate, aktuell {info['aktuell'] and info['aktuell']['wahl']}")
    return info


# ------------------------------------------------------------------ Auswertung

def _rows(conn: sqlite3.Connection) -> list[dict]:
    _schema(conn)
    return [{"monat": m, "wahl": w, "signal": json.loads(s or "{}")}
            for m, w, s in conn.execute("SELECT monat, wahl, signal FROM fr_monate ORDER BY monat")]


def vergleich_monate(rows: list[dict], r: pd.DataFrame) -> list[dict]:
    """Je gehaltenem, abgeschlossenem Monat: Rotation (nach Spread bei Wechsel), Welt, feste Mischung."""
    fak = [c for c in r.columns if c != "w"]
    by = {d.strftime("%Y-%m"): d for d in r.index}
    out, prev = [], None
    for row in rows:
        d = by.get(row["monat"])
        if d is None or row["wahl"] not in r.columns:
            continue
        rot = float(r.at[d, row["wahl"]])
        if prev is not None and prev != row["wahl"]:
            rot -= 2 * SPREAD
        out.append({"monat": row["monat"], "wahl": row["wahl"], "rotation": rot, "welt": float(r.at[d, "w"]),
                    "fest": float(r.loc[d, fak].mean())})
        prev = row["wahl"]
    return out


def urteil(n: int, rot: float | None, welt: float | None, fest: float | None, today: date) -> dict:
    if n == 0 or rot is None:
        return {"stufe": "zu früh", "text": f"Startet mit der Wahl Ende Dezember 2026. Erste Auswertung am {_de(CHECK)}."}
    vorn_w, vorn_f = rot > welt, rot > fest
    lage = (f"Rotationsteil {'vor' if vorn_w else 'hinter'} dem Welt-ETF und {'vor' if vorn_f else 'hinter'} der "
            f"festen Faktor-Mischung")
    if today < date.fromisoformat(CHECK):
        return {"stufe": "zu früh", "text": f"Zwischenstand nach {n} Monaten: {lage}. Das sagt noch nichts, erste "
                                            f"Auswertung am {_de(CHECK)}."}
    if today < date.fromisoformat(CHECK_2):
        return {"stufe": "Zwischenstand", "text": f"Nach {n} Monaten: {lage}. Entschieden wird am {_de(CHECK_2)}."}
    if vorn_w and vorn_f:
        return {"stufe": "hält", "text": f"Nach {n} Monaten: {lage}. Kriterium erfüllt, Entscheid bei Noah."}
    return {"stufe": "hält nicht", "text": f"Nach {n} Monaten: {lage}. Faktor-Timing damit erledigt, Kern bleibt "
                                          "100 % Welt."}


def _de(iso: str | None) -> str:
    if not iso:
        return "–"
    p = str(iso)[:10].split("-")
    return ".".join(reversed(p)) if len(p) == 3 else str(iso)


def auswertung(conn: sqlite3.Connection, today: date | None = None,
               closes: dict[str, pd.Series] | None = None, welt: pd.Series | None = None) -> dict:
    today = today or date.today()
    if closes is None or welt is None:
        closes, welt = _laden(conn)
    lauf = _state_get(conn, "letzter_lauf") or {}
    rep = {"version": VERSION, "start": START, "pruefung": CHECK, "pruefung_2": CHECK_2, "regel": REGEL,
           "faktoren": {k: {"name": n, "etf": " + ".join(t), "beschreibung": b} for k, (n, t, b) in FAKTOREN.items()},
           "aktuell": lauf.get("aktuell"), "fehlt": lauf.get("fehlt")}
    rows = _rows(conn)
    r = monatsrenditen(closes, welt) if closes and len(welt) and not rep["fehlt"] else pd.DataFrame()
    mon = vergleich_monate(rows, r) if len(r) else []
    kum = {}
    for key in ("rotation", "welt", "fest"):
        v = 1.0
        for x in mon:
            v *= 1 + x[key]
        kum[key] = (v - 1) * 100 if mon else None
    wechsel = sum(1 for a, b in zip(mon, mon[1:]) if a["wahl"] != b["wahl"])
    rep.update({
        "monate": [{**x, **{k: _num(x[k] * 100) for k in ("rotation", "welt", "fest")}} for x in mon],
        "protokoll": rows[-24:], "n_monate": len(mon), "wechsel": wechsel,
        "seit_start": {k: _num(v) for k, v in kum.items()},
        "urteil": urteil(len(mon), kum["rotation"], kum["welt"], kum["fest"], today),
    })
    return rep


def tageslauf(conn: sqlite3.Connection, log=print) -> dict:
    closes, welt = _laden(conn)
    update(conn, log=log, closes=closes, welt=welt)
    rep = auswertung(conn, closes=closes, welt=welt)
    _state_set(conn, "auswertung", rep)
    return rep


def gespeichert(conn: sqlite3.Connection) -> dict | None:
    return _state_get(conn, "auswertung")


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.faktorrotation",
                                 description="Faktor-Rotation R1 (Runde 25) als Beobachtung")
    ap.add_argument("aktion", choices=["lauf", "auswertung"], nargs="?", default="auswertung")
    ap.add_argument("--db")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    rep = tageslauf(conn) if a.aktion == "lauf" else auswertung(conn)
    print(json.dumps({k: v for k, v in rep.items() if k not in ("monate", "protokoll")}, indent=1,
                     ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
