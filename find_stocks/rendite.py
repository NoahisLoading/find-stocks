"""Rendite-Kennzahlen des Depots: zeitgewichtete Rendite (TTWROR) und interner Zinsfuß (IZF), je Zeitraum.

Bewertet wird alles, was dem Kunden gehört: Profil (Cash plus offene Positionen) und die Sparpläne. Der Depotwert
wird Börsentag für Börsentag aus den Buchungen nachgerechnet, mit Schlusskursen in Euro (gleiche Rechnung wie die
Entwicklung im Kern-Plan). Geldflüsse von außen sind Startkapital, Ein- und Auszahlungen (Tabelle `deposits`,
negative Beträge = Auszahlung) und Sparraten. Dividenden, gezahlte Steuern und Gebühren bleiben im Depot und wirken
auf die Rendite.

- TTWROR: Tagesrenditen r_t = (V_t − F_t) / V_{t−1} − 1, Geldfluss F_t zum Tagesende gebucht; über den Zeitraum
  verkettet. Misst, wie gut die Anlagen liefen, unabhängig davon, wann wie viel Geld kam. Kommt an einem Tag mehr
  Geld dazu, als vorher da war, zählt es ab Tagesbeginn: r_t = V_t / (V_{t−1} + F_t) − 1. Sonst stünden Gebühren
  und Tagesergebnis des neuen Geldes im Verhältnis zum kleinen alten Bestand (4.000 € Startkapital auf 50 € Sparplan).
- IZF: Zinssatz, bei dem Anfangswert, alle Zahlungen und Endwert zusammen null ergeben (tagesgenau, Act/365).
  Misst, was das eingezahlte Geld tatsächlich verdient hat.
- ETF-Schatten: jeder Geldfluss am selben Tag in den Welt-ETF (Kaufgebühr und Spread wie im ETF-Vergleich),
  Auszahlungen aus ihm. Ohne Steuer beim Verkauf.
Nur Auswertung des eigenen Depots, keine Empfehlung.
"""
from __future__ import annotations

import math
import sqlite3
from datetime import date

import numpy as np
import pandas as pd

from . import data, portfolio, tax

MIN_DAYS = 5


# ------------------------------------------------------------------ Kennzahlen

def ttwror(values: pd.Series, flows: pd.Series) -> float | None:
    """Verkettete Tagesrenditen über die ganze Reihe; erster Tag ist der Ausgangswert."""
    if len(values) < 2:
        return None
    v = values.to_numpy(dtype=float)
    f = flows.reindex(values.index, fill_value=0.0).to_numpy(dtype=float)
    growth = 1.0
    for i in range(1, len(v)):
        if f[i] > max(v[i - 1], 1e-9):   # großer Zufluss: ab Tagesbeginn
            growth *= v[i] / (v[i - 1] + f[i])
        elif v[i - 1] > 1e-9:
            growth *= (v[i] - f[i]) / v[i - 1]
    return growth - 1


def _xnpv(rate: float, amounts: list[float], years: list[float]) -> float:
    return sum(a / (1 + rate) ** t for a, t in zip(amounts, years))


