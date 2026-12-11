"""Runde 30: Eigene Anlagemodelle für Vermögensstufen gegen die Standardmodelle (Pantoffel 60/40, 80/20).

Frage: Lassen sich die recherchierten Standardmodelle (feste Mischung aus Welt-ETF und sicherem Teil, einmal im Jahr
zurückgesetzt) mit eigenen Regeln verbessern? Getestet werden Mischungs-Regeln (Band, Crash-Reserve, Bewertung,
Trend, Gold), ein Stufen-Gleitpfad für Sparer und Töpfe-Regeln für Entnahmen im Ruhestand.

Daten (daten/runde30, frei verfügbar, Open Data Commons PDDL, github.com/datasets):
- s-and-p-500.csv: Shiller-Reihe ab 1871 (S&P-Composite-Monatsmittel, Dividende, Verbraucherpreise, 10-jährige
  US-Staatsanleihe, CAPE). Aktien-Gesamtrendite = Kurs + Dividende/12. US-Aktien stehen für den Welt-ETF.
- gold-prices.csv: Goldpreis USD je Unze, ab 1972 frei handelbar.
Annäherungen: Anleihen-ETF = Staatsanleihe mit 7 Jahren Laufzeit, aus der 10-Jahres-Rendite gerechnet, monatlich
gerollt. Tagesgeld = 10-Jahres-Rendite minus 1,5 Punkte, mindestens 0 (eine Reihe für kurze Zinsen fehlt im
freien Datensatz). Alles in USD und real (nach Inflation). Keine Kaufempfehlung.

Aufruf: python -m find_stocks.runde30 [--daten daten/runde30]
"""
# ruff: noqa
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

TAX = 0.26375
EQ_EXEMPT = 0.30          # Teilfreistellung Aktien-ETF
COST = 0.001              # Spread + Gebühr je umgeschichtetem Euro (0,1 %)
ASSETS = ["eq", "bd", "cs", "gd"]


# ---------------------------------------------------------------- Daten
def _bond_ret(y: pd.Series, n: float = 7.0) -> pd.Series:
    """Monatsrendite einer Staatsanleihe mit n Jahren Laufzeit, Kupon = Rendite des Vormonats."""
    c = y.shift(1)
    m = n - 1 / 12
    yy = y.clip(lower=1e-4)
    price = c / yy * (1 - (1 + yy) ** -m) + (1 + yy) ** -m
    return (price - 1 + c / 12).dropna()


def load(daten: Path) -> pd.DataFrame:
    s = pd.read_csv(daten / "s-and-p-500.csv", parse_dates=["Date"]).set_index("Date")
    s.index = s.index.to_period("M")
    px = s["SP500"]
    div = s["Dividend"].ffill()
    eq = (px / px.shift(1) - 1 + div / 12 / px).rename("eq")
    y10 = (s["Long Interest Rate"].ffill() / 100)
    cpi = s["Consumer Price Index"].ffill()
    g = pd.read_csv(daten / "gold-prices.csv")
    g.index = pd.PeriodIndex(g["Date"], freq="M")
    gd = g["Price"].pct_change().rename("gd")
    df = pd.DataFrame({"eq": eq, "bd": _bond_ret(y10), "cs": (y10 - 0.015).clip(lower=0).shift(1) / 12,
                       "gd": gd, "infl": cpi.pct_change(), "y10": y10, "cape": s["PE10"]})
    df["cape_lag"] = df["cape"].shift(3)          # Gewinne sind erst nach einem Quartal bekannt
    df = df.loc["1872-01":].dropna(subset=["eq", "bd", "cs", "infl"])
    df.loc[df.index < pd.Period("1972-01", "M"), "gd"] = np.nan
    return df


