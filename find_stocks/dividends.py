"""Dividenden-Kalender: kommende Ausschüttungen der offenen Positionen mit Netto-Betrag nach Steuern.

Daten: yfinance (Dividenden-Historie und angekündigter Ex-Tag/Zahltag aus Ticker.calendar). Yahoo nennt für den
nächsten Termin meist nur das Datum, nicht den Betrag. Dann gilt die letzte Zahlung als Schätzung. Ist gar kein
Termin angekündigt, wird er aus dem üblichen Abstand der letzten Zahlungen fortgeschrieben (z. B. quartalsweise).

Steuer je Zahlung, in der Reihenfolge der Zahltage gegen den Jahresstand aus tax.py (wird nicht verändert):
- Quellensteuer des Herkunftslands, auf die deutsche Abgeltungssteuer anrechenbar höchstens bis zum DBA-Satz
  (meist 15 %). Der Rest (z. B. Schweiz 35 % − 15 %) lässt sich nur per Antrag im Ausland zurückholen.
- Dividenden zählen als sonstige Kapitalerträge: Freibetrag und allgemeiner Verlusttopf, nicht der Aktien-Verlusttopf.
- Ausschüttende Aktien-ETFs: 30 % Teilfreistellung, keine Quellensteuer beim Anleger.
- Steuerjahr ist das Jahr des Zahltags (Zufluss). Der Freibetrag gilt pro Jahr, Verlusttöpfe werden vorgetragen.
Nur eine Schätzung, keine Steuerberatung.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta
from statistics import median

import pandas as pd

from . import data, portfolio, tax, universe

SCHEMA = """
CREATE TABLE IF NOT EXISTS dividend_info (
    ticker TEXT PRIMARY KEY, fetched TEXT NOT NULL, hist TEXT NOT NULL DEFAULT '[]',
    ex_date TEXT, pay_date TEXT
);
"""

# (einbehaltene Quellensteuer, davon in Deutschland anrechenbar) je Börsen-Suffix. Werte, die Broker wie Trade
# Republic ohne Zusatzformulare einbehalten; leer = US-Werte (W-8BEN beim Broker hinterlegt).
WITHHOLDING_BY_SUFFIX: dict[str, tuple[float, float]] = {
    "": (0.15, 0.15),                         # USA mit W-8BEN
    "DE": (0.0, 0.0), "F": (0.0, 0.0), "BE": (0.0, 0.0), "MU": (0.0, 0.0), "SG": (0.0, 0.0), "HM": (0.0, 0.0),
    "DU": (0.0, 0.0), "HA": (0.0, 0.0),       # deutsche Börsenplätze: nur deutsche Kapitalertragsteuer
    "L": (0.0, 0.0),                          # Großbritannien erhebt keine Quellensteuer
    "SW": (0.35, 0.15), "PA": (0.25, 0.15), "AS": (0.15, 0.15), "BR": (0.30, 0.15), "MC": (0.19, 0.15),
    "MI": (0.26, 0.15), "VI": (0.275, 0.15), "CO": (0.27, 0.15), "HE": (0.35, 0.15), "ST": (0.30, 0.15),
    "OL": (0.25, 0.15), "IR": (0.25, 0.15), "LS": (0.25, 0.15), "TO": (0.25, 0.15), "AX": (0.30, 0.15),
    # Asien: Japan 15,315 % (DBA 15 %), Singapur und Hongkong ohne Quellensteuer (festlandchinesische H-Aktien siehe
    # H_SHARE_WITHHOLDING), Indien 20 % zzgl. Abgaben (DBA 10 %), Südkorea 22 % (DBA 15 %), Taiwan 21 % (Abkommen 10 %)
    "T": (0.15315, 0.15), "SI": (0.0, 0.0), "HK": (0.0, 0.0), "NS": (0.208, 0.10), "BO": (0.208, 0.10),
    "KS": (0.22, 0.15), "KQ": (0.22, 0.15), "TW": (0.21, 0.10), "TWO": (0.21, 0.10),
}
# In Festlandchina registrierte Firmen mit Hongkong-Listing (H-Aktien, ISIN CNE...) behalten 10 % ein (DBA China 10 %).
# Erkannt an der ISIN aus der Trade-Republic-Liste; ohne ISIN gilt Hongkong (0 %).
H_SHARE_WITHHOLDING = (0.10, 0.10)
DEFAULT_FOREIGN = (0.15, 0.15)
PAY_LAG_DAYS = {"DE": 3}      # Zahltag nach Ex-Tag, wenn Yahoo keinen nennt (Deutschland: 3 Bankarbeitstage)
DEFAULT_PAY_LAG = 21


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def _suffix(ticker: str) -> str:
    return ticker.rsplit(".", 1)[1].upper() if "." in ticker else ""


def withholding(ticker: str, instrument: str = "aktie") -> tuple[float, float]:
    """(Quellensteuer, anrechenbarer Teil) als Anteil der Bruttodividende."""
    if instrument != "aktie":
        return 0.0, 0.0   # ETF: Quellensteuer fällt im Fonds an, nicht beim Anleger
    suf = _suffix(ticker)
    if suf == "HK" and _isin(ticker).startswith("CNE"):
        return H_SHARE_WITHHOLDING
    return WITHHOLDING_BY_SUFFIX.get(suf, DEFAULT_FOREIGN)


def _isin(ticker: str) -> str:
    try:
        from . import tr_universe
        d = tr_universe._load() or {}
        return ((d.get("tickers") or {}).get(ticker) or {}).get("isin") or ""
    except Exception:  # noqa: BLE001
        return ""


def net_dividend(st: dict, gross: float, ticker: str, instrument: str, allowance: float,
                 church_tax: float = 0.0) -> dict:
    """Netto einer Bruttodividende in Euro gegen den Jahresstand `st` (wird geändert, für die nächste Zahlung)."""
    w, creditable = withholding(ticker, instrument)
    qst = gross * w
    base = tax.taxable_part(gross, instrument)
    res = tax.apply(st, base, False, allowance, church_tax)
    rate = tax.combined_rate(church_tax)
    # Anrechnung: höchstens der DBA-Satz und höchstens die deutsche Abgeltungssteuer (25 % des steuerpflichtigen Teils)
    credit = min(gross * creditable, res.taxable * 0.25)
    de_tax = max(0.0, res.tax - credit * rate / 0.25)
    st["tax_paid"] -= res.tax - de_tax
    notes = []
    if qst:
        notes.append(f"{w * 100:g} % Quellensteuer" + (f", davon {creditable * 100:g} % angerechnet" if creditable < w else ""))
    if instrument in tax.FUND_EXEMPTION:
        notes.append(f"{tax.FUND_EXEMPTION[instrument] * 100:.0f} % Teilfreistellung")
    if res.allowance_used:
        notes.append(f"{tax._de(res.allowance_used)} € über Freibetrag")
    g, q, t = round(gross, 2), round(qst, 2), round(de_tax, 2)
    return {"gross": g, "withholding": q, "tax": t, "net": round(g - q - t, 2), "reclaimable": round(gross * max(0.0, w - creditable), 2),
            "note": "; ".join(notes)}


# ------------------------------------------------------------------ Daten

def _yf_info(ticker: str) -> dict:
    """Dividenden-Historie (3 Jahre) und angekündigter Termin von Yahoo."""
    import yfinance as yf

    t = yf.Ticker(ticker)
    dv = t.dividends
    hist = []
    if dv is not None and len(dv):
        idx = pd.to_datetime(dv.index).tz_localize(None).normalize()
        cut = pd.Timestamp.today() - pd.Timedelta(days=3 * 365 + 30)
        hist = [(d.date().isoformat(), float(v)) for d, v in zip(idx, dv.values) if d >= cut and v > 0]
    ex = pay = None
    try:
        cal = t.calendar
    except Exception:  # noqa: BLE001  (Kalender fehlt bei manchen Werten)
        cal = None
    if isinstance(cal, pd.DataFrame):
        cal = {k: (cal.loc[k].values[0] if len(cal.columns) else None) for k in cal.index}
    if isinstance(cal, dict):
        ex, pay = _day(cal.get("Ex-Dividend Date")), _day(cal.get("Dividend Date"))
    return {"hist": hist, "ex_date": ex, "pay_date": pay}


def _day(v) -> str | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, (list, tuple)):
        v = v[0] if v else None
        if v is None:
            return None
    try:
        return pd.Timestamp(v).date().isoformat()
    except (ValueError, TypeError):
        return None


def refresh(conn: sqlite3.Connection, tickers: list[str], max_age_days: int = 7, fetch=_yf_info) -> int:
    """Dividenden-Daten für die Ticker auffrischen, wenn älter als `max_age_days`. Gibt die Zahl der Abrufe zurück."""
    ensure_schema(conn)
    n = 0
    stale = (date.today() - timedelta(days=max_age_days)).isoformat()
    for tk in dict.fromkeys(tickers):
        row = conn.execute("SELECT fetched FROM dividend_info WHERE ticker=?", (tk,)).fetchone()
        if row and max_age_days > 0 and row["fetched"] >= stale:
            continue
        try:
            info = fetch(tk)
        except Exception:  # noqa: BLE001  (Yahoo nicht erreichbar: beim nächsten Lauf erneut)
            continue
        store(conn, tk, info)
        n += 1
    conn.commit()
    return n


def store(conn: sqlite3.Connection, ticker: str, info: dict) -> None:
    ensure_schema(conn)
    conn.execute("INSERT OR REPLACE INTO dividend_info VALUES (?,?,?,?,?)",
                  (ticker, datetime.now().isoformat(timespec="seconds"), json.dumps(info.get("hist") or []),
                   info.get("ex_date"), info.get("pay_date")))


# ------------------------------------------------------------------ Termine

def upcoming(info: dict, ticker: str, start: date, end: date) -> list[dict]:
    """Kommende Zahlungen eines Werts: {ex_date, pay_date, per_share, confirmed, amount_known}.

    Enthält auch Zahlungen mit Ex-Tag vor `start`, deren Zahltag noch kommt (Geld ist unterwegs)."""
    hist = sorted((date.fromisoformat(d), v) for d, v in info.get("hist") or [])
    ex = date.fromisoformat(info["ex_date"]) if info.get("ex_date") else None
    pay = date.fromisoformat(info["pay_date"]) if info.get("pay_date") else None
    if pay and ex and pay < ex:
        pay = None
    dates = [d for d, _ in hist]
    gaps = [(b - a).days for a, b in zip(dates, dates[1:]) if (b - a).days > 20]
    gap = median(gaps[-4:]) if gaps else 365
    lag = (pay - ex).days if pay and ex else PAY_LAG_DAYS.get(_suffix(ticker), DEFAULT_PAY_LAG)
    last_amt = hist[-1][1] if hist else None
    out = []
    if ex:
        same = [v for d, v in hist if abs((d - ex).days) <= 4]
        amt = same[-1] if same else last_amt
        if amt and (pay or ex + timedelta(days=lag)) >= start and ex <= end:
            out.append({"ex_date": ex.isoformat(), "pay_date": (pay or ex + timedelta(days=lag)).isoformat(),
                        "per_share": amt, "confirmed": True, "amount_known": bool(same)})
    if not hist:
        return out
    # Ausgesetzt? Letzte Zahlung deutlich länger her als üblich: nichts fortschreiben
    anchor = max([d for d, _ in hist] + ([ex] if ex else []))
    if (start - anchor).days > gap * 1.5 + 45:
        return out
    nxt = anchor + timedelta(days=round(gap))
    while nxt <= end:
        p = nxt + timedelta(days=lag)
        if p >= start and not any(abs((date.fromisoformat(o["ex_date"]) - nxt).days) < gap / 2 for o in out):
            out.append({"ex_date": nxt.isoformat(), "pay_date": p.isoformat(), "per_share": last_amt,
                        "confirmed": False, "amount_known": False})
        nxt += timedelta(days=round(gap))
    # die letzte bekannte Zahlung kann ebenfalls noch unterwegs sein
    d0, v0 = hist[-1]
    if not ex and d0 < start <= d0 + timedelta(days=lag):
        out.insert(0, {"ex_date": d0.isoformat(), "pay_date": (d0 + timedelta(days=lag)).isoformat(), "per_share": v0,
                       "confirmed": True, "amount_known": True})
    return out


def _load(conn: sqlite3.Connection, ticker: str) -> dict | None:
    row = conn.execute("SELECT * FROM dividend_info WHERE ticker=?", (ticker,)).fetchone()
    if not row:
        return None
    return {"hist": json.loads(row["hist"] or "[]"), "ex_date": row["ex_date"], "pay_date": row["pay_date"],
            "fetched": row["fetched"]}


def _year_state(conn: sqlite3.Connection, prof: dict, year: int, cache: dict) -> dict:
    """Jahresstand zum Simulieren, ohne etwas in die Datenbank zu schreiben."""
    if year in cache:
        return cache[year]
    row = conn.execute("SELECT * FROM tax_state WHERE profile=? AND year=?", (prof["name"], year)).fetchone()
    if row:
        st = dict(row)
    else:
        prev = cache.get(year - 1) or (dict(r) if (r := conn.execute(
            "SELECT * FROM tax_state WHERE profile=? AND year<? ORDER BY year DESC LIMIT 1",
            (prof["name"], year)).fetchone()) else None)
        st = {"profile": prof["name"], "year": year, "allowance_used": 0.0, "allowance_stock": 0.0, "tax_paid": 0.0,
              "stock_loss_pot": prev["stock_loss_pot"] if prev else 0.0,
              "general_loss_pot": prev["general_loss_pot"] if prev else 0.0,
              "taxed_stock_base": 0.0, "taxed_other_base": 0.0}
    cache[year] = st
    return st


def payload(conn: sqlite3.Connection, profile: str, days: int = 365, today: date | None = None) -> dict:
    """Kommende Dividenden der offenen Long-Positionen (Aktien und ETFs) mit Brutto, Steuern und Netto in Euro."""
    ensure_schema(conn)
    today = today or date.today()
    end = today + timedelta(days=days)
    prof = portfolio.get_profile(conn, profile)
    rows, missing = [], []
    for pos in portfolio.open_positions(conn, profile):
        if pos["side"] != "long" or pos["instrument"] not in ("aktie", "etf"):
            continue
        info = _load(conn, pos["ticker"])
        if info is None:
            missing.append(pos["ticker"])
            continue
        sec = universe.ensure_security(conn, pos["ticker"])
        for ev in upcoming(info, pos["ticker"], today, end):
            # Anspruch hat, wer die Aktie vor dem Ex-Tag hält
            if pos["entry_date"][:10] >= ev["ex_date"]:
                continue
            rows.append({**ev, "ticker": pos["ticker"], "name": sec.get("name") or pos["ticker"],
                         "instrument": pos["instrument"], "shares": pos["shares"], "currency": pos["currency"]})
    rows.sort(key=lambda r: (r["pay_date"], r["ticker"]))
    cache: dict = {}
    for r in rows:
        fx = _fx(conn, r["currency"])
        r["fx_ok"] = fx is not None
        if fx is None:
            r.update(gross=None, withholding=None, tax=None, net=None, reclaimable=None,
                     note=f"Währung {r['currency']}: kein Euro-Kurs, Betrag in Landeswährung")
            r["gross_local"] = round(r["shares"] * r["per_share"], 2)
            continue
        st = _year_state(conn, prof, int(r["pay_date"][:4]), cache)
        r.update(net_dividend(st, r["shares"] * r["per_share"] * fx, r["ticker"], r["instrument"],
                              prof["allowance"], prof.get("church_tax", 0.0)))
        r["status"] = ("angekündigt" if r["confirmed"] else "geschätzt")
        if not r["amount_known"]:
            r["note"] = ("Betrag wie letzte Zahlung" + ("; " + r["note"] if r["note"] else ""))
    for r in rows:
        r.setdefault("status", "angekündigt" if r["confirmed"] else "geschätzt")

    def total(sel):
        sel = [r for r in sel if r["fx_ok"]]
        return {k: round(sum(r[k] for r in sel), 2) for k in ("gross", "withholding", "tax", "net", "reclaimable")} | \
            {"count": len(sel)}

    st_now = _year_state(conn, prof, today.year, {})
    hints = []
    if any(r["reclaimable"] for r in rows if r["fx_ok"]):
        hints.append("Ein Teil der Quellensteuer (z. B. Schweiz, Frankreich, Dänemark) wird nicht angerechnet. "
                     "Er lässt sich nur per Antrag bei der ausländischen Steuerbehörde zurückholen.")
    if any(r["pay_date"][:4] > str(today.year) for r in rows):
        hints.append("Für Zahlungen im nächsten Jahr ist der volle Freibetrag angesetzt. Verkaufsgewinne können ihn "
                     "vorher aufbrauchen, dann fällt auf die Dividenden Steuer an.")
    if missing:
        hints.append(f"Noch keine Dividenden-Daten für {', '.join(missing)}. Der Tageslauf lädt sie, oder oben auf "
                     "Aktualisieren tippen.")
    return {"items": rows, "days": days, "total": total(rows),
            "next_30": total([r for r in rows if r["pay_date"] <= (today + timedelta(days=30)).isoformat()]),
            "this_year": total([r for r in rows if r["pay_date"][:4] == str(today.year)]),
            "allowance_left": round(max(0.0, prof["allowance"] - st_now["allowance_used"]), 2),
            "general_loss_pot": round(st_now["general_loss_pot"], 2), "missing": missing, "hints": hints,
            "received": received(conn, profile, today)}


def received(conn: sqlite3.Connection, profile: str, today: date | None = None, last: int = 40) -> dict:
    """Erhaltene Dividenden (gebuchte Zeilen in `trades`) je Jahr und die letzten Zahlungen.

    Quelle je Zahlung: eingelesene Broker-Abrechnung oder von der App am Ex-Tag gebuchte Schätzung
    (Yahoo-Betrag, Steuer wie im Kalender). Steuer = Quellensteuer + deutsche Steuer."""
    today = today or date.today()
    rows = [dict(r) for r in conn.execute(
        "SELECT t.date, t.ticker, t.gross_pnl, t.tax, t.net_pnl, t.reason, s.name FROM trades t "
        "LEFT JOIN securities s ON s.ticker = t.ticker WHERE t.profile=? AND t.action='dividende' "
        "ORDER BY t.date DESC, t.id DESC", (profile,))]
    years: dict[int, dict] = {}
    for r in rows:
        y = years.setdefault(int(r["date"][:4]), {"gross": 0.0, "tax": 0.0, "net": 0.0, "count": 0, "estimated": 0})
        y["gross"] += r["gross_pnl"] or 0.0
        y["tax"] += r["tax"] or 0.0
        y["net"] += r["net_pnl"] or 0.0
        y["count"] += 1
        y["estimated"] += "Abrechnung" not in (r["reason"] or "")
    out = []
    for y, v in sorted(years.items(), reverse=True):
        months = today.month if y == today.year else 12
        out.append({"year": y, **{k: round(v[k], 2) for k in ("gross", "tax", "net")}, "count": v["count"],
                    "estimated": v["estimated"], "per_month": round(v["net"] / months, 2), "months": months})
    items = [{"date": r["date"][:10], "ticker": r["ticker"], "name": r["name"] or r["ticker"],
              "gross": round(r["gross_pnl"] or 0.0, 2), "tax": round(r["tax"] or 0.0, 2),
              "net": round(r["net_pnl"] or 0.0, 2),
              "source": "Abrechnung" if "Abrechnung" in (r["reason"] or "") else "App"} for r in rows[:last]]
    return {"years": out, "items": items, "count": len(rows)}


def _fx(conn: sqlite3.Connection, currency: str) -> float | None:
    if currency == "EUR":
        return 1.0
    try:
        return data.fx_rate(conn, currency)
    except RuntimeError:
        return None
