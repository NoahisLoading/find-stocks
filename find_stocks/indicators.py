"""Technische Kennzahlen auf Tagesdaten (Spalten: Open, High, Low, Close, Volume)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(period, min_periods=period).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["Close"].shift(1)
    ranges = pd.concat(
        [df["High"] - df["Low"], (df["High"] - prev_close).abs(), (df["Low"] - prev_close).abs()],
        axis=1,
    )
    return ranges.max(axis=1)


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Average True Range nach Wilder (exponentielle Glättung mit alpha = 1/period)."""
    tr = true_range(df)
    return tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    rs = gain / loss.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.fillna(100.0).where(loss.notna())


def macd(series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    """MACD nach Appel: EMA(12) − EMA(26), Signallinie = EMA(9) des MACD, Histogramm = Differenz."""
    line = series.ewm(span=fast, adjust=False, min_periods=fast).mean() - \
        series.ewm(span=slow, adjust=False, min_periods=slow).mean()
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return pd.DataFrame({"macd": line, "macd_signal": sig, "macd_hist": line - sig})


def momentum(series: pd.Series, lookback: int, skip: int = 0) -> pd.Series:
    """Rendite über `lookback` Tage, die letzten `skip` Tage ausgelassen (z. B. 12-1-Momentum)."""
    return series.shift(skip) / series.shift(lookback) - 1.0


def features(df: pd.DataFrame) -> pd.DataFrame:
    """Berechnet alle Kennzahlen, die Setups und Risikoklassen brauchen."""
    close = df["Close"]
    out = pd.DataFrame(index=df.index)
    out["close"] = close
    out["ma20"] = sma(close, 20)
    out["ma50"] = sma(close, 50)
    out["ma200"] = sma(close, 200)
    out["atr10"] = atr(df, 10)
    out["atr14"] = atr(df, 14)
    out["atr22"] = atr(df, 22)
    out["atr100"] = atr(df, 100)
    out["atr_pct"] = out["atr14"] / close * 100
    out["rsi14"] = rsi(close, 14)
    out["rsi3"] = rsi(close, 3)
    m = macd(close)
    out["macd"], out["macd_signal"], out["macd_hist"] = m["macd"], m["macd_signal"], m["macd_hist"]
    out["mom_12_1"] = momentum(close, 252, 21)
    out["mom_6_1"] = momentum(close, 126, 21)
    out["mom_3"] = momentum(close, 63)
    out["ret_1m"] = momentum(close, 21)
    out["high_252"] = df["High"].rolling(252, min_periods=200).max()
    out["low_252"] = df["Low"].rolling(252, min_periods=200).min()
    out["near_high"] = close / out["high_252"]
    out["near_low"] = close / out["low_252"]
    out["high_55"] = df["High"].rolling(55, min_periods=55).max().shift(1)
    out["low_55"] = df["Low"].rolling(55, min_periods=55).min().shift(1)
    out["high_252_prev"] = out["high_252"].shift(1)
    out["low_20"] = df["Low"].rolling(20, min_periods=20).min().shift(1)
    out["high_10"] = df["High"].rolling(10, min_periods=10).max()
    out["high_22"] = df["High"].rolling(22, min_periods=22).max()
    out["low_22"] = df["Low"].rolling(22, min_periods=22).min()
    out["low_10"] = df["Low"].rolling(10, min_periods=10).min()
    vol = df["Volume"].astype(float)
    out["vol_ratio"] = vol / vol.rolling(20, min_periods=20).mean().shift(1)
    out["turnover20"] = (close * vol).rolling(20, min_periods=20).mean()
    daily_ret = close.pct_change()
    out["vol_ann"] = daily_ret.rolling(126, min_periods=60).std() * np.sqrt(252)
    out["vol60"] = daily_ret.rolling(60, min_periods=40).std() * np.sqrt(252)
    gaps = (df["Open"] / close.shift(1) - 1).abs()
    out["gap_p95"] = gaps.rolling(252, min_periods=120).quantile(0.95) * 100
    return out