def xirr(cashflows: list[tuple[pd.Timestamp, float]], unit_days: float = 365.0) -> float | None:
    """Zins je `unit_days` Tage zu Zahlungen aus Sicht des Anlegers (Einzahlung negativ, Endwert positiv).

    Standard ist der Jahreszins. Newton-Verfahren, sonst Bisektion."""
    cfs = [(pd.Timestamp(d), float(a)) for d, a in cashflows if abs(a) > 1e-9]
    if len(cfs) < 2 or all(a > 0 for _, a in cfs) or all(a < 0 for _, a in cfs):
        return None
    t0 = min(d for d, _ in cfs)
    years = [(d - t0).days / unit_days for d, _ in cfs]
    amounts = [a for _, a in cfs]
    if max(years) <= 0:
        return None
    rate = 0.05
    for _ in range(50):
        f = _xnpv(rate, amounts, years)
        df = sum(-t * a / (1 + rate) ** (t + 1) for a, t in zip(amounts, years))
        if df == 0 or not math.isfinite(df):
            break
        nxt = rate - f / df
        if not math.isfinite(nxt) or nxt <= -0.9999:
            break
        if abs(nxt - rate) < 1e-10:
            return nxt
        rate = nxt
    lo, hi = -0.9999, 10.0
    flo, fhi = _xnpv(lo, amounts, years), _xnpv(hi, amounts, years)
    if flo * fhi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = _xnpv(mid, amounts, years)
        if abs(fm) < 1e-7:
            return mid
        if flo * fm < 0:
            hi = mid
        else:
            lo, flo = mid, fm
    return (lo + hi) / 2


def window(values: pd.Series, flows: pd.Series, start: pd.Timestamp, end: pd.Timestamp) -> dict | None:
    """TTWROR und IZF zwischen zwei Börsentagen. Beginnt die Reihe nach `start`, gilt ihr erster Tag."""
    v = values[(values.index >= start) & (values.index <= end)]
    if len(v) < 2:
        return None
    a, b = v.index[0], v.index[-1]
    f = flows.reindex(values.index, fill_value=0.0)
    inner = f[(f.index > a) & (f.index <= b)]
    first = values.index[0] == a
    base = float(v.iloc[0])
    if base <= 1e-9 and not len(inner[inner != 0]):
        return None
    tw = ttwror(v, f)
    cfs = [(a, -base)] + [(d, -x) for d, x in inner.items() if x] + [(b, float(v.iloc[-1]))]
    days = (b - a).days
    # Zins für den ganzen Zeitraum lösen; aufs Jahr hochgerechnet erst ab einem Jahr (sonst übertreibt es)
    per = xirr(cfs, unit_days=max(days, 1))
    paid = float(inner.sum()) + (base if first else 0.0)
    gain = float(v.iloc[-1]) - base - float(inner.sum())
    return {"start": a.date().isoformat(), "end": b.date().isoformat(), "days": days,
            "ttwror": tw, "irr_period": per,
            "irr_pa": (1 + per) ** (365.0 / days) - 1 if per is not None and per > -1 and days >= 365 else None,
            "gain": gain, "flows": float(inner.sum()), "paid_in": paid,
            "value_start": base, "value_end": float(v.iloc[-1])}


# ------------------------------------------------------------------ Depotwert Tag für Tag

def _close_eur(conn: sqlite3.Connection, ticker: str, cache: dict) -> pd.Series:
    if ticker not in cache:
        from .web import kernplan
        cache[ticker] = kernplan._close_eur(conn, ticker)
    return cache[ticker]


def funding(conn: sqlite3.Connection, prof: dict) -> tuple[pd.Timestamp, list[tuple[pd.Timestamp, float]]]:
    """Startkapital am ersten Tag plus Ein-/Auszahlungen. Startkapital = Kapital − Summe der Einzahlungen."""
    from . import wochenbericht
    start = pd.Timestamp(str(prof["created"])[:10])
    first = conn.execute("SELECT MIN(date) AS d FROM trades WHERE profile=?", (prof["name"],)).fetchone()["d"]
    if first:
        start = min(start, pd.Timestamp(str(first)[:10]))
    deps = [(pd.Timestamp(str(d)[:10]), float(a)) for d, a in wochenbericht.deposits(conn, prof["name"])]
    if deps:
        start = min(start, min(d for d, _ in deps))
    initial = float(prof["capital"]) - sum(a for _, a in deps)
    return start, [(start, initial), *deps]