# ---------------------------------------------------------------- Mischungs-Simulation mit deutscher Steuer
class Port:
    def __init__(self, w0: dict, start: float = 100_000.0):
        self.v = {a: start * w0.get(a, 0.0) for a in ASSETS}
        self.basis = dict(self.v)
        self.loss = 0.0          # Verlusttopf
        self.taxpaid = 0.0
        self.turn = 0.0
        self.cs_int = 0.0

    def total(self):
        return sum(self.v.values())

    def grow(self, r: dict):
        for a in ASSETS:
            ra = r.get(a)
            if ra is None or np.isnan(ra):
                continue
            if a == "cs":
                self.cs_int += self.v[a] * ra
            self.v[a] *= 1 + ra
            if a == "cs":
                self.basis[a] = self.v[a]

    def _tax_gain(self, a, gain):
        if a == "gd":            # physisches Gold nach einem Jahr steuerfrei
            return 0.0
        taxable = gain * (1 - EQ_EXEMPT) if a == "eq" else gain
        taxable -= self.loss
        if taxable < 0:
            self.loss = -taxable
            return 0.0
        self.loss = 0.0
        return taxable * TAX

    def sell(self, a, amount):
        if amount <= 0 or self.v[a] <= 0:
            return 0.0
        amount = min(amount, self.v[a])
        frac = amount / self.v[a]
        gain = amount - self.basis[a] * frac
        t = self._tax_gain(a, gain) if a != "cs" else 0.0
        self.basis[a] *= 1 - frac
        self.v[a] -= amount
        self.taxpaid += t
        return amount - t

    def buy(self, a, amount):
        self.v[a] += amount
        self.basis[a] += amount

    def year_end(self):
        t = max(self.cs_int, 0) * TAX
        self.v["cs"] -= t
        self.basis["cs"] = self.v["cs"]
        self.taxpaid += t
        self.cs_int = 0.0

    def rebalance(self, w: dict):
        tot = self.total()
        free = 0.0
        for a in ASSETS:
            target = tot * w.get(a, 0.0)
            if self.v[a] > target + 1e-9:
                diff = self.v[a] - target
                self.turn += diff / tot
                free += self.sell(a, diff) - diff * COST
        need = {a: max(tot * w.get(a, 0.0) - self.v[a], 0.0) for a in ASSETS}
        s = sum(need.values())
        for a in ASSETS:
            if s > 0:
                self.buy(a, free * need[a] / s)

    def weights(self):
        tot = self.total()
        return {a: self.v[a] / tot for a in ASSETS}

    def liquidate(self):
        net = 0.0
        for a in ASSETS:
            net += self.sell(a, self.v[a]) if a != "cs" else self.v[a]
        return net


def simulate(df: pd.DataFrame, rule, start: float = 100_000.0):
    """rule(i, df, port, state) -> (Zielgewichte, umschichten?)."""
    w0, _ = rule(0, df, None, {})
    p = Port(w0, start)
    state: dict = {}
    cpi = 1.0
    real, eqw = [], []
    for i, (idx, row) in enumerate(df.iterrows()):
        p.grow({a: row[a] for a in ASSETS})
        cpi *= 1 + row["infl"]
        if idx.month == 12:
            p.year_end()
        w, do = rule(i, df, p, state)
        if do:
            p.rebalance(w)
        real.append(p.total() / cpi)
        eqw.append(p.weights()["eq"])
    real = pd.Series(real, index=df.index)
    years = len(df) / 12
    end_net = p.liquidate() / cpi
    dd = real / real.cummax() - 1
    r10 = (real / real.shift(120)) ** (1 / 10) - 1
    return {
        "Rendite real n. St. % p. a.": ((end_net / start) ** (1 / years) - 1) * 100,
        "Max. Rückgang real %": dd.min() * 100,
        "Schlechteste 10 J. % p. a.": r10.min() * 100,
        "Monate unter Wasser %": (dd < -0.10).mean() * 100,
        "Ø Aktienanteil %": float(np.mean(eqw)) * 100,
        "Umschlag % je Jahr": p.turn / years * 100,
    }


# ---------------------------------------------------------------- Regeln
def static(w, freq="jahr"):
    def rule(i, df, p, st):
        if p is None:
            return w, True
        return w, df.index[i].month == 12
    return rule


def band(w, width=0.10):
    def rule(i, df, p, st):
        if p is None:
            return w, True
        cur = p.weights()
        return w, any(abs(cur[a] - w.get(a, 0)) > width for a in ASSETS)
    return rule


def crash_reserve(base, boost=0.15, trigger=0.25):
    """Grundmischung, aber nach einem Aktienrückgang von ≥ trigger wird der Aktienanteil um boost erhöht, bis die
    Aktien ein neues Hoch erreichen. Umschichten jährlich und beim Auslösen."""
    def rule(i, df, p, st):
        if p is None:
            return base, True
        lvl = st["lvl"] = st.get("lvl", 1.0) * (1 + df["eq"].iat[i])
        st["hi"] = max(st.get("hi", 1.0), lvl)
        on_before = st.get("on", False)
        if lvl / st["hi"] - 1 <= -trigger:
            st["on"] = True
        if lvl >= st["hi"]:
            st["on"] = False
        w = dict(base)
        if st["on"]:
            w["eq"] = base["eq"] + boost
            safe = [a for a in base if a != "eq" and base[a] > 0]
            for a in safe:
                w[a] = base[a] - boost * base[a] / sum(base[s] for s in safe)
        return w, df.index[i].month == 12 or st["on"] != on_before
    return rule


