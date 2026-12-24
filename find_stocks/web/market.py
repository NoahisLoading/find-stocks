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

from .. import config, data, portfolio, risk, sectors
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


def anzeige_name(name: str | None, ticker: str) -> str:
    """Name für die Oberfläche; ist nur das Kürzel gespeichert, der Name aus der Sparplan-Liste (settings.yaml)."""
    if name and name != ticker:
        return name
    return next((e["name"] for e in config.settings().get("savings", {}).get("etfs", []) if e["ticker"] == ticker), ticker)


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
_CALC = {"returns": threading.Lock(), "risk": threading.Lock(), "sql": threading.Lock()}   # nur einer rechnet, die anderen warten


def invalidate() -> None:
    """Nach vielen neuen Schlusskursen: Renditen und Risikoklassen sofort neu rechnen statt nach 15 Minuten."""
    with _LOCK:
        _CACHE["key"] = _RCACHE["key"] = None


_SQL_CACHE: dict = {}        # Name -> (Schlüssel, Ergebnis)


def _per_price_version(conn: sqlite3.Connection, name: str, days: int, query: str) -> pd.Series:
    """Kennzahl je Aktie seit `days` Tagen (liest hunderttausende Zeilen), zwischengespeichert bis neue Kurse kommen."""
    start = (date.today() - timedelta(days=days)).isoformat()
    key = (data._prices_stamp(conn), start)
    with _CALC["sql"]:
        hit = _SQL_CACHE.get(name)
        if hit is None or hit[0] != key:
            val = pd.read_sql_query(query, conn, params=[start]).set_index("ticker").iloc[:, 0]
            hit = _SQL_CACHE[name] = (key, val)
        return hit[1]


def _turnover(conn: sqlite3.Connection) -> pd.Series:
    return _per_price_version(conn, "turnover", 30,
                              "SELECT ticker, AVG(close*volume) AS t FROM prices WHERE date>=? GROUP BY ticker")


def _highs(conn: sqlite3.Connection) -> pd.Series:
    return _per_price_version(conn, "highs", 380,
                              "SELECT ticker, MAX(high) AS hi FROM prices WHERE date>=? GROUP BY ticker")


def _returns(conn: sqlite3.Connection) -> pd.DataFrame:
    """Renditen je Aktie und Zeitraum in Prozent. 15 Minuten zwischengespeichert."""
    with _CALC["returns"]:
        return _returns_calc(conn)


def _returns_calc(conn: sqlite3.Connection) -> pd.DataFrame:
    last = data._prices_stamp(conn)[0], data.last_price_date(conn)
    with _LOCK:
        if _CACHE["key"] == last and time.time() - _CACHE["t"] < 900:
            return _CACHE["val"]
    start = (date.today() - timedelta(days=420)).isoformat()
    df = pd.read_sql_query("SELECT ticker, date, close FROM prices WHERE date>=? AND ticker NOT LIKE 'FRED:%' "
                           "AND ticker NOT LIKE 'EZB:%'", conn, params=[start],
                           parse_dates=["date"])
    if df.empty:
        return pd.DataFrame(columns=list(PERIODS))
    # Jede Reihe auf ihrem eigenen Kalender: "1T" ist der Schritt zum vorigen eigenen Handelstag, "1J" sind
    # 252 eigene Handelstage. Ein gemeinsamer Kalender (mit Devisen und Börsen anderer Länder) setzte an fremden
    # Handelstagen den Vortageskurs fort, dann war z. B. "1T" am Montag nach einem US-Feiertag 0 %.
    df = df.dropna(subset=["close"]).sort_values(["ticker", "date"])
    last_day = df["date"].max()
    df["k"] = df.groupby("ticker").cumcount(ascending=False)   # 0 = letzter eigener Handelstag
    by_k = df.pivot_table(index="ticker", columns="k", values="close", aggfunc="last")

    def back(k):
        return by_k[k] if k in by_k.columns else pd.Series(np.nan, index=by_k.index)

    lastp = back(0)
    g = df.groupby("ticker")
    before = df[df["date"] < pd.Timestamp(last_day.year, 1, 1)].groupby("ticker")["close"].last()
    jan = before.reindex(lastp.index).fillna(g["close"].first())
    out = pd.DataFrame({
        "1T": lastp / back(1) - 1, "1W": lastp / back(5) - 1, "1M": lastp / back(21) - 1, "3M": lastp / back(63) - 1,
        "YTD": lastp / jan - 1, "1J": lastp / back(252) - 1, "12-1": back(21) / back(252) - 1,
    }) * 100
    # Aktien ohne aktuellen Kurs (älter als 7 Tage) nicht zeigen
    fresh = g["date"].max() >= last_day - pd.Timedelta(days=7)
    out = out[fresh.reindex(out.index).fillna(False)]
    out.loc[:, "price"] = lastp
    out.columns.name = None
    out.index.name = None
    with _LOCK:
        _CACHE.update(t=time.time(), key=last, val=out)
    return out


_RCACHE: dict = {"t": 0.0, "key": None, "val": None}


