"""Szenario aus der eigenen Kursgeschichte: Was wäre mit dieser Stückzahl in N Monaten passiert?

Keine Prognose. Gerechnet wird jeder bisherige Zeitraum gleicher Länge (Start an jedem Handelstag), in Euro
(Kurse dividendenbereinigt, Fremdwährung mit dem Devisenkurs des jeweiligen Tages), optional mit einem festen
Stop: Fällt das Tagestief unter den Stop, endet der Zeitraum dort, bei einer Kurslücke zum Eröffnungskurs.
Für den schlechten, mittleren und guten Fall (10 %, 50 %, 90 % der Zeiträume) rechnet die App Gebühren des
Brokers, den geschätzten Spread und die Steuer mit dem heutigen Steuerstand des Profils (Freibetrag, Verlusttöpfe).
Daneben: der Welt-ETF in denselben Zeiträumen und wie oft die Aktie ihn geschlagen hat.

Überlappende Zeiträume sind nicht unabhängig: aus 6 Jahren gibt es bei 3 Monaten rund 1.400 Zeiträume, aber nur
etwa 24 ohne Überschneidung. Die App zeigt beide Zahlen.
"""
from __future__ import annotations

import math
import sqlite3
from datetime import date

import numpy as np
import pandas as pd

from .. import data, fees, portfolio, rules, tax, universe, vergleich

MONTHS = (1, 3, 6, 12)
DAYS_PER_MONTH = 21
MIN_WINDOWS = 120   # weniger Zeiträume: keine Aussage


def _eur_frame(conn: sqlite3.Connection, ticker: str, currency: str) -> pd.DataFrame:
    df = data.load_prices(conn, ticker)
    if df.empty:
        return df
    df = df[["Open", "High", "Low", "Close", "Volume"]].astype(float)
    if currency in ("EUR", "", None):
        return df.dropna(subset=["Close"])
    fx = data.fx_series(conn, currency)
    if fx.empty:
        return pd.DataFrame()
    f = fx.reindex(df.index, method="ffill")
    for c in ("Open", "High", "Low", "Close"):
        df[c] = df[c] / f
    return df.dropna(subset=["Close"])


