"""Runde 18: ETF-Kern optimieren (Sparplan-Rhythmus, Freibetrag nutzen, Rebalancing). Ergebnis: docs/kern-optimierung.md.

Daten: ETF-Kurse von Yahoo (etf-kurse-JJJJMMTT.csv.gz: ticker,date,…,adjclose), Welt-ETF in Euro 2004–2026.
Aufruf: python -m find_stocks.runde18 --csv etf-kurse-20261205.csv.gz
"""
# ruff: noqa
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

def load(path):
    """Welt-ETF in Euro (S&P 500 bis 03/2008, MSCI ACWI bis 09/2009, danach EUNL.DE) und Beimischungen in Euro."""
    d = pd.read_csv(path, parse_dates=["date"])
    px = d.pivot_table(index="date", columns="ticker", values="adjclose").sort_index()
    fx = px["EURUSD=X"].ffill()          # USD je EUR
    def eur(t): return (px[t] / fx).dropna()
    spy, acwi, world = eur("SPY"), eur("ACWI"), px["EUNL.DE"].dropna()
    r = pd.concat([spy[:"2008-03-28"].pct_change(), acwi["2008-03-29":"2009-09-25"].pct_change(),
                   world["2009-09-26":].pct_change()]).dropna()
    r = r[~r.index.duplicated()]
    w = (1 + r).cumprod() * 100
    return w, {"QQQ": eur("QQQ"), "EEM": eur("EEM")}


# ---------------------------------------------------------------- A) Rhythmus
def exec_day(w, d):
    idx = w.index
    i = idx.searchsorted(d); return idx[min(i, len(idx)-1)]
def run_rhythm(w, start, years, sched, cash_rate=0.0, spread=0.0005):
    idx = w.index
    end = start + pd.DateOffset(years=years)
    months = pd.date_range(start, end, freq='MS', inclusive='left')
    events = []  # (date, amount_income) income am 1.
    buys = sched(months)   # list of (date, fraction of monthly income), sum per year = 12
    cash = 0.0; units = 0.0; last = start
    inc = {m: 50.0 for m in months}
    tl = sorted([(m, 'inc', 50.0) for m in months] + [(d, 'buy', a) for d, a in buys])
    for d, kind, a in tl:
        if d >= end: break
        cash *= (1 + cash_rate) ** ((d - last).days / 365.25); last = d
        if kind == 'inc': cash += a
        else:
            amt = min(cash, a * 50.0)
            if amt <= 0: continue
            day = exec_day(w, d); units += amt * (1 - spread) / w[day]; cash -= amt
    cash *= (1 + cash_rate) ** ((end - last).days / 365.25)
    e = exec_day(w, end) if end <= idx[-1] else idx[-1]
    return units * w[e] + cash
S = {
 'monatlich am 2.':     lambda M: [(m + pd.Timedelta(days=1), 1) for m in M],
 'monatlich am 16.':    lambda M: [(m + pd.Timedelta(days=15), 1) for m in M],
 '2x im Monat (2./16.)':lambda M: [x for m in M for x in ((m + pd.Timedelta(days=1), .5), (m + pd.Timedelta(days=15), .5))],
 'wöchentlich':         lambda M: [(d, 12/52) for d in pd.date_range(M[0] + pd.Timedelta(days=1), M[-1] + pd.DateOffset(months=1), freq='7D')],
 'vierteljährlich':     lambda M: [(m + pd.Timedelta(days=1), 3) for m in M if m.month in (3,6,9,12)],
 'jährlich (Dezember)': lambda M: [(m + pd.Timedelta(days=1), 12) for m in M if m.month == 12],
}
def teil_a(w):
  print('A) Sparplan-Rhythmus, Welt-ETF in Euro')
  idx = w.index
  for years in (10, 20):
    for cr in (0.0, 0.02):
      starts = pd.date_range('2004-01-01', idx[-1] - pd.DateOffset(years=years), freq='MS')
      res = {k: np.array([run_rhythm(w, s, years, f, cr) for s in starts]) for k, f in S.items()}
      base = res['monatlich am 2.']
      print(f'\n{years} Jahre, Zins auf wartendes Geld {cr*100:.0f} %, {len(starts)} Startmonate, Einzahlung 50 €/Monat')
      for k, v in res.items():
          d = (v / base - 1) * 100
          print(f'  {k:24s} Endwert Median {np.median(v):8.0f} €  ggü. monatlich am 2.: Median {np.median(d):+.2f} %  schlechtester {d.min():+.2f} %  bester {d.max():+.2f} %  vorn in {np.mean(d>0)*100:3.0f} %')


