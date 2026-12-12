"""Markt-Heatmap (Sektor, Branche, Land, Index; Zeitraum wählbar) und Konkurrenten-Vergleich je Aktie.

Alles aus der eigenen Datenbank: Kurse aus `prices`, Branche/Land/Marktwert aus `fundamentals`.
"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .. import data, portfolio, risk, sectors
from .. import markets as markets_mod

PERIODS = {"1T": "1 Tag", "1W": "1 Woche", "1M": "1 Monat", "3M": "3 Monate", "YTD": "seit Jahresanfang",
           "1J": "1 Jahr", "12-1": "12-1-Momentum"}
GROUPS = {"sektor": "Sektor", "branche": "Branche", "land": "Land", "index": "Index"}
COUNTRY = {"United States": "USA", "Germany": "Deutschland", "Ireland": "Irland", "Switzerland": "Schweiz",
           "Netherlands": "Niederlande", "United Kingdom": "Großbritannien", "Luxembourg": "Luxemburg",
           "Bermuda": "Bermuda", "Singapore": "Singapur", "Canada": "Kanada", "France": "Frankreich",
           "Austria": "Österreich", "China": "China", "Israel": "Israel", "Jersey": "Jersey", "Sweden": "Schweden",
           "Japan": "Japan", "Australia": "Australien", "Hong Kong": "Hongkong", "India": "Indien",
           "South Korea": "Südkorea", "Korea": "Südkorea", "Taiwan": "Taiwan", "Italy": "Italien", "Spain": "Spanien",
           "Finland": "Finnland", "Portugal": "Portugal", "Belgium": "Belgien", "Denmark": "Dänemark",
           "Norway": "Norwegen", "Macau": "Macau", "Cayman Islands": "Kaimaninseln", "Guernsey": "Guernsey",
           "Isle of Man": "Isle of Man", "New Zealand": "Neuseeland", "Mexico": "Mexiko", "Brazil": "Brasilien",
           "South Africa": "Südafrika", "Greece": "Griechenland", "Poland": "Polen", "Czech Republic": "Tschechien",
           "Philippines": "Philippinen", "Indonesia": "Indonesien", "Malaysia": "Malaysia", "Thailand": "Thailand",
           "Chile": "Chile", "Argentina": "Argentinien", "Peru": "Peru", "Colombia": "Kolumbien", "Uruguay": "Uruguay",
           "Gibraltar": "Gibraltar", "Cyprus": "Zypern", "Monaco": "Monaco", "United Arab Emirates": "VAE",
           "Panama": "Panama", "Puerto Rico": "Puerto Rico", "Bahamas": "Bahamas", "Kazakhstan": "Kasachstan",
           "Hungary": "Ungarn", "Bulgaria": "Bulgarien", "Turkey": "Türkei", "Russia": "Russland", "Malta": "Malta", "Iceland": "Island"}
INDEX = {"sp500": "S&P 500", "nasdaq100": "Nasdaq 100", "dax": "DAX", "mdax": "MDAX", "sdax": "SDAX",
         "tecdax": "TecDAX", "eurostoxx50": "Euro Stoxx 50", "fallback": "Sonstige", "sp400": "S&P 400",
         "sp600": "S&P 600", "cac40": "CAC 40", "aex": "AEX", "amx": "AMX", "ftsemib": "FTSE MIB", "ibex35": "IBEX 35",
         "omxh25": "OMX Helsinki 25", "psi": "PSI", "ftse100": "FTSE 100", "ftse250": "FTSE 250", "smi": "SMI",
         "smim": "SMIM", "omxs30": "OMX Stockholm 30", "omxc25": "OMX Kopenhagen 25", "obx": "OBX",
         "nikkei225": "Nikkei 225", "asx200": "ASX 200", "tsx60": "TSX 60", "hsi": "Hang Seng", "sti": "Straits Times",
         "hscei": "Hang Seng China Enterprises", "nifty50": "Nifty 50", "niftynext50": "Nifty Next 50",
         "kospi200": "KOSPI 200", "tw50": "Taiwan 50", "manuell": "Einzeln hinzugefügt"}

# Land nach Börsen-Endung, wenn Yahoo keines kennt (statt des Sammelnamens "Asien" oder "Europa")
SUFFIX_COUNTRY = {".HK": "Hongkong", ".SI": "Singapur", ".T": "Japan", ".AX": "Australien", ".TO": "Kanada",
                  ".L": "Großbritannien", ".SW": "Schweiz", ".ST": "Schweden", ".CO": "Dänemark", ".OL": "Norwegen",
                  ".PA": "Frankreich", ".AS": "Niederlande", ".MI": "Italien", ".MC": "Spanien", ".HE": "Finnland",
                  ".LS": "Portugal", ".BR": "Belgien", ".DE": "Deutschland", ".NS": "Indien", ".BO": "Indien",
                  ".KS": "Südkorea", ".KQ": "Südkorea", ".TW": "Taiwan", ".TWO": "Taiwan"}


def _country_fallback(ticker: str, market: str) -> str:
    t = str(ticker).upper()
    if market == "cn":
        return "China"
    for suf, land in SUFFIX_COUNTRY.items():
        if t.endswith(suf):
            return land
    return markets_mod.MARKETS[market].country if market in markets_mod.MARKETS else "USA"


_CACHE: dict = {"t": 0.0, "key": None, "val": None}
_LOCK = threading.Lock()


def _price_stamp(conn: sqlite3.Connection) -> tuple:
    """Datenbank und letzte Kurszeile identifizieren; REPLACE ändert die rowid auch am selben Datum."""
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    return path, date.today().isoformat(), *conn.execute("SELECT MAX(date), MAX(rowid) FROM prices").fetchone()


def _returns(conn: sqlite3.Connection) -> pd.DataFrame:
    """Renditen je Aktie und Zeitraum in Prozent. 15 Minuten zwischengespeichert."""
    cache_key = _price_stamp(conn)
    with _LOCK:
        if _CACHE["key"] == cache_key and time.time() - _CACHE["t"] < 900:
            return _CACHE["val"]
    start = (date.today() - timedelta(days=420)).isoformat()
    df = pd.read_sql_query("SELECT ticker, date, close FROM prices "
                           "WHERE ticker IN (SELECT ticker FROM securities) AND date>=? "
                           "AND ticker NOT LIKE 'FRED:%' AND ticker NOT LIKE 'EZB:%' ORDER BY ticker, date",
                           conn, params=[start],
                           parse_dates=["date"])
    if df.empty:
        return pd.DataFrame(columns=list(PERIODS))
    # Use each ticker's actual trading rows. Forward filling a market-wide date index makes
    # a missing quote look unchanged (0%): when only a few symbols have today's close,
    # every other symbol inherits yesterday's close as both the current and prior value.
    df = df.dropna(subset=["close"])
    by_ticker = df.groupby("ticker", sort=False)["close"]
    for n in (1, 5, 21, 63, 252):
        df[f"back_{n}"] = by_ticker.shift(n)
    latest = df.groupby("ticker", sort=False).tail(1).set_index("ticker")
    lastp = latest["close"]
    year_start = pd.Timestamp(date.today().year, 1, 1)
    ytd_base = (df[df["date"] < year_start].groupby("ticker", sort=False).tail(1)
                .set_index("ticker")["close"].reindex(latest.index))
    out = pd.DataFrame({
        "1T": lastp / latest["back_1"] - 1, "1W": lastp / latest["back_5"] - 1,
        "1M": lastp / latest["back_21"] - 1, "3M": lastp / latest["back_63"] - 1,
        "YTD": lastp / ytd_base - 1, "1J": lastp / latest["back_252"] - 1,
        "12-1": latest["back_21"] / latest["back_252"] - 1,
    }) * 100
    # Frische je Aktie gegen heute prüfen. Ein alter Kurs darf weder als aktueller Preis noch
    # als heutige Rendite erscheinen, auch wenn gerade alle gespeicherten Kurse alt sind.
    today = date.today()
    fresh = latest["date"].map(lambda d: not data.quote_is_stale(d.date(), today))
    out.loc[~fresh.reindex(out.index).fillna(False), list(PERIODS)] = np.nan
    out.loc[:, "price"] = lastp.where(fresh)
    out.loc[:, "price_date"] = latest["date"].dt.strftime("%Y-%m-%d")
    out.loc[:, "price_stale"] = ~fresh
    with _LOCK:
        _CACHE.update(t=time.time(), key=cache_key, val=out)
    return out


_RCACHE: dict = {"t": 0.0, "key": None, "val": None}


def _risk(conn: sqlite3.Connection) -> pd.DataFrame:
    """Risikoklasse je Aktie wie im Scanner (risk.risk_class): Tagesschwankung ATR14 in % des Kurses,
    95-%-Kurslücke über ein Jahr und Börsenumsatz (20 Tage, Landeswährung). Ohne Zahlen-Termin, der hängt
    am Haltehorizont und zählt erst im Signal. 15 Minuten zwischengespeichert."""
    last = _price_stamp(conn)
    with _LOCK:
        if _RCACHE["key"] == last and time.time() - _RCACHE["t"] < 900:
            return _RCACHE["val"]
    start = (date.today() - timedelta(days=420)).isoformat()
    df = pd.read_sql_query("SELECT ticker, date, open, high, low, close, volume FROM prices "
                           "WHERE ticker IN (SELECT ticker FROM securities) AND date>=? "
                           "AND ticker NOT LIKE 'FRED:%' AND ticker NOT LIKE 'EZB:%'", conn, params=[start])
    if df.empty:
        return pd.DataFrame(columns=["atr_pct", "gap_p95", "turnover"])
    pv = {k: df.pivot_table(index="date", columns="ticker", values=k).sort_index() for k in ("open", "high", "low", "close", "volume")}
    c, pc = pv["close"], pv["close"].shift(1)
    tr = np.maximum(pv["high"] - pv["low"], np.maximum((pv["high"] - pc).abs(), (pv["low"] - pc).abs()))
    atr = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    gaps = (pv["open"] / pc - 1).abs().tail(252)
    out = pd.DataFrame({
        "atr_pct": (atr / c).ffill().iloc[-1] * 100,
        "gap_p95": gaps.quantile(0.95).where(gaps.notna().sum() >= 120) * 100,
        "turnover": (c * pv["volume"]).tail(20).mean(),
    })
    with _LOCK:
        _RCACHE.update(t=time.time(), key=last, val=out)
    return out


def _meta(conn: sqlite3.Connection, market: str | None) -> pd.DataFrame:
    sec = pd.read_sql_query("SELECT ticker, name, market, currency, sector, indices FROM securities", conn)
    fund = pd.DataFrame(list(sectors.load(conn).values()))
    if fund.empty:
        fund = pd.DataFrame(columns=["ticker", "sector", "industry", "country", "market_cap", "forward_pe",
                                     "gross_margin", "roe"])
    m = sec.merge(fund.drop(columns=["sector"], errors="ignore").rename(columns={}), on="ticker", how="left",
                  suffixes=("", "_f"))
    fs = {r["ticker"]: r.get("sector") for r in sectors.load(conn).values()}
    m["sector"] = [sectors.normalize(fs.get(t) or s) or "Unbekannt" for t, s in zip(m["ticker"], m["sector"])]
    m["industry"] = m["industry"].fillna("").replace("", "Unbekannt")
    m["country"] = [COUNTRY.get(c, c) if isinstance(c, str) and c else _country_fallback(tk, mk)
                    for tk, c, mk in zip(m["ticker"], m["country"], m["market"])]
    # Zeitkritische Kennzahlen nach 30 Tagen ohne bestätigte Aktualisierung nicht mehr als aktuell ausgeben.
    if "updated" in m:
        cutoff = (date.today() - timedelta(days=30)).isoformat()
        stale = m["updated"].isna() | (m["updated"].astype(str) < cutoff)
        m["fundamentals_stale"] = stale
        for col in ("market_cap", "forward_pe", "trailing_pe", "revenue_growth", "earnings_growth",
                    "gross_margin", "profit_margin", "operating_margin", "roe", "dividend_yield",
                    "payout_ratio", "debt_to_equity", "free_cashflow", "ev_to_ebitda", "beta", "price_to_book"):
            if col in m:
                m.loc[stale, col] = np.nan
        m["fundamentals_date"] = m["updated"]
    else:
        m["fundamentals_stale"] = True
        m["fundamentals_date"] = None
    m = m[m["indices"].notna() & ~m["indices"].astype(str).isin(["", "ausgeschieden"])]   # Sparplan-ETFs u. Ä. nicht mitzählen
    if market in markets_mod.MARKETS:
        m = m[m["market"] == market]
    return m.set_index("ticker")


def _base_name(n: str) -> str:
    n = re.sub(r"\(?\b(Class|Klasse|Series)\s+[A-Z]\b\)?|\b(Vz|Vorzug\w*|St|Stamm\w*|Pref\w*)\b\.?", "", n or "", flags=re.I)
    n = re.sub(r"\b(Inc|Corp|Corporation|AG|SE|plc|Ltd|Co|KGaA|N\.V)\b\.?|[,&]", " ", n, flags=re.I)
    return re.sub(r"\s+", " ", n).strip().lower()


def _fx_map(conn: sqlite3.Connection, currencies) -> dict[str, float]:
    """Euro je Einheit für alle Währungen der Liste (fehlt ein Devisenkurs, bleibt die Währung ohne Euro-Wert)."""
    out = {"EUR": 1.0}
    for c in currencies:
        if c and c not in out:
            try:
                out[c] = data.fx_rate(conn, c)
            except RuntimeError:
                pass
    return out


def _cap_fx(currency: str, fx: float) -> float:
    """Yahoo führt den Börsenwert Londoner Aktien in Pfund, den Kurs aber in Pence."""
    return fx * 100.0 if currency == "GBp" else fx


def heatmap_payload(conn: sqlite3.Connection, profile: str | None, period: str = "1T", group: str = "sektor",
                    market: str = "alle", size: str = "cap") -> dict:
    period = period if period in PERIODS else "1T"
    group = group if group in GROUPS else "sektor"
    r = _returns(conn)
    m = _meta(conn, market).join(r, how="left")
    total = len(m)
    valid = m[period].notna()
    own = set()
    if profile:
        try:
            own = {p["ticker"] for p in portfolio.open_positions(conn, profile)}
        except Exception:  # noqa: BLE001
            pass
    cap = m["market_cap"].astype(float)
    # Ein unbekannter Marktwert bekommt nur ein minimales Platzhaltergewicht, nie eine erfundene Schätzung.
    m["w"] = 1.0 if size == "gleich" else cap.fillna(1.0).clip(lower=1)
    rows = []
    if group == "index":
        for tk, row in m.iterrows():
            for ix in str(row["indices"]).split(","):
                rows.append((INDEX.get(ix, ix), tk, row))
    else:
        col = {"sektor": "sector", "branche": "industry", "land": "country"}[group]
        rows = [(row[col], tk, row) for tk, row in m.iterrows()]
        if group == "branche":
            # Branchen mit weniger als 3 Aktien sind Rauschen: je Sektor, notfalls gesamt, zu "Sonstige" bündeln
            cnt = pd.Series([g for g, _, _ in rows]).value_counts()
            rows = [(g if cnt[g] >= 3 else f"Sonstige {row['sector']}", tk, row) for g, tk, row in rows]
            cnt = pd.Series([g for g, _, _ in rows]).value_counts()
            rows = [(g if cnt[g] >= 3 else "Sonstige", tk, row) for g, tk, row in rows]
    groups: dict[str, dict] = {}
    for g, tk, row in rows:
        e = groups.setdefault(g, {"name": g, "items": []})
        value = row[period]
        e["items"].append({"ticker": tk, "name": row["name"] or tk,
                           "ret": None if pd.isna(value) else round(float(value), 2),
                           "w": float(row["w"]), "cap": None if pd.isna(row["market_cap"]) else float(row["market_cap"]),
                           "own": tk in own, "price_date": row.get("price_date"),
                           "price_stale": bool(row.get("price_stale", True)),
                           "fundamentals_stale": bool(row.get("fundamentals_stale", True))})
    out = []
    for e in groups.values():
        e["items"].sort(key=lambda x: -x["w"])
        valid_items = [i for i in e["items"] if i["ret"] is not None]
        w = sum(i["w"] for i in e["items"])
        valid_w = sum(i["w"] for i in valid_items)
        e["w"] = w
        e["ret"] = round(sum(i["ret"] * i["w"] for i in valid_items) / valid_w, 2) if valid_w else None
        e["n"] = len(e["items"])
        e["with_data"] = len(valid_items)
        out.append(e)
    out.sort(key=lambda e: -e["w"])
    rets = m.loc[valid, period]
    return {"period": period, "period_label": PERIODS[period], "group": group, "groups": out,
            "periods": PERIODS, "group_names": GROUPS, "n": total, "with_data": int(valid.sum()),
            "without_data": int(total - valid.sum()),
            "up": int((rets > 0).sum()), "down": int((rets < 0).sum()),
            "median": None if rets.empty else round(float(rets.median()), 2),
            "has_cap": bool(m["market_cap"].notna().any()), "has_industry": bool((m["industry"] != "Unbekannt").any())}


def peers_payload(conn: sqlite3.Connection, ticker: str, n: int = 8) -> dict:
    """Konkurrenten: gleiche Branche (sonst gleicher Sektor) im eigenen Universum, nach Marktwert."""
    m = _meta(conn, None).join(_returns(conn), how="left")
    if ticker not in m.index:
        return {"ticker": ticker, "basis": None, "rows": []}
    me = m.loc[ticker]
    basis, same = "Branche", m[(m["industry"] == me["industry"]) & (me["industry"] != "Unbekannt")]
    if len(same) < 3:
        basis, same = "Sektor", m[m["sector"] == me["sector"]]
    same = same.assign(_cap=pd.to_numeric(same["market_cap"], errors="coerce").fillna(0)).sort_values("_cap", ascending=False)
    pick = [t for t in same.index if t != ticker][: n - 1]
    rows = []
    for tk in [ticker] + pick:
        r = m.loc[tk]
        f = lambda k: None if k not in r or pd.isna(r[k]) else float(r[k])  # noqa: E731
        rows.append({"ticker": tk, "name": r["name"] or tk, "self": tk == ticker, "currency": r["currency"],
                     "cap": f("market_cap"), "pe": f("forward_pe"), "margin": f("gross_margin"), "roe": f("roe"),
                     "m1": f("1M"), "ytd": f("YTD"), "y1": f("1J")})
    return {"ticker": ticker, "basis": basis,
            "group": me["industry"] if basis == "Branche" else me["sector"], "rows": rows}


SCREEN_COLS = ("market_cap", "trailing_pe", "forward_pe", "revenue_growth", "earnings_growth", "gross_margin",
               "profit_margin", "operating_margin", "roe", "dividend_yield", "payout_ratio", "debt_to_equity",
               "free_cashflow", "ev_to_ebitda", "beta", "price_to_book")


def _one_class(conn: sqlite3.Connection, m: pd.DataFrame, keep: set | None = None) -> pd.DataFrame:
    """Mehrere Aktiengattungen einer Firma (GOOG/GOOGL, FOX/FOXA, NWS/NWSA) nur einmal: die mit dem höchsten
    Börsenumsatz der letzten 30 Tage (liquideste), Marktwert als Ersatz. Gattungen in `keep` bleiben immer."""
    start = (date.today() - timedelta(days=30)).isoformat()
    turn = pd.read_sql_query("SELECT ticker, AVG(close*volume) AS t FROM prices "
                             "WHERE ticker IN (SELECT ticker FROM securities) AND date>=? GROUP BY ticker",
                             conn, params=[start]).set_index("ticker")["t"]
    m = m.assign(_b=m["name"].fillna("").map(_base_name), _t=turn.reindex(m.index).fillna(0).values,
                 _c=pd.to_numeric(m["market_cap"], errors="coerce").fillna(0)).sort_values(["_t", "_c"], ascending=False)
    keep = keep or set()
    return m[~(m["_b"].duplicated() & (m["_b"] != "") & ~m.index.isin(keep))]


def screener_payload(conn: sqlite3.Connection, profile: str | None, scan: dict | None) -> dict:
    """Alle Aktien des Universums mit Kennzahlen; gefiltert und sortiert wird in der App."""
    from .. import data as _data

    sectors.ensure_table(conn)
    m = _meta(conn, None)
    r = _returns(conn)
    m = m.join(r, how="left")
    universe_n = len(m)
    start = (date.today() - timedelta(days=380)).isoformat()
    hi = pd.read_sql_query("SELECT ticker, MAX(high) AS hi FROM prices "
                           "WHERE ticker IN (SELECT ticker FROM securities) AND date>=? GROUP BY ticker", conn,
                           params=[start]).set_index("ticker")["hi"]
    own, watch = set(), set()
    if profile:
        try:
            own = {p["ticker"] for p in portfolio.open_positions(conn, profile)}
            watch = {x["ticker"] for x in conn.execute("SELECT ticker FROM watchlist WHERE profile=?", (profile,))}
        except Exception:  # noqa: BLE001
            pass
    sig = {c["ticker"]: c.get("side") for c in (scan or {}).get("cands", [])}
    rk = _risk(conn)
    fxmap = _fx_map(conn, set(m["currency"].dropna()))
    usd = fxmap.get("USD")
    rows = []
    for tk, x in m.iterrows():
        f = lambda k: None if k not in x or pd.isna(x[k]) else float(x[k])  # noqa: E731
        fx = fxmap.get(x["currency"])
        price = f("price")
        has_fresh_price = price is not None
        atr_pct = float(rk.at[tk, "atr_pct"]) if has_fresh_price and tk in rk.index and pd.notna(rk.at[tk, "atr_pct"]) else None
        if atr_pct is not None:
            gap = rk.at[tk, "gap_p95"]
            to = rk.at[tk, "turnover"]
            rcls = risk.risk_class(atr_pct, None if pd.isna(gap) else float(gap),
                                   float(to) * fx if pd.notna(to) and fx else None)
        else:
            rcls = None
        rows.append({
            "ticker": tk, "name": x["name"] or tk, "market": x["market"], "currency": x["currency"],
            "sector": x["sector"], "industry": x["industry"], "country": x["country"],
            "price": price, "price_eur": price * fx if price and fx else None,
            "price_date": x.get("price_date"), "price_stale": bool(x.get("price_stale", True)),
            "fundamentals_date": x.get("fundamentals_date"),
            "fundamentals_stale": bool(x.get("fundamentals_stale", True)),
            "cap_eur": f("market_cap") * _cap_fx(x["currency"], fx) if f("market_cap") and fx else None,
            "near_high": (price / float(hi[tk]) * 100) if price and tk in hi.index and hi[tk] else None,
            **{k: f(k) for k in SCREEN_COLS},
            "r1d": f("1T"), "r1w": f("1W"), "r1m": f("1M"), "r3m": f("3M"), "ytd": f("YTD"), "r1y": f("1J"), "mom": f("12-1"),
            "indices": x.get("indices") if "indices" in x else None,
            "signal": sig.get(tk), "own": tk in own, "watch": tk in watch,
            "atr_pct": atr_pct, "risk": rcls, "risk_idx": risk.CLASS_ORDER.index(rcls) if rcls else None,
        })
    upd = conn.execute("SELECT MAX(f.updated), SUM(CASE WHEN f.v>=2 THEN 1 ELSE 0 END), COUNT(s.ticker) "
                       "FROM securities s LEFT JOIN fundamentals f USING(ticker) "
                       "WHERE IFNULL(s.indices,'') NOT IN ('','ausgeschieden')").fetchone()
    price_count = sum(r["price"] is not None for r in rows)
    fund_cutoff = (date.today() - timedelta(days=30)).isoformat()
    fund_fresh = conn.execute("SELECT COUNT(*) FROM fundamentals f JOIN securities s USING(ticker) "
                              "WHERE f.v>=2 AND f.updated>=? AND IFNULL(s.indices,'') NOT IN ('','ausgeschieden')",
                              (fund_cutoff,)).fetchone()[0]
    return {"rows": rows, "universe_n": universe_n, "price_count": price_count, "fund_fresh": fund_fresh,
            "missing_price_count": universe_n - price_count,
            "fund_date": upd[0], "fund_v2": upd[1] or 0, "fund_n": upd[2] or 0,
            "sectors": sorted({r["sector"] for r in rows}), "countries": sorted({r["country"] for r in rows}),
            "eurusd": 1 / usd if usd else None, "risk_classes": risk.CLASS_ORDER}


def search_payload(conn: sqlite3.Connection, profile: str | None, scan: dict | None) -> dict:
    """Suchseite: alle Aktien (schlank, zum Durchsuchen in der App), Sparplan-ETFs und die Bereiche
    Top-Bewegungen, Meistgehandelt und Größte Werte. Alles aus der eigenen Datenbank."""
    from . import stock as _stock

    d = screener_payload(conn, profile, scan)
    start = (date.today() - timedelta(days=30)).isoformat()
    turn = pd.read_sql_query("SELECT ticker, AVG(close*volume) AS t FROM prices "
                             "WHERE ticker IN (SELECT ticker FROM securities) AND date>=? GROUP BY ticker",
                             conn, params=[start]).set_index("ticker")["t"]
    fxmap = _fx_map(conn, {r["currency"] for r in d["rows"] if r.get("currency")})
    keys = ("ticker", "name", "market", "currency", "sector", "industry", "country", "price", "price_eur", "cap_eur",
            "r1d", "r1w", "r1m", "ytd", "r1y", "indices", "signal", "own", "watch", "atr_pct", "risk", "risk_idx",
            "price_date", "price_stale")
    rows = []
    for r in d["rows"]:
        x = {k: r.get(k) for k in keys}
        t = turn.get(r["ticker"])
        fx = fxmap.get(r["currency"])
        x["turnover_eur"] = float(t) * fx if x["price"] is not None and t is not None and pd.notna(t) and fx else None
        x["isin"] = _stock.isin_lookup(r["ticker"])
        rows.append(x)

    r = _returns(conn)
    etfs = []
    for e in _stock.etf_list():
        tk = e.get("ticker")
        ok = tk in r.index
        price = float(r.loc[tk, "price"]) if ok and pd.notna(r.loc[tk, "price"]) else None
        r1d = float(r.loc[tk, "1T"]) if ok and pd.notna(r.loc[tk, "1T"]) else None
        r1y = float(r.loc[tk, "1J"]) if ok and pd.notna(r.loc[tk, "1J"]) else None
        if not ok:
            # ETFs der Sparplanliste sind nicht zwingend Mitglieder des Aktienuniversums.
            px = data.load_prices(conn, tk, (date.today() - timedelta(days=420)).isoformat())
            if len(px) >= 2 and not data.quote_is_stale(px.index[-1].date(), date.today()):
                close = px["Close"].dropna()
                if len(close) >= 2:
                    price = float(close.iloc[-1])
                    r1d = float((close.iloc[-1] / close.iloc[-2] - 1) * 100)
                    if len(close) >= 253:
                        r1y = float((close.iloc[-1] / close.iloc[-253] - 1) * 100)
        etfs.append({"ticker": tk, "name": e.get("name") or tk, "isin": e.get("isin"), "ter": e.get("ter"),
                     "price": price, "r1d": r1d, "r1y": r1y,
                     "currency": "EUR"})

    def top(key, n, rev=True, pred=lambda x: True):
        ok = [x for x in rows if x.get(key) is not None and pred(x)]
        return [x["ticker"] for x in sorted(ok, key=lambda x: x[key], reverse=rev)[:n]]

    by_abs = sorted([x for x in rows if x.get("r1d") is not None], key=lambda x: -abs(x["r1d"]))
    last = data.last_price_date(conn)
    return {
        "rows": rows, "etfs": etfs, "date": last, "eurusd": d.get("eurusd"),
        "universe_n": d["universe_n"], "price_count": d["price_count"],
        "missing_price_count": d["missing_price_count"], "fund_fresh": d["fund_fresh"], "fund_n": d["fund_n"],
        "movers": [x["ticker"] for x in by_abs[:12]],
        "gainers": top("r1d", 8), "losers": top("r1d", 8, rev=False),
        "popular": top("turnover_eur", 12),
        "largest_us": top("cap_eur", 5, pred=lambda x: x["market"] == "us"),
        "largest_de": top("cap_eur", 5, pred=lambda x: x["market"] == "de"),
        "sectors": d["sectors"],
    }
