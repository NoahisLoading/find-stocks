"""Vorabpauschale (§ 18 InvStG) für Fonds/ETFs im Depot buchen, wie es der Broker tut.

Am ersten Werktag eines Jahres gilt die Vorabpauschale des Vorjahres als zugeflossen. Der Tageslauf bucht sie je
Profil und offener ETF-Position (instrument "etf", Long) einmal:

- Basisertrag je Anteil = Rücknahmepreis zu Jahresbeginn (letzter Kurs vor dem 1.1.) × Basiszins × 0,7,
  höchstens der Mehrbetrag zwischen erstem und letztem Kurs des Jahres zuzüglich der Ausschüttungen im Jahr
  (§ 18 Abs. 1 Satz 3 InvStG). Vorabpauschale = Basisertrag abzüglich der Ausschüttungen im Jahr, nicht negativ.
  Ausschüttungen: gebuchte Dividenden des Tickers im Profil (trades, action 'dividende') je Anteil.
- Für im Jahr gekaufte Anteile je vollem Monat vor dem Kaufmonat ein Zwölftel weniger (§ 18 Abs. 2).
- Anteile: Bestand der Position am 31.12. (Käufe und Verkäufe bis zum Jahresende, split-bereinigt).
- Steuer im neuen Jahr (Zufluss): 70 % steuerpflichtig (Teilfreistellung Aktienfonds), allgemeiner Topf, Freibetrag
  des neuen Jahres. Die Steuer geht vom Cash ab; Buchung in trades (action 'vorabpauschale').

Beim Verkauf mindert sich der Gewinn um die für die verkauften Anteile angesetzten Vorabpauschalen (§ 19 Abs. 1
Satz 3 InvStG), die Teilfreistellung gilt danach. Die Tabelle `vorabpauschale` führt je Position und Jahr den noch
nicht verbrauchten Betrag (amount_left) und die Anteile (shares_left) mit; portfolio.preview_sell liest sie.

Kurse nur aus der Datenbank. Fehlt der Kurs vom Jahresende, bucht der Tageslauf nicht und versucht es bis Ende
Januar erneut; danach gibt es einmal einen Hinweis (Zeile mit status 'fehlt'), nachholen mit
`find-stocks vorabpauschale --profil NAME --jahr JJJJ`.

Grenzen: Sparpläne, die nur in der App geplant sind (savings_plans ohne gebuchte Käufe), haben kein Cash und werden
nicht gebucht. Alle ETFs gelten als Aktienfonds (30 % Teilfreistellung). Schätzung, keine Steuerberatung.
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta

import pandas as pd

from . import corporate, db, portfolio, sql, tax, vergleich

SCHEMA = """
CREATE TABLE IF NOT EXISTS vorabpauschale (
    profile TEXT NOT NULL, position_id INTEGER NOT NULL, ticker TEXT NOT NULL, year INTEGER NOT NULL,
    shares REAL NOT NULL DEFAULT 0, amount REAL NOT NULL DEFAULT 0, tax REAL NOT NULL DEFAULT 0, booked TEXT,
    shares_left REAL NOT NULL DEFAULT 0, amount_left REAL NOT NULL DEFAULT 0, status TEXT NOT NULL,
    trade_id INTEGER, created TEXT NOT NULL,
    PRIMARY KEY (profile, position_id, year)
)
"""

YEAR_END_DAYS = 10        # letzter Kurs des Jahres muss in den letzten 10 Tagen liegen ("Kurs vom Jahresende")
RETRY_UNTIL = (1, 31)     # Tageslauf versucht es bis 31. Januar, danach ein Hinweis
FIRST_YEAR = 2018         # Investmentsteuerreform


def ensure(conn) -> None:
    if "vorabpauschale" in sql.tables(conn):
        return
    from . import mandanten
    conn.execute(SCHEMA)
    mandanten.protect(conn, "vorabpauschale")   # Server: je Kunde getrennt (auf SQLite ohne Wirkung)
    conn.commit()


def first_workday(year: int) -> date:
    """Erster Werktag des Jahres (Neujahr ist Feiertag, Samstag zählt als Werktag, Sonntag nicht)."""
    d = date(year, 1, 2)
    return d + timedelta(days=1) if d.weekday() == 6 else d


def _close(conn, ticker: str) -> pd.Series:
    from .web.kernplan import _close_eur
    return _close_eur(conn, ticker)


def _trades(conn, pos: dict, known: dict) -> list[dict]:
    trs = [dict(r) for r in conn.execute(
        "SELECT date, action, shares, price FROM trades WHERE position_id=? AND action IN ('kauf','verkauf') "
        "ORDER BY date, id", (pos["id"],))]
    return corporate.split_adjust(conn, trs, pos["id"], known)


def units_at_year_end(conn, pos: dict, year: int, known: dict | None = None) -> tuple[float, float]:
    """(Anteile am 31.12., davon zählend nach Zwölftel-Kürzung) im heutigen Split-Maßstab."""
    known = corporate.splits(conn) if known is None else known
    trs = _trades(conn, pos, known)
    end = f"{year + 1}-01-01"
    buys = [t for t in trs if t["action"] == "kauf" and str(t["date"])[:10] < end]
    sold = sum(t["shares"] for t in trs if t["action"] == "verkauf" and str(t["date"])[:10] < end)
    if not buys:   # alte Position ohne Kauf-Buchung: Bestand heute plus Verkäufe nach dem Jahresende
        if str(pos["entry_date"])[:10] >= end:
            return 0.0, 0.0
        later = sum(t["shares"] for t in trs if t["action"] == "verkauf" and str(t["date"])[:10] >= end)
        buys = [{"date": pos["entry_date"], "shares": float(pos["shares"]) + later}]
        sold = 0.0
    bought = sum(t["shares"] for t in buys)
    units = max(0.0, bought - sold)
    if units <= 1e-9 or bought <= 0:
        return 0.0, 0.0
    scale = units / bought   # Verkäufe anteilig auf die Käufe verteilt (wie kerncheck.core_lots)
    counted = 0.0
    for t in buys:
        d = pd.Timestamp(t["date"]).date()
        f = 1.0 if d.year < year else (13 - d.month) / 12
        counted += t["shares"] * scale * f
    return units, counted


def distributions(conn, profile: str, ticker: str, year: int, known: dict | None = None) -> float:
    """Ausschüttungen des Jahres je Anteil in Euro (gebuchte Dividenden des Tickers, einmal je Tag)."""
    known = corporate.splits(conn) if known is None else known
    per_day: dict[str, float] = {}
    for r in conn.execute("SELECT position_id, date, shares, gross_pnl FROM trades WHERE profile=? AND ticker=? "
                          "AND action='dividende' AND substr(date,1,4)=?", (profile, ticker, str(year))):
        if not r["shares"] or not r["gross_pnl"] or r["shares"] <= 0:
            continue
        ps = float(r["gross_pnl"]) / float(r["shares"])
        for day, ratio in known.get(r["position_id"], ()):   # Split danach: je Anteil im heutigen Maßstab
            if str(r["date"])[:10] < day:
                ps /= ratio
        d = str(r["date"])[:10]
        per_day[d] = max(per_day.get(d, 0.0), ps)
    return sum(per_day.values())


def per_unit(p0: float, p1: float, basiszins_pct: float, dist: float = 0.0) -> float:
    """Vorabpauschale je Anteil: min(p0 × Basiszins × 0,7; p1 − p0 + Ausschüttungen) − Ausschüttungen, nicht negativ."""
    base = p0 * basiszins_pct / 100 * 0.7
    base = min(base, max(0.0, p1 - p0 + dist))
    return max(0.0, base - dist)


def _positions(conn, profile: str, year: int) -> list[dict]:
    end = f"{year + 1}-01-01"
    return [dict(r) for r in conn.execute(
        "SELECT * FROM positions WHERE profile=? AND instrument IN ('etf','fonds') AND side='long' AND entry_date<? ORDER BY id",
        (profile, end))]


def compute(conn, profile: str, year: int) -> list[dict]:
    """Rechnung je Position für `year` (ohne zu buchen). `missing`: Kurs vom Jahresende oder Jahresbeginn fehlt."""
    known = corporate.splits(conn)
    bz = vergleich.basiszins(year)
    jan1, dec31 = pd.Timestamp(year, 1, 1), pd.Timestamp(year, 12, 31)
    out, series = [], {}
    for pos in _positions(conn, profile, year):
        units, counted = units_at_year_end(conn, pos, year, known)
        if units <= 1e-9:
            continue
        if pos["ticker"] not in series:
            series[pos["ticker"]] = _close(conn, pos["ticker"])
        close = series[pos["ticker"]]
        row = {"position_id": pos["id"], "ticker": pos["ticker"], "year": year, "shares": round(units, 6),
               "counted": round(counted, 6), "basiszins_pct": bz, "p0": None, "p1": None, "dist": 0.0,
               "per_unit": 0.0, "vap": 0.0, "missing": None}
        before = close[close.index < jan1] if len(close) else close
        inside = close[(close.index >= jan1) & (close.index <= dec31)] if len(close) else close
        if not len(before) and not len(inside):
            row["missing"] = "keine Kurse des Jahres"
            out.append(row)
            continue
        p0 = float(before.iloc[-1]) if len(before) else float(inside.iloc[0])
        row["p0"] = round(p0, 4)
        if not len(inside) or inside.index[-1] < dec31 - pd.Timedelta(days=YEAR_END_DAYS):
            # nicht buchbar; mit dem letzten Kurs nur als Schätzung (z. B. für --trocken im Dezember)
            row["missing"] = "Kurs vom Jahresende fehlt" + (", Schätzung mit letztem Kurs" if len(inside) else "")
        if len(inside):
            p1 = float(inside.iloc[-1])
            dist = distributions(conn, profile, pos["ticker"], year, known)
            pu = per_unit(p0, p1, bz, dist)
            row.update(p1=round(p1, 4), dist=round(dist, 4), per_unit=pu, vap=round(pu * counted, 2))
        out.append(row)
    return out


def _done(conn, profile: str, year: int) -> dict[int, dict]:
    return {r["position_id"]: dict(r) for r in conn.execute(
        "SELECT * FROM vorabpauschale WHERE profile=? AND year=?", (profile, year))}


def run(conn, profile: str, today: date | None = None, year: int | None = None, *, dry: bool = False,
        force: bool = False) -> dict:
    """Vorabpauschale des Vorjahres buchen (Tageslauf) oder für `year` nachholen (force, z. B. CLI).

    Gibt {"year", "due", "booked": [...], "pending": [...], "rows": Rechnung, "hint": Text oder None} zurück.
    `dry`: nur rechnen. Bucht je Position und Jahr höchstens einmal."""
    ensure(conn)
    today = today or date.today()
    year = today.year - 1 if year is None else int(year)
    due = first_workday(year + 1)
    out = {"year": year, "due": due.isoformat(), "booked": [], "pending": [], "rows": [], "hint": None,
           "status": "ok"}
    if year < FIRST_YEAR:
        out["status"] = "vor 2018 keine Vorabpauschale"
        return out
    if not force and not dry and (today < due or today >= date(year + 1, 3, 1)):
        # Tageslauf: außerhalb von Januar/Februar nichts zu tun (spart das Rechnen an jedem Tag des Jahres)
        out["status"] = (f"noch nicht fällig (erster Werktag {due.strftime('%d.%m.%Y')})" if today < due
                         else "Tageslauf bucht nur bis Ende Januar, nachholen über die Kommandozeile")
        return out
    prof = portfolio.get_profile(conn, profile)
    rows = compute(conn, profile, year)
    done = _done(conn, profile, year)
    out["rows"] = rows
    if dry:
        out["status"] = "trocken"
        return out
    if today < due:
        out["status"] = f"noch nicht fällig (erster Werktag {due.strftime('%d.%m.%Y')})"
        return out
    late = (today.month, today.day) > RETRY_UNTIL or today.year > year + 1
    if late and not force and not rows:
        return out
    now = datetime.now().isoformat(timespec="seconds")
    for r in rows:
        prev = done.get(r["position_id"])
        if prev and prev["status"] == "gebucht":
            continue
        if r["missing"]:
            out["pending"].append(r)
            if late and not force and not prev:
                sql.insert_ignore(conn, "vorabpauschale",
                                  (profile, r["position_id"], r["ticker"], year, r["shares"], 0.0, 0.0, None,
                                   r["shares"], 0.0, "fehlt", None, now),
                                  ("profile", "position_id", "ticker", "year", "shares", "amount", "tax", "booked",
                                   "shares_left", "amount_left", "status", "trade_id", "created"))
                conn.commit()
                out["hint_new"] = True
            continue
        if late and not force:
            continue   # nach Januar nur über die CLI nachholen
        out["booked"].append(_book(conn, prof, r, due, prev is not None, now))
    if out["pending"]:
        names = ", ".join(sorted({r["ticker"] for r in out["pending"]}))
        if late:
            out["hint"] = (f"Vorabpauschale {year} nicht gebucht: Kurs vom Jahresende fehlt ({names}). Nach dem Laden "
                           f"der Kurse nachholen mit 'find-stocks vorabpauschale --profil {profile} --jahr {year}' "
                           "oder den Betrag der Broker-Abrechnung im Depot unter Steuer eintragen.")
        else:
            out["hint"] = (f"Vorabpauschale {year}: Kurs vom Jahresende fehlt noch ({names}), der Tageslauf versucht "
                           "es bis Ende Januar erneut.")
    return out


def _book(conn, prof: dict, r: dict, due: date, replace: bool, now: str) -> dict:
    """Eine Position buchen: Steuer im Zuflussjahr, Cash, Trade und Merker gemeinsam oder gar nicht."""
    profile, vap = prof["name"], round(r["vap"], 2)
    pos = conn.execute("SELECT shares, open, instrument FROM positions WHERE id=?", (r["position_id"],)).fetchone()
    instr = (pos["instrument"] if pos else None) or "etf"
    # Anteile, die seit dem Jahresende schon verkauft sind, tragen ihren Teil nicht mehr in einen späteren Verkauf
    cur = float(pos["shares"]) if pos and pos["open"] else 0.0
    left_share = min(cur, r["shares"])
    left_amount = vap * (left_share / r["shares"]) if r["shares"] else 0.0
    t_tax, note, trade_id = 0.0, "", None
    with db.transaction(conn):
        if replace:
            conn.execute("DELETE FROM vorabpauschale WHERE profile=? AND position_id=? AND year=?",
                         (profile, r["position_id"], r["year"]))
        if vap >= 0.01:
            t = tax.realize(conn, prof, due.year, tax.taxable_part(vap, instr), False, commit=False)
            t_tax, note = round(t.tax, 2), t.note
            conn.execute("UPDATE profiles SET cash=cash-? WHERE name=?", (t_tax, profile))
            tr = conn.execute(
                "INSERT INTO trades (profile, position_id, ticker, side, instrument, action, shares, price, fee, date, "
                "gross_pnl, tax, net_pnl, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (profile, r["position_id"], r["ticker"], "long", instr, "vorabpauschale", r["shares"],
                 round(vap / r["shares"], 6) if r["shares"] else 0.0, 0.0, due.isoformat(), vap, t_tax, -t_tax,
                 f"Vorabpauschale {r['year']}"))
            trade_id = tr.lastrowid
        conn.execute("INSERT INTO vorabpauschale (profile, position_id, ticker, year, shares, amount, tax, booked, "
                     "shares_left, amount_left, status, trade_id, created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (profile, r["position_id"], r["ticker"], r["year"], r["shares"], vap, t_tax, due.isoformat(),
                      left_share, round(left_amount, 6), "gebucht", trade_id, now))
    return {"position_id": r["position_id"], "ticker": r["ticker"], "year": r["year"], "shares": r["shares"],
            "vap": vap, "taxable": round(tax.taxable_part(vap, instr), 2), "tax": t_tax, "date": due.isoformat(),
            "note": note}


# ------------------------------------------------------------------ Verkauf

def _rows_for(conn, position_id: int) -> list[dict]:
    if "vorabpauschale" not in sql.tables(conn):
        return []
    return [dict(r) for r in conn.execute(
        "SELECT * FROM vorabpauschale WHERE position_id=? AND status='gebucht' AND amount_left>0 ORDER BY year",
        (position_id,))]


def deduction(conn, pos: dict, shares: float) -> float:
    """Bereits versteuerte Vorabpauschalen der verkauften Anteile (anteilig am heutigen Bestand der Position).

    Anteilig am Bestand statt Stück für Stück: Splits ändern die Stückzahl der Position, der Anteil bleibt gleich."""
    if pos.get("instrument") not in ("etf", "fonds") or pos.get("side", "long") != "long" or not pos.get("shares"):
        return 0.0
    rows = _rows_for(conn, pos["id"])
    if not rows:
        return 0.0
    frac = min(1.0, shares / float(pos["shares"]))
    return round(sum(r["amount_left"] for r in rows) * frac, 2)


def consume(conn, pos: dict, shares: float) -> None:
    """Nach dem Verkauf: verbrauchten Teil abziehen, verbleibende Menge mitführen (ohne commit)."""
    rows = _rows_for(conn, pos["id"])
    if not rows or not pos.get("shares"):
        return
    keep = max(0.0, 1.0 - shares / float(pos["shares"]))
    remaining = max(0.0, float(pos["shares"]) - shares)
    for r in rows:
        conn.execute("UPDATE vorabpauschale SET amount_left=?, shares_left=? WHERE profile=? AND position_id=? AND year=?",
                     (r["amount_left"] * keep if keep > 1e-9 else 0.0, remaining, r["profile"], r["position_id"],
                      r["year"]))


# ------------------------------------------------------------------ Anzeige

def year_booked(conn, profile: str, year: int) -> dict:
    """Im Jahr `year` gebuchte Vorabpauschale (für das Vorjahr), Summe und je Ticker."""
    rows = [dict(r) for r in conn.execute(
        "SELECT ticker, date, gross_pnl, tax, instrument FROM trades WHERE profile=? AND action='vorabpauschale' "
        "AND substr(date,1,4)=? ORDER BY id", (profile, str(year)))]
    by: dict[str, dict] = {}
    for r in rows:
        b = by.setdefault(r["ticker"], {"ticker": r["ticker"], "vap": 0.0, "tax": 0.0})
        b["vap"] += r["gross_pnl"] or 0.0
        b["tax"] += r["tax"] or 0.0
    vap = sum(r["gross_pnl"] or 0.0 for r in rows)
    out = {"year": year - 1, "booked_in": year, "date": rows[0]["date"] if rows else None, "n": len(rows),
           "vap": round(vap, 2), "taxable": round(sum(tax.taxable_part(r["gross_pnl"] or 0.0, r["instrument"] or "etf")
                                                     for r in rows), 2),
           "tax": round(sum(r["tax"] or 0.0 for r in rows), 2),
           "rows": [{**b, "vap": round(b["vap"], 2), "tax": round(b["tax"], 2)} for b in by.values()]}
    missing = []
    if "vorabpauschale" in sql.tables(conn):
        missing = sorted({r["ticker"] for r in conn.execute(
            "SELECT ticker FROM vorabpauschale WHERE profile=? AND year=? AND status='fehlt'", (profile, year - 1))})
    out["missing"] = missing
    return out
