"""Querschnitts-Faktoren: Residual-Momentum, Composite-Score, Sektor-Stärke, Marktlage.

Formeln (Quellen im Recherchebericht):

Residual-Momentum (Blitz, Huij & Martens 2011; Sharpe 0,48 statt 0,25 bei klassischem Momentum)
    r_i,t = a + b_m * Markt_t + b_s * Sektor_t + e_i,t      OLS über die letzten 36 Monate (min. 24)
    ResMom = Summe(e über Monate t-11 … t-1) / Standardabweichung(e über dieselben Monate)
    -> Firmenspezifische Stärke ohne Markt- und Sektor-Rückenwind; der jüngste Monat wird
       ausgelassen (kurzfristige Umkehr).

Composite (2–6 Monate), Gewichte aus settings.yaml (Expertenschätzung, nicht optimiert):
    z_k = (x_k − Mittel) / Std, je Markt UND Sektor (sektorneutral, wenn Gruppe >= 5 Aktien,
          sonst je Markt), auf ±3 begrenzt (winsorisiert)
    Composite = Σ w_k z_k / Σ w_k über die vorhandenen Bausteine
    Bausteine: Residual-Momentum, Nähe 52-Wochen-Hoch (George/Hwang 2004), niedrige Volatilität,
               Qualität (ROA, Bruttomarge), Value (1/KBV, 1/KGV), Sektor-Trend (Branchenmomentum,
               nur kleines Gewicht: allein nach Kosten nicht robust, als Rückenwind-Filter sinnvoll)

Marktlage je Land (Index):
    Bulle   = Index über MA200
    nervös  = 20-Tage-Volatilität > 1,25 × ihr Median der letzten 12 Monate oder > 25 % p. a.
    Rebound = 24-Monats-Rendite < 0 und 1-Monats-Rendite > 0 (Daniel/Moskowitz: Momentum-Crash-Gefahr)
"""
from __future__ import annotations

from dataclasses import dataclass, field

import hashlib

import numpy as np
import pandas as pd

from . import config


# ---------------------------------------------------------------- Hilfsfunktionen

def month_end(close: pd.Series) -> pd.Series:
    """Monatsschlusskurse (Index = Kalender-Monatsende, nur abgeschlossene Monate zählen beim Vorwärtsfüllen)."""
    return close.resample("ME").last()


def residual_momentum(stock_m: pd.Series, factors_m: pd.DataFrame, window: int = 36,
                      min_months: int = 24) -> pd.Series:
    """Residual-Momentum je Monatsende. stock_m/factors_m: Monatsrenditen."""
    df = pd.concat([stock_m.rename("y"), factors_m], axis=1).dropna()
    out = pd.Series(np.nan, index=stock_m.index)
    if len(df) < min_months:
        return out
    y = df["y"].to_numpy()
    X = np.column_stack([np.ones(len(df)), df.drop(columns="y").to_numpy()])
    out.loc[df.index] = _residual_cached(y, X, window, min_months)
    return out


def _residual_cached(y: np.ndarray, X: np.ndarray, window: int = 36, min_months: int = 24) -> np.ndarray:
    # Gleiche Monatsrenditen ergeben das gleiche Ergebnis: Kontexte der einzelnen Profile und Neubauten nach ein paar
    # neuen Kursen rechnen sonst jedes Mal dieselben Regressionen (größter Teil der Bauzeit)
    key = (hashlib.sha256(y.tobytes() + X.tobytes()).digest(), X.shape, window, min_months)
    vals = _RESID_CACHE.get(key)
    if vals is None:
        vals = _residual_values(y, X, window, min_months)
        if len(_RESID_CACHE) >= _RESID_MAX:
            _RESID_CACHE.clear()
        _RESID_CACHE[key] = vals
    return vals


_RESID_CACHE: dict = {}
_RESID_MAX = 20000               # je Eintrag rund 60 Zahlen, zusammen höchstens rund 20 MB