def _plan_buys(conn: sqlite3.Connection, profile: str, today: date, cache: dict) -> list[tuple[pd.Timestamp, str, float, float]]:
    """Sparplan-Ausführungen (Tag, Ticker, Stück, Betrag) zum Schlusskurs, wie im Kern-Plan."""
    from .web import stock
    out = []
    try:
        rows = list(conn.execute("SELECT * FROM savings_plans WHERE profile=? AND active=1", (profile,)))
    except sqlite3.OperationalError:
        return out
    for r in rows:
        close = _close_eur(conn, r["ticker"], cache)
        if close.empty:
            continue
        for d in stock.plan_dates(pd.Timestamp(r["start"]).date(), r["rhythm"], r["day"], today):
            px = close.asof(pd.Timestamp(d))
            if px == px and px > 0:
                out.append((pd.Timestamp(d), r["ticker"], r["amount"] / px, float(r["amount"])))
    return out


def daily(conn: sqlite3.Connection, prof: dict, today: date | None = None) -> pd.DataFrame:
    """Börsentage mit Depotwert `value` (Profil + Sparpläne) und Geldfluss `flow` von außen (zum Tagesende)."""
    today = today or date.today()
    cache: dict[str, pd.Series] = {}
    start, fund = funding(conn, prof)
    plans = _plan_buys(conn, prof["name"], today, cache)
    if plans:
        start = min(start, min(d for d, *_ in plans))
    end = pd.Timestamp(today)
    if start > end:
        return pd.DataFrame(columns=["value", "flow"])
    grid = pd.bdate_range(start, end)
    if not len(grid):
        return pd.DataFrame(columns=["value", "flow"])

    def slot(d: pd.Timestamp) -> int:   # Buchung am Wochenende zählt am nächsten Börsentag
        return min(int(grid.searchsorted(pd.Timestamp(d).normalize())), len(grid) - 1)

    flow = np.zeros(len(grid))
    cash_delta = np.zeros(len(grid))
    for d, a in fund:
        flow[slot(d)] += a
        cash_delta[slot(d)] += a
    from . import corporate
    trs = corporate.split_adjust(conn, [dict(r) for r in conn.execute(
        "SELECT * FROM trades WHERE profile=? ORDER BY date, id", (prof["name"],))])
    pos = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM positions WHERE profile=?", (prof["name"],))}
    share_delta: dict[int, np.ndarray] = {}
    for tr in trs:
        i = slot(pd.Timestamp(str(tr["date"])[:10]))
        if tr["action"] in ("dividende", "zinsen"):
            cash_delta[i] += tr["net_pnl"] or 0.0
            continue
        p = pos.get(tr["position_id"]) or {"fx_entry": 1.0, "currency": "EUR", "entry_price": tr["price"]}
        fx_in = float(p.get("fx_entry") or 1.0)
        arr = share_delta.setdefault(tr["position_id"], np.zeros(len(grid)))
        if tr["action"] == "kauf":
            cash_delta[i] -= tr["shares"] * tr["price"] * fx_in + (tr["fee"] or 0)
            arr[i] += tr["shares"]
        elif tr["action"] == "verkauf":
            if tr["side"] == "long":
                try:
                    fx = data.fx_rate(conn, p.get("currency") or "EUR", pd.Timestamp(str(tr["date"])[:10]))
                except RuntimeError:
                    fx = fx_in
                back = tr["shares"] * tr["price"] * fx - (tr["fee"] or 0)
            else:
                back = tr["shares"] * p["entry_price"] * fx_in + (tr["gross_pnl"] or 0) - (tr["fee"] or 0)
            cash_delta[i] += back - (tr["tax"] or 0)
            arr[i] -= tr["shares"]
    value = np.cumsum(cash_delta)
    for pid, arr in share_delta.items():
        held = np.cumsum(arr)
        if pid not in pos or not np.any(held > 1e-9):
            continue
        p = pos[pid]
        entry = p["entry_price"] * p["fx_entry"]
        c = _close_eur(conn, p["ticker"], cache)
        px = c.reindex(grid, method="ffill").to_numpy(dtype=float) if len(c) else np.full(len(grid), np.nan)
        px = np.where(np.isfinite(px), px, entry)
        if p["side"] != "long":
            # Short (über Zertifikat, vereinfacht): Einsatz + (Einstand − Kurs) je Stück, nicht unter 0
            px = np.maximum(0.0, 2 * entry - px)
        value += np.where(held > 1e-9, held, 0.0) * px
    # Sparpläne: Rate fließt von außen zu und wird sofort angelegt
    by_ticker: dict[str, np.ndarray] = {}
    for d, ticker, sh, amount in plans:
        i = slot(d)
        flow[i] += amount
        by_ticker.setdefault(ticker, np.zeros(len(grid)))[i] += sh
    for ticker, arr in by_ticker.items():
        c = _close_eur(conn, ticker, cache).reindex(grid, method="ffill").to_numpy(dtype=float)
        value += np.cumsum(arr) * np.where(np.isfinite(c), c, 0.0)
    return pd.DataFrame({"value": value, "flow": flow}, index=grid)