def cape_rule(mid=0.60, step=0.15, safe="bd"):
    """Bewertungsregel: Aktienanteil mid ± step je nach CAPE-Rang in der eigenen Geschichte (bis zu diesem Monat)."""
    def rule(i, df, p, st):
        hist = df["cape_lag"].iloc[: i + 1].dropna()
        e = mid
        if len(hist) > 240:
            rank = (hist < hist.iat[-1]).mean()
            e = mid + step if rank < 1 / 3 else mid - step if rank > 2 / 3 else mid
        w = {"eq": e, safe: 1 - e}
        if p is None:
            return w, True
        return w, df.index[i].month == 12
    return rule


def trend_rule(base, months=10, cut=0.5):
    """Liegt der Aktienindex unter seinem 10-Monats-Schnitt, wird der Aktienteil halbiert (Monatsende)."""
    def rule(i, df, p, st):
        lvl = st.setdefault("lv", [])
        lvl.append((lvl[-1] if lvl else 1.0) * (1 + df["eq"].iat[i]))
        w = dict(base)
        if len(lvl) >= months and lvl[-1] < np.mean(lvl[-months:]):
            w["eq"] = base["eq"] * cut
            w["bd"] = 1 - w["eq"] - sum(v for a, v in base.items() if a not in ("eq", "bd"))
        if p is None:
            return w, True
        changed = st.get("last") != w["eq"]
        st["last"] = w["eq"]
        return w, changed or df.index[i].month == 12
    return rule


# ---------------------------------------------------------------- Sparer: Stufen-Gleitpfad
STUFEN = [(25_000, 0.85), (50_000, 0.75), (100_000, 0.70), (250_000, 0.62), (500_000, 0.57), (1e18, 0.55)]


def stufe_eq(real_wealth):
    for lim, e in STUFEN:
        if real_wealth < lim:
            return e


def saver(df, years=30, monthly=500.0, mode="fix", fix_eq=0.8):
    """Monatlich `monthly` (real, heutige €) in Aktien + Tagesgeld; Neugeld lenkt zum Ziel, jährlich umschichten.
    Ohne Steuer (betrifft beide Varianten gleich). Rückgabe: Endvermögen real je Startjahr, max. €-Rückgang."""
    out = []
    n = years * 12
    for s in range(0, len(df) - n, 12):
        sub = df.iloc[s:s + n]
        eq = cs = 0.0
        cpi = 1.0
        peak, maxdd_eur, eqs = 0.0, 0.0, []
        for idx, row in sub.iterrows():
            eq *= 1 + row["eq"]; cs *= 1 + row["cs"]; cpi *= 1 + row["infl"]
            tot_real = (eq + cs) / cpi
            target = fix_eq if mode == "fix" else stufe_eq(tot_real)
            add = monthly * cpi
            tot = eq + cs + add
            want_eq = max(min(target * tot - eq, add), 0)
            eq += want_eq; cs += add - want_eq
            if idx.month == 12:
                tot = eq + cs; eq, cs = target * tot, (1 - target) * tot
            tr = (eq + cs) / cpi
            peak = max(peak, tr); maxdd_eur = min(maxdd_eur, tr - peak)
            eqs.append(eq / (eq + cs))
        out.append({"start": sub.index[0].year, "end": (eq + cs) / cpi, "dd_eur": maxdd_eur,
                    "eq": float(np.mean(eqs))})
    return pd.DataFrame(out)


# ---------------------------------------------------------------- Ruhestand: Töpfe
def eq_share(rate):
    """Aktienanteil der Töpfe am Start (1 - 7 Jahresentnahmen), für den fairen Vergleich mit einer festen Mischung."""
    return 1 - 7 * rate