def _residual_values(y: np.ndarray, X: np.ndarray, window: int, min_months: int) -> np.ndarray:
    vals = np.full(len(y), np.nan)
    for t in range(min_months - 1, len(y)):
        lo = max(0, t - window + 1)
        yy, XX = y[lo:t + 1], X[lo:t + 1]
        beta, *_ = np.linalg.lstsq(XX, yy, rcond=None)
        e = yy - XX @ beta
        last = e[-12:-1]
        sd = last.std(ddof=1)
        if len(last) >= 6 and sd > 0:
            vals[t] = last.sum() / sd
    return vals


def zscore(X: pd.DataFrame, groups: dict[str, str], markets: dict[str, str], min_size: int = 5,
           clip: float = 3.0) -> pd.DataFrame:
    """Sektorneutrale z-Werte je Zeile (Datum). Gruppen mit < min_size Werten fallen auf den Markt zurück."""
    if X.empty:
        return X
    Xt = X.T
    gkeys = pd.Series({tk: f"{markets.get(tk, 'us')}|{groups.get(tk) or '?'}" for tk in Xt.index})
    mkeys = pd.Series({tk: markets.get(tk, "us") for tk in Xt.index})
    g = Xt.groupby(gkeys)
    z = (Xt - g.transform("mean")) / g.transform("std").replace(0, np.nan)
    cnt = g.transform("count")
    cnt.loc[gkeys.str.endswith("|?")] = 0
    gm = Xt.groupby(mkeys)
    zm = (Xt - gm.transform("mean")) / gm.transform("std").replace(0, np.nan)
    z = z.where(cnt >= min_size, zm)
    return z.T.clip(-clip, clip)


def rank_by_market(X: pd.DataFrame, markets: dict[str, str]) -> pd.DataFrame:
    if X.empty:
        return X
    mkeys = pd.Series({tk: markets.get(tk, "us") for tk in X.columns})
    return X.T.groupby(mkeys).rank(pct=True).T


# ---------------------------------------------------------------- Marktlage

@dataclass
class MarketState:
    bull: bool
    nervous: bool
    rebound: bool
    vol20: float
    text: str
    breadth: float | None = None

    def add_breadth(self, share: float | None, min_share: float = 0.40) -> None:
        """Marktbreite: Anteil der Aktien über ihrer MA200. Schmale Rally (Index steigt, wenige Aktien) = nervös."""
        if share is None or not np.isfinite(share):
            return
        self.breadth = share
        self.text += f", Marktbreite {share:.0%} über MA200"
        if self.bull and share < min_share and not self.nervous:
            self.nervous = True
            self.text += " (schmal: nervös)"


def market_state(bench: pd.DataFrame | None, ma: int = 200, on: pd.Timestamp | None = None) -> MarketState:
    if bench is None or bench.empty or len(bench) < ma:
        return MarketState(True, False, False, float("nan"), "Marktlage unbekannt (keine Indexdaten)")
    close = bench["Close"]
    if on is not None:
        close = close[close.index <= on]
    m = close.rolling(ma).mean()
    bull = bool(close.iloc[-1] > m.iloc[-1])
    vol20 = close.pct_change().rolling(20).std() * np.sqrt(252)
    v = float(vol20.iloc[-1])
    med = float(vol20.iloc[-252:].median())
    nervous = bool(v > 1.25 * med or v > 0.25)
    r24 = close.iloc[-1] / close.iloc[-min(len(close), 504)] - 1
    r1 = close.iloc[-1] / close.iloc[-22] - 1 if len(close) > 22 else 0
    rebound = bool(r24 < 0 and r1 > 0)
    parts = [f"Index {'über' if bull else 'unter'} MA{ma}", f"Vola 20T {v * 100:.0f} % ({'nervös' if nervous else 'ruhig'})"]
    if rebound:
        parts.append("Erholung nach Bärenmarkt: Momentum-Crash-Gefahr")
    return MarketState(bull, nervous, rebound, v, ", ".join(parts))