def window_returns(df: pd.DataFrame, n: int, stop_pct: float | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Rendite je Startag über n Handelstage (Kauf zum Schluss am Starttag). Mit stop_pct (z. B. 8 für 8 %):
    Ausstieg am ersten Tag, dessen Tief den Stop erreicht, zum Stop oder tieferen Eröffnungskurs.
    Gibt (Renditen, Stop ausgelöst ja/nein) zurück."""
    c = df["Close"].to_numpy()
    lo = df["Low"].fillna(df["Close"]).to_numpy()
    op = df["Open"].fillna(df["Close"]).to_numpy()
    m = len(c) - n
    if m <= 0:
        return np.array([]), np.array([], dtype=bool)
    end = c[n:] / c[:m] - 1
    hit = np.zeros(m, dtype=bool)
    if not stop_pct:
        return end, hit
    out = end.copy()
    s = stop_pct / 100
    for t in range(m):
        level = c[t] * (1 - s)
        seg = lo[t + 1:t + n + 1] <= level
        if seg.any():
            j = t + 1 + int(np.argmax(seg))
            out[t] = min(op[j], level) / c[t] - 1
            hit[t] = True
    return out, hit


def _costs(fm: fees.FeeModel, value: float, ret: float, spread_pct: float) -> float:
    sell = max(value * (1 + ret), 0.0)
    return fm.order_fee(value) + fm.order_fee(sell) + value * spread_pct / 100


def payload(conn: sqlite3.Connection, profile: str, ticker: str, months: int = 3, shares: float | None = None,
            amount: float | None = None, stop_pct: float | None = None) -> dict:
    months = int(months) if int(months) in MONTHS else 3
    stop_pct = float(stop_pct) if stop_pct not in (None, "", 0) else None
    if stop_pct is not None and not 0.5 <= stop_pct <= 60:
        raise ValueError("Stop zwischen 0,5 und 60 % unter Kaufkurs angeben.")
    sec = universe.ensure_security(conn, ticker)
    prof = portfolio.get_profile(conn, profile)
    fm = fees.model(prof["broker"], prof["tariff"])
    df = _eur_frame(conn, ticker, sec.get("currency") or "EUR")
    n = months * DAYS_PER_MONTH
    base = {"ticker": ticker, "months": months, "stop_pct": stop_pct}
    if df.empty or len(df) < n + MIN_WINDOWS:
        return {**base, "leer": True, "hinweis": "Zu wenig Kursgeschichte für diesen Zeitraum."}
    px = float(df["Close"].iloc[-1])
    if amount:
        sh = float(amount) / px
        if not fm.fractional:
            sh = math.floor(sh)
    else:
        sh = float(shares or 0)
    if sh <= 0:
        return {**base, "leer": True, "price": px,
                "hinweis": "Betrag reicht nicht für eine ganze Aktie." if amount else "Stückzahl oder Betrag angeben."}
    value = sh * px

    rets, hit = window_returns(df, n, stop_pct)
    plain, _ = window_returns(df, n, None)
    turnover = float((df["Close"] * df["Volume"]).iloc[-20:].mean())   # Close schon in Euro (_eur_frame)
    sp = fees.spread_pct(turnover, sec.get("market") or "de")
    year = date.today().year
    instrument = rules.instrument_of(ticker, sec.get("name"))   # ETF: Teilfreistellung, allgemeiner Topf

    def case(q: float) -> dict:
        r = float(np.quantile(rets, q))
        gross = value * r
        cost = _costs(fm, value, r, sp)
        net = gross - cost
        t = tax.estimate(conn, prof, year, tax.taxable_part(net, instrument), instrument == "aktie")
        return {"pct": round(r * 100, 2), "gross": round(gross, 2), "costs": round(cost, 2),
                "tax": round(t.tax, 2) + 0.0, "net": round(net - t.tax, 2)}

    # Welt-ETF in denselben Zeiträumen (Euro, Ausschüttungen eingerechnet)
    etf, segs = vergleich.etf_series(conn)
    etf_out = None
    if not etf.empty:
        e = etf.reindex(df.index, method="ffill").to_numpy()
        er = e[n:] / e[:len(e) - n] - 1
        ok = np.isfinite(er)
        if ok.sum() >= MIN_WINDOWS:
            etf_out = {"name": vergleich.label(segs), "median_pct": round(float(np.median(er[ok])) * 100, 2),
                       "p10_pct": round(float(np.quantile(er[ok], 0.1)) * 100, 2),
                       "p90_pct": round(float(np.quantile(er[ok], 0.9)) * 100, 2),
                       "beat_share": round(float((rets[ok] > er[ok]).mean()) * 100, 1), "windows": int(ok.sum())}
    years = (df.index[-1] - df.index[0]).days / 365.25
    return {**base, "price": round(px, 4), "shares": sh, "value": round(value, 2),
            "fractional": fm.fractional, "broker": fm.name, "spread_pct": round(sp, 3),
            "from": df.index[0].strftime("%Y-%m-%d"), "to": df.index[-1].strftime("%Y-%m-%d"),
            "years": round(years, 1), "windows": int(len(rets)), "independent": int(years * 12 // months),
            "bad": case(0.10), "mid": case(0.50), "good": case(0.90),
            "pos_share": round(float((rets > 0).mean()) * 100, 1),
            "worst_pct": round(float(rets.min()) * 100, 2), "best_pct": round(float(rets.max()) * 100, 2),
            "stop_share": round(float(hit.mean()) * 100, 1) if stop_pct else None,
            "median_ohne_stop_pct": round(float(np.median(plain)) * 100, 2) if stop_pct else None,
            "etf": etf_out}
