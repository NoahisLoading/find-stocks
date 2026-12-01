"""Kursdaten laden (yfinance) und lokal in SQLite zwischenspeichern.

yfinance ist inoffiziell und wurde zeitweise von Yahoo blockiert. Deshalb: lokaler Cache,
nur fehlende Tage nachladen, kleine Pakete, Wiederholungen mit Wartezeit.
"""
from __future__ import annotations

import sqlite3
import time
from datetime import date, timedelta

import pandas as pd

FX_TICKER = "EURUSD=X"


def load_prices(conn: sqlite3.Connection, ticker: str, start: str | None = None) -> pd.DataFrame:
    q = "SELECT date, open, high, low, close, volume FROM prices WHERE ticker=?"
    args: list = [ticker]
    if start:
        q += " AND date>=?"
        args.append(start)
    df = pd.read_sql_query(q + " ORDER BY date", conn, params=args, parse_dates=["date"])
    if df.empty:
        return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])
    df = df.set_index("date")
    df.columns = ["Open", "High", "Low", "Close", "Volume"]
    return df


def store_prices(conn: sqlite3.Connection, ticker: str, df: pd.DataFrame) -> int:
    df = df.dropna(subset=["Close"])
    rows = [
        (ticker, idx.strftime("%Y-%m-%d"), float(r.Open), float(r.High), float(r.Low),
         float(r.Close), float(r.Volume) if pd.notna(r.Volume) else 0.0)
        for idx, r in df.iterrows()
    ]
    conn.executemany("INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?,?,?)", rows)
    conn.commit()
    return len(rows)


def last_date(conn: sqlite3.Connection, ticker: str) -> str | None:
    row = conn.execute("SELECT MAX(date) AS d FROM prices WHERE ticker=?", (ticker,)).fetchone()
    return row["d"] if row else None


def _split(raw: pd.DataFrame, tickers: list[str]) -> dict[str, pd.DataFrame]:
    out = {}
    if raw is None or raw.empty:
        return out
    if isinstance(raw.columns, pd.MultiIndex):
        lvl0 = set(raw.columns.get_level_values(0))
        for tk in tickers:
            if tk in lvl0:
                sub = raw[tk]
            elif tk in set(raw.columns.get_level_values(1)):
                sub = raw.xs(tk, axis=1, level=1)
            else:
                continue
            out[tk] = sub[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
    else:
        out[tickers[0]] = raw[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
    return out


def download(tickers: list[str], start: str, retries: int = 3, log=print) -> dict[str, pd.DataFrame]:
    import yfinance as yf

    for attempt in range(retries):
        try:
            raw = yf.download(
                tickers, start=start, auto_adjust=True, progress=False,
                group_by="ticker", threads=True,
            )
            return _split(raw, tickers)
        except Exception as exc:  # noqa: BLE001
            wait = 5 * (attempt + 1)
            log(f"[yellow]Download-Fehler ({exc}), neuer Versuch in {wait}s[/yellow]")
            time.sleep(wait)
    return {}


def update(conn: sqlite3.Connection, tickers: list[str], years: int = 6, batch: int = 40,
           log=print, progress=None) -> dict[str, int]:
    """Lädt fehlende Kurse nach. Erstbefüllung: `years` Jahre Historie."""
    default_start = (date.today() - timedelta(days=365 * years)).isoformat()
    groups: dict[str, list[str]] = {}
    for tk in tickers:
        last = last_date(conn, tk)
        start = (pd.Timestamp(last) - pd.Timedelta(days=5)).strftime("%Y-%m-%d") if last else default_start
        groups.setdefault(start, []).append(tk)
    stored: dict[str, int] = {}
    for start, tks in groups.items():
        for i in range(0, len(tks), batch):
            chunk = tks[i:i + batch]
            for tk, df in download(chunk, start, log=log).items():
                n = store_prices(conn, tk, df)
                if n:
                    stored[tk] = n
            if progress:
                progress(len(chunk))
            time.sleep(1.0)
    return stored


def fx_series(conn: sqlite3.Connection) -> pd.Series:
    """EUR/USD-Kurs (USD je EUR). Leer, wenn nicht geladen."""
    df = load_prices(conn, FX_TICKER)
    return df["Close"] if not df.empty else pd.Series(dtype=float)


def fx_rate(conn: sqlite3.Connection, currency: str, on: pd.Timestamp | None = None) -> float:
    """Faktor, mit dem ein Kurs in `currency` multipliziert wird, um EUR zu erhalten."""
    if currency == "EUR":
        return 1.0
    fx = fx_series(conn)
    if fx.empty:
        return 1.0 / 1.10  # grobe Annahme, wenn kein Kurs geladen
    if on is not None:
        fx = fx[fx.index <= on]
        if fx.empty:
            fx = fx_series(conn)
    return 1.0 / float(fx.iloc[-1])
