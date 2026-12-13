"""Vorab festgelegte Experimente für den Mittel-Horizont (momentum_trend, long).

Jede Idee hat eine Vorab-Karte (docs/experimente.md): Hypothese, Gegenpartei, Varianten, Erfolgskriterium.
Alle Varianten laufen auf denselben Aktien und Tagen wie die heutige Regel ("basis") und werden
gepaart verglichen. Jede gerechnete Variante zählt als Versuch für die Deflated Sharpe Ratio.

Ideen:
  A  Kauf über den kostenlosen Sparplan: Einstieg nur zu den Sparplan-Terminen (erster Handelstag ab dem
     2. und ab dem 16. des Monats), Kaufgebühr 0 €, keine Limit-Regel (ein Sparplan kennt kein Limit).
  B  Momentum-Qualität (Frog in the Pan, Da/Gurun/Warachka 2014): Information Discreteness
     ID = sign(Rendite 12-1) · (Anteil negativer Tage − Anteil positiver Tage); kleiner = gleichmäßiger.
  E  Seltener verkaufen: breiteres Halteband und Mindesthaltedauer vor der ersten Halteband-Prüfung.

Zeitliche Trennung: Entwicklung bis `dev_end`, danach Lock-box, die erst ganz am Ende ausgewertet wird.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import backtest, config, factors, fees
from . import markets as markets_mod
from .backtest import TradeResult, deflated_sharpe, select_top, simulate
from .indicators import features


@dataclass
class Variant:
    name: str
    idea: str
    note: str
    plan_entry: bool = False        # A: nur zu Sparplan-Terminen einsteigen
    buy_fee_zero: bool = False      # A: Kauf ohne Ordergebühr
    plan_lag: int = 1               # A: Signal so viele Handelstage vor dem Sparplan-Termin prüfen
    plan_price: str = "open"        # A: "open" oder "close" des Sparplan-Tags als Ausführungskurs
    extra_weights: dict = field(default_factory=dict)  # B/C/S: zusätzliche Composite-Bausteine {name: Gewicht}
    filter_on: str | None = None    # B/C: Einstieg nur, wenn dieser z-Baustein > 0 ist
    hz_override: dict = field(default_factory=dict)  # E: Änderungen am Mittel-Horizont
    market_filter: str | None = None  # Runde 2: "ma200" = Index über MA200, "ruhig" = Index-Volatilität normal
    pullback_entry: bool = False      # Runde 2: nur an Tagen kaufen, an denen das Tief die MA20 berührt
    score_by: str = "standard"        # Runde 2: Auswahl bei knappen Plätzen: "standard", "near_high", "comp"
    entry_rank: float | None = None   # Runde 3: eigener Einstiegs-Rang statt settings.entry_rank
    relax_on: str | None = None       # Runde 21: Merker (extra_z), der die 200-Tage-Bedingung lockert
    relax_ma200: float = 0.0          # Runde 21: so weit (Anteil) darf der Kurs dann unter der Linie liegen
    veto_on: str | None = None        # Runde 21: kein Einstieg, solange dieser Merker > 0 ist


def variants() -> list[Variant]:
    """Die vorab festgelegten Varianten (Reihenfolge = Versuchsprotokoll). Nicht nachträglich ergänzen,
    ohne die Versuchszahl in der Auswertung mitzuzählen."""
    return [
        Variant("basis", "-", "heutige Regel: Einstieg täglich, Limit-Regel, 1 € je Order"),
        Variant("A1_sparplan", "A", "Sparplan-Termine, Kauf 0 €, Kurs = Eröffnung", plan_entry=True, buy_fee_zero=True),
        Variant("A0_nur_termine", "A", "Sparplan-Termine, aber Kauf 1 € (misst nur den Zeitversatz)",
                plan_entry=True),
        Variant("A2_sparplan_lag3", "A", "wie A1, Signal 3 Handelstage vor dem Termin (Vorlauf beim Anlegen)",
                plan_entry=True, buy_fee_zero=True, plan_lag=3),
        Variant("B1_fip_gewicht", "B", "Momentum-Qualität mit Gewicht 0,15 im Composite",
                extra_weights={"fip": 0.15}),
        Variant("B2_fip_filter", "B", "nur Einstieg, wenn Momentum gleichmäßiger als der Marktschnitt",
                filter_on="fip"),
        Variant("E1_band70", "E", "Halteband 70 % statt 80 %", hz_override={"rank_exit": 0.70}),
        Variant("E2_band60", "E", "Halteband 60 % statt 80 %", hz_override={"rank_exit": 0.60}),
        Variant("E3_min63", "E", "Halteband erst nach 63 Handelstagen prüfen", hz_override={"rank_min_days": 63}),
        # nachgetragen am 2. 12. 2026 nach Lauf 1 (zählen als weitere Versuche)
        Variant("C1_stmom_gewicht", "C", "Short-term Momentum × Umschlag mit Gewicht 0,15 im Composite",
                extra_weights={"stm": 0.15}),
        Variant("C2_stmom_filter", "C", "kein Einstieg, wenn der Vormonat bei wenig Umschlag gegen eine "
                "Fortsetzung spricht (z < 0)", filter_on="stm"),
        Variant("S1_saison_gewicht", "S", "Saisonalität im selben Kalendermonat mit Gewicht 0,15 im Composite",
                extra_weights={"season": 0.15}),
    ]


def variants_round2() -> list[Variant]:
    """Runde 2 (festgelegt 4. 12. 2026): eigene Ideen gegen die neue Basis (Halteband 60 %), siehe
    docs/experimente.md. Eigener Versuchszähler, die Basis ist die aktuelle Konfiguration."""
    return [
        Variant("basis", "-", "aktuelle Regel: Halteband 60 %, Einstieg täglich, Limit-Regel"),
        Variant("N1_marktampel", "N", "keine neuen Käufe, wenn der Index unter seiner 200-Tage-Linie liegt",
                market_filter="ma200"),
        Variant("N2_ruhiger_markt", "N", "keine neuen Käufe, wenn die 20-Tage-Volatilität des Index über ihrem "
                "80. Perzentil des letzten Jahres liegt", market_filter="ruhig"),
        Variant("N3_risiko_momentum", "N", "Momentum je Volatilität (12-1-Rendite / Jahresvola) mit Gewicht 0,15",
                extra_weights={"riskmom": 0.15}),
        Variant("N4_news_spruenge", "N", "Kurslücken mit Volumen als Nachrichten-Ersatz (63 Tage, auf − ab) mit "
                "Gewicht 0,15", extra_weights={"news": 0.15}),
        Variant("N5_kauf_am_ruecksetzer", "N", "Kauf nur an Tagen, an denen das Tagestief höchstens 0,25 ATR über "
                "der MA20 liegt", pullback_entry=True),
        Variant("N6_auswahl_52w", "N", "bei knappen Plätzen die Aktie nächst am 52-Wochen-Hoch zuerst",
                score_by="near_high"),
        Variant("N7_auswahl_comp", "N", "bei knappen Plätzen nach Composite-Rang allein statt Mischscore",
                score_by="comp"),
    ]


# ---------------- Bausteine ----------------

def plan_days(index: pd.DatetimeIndex, days: tuple[int, ...] = (2, 16)) -> np.ndarray:
    """Bool-Array: True am ersten Handelstag ab dem 2. bzw. 16. eines Monats (Sparplan-Ausführung)."""
    idx = pd.DatetimeIndex(index)
    out = np.zeros(len(idx), dtype=bool)
    if len(idx) == 0:
        return out
    periods = idx.to_period("M")
    for d in days:
        target = periods.to_timestamp() + pd.Timedelta(days=d - 1)
        ok = idx >= target
        key = pd.Series(ok, index=idx).groupby(periods.astype(str))
        first = key.transform(lambda s: s & ~s.shift(1, fill_value=False))
        out |= first.to_numpy()
    return out


def information_discreteness(close: pd.Series, window: int = 231, skip: int = 21) -> pd.Series:
    """ID nach Da, Gurun & Warachka (2014) über die Monate 12 bis 2 (letzter Monat ausgelassen).

    ID = sign(PRET) · (%neg − %pos); negativ = viele kleine Schritte in Trendrichtung (gleichmäßig).
    """
    r = close.pct_change(fill_method=None)
    pos = (r > 0).astype(float).where(r.notna())
    neg = (r < 0).astype(float).where(r.notna())
    pct_pos = pos.rolling(window, min_periods=int(window * 0.8)).mean().shift(skip)
    pct_neg = neg.rolling(window, min_periods=int(window * 0.8)).mean().shift(skip)
    pret = close.shift(skip) / close.shift(skip + window) - 1
    return np.sign(pret) * (pct_neg - pct_pos)


def composite_with(panel: factors.Panel, extra: dict[str, pd.DataFrame], extra_weights: dict[str, float],
                   markets: dict[str, str]) -> pd.DataFrame:
    """Composite-Rang wie factors.build, mit zusätzlichen z-Bausteinen."""
    w = dict(config.settings().get("composite_weights", {}))
    w.update(extra_weights)
    z = {**panel.z, **extra}
    base = panel.z["momentum"]
    idx, cols = base.index, base.columns
    num = pd.DataFrame(0.0, index=idx, columns=cols)
    den = pd.DataFrame(0.0, index=idx, columns=cols)
    for k, zk in z.items():
        wk = w.get(k, 0)
        if not wk:
            continue
        zk = zk.reindex(index=idx, columns=cols)
        num += zk.fillna(0) * wk
        den += zk.notna() * wk
    comp = (num / den.replace(0, np.nan)).where(base.notna())
    return factors.rank_by_market(comp, markets)


def short_term_momentum(close: pd.DataFrame, volume: pd.DataFrame, shares: dict[str, float],
                        markets: dict[str, str], window: int = 21) -> pd.DataFrame:
    """Medhat & Schmeling (2022): Vormonatsrendite × Umschlag-Rang (Aktienumschlag = Volumen / Aktienzahl).

    Hoher Umschlag: Gewinner laufen weiter (+), niedriger Umschlag: Gewinner drehen (−).
    Aktienzahl = heutige Marktkapitalisierung / heutiger Kurs (nicht zeitpunktgenau, ändert sich aber langsam);
    ohne Marktkapitalisierung fällt die Aktie heraus.
    """
    r1 = close / close.shift(window) - 1
    sh = pd.Series({tk: shares.get(tk, np.nan) for tk in close.columns}, dtype=float)
    turn = volume.rolling(window, min_periods=int(window * 0.8)).mean() / sh
    tr = factors.rank_by_market(turn, markets)
    return r1 * (2 * tr - 1)


def same_month_seasonality(close: pd.DataFrame, years: int = 10, min_obs: int = 3) -> pd.DataFrame:
    """Heston & Sadka (2008): Ø Rendite desselben Kalendermonats in den Vorjahren (Lags 12, 24, … Monate).

    Am Tag t im Monat M gilt der Wert für Monat M (nur Monate bis M − 12, also keine Zukunftsdaten).
    """
    m = close.resample("ME").last().pct_change(fill_method=None)
    lags = [m.shift(12 * k) for k in range(1, years + 1)]
    stack = np.stack([x.to_numpy() for x in lags])
    cnt = np.isfinite(stack).sum(axis=0)
    tot = np.where(np.isfinite(stack), stack, 0.0).sum(axis=0)
    avg = tot / np.maximum(cnt, 1)
    seas = pd.DataFrame(np.where(cnt >= min_obs, avg, np.nan), index=m.index, columns=m.columns)
    # Monatswert auf die Handelstage desselben Monats legen
    per = close.index.to_period("M")
    seas.index = seas.index.to_period("M")
    return seas.reindex(per).set_axis(close.index)


def news_jumps(data: dict[str, pd.DataFrame], feats: dict[str, pd.DataFrame], idx: pd.DatetimeIndex,
               window: int = 63, gap_atr: float = 1.0, vol_mult: float = 2.0) -> pd.DataFrame:
    """Eigene Formel: Kurslücken mit hohem Volumen als Ersatz für Nachrichten (vgl. Chan 2003: Kursbewegungen mit
    Nachricht laufen weiter, ohne Nachricht drehen sie). Zählt in `window` Tagen Lücken ≥ gap_atr × ATR bei
    Volumen ≥ vol_mult × Ø: +1 nach oben, −1 nach unten."""
    out = {}
    for tk, f in feats.items():
        df = data[tk]
        gap = df["Open"] - df["Close"].shift(1)
        atr_prev = f["atr14"].shift(1)
        loud = f["vol_ratio"] >= vol_mult
        ev = ((gap >= gap_atr * atr_prev) & loud).astype(float) - ((gap <= -gap_atr * atr_prev) & loud).astype(float)
        out[tk] = ev.where(atr_prev.notna()).rolling(window, min_periods=window).sum()
    return pd.DataFrame(out).reindex(idx)


def market_flags(benchmarks: dict[str, pd.DataFrame], ma: int = 200, vol_q: float = 0.8) -> dict[str, pd.DataFrame]:
    """Je Markt: Index über MA200 ("ma200") und Index-Volatilität nicht erhöht ("ruhig")."""
    out = {}
    for mkt, b in benchmarks.items():
        if b is None or b.empty:
            continue
        c = b["Close"]
        v20 = c.pct_change().rolling(20).std()
        thr = v20.rolling(252, min_periods=200).quantile(vol_q)
        out[mkt] = pd.DataFrame({"ma200": c > c.rolling(ma).mean(), "ruhig": ~(v20 > thr), "close": c,
                                 "open": b["Open"] if "Open" in b.columns else np.nan})
    return out


@dataclass
class Prepared:
    data: dict[str, pd.DataFrame]
    feats: dict[str, pd.DataFrame]
    markets: dict[str, str]
    panel: factors.Panel
    extra_z: dict[str, pd.DataFrame]
    market: dict[str, pd.DataFrame] = field(default_factory=dict)
    _comp_cache: dict = field(default_factory=dict)

    def comp(self, extra_weights: dict[str, float]) -> pd.DataFrame:
        if not extra_weights:
            return self.panel.comp_rank
        key = tuple(sorted(extra_weights.items()))
        if key not in self._comp_cache:
            self._comp_cache[key] = composite_with(self.panel, {k: self.extra_z[k] for k in extra_weights},
                                                   extra_weights, self.markets)
        return self._comp_cache[key]


def prepare(data: dict[str, pd.DataFrame], markets: dict[str, str], sectors: dict[str, str],
            benchmarks: dict[str, pd.DataFrame], shares: dict[str, float] | None = None,
            members: dict[str, pd.Series] | None = None) -> Prepared:
    """members (zeitpunktgenaue Indexliste): Ränge und Zusatz-z-Werte nur über die Mitglieder des Tages. Wer
    run_variant(members=...) zeitpunktgenau rechnet, sollte dieselben members hier übergeben; sonst ranken spätere
    Mitglieder mit (Prüfer-Fund 6). run_variant(members=...) bleibt zusätzlich der Einstiegsfilter."""
    feats = {tk: features(df) for tk, df in data.items() if len(df) > 260}
    panel = factors.build(feats, markets, sectors, benchmarks, members=members)
    idx = panel.comp_rank.index
    mask = factors.member_mask(members, idx, list(feats))

    def zm(X: pd.DataFrame) -> pd.DataFrame:
        X = X if mask is None else X.where(mask.reindex(index=X.index, columns=X.columns).fillna(True).astype(bool))
        return factors.zscore(X, sectors, markets)

    close = pd.DataFrame({tk: f["close"] for tk, f in feats.items()}).reindex(idx)
    vol = pd.DataFrame({tk: data[tk]["Volume"] for tk in feats}).reindex(idx)
    fip = pd.DataFrame({tk: information_discreteness(f["close"]) for tk, f in feats.items()}).reindex(idx)
    extra = {
        "fip": zm(-fip),  # hoch = gleichmäßiger
        "stm": zm(short_term_momentum(close, vol, shares or {}, markets)),
        "season": zm(same_month_seasonality(close)),
        "riskmom": zm(pd.DataFrame({tk: f["mom_12_1"] / f["vol_ann"].replace(0, np.nan)
                                    for tk, f in feats.items()}).reindex(idx)),
        "news": zm(news_jumps(data, feats, idx)),
    }
    return Prepared(data, feats, markets, panel, extra, market_flags(benchmarks))


def run_variant(p: Prepared, v: Variant, fm: fees.FeeModel, position_eur: float,
                start: str | None = None, members: dict[str, pd.Series] | None = None) -> list[TradeResult]:
    """momentum_trend long im Mittel-Horizont mit denselben Regeln wie backtest.run, plus Variante."""
    s = config.settings()
    entry_rank = float(v.entry_rank or s.get("entry_rank", 0.90))
    min_px, min_turn = float(s.get("min_price", 2.0)), float(s.get("min_avg_turnover_eur", 0))
    max_gap = None if v.plan_entry else float(s.get("entry", {}).get("max_gap_atr", 0.5))
    hz_backup = copy.deepcopy(s["horizons"]["mittel"])
    s["horizons"]["mittel"].update(v.hz_override)
    comp_all = p.comp(v.extra_weights)
    mom_all = p.panel.mom_rank
    start_ts = pd.Timestamp(start) if start else None
    out: list[TradeResult] = []
    try:
        for tk, f in p.feats.items():
            df = p.data[tk]
            mkt = p.markets.get(tk, "us")
            idx = f.index
            comp = comp_all[tk].reindex(idx).to_numpy() if tk in comp_all.columns else None
            mom = mom_all[tk].reindex(idx).to_numpy() if tk in mom_all.columns else None
            if comp is None or mom is None:
                continue
            fz = p.extra_z[v.filter_on] if v.filter_on else None
            rz = p.extra_z.get(v.relax_on) if v.relax_on else None
            relax = (rz[tk].reindex(idx).fillna(0).to_numpy() if rz is not None and tk in rz.columns
                     else np.zeros(len(idx)))
            vz = p.extra_z.get(v.veto_on) if v.veto_on else None
            veto = (vz[tk].reindex(idx).fillna(0).to_numpy() if vz is not None and tk in vz.columns
                    else np.zeros(len(idx)))
            filt = (fz[tk].reindex(idx).to_numpy() if fz is not None and tk in fz.columns
                    else np.full(len(idx), np.nan))
            close = f["close"].to_numpy()
            ma200 = f["ma200"].to_numpy()
            ok_cols = f[["ma50", "atr14"]].notna().all(axis=1).to_numpy()
            turn = f["turnover20"].to_numpy() * markets_mod.approx_eur(markets_mod.currency_of(tk))
            plan = plan_days(idx) if v.plan_entry else None
            mf = p.market.get(mkt)
            mflag = (mf[v.market_filter].reindex(idx, method="ffill").fillna(True).to_numpy()
                     if v.market_filter and mf is not None else None)
            bclose = mf["close"] if mf is not None else None
            bopen = mf["open"] if mf is not None and "open" in mf.columns else None
            low = p.data[tk]["Low"].reindex(idx).to_numpy()
            ma20 = f["ma20"].to_numpy()
            atr14 = f["atr14"].to_numpy()
            nh = f["near_high"].to_numpy()
            mem = members.get(tk) if members else None
            mem_arr = mem.reindex(idx, method="ffill").fillna(False).to_numpy(dtype=bool) if mem is not None else None
            busy_until = -1
            n = len(f)
            for i in range(260, n - 1):
                if start_ts is not None and idx[i] < start_ts:
                    continue
                if v.plan_entry:
                    e = i + v.plan_lag          # Ausführungstag
                    if e >= n or not plan[e]:
                        continue
                    sim_i = e - 1               # simulate steigt am Folgetag von sim_i ein
                else:
                    sim_i = i
                if busy_until >= sim_i:
                    continue
                cr, mr = comp[i], mom[i]
                if not (np.isfinite(cr) and np.isfinite(mr)) or not ok_cols[i]:
                    continue
                if close[i] < min_px or not (turn[i] >= min_turn):
                    continue
                above = np.isfinite(ma200[i]) and (close[i] > ma200[i] or (
                    relax[i] > 0 and close[i] > ma200[i] * (1 - v.relax_ma200)))
                if not (cr >= entry_rank and above):
                    continue
                if veto[i] > 0:
                    continue
                if v.filter_on == "fip" and not (np.isfinite(filt[i]) and filt[i] > 0):
                    continue
                if v.filter_on == "stm" and np.isfinite(filt[i]) and filt[i] < 0:
                    continue
                if v.filter_on not in (None, "fip", "stm") and not (np.isfinite(filt[i]) and filt[i] > 0):
                    continue
                if mem_arr is not None and not mem_arr[i]:
                    continue
                if mflag is not None and not bool(mflag[i]):
                    continue
                if v.pullback_entry and not (np.isfinite(ma20[i]) and low[i] <= ma20[i] + 0.25 * atr14[i]):
                    continue
                d0 = df
                if v.plan_entry and v.plan_price == "close":
                    d0 = df.copy()
                    d0.iloc[sim_i + 1, d0.columns.get_loc("Open")] = d0["Close"].iloc[sim_i + 1]
                sim = simulate(d0, f, sim_i, "long", "mittel", rank=comp, max_gap_atr=max_gap)
                if sim is None:
                    continue
                days, gross, reason, partial = sim
                busy_until = sim_i + days + 1
                buy_fee = 0.0 if v.buy_fee_zero else fm.order_fee(position_eur)
                sell_fee = fm.order_fee(position_eur * (1 + gross))
                sp = fees.spread_pct(turn[i], mkt)   # Umsatz in Euro (vorher Handelswährung: Yen, Pence zu günstig)
                c = (buy_fee + sell_fee) / position_eur * 100 + sp
                if v.score_by == "near_high":
                    score = float(nh[i]) * 100 if np.isfinite(nh[i]) else 0.0
                elif v.score_by == "comp":
                    score = float(cr) * 100
                else:
                    score = round(100 * (0.6 * cr + 0.4 * mr), 1)
                x_i = min(n - 1, sim_i + 1 + days)
                bench_ret = backtest.bench_return(bclose, bopen, idx[sim_i + 1], idx[x_i], "long",
                                                  exit_at_open=reason not in backtest.INTRADAY_EXITS
                                                  and sim_i + 1 + days < n - 1)
                out.append(TradeResult(tk, "momentum_trend", "long", "mittel", idx[sim_i], days, gross * 100,
                                       gross * 100 - c, reason, c, bench_ret, score, mkt, sp, idx[sim_i + 1],
                                       idx[min(n - 1, sim_i + 1 + days)], float(d0["Open"].iat[sim_i + 1]), "mittel"))
    finally:
        s["horizons"]["mittel"] = hz_backup
    return out


# ---------------- Auswertung ----------------

def _summary(res: list[TradeResult], slots: int) -> dict:
    if not res:
        return {"trades": 0}
    df = pd.DataFrame([r.__dict__ for r in res])
    net = df["net_pct"]
    sd = net.std(ddof=1)
    # t mit Monats-Clustern (gleichzeitig laufende Trades sind nicht unabhängig), alter t-Wert je Trade zum Vergleich
    t, n_months = backtest.t_cluster(net, df["entry_date"])
    m = backtest.month_means(net, df["entry_date"])
    msd = float(m.std(ddof=1)) if len(m) > 1 else 0.0
    taken = pd.DataFrame([r.__dict__ for r in select_top(res, slots)])
    years = taken.groupby(taken["entry_date"].dt.year)["net_pct"].sum() / slots if len(taken) else pd.Series(dtype=float)
    return {
        "trades": len(df), "avg_net_pct": float(net.mean()), "t_stat": t if np.isfinite(t) else 0.0,
        "t_stat_naiv": backtest.t_naive(net), "months": n_months,
        "sharpe": float(net.mean() / sd) if sd else 0.0,
        "sharpe_m": float(m.mean() / msd) if msd > 0 else 0.0,
        "skew_m": float(m.skew()) if len(m) > 2 else 0.0, "kurt_m": float(m.kurt()) + 3 if len(m) > 3 else 3.0,
        "avg_days": float(df["days"].mean()), "avg_cost_pct": float(df["cost_pct"].mean()),
        "alpha_pct": float((df["net_pct"] - df["bench_pct"]).mean()),
        "port_alpha_pct": (float((taken["net_pct"] - taken["bench_pct"]).groupby(taken["entry_date"].dt.year).sum().mean()
                                 / slots) if len(taken) else float("nan")),
        "skew": float(net.skew()) if len(net) > 2 else 0.0, "kurt": float(net.kurt()) + 3 if len(net) > 3 else 3.0,
        "port_trades": len(taken), "port_pa_pct": float(years.mean()) if len(years) else float("nan"),
        "port_years": {int(k): round(float(v), 1) for k, v in years.items()},
    }


def paired_diff(base: list[TradeResult], var: list[TradeResult], months: int = 1) -> dict:
    """Gepaarter Vergleich: Ø Netto je Einstiegsmonat (gleichgewichtet über Aktien), Differenz Variante − Basis."""
    def monthly(res):
        if not res:
            return pd.Series(dtype=float)
        df = pd.DataFrame([r.__dict__ for r in res])
        return df.groupby(df["entry_date"].dt.to_period("M"))["net_pct"].mean()
    b, v = monthly(base), monthly(var)
    both = pd.concat([b, v], axis=1, keys=["b", "v"]).dropna()
    if len(both) < 3:
        return {"months": len(both), "diff_pct": float("nan"), "t_diff": float("nan")}
    d = both["v"] - both["b"]
    sd = d.std(ddof=1)
    return {"months": len(both), "diff_pct": float(d.mean()),
            "t_diff": float(d.mean() / (sd / math.sqrt(len(d)))) if sd > 0 else 0.0}


def evaluate(results: dict[str, list[TradeResult]], split: str, slots: int = 4) -> pd.DataFrame:
    """Kennzahlen je Variante getrennt für Entwicklung (< split) und Lock-box (>= split)."""
    cut = pd.Timestamp(split)
    rows = []
    for part in ("dev", "lockbox"):
        sel = {k: [r for r in v if (r.entry_date < cut) == (part == "dev")] for k, v in results.items()}
        summ = {k: _summary(v, slots) for k, v in sel.items()}
        sharpes = [x.get("sharpe_m", 0.0) for x in summ.values() if x.get("trades")]
        for k, x in summ.items():
            if not x.get("trades"):
                rows.append({"part": part, "variant": k, "trades": 0})
                continue
            pd_ = paired_diff(sel["basis"], sel[k]) if k != "basis" else {"diff_pct": 0.0, "t_diff": float("nan"),
                                                                            "months": None}
            rows.append({
                "part": part, "variant": k, "trades": x["trades"], "avg_net_pct": round(x["avg_net_pct"], 2),
                "t_stat": round(x["t_stat"], 2), "t_stat_naiv": round(x["t_stat_naiv"], 2), "avg_days": round(x["avg_days"], 0),
                "avg_cost_pct": round(x["avg_cost_pct"], 2),
                "diff_vs_basis_pct": round(pd_["diff_pct"], 2), "t_diff": round(pd_["t_diff"], 2),
                # DSR auf den Monatsmitteln mit effektivem n = Zahl der Einstiegsmonate
                "dsr": round(deflated_sharpe(x["sharpe_m"], x["months"], x["skew_m"], x["kurt_m"], sharpes), 3),
                "alpha_pct": round(x["alpha_pct"], 2),
                "port_trades": x["port_trades"], "port_pa_pct": round(x["port_pa_pct"], 1),
                "port_alpha_pct": round(x["port_alpha_pct"], 1),
                "port_worst_year": min(x["port_years"].values()) if x["port_years"] else None,
                "port_years": x["port_years"],
            })
    return pd.DataFrame(rows)


# ---------------- Laden und Kommandozeile ----------------

def load(conn, markets: list[str] | None, max_n: int | None = None, scan_only: bool = True):
    """Kurse, Märkte, Sektoren und Benchmarks wie im Backtest-Befehl.

    scan_only=False: alle Werte der Märkte, auch solche, die der Signal-Scan (noch) nicht prüft (Runde 7)."""
    from . import data, sectors, universe
    markets = markets or markets_mod.signal_keys()
    secs = universe.load(conn, markets) if scan_only else universe.load_markets(conn, markets)
    if max_n:
        secs = secs[:max_n]
    funda = sectors.load(conn)
    dfs, mk, sc = {}, {}, {}
    for sec in secs:
        df = data.load_prices(conn, sec["ticker"])
        if len(df) > 300:
            dfs[sec["ticker"]] = df
            mk[sec["ticker"]] = sec["market"]
            sc[sec["ticker"]] = sectors.normalize((funda.get(sec["ticker"]) or {}).get("sector") or sec.get("sector"))
    s = config.settings()
    bench = {m: data.load_prices(conn, markets_mod.benchmark(m)) for m in markets}
    shares = {}
    for tk, df in dfs.items():
        mc = (funda.get(tk) or {}).get("market_cap")
        last = float(df["Close"].iloc[-1]) if len(df) else 0.0
        if mc and last > 0:
            shares[tk] = float(mc) / last
    return dfs, mk, sc, bench, shares


def run_all(conn, markets: list[str], fm: fees.FeeModel, position_eur: float, lockbox: str, slots: int = 4,
            only: list[str] | None = None, start: str | None = None, max_n: int | None = None, log=print,
            round_: int = 1):
    dfs, mk, sc, bench, shares = load(conn, markets, max_n)
    first = min(df.index.min() for df in dfs.values())
    log(f"Experimente über {len(dfs)} Aktien ab {first.date()}, Position {position_eur:.0f} €, {fm.name}, "
        f"Lock-box ab {lockbox}.")
    prep = prepare(dfs, mk, sc, bench, shares)
    results = {}
    for v in (variants_round2() if round_ == 2 else variants()):
        if only and v.name not in only and v.name != "basis":
            continue
        log(f"  rechne {v.name}: {v.note}")
        results[v.name] = run_variant(prep, v, fm, position_eur, start=start)
    return evaluate(results, lockbox, slots=slots), results


def main(argv: list[str] | None = None) -> None:
    import argparse
    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.research")
    ap.add_argument("--db", help="Pfad zur Datenbank (Standard: ~/.find_stocks/find_stocks.db)")
    ap.add_argument("--markt", nargs="+", default=["us", "de"])
    ap.add_argument("--broker", default="tr")
    ap.add_argument("--tarif", default="bestpreis")
    ap.add_argument("--positionsgroesse", type=float, default=200.0)
    ap.add_argument("--plaetze", type=int, default=4)
    ap.add_argument("--lockbox", default="2019-01-01")
    ap.add_argument("--lockbox-zeigen", action="store_true")
    ap.add_argument("--varianten", nargs="+")
    ap.add_argument("--max-aktien", type=int)
    ap.add_argument("--csv")
    ap.add_argument("--runde", type=int, default=1, choices=[1, 2])
    a = ap.parse_args(argv)
    from pathlib import Path
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model(a.broker, a.tarif)
    table, _ = run_all(conn, a.markt, fm, a.positionsgroesse, a.lockbox, a.plaetze, a.varianten, max_n=a.max_aktien,
                       round_=a.runde)
    if not a.lockbox_zeigen:
        table = table[table["part"] == "dev"]
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_colwidth", 90):
        print(table.to_string(index=False))
    if a.csv:
        table.to_csv(a.csv, index=False)


if __name__ == "__main__":
    main()