# ---------------------------------------------------------------- B) Freibetrag

RATE, TF, FB = 0.26375, 0.30, 1000.0
def sim(monthly_ret, rate_m, years, harvest, other_income=0.0, basis=0.025, fee=1.0, spread=0.0005, start_value=0.0):
    lots = []   # [units, cost, vap]
    if start_value: lots.append([start_value, start_value, 0.0])
    p = 1.0; tax_paid = 0.0; costs = 0.0
    for y in range(years):
        v_jan = sum(l[0] for l in lots) * p; lots_jan = [l[0] for l in lots]; p_jan = p
        bought = []
        for m in range(12):
            u = rate_m / p; lots.append([u, rate_m, 0.0]); bought.append((m, len(lots)-1))
            p *= monthly_ret[y*12 + m]
        # Vorabpauschale für das Jahr (fällig Anfang nächstes Jahr): Bestand 1.1. + Käufe anteilig
        gain_y = sum(l[0] for l in lots) * p - v_jan - rate_m * 12
        base = v_jan * basis * 0.7 + sum(rate_m * basis * 0.7 * (12 - m) / 12 for m, _ in bought)
        vap = max(0.0, min(base, gain_y)) if gain_y > 0 else 0.0
        fb_left = max(0.0, FB - other_income)
        taxable_vap = vap * (1 - TF)
        use = min(fb_left, taxable_vap); fb_left -= use
        tax_paid += (taxable_vap - use) * RATE
        tot_units = sum(l[0] for l in lots)
        for l in lots: l[2] += vap * l[0] / tot_units if tot_units else 0
        if harvest and fb_left > 1:
            # Dezember: Gewinne bis zum Freibetrag realisieren (FIFO), sofort zurückkaufen
            target = fb_left / (1 - TF)   # Bruttogewinn
            realized = 0.0; sold_val = 0.0
            new = []
            for l in lots:
                if realized >= target - 0.01: new.append(l); continue
                g_unit = p - (l[1] + l[2]) / l[0]
                if g_unit <= 0: new.append(l); continue
                take = min(l[0], (target - realized) / g_unit)
                realized += take * g_unit; sold_val += take * p
                frac = take / l[0]
                rest = [l[0] - take, l[1] * (1 - frac), l[2] * (1 - frac)]
                if rest[0] > 1e-12: new.append(rest)
            if sold_val > 50:   # nur wenn es sich lohnt
                c = 2 * fee + sold_val * 2 * spread; costs += c
                new.append([(sold_val - c) / p, sold_val - c, 0.0])
                lots = new
        # Steuer auf VAP wird vom Verrechnungskonto bezahlt (zählt als Kosten)
    value = sum(l[0] for l in lots) * p
    gain = value - sum(l[1] + l[2] for l in lots)
    taxable = max(0.0, gain) * (1 - TF)
    final_tax = max(0.0, taxable - max(0.0, FB - other_income)) * RATE
    net = value - final_tax - tax_paid
    return net, value, final_tax + tax_paid, costs

def mc(rate_m, years, n=400, mu=0.07, sig=0.16, seed=3, **kw):
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        r = np.exp(rng.normal(np.log1p(mu)/12 - 0, sig/np.sqrt(12), years*12))
        a = sim(r, rate_m, years, False, **kw); b = sim(r, rate_m, years, True, **kw)
        out.append((a[0], b[0], b[0]-a[0], (b[0]/a[0]-1)*100, a[2], b[2], b[3]))
    return np.array(out)

