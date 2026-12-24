"""Dividenden-Kalender: kommende Ausschüttungen der offenen Positionen mit Netto-Betrag nach Steuern.

Daten: yfinance (Dividenden-Historie und angekündigter Ex-Tag/Zahltag aus Ticker.calendar). Yahoo nennt für den
nächsten Termin meist nur das Datum, nicht den Betrag. Dann gilt die letzte Zahlung als Schätzung. Ist gar kein
Termin angekündigt, wird er aus dem üblichen Abstand der letzten Zahlungen fortgeschrieben (z. B. quartalsweise).

Steuer je Zahlung, in der Reihenfolge der Zahltage gegen den Jahresstand aus tax.py (wird nicht verändert):
- Quellensteuer des Sitzlands der Firma (aus der ISIN, sonst Börsenplatz), auf die deutsche Abgeltungssteuer anrechenbar höchstens bis zum DBA-Satz
  (meist 15 %). Der Rest (z. B. Schweiz 35 % − 15 %) lässt sich nur per Antrag im Ausland zurückholen.
- Dividenden zählen als sonstige Kapitalerträge: Freibetrag und allgemeiner Verlusttopf, nicht der Aktien-Verlusttopf.
- Ausschüttende Aktien-ETFs: 30 % Teilfreistellung, Renten-/Geldmarkt-ETFs 0 %; keine Quellensteuer beim Anleger.
- Quellensteuer, die Freibetrag oder Verlusttopf ungenutzt lassen, merkt sich der Broker im Quellensteuertopf und
  rechnet sie später im selben Jahr auf Steuer an (tax.credit_qst_pot). Er verfällt am Jahresende.
- Steuerjahr ist das Jahr des Zahltags (Zufluss). Der Freibetrag gilt pro Jahr, Verlusttöpfe werden vorgetragen.
Nur eine Schätzung, keine Steuerberatung.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from statistics import median

import pandas as pd

from . import data, portfolio, rules, tax, universe
from . import sql

SCHEMA = """
CREATE TABLE IF NOT EXISTS dividend_info (
    ticker TEXT PRIMARY KEY, fetched TEXT NOT NULL, hist TEXT NOT NULL DEFAULT '[]',
    ex_date TEXT, pay_date TEXT
);
"""

# (einbehaltene Quellensteuer, davon in Deutschland anrechenbar) je Sitzland der Firma (ISO-Code, die ersten zwei
# Zeichen der ISIN). Werte, die Broker wie Trade Republic ohne Zusatzformulare einbehalten; USA mit W-8BEN.
# Maßgeblich ist das Sitzland, nicht der Börsenplatz: Airbus an Xetra (ISIN NL...) behält niederländische 15 % ein,
# Shell in Amsterdam (ISIN GB...) keine.
WITHHOLDING_BY_COUNTRY: dict[str, tuple[float, float]] = {
    "US": (0.15, 0.15),                       # mit W-8BEN beim Broker
    "DE": (0.0, 0.0),                         # nur deutsche Kapitalertragsteuer
    "GB": (0.0, 0.0), "HK": (0.0, 0.0), "SG": (0.0, 0.0), "KY": (0.0, 0.0), "BM": (0.0, 0.0),
    "NL": (0.15, 0.15), "LU": (0.15, 0.15),
    # Frankreich: 25 % einbehalten; anrechenbar 12,8 %, den französischen Satz für Privatanleger seit 2018
    # (den Rest erstattet Frankreich auf Antrag)
    "FR": (0.25, 0.128),
    "CH": (0.35, 0.15), "AT": (0.275, 0.15), "IT": (0.26, 0.15), "ES": (0.19, 0.15), "DK": (0.27, 0.15),
    "FI": (0.35, 0.15), "SE": (0.30, 0.15), "NO": (0.25, 0.15), "IE": (0.25, 0.15), "BE": (0.30, 0.15),
    "PT": (0.25, 0.15), "CA": (0.25, 0.15), "AU": (0.30, 0.15),
    # Asien: Japan 15,315 % (DBA 15 %), Indien 20 % zzgl. Abgaben (DBA 10 %), Südkorea 22 % (DBA 15 %),
    # Taiwan 21 % (Abkommen 10 %), Festlandchina 10 % (DBA 10 %, auch H-Aktien mit Hongkong-Listing, ISIN CNE...)
    "JP": (0.15315, 0.15), "KR": (0.22, 0.15), "TW": (0.21, 0.10), "IN": (0.208, 0.10), "CN": (0.10, 0.10),
}
COUNTRY_NAMES = {"US": "USA", "DE": "Deutschland", "GB": "Großbritannien", "HK": "Hongkong", "SG": "Singapur",
                 "KY": "Kaimaninseln", "BM": "Bermuda", "NL": "Niederlande", "LU": "Luxemburg", "FR": "Frankreich",
                 "CH": "Schweiz", "AT": "Österreich", "IT": "Italien", "ES": "Spanien", "DK": "Dänemark",
                 "FI": "Finnland", "SE": "Schweden", "NO": "Norwegen", "IE": "Irland", "BE": "Belgien",
                 "PT": "Portugal", "CA": "Kanada", "AU": "Australien", "JP": "Japan", "KR": "Südkorea",
                 "TW": "Taiwan", "IN": "Indien", "CN": "China"}
# Ohne ISIN: Land aus dem Börsen-Suffix (leer = USA). Deutsche Börsenplätze gelten dann als Deutschland.
COUNTRY_BY_SUFFIX: dict[str, str] = {
    "": "US", "DE": "DE", "F": "DE", "BE": "DE", "MU": "DE", "SG": "DE", "HM": "DE", "DU": "DE", "HA": "DE",
    "L": "GB", "SW": "CH", "PA": "FR", "AS": "NL", "BR": "BE", "MC": "ES", "MI": "IT", "VI": "AT", "CO": "DK",
    "HE": "FI", "ST": "SE", "OL": "NO", "IR": "IE", "LS": "PT", "TO": "CA", "AX": "AU", "T": "JP", "SI": "SG",
    "HK": "HK", "NS": "IN", "BO": "IN", "KS": "KR", "KQ": "KR", "TW": "TW", "TWO": "TW",
}
# Je Börsen-Suffix (ohne ISIN), aus der Länder-Tabelle abgeleitet; bleibt für ältere Aufrufer erhalten
WITHHOLDING_BY_SUFFIX: dict[str, tuple[float, float]] = {s: WITHHOLDING_BY_COUNTRY[c] for s, c in COUNTRY_BY_SUFFIX.items()}
H_SHARE_WITHHOLDING = WITHHOLDING_BY_COUNTRY["CN"]
DEFAULT_FOREIGN = (0.15, 0.15)
PAY_LAG_DAYS = {"DE": 3}      # Zahltag nach Ex-Tag, wenn Yahoo keinen nennt (Deutschland: 3 Bankarbeitstage)
DEFAULT_PAY_LAG = 21


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def _suffix(ticker: str) -> str:
    return ticker.rsplit(".", 1)[1].upper() if "." in ticker else ""


def country(ticker: str, conn=None, isin: str | None = None) -> str:
    """Sitzland (ISO-Code) aus der ISIN, sonst aus dem Börsen-Suffix. "" = unbekannt."""
    code = (isin or _isin(ticker, conn) or "")[:2].upper()
    if len(code) == 2 and code.isalpha() and code not in ("XS", "EU"):
        return code
    return COUNTRY_BY_SUFFIX.get(_suffix(ticker), "")


def withholding(ticker: str, instrument: str = "aktie", conn=None, isin: str | None = None) -> tuple[float, float]:
    """(Quellensteuer, anrechenbarer Teil) als Anteil der Bruttodividende, nach dem Sitzland der Firma.

    Sitzland aus der ISIN (`isin`, sonst Trade-Republic-Liste oder Tabelle tr_isin), ohne ISIN aus dem Börsenplatz."""
    if instrument != "aktie":
        return 0.0, 0.0   # Fonds: Quellensteuer fällt im Fonds an, nicht beim Anleger
    return WITHHOLDING_BY_COUNTRY.get(country(ticker, conn, isin), DEFAULT_FOREIGN)


def _isin(ticker: str, conn=None) -> str:
    """ISIN eines Tickers: Trade-Republic-Liste (tr_stocks.json), sonst Tabelle tr_isin (TR-Abrechnungen)."""
    try:
        from . import tr_universe
        d = tr_universe._load() or {}
        found = ((d.get("tickers") or {}).get(ticker) or {}).get("isin") or ""
    except Exception:  # noqa: BLE001
        found = ""
    if found or conn is None:
        return found
    try:
        if "tr_isin" not in sql.tables(conn):
            return ""
        row = conn.execute("SELECT isin FROM tr_isin WHERE ticker=? ORDER BY updated DESC LIMIT 1", (ticker,)).fetchone()
        return (row[0] or "") if row else ""
    except Exception:  # noqa: BLE001  (Lesefehler: Börsenplatz entscheidet)
        return ""


def net_dividend(st: dict, gross: float, ticker: str, instrument: str, allowance: float,
                 church_tax: float = 0.0, conn=None, isin: str | None = None) -> dict:
    """Netto einer Bruttodividende in Euro gegen den Jahresstand `st` (wird geändert, für die nächste Zahlung).
    `conn`/`isin`: zum Bestimmen des Sitzlands (Quellensteuer), siehe withholding."""
    w, creditable = withholding(ticker, instrument, conn, isin)
    qst = gross * w
    base = tax.taxable_part(gross, instrument)
    res = tax.apply(st, base, False, allowance, church_tax, use_qst_pot=False)
    rate = tax.combined_rate(church_tax)
    # Anrechnung: höchstens der DBA-Satz und höchstens die deutsche Abgeltungssteuer (25 % des steuerpflichtigen Teils).
    # Was Freibetrag oder Verlusttopf ungenutzt lassen, kommt in den Quellensteuertopf (später im Jahr anrechenbar).
    own = gross * creditable
    credit = min(own, res.taxable * 0.25)
    to_pot = own - credit
    pot_before = float(st.get("qst_pot") or 0.0)
    from_pot = tax.credit_qst_pot(st, res.taxable, church_tax, already=credit)
    covered = credit + (pot_before - float(st.get("qst_pot") or 0.0)) >= res.taxable * 0.25 - 1e-9
    st["qst_pot"] = float(st.get("qst_pot") or 0.0) + to_pot
    # ganz gedeckt: auch Soli und Kirchensteuer entfallen (keine Rundungsreste)
    de_tax = 0.0 if covered else max(0.0, res.tax - credit * rate / 0.25 - from_pot)
    st["tax_paid"] -= res.tax - de_tax
    notes = []
    if qst:
        notes.append(f"{w * 100:g} % Quellensteuer" + (f", davon {creditable * 100:g} % angerechnet" if creditable < w else ""))
    if to_pot > 0.005:
        notes.append(f"{tax._de(to_pot)} € in den Quellensteuertopf")
    if from_pot > 0.005:
        notes.append(f"{tax._de(from_pot)} € Quellensteuertopf angerechnet")
    if tax.FUND_EXEMPTION.get(instrument):
        notes.append(f"{tax.FUND_EXEMPTION[instrument] * 100:.0f} % Teilfreistellung")
    if res.allowance_used:
        notes.append(f"{tax._de(res.allowance_used)} € vom Freibetrag gedeckt")
    g, q, t = round(gross, 2), round(qst, 2), round(de_tax, 2)
    return {"gross": g, "withholding": q, "tax": t, "net": round(g - q - t, 2), "reclaimable": round(gross * max(0.0, w - creditable), 2),
            "qst_pot_in": round(to_pot, 2), "qst_pot_used": round(from_pot * 0.25 / rate, 2) if rate else 0.0,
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
    sql.upsert(conn, "dividend_info",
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
              "taxed_stock_base": 0.0, "taxed_other_base": 0.0, "qst_pot": 0.0}   # Quellensteuertopf verfällt
    cache[year] = st
    return st


def plan_executions(conn: sqlite3.Connection, profile: str, end: date, today: date | None = None) -> dict[str, list]:
    """Sparplan-Ausführungen je Ticker bis `end` als (Tag, Stück, künftig?, Betrag). Vergangene zum Schlusskurs des Tages, künftige
    zum letzten Kurs (Schätzung). Leer, wenn es keine Sparpläne gibt."""
    from .web import stock
    today = today or date.today()
    out: dict[str, list] = {}
    try:
        rows = [dict(r) for r in conn.execute("SELECT * FROM savings_plans WHERE profile=? AND active=1", (profile,))]
    except sqlite3.OperationalError:
        return out
    for r in rows:
        df = data.load_prices(conn, r["ticker"])
        if df.empty:
            continue
        close = df["Close"]
        cur = universe.ensure_security(conn, r["ticker"]).get("currency") or "EUR"
        fx_now = _fx(conn, cur)
        if fx_now is None:
            continue
        last = float(close.iloc[-1]) * fx_now
        for d in stock.plan_dates(pd.Timestamp(r["start"]).date(), r["rhythm"], r["day"], end):
            if d <= today:
                px = close.asof(pd.Timestamp(d))
                try:
                    fx = data.fx_rate(conn, cur, pd.Timestamp(d)) if cur != "EUR" else 1.0
                except RuntimeError:
                    fx = fx_now
                eur_px = px * fx if px == px and px > 0 else None
            else:
                eur_px = last
            if eur_px:
                out.setdefault(r["ticker"], []).append((d, r["amount"] / eur_px, d > today, float(r["amount"])))
    return out


def held_tickers(conn: sqlite3.Connection, profile: str) -> list[str]:
    """Werte, für die Dividenden-Daten gebraucht werden: offene Long-Aktien und -ETFs plus Sparplan-ETFs."""
    out = [p["ticker"] for p in portfolio.open_positions(conn, profile)
           if p["side"] == "long" and p["instrument"] in ("aktie", "etf", "fonds")]
    try:
        out += [r["ticker"] for r in conn.execute("SELECT DISTINCT ticker FROM savings_plans WHERE profile=? AND active=1",
                                                  (profile,))]
    except sqlite3.OperationalError:
        pass
    return list(dict.fromkeys(out))


def payload(conn: sqlite3.Connection, profile: str, days: int = 365, today: date | None = None,
            plans: bool = True) -> dict:
    """Kommende Dividenden der offenen Long-Positionen (Aktien und ETFs) und, wenn `plans`, der Sparpläne (mit den
    bis zum Ex-Tag noch ausgeführten Raten), mit Brutto, Steuern und Netto in Euro."""
    ensure_schema(conn)
    today = today or date.today()
    end = today + timedelta(days=days)
    prof = portfolio.get_profile(conn, profile)
    rows, missing = [], []
    cost: dict[str, float] = {}
    for pos in portfolio.open_positions(conn, profile):
        if pos["side"] != "long" or pos["instrument"] not in ("aktie", "etf", "fonds"):
            continue
        cost[pos["ticker"]] = cost.get(pos["ticker"], 0.0) + pos["shares"] * pos["entry_price"] * pos["fx_entry"] \
            + (pos.get("entry_fee") or 0.0)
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
                         "instrument": pos["instrument"], "shares": pos["shares"], "currency": pos["currency"],
                         "source": "depot"})
    if plans:
        for ticker, execs in plan_executions(conn, profile, end, today).items():
            cost[ticker] = cost.get(ticker, 0.0) + sum(a for _, _, fut, a in execs if not fut)
            info = _load(conn, ticker)
            if info is None:
                missing.append(ticker)
                continue
            sec = universe.ensure_security(conn, ticker)
            for ev in upcoming(info, ticker, today, end):
                held = [(d, sh, fut) for d, sh, fut, _ in execs if d.isoformat() < ev["ex_date"]]
                shares = sum(sh for _, sh, _ in held)
                if shares <= 1e-9:
                    continue
                future = sum(sh for _, sh, fut in held if fut)
                # Sparplan: Aktien-ETF, Renten-/Geldmarkt-ETF ("fonds", 0 % Teilfreistellung) laut Name
                instr = rules.refine_instrument(conn, ticker, "etf", name=sec.get("name") or "")
                rows.append({**ev, "ticker": ticker, "name": sec.get("name") or ticker,
                             "instrument": instr if rules.is_fund_instrument(instr) else "etf",
                             "shares": shares, "currency": sec.get("currency") or "EUR", "source": "sparplan",
                             "future_shares": future})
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
                              prof["allowance"], prof.get("church_tax", 0.0), conn=conn))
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
    # Monate ab dem laufenden: netto, getrennt nach angekündigt und geschätzt
    months = []
    y, m = today.year, today.month
    for _ in range(max(1, min(24, round(days / 30.44)))):
        key = f"{y:04d}-{m:02d}"
        sel = [r for r in rows if r["fx_ok"] and r["pay_date"][:7] == key]
        months.append({"month": key, "net": round(sum(r["net"] for r in sel), 2),
                       "confirmed": round(sum(r["net"] for r in sel if r["confirmed"]), 2),
                       "estimated": round(sum(r["net"] for r in sel if not r["confirmed"]), 2), "count": len(sel)})
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    # Rendite auf den Einstand: Brutto der nächsten 12 Monate aus heute gehaltenen Stücken / bezahlter Einstand
    year_end = (today + timedelta(days=365)).isoformat()
    by_ticker: dict[str, dict] = {}
    for r in rows:
        if not r["fx_ok"] or r["pay_date"] > year_end:
            continue
        own = r["gross"] * (1 - (r.get("future_shares") or 0.0) / r["shares"]) if r["shares"] else 0.0
        t = by_ticker.setdefault(r["ticker"], {"ticker": r["ticker"], "name": r["name"], "gross": 0.0, "net": 0.0,
                                               "own_gross": 0.0, "count": 0})
        t["gross"] += r["gross"]
        t["net"] += r["net"]
        t["own_gross"] += own
        t["count"] += 1
    per_ticker = []
    for t in by_ticker.values():
        c = cost.get(t["ticker"])
        per_ticker.append({"ticker": t["ticker"], "name": t["name"], "gross": round(t["gross"], 2),
                           "net": round(t["net"], 2), "count": t["count"], "cost": round(c, 2) if c else None,
                           "yield_on_cost": t["own_gross"] / c * 100 if c else None})
    per_ticker.sort(key=lambda x: -x["net"])
    paying_cost = sum(cost.get(t["ticker"]) or 0.0 for t in by_ticker.values())
    all_cost = sum(cost.values())
    own_gross = sum(t["own_gross"] for t in by_ticker.values())
    year_net = sum(r["net"] for r in rows if r["fx_ok"] and r["pay_date"] <= year_end)
    return {"items": rows, "days": days, "total": total(rows), "months": months, "per_ticker": per_ticker,
            "yield_on_cost": own_gross / all_cost * 100 if all_cost else None,
            "yield_on_cost_payers": own_gross / paying_cost * 100 if paying_cost else None,
            "net_per_month": round(year_net / 12, 2), "plans_included": plans,
            "next_30": total([r for r in rows if r["pay_date"] <= (today + timedelta(days=30)).isoformat()]),
            "this_year": total([r for r in rows if r["pay_date"][:4] == str(today.year)]),
            "allowance_left": round(max(0.0, prof["allowance"] - st_now["allowance_used"]), 2),
            "general_loss_pot": round(st_now["general_loss_pot"], 2),
            "qst_pot": round(float(st_now.get("qst_pot") or 0.0), 2), "missing": missing, "hints": hints,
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


def withholding_year(conn: sqlite3.Connection, profile: str, year: int) -> dict:
    """Quellensteuer auf die gebuchten Dividenden eines Jahres: einbehalten, angerechnet, nicht anrechenbar.

    Nicht anrechenbar ist der Teil über dem DBA-Satz (z. B. Schweiz 35 % statt 15 %). Er lässt sich nur beim
    ausländischen Finanzamt zurückholen (Antrag mit Wohnsitzbescheinigung), die App rechnet ihn als verloren."""
    rows = conn.execute("SELECT ticker, instrument, gross_pnl FROM trades WHERE profile=? AND action='dividende' "
                        "AND substr(date,1,4)=?", (profile, str(year))).fetchall()
    by: dict[str, dict] = {}
    for r in rows:
        w, cred = withholding(r["ticker"], r["instrument"] or "aktie", conn)
        if not w:
            continue
        g = float(r["gross_pnl"] or 0)
        land = COUNTRY_NAMES.get(country(r["ticker"], conn), "Ausland")
        c = by.setdefault(land, {"country": land, "rate": w, "creditable": cred, "gross": 0.0, "withheld": 0.0,
                                 "credited": 0.0, "reclaimable": 0.0, "count": 0})
        c["gross"] += g
        c["withheld"] += g * w
        c["credited"] += g * cred
        c["reclaimable"] += g * max(0.0, w - cred)
        c["count"] += 1
    countries = sorted(({k: (round(v, 2) if isinstance(v, float) and k not in ("rate", "creditable") else v)
                         for k, v in c.items()} for c in by.values()), key=lambda c: -c["withheld"])
    tot = {k: round(sum(c[k] for c in by.values()), 2) for k in ("gross", "withheld", "credited", "reclaimable")}
    return {"year": year, "countries": countries, **tot}


def _fx(conn: sqlite3.Connection, currency: str) -> float | None:
    if currency == "EUR":
        return 1.0
    try:
        return data.fx_rate(conn, currency)
    except RuntimeError:
        return None


# ------------------------------------------------------------------ Kalender-Abo (iCal)

def ical_token(conn: sqlite3.Connection, profile: str, renew: bool = False) -> str:
    """Geheimer Teil der Abo-Adresse je Profil. Neu erzeugen macht die alte Adresse ungültig.
    Liegt je Kunde in user_state; ical_links ordnet das Geheimnis (als Hash) Kunde und Depot zu."""
    import secrets

    from . import kundenstand
    portfolio.get_profile(conn, profile)
    key = f"ical_token:{profile}"
    old = kundenstand.get(conn, key)
    if old and not renew:
        if not kundenstand.token_owner(conn, old):
            kundenstand.link_token(conn, old, profile)
        return old
    token = secrets.token_urlsafe(24)
    kundenstand.put(conn, key, token)
    kundenstand.link_token(conn, token, profile, old=old)
    return token


def owner_for_token(conn: sqlite3.Connection, token: str) -> tuple[str, str] | None:
    """(Kunde, Profil) zur Abo-Adresse oder None. Läuft ohne Login."""
    if not token or len(token) < 20 or len(token) > 64:
        return None
    from . import kundenstand
    return kundenstand.token_owner(conn, token)


def profile_for_token(conn: sqlite3.Connection, token: str) -> str | None:
    found = owner_for_token(conn, token)
    return found[1] if found else None


def _ics_text(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def ical(conn: sqlite3.Connection, profile: str, today: date | None = None) -> str:
    """Kalender (RFC 5545) mit Ex-Tag und Zahltag je kommender Dividende. Ohne Namen des Kunden, nur Wert und Betrag."""
    today = today or date.today()
    d = payload(conn, profile, 365, today)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//find-stocks//Dividenden//DE", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "X-WR-CALNAME:Dividenden", "X-PUBLISHED-TTL:PT12H",
             "REFRESH-INTERVAL;VALUE=DURATION:PT12H"]

    def day(v: str) -> str:
        return v.replace("-", "")

    def nxt(v: str) -> str:
        return (date.fromisoformat(v) + timedelta(days=1)).strftime("%Y%m%d")

    for r in d["items"]:
        net = f"{tax._de(r['net'])} €" if r.get("net") is not None else "Betrag offen"
        est = "" if r["confirmed"] else " (geschätzt)"
        uid_base = f"{r['ticker']}-{r['ex_date']}-{r.get('source', 'depot')}"
        desc = (f"{r['name']}: {r['shares']:.4g} Stück × {r['per_share']:g} {r['currency']}. Netto {net} nach "
                f"Quellensteuer und Steuer{est}. Schätzung, keine Steuerberatung.")
        for kind, when, title in (("zahl", r["pay_date"], f"Dividende {r['ticker']} {net}{est}"),
                                  ("ex", r["ex_date"], f"Ex-Tag {r['ticker']}{est}")):
            if when < today.isoformat():
                continue
            lines += ["BEGIN:VEVENT", f"UID:{uid_base}-{kind}@find-stocks", f"DTSTAMP:{stamp}",
                      f"DTSTART;VALUE=DATE:{day(when)}", f"DTEND;VALUE=DATE:{nxt(when)}",
                      f"SUMMARY:{_ics_text(title)}", f"DESCRIPTION:{_ics_text(desc)}", "TRANSP:TRANSPARENT",
                      "END:VEVENT"]
    lines.append("END:VCALENDAR")
    out = []
    for ln in lines:   # Zeilen über 75 Byte falten
        b = ln.encode()
        while len(b) > 75:
            cut = 75
            while (b[cut] & 0xC0) == 0x80:
                cut -= 1
            out.append(b[:cut].decode())
            b = b" " + b[cut:]
        out.append(b.decode())
    return "\r\n".join(out) + "\r\n"
