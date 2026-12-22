"""Aktien-Steckbrief (Statistiken, Kennungen, Finanzen) und ETF-Sparpläne für die App.

Quelle: Yahoo Finance über yfinance (kostenlos, Kurse verzögert). Antworten werden zwischengespeichert,
damit die App schnell bleibt und Yahoo nicht bei jedem Öffnen gefragt wird.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from .. import config, data, news, portfolio, universe
from .. import sql

CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS json_cache (key TEXT PRIMARY KEY, fetched TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS savings_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT, profile TEXT NOT NULL, name TEXT NOT NULL, isin TEXT, ticker TEXT NOT NULL,
    amount REAL NOT NULL, rhythm TEXT NOT NULL, day INTEGER NOT NULL DEFAULT 1, start TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL
);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(CACHE_SCHEMA)


def cached(conn: sqlite3.Connection, key: str, max_age_h: float, fn):
    row = conn.execute("SELECT fetched, body FROM json_cache WHERE key=?", (key,)).fetchone()
    if row and datetime.fromisoformat(row["fetched"]) > datetime.now() - timedelta(hours=max_age_h):
        return json.loads(row["body"])
    try:
        val = fn()
    except Exception:  # noqa: BLE001  (Yahoo nicht erreichbar: alten Stand zeigen)
        if row:
            return json.loads(row["body"])
        raise
    sql.upsert(conn, "json_cache",
                 (key, datetime.now().isoformat(timespec="seconds"), json.dumps(val, default=_json_default)))
    conn.commit()
    return val


def _json_default(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, (pd.Timestamp, date)):
        return o.isoformat()
    return str(o)


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def wkn_from_isin(isin: str | None) -> str | None:
    """Deutsche ISINs enthalten die WKN: DE000 + WKN (6) + Prüfziffer, z. B. DE0007030009 -> 703000."""
    if isin and len(isin) == 12 and isin.startswith("DE000"):
        return isin[5:11]
    if isin and len(isin) == 12 and isin.startswith("DE"):
        return isin[5:11]
    return None


# ------------------------------------------------------------------ Steckbrief

def _valid_isin(v) -> bool:
    import re
    return isinstance(v, str) and re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", v) is not None


_ISIN_FILE: dict = {"mtime": None, "map": {}}


def isin_lookup(ticker: str) -> str | None:
    """ISIN aus ~/.find_stocks/isin.json. Format wie tr_availability.json des alten Screeners
    ({"tickers": {"SAP.DE": {"isin": "DE0007164600"}}}) oder einfach {"SAP.DE": "DE0007164600"}."""
    f = config.home_dir() / "isin.json"
    try:
        mt = f.stat().st_mtime
    except OSError:
        mt = None
    if mt is not None and _ISIN_FILE["mtime"] != mt:
        raw = json.loads(f.read_text())
        raw = raw.get("tickers", raw)
        _ISIN_FILE.update(mtime=mt, map={k: (v.get("isin") if isinstance(v, dict) else v) for k, v in raw.items()})
    v = _ISIN_FILE["map"].get(ticker)
    if not _valid_isin(v):   # Auslandswerte: ISIN aus dem Trade-Republic-Abgleich (tr_stocks.json)
        from .. import tr_universe
        v = (((tr_universe._load() or {}).get("tickers") or {}).get(ticker) or {}).get("isin")
    return v if _valid_isin(v) else None


def _yf_profile(ticker: str) -> dict:
    import yfinance as yf

    t = yf.Ticker(ticker)
    info = t.info or {}
    isin = None
    try:
        isin = t.isin if t.isin and t.isin != "-" else None
    except Exception:  # noqa: BLE001
        pass
    keys = ["longName", "shortName", "currency", "open", "previousClose", "dayHigh", "dayLow", "fiftyTwoWeekHigh",
            "fiftyTwoWeekLow", "marketCap", "enterpriseValue", "trailingPE", "forwardPE", "trailingEps", "forwardEps",
            "dividendYield", "dividendRate", "beta", "bid", "ask", "sector", "industry", "country", "fullTimeEmployees",
            "website", "longBusinessSummary", "exchange", "quoteType", "totalRevenue", "profitMargins",
            "targetMeanPrice", "targetLowPrice", "targetHighPrice", "recommendationKey", "numberOfAnalystOpinions"]
    out = {k: info.get(k) for k in keys}
    out["isin"] = isin
    try:
        out["ratings"] = ratings_split(t.recommendations)
    except Exception:  # noqa: BLE001
        out["ratings"] = None
    return out


def ratings_split(df) -> dict | None:
    """Analysten-Urteile des laufenden Monats (Yahoo, Zeile period "0m"): Anzahl Kaufen (inkl. starker Kauf),
    Halten und Verkaufen (inkl. starker Verkauf). Meinung Dritter, von der App nicht geprüft."""
    if df is None or getattr(df, "empty", True):
        return None
    r = df[df["period"] == "0m"] if "period" in df else df.head(1)
    if r.empty:
        r = df.head(1)
    r = r.iloc[0]
    g = lambda k: int(_num(r.get(k)) or 0)  # noqa: E731
    out = {"buy": g("strongBuy") + g("buy"), "hold": g("hold"), "sell": g("sell") + g("strongSell")}
    return out if sum(out.values()) else None


def profile_payload(conn: sqlite3.Connection, ticker: str) -> dict:
    ensure_schema(conn)
    sec = universe.ensure_security(conn, ticker)
    try:
        p = cached(conn, f"profile:{ticker}", 12, lambda: _yf_profile(ticker))
    except Exception:  # noqa: BLE001
        p = {}
    # Kurse aus der eigenen Datenbank als Grundlage (gleich für alle Aktien, auch ohne Yahoo-Info)
    df = data.load_prices(conn, ticker, (date.today() - timedelta(days=365 * 5 + 20)).isoformat())
    last = {}
    if len(df) >= 2:
        y = df.iloc[-252:]
        last = {"open": float(df["Open"].iloc[-1]), "previousClose": float(df["Close"].iloc[-2]),
                "dayHigh": float(df["High"].iloc[-1]), "dayLow": float(df["Low"].iloc[-1]),
                "fiftyTwoWeekHigh": float(y["High"].max()), "fiftyTwoWeekLow": float(y["Low"].min()),
                "close": float(df["Close"].iloc[-1]), "date": df.index[-1].strftime("%Y-%m-%d")}
    stats = {k: _num(last.get(k) if last.get(k) is not None else p.get(k)) for k in
             ("open", "previousClose", "dayHigh", "dayLow", "fiftyTwoWeekHigh", "fiftyTwoWeekLow")}
    dy = _num(p.get("dividendYield"))
    if dy is not None and dy > 1:   # yfinance liefert je nach Version 0,005 oder 0,5 (Prozent)
        dy = dy / 100
    bid, ask = _num(p.get("bid")), _num(p.get("ask"))
    spread = (ask - bid) / ((ask + bid) / 2) * 100 if bid and ask and ask >= bid > 0 else None
    # Geprüfte Liste zuerst: Yahoos .isin liefert bei Euro-Börsen oft eine fremde ISIN (LVMH -> CA…, ASML -> AR…)
    isin = isin_lookup(ticker) or (p.get("isin") if _valid_isin(p.get("isin")) else None)
    return {
        "ticker": ticker, "name": p.get("longName") or p.get("shortName") or sec.get("name") or ticker,
        "currency": p.get("currency") or sec["currency"], "close": last.get("close"), "date": last.get("date"),
        **stats,
        "marketCap": _num(p.get("marketCap")), "enterpriseValue": _num(p.get("enterpriseValue")),
        "trailingPE": _num(p.get("trailingPE")), "forwardPE": _num(p.get("forwardPE")),
        "trailingEps": _num(p.get("trailingEps")), "dividendYield": dy, "beta": _num(p.get("beta")),
        "bid": bid, "ask": ask, "spread_pct": spread,
        "isin": isin, "wkn": wkn_from_isin(isin), "symbol": ticker.split(".")[0],
        "sector": p.get("sector") or sec.get("sector"), "industry": p.get("industry"), "country": p.get("country"),
        "employees": _num(p.get("fullTimeEmployees")), "website": p.get("website"),
        "summary": (p.get("longBusinessSummary") or "")[:600],
        "target": _num(p.get("targetMeanPrice")), "analysts": _num(p.get("numberOfAnalystOpinions")),
        "target_low": _num(p.get("targetLowPrice")), "target_high": _num(p.get("targetHighPrice")),
        "ratings": p.get("ratings"),
        "recommendation": p.get("recommendationKey"),
        "earnings": news.next_earnings(conn, ticker),
        "verlauf": price_history_stats(df),
    }


def price_history_stats(df: pd.DataFrame) -> dict:
    """Kursentwicklung aus den eigenen Tageskursen: Veränderung 1 M / seit 1.1. / 1, 3, 5 J in %, größter
    Rückgang vom Hoch im letzten Jahr (Schlusskurse) und Volumen des letzten Tags gegen den Schnitt der 30 Tage
    davor. Zeiträume ohne genug Kurse bleiben leer (None), statt mit einem kürzeren Zeitraum zu rechnen."""
    if df is None or len(df) < 2:
        return {}
    c = df["Close"].dropna()
    if len(c) < 2:
        return {}
    end, last = c.index[-1], float(c.iloc[-1])

    def since(start) -> float | None:
        base = c[c.index <= start]
        if base.empty or c.index[0] > start - pd.Timedelta(days=7):   # Historie reicht nicht bis dorthin
            return None
        b = float(base.iloc[-1])
        return round((last / b - 1) * 100, 2) if b > 0 else None

    out = {"m1": since(end - pd.DateOffset(months=1)),
           "ytd": since(pd.Timestamp(end.year, 1, 1) - pd.Timedelta(days=1)),
           "y1": since(end - pd.DateOffset(years=1)), "y3": since(end - pd.DateOffset(years=3)),
           "y5": since(end - pd.DateOffset(years=5))}
    y = c[c.index > end - pd.DateOffset(years=1)]
    out["max_dd_1y"] = round(float((y / y.cummax() - 1).min()) * 100, 2) if len(y) >= 20 else None
    v = df["Volume"].dropna() if "Volume" in df else pd.Series(dtype=float)
    avg = float(v.iloc[-31:-1].mean()) if len(v) >= 31 else 0.0
    out["vol_rel"] = round(float(v.iloc[-1]) / avg, 2) if avg > 0 else None
    return out


_ROWS = [
    ("revenue", "Umsatz", ("Total Revenue", "Operating Revenue")),
    ("gross", "Bruttogewinn", ("Gross Profit",)),
    ("operating", "Operatives Ergebnis", ("Operating Income", "EBIT")),
    ("net", "Nettogewinn", ("Net Income", "Net Income Common Stockholders")),
    ("eps", "Gewinn je Aktie", ("Diluted EPS", "Basic EPS")),
]
_CF = [("fcf", "Free Cashflow", ("Free Cash Flow",))]
_BS = [("debt", "Schulden", ("Total Debt",)), ("cash", "Cash", ("Cash And Cash Equivalents",
                                                                  "Cash Cash Equivalents And Short Term Investments"))]


def _pick(df: pd.DataFrame | None, names: tuple[str, ...]) -> dict:
    if df is None or df.empty:
        return {}
    for n in names:
        if n in df.index:
            s = df.loc[n]
            return {pd.Timestamp(c).strftime("%Y-%m-%d"): _num(v) for c, v in s.items()}
    return {}


def _yf_financials(ticker: str, period: str) -> dict:
    import yfinance as yf

    t = yf.Ticker(ticker)
    q = period == "quarter"
    inc = t.quarterly_income_stmt if q else t.income_stmt
    cf = t.quarterly_cashflow if q else t.cashflow
    bs = t.quarterly_balance_sheet if q else t.balance_sheet
    rows = {}
    for key, _label, names in _ROWS:
        rows[key] = _pick(inc, names)
    for key, _label, names in _CF:
        rows[key] = _pick(cf, names)
    for key, _label, names in _BS:
        rows[key] = _pick(bs, names)
    surprises = []
    try:
        ed = t.earnings_dates
        if ed is not None and not ed.empty:
            ed = ed.dropna(subset=["Reported EPS"]).head(4)
            for d, r in ed.iterrows():
                surprises.append({"date": pd.Timestamp(d).strftime("%Y-%m-%d"), "estimate": _num(r.get("EPS Estimate")),
                                  "actual": _num(r.get("Reported EPS")), "surprise_pct": _num(r.get("Surprise(%)"))})
    except Exception:  # noqa: BLE001
        pass
    try:   # Berichtswährung weicht oft von der Handelswährung ab (Hongkong-Listings berichten in Renminbi)
        fin_ccy = (t.info or {}).get("financialCurrency")
    except Exception:  # noqa: BLE001
        fin_ccy = None
    return {"rows": rows, "surprises": surprises, "currency": fin_ccy}


def financials_payload(conn: sqlite3.Connection, ticker: str, period: str = "year") -> dict:
    ensure_schema(conn)
    period = "quarter" if period == "quarter" else "year"
    try:
        raw = cached(conn, f"fin2:{period}:{ticker}", 24 * 3, lambda: _yf_financials(ticker, period))
    except Exception:  # noqa: BLE001  Quelle nicht erreichbar und nichts im Zwischenspeicher
        return {"ticker": ticker, "period": period, "dates": [], "rows": [], "currency": None, "surprises": [],
                "unavailable": "Finanzdaten gerade nicht erreichbar, bitte später noch einmal öffnen."}
    dates = sorted({d for r in raw["rows"].values() for d in r}, reverse=True)[: (5 if period == "quarter" else 4)]
    dates = sorted(dates)
    labels = {k: lbl for k, lbl, _ in _ROWS + _CF + _BS}
    table = []
    for key in labels:
        vals = [raw["rows"].get(key, {}).get(d) for d in dates]
        if all(v is None for v in vals):
            continue
        table.append({"key": key, "label": labels[key], "values": vals})
    rev = next((r["values"] for r in table if r["key"] == "revenue"), None)
    net = next((r["values"] for r in table if r["key"] == "net"), None)
    if rev:
        growth = [None] + [((b / a - 1) * 100 if a and b else None) for a, b in zip(rev, rev[1:])]
        table.insert(1, {"key": "growth", "label": "Wachstum", "values": growth, "pct": True})
        if net:
            table.append({"key": "margin", "label": "Nettomarge", "pct": True,
                          "values": [(n / r * 100 if n is not None and r else None) for n, r in zip(net, rev)]})
    sec = universe.ensure_security(conn, ticker)
    return {"ticker": ticker, "period": period, "dates": dates, "rows": table, "currency": raw.get("currency") or ("GBP" if sec["currency"] == "GBp" else sec["currency"]),
            "surprises": raw.get("surprises", [])}


# ------------------------------------------------------------------ Sparpläne

RHYTHMS = {"woechentlich": "wöchentlich", "zweiwoechentlich": "alle 2 Wochen", "monatlich": "monatlich",
           "vierteljaehrlich": "vierteljährlich"}


def plan_dates(start: date, rhythm: str, day: int, until: date) -> list[date]:
    """Ausführungstage eines Sparplans von start bis until (Wochenenden und Börsenfeiertage auf den nächsten Handelstag)."""
    out: list[date] = []
    if rhythm in ("woechentlich", "zweiwoechentlich"):
        step = 7 if rhythm == "woechentlich" else 14
        d = start
        while d <= until:
            out.append(d)
            d += timedelta(days=step)
    else:
        months = 1 if rhythm == "monatlich" else 3
        y, m = start.year, start.month
        while True:
            last = (pd.Timestamp(y, m, 1) + pd.offsets.MonthEnd(0)).day
            d = date(y, m, min(max(1, day), last))
            if d > until:
                break
            if d >= start:
                out.append(d)
            m += months
            while m > 12:
                m -= 12
                y += 1
    return [w for w in map(_workday, out) if w <= until]


def market_holidays(year: int) -> set[date]:
    """Feste Handelsfreie Tage an Xetra/Frankfurt (Deutsche Börse): Neujahr, Karfreitag, Ostermontag, 1. Mai,
    Heiligabend, 1. und 2. Weihnachtstag, Silvester. Pfingstmontag und 3. Oktober sind Handelstage."""
    from dateutil.easter import easter
    e = easter(year)
    return {date(year, 1, 1), e - timedelta(days=2), e + timedelta(days=1), date(year, 5, 1),
            date(year, 12, 24), date(year, 12, 25), date(year, 12, 26), date(year, 12, 31)}


def _workday(d: date) -> date:
    while d.weekday() >= 5 or d in market_holidays(d.year):
        d += timedelta(days=1)
    return d


def plan_add(conn: sqlite3.Connection, profile: str, b: dict) -> dict:
    ensure_schema(conn)
    portfolio.get_profile(conn, profile)
    ticker = (b.get("ticker") or "").strip().upper()
    etf = next((e for e in etf_list() if e["isin"] == (b.get("isin") or "").strip().upper() or e["ticker"] == ticker), None)
    if etf:
        ticker = ticker or etf["ticker"]
    if not ticker:
        raise ValueError("Bitte ETF aus der Liste wählen oder Yahoo-Kürzel angeben (z. B. EUNL.DE).")
    rhythm = b.get("rhythm", "monatlich")
    if rhythm not in RHYTHMS:
        raise ValueError("Rhythmus unbekannt")
    amount = portfolio.parse_amount(b.get("amount"), "Betrag")
    if amount <= 0:
        raise ValueError("Betrag muss größer als 0 sein")
    universe.ensure_security(conn, ticker)
    if data.load_prices(conn, ticker).empty:
        data.update(conn, [ticker], years=20, log=lambda *_: None)
        if data.load_prices(conn, ticker).empty:
            raise ValueError(f"Keine Kurse für {ticker} gefunden. Kürzel wie bei Yahoo schreiben, z. B. EUNL.DE.")
    start = b.get("start") or date.today().isoformat()
    conn.execute("INSERT INTO savings_plans (profile, name, isin, ticker, amount, rhythm, day, start, created) "
                 "VALUES (?,?,?,?,?,?,?,?,?)",
                 (profile, b.get("name") or (etf["name"] if etf else ticker), (b.get("isin") or (etf or {}).get("isin")),
                  ticker, amount, rhythm, int(b.get("day") or pd.Timestamp(start).day), start,
                  datetime.now().isoformat(timespec="seconds")))
    conn.commit()
    return {"ok": True}


def plan_remove(conn: sqlite3.Connection, profile: str, plan_id: int) -> dict:
    ensure_schema(conn)
    conn.execute("DELETE FROM savings_plans WHERE id=? AND profile=?", (plan_id, profile))
    conn.commit()
    return {"ok": True}


def _projection(monthly: float, years: int = 10, mu: float = 0.065, sigma: float = 0.16) -> dict:
    """Hochrechnung mit Spanne: lognormal, 10./50./90. Perzentil je Jahr (grobe Näherung, keine Garantie).

    mu = 6,5 % ist eine Rendite nach Steuern, dieselbe Annahme wie kernplan.FALLBACK_CORE (App-Text sagt das)."""
    out = {"years": list(range(0, years + 1)), "paid": [], "p10": [], "p50": [], "p90": []}
    rng = np.random.default_rng(7)
    n = 2000
    vals = np.zeros(n)
    mm, ms = mu / 12 - sigma ** 2 / 24, sigma / math.sqrt(12)
    out["paid"].append(0.0)
    for k in ("p10", "p50", "p90"):
        out[k].append(0.0)
    for y in range(1, years + 1):
        for _ in range(12):
            vals = (vals + monthly) * np.exp(rng.normal(mm, ms, n))
        out["paid"].append(monthly * 12 * y)
        out["p10"].append(float(np.percentile(vals, 10)))
        out["p50"].append(float(np.percentile(vals, 50)))
        out["p90"].append(float(np.percentile(vals, 90)))
    return out


def plans_payload(conn: sqlite3.Connection, profile: str) -> dict:
    ensure_schema(conn)
    today = date.today()
    from .. import tax, vergleich
    plans = []
    total_paid = total_value = monthly = vap_total = 0.0
    basis = vergleich.basiszins(today.year) / 100
    jan1 = pd.Timestamp(today.year, 1, 1)
    for r in conn.execute("SELECT * FROM savings_plans WHERE profile=? AND active=1 ORDER BY id", (profile,)):
        r = dict(r)
        start = pd.Timestamp(r["start"]).date()
        done = plan_dates(start, r["rhythm"], r["day"], today)
        nxt = plan_dates(start, r["rhythm"], r["day"], today + timedelta(days=100))
        nxt = [d for d in nxt if d > today or (d == today and not done)]
        df = data.load_prices(conn, r["ticker"])
        close = df["Close"] if not df.empty else pd.Series(dtype=float)
        fx_now = data.fx_rate(conn, universe.ensure_security(conn, r["ticker"])["currency"])
        shares = paid = units = 0.0
        runs = []   # einzelne Ausführungen für die Zeitleiste unter Depot › Aktivität
        for d in done:
            px = close.asof(pd.Timestamp(d)) if len(close) else np.nan
            if px == px and px > 0:
                fx = data.fx_rate(conn, universe.ensure_security(conn, r["ticker"])["currency"], pd.Timestamp(d))
                shares += r["amount"] / (px * fx)
                paid += r["amount"]
                runs.append({"date": d.isoformat(), "amount": r["amount"], "shares": r["amount"] / (px * fx)})
                # Anteile für die Vorabpauschale: im laufenden Jahr gekaufte je vollem Monat vor dem Kauf 1/12 weniger
                units += r["amount"] / (px * fx) * (1.0 if d.year < today.year else (13 - d.month) / 12)
        value = shares * float(close.iloc[-1]) * fx_now if len(close) and shares else 0.0
        before = close[close.index < jan1] if len(close) else close
        if units and len(before):
            # je Anteil: min(Kurs 1.1. × Basiszins × 0,7; Wertzuwachs seit 1.1.)
            p0 = float(before.iloc[-1]) * data.fx_rate(conn, universe.ensure_security(conn, r["ticker"])["currency"], jan1)
            p1 = float(close.iloc[-1]) * fx_now
            vap_total += units * max(0.0, min(p0 * basis * 0.7, p1 - p0))
        per_month = r["amount"] * {"woechentlich": 52 / 12, "zweiwoechentlich": 26 / 12, "monatlich": 1,
                                   "vierteljaehrlich": 1 / 3}[r["rhythm"]]
        monthly += per_month
        total_paid += paid
        total_value += value
        plans.append({**r, "rhythm_label": RHYTHMS[r["rhythm"]], "executions": len(done), "paid": paid,
                      "value": value, "shares": shares, "gain_pct": (value / paid - 1) * 100 if paid else None,
                      "next": nxt[0].isoformat() if nxt else None, "per_month": per_month, "runs": runs[-24:],
                      "price": float(close.iloc[-1]) if len(close) else None})
    # Vorabpauschale grob (thesaurierende Aktien-ETFs): Wert 1.1. × Basiszins × 0,7, höchstens der Wertzuwachs seit
    # 1.1., davon 70 % steuerpflichtig (Teilfreistellung)
    vap = vap_total * (1 - tax.FUND_EXEMPTION["etf"])
    return {"plans": plans, "monthly": monthly, "paid": total_paid, "value": total_value,
            "gain_pct": (total_value / total_paid - 1) * 100 if total_paid else None,
            "projection": _projection(monthly) if monthly else None,
            "vorabpauschale_taxable": vap, "basiszins_pct": basis * 100,
            "note": "Werte geschätzt: Ausführung zum Schlusskurs am Ausführungstag angenommen. Der echte Sparplan "
                    "läuft bei deinem Broker; Abweichungen durch Kurs zur Ausführungszeit und Bruchstücke."}


def etf_list() -> list[dict]:
    return config.settings().get("savings", {}).get("etfs", [])


def plan_reminders(conn: sqlite3.Connection, profile: str, add_alert) -> int:
    """Tageslauf: Hinweis am Vortag einer Ausführung (damit genug Geld auf dem Verrechnungskonto ist)."""
    n = 0
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    for p in plans_payload(conn, profile)["plans"]:
        if p["next"] == tomorrow:
            add_alert(conn, "sparplan", f"Sparplan morgen: {p['name']}",
                      f"{p['amount']:.2f} € ({p['rhythm_label']}). Genug Geld auf dem Verrechnungskonto?".replace(".", ","),
                      "info", profile, p["ticker"])
            n += 1
    return n
