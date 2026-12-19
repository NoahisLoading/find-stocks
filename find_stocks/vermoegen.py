"""Vermögensübersicht: Depot (aus der App), Cash, Immobilie, Sonstiges und Schulden zum Nettovermögen.

Das Depot kommt live aus `rendite.daily` (Profil plus Sparpläne). Alles andere trägst du selbst ein: ein Posten
hat eine Art und einen Verlauf von Ständen (Datum und Betrag). Der Verlauf des Nettovermögens nimmt je
Monatsende das Depot und den jeweils letzten Stand jedes Postens. Schulden zählen als Betrag, der abgezogen wird.
Nur eine Übersicht deiner Angaben, keine Bewertung und keine Beratung.
"""
from __future__ import annotations

import math
import sqlite3
from datetime import date

import pandas as pd

from . import portfolio

ARTEN = {"cash": "Cash und Tagesgeld", "immobilie": "Immobilie", "sonstiges": "Sonstiges", "schuld": "Schulden"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS vermoegen_posten (
    id INTEGER PRIMARY KEY AUTOINCREMENT, profile TEXT NOT NULL, name TEXT NOT NULL, art TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS vermoegen_staende (
    posten_id INTEGER NOT NULL, profile TEXT NOT NULL, datum TEXT NOT NULL, betrag REAL NOT NULL,
    PRIMARY KEY (posten_id, datum)
);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def _betrag(v) -> float:
    try:
        x = round(float(v), 2)
    except (TypeError, ValueError):
        raise portfolio.ProfileError("Betrag ungültig") from None
    if not math.isfinite(x) or x < 0 or x > 1e10:
        raise portfolio.ProfileError("Betrag ungültig (nicht negativ, Schulden als positive Zahl)")
    return x


def _datum(v) -> str:
    day = v or date.today().isoformat()
    try:
        d = date.fromisoformat(str(day))
    except ValueError:
        raise portfolio.ProfileError("Datum ungültig") from None
    if d > date.today():
        raise portfolio.ProfileError("Datum liegt in der Zukunft")
    return d.isoformat()


def _posten(conn: sqlite3.Connection, profile: str, pid: int) -> dict:
    row = conn.execute("SELECT * FROM vermoegen_posten WHERE id=? AND profile=?", (pid, profile)).fetchone()
    if not row:
        raise portfolio.ProfileError("Posten nicht gefunden")
    return dict(row)


def add_posten(conn: sqlite3.Connection, profile: str, name: str, art: str, betrag, datum=None) -> dict:
    ensure_schema(conn)
    portfolio.get_profile(conn, profile)
    name = (name or "").strip()[:60]
    if not name:
        raise portfolio.ProfileError("Bitte einen Namen angeben")
    if art not in ARTEN:
        raise portfolio.ProfileError("Unbekannte Art")
    b, d = _betrag(betrag), _datum(datum)
    cur = conn.execute("INSERT INTO vermoegen_posten (profile, name, art) VALUES (?,?,?)", (profile, name, art))
    conn.execute("INSERT INTO vermoegen_staende (posten_id, profile, datum, betrag) VALUES (?,?,?,?)",
                 (cur.lastrowid, profile, d, b))
    conn.commit()
    return {"id": cur.lastrowid, "name": name, "art": art, "betrag": b, "datum": d}


def set_stand(conn: sqlite3.Connection, profile: str, pid: int, betrag, datum=None) -> dict:
    ensure_schema(conn)
    p = _posten(conn, profile, int(pid))
    b, d = _betrag(betrag), _datum(datum)
    conn.execute("DELETE FROM vermoegen_staende WHERE posten_id=? AND datum=?", (p["id"], d))
    conn.execute("INSERT INTO vermoegen_staende (posten_id, profile, datum, betrag) VALUES (?,?,?,?)",
                 (p["id"], profile, d, b))
    conn.commit()
    return {"id": p["id"], "betrag": b, "datum": d}


def remove_posten(conn: sqlite3.Connection, profile: str, pid: int) -> dict:
    ensure_schema(conn)
    p = _posten(conn, profile, int(pid))
    conn.execute("DELETE FROM vermoegen_staende WHERE posten_id=?", (p["id"],))
    conn.execute("DELETE FROM vermoegen_posten WHERE id=?", (p["id"],))
    conn.commit()
    return {"ok": True}


def _depot_reihe(conn: sqlite3.Connection, profile: str, today: date) -> pd.Series:
    from . import rendite
    try:
        df = rendite.daily(conn, portfolio.get_profile(conn, profile), today)
    except Exception:   # Kursdaten fehlen: Übersicht trotzdem zeigen, nur ohne Depot-Verlauf
        return pd.Series(dtype=float)
    return df["value"].astype(float) if len(df) else pd.Series(dtype=float)


def berechne(posten: list[dict], staende: dict[int, list[tuple[str, float]]], depot: pd.Series,
             today: date) -> dict:
    """Reine Rechnung (ohne Datenbank), damit sie sich mit Beispielen prüfen lässt."""
    heute = {}
    for p in posten:
        s = sorted(staende.get(p["id"], []))
        heute[p["id"]] = s[-1][1] if s else 0.0
    arten = {a: 0.0 for a in ARTEN}
    for p in posten:
        arten[p["art"]] += heute[p["id"]]
    depot_now = float(depot.iloc[-1]) if len(depot) else 0.0
    vermoegen = depot_now + arten["cash"] + arten["immobilie"] + arten["sonstiges"]
    netto = vermoegen - arten["schuld"]
    # Verlauf je Monatsende ab dem frühesten Datum
    starts = [pd.Timestamp(d) for s in staende.values() for d, _ in s]
    if len(depot):
        starts.append(depot.index[0])
    verlauf = []
    if starts:
        ende = pd.Timestamp(today)
        for m in pd.period_range(min(starts), ende, freq="M"):
            t = min(m.end_time.normalize(), ende)
            dv = depot.loc[:t] if len(depot) else depot
            wert = float(dv.iloc[-1]) if len(dv) else 0.0
            for p in posten:
                st = [b for d, b in sorted(staende.get(p["id"], [])) if pd.Timestamp(d) <= t]
                if st:
                    wert += -st[-1] if p["art"] == "schuld" else st[-1]
            verlauf.append({"datum": t.date().isoformat(), "netto": round(wert, 2)})
    summe = vermoegen or 1.0
    teile = [("Depot", depot_now)] + [(ARTEN[a], arten[a]) for a in ("cash", "immobilie", "sonstiges")]
    return {"depot": round(depot_now, 2), "arten": {a: round(v, 2) for a, v in arten.items()},
            "vermoegen": round(vermoegen, 2), "schulden": round(arten["schuld"], 2), "netto": round(netto, 2),
            "anteile": [{"name": n, "betrag": round(v, 2), "anteil_pct": round(v / summe * 100, 1)}
                        for n, v in teile if v > 0],
            "verlauf": verlauf}


def payload(conn: sqlite3.Connection, profile: str, today: date | None = None) -> dict:
    ensure_schema(conn)
    portfolio.get_profile(conn, profile)
    today = today or date.today()
    posten = [dict(r) for r in conn.execute(
        "SELECT id, name, art FROM vermoegen_posten WHERE profile=? ORDER BY art, name", (profile,))]
    staende: dict[int, list[tuple[str, float]]] = {}
    for r in conn.execute("SELECT posten_id, datum, betrag FROM vermoegen_staende WHERE profile=?", (profile,)):
        staende.setdefault(r["posten_id"], []).append((r["datum"], float(r["betrag"])))
    out = berechne(posten, staende, _depot_reihe(conn, profile, today), today)
    out["posten"] = []
    for p in posten:
        s = sorted(staende.get(p["id"], []))
        out["posten"].append({**p, "art_label": ARTEN[p["art"]], "betrag": s[-1][1] if s else 0.0,
                              "datum": s[-1][0] if s else None})
    out["arten_liste"] = [{"art": a, "label": l} for a, l in ARTEN.items()]
    out["hinweis"] = ("Übersicht deiner eigenen Angaben und des Depots in der App. Keine Bewertung, keine Beratung. "
                      "Immobilien und Sonstiges stimmen nur so genau wie dein letzter Stand.")
    return out
