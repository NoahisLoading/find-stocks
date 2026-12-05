"""Kern-Satellit-Plan: ETF-Kern (Großteil, Sparpläne) und Screener-Teil (klein, Lernprojekt) in einer Ansicht.

Drei Teile:
- Ist: Wert des Kerns (Sparpläne des Profils plus ETF-Käufe im Profil) und des Screener-Teils (Cash plus
  Aktien/Knock-outs), Anteil des Screeners gegen die eigene Obergrenze.
- Entwicklung: beide Teile Monat für Monat seit Beginn, dazu "alles in den ETF" mit denselben Einzahlungen.
- Plan: Hochrechnung 10 Jahre für die gewählte Aufteilung. Renditen aus dem gespeicherten Depot-Backtest nach
  Steuern (ehrlichste Variante), sonst vorsichtige Standardwerte. Liegt der Screener über der Obergrenze, wird
  einmal im Jahr der Überschuss in den Kern umgeschichtet (Gewinne sichern).
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import date

import numpy as np
import pandas as pd

from .. import data, portfolio, universe
from . import stock

SCHEMA = "CREATE TABLE IF NOT EXISTS kern_plan (profile TEXT PRIMARY KEY, body TEXT NOT NULL, updated TEXT NOT NULL);"

DEFAULTS = {"monthly_total": None, "screener_monthly": 0.0, "max_pct": 10.0, "mu_core": None, "mu_screener": None}
SIGMA_CORE, SIGMA_SCREENER, CORR = 0.16, 0.24, 0.8   # Schwankung p. a.: Welt-ETF, kleines Depot mit 3 bis 5 Aktien
FALLBACK_CORE, FALLBACK_GAP = 6.5, 1.5                # ohne Backtest: ETF 6,5 %, Screener 1,5 Punkte darunter


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def load_settings(conn: sqlite3.Connection, profile: str) -> dict:
    ensure_schema(conn)
    row = conn.execute("SELECT body FROM kern_plan WHERE profile=?", (profile,)).fetchone()
    out = dict(DEFAULTS)
    if row:
        try:
            out.update({k: v for k, v in json.loads(row["body"]).items() if k in DEFAULTS})
        except ValueError:
            pass
    return out


def save_settings(conn: sqlite3.Connection, profile: str, body: dict) -> dict:
    portfolio.get_profile(conn, profile)
    cur = load_settings(conn, profile)

    def num(key, lo, hi, allow_none=False):
        v = body.get(key, cur[key])
        if v in (None, "") and allow_none:
            return None
        try:
            v = float(str(v).replace(",", "."))
        except ValueError:
            raise portfolio.ProfileError(f"{key}: keine Zahl") from None
        if not lo <= v <= hi:
            raise portfolio.ProfileError(f"{key} muss zwischen {lo:g} und {hi:g} liegen")
        return v

    new = {"monthly_total": num("monthly_total", 0, 100_000, True), "screener_monthly": num("screener_monthly", 0, 100_000),
           "max_pct": num("max_pct", 1, 100), "mu_core": num("mu_core", -20, 30, True),
           "mu_screener": num("mu_screener", -50, 60, True)}
    if new["monthly_total"] is not None and new["screener_monthly"] > new["monthly_total"]:
        raise portfolio.ProfileError("Der Screener-Betrag ist größer als der Monatsbetrag gesamt")
    ensure_schema(conn)
    conn.execute("INSERT OR REPLACE INTO kern_plan VALUES (?,?,?)",
                 (profile, json.dumps(new), date.today().isoformat()))
    conn.commit()
    return new


# ------------------------------------------------------------------ Annahmen

def assumptions(conn: sqlite3.Connection, prof: dict) -> dict:
    """Erwartete Rendite nach Steuern je Teil: aus dem Depot-Backtest, ehrlichste Variante zuerst."""
    from .. import vergleich
    saved = vergleich.saved_depot_backtests(conn, f"{prof['broker']}:{prof['tariff']}")
    order = (["marktampel_zeitpunktgenau", "marktampel"] if prof.get("market_light") else []) + \
        ["standard_zeitpunktgenau", "standard"]
    for v in order:
        bt = saved.get(v)
        if not bt:
            continue
        sc = (bt.get("streuung") or {}).get("cagr_median", bt.get("cagr_after_tax"))
        etf = bt.get("etf_cagr_after_tax")
        if sc is None or etf is None:
            continue
        return {"core": float(etf), "screener": float(sc), "source": "backtest", "variant": v,
                "period": f"{str(bt.get('start', ''))[:4]} bis {str(bt.get('end', ''))[:4]}",
                "screener_p10": (bt.get("streuung") or {}).get("cagr_p10"),
                "screener_p90": (bt.get("streuung") or {}).get("cagr_p90")}
    return {"core": FALLBACK_CORE, "screener": FALLBACK_CORE - FALLBACK_GAP, "source": "standard"}


# ------------------------------------------------------------------ Ist-Stand und Entwicklung

def _close_eur(conn: sqlite3.Connection, ticker: str) -> pd.Series:
    df = data.load_prices(conn, ticker)
    if df.empty:
        return pd.Series(dtype=float)
    c = df["Close"]
    cur = universe.ensure_security(conn, ticker).get("currency") or "EUR"
    if cur == "EUR":
        return c
    fx = data.fx_series(conn)
    if fx.empty:
        return pd.Series(dtype=float)
    return (c / fx.reindex(c.index, method="ffill")).dropna()


def _month_ends(start: pd.Timestamp, today: pd.Timestamp) -> list[pd.Timestamp]:
    pts = list(pd.date_range(start, today, freq="ME"))
    if not pts or pts[-1] < today:
        pts.append(today)
    return [start] + [p for p in pts if p > start]


def _core_history(conn: sqlite3.Connection, profile: str, points: list[pd.Timestamp]) -> tuple[list, list]:
    """Wert und Einzahlungen der Sparpläne je Stichtag (Ausführung zum Schlusskurs, wie in plans_payload)."""
    today = date.today()
    val = np.zeros(len(points))
    paid = np.zeros(len(points))
    for r in conn.execute("SELECT * FROM savings_plans WHERE profile=? AND active=1", (profile,)):
        close = _close_eur(conn, r["ticker"])
        if close.empty:
            continue
        buys = []
        for d in stock.plan_dates(pd.Timestamp(r["start"]).date(), r["rhythm"], r["day"], today):
            px = close.asof(pd.Timestamp(d))
            if px == px and px > 0:
                buys.append((pd.Timestamp(d), r["amount"] / px, r["amount"]))
        for i, t in enumerate(points):
            sh = sum(s for d, s, _ in buys if d <= t)
            paid[i] += sum(a for d, _, a in buys if d <= t)
            px = close.asof(t)
            val[i] += sh * px if px == px else 0.0
    return val.tolist(), paid.tolist()


def _profile_history(conn: sqlite3.Connection, prof: dict, points: list[pd.Timestamp]) -> tuple[list, list]:
    """Profil Monat für Monat aus den Trades: (Screener-Teil, ETF-Käufe im Profil). Short vereinfacht zum Einstand."""
    trs = [dict(r) for r in conn.execute("SELECT * FROM trades WHERE profile=? ORDER BY date, id", (prof["name"],))]
    pos = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM positions WHERE profile=?", (prof["name"],))}
    closes: dict[str, pd.Series] = {}
    scr, etf = [], []
    for t in points:
        cash = float(prof["capital"])
        held: dict[int, float] = {}
        for tr in trs:
            if pd.Timestamp(tr["date"]) > t:
                break
            p = pos.get(tr["position_id"]) or {"fx_entry": 1.0, "currency": "EUR", "entry_price": tr["price"]}
            fx_in = float(p.get("fx_entry") or 1.0)
            if tr["action"] == "kauf":
                cash -= tr["shares"] * tr["price"] * fx_in + (tr["fee"] or 0)
                held[tr["position_id"]] = held.get(tr["position_id"], 0.0) + tr["shares"]
            elif tr["action"] == "verkauf":
                if tr["side"] == "long":
                    try:
                        fx = data.fx_rate(conn, p.get("currency") or "EUR", pd.Timestamp(tr["date"]))
                    except RuntimeError:
                        fx = fx_in
                    back = tr["shares"] * tr["price"] * fx - (tr["fee"] or 0)
                else:
                    back = tr["shares"] * p["entry_price"] * fx_in + (tr["gross_pnl"] or 0) - (tr["fee"] or 0)
                cash += back - (tr["tax"] or 0)
                held[tr["position_id"]] = held.get(tr["position_id"], 0.0) - tr["shares"]
        s_val, e_val = cash, 0.0
        for pid, sh in held.items():
            if sh <= 1e-9 or pid not in pos:
                continue
            p = pos[pid]
            if p["side"] == "long":
                c = closes.setdefault(p["ticker"], _close_eur(conn, p["ticker"]))
                px = c.asof(t) if len(c) else np.nan
                v = sh * (px if px == px else p["entry_price"] * p["fx_entry"])
            else:
                v = sh * p["entry_price"] * p["fx_entry"]
            if p["instrument"] == "etf":
                e_val += v
            else:
                s_val += v
        scr.append(s_val)
        etf.append(e_val)
    return scr, etf


def current_state(conn: sqlite3.Connection, prof: dict, plans: dict) -> dict:
    """Heutiger Wert: Kern = Sparpläne + ETF-Positionen im Profil, Screener = Cash + übrige offene Positionen."""
    core = float(plans["value"])
    screener = float(prof["cash"])
    for p in portfolio.open_positions(conn, prof["name"]):
        df = data.load_prices(conn, p["ticker"])
        px = float(df["Close"].iloc[-1]) if not df.empty else float(p["entry_price"])
        try:
            fx = data.fx_rate(conn, p["currency"])
        except RuntimeError:
            fx = float(p["fx_entry"])
        v = p["shares"] * px * fx if p["side"] == "long" else p["shares"] * p["entry_price"] * p["fx_entry"]
        if p["instrument"] == "etf":
            core += v
        else:
            screener += v
    total = core + screener
    return {"core": core, "screener": screener, "total": total,
            "screener_pct": screener / total * 100 if total > 0 else None}


def history(conn: sqlite3.Connection, prof: dict) -> dict | None:
    starts = [pd.Timestamp(str(prof["created"])[:10])]
    first = conn.execute("SELECT MIN(date) AS d FROM trades WHERE profile=?", (prof["name"],)).fetchone()["d"]
    if first:
        starts.append(pd.Timestamp(first))
    for r in conn.execute("SELECT start FROM savings_plans WHERE profile=? AND active=1", (prof["name"],)):
        starts.append(pd.Timestamp(r["start"]))
    today = pd.Timestamp(date.today())
    start = min(starts)
    if start >= today:
        return None
    pts = _month_ends(start, today)
    core, paid = _core_history(conn, prof["name"], pts)
    scr, etf_in_profile = _profile_history(conn, prof, pts)
    core = [a + b for a, b in zip(core, etf_in_profile)]
    # Vergleich: dieselben Einzahlungen (Startkapital Screener + Sparraten) komplett in den Welt-ETF
    from .. import vergleich
    ref, _ = vergleich.etf_series(conn)
    all_etf = None
    if not ref.empty and ref.index[-1] >= start:
        units, last_paid, all_etf = 0.0, 0.0, []
        cap0 = float(prof["capital"])
        px0 = ref.asof(max(start, ref.index[0]))
        units = cap0 / px0 if px0 == px0 and px0 > 0 else 0.0
        for t, pd_ in zip(pts, paid):
            px = ref.asof(t)
            if px == px and px > 0 and pd_ > last_paid:
                units += (pd_ - last_paid) / px
                last_paid = pd_
            all_etf.append(units * px if px == px else None)
    return {"dates": [t.date().isoformat() for t in pts], "core": core, "screener": scr,
            "paid": [float(prof["capital"]) + p for p in paid], "all_etf": all_etf}


# ------------------------------------------------------------------ Hochrechnung

def projection(core0: float, scr0: float, core_m: float, scr_m: float, mu_core: float, mu_scr: float,
               max_pct: float, years: int = 10, n: int = 2000, seed: int = 11) -> dict:
    """Beide Teile gemeinsam simulieren (korreliert, lognormal). Einmal im Jahr: Screener über der Obergrenze →
    Überschuss in den Kern. Vergleich: dieselben Beträge komplett im ETF (gleiche Kurspfade des Kerns)."""
    rng = np.random.default_rng(seed)
    mc, ms = math.log1p(mu_core / 100), math.log1p(mu_scr / 100)
    sc, ss = SIGMA_CORE / math.sqrt(12), SIGMA_SCREENER / math.sqrt(12)
    dc, ds = mc / 12, ms / 12   # Median-Wachstum = erwartete Rendite (vorsichtig: Mittelwert liegt etwas darüber)
    core = np.full(n, core0, dtype=float)
    scr = np.full(n, scr0, dtype=float)
    alle = np.full(n, core0 + scr0, dtype=float)
    out = {"years": list(range(years + 1)), "paid": [core0 + scr0], "core_p50": [core0], "screener_p50": [scr0],
           "total_p10": [core0 + scr0], "total_p50": [core0 + scr0], "total_p90": [core0 + scr0],
           "all_etf_p50": [core0 + scr0], "moved": [0.0]}
    moved = np.zeros(n)
    for y in range(1, years + 1):
        for _ in range(12):
            z1 = rng.standard_normal(n)
            z2 = CORR * z1 + math.sqrt(1 - CORR ** 2) * rng.standard_normal(n)
            rc = np.exp(dc + sc * z1)
            rs = np.exp(ds + ss * z2)
            core = (core + core_m) * rc
            scr = (scr + scr_m) * rs
            alle = (alle + core_m + scr_m) * rc
        tot = core + scr
        over = np.maximum(0.0, scr - tot * max_pct / 100)
        scr -= over
        core += over
        moved += over
        tot = core + scr
        out["paid"].append(core0 + scr0 + (core_m + scr_m) * 12 * y)
        out["core_p50"].append(float(np.median(core)))
        out["screener_p50"].append(float(np.median(scr)))
        for q in (10, 50, 90):
            out[f"total_p{q}"].append(float(np.percentile(tot, q)))
        out["all_etf_p50"].append(float(np.median(alle)))
        out["moved"].append(float(np.median(moved)))
    out["cost_p50"] = float(np.median(alle - core - scr))   # Lehrgeld je Pfad, Median (positiv = ETF besser)
    out["beat_pct"] = float(np.mean(core + scr > alle) * 100)
    return out


def _de(v: float, d: int = 0) -> str:
    return f"{v:,.{d}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def payload(conn: sqlite3.Connection, profile: str) -> dict:
    prof = portfolio.get_profile(conn, profile)
    plans = stock.plans_payload(conn, profile)
    cfg = load_settings(conn, profile)
    a = assumptions(conn, prof)
    mu_core = cfg["mu_core"] if cfg["mu_core"] is not None else a["core"]
    mu_scr = cfg["mu_screener"] if cfg["mu_screener"] is not None else a["screener"]
    now = current_state(conn, prof, plans)
    total_m = cfg["monthly_total"] if cfg["monthly_total"] is not None else plans["monthly"] + cfg["screener_monthly"]
    scr_m = min(cfg["screener_monthly"], total_m)
    core_m = total_m - scr_m
    proj = projection(now["core"], now["screener"], core_m, scr_m, mu_core, mu_scr, cfg["max_pct"])
    hints = []
    if now["screener_pct"] is not None and now["screener_pct"] > cfg["max_pct"] + 0.05:
        excess = now["screener"] - now["total"] * cfg["max_pct"] / 100
        hints.append({"level": "gelb", "text": f"Der Screener-Teil liegt bei {_de(now['screener_pct'], 1)} % und damit über "
                      f"deiner Grenze von {_de(cfg['max_pct'])} %. Rund {_de(excess)} € davon könntest du in den "
                      "ETF-Kern umschichten, zum Beispiel Gewinne aus Verkäufen als Einmalzahlung."})
    if abs(plans["monthly"] - core_m) > 0.5 and total_m > 0:
        hints.append({"level": "info", "text": f"Deine Sparpläne summieren {_de(plans['monthly'])} € im Monat, geplant "
                      f"sind {_de(core_m)} € für den Kern. Passe den Sparplan beim Broker an und trage ihn hier ein."})
    if mu_scr < mu_core and proj["cost_p50"] >= 1:
        hints.append({"level": "info", "text": f"Mit diesen Annahmen kostet der Screener-Teil in 10 Jahren im Mittel "
                      f"rund {_de(proj['cost_p50'])} € gegenüber „alles in den ETF“. Das ist der Preis "
                      "fürs Lernen, solange der Vorwärtstest nichts Besseres zeigt."})
    return {"settings": cfg, "assumptions": {**a, "mu_core": mu_core, "mu_screener": mu_scr,
                                             "sigma_core": SIGMA_CORE * 100, "sigma_screener": SIGMA_SCREENER * 100},
            "now": now, "monthly": {"total": total_m, "core": core_m, "screener": scr_m, "plans": plans["monthly"]},
            "history": history(conn, prof), "projection": proj, "hints": hints}
