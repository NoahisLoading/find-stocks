"""Runde 5: Screener-Regeln auf Sektor- und Länder-ETFs statt Einzelaktien (Vorab-Karte in docs/experimente.md).

Einmal im Monat werden die ETFs einer Gruppe nach Momentum geordnet, bis zu 3 Plätze werden mit den stärksten
gefüllt. Gerechnet wird ein kleines Depot wie bei Trade Republic (1 € je Order, Spread, Abgeltungsteuer mit
30 % Teilfreistellung, Freibetrag, allgemeiner Verlusttopf, Vorabpauschale) gegen den Welt-ETF nach Steuern.

Kurse: CSV mit ticker,date,close,adjclose (aus Yahoo, siehe Vorab-Karte) oder die Tabelle prices der Datenbank.
Gerechnet wird mit adjclose (Ausschüttungen wieder angelegt), US-Werte zum Euro-Dollar-Kurs in Euro.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import tax, vergleich

FX = "EURUSD=X"

# Stellvertreter (lange Kurshistorie) und was man bei Trade Republic tatsächlich kauft (UCITS).
GRUPPEN: dict[str, dict[str, str]] = {
    "sektor_us": {
        "XLB": "Grundstoffe", "XLE": "Energie", "XLF": "Finanzen", "XLI": "Industrie", "XLK": "Technologie",
        "XLP": "Basiskonsum", "XLU": "Versorger", "XLV": "Gesundheit", "XLY": "Zyklischer Konsum",
        "XLRE": "Immobilien", "XLC": "Kommunikation",
    },
    "sektor_eu": {
        "EXV1.DE": "Banken", "EXV2.DE": "Telekom", "EXV3.DE": "Technologie", "EXV4.DE": "Gesundheit",
        "EXV5.DE": "Autos", "EXV6.DE": "Rohstoffe", "EXV7.DE": "Chemie", "EXV8.DE": "Bau", "EXV9.DE": "Reisen",
        "EXH1.DE": "Öl und Gas", "EXH2.DE": "Finanzdienstleister", "EXH3.DE": "Nahrungsmittel",
        "EXH4.DE": "Industrie", "EXH5.DE": "Versicherungen", "EXH6.DE": "Medien", "EXH7.DE": "Haushaltsgüter",
        "EXH8.DE": "Handel", "EXH9.DE": "Versorger", "EXI5.DE": "Immobilien",
    },
    "laender": {
        "SPY": "USA", "EWJ": "Japan", "EWG": "Deutschland", "EWU": "Großbritannien", "EWQ": "Frankreich",
        "EWL": "Schweiz", "EWC": "Kanada", "EWA": "Australien", "EWZ": "Brasilien", "EWW": "Mexiko",
        "EWY": "Südkorea", "EWT": "Taiwan", "EWH": "Hongkong", "EWS": "Singapur", "EWN": "Niederlande",
        "EWI": "Italien", "EWP": "Spanien", "EWD": "Schweden", "FXI": "China", "INDA": "Indien",
        "EEM": "Schwellenländer",
    },
}
# Zusätzlicher, strengerer Maßstab: der breite ETF des eigenen Markts (eine Sektor-Rotation in US-Sektoren muss
# auch den S&P 500 schlagen, sonst kommt der Vorsprung nur daher, dass die USA besser liefen als die Welt).
MARKT_ETF = {"sektor_us": "SPY", "sektor_eu": "EXW1.DE"}
SPREAD = {"sektor_us": 0.15, "sektor_eu": 0.15, "laender": 0.25}
REGELN = {
    "V1_screener": "12-1-Momentum im obersten Fünftel, Kurs > MA200 und MA50 > MA200; raus unter Rang 60 % oder MA200",
    "V2_top3_12m": "die 3 stärksten nach 12-1-Momentum, nur bei Momentum > 0; raus außerhalb der besten 5",
    "V3_top3_6m": "wie V2 mit 6-Monats-Momentum",
}


def gruppen() -> dict[str, dict[str, str]]:
    g = dict(GRUPPEN)
    g["alle"] = {tk: name for grp in GRUPPEN.values() for tk, name in grp.items()}
    return g


def gruppe_von(ticker: str) -> str:
    for g, m in GRUPPEN.items():
        if ticker in m:
            return g
    return "laender"


def is_eur(ticker: str) -> bool:
    return ticker.upper().endswith((".DE", ".AS", ".PA", ".MI", ".F"))


# ------------------------------------------------------------------ Daten

def load_csv(path: str) -> tuple[dict[str, pd.Series], pd.Series, dict[str, pd.Series]]:
    """Gibt (adjclose in Euro je Ticker, EURUSD, close in Handelswährung je Ticker) zurück."""
    df = pd.read_csv(path, parse_dates=["date"])
    df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None).dt.normalize()
    df = df.dropna(subset=["close"]).sort_values(["ticker", "date"]).drop_duplicates(["ticker", "date"], keep="last")
    fx = despike(df[df.ticker == FX].set_index("date")["close"], 0.05)
    fx = fx[(fx > 0.7) & (fx < 1.8)]
    adj, raw = {}, {}
    for tk, g in df[df.ticker != FX].groupby("ticker"):
        g = g.set_index("date")
        a = despike(g["adjclose"].where(g["adjclose"] > 0, g["close"]).astype(float))
        raw[tk] = g["close"].astype(float)
        adj[tk] = a if is_eur(tk) else to_eur(a, fx)
    return adj, fx, raw


def despike(s: pd.Series, jump: float = 0.10) -> pd.Series:
    """Entfernt einzelne Ausreißer-Tage von Yahoo (Kurs springt und ist am nächsten Tag wieder da)."""
    s = s[s > 0]
    prev, nxt = s.shift(1), s.shift(-1)
    bad = ((s / prev - 1).abs() > jump) & ((nxt / prev - 1).abs() < jump / 3) & ((s / nxt - 1).abs() > jump)
    return s[~bad.fillna(False)]


def to_eur(s: pd.Series, fx: pd.Series) -> pd.Series:
    return (s / fx.reindex(s.index, method="ffill")).dropna()


def welt_etf(adj: dict[str, pd.Series], raw: dict[str, pd.Series]) -> pd.Series:
    """Wie in der App: VWCE, davor EUNL, davor SPY (mit Ausschüttungen)."""
    s = vergleich.settings()
    parts = []
    for tk in [s["etf"]] + s["rueckwaerts"]:
        if tk in adj:
            parts.append((tk, raw[tk] if is_eur(tk) else adj[tk]))
    out, _ = vergleich.chain(parts)
    return out


# ------------------------------------------------------------------ Signale

@dataclass
class Features:
    close: pd.DataFrame
    mom12: pd.DataFrame
    mom6: pd.DataFrame
    ma50: pd.DataFrame
    ma200: pd.DataFrame


def features(prices: dict[str, pd.Series]) -> Features:
    c = pd.DataFrame(prices).sort_index().ffill(limit=5)
    # nur Tage, an denen mindestens die Hälfte der ETFs handelt (US- und deutsche Feiertage)
    c = c[c.notna().sum(axis=1) >= max(1, c.notna().sum(axis=1).max() // 2)]
    return Features(close=c, mom12=c.shift(21) / c.shift(252) - 1, mom6=c / c.shift(126) - 1,
                    ma50=c.rolling(50, min_periods=50).mean(), ma200=c.rolling(200, min_periods=200).mean())


def decision_days(index: pd.DatetimeIndex, offset: int) -> list[pd.Timestamp]:
    """Je Monat der (offset+1)-te Handelstag."""
    s = pd.Series(index, index=index)
    out = []
    for _, g in s.groupby([index.year, index.month]):
        if len(g) > offset:
            out.append(g.iloc[offset])
    return out


def targets(rule: str, f: Features, day: pd.Timestamp, held: list[str], slots: int = 3) -> tuple[list[str], list[str]]:
    """Gibt (verkaufen, kaufen in dieser Reihenfolge) zurück."""
    mom = (f.mom6 if rule == "V3_top3_6m" else f.mom12).loc[day].dropna()
    if mom.empty:
        return list(held), []
    if rule == "V1_screener":
        pct = mom.rank(pct=True)
        c, m50, m200 = f.close.loc[day], f.ma50.loc[day], f.ma200.loc[day]
        trend = (c > m200) & (m50 > m200)
        sell = [tk for tk in held if pct.get(tk, 0) < 0.6 or not (c.get(tk, np.nan) > m200.get(tk, np.nan))]
        keep = [tk for tk in held if tk not in sell]
        cands = [tk for tk in pct.sort_values(ascending=False).index
                 if pct[tk] >= 0.8 and bool(trend.get(tk, False)) and tk not in keep]
        return sell, cands[: max(0, slots - len(keep))]
    order = list(mom.sort_values(ascending=False).index)
    top5 = set(order[:5])
    sell = [tk for tk in held if tk not in top5 or not mom.get(tk, -1) > 0]
    keep = [tk for tk in held if tk not in sell]
    cands = [tk for tk in order[:slots] if mom[tk] > 0 and tk not in keep]
    return sell, cands[: max(0, slots - len(keep))]


# ------------------------------------------------------------------ Depot

@dataclass
class Rahmen:
    capital: float = 1600.0
    slots: int = 3
    allowance: float = 1000.0
    fee: float = 1.0
    with_tax: bool = True
    with_costs: bool = True


def simulate(rule: str, f: Features, start, end, offset: int = 0, cfg: Rahmen | None = None,
             spreads: dict[str, float] | None = None) -> dict:
    cfg = cfg or Rahmen()
    spreads = spreads or {}
    idx = f.close.index
    idx = idx[(idx >= pd.Timestamp(start)) & (idx <= pd.Timestamp(end))]
    if len(idx) < 30:
        return {}
    days = set(decision_days(idx, offset))
    rate = tax.combined_rate(0.0)
    cash = cfg.capital
    pos: dict[str, dict] = {}
    states: dict[int, dict] = {}
    pots = {"stock_loss_pot": 0.0, "general_loss_pot": 0.0}
    log = {"orders": 0, "fees": 0.0, "spread": 0.0, "tax": 0.0, "hold_days": [], "wins": 0, "sells": 0}
    monthly: dict[pd.Timestamp, float] = {}
    pending: tuple[list[str], list[str]] | None = None

    def st(y):
        if y not in states:
            states[y] = {"profile": "etf", "year": y, "allowance_used": 0.0, **pots, "tax_paid": 0.0,
                         "taxed_stock_base": 0.0, "taxed_other_base": 0.0}
        return states[y]

    def pay_tax(y, pnl):
        nonlocal cash
        if not cfg.with_tax:
            return
        s = st(y)
        t = tax.apply(s, tax.taxable_part(pnl, "etf"), False, cfg.allowance).tax
        pots.update(stock_loss_pot=s["stock_loss_pot"], general_loss_pot=s["general_loss_pot"])
        cash -= t
        log["tax"] += t

    def px(tk, d):
        v = f.close.at[d, tk] if tk in f.close.columns else np.nan
        return float(v) if np.isfinite(v) else np.nan

    def value(d):
        v = cash
        for tk, p in pos.items():
            x = px(tk, d)
            v += p["units"] * (x if np.isfinite(x) else p["last"])
        return v

    def sell(tk, d):
        nonlocal cash
        p = pos.pop(tk)
        x = px(tk, d)
        x = x if np.isfinite(x) else p["last"]
        gross = p["units"] * x
        sp = gross * spreads.get(tk, 0.2) / 200 if cfg.with_costs else 0.0
        fee = cfg.fee if cfg.with_costs else 0.0
        proceeds = gross - sp - fee
        cash += proceeds
        pnl = proceeds - p["basis"] - p["vap"]
        pay_tax(d.year, pnl)
        log.update(orders=log["orders"] + 1, fees=log["fees"] + fee, spread=log["spread"] + sp,
                   sells=log["sells"] + 1, wins=log["wins"] + int(proceeds > p["basis"]))
        log["hold_days"].append((d - p["day"]).days)

    def buy(tk, d):
        nonlocal cash
        x = px(tk, d)
        if not np.isfinite(x) or x <= 0:
            return
        equity = value(d)
        alloc = min(cash, equity / cfg.slots)
        fee = cfg.fee if cfg.with_costs else 0.0
        if alloc < 50 + fee:
            return
        unit = x * (1 + (spreads.get(tk, 0.2) / 200 if cfg.with_costs else 0.0))
        units = (alloc - fee) / unit
        cash -= alloc
        log.update(orders=log["orders"] + 1, fees=log["fees"] + fee, spread=log["spread"] + units * (unit - x))
        pos[tk] = {"units": units, "basis": alloc, "day": d, "vap": 0.0, "last": x, "year_start": alloc}

    prev = None
    for d in idx:
        if prev is not None and d.year != prev.year and cfg.with_tax:
            # Vorabpauschale für Positionen über den Jahreswechsel (ab 2018), fällig im Januar
            for tk, p in pos.items():
                v_end = p["units"] * p["last"]
                bz = vergleich.basiszins(prev.year)
                months = 12 if p["day"].year < prev.year else 13 - p["day"].month
                vap = max(0.0, min(p["year_start"] * bz / 100 * 0.7 * months / 12, v_end - p["year_start"]))
                if vap > 0:
                    pay_tax(d.year, vap)
                    p["vap"] += vap
            for p in pos.values():
                p["year_start"] = p["units"] * p["last"]
        if pending is not None:
            out, inn = pending
            for tk in out:
                if tk in pos:
                    sell(tk, d)
            for tk in inn:
                if tk not in pos and len(pos) < cfg.slots:
                    buy(tk, d)
            pending = None
        for tk, p in pos.items():
            x = px(tk, d)
            if np.isfinite(x):
                p["last"] = x
        if d in days:
            pending = targets(rule, f, d, list(pos), cfg.slots)
        if prev is not None and d.month != prev.month:
            monthly[prev] = value(prev)
        prev = d
    end_d = idx[-1]
    pre_tax = value(end_d)
    for tk in list(pos):
        sell(tk, end_d)
    monthly[end_d] = cash
    m = pd.Series(monthly).sort_index()
    years = max((end_d - idx[0]).days / 365.25, 1e-9)
    return {"start": idx[0], "end": end_d, "final_pre_tax": pre_tax, "final": cash,
            "cagr": (cash / cfg.capital) ** (1 / years) * 100 - 100, "dd": float((m / m.cummax() - 1).min() * 100),
            "orders": log["orders"], "fees": log["fees"], "spread": log["spread"], "tax": log["tax"],
            "hold_days": float(np.median(log["hold_days"])) if log["hold_days"] else None,
            "win_rate": log["wins"] / max(log["sells"], 1) * 100, "monthly": m, "rate": rate}


def etf_benchmark(etf: pd.Series, start, end, capital: float = 1600.0) -> dict:
    r = vergleich.etf_buy_hold(etf, capital, start, end)
    s = etf[(etf.index >= pd.Timestamp(start)) & (etf.index <= pd.Timestamp(end))]
    years = max((s.index[-1] - s.index[0]).days / 365.25, 1e-9)
    m = r["monthly"]
    return {"final": r["final_after_tax"], "cagr": (r["final_after_tax"] / capital) ** (1 / years) * 100 - 100,
            "dd": float((m / m.cummax() - 1).min() * 100)}


def runs(rule: str, f: Features, start, end, spreads, n: int = 20) -> dict:
    res = [simulate(rule, f, start, end, k, spreads=spreads) for k in range(n)]
    res = [r for r in res if r]
    c = np.array([r["cagr"] for r in res])
    return {"median": float(np.median(c)), "p10": float(np.percentile(c, 10)), "p90": float(np.percentile(c, 90)),
            "dd": float(np.median([r["dd"] for r in res])), "orders_pa": float(np.median(
                [r["orders"] / max((r["end"] - r["start"]).days / 365.25, 1e-9) for r in res])),
            "hold": float(np.nanmedian([r["hold_days"] or np.nan for r in res])),
            "cagr": c, "res": res}


ZEITRAEUME = [("2008–2026", "2008-01-01", None), ("2008–2016", "2008-01-01", "2016-12-31"),
              ("2017–2026", "2017-01-01", None), ("2012–2026", "2012-01-01", None)]


def evaluate(adj: dict[str, pd.Series], raw: dict[str, pd.Series], n: int = 20) -> pd.DataFrame:
    etf = welt_etf(adj, raw)
    last = min(etf.index[-1], max(s.index[-1] for s in adj.values()))
    rows = []
    for grp, members in gruppen().items():
        prices = {tk: adj[tk] for tk in members if tk in adj}
        f = features(prices)
        spreads = {tk: SPREAD[gruppe_von(tk)] for tk in prices}
        for rule in REGELN:
            row = {"gruppe": grp, "regel": rule, "etfs": len(prices)}
            for label, a, b in ZEITRAEUME:
                b = pd.Timestamp(b) if b else last
                r = runs(rule, f, a, b, spreads, n)
                e = etf_benchmark(etf, r["res"][0]["start"], r["res"][0]["end"])
                row.update({f"{label} median": r["median"], f"{label} p10": r["p10"], f"{label} p90": r["p90"],
                            f"{label} etf": e["cagr"], f"{label} schlägt": float((r["cagr"] > e["cagr"]).mean() * 100),
                            f"{label} dd": r["dd"], f"{label} etf_dd": e["dd"]})
                if grp in MARKT_ETF and MARKT_ETF[grp] in adj:
                    mk = etf_benchmark(adj[MARKT_ETF[grp]], r["res"][0]["start"], r["res"][0]["end"])
                    row.update({f"{label} markt": mk["cagr"], f"{label} markt_dd": mk["dd"],
                                f"{label} schlägt markt": float((r["cagr"] > mk["cagr"]).mean() * 100)})
                if label == "2008–2026":
                    row.update(orders_pa=r["orders_pa"], hold=r["hold"])
            row["bestanden"] = passes(row)
            rows.append(row)
    return pd.DataFrame(rows)


def passes(row: dict) -> bool:
    ok = all(row[f"{p} median"] > row[f"{p} etf"] for p in ("2008–2026", "2008–2016", "2017–2026"))
    return bool(ok and row["2008–2026 schlägt"] >= 60 and row["2008–2026 dd"] >= row["2008–2026 etf_dd"] - 5)


# ------------------------------------------------------------------ App: US-Sektor-Rotation (Kandidat aus Runde 5)

# Was man bei Trade Republic statt der US-Stellvertreter kauft (SPDR S&P U.S. Select Sector UCITS, thesaurierend,
# gleicher Index wie der US-ETF). Für Immobilien gibt es keinen passenden Select-Sector-UCITS.
UCITS_US: dict[str, dict[str, str]] = {
    "XLB": {"name": "SPDR S&P U.S. Materials Select Sector UCITS", "isin": "IE00BWBXM831", "xetra": "ZPDM"},
    "XLE": {"name": "SPDR S&P U.S. Energy Select Sector UCITS", "isin": "IE00BWBXM492", "xetra": "ZPDE"},
    "XLF": {"name": "SPDR S&P U.S. Financials Select Sector UCITS", "isin": "IE00BWBXM500", "xetra": "ZPDF"},
    "XLI": {"name": "SPDR S&P U.S. Industrials Select Sector UCITS", "isin": "IE00BWBXM724", "xetra": "ZPDI"},
    "XLK": {"name": "SPDR S&P U.S. Technology Select Sector UCITS", "isin": "IE00BWBXM948", "xetra": "ZPDT"},
    "XLP": {"name": "SPDR S&P U.S. Consumer Staples Select Sector UCITS", "isin": "IE00BWBXM385", "xetra": "ZPDS"},
    "XLU": {"name": "SPDR S&P U.S. Utilities Select Sector UCITS", "isin": "IE00BWBXMB69", "xetra": "ZPDU"},
    "XLV": {"name": "SPDR S&P U.S. Health Care Select Sector UCITS", "isin": "IE00BWBXM617", "xetra": "ZPDH"},
    "XLY": {"name": "SPDR S&P U.S. Consumer Discretionary Select Sector UCITS", "isin": "IE00BWBXM278",
            "xetra": "ZPDD"},
    "XLC": {"name": "SPDR S&P U.S. Communication Services Select Sector UCITS", "isin": "IE00BFWFPX50",
            "xetra": "ZPDK"},
}

# Ergebnis Runde 5 (docs/experimente.md), Regel V2 auf US-Sektoren, Median von 20 Läufen nach Kosten und Steuern
BACKTEST_US = {
    "zeilen": [
        {"zeitraum": "2008–2026", "rotation": 12.9, "welt": 8.6, "sp500": 11.8},
        {"zeitraum": "2008–2016", "rotation": 13.8, "welt": 7.0, "sp500": 10.5},
        {"zeitraum": "2017–2026", "rotation": 12.8, "welt": 10.7, "sp500": 12.9},
        {"zeitraum": "2012–2026", "rotation": 14.1, "welt": 11.7, "sp500": 14.5},
    ],
    "dd": {"rotation": -20, "welt": -35, "sp500": -35},
    "orders_pa": 8,
}


def tickers() -> list[str]:
    """Für den Tageslauf: Kurse der US-Sektor-ETFs (Stellvertreter, nur für die Rangliste)."""
    return list(GRUPPEN["sektor_us"])


def model_holdings(f: Features, rule: str = "V2_top3_12m", slots: int = 3) -> dict:
    """Spielt die Regel über die geladene Historie nach (Entscheidung am 1. Handelstag des Monats) und gibt die
    heutigen Plätze und die letzten Wechsel zurück. Ohne Depot und Kosten, nur welche ETFs die Regel hält."""
    held: list[str] = []
    changes: list[dict] = []
    days = [d for d in decision_days(f.close.index, 0) if f.mom12.loc[d].notna().sum() >= 5]
    for d in days:
        out, inn = targets(rule, f, d, held, slots)
        held = [tk for tk in held if tk not in out]
        for tk in inn:
            if len(held) < slots:
                held.append(tk)
        if out or inn:
            changes.append({"date": str(d.date()), "raus": out, "rein": inn})
    nxt = (f.close.index[-1] + pd.offsets.MonthBegin(1)).date() if len(f.close) else None
    return {"held": held, "changes": changes[-6:], "last_decision": str(days[-1].date()) if days else None,
            "next_decision": str(nxt) if nxt else None}


def ranking(f: Features, names: dict[str, str], held: list[str]) -> list[dict]:
    if f.close.empty:
        return []
    d = f.close.index[-1]
    mom = f.mom12.loc[d].dropna().sort_values(ascending=False)
    out = []
    for i, tk in enumerate(mom.index, 1):
        c, m200 = f.close.at[d, tk], f.ma200.at[d, tk]
        m6 = f.mom6.at[d, tk]
        out.append({"ticker": tk, "name": names.get(tk, tk), "platz": i, "mom12": float(mom[tk] * 100),
                    "mom6": float(m6 * 100) if np.isfinite(m6) else None,
                    "ueber_ma200": bool(c > m200) if np.isfinite(m200) else None, "im_modell": tk in held,
                    "ucits": UCITS_US.get(tk)})
    return out


def payload(conn) -> dict:
    """Für die App (Heatmap-Tab): heutige Rangliste der US-Sektoren und die Plätze der Regel V2."""
    from . import data

    fx = data.fx_series(conn)
    prices = {}
    for tk in tickers():
        df = data.load_prices(conn, tk)
        if not df.empty and not fx.empty:
            prices[tk] = to_eur(df["Close"].astype(float), fx)
    names = GRUPPEN["sektor_us"]
    if len(prices) < 5:
        return {"available": False, "missing": [tk for tk in tickers() if tk not in prices], "backtest": BACKTEST_US}
    f = features(prices)
    m = model_holdings(f)
    return {"available": True, "date": str(f.close.index[-1].date()), **m,
            "ranking": ranking(f, names, m["held"]), "backtest": BACKTEST_US, "regel": REGELN["V2_top3_12m"]}


def _fmt(v: float) -> str:
    return f"{v:+.1f}".replace(".", ",")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--kurse", required=True, help="CSV(.gz) mit ticker,date,close,adjclose")
    ap.add_argument("--laeufe", type=int, default=20)
    ap.add_argument("--csv", help="Ergebnis zusätzlich als CSV speichern")
    a = ap.parse_args(argv)
    adj, _fx, raw = load_csv(a.kurse)
    print("Kurse ab:", {tk: str(s.index[0].date()) for tk, s in sorted(adj.items())})
    df = evaluate(adj, raw, a.laeufe)
    if a.csv:
        df.to_csv(a.csv, index=False)
    for _, r in df.iterrows():
        parts = [f"{r['gruppe']:<10} {r['regel']:<12}"]
        for label, *_ in ZEITRAEUME:
            parts.append(f"{label}: {_fmt(r[label + ' median'])} (ETF {_fmt(r[label + ' etf'])}, "
                         f"{r[label + ' schlägt']:.0f} %)")
        parts.append(f"DD {r['2008–2026 dd']:.0f} (ETF {r['2008–2026 etf_dd']:.0f})")
        if pd.notna(r.get("2008–2026 markt")):
            parts.append("Markt-ETF " + ", ".join(f"{label} {_fmt(r[label + ' markt'])} ({r[label + ' schlägt markt']:.0f} %)"
                                                  for label, *_ in ZEITRAEUME))
        parts.append(f"{r['orders_pa']:.0f} Orders/J, {r['hold']:.0f} Tage, {'BESTANDEN' if r['bestanden'] else '-'}")
        print(" | ".join(parts))


if __name__ == "__main__":
    main()