def retiree(df, mode, start=200_000.0, rate=0.045, years=30):
    """Entnahme rate × Startvermögen real pro Jahr (monatlich). Ohne Steuer.
    mix: 40 % Aktien / 30 % Anleihen / 30 % Tagesgeld, anteilig entnehmen, jährlich zurücksetzen.
    toepfe: Tagesgeld = 3 Jahresentnahmen, Anleihen = 4, Rest Aktien; Entnahme aus Tagesgeld; jährlich Tagesgeld
            aus Anleihen auffüllen; Anleihen aus Aktien nur auffüllen, wenn Aktien nicht im Minus gegenüber dem
            Vorjahr sind (sonst warten).
    toepfe_immer: wie toepfe, aber Aktien werden immer verkauft."""
    out = []
    n = years * 12
    for s in range(0, len(df) - n, 12):
        sub = df.iloc[s:s + n]
        W = rate * start
        if mode.startswith("mix"):
            e = 0.4 if mode == "mix" else eq_share(rate)
            v = {"eq": e * start, "bd": (1 - e) / 2 * start, "cs": (1 - e) / 2 * start}
        else:
            v = {"cs": 3 * W, "bd": 4 * W, "eq": start - 7 * W}
        cpi, failed, eq_lvl, eq_lvl_prev = 1.0, None, 1.0, 1.0
        for k, (idx, row) in enumerate(sub.iterrows()):
            for a in v:
                v[a] *= 1 + row[a]
            cpi *= 1 + row["infl"]
            eq_lvl *= 1 + row["eq"]
            need = W / 12 * cpi
            tot = sum(v.values())
            if tot <= need:
                failed = k / 12 if failed is None else failed
                v = {a: 0.0 for a in v}
                continue
            if mode.startswith("mix"):
                for a in v:
                    v[a] -= need * v[a] / tot
            else:
                order = ["cs", "bd", "eq"]
                for a in order:
                    take = min(v[a], need); v[a] -= take; need -= take
            if idx.month == 12:
                tot = sum(v.values())
                if mode.startswith("mix"):
                    e = 0.4 if mode == "mix" else eq_share(rate)
                    v = {"eq": e * tot, "bd": (1 - e) / 2 * tot, "cs": (1 - e) / 2 * tot}
                else:
                    Wn = W * cpi
                    move = max(3 * Wn - v["cs"], 0); move = min(move, v["bd"])
                    v["bd"] -= move; v["cs"] += move
                    ok = mode == "toepfe_immer" or eq_lvl >= eq_lvl_prev
                    if ok:
                        move = max(4 * Wn - v["bd"], 0); move = min(move, v["eq"])
                        v["eq"] -= move; v["bd"] += move
                eq_lvl_prev = eq_lvl
        out.append({"start": sub.index[0].year, "end": sum(v.values()) / cpi, "failed": failed})
    return pd.DataFrame(out)