def _risk(conn: sqlite3.Connection) -> pd.DataFrame:
    """Risikoklasse je Aktie wie im Scanner (risk.risk_class): Tagesschwankung ATR14 in % des Kurses,
    95-%-Kurslücke über ein Jahr und Börsenumsatz (20 Tage, Landeswährung). Ohne Zahlen-Termin, der hängt
    am Haltehorizont und zählt erst im Signal. 15 Minuten zwischengespeichert."""
    with _CALC["risk"]:
        return _risk_calc(conn)


def _risk_calc(conn: sqlite3.Connection) -> pd.DataFrame:
    last = data._prices_stamp(conn)[0], data.last_price_date(conn)
    with _LOCK:
        if _RCACHE["key"] == last and time.time() - _RCACHE["t"] < 900:
            return _RCACHE["val"]
    start = (date.today() - timedelta(days=420)).isoformat()
    df = pd.read_sql_query("SELECT ticker, date, open, high, low, close, volume FROM prices WHERE date>=? "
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


def _cap_eur(conn: sqlite3.Connection, m: pd.DataFrame) -> pd.Series:
    """Marktwert in Euro, damit sich Märkte vergleichen lassen. Ohne Devisenkurs der grobe Wert aus markets.APPROX_EUR."""
    fx = {**markets_mod.APPROX_EUR, **_fx_map(conn, set(m["currency"].dropna()))}
    je = pd.Series([_cap_fx(c, fx[c]) if c in fx else float("nan") for c in m["currency"]], index=m.index, dtype=float)
    return pd.to_numeric(m["market_cap"], errors="coerce") * je


def heatmap_payload(conn: sqlite3.Connection, profile: str | None, period: str = "1T", group: str = "sektor",
                    market: str = "alle", size: str = "cap") -> dict:
    period = period if period in PERIODS else "1T"
    group = group if group in GROUPS else "sektor"
    r = _returns(conn)
    m = _meta(conn, market).join(r, how="inner")
    m = m[m[period].notna()]
    own = set()
    if profile:
        try:
            own = {p["ticker"] for p in portfolio.open_positions(conn, profile)}
        except Exception:  # noqa: BLE001
            pass
    m = _one_class(conn, m)
    cap = _cap_eur(conn, m)
    med = cap.median() if cap.notna().any() else 1.0
    m["w"] = 1.0 if size == "gleich" else cap.fillna(med * 0.3).clip(lower=1)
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
        e["items"].append({"ticker": tk, "name": row["name"] or tk, "ret": round(float(row[period]), 2),
                           "w": float(row["w"]), "cap": None if pd.isna(row["market_cap"]) else float(row["market_cap"]),
                           "own": tk in own})
    out = []
    for e in groups.values():
        e["items"].sort(key=lambda x: -x["w"])
        w = sum(i["w"] for i in e["items"])
        e["w"] = w
        e["ret"] = round(sum(i["ret"] * i["w"] for i in e["items"]) / w, 2) if w else None
        e["n"] = len(e["items"])
        out.append(e)
    out.sort(key=lambda e: -e["w"])
    rets = m[period]
    return {"period": period, "period_label": PERIODS[period], "group": group, "groups": out,
            "periods": PERIODS, "group_names": GROUPS, "n": int(len(m)),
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
    same = same.assign(_cap=_cap_eur(conn, same).fillna(0)).sort_values("_cap", ascending=False)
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
    turn = _turnover(conn)
    m = m.assign(_b=m["name"].fillna("").map(_base_name), _t=turn.reindex(m.index).fillna(0).values,
                 _c=pd.to_numeric(m["market_cap"], errors="coerce").fillna(0)).sort_values(["_t", "_c"], ascending=False)
    keep = keep or set()
    return m[~(m["_b"].duplicated() & (m["_b"] != "") & ~m.index.isin(keep))]


def screener_payload(conn: sqlite3.Connection, profile: str | None, scan: dict | None) -> dict:
    """Alle Aktien des Universums mit Kennzahlen; gefiltert und sortiert wird in der App."""
    sectors.ensure_table(conn)
    m = _meta(conn, None)
    r = _returns(conn)
    m = m.join(r, how="inner")
    hi = _highs(conn).to_dict()
    own, watch = set(), set()
    if profile:
        try:
            own = {p["ticker"] for p in portfolio.open_positions(conn, profile)}
            watch = {x["ticker"] for x in conn.execute("SELECT ticker FROM watchlist WHERE profile=?", (profile,))}
        except Exception:  # noqa: BLE001
            pass
    sig = {c["ticker"]: c.get("side") for c in (scan or {}).get("cands", [])}
    rk = _risk(conn)
    # Aktiengattungen (GOOG/GOOGL) nur einmal, außer die kleinere liegt im Depot, auf der Watchlist oder hat ein Signal
    m = _one_class(conn, m, keep=own | watch | set(sig))
    fxmap = _fx_map(conn, set(m["currency"].dropna()))
    usd = fxmap.get("USD")
    rows = []
    for tk, x in m.to_dict("index").items():
        f = lambda k: None if k not in x or pd.isna(x[k]) else float(x[k])  # noqa: E731
        fx = fxmap.get(x["currency"])
        price = f("price")
        atr_pct = float(rk.at[tk, "atr_pct"]) if tk in rk.index and pd.notna(rk.at[tk, "atr_pct"]) else None
        if atr_pct is not None:
            gap = rk.at[tk, "gap_p95"]
            to = rk.at[tk, "turnover"]
            rcls = risk.risk_class(atr_pct, None if pd.isna(gap) else float(gap),
                                   float(to) * fx if pd.notna(to) and fx else None)
        else:
            rcls = None
        rows.append({
            "ticker": tk, "name": anzeige_name(x["name"], tk), "market": x["market"], "currency": x["currency"],
            "sector": x["sector"], "industry": x["industry"], "country": x["country"],
            "price": price, "price_eur": price * fx if price and fx else None,
            "cap_eur": f("market_cap") * _cap_fx(x["currency"], fx) if f("market_cap") and fx else None,
            "near_high": (price / float(hi[tk]) * 100) if price and hi.get(tk) else None,
            **{k: f(k) for k in SCREEN_COLS},
            "r1d": f("1T"), "r1w": f("1W"), "r1m": f("1M"), "r3m": f("3M"), "ytd": f("YTD"), "r1y": f("1J"), "mom": f("12-1"),
            "indices": x.get("indices") if "indices" in x else None,
            "signal": sig.get(tk), "own": tk in own, "watch": tk in watch,
            "atr_pct": atr_pct, "risk": rcls, "risk_idx": risk.CLASS_ORDER.index(rcls) if rcls else None,
        })
    upd = conn.execute("SELECT MAX(updated), SUM(CASE WHEN v>=2 THEN 1 ELSE 0 END), COUNT(*) FROM fundamentals").fetchone()
    return {"rows": rows, "fund_date": upd[0], "fund_v2": upd[1] or 0, "fund_n": upd[2] or 0,
            "sectors": sorted({r["sector"] for r in rows}), "countries": sorted({r["country"] for r in rows}),
            "eurusd": 1 / usd if usd else None, "risk_classes": risk.CLASS_ORDER}


def search_payload(conn: sqlite3.Connection, profile: str | None, scan: dict | None) -> dict:
    """Suchseite: alle Aktien (schlank, zum Durchsuchen in der App), Sparplan-ETFs und die Bereiche
    Top-Bewegungen, Meistgehandelt und Größte Werte. Alles aus der eigenen Datenbank."""
    from . import stock as _stock

    d = screener_payload(conn, profile, scan)
    turn = _turnover(conn)
    fxmap = _fx_map(conn, {r["currency"] for r in d["rows"] if r.get("currency")})
    keys = ("ticker", "name", "market", "currency", "sector", "industry", "country", "price", "price_eur", "cap_eur",
            "r1d", "r1w", "r1m", "ytd", "r1y", "indices", "signal", "own", "watch", "atr_pct", "risk", "risk_idx")
    rows = []
    for r in d["rows"]:
        x = {k: r.get(k) for k in keys}
        t = turn.get(r["ticker"])
        fx = fxmap.get(r["currency"])
        x["turnover_eur"] = float(t) * fx if t is not None and pd.notna(t) and fx else None
        x["isin"] = _stock.isin_lookup(r["ticker"])
        rows.append(x)

    r = _returns(conn)
    etfs = []
    for e in _stock.etf_list():
        tk = e.get("ticker")
        ok = tk in r.index
        etfs.append({"ticker": tk, "name": e.get("name") or tk, "isin": e.get("isin"), "ter": e.get("ter"),
                     "price": float(r.loc[tk, "price"]) if ok and pd.notna(r.loc[tk, "price"]) else None,
                     "r1d": float(r.loc[tk, "1T"]) if ok and pd.notna(r.loc[tk, "1T"]) else None,
                     "r1y": float(r.loc[tk, "1J"]) if ok and pd.notna(r.loc[tk, "1J"]) else None,
                     "currency": "EUR"})

    def top(key, n, rev=True, pred=lambda x: True):
        ok = [x for x in rows if x.get(key) is not None and pred(x)]
        return [x["ticker"] for x in sorted(ok, key=lambda x: x[key], reverse=rev)[:n]]

    by_abs = sorted([x for x in rows if x.get("r1d") is not None], key=lambda x: -abs(x["r1d"]))
    last = data.last_price_date(conn)
    return {
        "rows": rows, "etfs": etfs, "date": last, "eurusd": d.get("eurusd"),
        "movers": [x["ticker"] for x in by_abs[:12]],
        "gainers": top("r1d", 8), "losers": top("r1d", 8, rev=False),
        "popular": top("turnover_eur", 12),
        "largest_us": top("cap_eur", 5, pred=lambda x: x["market"] == "us"),
        "largest_de": top("cap_eur", 5, pred=lambda x: x["market"] == "de"),
        "sectors": d["sectors"],
    }
