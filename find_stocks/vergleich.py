"""Ehrlicher Vergleich mit einem Welt-ETF: Lohnt sich der Screener gegenüber einem ETF-Sparplan?

Drei Ebenen:
- `etf_series`: Euro-Kursreihe des Vergleichs-ETFs (Standard Vanguard FTSE All-World), nach hinten mit
  Ersatzreihen verlängert (MSCI World, davor S&P 500 in Euro), damit auch der 20-Jahre-Backtest einen Maßstab hat.
- `depot_vs_etf`: jeder echte Screener-Trade eines Profils gegen einen Schatten-Trade im ETF mit genau demselben
  Euro-Betrag am selben Tag (Kauf und Verkauf). Positionen, die selbst ETFs/ETPs oder aus dem TR-Sparplan
  importiert sind, zählen nicht als Screener-Trade.
- `journal_vs_etf`: jedes ausgewertete Signal des Vorwärtstests gegen den ETF im selben Zeitraum.

Grenzen: Der Schatten-Trade misst nur die Zeit, in der Geld im Screener investiert war. Liegt Geld lange als Cash
herum, zeigt der Gesamtvergleich (Depot gegen "Startkapital am ersten Tag in den ETF") den Unterschied.
"""
from __future__ import annotations

import sqlite3
from datetime import date

import numpy as np
import pandas as pd

from . import config, data, tax
from .universe import EUR_SUFFIXES

ETF_TAX_EXEMPTION = 0.30   # Teilfreistellung Aktienfonds (§ 20 InvStG)


def settings() -> dict:
    s = config.settings().get("vergleich") or {}
    return {"etf": s.get("etf", "VWCE.DE"), "name": s.get("name", "Welt-ETF"),
            "rueckwaerts": list(s.get("rueckwaerts") or []), "spread_pct": float(s.get("spread_pct", 0.1)),
            "kauf_gebuehr": float(s.get("kauf_gebuehr", 0.0)),
            "entscheidung_monate": list(s.get("entscheidung_monate") or [12, 18])}


def tickers() -> list[str]:
    """Alle Reihen, die für den Vergleich geladen werden müssen (Tageslauf und 'daten update')."""
    s = settings()
    return [s["etf"]] + s["rueckwaerts"]


def _eur_close(conn: sqlite3.Connection, ticker: str, fx: pd.Series | None = None) -> pd.Series:
    df = data.load_prices(conn, ticker)
    if df.empty:
        return pd.Series(dtype=float)
    c = df["Close"].astype(float)
    if ticker.upper().endswith(EUR_SUFFIXES):
        return c
    fx = data.fx_series(conn) if fx is None else fx
    if fx.empty:
        return pd.Series(dtype=float)
    return (c / fx.reindex(c.index, method="ffill")).dropna()


def chain(parts: list[tuple[str, pd.Series]]) -> tuple[pd.Series, list[dict]]:
    """Verkettet Kursreihen: die erste ist die echte, jede weitere verlängert nur nach hinten (auf den ersten
    gemeinsamen Tag skaliert). Gibt die Reihe und die Abschnitte [{ticker, from, to}] zurück."""
    out: pd.Series | None = None
    segs: list[dict] = []
    for tk, s in parts:
        s = s.dropna()
        s = s[s > 0]
        if s.empty:
            continue
        if out is None:
            out = s.copy()
            segs.append({"ticker": tk, "from": str(s.index[0].date()), "to": str(s.index[-1].date())})
            continue
        first = out.index[0]
        older = s[s.index < first]
        if older.empty:
            continue
        anchor = s.asof(first)
        if not np.isfinite(anchor) or anchor <= 0:
            continue
        older = older * (out.iloc[0] / anchor)
        segs.insert(0, {"ticker": tk, "from": str(older.index[0].date()), "to": str(older.index[-1].date())})
        out = pd.concat([older, out])
    if out is None:
        return pd.Series(dtype=float), []
    return out, segs


def etf_series(conn: sqlite3.Connection) -> tuple[pd.Series, list[dict]]:
    """Euro-Schlusskurse des Vergleichs-ETFs, nach hinten verlängert."""
    s = settings()
    fx = data.fx_series(conn)
    return chain([(tk, _eur_close(conn, tk, fx)) for tk in [s["etf"]] + s["rueckwaerts"]])


