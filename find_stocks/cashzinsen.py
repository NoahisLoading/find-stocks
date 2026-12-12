"""Zinsen auf das Cash im Depot (Verrechnungskonto), je Profil einstellbar.

Viele Broker verzinsen das freie Guthaben (Trade Republic z. B. bis 50.000 €, Satz folgt dem EZB-Einlagensatz).
Die App rechnet je Kalendertag min(Cash, Obergrenze) × Zinssatz / 365 und schreibt die Summe am ersten Tag des
Folgemonats gut, wie die Broker es tun. Zinsen sind Kapitalerträge: Sie laufen durch dieselbe Steuerrechnung wie
Dividenden (allgemeiner Topf, Freibetrag, Soli, Kirchensteuer) und werden als Buchung `zinsen` in `trades` abgelegt.

Grenze: Die App kennt nur den Cash-Stand beim Tageslauf. Läuft er einige Tage nicht, zählt für die Lücke der Stand
beim nächsten Lauf. Einstellungen und der laufende Monat liegen je Kunde in kundenstand (nicht in app_state).
Standard: aus. Wer Zinsbuchungen aus der Broker-Abrechnung einliest, lässt es aus (sonst doppelt).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta

from . import kundenstand, portfolio, tax

MAX_RATE = 10.0


def _key(profile: str) -> str:
    return f"cash_zinsen:{profile}"


def _acc_key(profile: str) -> str:
    return f"cash_zinsen_lauf:{profile}"


def get(conn: sqlite3.Connection, profile: str) -> dict:
    raw = kundenstand.get(conn, _key(profile))
    s = json.loads(raw) if raw else {}
    out = {"on": bool(s.get("on")), "rate_pa": float(s.get("rate_pa") or 0.0), "cap": s.get("cap")}
    acc = kundenstand.get(conn, _acc_key(profile))
    a = json.loads(acc) if acc else None
    out["accrued"] = round(a["amount"], 2) if a and out["on"] else 0.0
    out["accrued_since"] = a["month"] + "-01" if a and out["on"] else None
    return out


def configure(conn: sqlite3.Connection, profile: str, on: bool, rate_pa: float | None = None,
        cap: float | None = None, today: date | None = None) -> dict:
    """Zinsen ein/aus, Satz in % p. a., Obergrenze in € (None = ohne). Beginnt ab heute neu zu zählen."""
    portfolio.get_profile(conn, profile)
    today = today or date.today()
    old = get(conn, profile)
    rate = old["rate_pa"] if rate_pa is None else float(rate_pa)
    if not 0 <= rate <= MAX_RATE:
        raise ValueError(f"Zinssatz: 0 bis {MAX_RATE:g} % im Jahr")
    if cap is not None:
        cap = float(cap)
        if cap < 0:
            raise ValueError("Obergrenze darf nicht negativ sein")
        cap = cap or None
    if old["on"] and on:
        accrue(conn, profile, today)          # bis heute mit dem alten Satz zählen
    kundenstand.put(conn, _key(profile), json.dumps({"on": bool(on), "rate_pa": rate, "cap": cap}))
    if on and not old["on"]:
        kundenstand.put(conn, _acc_key(profile), json.dumps({"day": today.isoformat(), "month": today.isoformat()[:7],
                                                             "amount": 0.0}))
    if not on:
        kundenstand.delete(conn, _acc_key(profile))   # Aufgelaufenes verfällt beim Ausschalten
    return get(conn, profile)


def daily(cash: float, rate_pa: float, cap: float | None) -> float:
    base = max(0.0, cash if cap is None else min(cash, cap))
    return base * rate_pa / 100 / 365


def accrue(conn: sqlite3.Connection, profile: str, today: date | None = None) -> list[dict]:
    """Tageslauf: Zinstage seit dem letzten Lauf zählen, abgeschlossene Monate gutschreiben. Gibt Buchungen zurück."""
    s = get(conn, profile)
    if not s["on"]:
        return []
    today = today or date.today()
    raw = kundenstand.get(conn, _acc_key(profile))
    a = json.loads(raw) if raw else {"day": today.isoformat(), "month": today.isoformat()[:7], "amount": 0.0}
    prof = portfolio.get_profile(conn, profile)
    cash = float(prof["cash"] or 0.0)
    booked = []
    d = date.fromisoformat(a["day"])
    while d < today:
        d += timedelta(days=1)
        if d.isoformat()[:7] != a["month"]:
            if a["amount"] >= 0.005:
                booked.append(_book(conn, prof, a["month"], a["amount"], d))
                cash = float(portfolio.get_profile(conn, profile)["cash"] or 0.0)
            a = {"month": d.isoformat()[:7], "amount": 0.0}
        a["amount"] += daily(cash, s["rate_pa"], s["cap"])   # Zins für Tag d (ab dem Tag nach dem Einschalten)
    a["day"] = today.isoformat()
    kundenstand.put(conn, _acc_key(profile), json.dumps(a))
    return booked


def _book(conn: sqlite3.Connection, prof: dict, month: str, gross: float, pay: date) -> dict:
    """Zinsen eines Monats gutschreiben: Steuer im Jahr des Zuflusses (allgemeiner Topf, kein Aktiengewinn)."""
    gross = round(gross, 2)
    t = tax.realize(conn, prof, pay.year, gross, False, commit=False)
    net = round(gross - t.tax, 2)
    conn.execute("UPDATE profiles SET cash=cash+? WHERE name=?", (net, prof["name"]))
    conn.execute("INSERT INTO trades (profile, position_id, ticker, side, instrument, action, shares, price, fee, date, "
                 "gross_pnl, tax, net_pnl, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (prof["name"], None, "CASH", "long", "cash", "zinsen", 0.0, 0.0, 0.0, pay.isoformat(),
                  gross, round(t.tax, 2), net, f"Zinsen {month}"))
    conn.commit()
    return {"month": month, "date": pay.isoformat(), "gross": gross, "tax": round(t.tax, 2), "net": net, "note": t.note}


def year_total(conn: sqlite3.Connection, profile: str, year: int) -> dict:
    r = conn.execute("SELECT COUNT(*) n, COALESCE(SUM(gross_pnl),0) gross, COALESCE(SUM(tax),0) tax, "
                     "COALESCE(SUM(net_pnl),0) net FROM trades WHERE profile=? AND action='zinsen' "
                     "AND substr(date,1,4)=?", (profile, str(year))).fetchone()
    return {"n": r["n"], "gross": round(r["gross"], 2), "tax": round(r["tax"], 2), "net": round(r["net"], 2)}
