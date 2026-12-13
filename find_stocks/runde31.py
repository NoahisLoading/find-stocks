"""Runde 31: Dollar-Index als Warnsignal (Vorab-Karte in docs/experimente.md).

These aus einem Video: Steigt der US-Dollar-Index (DXY), wird weltweit Geld knapp und Aktien fallen, also den DXY im
Blick behalten. Geprüft wird das in zwei Formen:

Teil A (kern):  Welt-ETF-Ersatz S&P 500 Total Return ganz halten oder in Bargeld, je nach Dollar-Regel, monatliche
                Entscheidung, in USD seit 1990 und aus Sicht eines Euro-Anlegers seit 1999 (Rahmen wie Runde 11 A).
Teil B (aktien): Standardregel im Depot (3 Plätze, 1.600 €, zeitpunktgenau) mit Kaufsperre bei steigendem Dollar
                und mit einer Absicherung (Short S&P 500), solange der Dollar steigt (Rahmen wie Runde 29).

    python -m find_stocks.runde31 kern [--cache ~/.find_stocks/makro] [--aus runde31]
    python -m find_stocks.runde31 aktien --db KOPIE.db --zeitpunktgenau [--aus runde31]
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import runde11

DXY = "DX-Y.NYB"
RULES = ["T0_trend", "D1_dollar_6m", "D2_dollar_trend", "D3_dollar_3m", "D4_dollar_und_trend", "D5_dollar6m_und_trend"]
TESTED = [r for r in RULES if r != "T0_trend"]


# ---------------- Regeln ----------------

def dollar_flags(dxy: pd.Series, spx: pd.Series, days: pd.DatetimeIndex) -> pd.DataFrame:
    """Je Tag True = „Risiko aus“. Nur Schlusskurse bis zum Vortag (shift(1) nach dem Auffüllen auf `days`)."""
    def prev(s: pd.Series) -> pd.Series:
        s = s.astype(float)
        return s.reindex(s.index.union(days)).ffill().shift(1).reindex(days) > 0.5

    dma = dxy.rolling(200, min_periods=200).mean()
    d6 = (dxy / dxy.shift(126) - 1 > 0.06).astype(float).where(dxy.shift(126).notna())
    d3 = (dxy / dxy.shift(63) - 1 > 0.04).astype(float).where(dxy.shift(63).notna())
    dtr = (dxy > dma).astype(float).where(dma.notna())
    sma = spx.rolling(200, min_periods=200).mean()
    t0 = (spx < sma).astype(float).where(sma.notna())
    f = pd.DataFrame({"T0_trend": prev(t0), "D1_dollar_6m": prev(d6), "D2_dollar_trend": prev(dtr),
                      "D3_dollar_3m": prev(d3)}, index=days)
    f["D4_dollar_und_trend"] = f["D2_dollar_trend"] & f["T0_trend"]
    f["D5_dollar6m_und_trend"] = f["D1_dollar_6m"] & f["T0_trend"]
    return f.fillna(False)


# ---------------- Teil A ----------------

def _judge(tab: pd.DataFrame, full: str, halves: list[str]) -> pd.DataFrame:
    """Kriterium wie Runde 11 Teil A."""
    t = tab.set_index(["regel", "zeitraum"])
    bh = "kaufen_halten"
    out = []
    for r in TESTED:
        k1 = t.loc[(r, full), "rueckgang"] >= t.loc[(bh, full), "rueckgang"] + 10
        k2 = t.loc[(r, full), "rendite"] >= t.loc[(bh, full), "rendite"] - 1.0
        k3 = all(t.loc[(r, h), "rueckgang"] > t.loc[(bh, h), "rueckgang"]
                 and t.loc[(r, h), "rendite"] >= t.loc[(bh, h), "rendite"] - 2.0 for h in halves)
        k4 = t.loc[(r, full), "sharpe"] >= t.loc[(bh, full), "sharpe"]
        out.append({"regel": r, "rückgang ≥ 10 P. kleiner": bool(k1), "rendite ≥ K&H − 1": bool(k2),
                    "beide Hälften": bool(k3), "sharpe ≥ K&H": bool(k4), "bestanden": bool(k1 and k2 and k3 and k4)})
    return pd.DataFrame(out)


def _table(px: pd.Series, flags: pd.DataFrame, rate: pd.Series, periods: dict, log=print) -> pd.DataFrame:
    rows = []
    never = pd.Series(False, index=px.index)
    for name in ["kaufen_halten"] + RULES:
        ro = never if name == "kaufen_halten" else flags[name].reindex(px.index).fillna(False)
        for pl, (a, b) in periods.items():
            res = [runde11.switch_sim(px, ro, rate, k, pd.Timestamp(a), pd.Timestamp(b)) for k in range(1, 21)]
            df = pd.DataFrame(res)
            rows.append({"regel": name, "zeitraum": pl, "rendite": round(df["cagr"].median(), 2),
                         "rendite_p10": round(df["cagr"].quantile(0.1), 2),
                         "rendite_p90": round(df["cagr"].quantile(0.9), 2),
                         "rueckgang": round(df["dd"].median(), 1), "sharpe": round(df["sharpe"].median(), 2), "risiko_aus_pct": round(df["aus_pct"].median(), 0),
                         "wechsel_pa": round(df["wechsel_pa"].median(), 2)})
        log(f"  {name} fertig")
    return pd.DataFrame(rows)


def run_kern(cache: Path, log=print) -> dict:
    tr = runde11.yahoo("^SP500TR", cache)
    spx = runde11.yahoo("^GSPC", cache)
    dxy = runde11.yahoo(DXY, cache)
    flags = dollar_flags(dxy, spx, tr.index)
    end = tr.index[-1]
    out = {"flags": flags}
    # USD seit 1990, Bargeld zum T-Bill-Satz
    tb = runde11.fred("TB3MS", cache)
    per_usd = {"1990–2026": ("1990-01-01", end), "1990–2007": ("1990-01-01", "2007-12-31"),
               "2008–2026": ("2008-01-01", end)}
    log("USD:")
    tab_usd = _table(tr, flags, tb, per_usd, log)
    out["usd"] = tab_usd
    out["usd_urteil"] = _judge(tab_usd, "1990–2026", ["1990–2007", "2008–2026"])
    # EUR seit 1999: S&P 500 TR in Euro, Bargeld zum 3-Monats-Interbankensatz Euroraum
    eurusd = runde11.fred("DEXUSEU", cache)          # USD je EUR
    tr_eur = (tr / eurusd.reindex(tr.index).ffill()).dropna()
    rate_eur = runde11.fred("IR3TIB01EZM156N", cache)
    flags_eur = flags.reindex(tr_eur.index).fillna(False)
    per_eur = {"1999–2026": ("1999-01-04", end), "1999–2012": ("1999-01-04", "2012-12-31"),
               "2013–2026": ("2013-01-01", end)}
    log("EUR:")
    tab_eur = _table(tr_eur, flags_eur, rate_eur, per_eur, log)
    out["eur"] = tab_eur
    out["eur_urteil"] = _judge(tab_eur, "1999–2026", ["1999–2012", "2013–2026"])
    # Wie hängen Dollar und Aktien zusammen? Folgerendite S&P 500 TR (USD und EUR) nach Dollar-Zustand
    out["folge"] = folgerendite(tr, tr_eur, flags)
    return out


def folgerendite(tr: pd.Series, tr_eur: pd.Series, flags: pd.DataFrame, h: int = 63) -> pd.DataFrame:
    """Mittlere Rendite der nächsten h Handelstage, je nachdem ob die Regel an ist (ab 1990). Nur zur Einordnung."""
    rows = []
    for cur, px in (("USD", tr), ("EUR", tr_eur)):
        px = px[px.index >= "1990-01-01"]
        fwd = (px.shift(-h) / px - 1) * 100
        for r in RULES:
            fl = flags[r].reindex(px.index).fillna(False)
            on, off = fwd[fl].dropna(), fwd[~fl].dropna()
            rows.append({"währung": cur, "regel": r, "an_pct_tage": round(100 * float(fl.mean()), 0),
                         "rendite_3m_wenn_an": round(float(on.mean()), 2) if len(on) else None,
                         "rendite_3m_wenn_aus": round(float(off.mean()), 2) if len(off) else None,
                         "anteil_negativ_wenn_an": round(100 * float((on < 0).mean()), 0) if len(on) else None,
                         "anteil_negativ_wenn_aus": round(100 * float((off < 0).mean()), 0) if len(off) else None})
    return pd.DataFrame(rows)


# ---------------- Teil B ----------------

def run_aktien(conn, cache: Path, markets, fm, position_eur=530.0, first_test_year=2012, split_year=2019, slots=3,
               capital=1600.0, runs=200, point_in_time=False, log=print) -> dict:
    from . import data, research, runde29
    from .research import Variant
    dfs, mk, sc, bench, shares = research.load(conn, markets)
    members = None
    if point_in_time:
        from . import survivorship
        members, _, note = survivorship.prepare(conn, dfs, mk, sc)
        log(note)
    log(f"Runde 31 über {len(dfs)} Aktien, Test ab {first_test_year}.")
    prep = research.prepare(dfs, mk, sc, bench, shares, members=members)   # Rang nur über damalige Mitglieder
    base = research.run_variant(prep, Variant("basis", "-", "Standardregel"), fm, position_eur, members=members)
    log(f"  {len(base)} Trades der Standardregel")
    closes = {tk: df["Close"] for tk, df in dfs.items()}
    spx = data.load_prices(conn, "SPY")["Close"].dropna()
    irx = data.load_prices(conn, "^IRX")["Close"]
    dxy = runde11.yahoo(DXY, cache)
    gspc = runde11.yahoo("^GSPC", cache)
    days = pd.bdate_range("1995-01-01", pd.Timestamp.today().normalize()).union(spx.index)
    fl = dollar_flags(dxy, gspc, days)

    def block(col):
        s = fl[col]
        return lambda r, held, d: not bool(s.asof(pd.Timestamp(d)))

    # Absicherung: Quote 1 ab dem Tag, an dem die Regel (mit Vortagswerten) anspringt, gilt ab dem Folgetag
    h = fl["D1_dollar_6m"].astype(float).reindex(spx.index).fillna(0.0)
    cfgs = {"basis": {}, "S1_sperre_dollar_6m": {"allow_fn": block("D1_dollar_6m")},
            "S2_sperre_dollar_trend": {"allow_fn": block("D2_dollar_trend")},
            "A1_absichern_dollar_6m": {"hedge": runde29.hedge_short(spx, irx, h)}}
    periods = [(f"{first_test_year}-01-01", None), (f"{first_test_year}-01-01", f"{split_year}-01-01"),
               (f"{split_year}-01-01", None)]
    dep = runde29.depot(conn, closes, base, fm, periods, slots, capital, runs, cfgs, log)
    full = f"{first_test_year}–2026"
    hl = [x for x in dep["zeitraum"].unique() if x != full]
    st = pd.Timestamp(f"{first_test_year}-01-01")
    an = {c: round(100 * float(fl[c][fl.index >= st].mean()), 0) for c in ("D1_dollar_6m", "D2_dollar_trend")}
    urt = runde29.judge(dep, full, hl)
    d = dep[dep["zeitraum"] == full].set_index("variante")
    urt["sharpe ≥ basis"] = [bool(d.loc[n, "sharpe_median"] >= d.loc["basis", "sharpe_median"]) for n in urt["variante"]]
    urt["sharpe ≥ ETF"] = [bool(d.loc[n, "sharpe_median"] >= d.loc[n, "etf_sharpe"]) for n in urt["variante"]]
    urt["bestanden"] = urt["bestanden"] & urt["sharpe ≥ basis"]
    return {"depot": dep, "urteil": urt, "an_pct": an}


def main(argv: list[str] | None = None) -> None:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde31")
    ap.add_argument("teil", choices=["kern", "aktien"])
    ap.add_argument("--db")
    ap.add_argument("--cache", default=str(Path.home() / ".find_stocks" / "makro"))
    ap.add_argument("--aus", default="runde31-ergebnis")
    ap.add_argument("--markt", nargs="+", default=["us", "de"])
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--zeitpunktgenau", action="store_true")
    a = ap.parse_args(argv)
    cache, outdir = Path(a.cache), Path(a.aus)
    outdir.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.max_rows", 300)
    if a.teil == "kern":
        r = run_kern(cache)
        for k in ("usd", "usd_urteil", "eur", "eur_urteil", "folge"):
            r[k].to_csv(outdir / f"kern-{k}.csv", index=False)
            print(f"\n{k}:\n" + r[k].to_string(index=False))
        return
    from . import db, fees
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model("tr", "bestpreis")
    r = run_aktien(conn, cache, a.markt, fm, runs=a.laeufe, point_in_time=a.zeitpunktgenau)
    tag = "pit-" if a.zeitpunktgenau else ""
    r["depot"].to_csv(outdir / f"{tag}depot.csv", index=False)
    r["urteil"].to_csv(outdir / f"{tag}urteil.csv", index=False)
    print("Regel an (Anteil Tage ab Testbeginn, %):", r["an_pct"])
    print(r["depot"].to_string(index=False))
    print(r["urteil"].to_string(index=False))


if __name__ == "__main__":
    main()