def label(segs: list[dict]) -> str:
    """Name für die Anzeige; solange der eigentliche ETF noch nicht geladen ist, steht die Ersatzreihe dabei."""
    cfg = settings()
    if not segs or segs[-1]["ticker"] == cfg["etf"]:
        return cfg["name"]
    return f"{segs[-1]['ticker']} (Ersatz, bis {cfg['etf']} geladen ist)"


def ret_between(series: pd.Series, d0, d1) -> float | None:
    """Rendite der Reihe vom Schluss an/vor d0 bis zum Schluss an/vor d1 (None, wenn keine Kurse)."""
    if series is None or series.empty:
        return None
    a, b = series.asof(pd.Timestamp(d0)), series.asof(pd.Timestamp(d1))
    if not (np.isfinite(a) and np.isfinite(b)) or a <= 0:
        return None
    return float(b / a - 1)


# ------------------------------------------------------------------ echtes Depot gegen ETF

def _is_screener(pos: dict) -> bool:
    setup = (pos.get("setup") or "")
    return pos.get("instrument", "aktie") in ("aktie", "knockout") and not setup.startswith("TR")


def depot_vs_etf(conn: sqlite3.Connection, profile: str, today: pd.Timestamp | None = None) -> dict:
    """Jeder Screener-Trade des Profils gegen denselben Euro-Betrag im ETF (Schatten-Trade).

    Screener: realisiertes Ergebnis nach Gebühren (und Steuer, wie gebucht) plus Buchgewinn der offenen Stücke.
    ETF: am Kauftag derselbe Betrag inkl. Gebühr in den ETF (Sparplan, Kaufgebühr laut Einstellung), bei jedem
    Verkauf derselbe Anteil der ETF-Stücke verkauft. Beides vor Steuer verglichen; die Steuer steht daneben.
    """
    cfg = settings()
    etf, segs = etf_series(conn)
    today = today or pd.Timestamp(date.today())
    pos_rows = [dict(r) for r in conn.execute("SELECT * FROM positions WHERE profile=? ORDER BY entry_date, id",
                                              (profile,))]
    from . import corporate
    known_splits = corporate.splits(conn)
    fx_cache: dict[str, float] = {}
    rows = []
    for pos in pos_rows:
        if not _is_screener(pos):
            continue
        trs = corporate.split_adjust(conn, [dict(r) for r in conn.execute(
            "SELECT * FROM trades WHERE position_id=? ORDER BY date, id", (pos["id"],))], pos["id"], known_splits)
        buys = [t for t in trs if t["action"] == "kauf"]
        sells = [t for t in trs if t["action"] == "verkauf"]
        if not buys:
            continue
        fx_in = float(pos.get("fx_entry") or 1.0)
        invested = sum(t["shares"] * t["price"] * fx_in + (t["fee"] or 0) for t in buys)
        shares_in = sum(t["shares"] for t in buys)
        etf_units = 0.0
        etf_cost = 0.0
        for t in buys:
            px = etf.asof(pd.Timestamp(t["date"])) if not etf.empty else np.nan
            amount = t["shares"] * t["price"] * fx_in + (t["fee"] or 0)
            if np.isfinite(px) and px > 0:
                etf_units += max(amount - cfg["kauf_gebuehr"], 0) * (1 - cfg["spread_pct"] / 200) / px
                etf_cost += amount
        realized, taxes, etf_realized = 0.0, 0.0, 0.0
        sold = 0.0
        for t in sells:
            frac = t["shares"] / shares_in if shares_in else 0.0
            realized += (t["net_pnl"] or 0) + (t["tax"] or 0)   # vor Steuer
            taxes += t["tax"] or 0
            sold += t["shares"]
            px = etf.asof(pd.Timestamp(t["date"])) if not etf.empty else np.nan
            if np.isfinite(px) and etf_units:
                u = etf_units * frac
                etf_realized += u * px * (1 - cfg["spread_pct"] / 200) - etf_cost * frac
        left = max(shares_in - sold, 0.0)
        unreal, etf_unreal = 0.0, 0.0
        last_px = None
        if left > 1e-9:
            df = data.load_prices(conn, pos["ticker"])
            if not df.empty:
                cur = pos.get("currency") or "EUR"
                if cur not in fx_cache:
                    try:
                        fx_cache[cur] = data.fx_rate(conn, cur)
                    except RuntimeError:
                        fx_cache[cur] = fx_in
                last_px = float(df["Close"].iloc[-1])
                frac_left = left / shares_in
                sign = 1 if pos["side"] == "long" else -1
                cost_left = sum(t["shares"] * t["price"] * fx_in for t in buys) * frac_left
                fee_left = sum(t["fee"] or 0 for t in buys) * frac_left
                unreal = sign * (left * last_px * fx_cache[cur] - cost_left) - fee_left
            px = etf.iloc[-1] if not etf.empty else np.nan
            if np.isfinite(px) and etf_units:
                frac_left = left / shares_in
                etf_unreal = etf_units * frac_left * px * (1 - cfg["spread_pct"] / 200) - etf_cost * frac_left
        last_day = max([pd.Timestamp(t["date"]) for t in sells] + ([today] if left > 1e-9 else []))
        pnl, etf_pnl = realized + unreal, etf_realized + etf_unreal
        rows.append({
            "id": pos["id"], "ticker": pos["ticker"], "setup": pos.get("setup") or "", "open": bool(left > 1e-9),
            "entry_date": buys[0]["date"], "exit_date": None if left > 1e-9 else sells[-1]["date"],
            "days": int((last_day - pd.Timestamp(buys[0]["date"])).days),
            "invested": invested, "pnl": pnl, "pnl_pct": pnl / invested * 100 if invested else None,
            "etf_pnl": etf_pnl if etf_cost else None,
            "etf_pct": etf_pnl / etf_cost * 100 if etf_cost else None,
            "diff": pnl - etf_pnl if etf_cost else None, "tax": taxes,
            "beat": bool(pnl > etf_pnl) if etf_cost else None,
        })
    out: dict = {"etf": cfg["etf"], "etf_name": label(segs), "segments": segs, "trades": rows,
                 "etf_available": not etf.empty}
    if rows:
        inv = sum(r["invested"] for r in rows)
        pnl = sum(r["pnl"] for r in rows)
        paired = [r for r in rows if r["etf_pnl"] is not None]
        etf_pnl = sum(r["etf_pnl"] for r in paired)
        first = min(pd.Timestamp(r["entry_date"]) for r in rows)
        months = (today - first).days / 30.44
        out["total"] = {
            "trades": len(rows), "closed": sum(1 for r in rows if not r["open"]), "invested": inv,
            "pnl": pnl, "pnl_pct": pnl / inv * 100 if inv else None,
            "etf_pnl": etf_pnl if paired else None,
            "etf_pct": etf_pnl / sum(r["invested"] for r in paired) * 100 if paired else None,
            "diff": (pnl - etf_pnl) if paired else None, "tax": sum(r["tax"] for r in rows),
            "beat_rate": float(np.mean([r["beat"] for r in paired]) * 100) if paired else None,
            "first_date": str(first.date()), "months": round(months, 1),
        }
        out["verdict"] = verdict(out["total"], cfg["entscheidung_monate"])
    out["whole"] = whole_depot_vs_etf(conn, profile, etf, today)
    return out


