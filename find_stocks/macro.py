"""Zinsen und Kreditmarkt als Marktlage-Filter (nicht als Einzelaktien-Signal).

Daten (yfinance, kostenlos): ^TNX = US-10-Jahres-Rendite, ^IRX = US-3-Monats-Rendite,
HYG/IEF = Hochzinsanleihen gegen Staatsanleihen (Ersatz für den Kreditspread), ^VIX = Angstindex.

Was belegt ist und wie es genutzt wird:
- Zinskurve (10J − 3M) invertiert: Rezessions-Vorlauf (6–18 Monate Verzögerung) -> Vorsicht,
  weniger offene Positionen, keine Aussage über einzelne Aktien.
- Zinsrichtung (10J über/unter MA200, Änderung über 63 Tage): steigende Zinsen belasten
  zinsempfindliche Sektoren (Immobilien, Versorger, teure Wachstumswerte), Finanzwerte eher nicht.
  Die Zinsempfindlichkeit wird je SEKTOR geschätzt (Beta der Sektor-Wochenrenditen auf
  Zinsänderungen), nicht je Aktie, weil das auf Einzelaktien zu instabil ist.
- Kreditstress (HYG/IEF unter MA200 und −3 % in 63 Tagen): gutes Stresssignal -> neue Longs
  bremsen (Backtest-Schalter --makro prüft, ob das wirklich hilft).
- Zinsen als Kosten: Knock-out-Finanzierung hängt am Referenzzins, Cash-Zinsen sind die
  Mindestrendite, die ein Trade nach Kosten schlagen sollte.

Nur US-Zinsdaten sind kostenlos verlässlich verfügbar; für den Euro-Raum steht der
EZB-Einlagensatz in settings.yaml (macro.ecb_rate_pa) und muss bei Zinsentscheiden gepflegt werden.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import config

TICKERS = {"us10y": "^TNX", "us3m": "^IRX", "hy": "HYG", "ig": "IEF", "vix": "^VIX"}


def all_tickers() -> list[str]:
    """Hilfsreihen, die jeder Kurs-Update mitlädt: Zinsen/Kredit/VIX, der Vergleichs-ETF samt Ersatzreihen
    die US-Sektor-ETFs für die Sektor-Rotation und die Faktor-ETFs für die Faktor-Rotation."""
    from . import etf_rotation, faktorrotation, hebeltrend, vergleich
    # ^GSPC: Makro-Ampel wie in Runde 11 getestet (S&P 500 Kursindex statt SPY)
    return list(dict.fromkeys(list(TICKERS.values()) + ["^GSPC"] + vergleich.tickers() + etf_rotation.tickers()
                              + faktorrotation.tickers() + hebeltrend.tickers()))


@dataclass
class MacroState:
    available: bool
    us10y: float | None = None          # in %
    us3m: float | None = None
    change_63d: float | None = None     # Prozentpunkte
    rates_rising: bool = False
    curve: float | None = None          # 10J − 3M in Prozentpunkten
    curve_inverted: bool = False
    credit_stress: bool = False
    credit_change_63d: float | None = None
    vix: float | None = None
    vix_high: bool = False
    sector_rate_beta: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def caution(self) -> bool:
        return self.credit_stress or self.curve_inverted or self.vix_high

    def text(self) -> str:
        if not self.available:
            return "Zinsdaten fehlen (find-stocks daten update lädt ^TNX, ^IRX, HYG, IEF)"
        parts = []
        if self.us10y is not None:
            parts.append(f"US 10J {self.us10y:.2f} % ({'steigend' if self.rates_rising else 'fallend/seitwärts'}, "
                         f"{self.change_63d:+.2f} PP in 3 Mon.)")
        if self.curve is not None:
            parts.append(f"Zinskurve 10J−3M {self.curve:+.2f} PP{' INVERTIERT' if self.curve_inverted else ''}")
        parts.append("Kreditstress" if self.credit_stress else "Kreditmarkt ruhig")
        if self.vix is not None:
            parts.append(f"VIX {self.vix:.0f}{' (hoch)' if self.vix_high else ''}")
        return ", ".join(parts)


def _close(conn: sqlite3.Connection, ticker: str) -> pd.Series:
    from . import data

    # Zinsreihen nicht mit dem Aktien-Sprungfilter bereinigen (Renditen nahe 0 springen prozentual stark)
    df = data.load_prices(conn, ticker, clean=not ticker.startswith("^"))
    return df["Close"] if not df.empty else pd.Series(dtype=float)


def state_from_series(tnx: pd.Series, irx: pd.Series, hy: pd.Series, ig: pd.Series,
                      vix: pd.Series | None = None, on: pd.Timestamp | None = None) -> MacroState:
    vix = vix if vix is not None else pd.Series(dtype=float)
    if on is not None:
        tnx, irx, hy, ig, vix = (s[s.index <= on] for s in (tnx, irx, hy, ig, vix))
    if len(tnx) < 210:
        return MacroState(False)
    st = MacroState(True)
    st.us10y = float(tnx.iloc[-1])
    st.change_63d = float(tnx.iloc[-1] - tnx.iloc[-64]) if len(tnx) > 64 else 0.0
    ma = tnx.rolling(200).mean().iloc[-1]
    st.rates_rising = bool(st.us10y > ma and st.change_63d > 0.25)
    if len(irx):
        st.us3m = float(irx.iloc[-1])
        st.curve = st.us10y - st.us3m
        st.curve_inverted = st.curve < 0
    if len(hy) > 210 and len(ig) > 210:
        ratio = (hy / ig).dropna()
        if len(ratio) > 210:
            chg = float(ratio.iloc[-1] / ratio.iloc[-64] - 1)
            st.credit_change_63d = chg
            st.credit_stress = bool(ratio.iloc[-1] < ratio.rolling(200).mean().iloc[-1] and chg < -0.03)
    if len(vix):
        st.vix = float(vix.iloc[-1])
        st.vix_high = st.vix > float(config.settings().get("macro", {}).get("vix_high", 25))
    if st.vix_high:
        st.notes.append(f"VIX {st.vix:.0f}: erhöhte Angst, Korrelationen steigen")
    if st.curve_inverted:
        st.notes.append("Zinskurve invertiert: Rezessions-Vorlauf, weniger offene Positionen")
    if st.credit_stress:
        st.notes.append("Kreditspreads weiten sich: Stresssignal, neue Longs nur mit Vorsicht")
    if st.rates_rising:
        st.notes.append("Zinsen steigen: zinsempfindliche Sektoren werden enger begrenzt")
    return st


def state(conn: sqlite3.Connection) -> MacroState:
    return state_from_series(*(_close(conn, TICKERS[k]) for k in ("us10y", "us3m", "hy", "ig", "vix")))


def credit_stress_series(hy: pd.Series, ig: pd.Series) -> pd.Series:
    ratio = (hy / ig).dropna()
    return (ratio < ratio.rolling(200).mean()) & (ratio / ratio.shift(63) - 1 < -0.03)


def sector_rate_betas(sector_index: dict[str, pd.Series], tnx: pd.Series, weeks: int = 104) -> dict[str, float]:
    """Beta der wöchentlichen Sektor-Renditen auf wöchentliche Änderungen der 10J-Rendite (in % je 1 PP).

    Negativ = Sektor fällt, wenn Zinsen steigen (typisch Immobilien, Versorger, Wachstum).
    """
    if tnx is None or len(tnx) < 60:
        return {}
    dy = tnx.resample("W-FRI").last().diff()
    out = {}
    for key, idx in sector_index.items():
        r = idx.resample("W-FRI").last().pct_change()
        df = pd.concat([r.rename("r"), dy.rename("dy")], axis=1).dropna().iloc[-weeks:]
        if len(df) < 40 or df["dy"].var() <= 0:
            continue
        beta = float(np.cov(df["r"], df["dy"])[0, 1] / df["dy"].var()) * 100
        out[key] = round(beta, 2)
    return out


def ref_rate_pa(conn: sqlite3.Connection | None, currency: str) -> float:
    """Referenzzins für Knock-out-Finanzierung und Cash-Hürde in % p. a."""
    m = config.settings().get("macro", {})
    if currency == "USD" and conn is not None:
        irx = _close(conn, TICKERS["us3m"])
        if len(irx):
            return float(irx.iloc[-1])
        return float(m.get("usd_rate_pa", 4.0))
    from . import macro_eu

    ecb = macro_eu.ecb_rate(conn)
    return ecb if ecb is not None else float(m.get("ecb_rate_pa", 2.0))


def cash_hurdle_pct(days: int) -> float:
    """Was das Geld in der Zeit auf dem Verrechnungskonto an Zinsen brächte (in % für die Haltedauer)."""
    rate = float(config.settings().get("macro", {}).get("cash_interest_pa", 2.0))
    return rate * days / 252