def shadow(flows: pd.Series, etf: pd.Series, fee: float = 0.0, spread_pct: float = 0.0) -> pd.Series:
    """Jeder Geldfluss am selben Tag in den ETF (Auszahlung verkauft Anteile). Wert je Tag."""
    px = etf.reindex(flows.index, method="ffill")
    if px.isna().all():
        return pd.Series(np.nan, index=flows.index)
    px = px.bfill()
    units, cash = 0.0, 0.0
    out = np.zeros(len(flows))
    for i, (f, p) in enumerate(zip(flows.to_numpy(dtype=float), px.to_numpy(dtype=float))):
        if f > 0:
            units += max(f - fee, 0.0) * (1 - spread_pct / 200) / p
        elif f < 0:
            need = -f / (p * (1 - spread_pct / 200))
            if need > units:
                cash -= (need - units) * p
                need = units
            units -= need
        out[i] = units * p + cash
    return pd.Series(out, index=flows.index)


# ------------------------------------------------------------------ Ein- und Auszahlungen buchen

def book_cash_flow(conn: sqlite3.Connection, profile: str, amount: float, on: str | None = None,
                   source: str = "von Hand") -> dict:
    """Einzahlung (positiv) oder Auszahlung (negativ) im Profil: Cash und Kapital ändern sich, Rendite bleibt gleich."""
    prof = portfolio.get_profile(conn, profile)
    try:
        amount = round(float(amount), 2)
    except (TypeError, ValueError):
        raise portfolio.ProfileError("Betrag ungültig") from None
    if not math.isfinite(amount) or amount == 0 or abs(amount) > 10_000_000:
        raise portfolio.ProfileError("Betrag ungültig")
    day = on or date.today().isoformat()
    try:
        d = date.fromisoformat(day)
    except ValueError:
        raise portfolio.ProfileError("Datum ungültig") from None
    if d > date.today():
        raise portfolio.ProfileError("Datum liegt in der Zukunft")
    if amount < 0 and -amount > float(prof["cash"]) + 0.005:
        raise portfolio.ProfileError(f"Nur {tax._de(prof['cash'])} € Cash im Profil. Erst verkaufen, dann auszahlen.")
    conn.execute("UPDATE profiles SET capital=capital+?, cash=cash+? WHERE name=?", (amount, amount, profile))
    conn.execute("INSERT INTO deposits (profile, date, amount, source) VALUES (?,?,?,?)",
                 (profile, d.isoformat(), amount, (source or "von Hand")[:40]))
    conn.commit()
    p = portfolio.get_profile(conn, profile)
    return {"amount": amount, "date": d.isoformat(), "cash": p["cash"], "capital": p["capital"]}