def rebound_series(bench: pd.DataFrame) -> pd.Series:
    c = bench["Close"]
    return (c / c.shift(504) - 1 < 0) & (c / c.shift(21) - 1 > 0)


# ---------------------------------------------------------------- Panel

@dataclass
class Panel:
    comp_rank: pd.DataFrame          # Composite-Rang 0..1 je Markt (Datum × Ticker)
    mom_rank: pd.DataFrame           # Residual-Momentum-Rang 0..1 je Markt
    z: dict[str, pd.DataFrame]       # z-Werte der Bausteine
    sector_table: pd.DataFrame       # letzter Stand je (Markt, Sektor)
    sector_of: dict[str, str] = field(default_factory=dict)
    sector_index: dict[str, pd.Series] = field(default_factory=dict)
    # Composite-Rang ohne Qualität/Value (nur Kursbausteine). So rechnet der Backtest jede Zeile; Qualität und
    # Value gibt es nur als heutigen Stand (letzte Zeile). Für das Halteband-Urteil an einem Prüftag nötig, damit
    # das Urteil am Tag danach nicht kippt (None = wie comp_rank).
    comp_rank_band: pd.DataFrame | None = None

    def last(self, ticker: str) -> dict:
        def _v(df):
            if ticker not in df.columns:
                return None
            s = df[ticker].dropna()
            return float(s.iloc[-1]) if len(s) else None
        return {"comp": _v(self.comp_rank), "mom": _v(self.mom_rank),
                **{k: _v(v) for k, v in self.z.items()}}

    def at(self, ticker: str, date) -> tuple[float | None, float | None]:
        def _v(df):
            if ticker not in df.columns or date not in df.index:
                return None
            v = df.at[date, ticker]
            return float(v) if np.isfinite(v) else None
        return _v(self.comp_rank), _v(self.mom_rank)

    def sector_info(self, ticker: str, market: str) -> dict | None:
        sec = self.sector_of.get(ticker)
        if not sec or self.sector_table.empty:
            return None
        key = (market, sec)
        if key not in self.sector_table.index:
            return None
        return self.sector_table.loc[key].to_dict()


def _sector_indices(closes: pd.DataFrame, groups: dict[str, str], markets: dict[str, str],
                    min_members: int = 3) -> dict[tuple[str, str], pd.Series]:
    rets = closes.pct_change(fill_method=None)
    out = {}
    keys: dict[tuple[str, str], list[str]] = {}
    for tk in closes.columns:
        sec = groups.get(tk)
        if sec:
            keys.setdefault((markets.get(tk, "us"), sec), []).append(tk)
    for key, members in keys.items():
        if len(members) < min_members:
            continue
        r = rets[members].clip(-0.5, 0.5).mean(axis=1, skipna=True).fillna(0)
        out[key] = (1 + r).cumprod()
    return out


# Handelstage, über die ein fehlender Kurs (Feiertag einer Börse) mit dem letzten Wert weitergeführt wird.
FILL_DAYS = 5


def member_mask(members: dict[str, pd.Series] | None, index: pd.Index, tickers: list[str]) -> pd.DataFrame | None:
    """Datum × Ticker: True, wenn die Aktie an dem Tag zum Index gehörte. Ticker ohne Reihe sind unbeschränkt."""
    if not members:
        return None
    m = pd.DataFrame(True, index=index, columns=tickers)
    for tk in tickers:
        ser = members.get(tk)
        if ser is not None:
            m[tk] = ser.reindex(index, method="ffill").fillna(False).astype(bool).to_numpy()
    return m