def verdict(total: dict, months_needed: list[int]) -> dict:
    """Einfaches Urteil für die Entscheidung Screener oder ETF-Sparplan."""
    m = total.get("months") or 0
    lo, hi = (months_needed + [12, 18])[:2]
    diff = total.get("diff")
    if diff is None:
        return {"level": "grau", "text": "Kein ETF-Kurs geladen. Bitte 'find-stocks daten update' ausführen."}
    lead = "Screener vorne" if diff > 0 else "ETF vorne"
    amount = f"{abs(diff):,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")
    if m < lo:
        return {"level": "grau", "text": f"{lead} um {amount}, nach {m:.0f} von {lo}–{hi} Monaten. Noch zu früh für "
                                         "eine Entscheidung: über wenige Monate entscheidet vor allem der Zufall."}
    if total.get("closed", 0) < 10:
        return {"level": "orange", "text": f"{lead} um {amount} nach {m:.0f} Monaten, aber erst "
                                           f"{total.get('closed', 0)} abgeschlossene Trades. Ergebnis noch wackelig."}
    if diff > 0:
        return {"level": "grün", "text": f"Screener vor dem ETF nach {m:.0f} Monaten: {amount} (vor Steuer). "
                                         "Rechnung über den bisherigen Zeitraum, keine Aussage über die Zukunft."}
    return {"level": "rot", "text": f"ETF vor dem Screener nach {m:.0f} Monaten: {amount} (vor Steuer). "
                                    "Rechnung über den bisherigen Zeitraum: Ein ETF-Sparplan hätte hier mehr gebracht, "
                                    "mit weniger Aufwand."}