def cash_flows(conn: sqlite3.Connection, profile: str, limit: int = 50) -> list[dict]:
    # Ohne SQLite-Zeilennummer (Postgres kennt sie nicht, ctid ist keine Einfüge-Reihenfolge): am selben Tag fest nach Betrag
    # und Quelle sortiert
    return [{"date": r["date"], "amount": r["amount"], "source": r["source"]} for r in conn.execute(
        "SELECT date, amount, source FROM deposits WHERE profile=? ORDER BY date DESC, amount DESC, source LIMIT ?",
        (profile, limit))]


# ------------------------------------------------------------------ Ansicht

PERIODS = [("1m", "1 Monat", pd.DateOffset(months=1)), ("3m", "3 Monate", pd.DateOffset(months=3)),
           ("ytd", "seit Jahresbeginn", None), ("1j", "1 Jahr", pd.DateOffset(years=1)),
           ("3j", "3 Jahre", pd.DateOffset(years=3)), ("start", "seit Start", None)]


def payload(conn: sqlite3.Connection, profile: str, today: date | None = None) -> dict:
    from . import vergleich
    prof = portfolio.get_profile(conn, profile)
    df = daily(conn, prof, today)
    if len(df) < 2:
        return {"periods": [], "years": [], "series": None, "flows": cash_flows(conn, profile),
                "note": "Noch zu wenig Verlauf für Rendite-Kennzahlen."}
    cfg = vergleich.settings()
    etf, segs = vergleich.etf_series(conn)
    sh = shadow(df["flow"], etf, cfg["kauf_gebuehr"], cfg["spread_pct"]) if not etf.empty else None
    if sh is not None and sh.isna().all():
        sh = None
    end = df.index[-1]
    first = df.index[0]

    def both(a: pd.Timestamp, b: pd.Timestamp) -> dict | None:
        w = window(df["value"], df["flow"], a, b)
        if not w:
            return None
        if sh is not None:
            s = window(sh, df["flow"], a, b)
            w["etf"] = {k: s[k] for k in ("ttwror", "irr_pa", "irr_period", "gain", "value_end")} if s else None
        return w

    periods = []
    for key, label, off in PERIODS:
        if key == "start":
            a = first
        elif key == "ytd":
            a = df.index[df.index < pd.Timestamp(end.year, 1, 1)]
            a = a[-1] if len(a) else first
        else:
            a = end - off
            if a < first:
                continue
            prev = df.index[df.index <= a]
            a = prev[-1] if len(prev) else first
        if (end - a).days < MIN_DAYS and key != "start":
            continue
        w = both(a, end)
        if w:
            periods.append({"key": key, "label": label, **w})
    years = []
    for y in range(first.year, end.year + 1):
        before = df.index[df.index < pd.Timestamp(y, 1, 1)]
        a = before[-1] if len(before) else first
        inside = df.index[df.index <= pd.Timestamp(y, 12, 31)]
        if not len(inside) or inside[-1] <= a:
            continue
        w = both(a, inside[-1])
        if w:
            years.append({"year": y, "partial": inside[-1] < pd.Timestamp(y, 12, 31) or a == first and y == first.year,
                          **w})
    years.reverse()
    step = max(1, len(df) // 260)
    idx = list(range(0, len(df), step))
    if idx[-1] != len(df) - 1:
        idx.append(len(df) - 1)
    series = {"dates": [df.index[i].date().isoformat() for i in idx],
              "value": [round(float(df["value"].iloc[i]), 2) for i in idx],
              "paid": [round(float(df["flow"].iloc[: i + 1].sum()), 2) for i in idx],
              "etf": [round(float(sh.iloc[i]), 2) for i in idx] if sh is not None else None}
    return {"periods": periods, "years": years, "series": series, "flows": cash_flows(conn, profile),
            "etf": cfg["etf"], "etf_name": vergleich.label(segs) if segs else cfg["etf"],
            "note": "Depot nach gezahlten Gebühren und Steuern, ETF-Vergleich ohne Steuer beim Verkauf. "
                    "Sparpläne zählen mit. Kurse: letzte Schlusskurse in Euro."}