def build(feats: dict[str, pd.DataFrame], markets: dict[str, str], sectors: dict[str, str],
          benchmarks: dict[str, pd.DataFrame] | None = None, fundamentals: dict[str, dict] | None = None,
          with_residual: bool = True, members: dict[str, pd.Series] | None = None) -> Panel:
    """Berechnet alle Querschnitts-Bausteine für die übergebenen Aktien (feats aus indicators.features).

    members (zeitpunktgenauer Lauf, survivorship.prepare): z-Werte und Ränge nur über die Aktien, die an dem Tag zum
    Index gehörten (wie runde22 ivol.where(mem)); spätere Mitglieder verschieben die Ränge früherer Tage nicht mehr.
    Nicht-Mitglieder bekommen an diesen Tagen keinen Rang. Die Sektor-Indizes bleiben über alle geladenen Aktien."""
    s = config.settings()
    w = s.get("composite_weights", {})
    benchmarks = benchmarks or {}
    closes = pd.DataFrame({tk: f["close"] for tk, f in feats.items()}).sort_index()
    if closes.empty:
        empty = pd.DataFrame()
        return Panel(empty, empty, {}, pd.DataFrame())
    tickers = list(closes.columns)
    mask = member_mask(members, closes.index, tickers)

    def only_members(X: pd.DataFrame) -> pd.DataFrame:
        return X if mask is None else X.where(mask.reindex(index=X.index, columns=X.columns).fillna(True).astype(bool))

    # Sektor-Indizes (gleichgewichtet je Markt und Sektor)
    sidx = _sector_indices(closes, sectors, markets)
    sector_rows = []
    sector_mom_daily: dict[tuple[str, str], pd.Series] = {}
    for (mkt, sec), idx in sidx.items():
        mom = idx.shift(21) / idx.shift(252) - 1
        sector_mom_daily[(mkt, sec)] = mom
        ma = idx.rolling(200).mean()
        sector_rows.append({"market": mkt, "sector": sec, "mom_12_1": float(mom.iloc[-1]) if len(mom) else np.nan,
                            "mom_3m": float(idx.iloc[-1] / idx.iloc[-64] - 1) if len(idx) > 64 else np.nan,
                            "above_ma200": bool(idx.iloc[-1] > ma.iloc[-1]) if np.isfinite(ma.iloc[-1]) else None,
                            "members": sum(1 for tk in tickers if sectors.get(tk) == sec and markets.get(tk) == mkt)})
    sector_table = pd.DataFrame(sector_rows)
    if not sector_table.empty:
        sector_table["rank"] = sector_table.groupby("market")["mom_12_1"].rank(pct=True)
        sector_table = sector_table.set_index(["market", "sector"])

    # Residual-Momentum (monatlich, vorwärts gefüllt auf Handelstage)
    raw_mom = pd.DataFrame({tk: (f["mom_12_1"] + f["mom_6_1"]) / 2 for tk, f in feats.items()})
    raw_mom = raw_mom.reindex(closes.index).ffill(limit=FILL_DAYS)
    resid = pd.DataFrame(index=closes.index, columns=tickers, dtype=float)
    if with_residual:
        monthly = closes.resample("ME").last().pct_change(fill_method=None)
        mkt_m: dict[str, pd.Series] = {}
        for mkt in set(markets.values()):
            b = benchmarks.get(mkt)
            if b is not None and not b.empty:
                mkt_m[mkt] = b["Close"].resample("ME").last().pct_change()
            else:
                members = [tk for tk in tickers if markets.get(tk) == mkt]
                mkt_m[mkt] = monthly[members].mean(axis=1)
        sec_m = {key: idx.resample("ME").last().pct_change() for key, idx in sidx.items()}
        # Wie residual_momentum je Aktie, aber auf Matrizen: Faktoren je Markt/Sektor einmal ausrichten und das
        # Ergebnis in einem Schritt auf Handelstage füllen (pandas je Aktie kostete den größten Teil der Bauzeit)
        min_months = 24
        Y = monthly[tickers].to_numpy(dtype=float)
        R = np.full(Y.shape, np.nan)
        fac_x: dict[tuple, np.ndarray] = {}
        for j, tk in enumerate(tickers):
            mkt = markets.get(tk, "us")
            key = (mkt, sectors.get(tk))
            if key not in fac_x:
                cols = [mkt_m[mkt]] + ([sec_m[key]] if key in sec_m else [])
                fac_x[key] = np.column_stack([np.ones(len(monthly))] + [c.reindex(monthly.index).to_numpy(dtype=float)
                                                                       for c in cols])
            X = fac_x[key]
            ok = ~np.isnan(Y[:, j]) & ~np.isnan(X).any(axis=1)
            if ok.sum() >= min_months:
                R[ok, j] = _residual_cached(Y[ok, j], X[ok], min_months=min_months)
        rm = pd.DataFrame(R, index=monthly.index, columns=tickers)
        resid = rm.reindex(closes.index.union(rm.index)).ffill().reindex(closes.index)

    def frame(col: str) -> pd.DataFrame:
        # Feiertag an einer Börse: letzten Wert je Ticker begrenzt weiterführen, sonst fehlen dem Composite an
        # dem Tag Bausteine (Rang nur aus Momentum/Qualität/Value).
        return pd.DataFrame({tk: f[col] for tk, f in feats.items()}).reindex(closes.index).ffill(limit=FILL_DAYS)

    z: dict[str, pd.DataFrame] = {}
    z_raw = zscore(only_members(raw_mom), sectors, markets)
    z_res = zscore(only_members(resid), sectors, markets)
    z["momentum"] = z_res.where(z_res.notna(), z_raw)
    z["high52"] = zscore(only_members(frame("near_high")), sectors, markets)
    z["lowvol"] = zscore(only_members(-frame("vol_ann")), sectors, markets)
    if sector_mom_daily:
        leer = np.full(len(closes.index), np.nan)
        daily = {k: v.reindex(closes.index).to_numpy(dtype=float) for k, v in sector_mom_daily.items()}
        sm = pd.DataFrame({tk: daily.get((markets.get(tk, "us"), sectors.get(tk)), leer) for tk in tickers},
                          index=closes.index)
        z["sector"] = zscore(only_members(sm), {}, markets)
    if fundamentals:
        def static(fn) -> pd.DataFrame:
            vals = {tk: fn(fundamentals.get(tk) or {}) for tk in tickers}
            row = pd.DataFrame([vals], index=[closes.index[-1]], dtype=float)
            return zscore(row, sectors, markets)

        def _inv(v):
            return 1 / v if v and v > 0 else np.nan

        q1 = static(lambda d: d.get("roa"))
        q2 = static(lambda d: d.get("gross_margin"))
        v1 = static(lambda d: _inv(d.get("price_to_book")))
        v2 = static(lambda d: _inv(d.get("forward_pe")))
        z["quality"] = pd.concat([q1, q2]).groupby(level=0).mean().reindex(closes.index)
        z["value"] = pd.concat([v1, v2]).groupby(level=0).mean().reindex(closes.index)

    weights = {"momentum": w.get("momentum", 0.35), "high52": w.get("high52", 0.15), "lowvol": w.get("lowvol", 0.15),
               "quality": w.get("quality", 0.25), "value": w.get("value", 0.10), "sector": w.get("sector", 0.10)}

    def combine(skip: tuple[str, ...] = ()) -> pd.DataFrame:
        num = pd.DataFrame(0.0, index=closes.index, columns=tickers)
        den = pd.DataFrame(0.0, index=closes.index, columns=tickers)
        for k, zk in z.items():
            wk = weights.get(k, 0)
            if not wk or k in skip:
                continue
            zk = zk.reindex(index=closes.index, columns=tickers)
            num += zk.fillna(0) * wk
            den += zk.notna() * wk
        return (num / den.replace(0, np.nan)).where(z["momentum"].notna())

    comp_rank = rank_by_market(combine(), markets)
    statisch = ("quality", "value")
    comp_rank_band = rank_by_market(combine(statisch), markets) if any(k in z for k in statisch) else comp_rank
    return Panel(comp_rank, rank_by_market(z["momentum"], markets), z, sector_table,
                 sector_of={tk: sectors.get(tk, "") for tk in tickers},
                 sector_index={f"{m}|{sct}": v for (m, sct), v in sidx.items()},
                 comp_rank_band=comp_rank_band)
