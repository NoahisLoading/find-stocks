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

from .. import data, fees, markets, portfolio, rules, universe
from . import kerncheck, stock
from .. import sql

SCHEMA = "CREATE TABLE IF NOT EXISTS kern_plan (profile TEXT PRIMARY KEY, body TEXT NOT NULL, updated TEXT NOT NULL);"

DEFAULTS = {"monthly_total": None, "screener_monthly": 0.0, "max_pct": 10.0, "mu_core": None, "mu_screener": None}
SIGMA_CORE, SIGMA_SCREENER, CORR = 0.16, 0.24, 0.8   # Schwankung p. a.: Welt-ETF, kleines Depot mit 3 bis 5 Aktien
FALLBACK_CORE, FALLBACK_GAP = 6.5, 1.5                # ohne Backtest: ETF 6,5 % nach Steuern, Screener 1,5 Punkte darunter


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def load_settings(conn: sqlite3.Connection, profile: str) -> dict:
    ensure_schema(conn)
    row = conn.execute("SELECT body FROM kern_plan WHERE profile=?", (profile,)).fetchone()
    out = dict(DEFAULTS)
    if row:
        try:
            body = json.loads(row["body"])
            out.update({k: v for k, v in body.items() if k in DEFAULTS})
            out["max_pct_own"] = "max_pct" in body
        except ValueError:
            pass
    out.setdefault("max_pct_own", False)   # 10 % ist nur ein Startwert; Hinweise erst, wenn der Nutzer selbst eine Grenze setzt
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
        raise portfolio.ProfileError("Der Betrag für Einzelaktien ist größer als der Monatsbetrag gesamt")
    ensure_schema(conn)
    sql.upsert(conn, "kern_plan",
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
    fx = data.fx_series(conn, cur)   # Kurs der Handelswährung, nicht pauschal der Dollar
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
    flows = []
    for r in conn.execute("SELECT * FROM savings_plans WHERE profile=? AND active=1", (profile,)):
        close = _close_eur(conn, r["ticker"])
        if close.empty:
            continue
        buys = []
        for d in stock.plan_dates(pd.Timestamp(r["start"]).date(), r["rhythm"], r["day"], today):
            px = close.asof(pd.Timestamp(d))
            if px == px and px > 0:
                buys.append((pd.Timestamp(d), r["amount"] / px, r["amount"]))
                flows.append((pd.Timestamp(d), r["amount"]))
        for i, t in enumerate(points):
            sh = sum(s for d, s, _ in buys if d <= t)
            px = close.asof(t)
            val[i] += sh * px if px == px else 0.0
    return val.tolist(), flows


def _profile_history(conn: sqlite3.Connection, prof: dict, points: list[pd.Timestamp],
                     funding: list[tuple[pd.Timestamp, float]]) -> tuple[list, list]:
    """Profil Monat für Monat aus den Trades: (Screener-Teil, ETF-Käufe im Profil). Short vereinfacht zum Einstand."""
    from .. import corporate
    trs = corporate.split_adjust(conn, [dict(r) for r in conn.execute(
        "SELECT * FROM trades WHERE profile=? ORDER BY date, id", (prof["name"],))])
    pos = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM positions WHERE profile=?", (prof["name"],))}
    namen = _namen(conn)
    closes: dict[str, pd.Series] = {}
    scr, etf = [], []
    for t in points:
        cash = sum(amount for day, amount in funding if day <= t)
        held: dict[int, float] = {}
        for tr in trs:
            if pd.Timestamp(tr["date"]) > t:
                break
            if tr["action"] in ("dividende", "zinsen"):
                cash += tr["net_pnl"] or 0
                continue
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
            if p["ticker"] not in closes:
                closes[p["ticker"]] = _close_eur(conn, p["ticker"])
            c = closes[p["ticker"]]
            px = c.asof(t) if len(c) else np.nan
            v = rules.position_value_eur(p["side"], sh, p["entry_price"] * p["fx_entry"], px)
            if rules.zur_basis(p["instrument"], p["ticker"], namen.get(p["ticker"])):   # ETFs, Fonds und Gold
                e_val += v
            else:
                s_val += v
        scr.append(s_val)
        etf.append(e_val)
    return scr, etf


def _namen(conn: sqlite3.Connection) -> dict[str, str | None]:
    """Namen aller je gehaltenen ETCs, nur um gehebelte Produkte von Gold zu unterscheiden."""
    return {r["ticker"]: r["name"] for r in conn.execute(
        "SELECT DISTINCT p.ticker, s.name FROM positions p JOIN securities s ON s.ticker=p.ticker WHERE p.instrument='etc'")}


def current_state(conn: sqlite3.Connection, prof: dict, plans: dict) -> dict:
    """Heutiger Wert: Kern = Sparpläne + ETFs und Gold im Profil, Screener = Cash + übrige offene Positionen."""
    namen = _namen(conn)
    core = float(plans["value"])
    screener = float(prof["cash"])
    for p in portfolio.open_positions(conn, prof["name"]):
        df = data.load_prices(conn, p["ticker"])
        px = float(df["Close"].iloc[-1]) if not df.empty else float(p["entry_price"])
        try:
            fx = data.fx_rate(conn, p["currency"])
        except RuntimeError:
            fx = float(p["fx_entry"])
        v = rules.position_value_eur(p["side"], p["shares"], p["entry_price"] * p["fx_entry"], px * fx)
        if rules.zur_basis(p["instrument"], p["ticker"], namen.get(p["ticker"])):
            core += v
        else:
            screener += v
    total = core + screener
    return {"core": core, "screener": screener, "total": total,
            "screener_pct": screener / total * 100 if total > 0 else None}


def deposit_positions(conn: sqlite3.Connection, profile: str) -> list[dict]:
    """Gebuchte Long-Aktien und ETFs je Ticker, bewertet mit gespeicherten Kursen in EUR."""
    grouped, calendars = {}, {}
    today = date.today()
    for pos in portfolio.open_positions(conn, profile):
        if pos["side"] != "long" or pos["instrument"] not in ("aktie", "etf", "fonds"):
            continue
        ticker = pos["ticker"]
        row = grouped.get(ticker)
        if row is None:
            df = data.load_prices(conn, ticker)
            sec = conn.execute("SELECT market FROM securities WHERE ticker=?", (ticker,)).fetchone()
            market = sec["market"] if sec and sec["market"] in markets.MARKETS else markets.market_of_suffix(ticker)
            if market not in calendars:
                benchmark = data.load_prices(conn, markets.benchmark(market)).index
                calendars[market] = benchmark if len(benchmark) and not data.quote_is_stale(benchmark[-1].date(), today) else None
            calendar = calendars[market]
            day = df.index[-1].date() if not df.empty else None
            issue = data.quality_issue(df, calendar)
            if not issue and (calendar is None or day < calendar[0].date()):
                if data.quote_is_stale(day, today):
                    issue = f"Kurs veraltet ({day:%d.%m.%Y})"
            price = None
            if not issue:
                try:
                    close = float(df["Close"].iloc[-1])
                    fx = data.fx_rate(conn, pos["currency"])
                    price_eur = portfolio.purchase_value(1, close, fx)
                    if pos["currency"] not in ("EUR", "", None):
                        fx_day = data.fx_series(conn, pos["currency"]).index[-1].date()
                        if data.quote_is_stale(fx_day, today):
                            issue = f"Wechselkurs veraltet ({fx_day:%d.%m.%Y})"
                    if not issue:
                        price = price_eur
                except RuntimeError:
                    issue = f"Wechselkurs {pos['currency']}→EUR fehlt"
                except (ValueError, ZeroDivisionError):
                    issue = "Kurs oder Wechselkurs ungültig"
            row = grouped[ticker] = {"ticker": ticker, "price": price, "date": day.isoformat() if day else None,
                                     "value": 0.0, "currency": pos["currency"], "issue": issue}
        shares = pos["shares"]
        if (row["price"] is None or row["value"] is None or row["currency"] != pos["currency"]
                or not math.isfinite(shares) or shares <= 0):
            row["value"] = None
            row["issue"] = row["issue"] or "Bestand oder Handelswährung ungültig"
        else:
            row["value"] += shares * row["price"]
    return [grouped[ticker] for ticker in sorted(grouped)]


def _plan_number(raw, label: str, minimum: float, maximum: float) -> float:
    try:
        value = float(str(raw).strip().replace(",", "."))
    except ValueError:
        raise portfolio.ProfileError(f"{label}: Bitte eine Zahl eingeben") from None
    if not minimum <= value <= maximum:
        raise portfolio.ProfileError(f"{label}: Bitte einen Wert von {minimum:g} bis {maximum:g} eingeben")
    return value


def deposit_preview(conn: sqlite3.Connection, profile: str, body: dict) -> dict:
    """Verteilt eine einmalige Einzahlung als Vorschau auf ganze Stücke, inklusive Ordergebühr."""
    prof = portfolio.get_profile(conn, profile)
    budget = round(_plan_number(body.get("amount"), "Einzahlung", 0.01, 1_000_000) * 100)
    positions = deposit_positions(conn, profile)
    targets = body.get("targets")
    if not positions:
        raise portfolio.ProfileError("Keine gebuchten Aktien oder ETFs für die Einzahlungsplanung")
    if not isinstance(targets, dict) or set(targets) != {p["ticker"] for p in positions}:
        raise portfolio.ProfileError("Bitte die Ansicht neu laden und die Zielgewichte je Position eingeben")
    for p in positions:
        raw = targets[p["ticker"]]
        p["target"] = _plan_number(0 if raw == "" else raw, p["ticker"], 0, 100)
    if not math.isclose(sum(p["target"] for p in positions), 100, rel_tol=0, abs_tol=0.000001):
        raise portfolio.ProfileError("Die Zielgewichte müssen zusammen 100 % ergeben")
    unavailable = [f"{p['ticker']} ({p['issue'] or 'Bestand ungültig'})" for p in positions
                   if p["value"] is None or not math.isfinite(p["value"])]
    if unavailable:
        raise portfolio.ProfileError("Vorschau derzeit nicht möglich. " + ", ".join(unavailable))

    tariff = fees.model(prof["broker"], prof["tariff"])
    current = sum(p["value"] for p in positions)
    for p in positions:
        p["gap"] = max(0, (current + budget / 100) * p["target"] / 100 - p["value"])
    gaps = sum(p["gap"] for p in positions)
    scale = min(1.0, budget / (gaps * 100)) if gaps else 0

    def order(shares: int, price: float) -> tuple[int, int]:
        if not shares:
            return 0, 0
        value = shares * price
        return math.ceil(value * 100 - 1e-8), math.ceil(tariff.order_fee(value) * 100 - 1e-8)

    def affordable(price: float, cents: int) -> int:
        # Jede Gebührenstufe direkt prüfen, auch wenn eine größere Order günstiger ist.
        quantities = [0]
        for rule in tariff.rules:
            available = cents - math.ceil(float(rule["fee"]) * 100 - 1e-8)
            shares = math.floor(max(0, available) / (price * 100))
            if shares and shares * price >= rule["min_order"] and sum(order(shares, price)) <= cents:
                quantities.append(shares)
        return max(quantities)

    left = budget
    for p in positions:
        allocation = min(left, math.floor(p["gap"] * scale * 100 + 1e-8))
        p["buy_shares"] = affordable(p["price"], allocation)
        p["gross"], p["fee"] = order(p["buy_shares"], p["price"])
        left -= p["gross"] + p["fee"]

    # Rundungsreste nur einsetzen, wenn ein weiteres Stück den Abstand zum Ziel verkleinert.
    for p in sorted(positions, key=lambda p: p["gap"] - p["gross"] / 100, reverse=True):
        gross, fee = order(p["buy_shares"] + 1, p["price"])
        extra = gross + fee - p["gross"] - p["fee"]
        before = abs(p["gap"] - p["gross"] / 100)
        after = abs(p["gap"] - gross / 100)
        if extra <= left and after < before:
            p["buy_shares"] += 1
            p["gross"], p["fee"] = gross, fee
            left -= extra

    invested = sum(p["gross"] for p in positions)
    total_after = current + invested / 100
    for p in positions:
        p["actual_pct"] = p["value"] / current * 100
        p["after_pct"] = (p["value"] + p["gross"] / 100) / total_after * 100
        p["cost"] = (p["gross"] + p["fee"]) / 100
        p["fee"] /= 100
    return {"rows": positions, "invested": invested / 100, "fees": sum(p["fee"] for p in positions),
            "remaining": left / 100}


def history(conn: sqlite3.Connection, prof: dict) -> dict | None:
    from .. import vergleich, wochenbericht

    profile_start = pd.Timestamp(str(prof["created"])[:10])
    first = conn.execute("SELECT MIN(date) AS d FROM trades WHERE profile=?", (prof["name"],)).fetchone()["d"]
    if first:
        profile_start = min(profile_start, pd.Timestamp(first))
    deposits = [(pd.Timestamp(day), amount) for day, amount in wochenbericht.deposits(conn, prof["name"])]
    if deposits:
        profile_start = min(profile_start, min(day for day, _ in deposits))
    initial = float(prof["capital"]) - sum(amount for _, amount in deposits)
    funding = [(profile_start, initial), *deposits]
    starts = [profile_start]
    for r in conn.execute("SELECT start FROM savings_plans WHERE profile=? AND active=1", (prof["name"],)):
        starts.append(pd.Timestamp(r["start"]))
    today = pd.Timestamp(date.today())
    start = min(starts)
    if start >= today:
        return None
    pts = _month_ends(start, today)
    core, savings = _core_history(conn, prof["name"], pts)
    scr, etf_in_profile = _profile_history(conn, prof, pts, funding)
    core = [a + b for a, b in zip(core, etf_in_profile)]
    flows = funding + savings
    paid = [sum(amount for day, amount in flows if day <= t) for t in pts]
    ref, _ = vergleich.etf_series(conn)
    ref = ref[(ref > 0) & np.isfinite(ref)]
    all_etf = None
    if not ref.empty and ref.index[-1] >= start:
        buys = []
        for day, amount in sorted(flows):
            i = ref.index.searchsorted(day)
            if i < len(ref):
                buys.append((ref.index[i], amount, amount / float(ref.iloc[i])))
        all_etf = []
        for t, contributed in zip(pts, paid):
            settled = [(amount, units) for execution, amount, units in buys if execution <= t]
            px = ref.asof(t)
            cash = contributed - sum(amount for amount, _ in settled)
            all_etf.append(cash + sum(units for _, units in settled) * px if settled else cash)
    return {"dates": [t.date().isoformat() for t in pts], "core": core, "screener": scr,
            "paid": paid, "all_etf": all_etf}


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
    if cfg["max_pct_own"] and now["screener_pct"] is not None and now["screener_pct"] > cfg["max_pct"] + 0.05:
        hints.append({"level": "gelb", "text": kerncheck.rebalance_hint(conn, prof, now, cfg["max_pct"])})
    if abs(plans["monthly"] - core_m) > 0.5 and total_m > 0:
        hints.append({"level": "info", "text": f"Deine Sparpläne summieren {_de(plans['monthly'])} € im Monat, geplant "
                      f"sind {_de(core_m)} € für die ETF-Basis. Ein geänderter Sparplan beim Broker gehört auch hier eingetragen."})
    if mu_scr < mu_core and proj["cost_p50"] >= 1:
        hints.append({"level": "info", "text": f"Mit diesen Annahmen kostet der Teil der Einzelaktien in 10 Jahren im Mittel "
                      f"rund {_de(proj['cost_p50'])} € gegenüber „alles in den ETF“. Das ist der Preis "
                      "fürs Lernen, solange der Vorwärtstest nichts Besseres zeigt."})
    return {"settings": cfg, "assumptions": {**a, "mu_core": mu_core, "mu_screener": mu_scr,
                                             "sigma_core": SIGMA_CORE * 100, "sigma_screener": SIGMA_SCREENER * 100},
            "now": now, "monthly": {"total": total_m, "core": core_m, "screener": scr_m, "plans": plans["monthly"]},
            "history": history(conn, prof), "projection": proj, "hints": hints,
            "check": kerncheck.checks(conn, prof, plans, now, cfg),
            "deposit_positions": deposit_positions(conn, profile)}