def whole_depot_vs_etf(conn: sqlite3.Connection, profile: str, etf: pd.Series, today: pd.Timestamp) -> dict | None:
    """Gesamtes Profil (Cash + Positionen) gegen "Startkapital am Starttag komplett in den ETF".

    Nur sinnvoll, wenn alle Trades nach dem Anlegen des Profils liegen (kein importiertes Altdepot), sonst None.
    Zählt auch herumliegendes Cash, das der Trade-für-Trade-Vergleich nicht sieht.
    """
    p = conn.execute("SELECT * FROM profiles WHERE name=?", (profile,)).fetchone()
    if not p or etf.empty:
        return None
    start = pd.Timestamp(str(p["created"])[:10])
    first = conn.execute("SELECT MIN(date) AS d FROM trades WHERE profile=?", (profile,)).fetchone()["d"]
    if first and pd.Timestamp(first) < start:
        return None
    equity = float(p["cash"])
    for pos in conn.execute("SELECT * FROM positions WHERE profile=? AND open=1", (profile,)):
        df = data.load_prices(conn, pos["ticker"])
        px = float(df["Close"].iloc[-1]) if not df.empty else float(pos["entry_price"])
        try:
            fx = data.fx_rate(conn, pos["currency"])
        except RuntimeError:
            fx = float(pos["fx_entry"])
        equity += (pos["shares"] * px * fx if pos["side"] == "long"
                   else pos["shares"] * pos["entry_price"] * pos["fx_entry"])
    r = ret_between(etf, max(start, etf.index[0]), today)
    if r is None:
        return None
    from . import wochenbericht
    cfg = settings()
    capital = float(p["capital"])   # enthält spätere Einzahlungen
    # Startkapital ab Start im ETF, jede Einzahlung erst ab ihrem Tag (wie im Wochenbericht)
    deps = [(pd.Timestamp(d), a) for d, a in wochenbericht.deposits(conn, profile) if pd.Timestamp(d) >= start]
    etf_val = 0.0
    for d, a in [(start, capital - sum(a for _, a in deps))] + deps:
        rr = ret_between(etf, max(d, etf.index[0]), today) if d <= today else 0.0
        etf_val += a * (1 + (rr or 0.0)) * (1 - cfg["spread_pct"] / 100) - cfg["kauf_gebuehr"]
    return {"start": str(start.date()), "capital": capital, "equity": equity, "etf_value": etf_val,
            "diff": equity - etf_val, "pct": (equity / capital - 1) * 100 if capital else None,
            "etf_pct": (etf_val / capital - 1) * 100 if capital else None}


# ------------------------------------------------------------------ Vorwärtstest der Signale gegen ETF

