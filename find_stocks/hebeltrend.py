"""Hebel-Trend-Mix (Runde 32c) als reine Beobachtung im Live-Betrieb (Vorab-Karte: docs/experimente.md, „Runde 32f“).

Regel: Am Monatsende zählt, über wie vielen der vier Linien (6, 8, 10, 12 Monate, Mittel der Monatsschlüsse davor) der
Welt-ETF schließt. Dieser Anteil f geht im Folgemonat in einen nachgebildeten 2x-Welt-ETF, der Rest in Staatsanleihen (IEF).
Papierdepot, keine Order: der 2x-ETF wird aus den Tagesrenditen des Welt-ETFs nachgebaut (2·r − Zins − 0,3 % − 0,6 % TER),
IEF ist in US-Dollar. Vor Steuern; Kosten 0,1 % je umgeschichtetem Anteil.

1. Jede Monatswahl ab `START` steht eingefroren in `ht_monate`.
2. `auswertung` vergleicht den Mix mit dem Welt-ETF und mit dem 2x-ETF ohne Filter.

Nichts davon ändert Kern-Plan, Sparpläne oder Signale der App.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import date, datetime

import numpy as np
import pandas as pd

from . import data, sql

VERSION = "R32f"
START = "2027-01"
CHECK = "2028-01-10"        # Zwischenstand nach 12 Monaten
CHECK_2 = "2031-01-10"      # Entscheid nach 48 Monaten (ein Trendregel-Zyklus braucht Jahre)
LINIEN = (6, 8, 10, 12)
FIN_SPREAD = 0.003
TER_2X = 0.006
TER_ANL = 0.001
COST = 0.001
ANLEIHE = "IEF"
ZINS = "^IRX"
REGEL = ("Am Monatsende zählen, über wie vielen der vier Linien (6, 8, 10, 12 Monate) der Welt-ETF schließt. Dieser Anteil "
         "geht im Folgemonat in einen 2x-Welt-ETF (nachgebildet), der Rest in Staatsanleihen")

SCHEMA = """
CREATE TABLE IF NOT EXISTS ht_monate (monat TEXT PRIMARY KEY, anteil REAL NOT NULL, signal TEXT, logged TEXT);
CREATE TABLE IF NOT EXISTS ht_state (key TEXT PRIMARY KEY, value TEXT);
"""


def tickers() -> list[str]:
    return [ANLEIHE, ZINS]


def _schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def _state_get(conn: sqlite3.Connection, key: str):
    _schema(conn)
    r = conn.execute("SELECT value FROM ht_state WHERE key=?", (key,)).fetchone()
    return json.loads(r[0]) if r else None


def _state_set(conn: sqlite3.Connection, key: str, value) -> None:
    _schema(conn)
    sql.upsert(conn, "ht_state", (key, json.dumps(value, default=str)))
    conn.commit()


def _num(x, d: int = 2):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, d) if math.isfinite(x) else None


# ------------------------------------------------------------------ Reihen

def _abgeschlossen(s: pd.Series, last: pd.Timestamp) -> pd.Series:
    return s[s.index < pd.Timestamp(last).to_period("M").start_time].dropna()


def monatsreihen(welt: pd.Series, anleihe: pd.Series, zins: pd.Series) -> pd.DataFrame:
    """Abgeschlossene Monate (Index Monatsende): Spalten kurs (Monatsschluss Welt), w (Rendite Welt), x2 (nachgebauter
    2x-Welt-ETF), b (Anleihe). Ein Monat gilt als abgeschlossen, wenn es Kurse aus einem späteren Monat gibt."""
    last = max(welt.index.max(), anleihe.index.max())
    wl = _abgeschlossen(welt, last)
    d = wl.pct_change().dropna()
    rf = zins.reindex(d.index, method="ffill").bfill() if len(zins) else pd.Series(0.0, index=d.index)
    rf = rf.fillna(0.0) / 100 / 252
    x2 = 2 * d - (rf + FIN_SPREAD / 252) - TER_2X / 252
    x2m = (1 + x2).groupby(x2.index.to_period("M")).prod() - 1
    x2m.index = x2m.index.to_timestamp("M")
    wm = wl.resample("ME").last()
    bm = _abgeschlossen(anleihe, last).resample("ME").last().pct_change() - TER_ANL / 12
    out = pd.DataFrame({"kurs": wm, "w": wm.pct_change(), "x2": x2m, "b": bm}).dropna()
    return out


def anteil_fuer(kurs: pd.Series, monatsende: pd.Timestamp) -> tuple[float, dict] | None:
    """Anteil im 2x-ETF für den Monat nach `monatsende` aus den Monatsschlüssen bis dahin."""
    k = kurs[kurs.index <= monatsende]
    if len(k) < max(LINIEN) + 1 or k.index[-1] != monatsende:
        return None
    px = k.to_numpy()
    i = len(px) - 1
    ueber = {str(s): bool(px[i] > px[i - s:i].mean()) for s in LINIEN}
    return float(np.mean(list(ueber.values()))), ueber


# ------------------------------------------------------------------ Lauf

def _laden(conn: sqlite3.Connection) -> tuple[pd.Series, pd.Series, pd.Series]:
    from . import vergleich
    def close(t):
        df = data.load_prices(conn, t)
        return df["Close"].astype(float) if not df.empty else pd.Series(dtype=float)
    return close(vergleich.settings()["etf"]), close(ANLEIHE), close(ZINS)


def update(conn: sqlite3.Connection, log=print, now: datetime | None = None, reihen: pd.DataFrame | None = None) -> dict:
    """Schreibt jede neue Monatswahl ab START eingefroren ins Protokoll."""
    _schema(conn)
    if reihen is None:
        welt, anl, zins = _laden(conn)
        if not len(welt) or not len(anl):
            info = {"fehlt": [n for n, s in (("Welt-ETF", welt), (ANLEIHE, anl)) if not len(s)]}
            _state_set(conn, "letzter_lauf", info)
            return info
        reihen = monatsreihen(welt, anl, zins)
    stamp = (now or datetime.now()).isoformat(timespec="seconds")
    neu = 0
    for me in reihen.index:
        held = (me + pd.offsets.MonthEnd(1)).strftime("%Y-%m")
        if held < START:
            continue
        w = anteil_fuer(reihen["kurs"], me)
        if w is None:
            continue
        cur = sql.insert_ignore(conn, "ht_monate", (held, w[0], json.dumps(w[1]), stamp))
        neu += cur.rowcount
    conn.commit()
    aktuell = anteil_fuer(reihen["kurs"], reihen.index[-1]) if len(reihen) else None
    info = {"lauf": stamp, "neue_monate": neu,
            "aktuell": {"monat": (reihen.index[-1] + pd.offsets.MonthEnd(1)).strftime("%Y-%m"), "anteil": aktuell[0],
                        "linien": aktuell[1]} if aktuell else None}
    _state_set(conn, "letzter_lauf", info)
    log(f"Hebel-Trend-Mix: {neu} neue Monate, aktuell {info['aktuell'] and info['aktuell']['anteil']}")
    return info


# ------------------------------------------------------------------ Auswertung

def _rows(conn: sqlite3.Connection) -> list[dict]:
    _schema(conn)
    return [{"monat": m, "anteil": a, "signal": json.loads(s or "{}")}
            for m, a, s in conn.execute("SELECT monat, anteil, signal FROM ht_monate ORDER BY monat")]


def vergleich_monate(rows: list[dict], r: pd.DataFrame) -> list[dict]:
    by = {d.strftime("%Y-%m"): d for d in r.index}
    out, prev = [], None
    for row in rows:
        d = by.get(row["monat"])
        if d is None:
            continue
        f = float(row["anteil"])
        mix = f * float(r.at[d, "x2"]) + (1 - f) * float(r.at[d, "b"])
        if prev is not None:
            mix -= COST * abs(f - prev)
        out.append({"monat": row["monat"], "anteil": f, "mix": mix, "welt": float(r.at[d, "w"]), "x2": float(r.at[d, "x2"])})
        prev = f
    return out


def _dd(rets: list[float]) -> float | None:
    if not rets:
        return None
    v, peak, dd = 1.0, 1.0, 0.0
    for x in rets:
        v *= 1 + x
        peak = max(peak, v)
        dd = min(dd, v / peak - 1)
    return dd * 100


def urteil(n: int, mix: float | None, welt: float | None, dd_mix: float | None, dd_welt: float | None, today: date) -> dict:
    if n == 0 or mix is None:
        return {"stufe": "zu früh", "text": f"Startet mit der Wahl Ende Dezember 2026. Erste Auswertung am {_de(CHECK)}."}
    lage = (f"Mix {'vor' if mix > welt else 'hinter'} dem Welt-ETF, Rückgang bisher {_num(dd_mix, 0)} % "
            f"gegen {_num(dd_welt, 0)} %")
    if today < date.fromisoformat(CHECK):
        return {"stufe": "zu früh", "text": f"Zwischenstand nach {n} Monaten: {lage}. Das sagt noch nichts, erste "
                                            f"Auswertung am {_de(CHECK)}."}
    if today < date.fromisoformat(CHECK_2):
        return {"stufe": "Zwischenstand", "text": f"Nach {n} Monaten: {lage}. Entschieden wird am {_de(CHECK_2)}."}
    ok = mix > welt and dd_mix is not None and dd_welt is not None and dd_mix >= dd_welt - 15
    if ok:
        return {"stufe": "hält", "text": f"Nach {n} Monaten: {lage}. Kriterium erfüllt, Entscheid bei Noah."}
    return {"stufe": "hält nicht", "text": f"Nach {n} Monaten: {lage}. Hebel-Trend damit erledigt, Kern bleibt 100 % Welt."}


def _de(iso: str | None) -> str:
    if not iso:
        return "–"
    p = str(iso)[:10].split("-")
    return ".".join(reversed(p)) if len(p) == 3 else str(iso)


def auswertung(conn: sqlite3.Connection, today: date | None = None, reihen: pd.DataFrame | None = None) -> dict:
    today = today or date.today()
    lauf = _state_get(conn, "letzter_lauf") or {}
    rep = {"version": VERSION, "start": START, "pruefung": CHECK, "pruefung_2": CHECK_2, "regel": REGEL,
           "aktuell": lauf.get("aktuell"), "fehlt": lauf.get("fehlt")}
    rows = _rows(conn)
    if reihen is None and not rep["fehlt"]:
        welt, anl, zins = _laden(conn)
        reihen = monatsreihen(welt, anl, zins) if len(welt) and len(anl) else pd.DataFrame()
    mon = vergleich_monate(rows, reihen) if reihen is not None and len(reihen) else []
    kum = {}
    for key in ("mix", "welt", "x2"):
        v = 1.0
        for x in mon:
            v *= 1 + x[key]
        kum[key] = (v - 1) * 100 if mon else None
    dd_mix, dd_welt = _dd([x["mix"] for x in mon]), _dd([x["welt"] for x in mon])
    rep.update({
        "monate": [{**x, **{k: _num(x[k] * 100) for k in ("mix", "welt", "x2")}} for x in mon],
        "protokoll": rows[-24:], "n_monate": len(mon),
        "seit_start": {**{k: _num(v) for k, v in kum.items()}, "rueckgang_mix": _num(dd_mix, 1), "rueckgang_welt": _num(dd_welt, 1)},
        "urteil": urteil(len(mon), kum["mix"], kum["welt"], dd_mix, dd_welt, today),
    })
    return rep


def tageslauf(conn: sqlite3.Connection, log=print) -> dict:
    update(conn, log=log)
    rep = auswertung(conn)
    _state_set(conn, "auswertung", rep)
    return rep


def gespeichert(conn: sqlite3.Connection) -> dict | None:
    return _state_get(conn, "auswertung")