def teil_b(w):
    m = w.resample('ME').last(); r = (m / m.shift(1)).dropna()['2004-01':'2025-12'].values
    print('\nB) Freibetrag jährlich nutzen, historisch 2004–2025 (Basiszins 2 % angenommen)')
    for rate in (50, 100, 200, 500):
        a = sim(r, rate, 22, False, basis=0.02); b = sim(r, rate, 22, True, basis=0.02)
        print(f'  {rate:4d} €/Monat: netto ohne {a[0]:9.0f}  mit {b[0]:9.0f}  Vorteil {b[0]-a[0]:6.0f} € ({(b[0]/a[0]-1)*100:+.2f} %)  Kosten {b[3]:4.0f} €')
    print('   Monte Carlo 7 % / 16 %:')
    for other in (0.0, 300.0):
        print(f'\nSonstige Kapitalerträge (Zinsen, Dividenden) {other:.0f} € im Jahr')
        for rate in (50, 100, 200, 500):
            for years in (10, 20, 30):
                r = mc(rate, years, other_income=other)
                print(f'  {rate:4d} €/Monat {years:2d} J: netto ohne {np.median(r[:,0]):9.0f}  mit {np.median(r[:,1]):9.0f}  Vorteil Median {np.median(r[:,2]):7.0f} € ({np.median(r[:,3]):+.2f} %), p10 {np.percentile(r[:,2],10):6.0f} p90 {np.percentile(r[:,2],90):6.0f}  Kosten Umschichten {np.median(r[:,6]):5.0f} €')


# ---------------------------------------------------------------- C) Rebalancing
RATE, FB = 0.26375, 1000.0
def monthly(w, sats):
  M = pd.DataFrame({'core': w.resample('ME').last()})
  for k, s in sats.items(): M[k] = s.resample('ME').last()
  return M.dropna()['2004-01':]

class Pos:
    def __init__(s, tf): s.lots = []; s.tf = tf
    def buy(s, eur, p): s.lots.append([eur / p, eur])
    def val(s, p): return sum(l[0] for l in s.lots) * p
    def sell(s, eur, p):   # FIFO, gibt Bruttogewinn zurück
        need = eur / p; g = 0.0; new = []
        for u, c in s.lots:
            if need <= 1e-12: new.append([u, c]); continue
            t = min(u, need); need -= t; g += t * p - c * t / u
            if u - t > 1e-12: new.append([u - t, c * (u - t) / u])
        s.lots = new; return g
    def gain(s, p): return s.val(p) - sum(c for _, c in s.lots)