def journal_vs_etf(conn: sqlite3.Connection, df: pd.DataFrame | None = None) -> dict:
    """Ausgewertete Signale (ohne überlappende) gegen den ETF vom Kauftag bis zum Ausstieg, nach Kosten."""
    cfg = settings()
    etf, _ = etf_series(conn)
    if df is None:
        df = pd.read_sql_query("SELECT * FROM signal_journal", conn)
    if df.empty or "net_pct" not in df or etf.empty:
        return {"n": 0}
    done = df[df["net_pct"].notna() & (pd.to_numeric(df["overlap"], errors="coerce").fillna(0) == 0)]
    rows = []
    for _, r in done.iterrows():
        d0 = pd.Timestamp(r["bar_date"] or r["date"])
        er = ret_between(etf, d0, r["exit_date"])
        if er is None:
            continue
        sign = 1 if r["side"] == "long" else -1
        rows.append({"setup": r["setup"], "horizon": r["horizon"], "net": float(r["net_pct"]),
                     "etf": sign * er * 100 - cfg["spread_pct"]})
    if not rows:
        return {"n": 0}
    x = pd.DataFrame(rows)
    by = []
    for (setup, hz), g in x.groupby(["setup", "horizon"]):
        by.append({"setup": setup, "horizon": hz, "n": len(g), "avg_net_pct": float(g["net"].mean()),
                   "avg_etf_pct": float(g["etf"].mean()), "beat_rate": float((g["net"] > g["etf"]).mean() * 100)})
    return {"n": len(x), "avg_net_pct": float(x["net"].mean()), "avg_etf_pct": float(x["etf"].mean()),
            "beat_rate": float((x["net"] > x["etf"]).mean() * 100), "rows": by}


# ------------------------------------------------------------------ ETF kaufen und halten (Backtest-Maßstab)

def basiszins(year: int) -> float:
    s = config.settings().get("savings", {})
    hist = {int(k): float(v) for k, v in (s.get("basiszins_hist") or {}).items()}
    if year < 2018:
        return 0.0   # Vorabpauschale gibt es erst seit der Investmentsteuerreform 2018
    return hist.get(year, float(s.get("basiszins_pct", 0.0)))


def _vap_factor(lot_day: pd.Timestamp, year: int) -> float:
    """§ 18 Abs. 2 InvStG: im Jahr des Erwerbs mindert sich die Vorabpauschale um 1/12 je vollem Monat vor dem
    Erwerbsmonat."""
    if lot_day.year < year:
        return 1.0
    if lot_day.year > year:
        return 0.0
    return (13 - lot_day.month) / 12


