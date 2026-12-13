"""Runde 29: Depot gegen Marktrückgänge schützen (Vorab-Karte in docs/experimente.md).

Teil A ändert nur, welche Signale das Depot nimmt (Streuung nach Sektor, Korrelation, Beta). Teil B lässt die
Aktien unverändert und legt ein Absicherungs-Konto auf den S&P 500 daneben (depotsim.DepotConfig.hedge):
dauerhafter Put, Short unter der 200-Tage-Linie, Volatility Targeting.

    python -m find_stocks.runde29 --db KOPIE.db [--zeitpunktgenau] [--laeufe 200] [--aus ORDNER]
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import config, data, depotsim, fees, research, runde4, runde20, vergleich
from .research import Variant

NAMES = ("basis", "K1_sektor_max1", "K2_korr_06", "B1_beta_12", "H1_put_dauer", "H2_ma200_absichern", "V1_vol_ziel")


@dataclass
class Hedge:
    """x: Gewinn/Verlust je Euro Nennwert und Tag (Kosten der Haltedauer schon abgezogen); h: Quote, am Schluss
    festgelegt, gilt ab dem nächsten Tag; trade_cost_pct: Spread je umgeschichtetem Euro Nennwert."""
    x: pd.Series
    h: pd.Series
    trade_cost_pct: float = 0.4


# ------------------------------------------------------------------ Absicherung (Teil B)

def _norm_cdf(z):
    return 0.5 * (1 + np.vectorize(math.erf)(np.asarray(z, dtype=float) / math.sqrt(2)))


def bs_put(s, k, t, r, sig):
    s, k, t, r, sig = (np.asarray(v, dtype=float) for v in (s, k, t, r, sig))
    t = np.maximum(t, 1e-6)
    d1 = (np.log(s / k) + (r + 0.5 * sig ** 2) * t) / (sig * np.sqrt(t))
    d2 = d1 - sig * np.sqrt(t)
    return k * np.exp(-r * t) * _norm_cdf(-d2) - s * _norm_cdf(-d1)


def short_carry(irx: pd.Series) -> pd.Series:
    """Finanzierung Turbo Put je Tag in Anteilen (wie Runde 22b: Marge − Referenzzins, mindestens 0,5 % p. a.)."""
    ko = config.brokers()["knockout"]
    fin = np.maximum(ko["financing_margin_pa"] - irx, ko.get("financing_floor_pa", 0.5))
    return fin / 100 / 252


def hedge_short(spx: pd.Series, irx: pd.Series, h: pd.Series) -> Hedge:
    r = spx.pct_change().fillna(0.0)
    x = -r - short_carry(irx.reindex(spx.index).ffill().fillna(2.0))
    return Hedge(x=x, h=h.reindex(spx.index).ffill().fillna(0.0), trade_cost_pct=config.brokers()["knockout"]["spread_pct"])


def h_ma200(spx: pd.Series, enter: float = 0.98) -> pd.Series:
    ma = spx.rolling(200, min_periods=200).mean()
    out, on = [], False
    for c, m in zip(spx.to_numpy(), ma.to_numpy()):
        if np.isfinite(m):
            if not on and c < enter * m:
                on = True
            elif on and c > m:
                on = False
        out.append(1.0 if on else 0.0)
    return pd.Series(out, index=spx.index)


def h_vol_target(spx: pd.Series, target: float = 0.15, step: float = 0.1) -> pd.Series:
    vol = spx.pct_change().rolling(21, min_periods=21).std() * math.sqrt(252)
    raw = (1 - target / vol).clip(lower=0, upper=1)
    fri = spx.index.to_series().dt.dayofweek.to_numpy()
    nxt = np.r_[fri[1:], 7]
    week_end = nxt <= fri          # letzter Handelstag der Woche
    out, cur = [], 0.0
    for v, we in zip(raw.to_numpy(), week_end):
        if we and np.isfinite(v) and (abs(v - cur) >= step or (v == 0 and cur > 0)):
            cur = float(v)
        out.append(cur)
    return pd.Series(out, index=spx.index)


def hedge_put(spx: pd.Series, vix: pd.Series, irx: pd.Series, every: int = 63, otm: float = 0.10,
              months: float = 0.25, skew: float = 6.0, spread: float = 0.03) -> Hedge:
    """Dauer-Put: alle `every` Handelstage einen Put (Laufzeit `months` Jahre, Basispreis 1 − otm) kaufen, den alten
    zum inneren Wert verfallen lassen. x = Wertänderung je Euro Nennwert (Nennwert = Indexstand beim Kauf)."""
    idx = spx.index
    sig = (vix.reindex(idx).ffill() + skew) / 100
    r = (irx.reindex(idx).ffill().fillna(2.0)) / 100
    s = spx.to_numpy(dtype=float)
    x = np.zeros(len(idx))
    k = s0 = t_left = None
    prev_val = 0.0
    for i in range(len(idx)):
        if k is not None:
            t_left -= 1 / 252
            val = max(k - s[i], 0.0) if t_left <= 1e-6 else float(bs_put(s[i], k, t_left, r.iat[i], sig.iat[i]))
            x[i] = (val - prev_val) / s0
            prev_val = val
        if i % every == 0 and np.isfinite(sig.iat[i]):
            # alten Put (fast verfallen) beim Rollen zum Wert verkaufen, neuen kaufen
            s0, k, t_left = s[i], s[i] * (1 - otm), months
            prev_val = float(bs_put(s0, k, t_left, r.iat[i], sig.iat[i]))
            x[i] -= spread * prev_val / s0
    return Hedge(x=pd.Series(x, index=idx), h=pd.Series(1.0, index=idx), trade_cost_pct=0.0)


# ------------------------------------------------------------------ Auswahl (Teil A)

def make_filters(dfs: dict[str, pd.DataFrame], mk: dict, sc: dict, bench: dict[str, pd.DataFrame]) -> dict:
    rets = pd.DataFrame({tk: df["Close"].pct_change() for tk, df in dfs.items()})
    beta = {}
    for tk, df in dfs.items():
        b = bench.get(mk.get(tk, "us"))
        if b is None or b.empty:
            continue
        rb = b["Close"].pct_change().reindex(rets.index)
        ra = rets[tk]
        cov = ra.rolling(252, min_periods=200).cov(rb)
        var = rb.rolling(252, min_periods=200).var()
        beta[tk] = (cov / var).shift(1)
    idx = rets.index

    def sector_ok(r, held, d):
        s = sc.get(r.ticker)
        return not s or s == "Unbekannt" or all(sc.get(h) != s for h in held)

    cache: dict = {}

    def corr_ok(r, held, d):
        if not held:
            return True
        pos = idx.searchsorted(d)  # nur Tage vor dem Kauftag
        win = rets.iloc[max(pos - 126, 0):pos]
        for h in held:
            key = (r.ticker, h, d) if r.ticker < h else (h, r.ticker, d)
            if key not in cache:
                a, b = win.get(r.ticker), win.get(h)
                cache[key] = float(a.corr(b)) if a is not None and b is not None else float("nan")
            if np.isfinite(cache[key]) and cache[key] > 0.6:
                return False
        return True

    def beta_of(tk, d):
        s = beta.get(tk)
        v = float(s.asof(d)) if s is not None else float("nan")
        return v if np.isfinite(v) else 1.0

    def beta_ok(r, held, d):
        bs = [beta_of(t, d) for t in held] + [beta_of(r.ticker, d)]
        return float(np.mean(bs)) <= 1.2

    return {"K1_sektor_max1": sector_ok, "K2_korr_06": corr_ok, "B1_beta_12": beta_ok}


def depot(conn, closes, results, fm, periods, slots, capital, runs, cfgs: dict, log=print) -> pd.DataFrame:
    etf, segs = vergleich.etf_series(conn)
    fx = data.fx_series(conn)
    rows = []
    for p0, p1 in periods:
        a, b = pd.Timestamp(p0), (pd.Timestamp(p1) if p1 else None)
        sel = [r for r in results if pd.Timestamp(r.entry_date) >= a and (b is None or pd.Timestamp(r.entry_date) < b)]
        if b is not None:
            sel = [runde4._cut(r, b, closes) for r in sel]
        label = f"{p0[:4]}–{int(p1[:4]) - 1 if p1 else 2026}"
        for name, extra in cfgs.items():
            cfg = depotsim.DepotConfig(capital=capital, slots=slots, **extra)
            log(f"  Depot {label} {name} ({len(sel)} Trades)")
            real = depotsim.simulate(sel, closes, fx, fm, cfg, etf)
            sp = depotsim.spread_runs(sel, closes, fx, fm, cfg, etf, runs, real.get("etf_cagr_after_tax"))
            hg = real.get("hedge") or {}
            rows.append({"zeitraum": label, "variante": name,
                         "median": runde4._r((sp or {}).get("cagr_median")), "p10": runde4._r((sp or {}).get("cagr_p10")),
                         "p90": runde4._r((sp or {}).get("cagr_p90")), "etf": runde4._r(real.get("etf_cagr_after_tax")),
                         "schlaegt_etf_pct": runde4._r((sp or {}).get("beat_etf_pct"), 0),
                         "rueckgang_median": runde4._r((sp or {}).get("dd_median"), 0),
                         "etf_rueckgang": runde4._r(real.get("etf_max_drawdown_pct"), 0),
                         "sharpe_median": runde4._r((sp or {}).get("sharpe_median")),
                         "etf_sharpe": runde4._r(real.get("etf_sharpe")),
                         "steuer": runde4._r(real.get("tax_total"), 0), "gebuehren": runde4._r(real.get("fees_total"), 0),
                         "absicherung_ergebnis": runde4._r(hg.get("ergebnis"), 0) if hg else None,
                         "absicherung_aktiv_pct": runde4._r(100 * hg["tage_aktiv"] / max(hg["tage"], 1), 0) if hg else None,
                         "per_regel_ausgelassen": real.get("skipped", {}).get("regel")})
    return pd.DataFrame(rows)


def judge(dep: pd.DataFrame, full: str, halves: list[str]) -> pd.DataFrame:
    risk = runde20.judge_risk(dep, full, halves)
    d = dep[dep["zeitraum"] == full].set_index("variante")
    risk["über ETF gesamt"] = [bool(d.loc[n, "median"] > d.loc[n, "etf"]) for n in risk["variante"]]
    risk["bestanden"] = risk["Risiko-Kriterium"] & risk["über ETF gesamt"]
    return risk


def run_all(conn, markets, fm, position_eur=530.0, first_test_year=2012, split_year=2019, slots=3, capital=1600.0,
            runs=200, point_in_time=False, max_n=None, names=NAMES, log=print) -> dict:
    dfs, mk, sc, bench, shares = research.load(conn, markets, max_n)
    members = None
    if point_in_time:
        from . import survivorship
        members, _, note = survivorship.prepare(conn, dfs, mk, sc)
        log(note)
    log(f"Runde 29 über {len(dfs)} Aktien, Position {position_eur:.0f} €, {fm.name}, Test ab {first_test_year}.")
    prep = research.prepare(dfs, mk, sc, bench, shares)
    base = research.run_variant(prep, Variant("basis", "-", "Standardregel"), fm, position_eur, members=members)
    log(f"  {len(base)} Trades der Standardregel")
    closes = {tk: df["Close"] for tk, df in dfs.items()}
    spx = data.load_prices(conn, "SPY")["Close"].dropna()
    vix = data.load_prices(conn, "^VIX")["Close"]
    irx = data.load_prices(conn, "^IRX")["Close"]
    filt = make_filters(dfs, mk, sc, bench)
    cfgs = {"basis": {}}
    for n in names:
        if n in filt:
            cfgs[n] = {"allow_fn": filt[n]}
    hedges = {"H1_put_dauer": lambda: hedge_put(spx, vix, irx),
              "H2_ma200_absichern": lambda: hedge_short(spx, irx, h_ma200(spx)),
              "V1_vol_ziel": lambda: hedge_short(spx, irx, h_vol_target(spx))}
    info = {}
    for n in names:
        if n in hedges:
            hg = hedges[n]()
            cfgs[n] = {"hedge": hg}
            m = hg.h[hg.h.index >= pd.Timestamp(f"{first_test_year}-01-01")]
            info[n] = {"Ø Quote %": round(100 * float(m.mean()), 0),
                       "Kosten/Ergebnis je Jahr bei Quote 1 (% des Depots)": round(
                           100 * float(hg.x[hg.x.index >= m.index[0]].mean() * 252), 2)}
    periods = [(f"{first_test_year}-01-01", None), (f"{first_test_year}-01-01", f"{split_year}-01-01"),
               (f"{split_year}-01-01", None)]
    dep = depot(conn, closes, base, fm, periods, slots, capital, runs, cfgs, log)
    full = f"{first_test_year}–2026"
    hl = [x for x in dep["zeitraum"].unique() if x != full]
    return {"depot": dep, "urteil": judge(dep, full, hl), "info": info}


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde29")
    ap.add_argument("--db")
    ap.add_argument("--markt", nargs="+", default=["us", "de"])
    ap.add_argument("--broker", default="tr")
    ap.add_argument("--tarif", default="bestpreis")
    ap.add_argument("--positionsgroesse", type=float, default=530.0)
    ap.add_argument("--plaetze", type=int, default=3)
    ap.add_argument("--kapital", type=float, default=1600.0)
    ap.add_argument("--testjahre-ab", type=int, default=2012)
    ap.add_argument("--teilung", type=int, default=2019)
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--zeitpunktgenau", action="store_true")
    ap.add_argument("--max-aktien", type=int)
    ap.add_argument("--nur", nargs="+", help="nur diese Varianten (basis kommt immer mit)")
    ap.add_argument("--aus", help="Ordner für CSVs")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model(a.broker, a.tarif)
    names = tuple(["basis"] + [n for n in (a.nur or NAMES) if n != "basis"])
    out = run_all(conn, a.markt, fm, a.positionsgroesse, a.testjahre_ab, a.teilung, a.plaetze, a.kapital, a.laeufe,
                  a.zeitpunktgenau, a.max_aktien, names)
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_rows", 200):
        print("\nAbsicherung:", out["info"])
        print("\nDepot nach Kosten und Steuern, % pro Jahr, Rückgang = Median der Läufe:")
        print(out["depot"].to_string(index=False))
        print("\nUrteil (Vorab-Kriterium Runde 29):")
        print(out["urteil"].to_string(index=False))
    if a.aus:
        d = Path(a.aus)
        d.mkdir(parents=True, exist_ok=True)
        tag = "pit-" if a.zeitpunktgenau else ""
        for key in ("depot", "urteil"):
            out[key].to_csv(d / f"{tag}{key}.csv", index=False)


if __name__ == "__main__":
    main()