def run(P, a_key, b_key, wa, start, monthly, rule, band=5.0, cap_only=False, tf_b=0.0, fee=1.0, spread=0.0005):
    """wa = Zielanteil von A (Kern). cap_only: nur B über Ziel zurückschneiden (Screener-Grenze)."""
    A, B = Pos(0.3), Pos(tf_b)
    pa, pb = P[a_key].iloc[0], P[b_key].iloc[0]
    A.buy(start * wa, pa); B.buy(start * (1 - wa), pb)
    tax = cost = 0.0; trades = 0; fb_left = FB; max_b = 0.0; over_m = 0
    realized = 0.0
    for i, (d, row) in enumerate(P.iterrows()):
        pa, pb = row[a_key], row[b_key]
        if d.month == 1: fb_left = FB
        va, vb = A.val(pa), B.val(pb); tot = va + vb
        sb = vb / tot * 100; tgt_b = (1 - wa) * 100
        max_b = max(max_b, sb); over_m += sb > tgt_b + (band if rule.startswith('band') else 0.5)
        # Monatsgeld
        if monthly:
            if rule in ('fluss', 'fluss+band') and not cap_only:
                # in den untergewichteten Teil
                gap_b = (tot + monthly) * (1 - wa) - vb
                to_b = min(monthly, max(0.0, gap_b)); B.buy(to_b * (1 - spread), pb); A.buy((monthly - to_b) * (1 - spread), pa)
            else:
                A.buy(monthly * wa * (1 - spread) if not cap_only else monthly * (1 - spread), pa)
                if not cap_only: B.buy(monthly * (1 - wa) * (1 - spread), pb)
        va, vb = A.val(pa), B.val(pb); tot = va + vb; sb = vb / tot * 100
        do = False
        if rule == 'jaehrlich' and d.month == 12: do = True
        if rule in ('band', 'fluss+band') and abs(sb - tgt_b) > band: do = True
        if cap_only and sb <= tgt_b: do = False
        if rule == 'band_fb' and d.month == 12 and sb > tgt_b + 0.5: do = True
        if do:
            move = vb - tot * (1 - wa)   # >0: B verkaufen
            src, dst, ps, pd_ = (B, A, pb, pa) if move > 0 else (A, B, pa, pb)
            amt = abs(move)
            if rule == 'band_fb':
                g_rate = max(1e-9, src.gain(ps) / max(src.val(ps), 1e-9))
                amt = min(amt, fb_left / max(g_rate * (1 - src.tf), 1e-9)) if g_rate > 0 else amt
            if amt > 20:
                g = src.sell(amt, ps); tg = g * (1 - src.tf)
                use = min(fb_left, max(0.0, tg)); fb_left -= use
                t = max(0.0, tg - use) * RATE   # Verluste vereinfachend verfallen lassen
                c = 2 * fee + amt * 2 * spread
                dst.buy(amt - t - c, pd_); tax += t; cost += c; trades += 1
    pa, pb = P[a_key].iloc[-1], P[b_key].iloc[-1]
    ga, gb = A.gain(pa) * 0.7, B.gain(pb) * (1 - tf_b)
    final_tax = max(0.0, ga + gb - FB) * RATE
    net = A.val(pa) + B.val(pb) - final_tax
    return dict(net=net, steuer=tax + final_tax, steuer_unterwegs=tax, kosten=cost, trades=trades, max_b=max_b, monate_ueber=over_m)


def teil_c(M):
    print('\nC1) Kern + Screener-Grenze 10 % (Screener-Ersatz: QQQ bzw. EEM in Euro, ohne Teilfreistellung besteuert), Jan 2004 bis Nov 2026')
    for start, mon in ((10000, 200), (10000, 50), (10000, 0), (1000, 50)):
        print(f'   Start {start} € (90/10), {mon} €/Monat nur in den Kern')
        for sat in ('QQQ', 'EEM'):
            for rule, lab in (('nie', 'nie umschichten'), ('jaehrlich', 'jährlich im Dezember auf 10 %'),
                              ('band', 'nur über 15 % zurück auf 10 %'), ('band_fb', 'Dezember, nur bis Freibetrag')):
                r = run(M, 'core', sat, 0.9, start, mon, rule, cap_only=True)
                print(f'     {sat} {lab:32s} netto {r["net"]:9.0f}  Steuer {r["steuer"]:7.0f} (unterwegs {r["steuer_unterwegs"]:6.0f})  Umschicht. {r["trades"]:3d}  Screener max {r["max_b"]:5.1f} %')
    print('\nC2) Kern aus zwei ETFs 80/20 (Welt + Beimischung, z. B. später Faktor-ETF; hier EEM bzw. QQQ in Euro, beide ETF 30 % TF)')
    for sat in ('EEM', 'QQQ'):
        for rule, lab in (('nie', 'nie'), ('jaehrlich', 'jährlich verkaufen'), ('band', 'Band ±5 PP verkaufen'),
                          ('fluss', 'nur Sparrate lenken'), ('fluss+band', 'Sparrate lenken + Band ±5 PP')):
            r = run(M, 'core', sat, 0.8, 10000, 200, rule, tf_b=0.3)
            print(f'   {sat} {lab:30s} netto {r["net"]:9.0f}  Steuer ges. {r["steuer"]:7.0f} (unterwegs {r["steuer_unterwegs"]:6.0f})  Verkäufe {r["trades"]:3d}  Beimischung max {r["max_b"]:5.1f} %')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--csv", required=True)
    a = ap.parse_args(argv)
    w, sats = load(a.csv)
    teil_a(w)
    teil_b(w)
    teil_c(monthly(w, sats))


if __name__ == "__main__":
    main()