def etf_buy_hold(series: pd.Series, capital: float, start, end, allowance: float = 1000.0,
                 church_tax: float = 0.0, with_tax: bool = True, with_costs: bool = True,
                 harvest_allowance: bool = False, harvest_fee: float = 1.0) -> dict:
    """Startkapital am ersten Tag in den ETF, halten bis `end`. Jährlich Vorabpauschale (thesaurierender Fonds,
    Basiszins × 0,7 × Rücknahmepreis am Jahresanfang, höchstens der Wertzuwachs des Jahres, im Kaufjahr um 1/12 je
    vollem Monat vor dem Kauf gekürzt, davon 70 % steuerpflichtig), am Ende Verkauf mit Steuer auf den Gewinn
    abzüglich bereits versteuerter Vorabpauschalen.

    harvest_allowance: wie das Screener-Depot den Freibetrag jedes Jahr nutzen (docs/kern-optimierung.md, Runde 18
    B): am letzten Handelstag im Dezember so viel Gewinn realisieren (FIFO), wie vom Freibetrag des Jahres nach der
    Vorabpauschale übrig ist, und sofort zurückkaufen. Kosten: je eine Order (harvest_fee) für Verkauf und Kauf und
    der Spread auf beiden Seiten (nur mit with_costs). Für die Depot-Vergleiche (depotsim) Standard, sonst aus.

    Gibt {"years": {Jahr: Wert Ende}, "years_net": {Jahr: Wert nach Verkauf}, "final_pre_tax", "final_after_tax",
    "tax_paid", "monthly": Reihe, "monthly_net": Reihe, "harvest_costs", "vap": {Jahr: Vorabpauschale}} zurück. *_net = was nach Verkauf an dem Tag
    bliebe (Verkaufs-Spread, gezahlte Vorabpauschalen-Steuer und Steuer auf den Buchgewinn abgezogen), derselbe
    Maßstab wie die Monatswerte der Depot-Simulation.
    """
    cfg = settings()
    full = series.dropna()
    s = full[(full.index >= pd.Timestamp(start)) & (full.index <= pd.Timestamp(end))]
    if s.empty:
        return {"years": {}, "years_net": {}, "final_pre_tax": capital, "final_after_tax": capital, "tax_paid": 0.0,
                "monthly": pd.Series(dtype=float), "monthly_net": pd.Series(dtype=float), "harvest_costs": 0.0}
    fee = cfg["kauf_gebuehr"] if with_costs else 0.0
    h_fee = harvest_fee if with_costs else 0.0
    half_spread = cfg["spread_pct"] / 200 if with_costs else 0.0
    d0 = s.index[0]
    lots = [[(capital - fee) * (1 - half_spread) / s.iloc[0], capital, 0.0, d0]]   # Stück, Einstand, VAP, Kauftag
    tax_paid = 0.0
    harvest_costs = 0.0
    tax_events: list[tuple[pd.Timestamp, float]] = []   # (Tag, gezahlte Steuer) für die Monatswerte nach Steuer
    unit_events: list[tuple[pd.Timestamp, list]] = [(d0, [l[:] for l in lots])]
    states: dict[int, dict] = {}
    pots = {"stock_loss_pot": 0.0, "general_loss_pot": 0.0}

    def state(y):
        if y not in states:
            states[y] = {"profile": "etf", "year": y, "allowance_used": 0.0, **pots,
                         "tax_paid": 0.0, "taxed_stock_base": 0.0, "taxed_other_base": 0.0}
        return states[y]

    def units_now() -> float:
        return sum(l[0] for l in lots)

    def jan_price(y: int) -> float:
        """Rücknahmepreis zu Beginn des Jahres: letzter Kurs vor dem 1. 1. (auch vor dem Kauf), sonst der erste."""
        prev = full[full.index < pd.Timestamp(y, 1, 1)]
        return float(prev.iloc[-1]) if len(prev) else float(full[full.index.year == y].iloc[0])

    years: dict[int, float] = {}
    vap_years: dict[int, float] = {}
    for y, g in s.groupby(s.index.year):
        d_last = g.index[-1]
        p = float(g.iloc[-1])
        year_end = d_last.month == 12 and d_last < s.index[-1]
        if with_tax and harvest_allowance and year_end:
            # Freibetrag des Jahres, der nach der Vorabpauschale (im Januar verrechnet) noch frei ist
            free = max(0.0, allowance - state(y)["allowance_used"])
            target = free / (1 - ETF_TAX_EXEMPTION)   # Bruttogewinn, der steuerfrei bleibt
            realized, sold_units, sold_basis, new = 0.0, 0.0, 0.0, []
            for l in lots:
                g_unit = p * (1 - half_spread) - (l[1] + l[2]) / l[0]
                if realized >= target - 0.01 or g_unit <= 0:
                    new.append(l)
                    continue
                take = min(l[0], (target - realized) / g_unit)
                frac = take / l[0]
                realized += take * g_unit
                sold_units += take
                sold_basis += (l[1] + l[2]) * frac
                if l[0] - take > 1e-12:
                    new.append([l[0] - take, l[1] * (1 - frac), l[2] * (1 - frac), l[3]])
            sold_val = sold_units * p
            if sold_val > 50 and realized > 2 * h_fee + sold_val * 2 * half_spread:
                proceeds = sold_val * (1 - half_spread) - h_fee
                pnl = proceeds - sold_basis
                res = tax.apply(state(y), tax.taxable_part(pnl, "etf"), False, allowance, church_tax)
                pots.update(stock_loss_pot=state(y)["stock_loss_pot"], general_loss_pot=state(y)["general_loss_pot"])
                tax_paid += res.tax
                if res.tax:
                    tax_events.append((d_last, res.tax))
                new_units = (proceeds - h_fee) * (1 - half_spread) / p
                harvest_costs += sold_val - new_units * p
                new.append([new_units, proceeds, 0.0, d_last])
                lots = new
                unit_events.append((d_last, [l[:] for l in lots]))
        years[y] = units_now() * p
        if with_tax and year_end:
            pj = jan_price(y)
            vap_unit = max(0.0, min(pj * basiszins(y) / 100 * 0.7, p - pj))
            vap = 0.0
            for l in lots:
                v = l[0] * vap_unit * _vap_factor(l[3], y)
                l[2] += v
                vap += v
            vap_years[y] = vap
            if vap > 0:
                st = state(y + 1)   # fällig im Januar des Folgejahres
                res = tax.apply(st, tax.taxable_part(vap, "etf"), False, allowance, church_tax)
                pots.update(stock_loss_pot=st["stock_loss_pot"], general_loss_pot=st["general_loss_pot"])
                tax_paid += res.tax   # zieht der Broker vom Verrechnungskonto ein, am Ende abgezogen
                nxt = s[s.index.year > y]
                due = nxt.index[0] if len(nxt) else d_last
                tax_events.append((due, res.tax))
            if vap > 0:   # höherer Einstand gilt ab dem Einzug der Steuer (Januar), nicht schon zum 31. 12.
                nxt = s[s.index.year > y]
                unit_events.append((nxt.index[0] if len(nxt) else d_last, [l[:] for l in lots]))
    pre = units_now() * s.iloc[-1] * (1 - half_spread)
    after = pre
    if with_tax:
        gain = pre - sum(l[1] + l[2] for l in lots)
        st = state(s.index[-1].year)
        res = tax.apply(st, tax.taxable_part(gain, "etf"), False, allowance, church_tax)
        tax_paid += res.tax
        after = pre - tax_paid

    me = s.resample("ME").last().dropna()
    me.index = [s.index[s.index <= d][-1] for d in me.index]   # echter letzter Handelstag des Monats

    def lots_at(d):
        cur = unit_events[0][1]
        for t, ls in unit_events:
            if t <= d:
                cur = ls
        return cur

    gross, net = {}, {}
    for d, px in me.items():
        ls = lots_at(d)
        val = sum(l[0] for l in ls) * float(px)
        gross[d] = val
        liq = val * (1 - half_spread)
        if with_tax:
            paid = sum(t for t_d, t in tax_events if t_d <= d)
            st = dict(states.get(d.year) or {"profile": "etf", "year": d.year, "allowance_used": 0.0, **pots,
                                             "tax_paid": 0.0, "taxed_stock_base": 0.0, "taxed_other_base": 0.0})
            g_ = liq - sum(l[1] + l[2] for l in ls)
            liq -= paid + tax.apply(st, tax.taxable_part(g_, "etf"), False, allowance, church_tax).tax
        net[d] = liq
    monthly = pd.Series(gross, dtype=float)
    monthly_net = pd.Series(net, dtype=float)
    if len(monthly_net):
        monthly_net.iloc[-1] = after if s.index[-1] == monthly_net.index[-1] else monthly_net.iloc[-1]
    years_net = monthly_net.groupby(monthly_net.index.year).last().to_dict() if len(monthly_net) else {}
    return {"years": years, "years_net": years_net, "final_pre_tax": pre, "final_after_tax": after,
            "tax_paid": tax_paid, "monthly": monthly, "monthly_net": monthly_net, "harvest_costs": harvest_costs,
            "vap": vap_years}


# ------------------------------------------------------------------ App

def saved_depot_backtests(conn: sqlite3.Connection, broker_key: str) -> dict:
    import json
    out = {}
    for r in conn.execute("SELECT * FROM backtest_depot WHERE broker=?", (broker_key,)):
        try:
            out[r["variant"]] = {**json.loads(r["result"]), "computed": r["computed"]}
        except ValueError:
            continue
    return out


def payload(conn: sqlite3.Connection, profile: str | None) -> dict:
    """Alles für die Karte "Screener gegen ETF" in der App."""
    from . import portfolio, scanner
    prof = portfolio.get_profile(conn, profile) if profile else portfolio.list_profiles(conn)[0]
    states = scanner.market_states(conn, ["us", "de"])
    return {
        "profile": prof["name"], "market_light": bool(prof.get("market_light")),
        "lights": {m: {"green": bool(st.bull), "text": st.text} for m, st in states.items()},
        "depot": depot_vs_etf(conn, prof["name"]),
        "journal": journal_vs_etf(conn),
        "backtest": saved_depot_backtests(conn, f"{prof['broker']}:{prof['tariff']}"),
    }