# ---------------------------------------------------------------- Auswertung
def table(df, rules):
    rows = {}
    for name, r in rules.items():
        rows[name] = simulate(df, r)
    return pd.DataFrame(rows).T.round(2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--daten", default="daten/runde30")
    a = ap.parse_args()
    df = load(Path(a.daten))
    pd.set_option("display.width", 200)
    A60 = {"eq": 0.6, "bd": 0.4}
    C60 = {"eq": 0.6, "cs": 0.4}
    A80 = {"eq": 0.8, "bd": 0.2}

    def rules60():
        return {
            "B1 Standard 60/40 Anleihen, jährlich": static(A60),
            "B2 Standard 60/40 Tagesgeld, jährlich": static(C60),
            "B3 Standard 80/20 Anleihen, jährlich": static(A80),
            "E1 Band ±10 Punkte (60/40)": band(A60, 0.10),
            "E1b Band ±5 Punkte (60/40)": band(A60, 0.05),
            "E2 Crash-Reserve 55/45, +15 ab −25 %": crash_reserve({"eq": 0.55, "bd": 0.45}),
            "E2b Crash-Reserve 75/25, +15 ab −25 %": crash_reserve({"eq": 0.75, "bd": 0.25}),
            "E3 Bewertung (CAPE) 60±15": cape_rule(),
            "E4 Trend 10 Monate (60/40)": trend_rule(A60),
        }

    periods = {"1926–2026": ("1926-01", "2026-11"), "1926–1975": ("1926-01", "1975-12"),
               "1976–2026": ("1976-01", "2026-11")}
    for lab, (s, e) in periods.items():
        print(f"\n=== Mischungen {lab} (100.000 USD Start, real, deutsche Steuer) ===")
        print(table(df.loc[s:e], rules60()).to_string())

    # Faire Vergleiche: statisch mit gleichem Ø-Aktienanteil
    print("\n=== Gleicher Ø-Aktienanteil (statisch, jährlich) als Vergleich ===")
    for lab, (s, e) in periods.items():
        sub = df.loc[s:e]
        for name, r in [("E2", crash_reserve({"eq": 0.55, "bd": 0.45})), ("E3", cape_rule()),
                        ("E4", trend_rule(A60))]:
            res = simulate(sub, r)
            q = round(res["Ø Aktienanteil %"] / 100, 2)
            ref = simulate(sub, static({"eq": q, "bd": 1 - q}))
            print(lab, name, f"Ø Aktien {q:.2f}", "Regel:", {k: round(v, 2) for k, v in res.items() if 'Umschlag' not in k},
                  "\n   statisch:", {k: round(v, 2) for k, v in ref.items() if 'Umschlag' not in k})

    gold = {"1972–2026": ("1972-01", "2026-11"), "1972–1999": ("1972-01", "1999-12"),
            "1980–1999 (Gold-Hoch als Start)": ("1980-01", "1999-12"), "2000–2026": ("2000-01", "2026-11")}
    for lab, (s, e) in gold.items():
        print(f"\n=== Gold {lab} ===")
        print(table(df.loc[s:e], {
            "B1 60/40": static(A60),
            "E5 55/30/15 Gold": static({"eq": 0.55, "bd": 0.30, "gd": 0.15}),
            "E5b 60/30/10 Gold": static({"eq": 0.60, "bd": 0.30, "gd": 0.10}),
            "E5c 50/25/25 (Allwetter einfach)": static({"eq": 0.50, "bd": 0.25, "gd": 0.25}),
            "E6 55/30/15 Gold + Band ±10": band({"eq": 0.55, "bd": 0.30, "gd": 0.15}, 0.10),
            "B3 80/20": static(A80),
            "E7 70/15/15 Gold + Band ±10": band({"eq": 0.70, "bd": 0.15, "gd": 0.15}, 0.10),
        }).to_string())
    # rollierende 10 Jahre: wie oft schlägt E6 die Standardmischung
    sub = df.loc["1972-01":"2026-11"]
    wins = []
    for s0 in range(0, len(sub) - 120, 12):
        w = sub.iloc[s0:s0 + 120]
        a = simulate(w, band({"eq": 0.55, "bd": 0.30, "gd": 0.15}, 0.10))
        b = simulate(w, static(A60))
        wins.append((w.index[0].year, a["Rendite real n. St. % p. a."] - b["Rendite real n. St. % p. a."],
                     a["Max. Rückgang real %"] - b["Max. Rückgang real %"]))
    wv = pd.DataFrame(wins, columns=["start", "d_rend", "d_dd"])
    print("\nE6 gegen 60/40, rollierende 10-Jahres-Fenster ab 1972:", len(wv), "Fenster; Rendite besser in",
          f"{(wv.d_rend > 0).mean():.0%}", "; Rückgang kleiner in", f"{(wv.d_dd > 0).mean():.0%}",
          "; Median Δ Rendite", f"{wv.d_rend.median():+.2f}", "Punkte; schlechtestes Fenster",
          wv.loc[wv.d_rend.idxmin()].round(2).to_dict())

    print("\n=== Sparer 500 €/Monat real, 30 Jahre, Startjahre 1926–1996 (ohne Steuer) ===")
    sub = df.loc["1926-01":"2026-11"]
    st = saver(sub, mode="stufen")
    q = round(st["eq"].mean(), 2)
    for name, r in [("Stufen-Gleitpfad", st), ("Fest 80 %", saver(sub, fix_eq=0.8)),
                    (f"Fest {q:.0%} (gleicher Ø)", saver(sub, fix_eq=q))]:
        print(f"{name:26s} Median Ende {r['end'].median():>11,.0f}  10%-Quantil {r['end'].quantile(.1):>11,.0f}  "
              f"Median max. Rückgang {r['dd_eur'].median():>10,.0f} €  Ø Aktien {r['eq'].mean():.2f}")

    print("\n=== Ruhestand 200.000, Entnahme 4,5 %/Jahr real, 30 Jahre, Startjahre 1926–1996 (ohne Steuer) ===")
    for rate in (0.04, 0.045, 0.05):
        for mode in ("mix", "mix_gleich", "toepfe", "toepfe_immer"):
            r = retiree(sub, mode, rate=rate)
            fail = r["failed"].notna().mean() * 100
            print(f"Rate {rate:.1%} {mode:13s} pleite in {fail:5.1f} % der Startjahre  Median Rest "
                  f"{r['end'].median():>10,.0f}  10%-Quantil {r['end'].quantile(.1):>10,.0f}")


if __name__ == "__main__":
    main()
