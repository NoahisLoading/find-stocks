"""Kursdaten laden (yfinance) und lokal in SQLite zwischenspeichern.

yfinance ist inoffiziell und wurde zeitweise von Yahoo blockiert. Deshalb: lokaler Cache,
nur fehlende Tage nachladen, kleine Pakete, Wiederholungen mit Wartezeit.
"""
from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import sql

import numpy as np
import pandas as pd

FX_TICKER = "EURUSD=X"

# yfinance hält beim Download einen prozessweiten Zwischenspeicher. Laufen zwei Downloads gleichzeitig
# (Tageslauf, Stop-Wächter, Frühkurse im Web-Server), können Kursreihen beim falschen Kürzel landen.
# Darum geht jeder yf.download über diese eine Sperre (übernommen aus stock-screener/data_integrity.py).
YAHOO_LOCK = threading.RLock()


def load_prices(conn: sqlite3.Connection, ticker: str, start: str | None = None, clean: bool = True) -> pd.DataFrame:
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
    return clean_prices(df) if clean else df


def last_close(conn: sqlite3.Connection, ticker: str) -> float | None:
    """Letzter bekannter Schlusskurs, auch wenn er alt ist. Für Depotwerte: Der Einstand an seiner Stelle ließe einen
    Verlust still verschwinden. Dass ein Kurs alt ist, meldet die Positionsprüfung (quality_issue)."""
    rows = conn.execute("SELECT close FROM prices WHERE ticker=? AND close > 0 ORDER BY date DESC LIMIT 5", (ticker,))
    return next((float(r[0]) for r in rows if np.isfinite(r[0])), None)


_LAST_DATE: dict = {}


def last_price_date(conn: sqlite3.Connection) -> str | None:
    """Jüngster Kurstag ohne Makro-Reihen (FRED, EZB). Die Abfrage liest die ganze Kurstabelle (über 4 Mio. Zeilen,
    eine halbe Sekunde im Container), deshalb zwischengespeichert, bis neue Kurse kommen (prices_version)."""
    key = _prices_stamp(conn)
    if key not in _LAST_DATE:
        _LAST_DATE.clear()
        _LAST_DATE[key] = conn.execute("SELECT MAX(date) FROM prices WHERE ticker NOT LIKE 'FRED:%' "
                                       "AND ticker NOT LIKE 'EZB:%'").fetchone()[0]
    return _LAST_DATE[key]


def clean_prices(df: pd.DataFrame, spike: float = 0.35) -> pd.DataFrame:
    """Offensichtliche Datenfehler von Yahoo entschärfen (Quarantäne-Regeln).

    - doppelte Tage, Kurse <= 0 und Zeilen ohne Schlusskurs entfernen
    - High/Low an Open/Close anpassen, falls vertauscht
    - Einzeltages-Ausreißer: Sprung > spike (35 %) und am Folgetag fast vollständig zurück
      (Rückweg > 80 % des Sprungs) -> der Tag wird durch den Vortag ersetzt. Echte Kurssprünge
      (Übernahme, Gewinnwarnung) bleiben stehen, weil sie nicht sofort zurücklaufen.
    """
    if df.empty:
        return df
    df = df[~df.index.duplicated(keep="last")]
    df = df[(df["Close"] > 0) & df["Close"].notna()].copy()
    if len(df) < 3:
        return df
    for col in ("Open", "High", "Low"):
        df[col] = df[col].where(df[col] > 0, df["Close"])
    df["High"] = df[["High", "Open", "Close"]].max(axis=1)
    df["Low"] = df[["Low", "Open", "Close"]].min(axis=1)
    c = df["Close"].to_numpy(copy=True)
    bad = []
    for i in range(1, len(c) - 1):
        up = c[i] / c[i - 1] - 1
        back = c[i + 1] / c[i] - 1
        if abs(up) > spike and abs(back) > abs(up) / (1 + up) * 0.8 and (up > 0) != (back > 0):
            bad.append(i)
    if bad:
        idx = df.index
        for i in bad:
            prev = df.iloc[i - 1]
            df.loc[idx[i], ["Open", "High", "Low", "Close"]] = [prev["Close"]] * 4
    return df


def market_holidays(year: int) -> set[date]:
    """Feste Handelsfreie Tage an Xetra/Frankfurt (Deutsche Börse): Neujahr, Karfreitag, Ostermontag, 1. Mai,
    Heiligabend, 1. und 2. Weihnachtstag, Silvester. Pfingstmontag und 3. Oktober sind Handelstage."""
    from dateutil.easter import easter
    e = easter(year)
    return {date(year, 1, 1), e - timedelta(days=2), e + timedelta(days=1), date(year, 5, 1),
            date(year, 12, 24), date(year, 12, 25), date(year, 12, 26), date(year, 12, 31)}


def quote_is_stale(last: date, today: date, max_lag: int = 2) -> bool:
    """Grobe Prüfung nach Wochentagen für Reihen ohne aktuellen Börsenkalender. Weihnachten, Neujahr, Ostern und 1. Mai
    zählen nicht mit, sonst gälte ein Xetra-Kurs vom 23. 12. am 28. 12. als veraltet."""
    ruhe = [d for y in range(last.year, today.year + 1) for d in market_holidays(y)]
    return bool(np.busday_count(last, today, holidays=ruhe) > max_lag)


def quality_issue(df: pd.DataFrame, bench_index: pd.Index | None, max_lag: int = 2, window: int = 60,
                  max_missing: int = 3, frozen_days: int = 5) -> str | None:
    """Prüft eine Kursreihe gegen den Handelskalender ihres Index. None = in Ordnung, sonst der Grund.

    Fail closed: Signale, Stops und Positionsgrößen aus veralteten oder lückenhaften Kursen wären falsch,
    deshalb meldet der Scan solche Werte nicht als Kandidat.
    - veraltet: der Index hat mehr als `max_lag` Handelstage nach dem letzten Kurs der Aktie
      (Download hängt, Aktie ausgesetzt oder delistet)
    - Lücken: in den letzten `window` Index-Handelstagen fehlen mehr als `max_missing` Tage
      (ATR, Hochs/Tiefs und Gleitende Durchschnitte wären verzerrt)
    - eingefroren: `frozen_days` Tage gleicher Schlusskurs ohne Umsatz (Handel ausgesetzt)
    """
    if df is None or df.empty:
        return "keine Kurse"
    last = df.index[-1]
    if bench_index is not None and len(bench_index):
        bench_index = pd.DatetimeIndex(bench_index).sort_values()
        lag = int((bench_index > last).sum())
        if lag > max_lag:
            return f"Kurse veraltet: letzter Kurs {last:%d.%m.%Y}, Index {lag} Handelstage weiter"
        recent = bench_index[bench_index <= last][-window:]
        recent = recent[recent >= df.index[0]]
        missing = int((~recent.isin(df.index)).sum())
        if missing > max_missing:
            return f"Kurslücken: {missing} von {len(recent)} Handelstagen fehlen"
    tail = df.iloc[-frozen_days:]
    if len(tail) == frozen_days and tail["Close"].nunique() == 1 and float(tail["Volume"].sum()) == 0:
        return f"Kurs seit {tail.index[0]:%d.%m.%Y} eingefroren, kein Umsatz (Handel ausgesetzt?)"
    return None


# ---------------------------------------------------------------- Handelszeiten der Heimatbörse

# Yahoo-Endung -> (Zeitzone, Handelsbeginn, Handelsende) in Ortszeit der Börse. Grob, ohne Feiertage und
# Halbtage: dient nur dazu, die laufende Tageskerze nicht als Schlusskurs zu speichern.
_NY = ("America/New_York", dtime(9, 30), dtime(16, 0))
_XETRA = ("Europe/Berlin", dtime(9, 0), dtime(17, 30))
_EURONEXT = ("Europe/Paris", dtime(9, 0), dtime(17, 30))
EXCHANGE_HOURS: dict[str, tuple[str, dtime, dtime]] = {
    ".DE": _XETRA,
    # deutsche Regionalbörsen (Frankfurt, München, Stuttgart, …) handeln bis 22 Uhr
    ".F": ("Europe/Berlin", dtime(8, 0), dtime(22, 0)), ".MU": ("Europe/Berlin", dtime(8, 0), dtime(22, 0)),
    ".SG": ("Europe/Berlin", dtime(8, 0), dtime(22, 0)), ".DU": ("Europe/Berlin", dtime(8, 0), dtime(22, 0)),
    ".HM": ("Europe/Berlin", dtime(8, 0), dtime(22, 0)), ".BE": ("Europe/Berlin", dtime(8, 0), dtime(22, 0)),
    ".HA": ("Europe/Berlin", dtime(8, 0), dtime(22, 0)),
    ".PA": _EURONEXT, ".AS": _EURONEXT, ".BR": _EURONEXT, ".LS": ("Europe/Lisbon", dtime(8, 0), dtime(16, 30)),
    ".MI": ("Europe/Rome", dtime(9, 0), dtime(17, 30)), ".MC": ("Europe/Madrid", dtime(9, 0), dtime(17, 30)),
    ".VI": ("Europe/Vienna", dtime(9, 0), dtime(17, 30)), ".HE": ("Europe/Helsinki", dtime(10, 0), dtime(18, 30)),
    ".IR": ("Europe/Dublin", dtime(8, 0), dtime(16, 30)),
    ".L": ("Europe/London", dtime(8, 0), dtime(16, 30)), ".SW": ("Europe/Zurich", dtime(9, 0), dtime(17, 30)),
    ".ST": ("Europe/Stockholm", dtime(9, 0), dtime(17, 30)), ".CO": ("Europe/Copenhagen", dtime(9, 0), dtime(17, 0)),
    ".OL": ("Europe/Oslo", dtime(9, 0), dtime(16, 20)),
    ".TO": ("America/Toronto", dtime(9, 30), dtime(16, 0)), ".V": ("America/Toronto", dtime(9, 30), dtime(16, 0)),
    ".NYB": ("America/New_York", dtime(0, 0), dtime(17, 0)),
    ".T": ("Asia/Tokyo", dtime(9, 0), dtime(15, 30)), ".AX": ("Australia/Sydney", dtime(10, 0), dtime(16, 10)),
    ".HK": ("Asia/Hong_Kong", dtime(9, 30), dtime(16, 10)), ".SI": ("Asia/Singapore", dtime(9, 0), dtime(17, 16)),
    ".NS": ("Asia/Kolkata", dtime(9, 15), dtime(15, 30)), ".BO": ("Asia/Kolkata", dtime(9, 15), dtime(15, 30)),
    ".KS": ("Asia/Seoul", dtime(9, 0), dtime(15, 30)), ".KQ": ("Asia/Seoul", dtime(9, 0), dtime(15, 30)),
    ".TW": ("Asia/Taipei", dtime(9, 0), dtime(13, 30)), ".TWO": ("Asia/Taipei", dtime(9, 0), dtime(13, 30)),
    ".SS": ("Asia/Shanghai", dtime(9, 30), dtime(15, 0)), ".SZ": ("Asia/Shanghai", dtime(9, 30), dtime(15, 0)),
}
# Indizes nach ihrer Heimatbörse; unbekannte ^-Kürzel (VIX, Zinsen, US-Indizes) laufen über New York.
INDEX_HOURS: dict[str, tuple[str, dtime, dtime]] = {
    "^GDAXI": _XETRA, "^STOXX": _XETRA, "^STOXX50E": _XETRA, "^FTSE": EXCHANGE_HOURS[".L"],
    "^N225": EXCHANGE_HOURS[".T"], "^AXJO": EXCHANGE_HOURS[".AX"], "^GSPTSE": EXCHANGE_HOURS[".TO"],
    "^HSI": EXCHANGE_HOURS[".HK"], "^HSCE": EXCHANGE_HOURS[".HK"], "^NSEI": EXCHANGE_HOURS[".NS"],
    "^KS11": EXCHANGE_HOURS[".KS"], "^TWII": EXCHANGE_HOURS[".TW"], "^VIX": ("America/New_York", dtime(9, 30), dtime(16, 15)),
}
# Devisen (=X) handeln rund um die Uhr; Yahoo schließt die Tageskerze um Mitternacht London.
FX_HOURS = ("Europe/London", dtime(0, 0), dtime(23, 59))
# Terminkontrakte (=F, CME): Tagesende 17 Uhr New York
FUTURES_HOURS = ("America/New_York", dtime(0, 0), dtime(17, 0))
# Puffer nach Handelsende, bis Yahoo den Schlusskurs (Schlussauktion) liefert
CLOSE_BUFFER = timedelta(minutes=20)


def exchange_hours(ticker: str) -> tuple[str, dtime, dtime] | None:
    """(Zeitzone, Beginn, Ende) der Heimatbörse eines Yahoo-Kürzels; None für eigene Reihen (FRED:/EZB:)."""
    t = ticker.upper()
    if ":" in t:
        return None
    if t.endswith("=X"):
        return FX_HOURS
    if t.endswith("=F"):
        return FUTURES_HOURS
    if t.startswith("^"):
        return INDEX_HOURS.get(t, _NY)
    if "." in t:
        suffix = t[t.rindex("."):]
        return EXCHANGE_HOURS.get(suffix, _NY)
    return _NY


def session_closed(ticker: str, day: date, now: datetime | None = None) -> bool:
    """Ist der Handel des Kalendertags `day` (Ortsdatum der Börse) an der Heimatbörse beendet?"""
    hours = exchange_hours(ticker)
    if hours is None:
        return True
    tz = ZoneInfo(hours[0])
    now = (now or datetime.now(timezone.utc)).astimezone(tz)
    ende = datetime.combine(day, hours[2], tzinfo=tz) + CLOSE_BUFFER
    return now >= ende


def drop_running_candle(ticker: str, df: pd.DataFrame, now: datetime | None = None) -> pd.DataFrame:
    """Tageskerzen weglassen, deren Handelstag an der Heimatbörse noch läuft (yfinance liefert während der
    Handelszeit die laufende Kerze; gespeichert würde sie später als Schlusskurs gelesen). Der Live-Kurs der
    App kommt nicht aus dieser Tabelle (push.intraday)."""
    if df is None or df.empty or exchange_hours(ticker) is None:
        return df
    hours = exchange_hours(ticker)
    heute = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(hours[0])).date()
    days = pd.to_datetime(df.index).date
    keep = [d < heute or (d == heute and session_closed(ticker, d, now)) for d in days]
    return df[keep]


def _price_rows(ticker: str, df: pd.DataFrame) -> list[tuple]:
    df = df.dropna(subset=["Close"])
    if ":" not in ticker and not ticker.startswith("^"):
        # Wertpapiere haben keine Kurse <= 0. Yahoo liefert bei manchen Euro-Werten in der frühen Historie
        # negative "bereinigte" Kurse (z. B. ABI.BR bis 11/2008), die Renditen und Faktoren zerstören.
        # Zinsreihen (FRED:/EZB:) und Indizes (^…) dürfen negativ bzw. bleiben unangetastet.
        df = df[(df[["Open", "High", "Low", "Close"]] > 0).all(axis=1)]
    values = df[["Open", "High", "Low", "Close", "Volume"]].astype(float)
    values["Volume"] = values["Volume"].fillna(0.0)
    return [(ticker, day, *row) for day, row in zip(df.index.strftime("%Y-%m-%d"),
                                                   values.itertuples(index=False, name=None))]


_PRICE_VALUES = ("open", "high", "low", "close", "volume")
_PRICE_UPSERT = ("INSERT INTO prices (ticker, date, open, high, low, close, volume) VALUES (?,?,?,?,?,?,?) "
                 "ON CONFLICT (ticker, date) DO UPDATE SET " + ", ".join(f"{c}=excluded.{c}" for c in _PRICE_VALUES))
# Identische Zeilen nicht anfassen: sie sollen den Stand (und damit den Scan-Cache) nicht ändern.
_PRICE_UPSERT_CHANGED = _PRICE_UPSERT + " WHERE " + " OR ".join(
    f"prices.{c} IS DISTINCT FROM excluded.{c}" for c in _PRICE_VALUES)


def _write_prices(conn: sqlite3.Connection, rows: list[tuple], *, changed_only: bool = False) -> None:
    """Kurse schreiben (SQLite und Postgres). Geänderte Werte zählen den Stand in data_versions hoch."""
    if not rows:
        return
    cur = conn.executemany(_PRICE_UPSERT_CHANGED if changed_only else _PRICE_UPSERT, rows)
    if not changed_only or cur.rowcount:
        sql.bump_versions(conn, ["prices:" + t for t in dict.fromkeys(r[0] for r in rows)])


def delete_prices(conn: sqlite3.Connection, ticker: str) -> None:
    """Alle Kurse eines Werts löschen (vor dem Neuladen der ganzen Reihe) und den Stand hochzählen."""
    conn.execute("DELETE FROM prices WHERE ticker=?", (ticker,))
    sql.bump_versions(conn, ["prices:" + ticker])


def prices_version(conn: sqlite3.Connection) -> int:
    """Stand der Kurstabelle: steigt mit jedem neuen, geänderten oder gelöschten Kurs."""
    return sql.version(conn, "prices:")


def store_prices(conn: sqlite3.Connection, ticker: str, df: pd.DataFrame) -> int:
    rows = _price_rows(ticker, df)
    with conn:
        _write_prices(conn, rows)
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


def ohlcv_fingerprint(df: pd.DataFrame | None, periods: int = 30) -> str | None:
    """Prüfsumme der letzten `periods` Kerzen (Datum, Hoch, Tief, Schluss, Umsatz).

    None, wenn sich nichts sicher vergleichen lässt: leere Reihe oder kein Umsatz (Devisen, Indizes, ausgesetzte
    Werte liefern Umsatz 0 und können sich zufällig gleichen)."""
    cols = ["High", "Low", "Close", "Volume"]
    if df is None or df.empty or any(c not in df.columns for c in cols):
        return None
    frame = df[cols].dropna().tail(periods)
    if frame.empty or not (frame["Volume"] > 0).any():
        return None
    payload = frame.astype(float).round(8).to_csv(date_format="%Y-%m-%d").encode()
    return hashlib.sha256(payload).hexdigest()


def drop_cross_wired(frames: dict[str, pd.DataFrame], log=print) -> dict[str, pd.DataFrame]:
    """Verschiedene Kürzel mit genau gleichen Kerzen samt Umsatz sind ein vertauschter Download, kein Zufall.
    Welche Reihe stimmt, lässt sich nicht sagen: alle betroffenen Kürzel dieses Pakets verwerfen, der nächste
    Lauf lädt sie neu."""
    groups: dict[str, list[str]] = {}
    for tk, df in frames.items():
        fp = ohlcv_fingerprint(df)
        if fp:
            groups.setdefault(fp, []).append(tk)
    bad = {tk for tks in groups.values() if len(tks) > 1 for tk in tks}
    if not bad:
        return frames
    log(f"[yellow]Gleiche Kursreihe für verschiedene Kürzel ({', '.join(sorted(bad))}), "
        "nicht gespeichert, nächster Lauf lädt neu[/yellow]")
    return {tk: df for tk, df in frames.items() if tk not in bad}


def download(tickers: list[str], start: str, retries: int = 3, log=print) -> dict[str, pd.DataFrame]:
    import yfinance as yf

    for attempt in range(retries):
        try:
            with YAHOO_LOCK:
                raw = yf.download(
                    tickers, start=start, auto_adjust=True, progress=False,
                    group_by="ticker", threads=True,
                )
            # Laufende Tageskerze nicht als Schlusskurs übernehmen (Heimatbörse noch offen)
            frames = {tk: drop_running_candle(tk, df) for tk, df in _split(raw, tickers).items()}
            return drop_cross_wired(frames, log=log)
        except Exception as exc:  # noqa: BLE001
            if attempt + 1 == retries:
                log(f"[yellow]Download fehlgeschlagen ({exc})[/yellow]")
                break
            wait = 5 * (attempt + 1)
            log(f"[yellow]Download-Fehler ({exc}), neuer Versuch in {wait}s[/yellow]")
            time.sleep(wait)
    return {}


def update(conn: sqlite3.Connection, tickers: list[str], years: int = 6, batch: int = 40,
           log=print, progress=None, *, changed_only: bool = False) -> dict[str, int]:
    """Lädt fehlende Kurse nach. Erstbefüllung: `years` Jahre Historie."""
    from . import markets
    genau = set(markets.etf_tickers())   # Vergleichsreihen: jede Ausschüttung zählt, auch 0,3 % im Quartal
    default_start = (date.today() - timedelta(days=365 * years)).isoformat()
    groups: dict[str, list[str]] = {}
    for tk in dict.fromkeys(tickers):
        last = last_date(conn, tk)
        start = (date.fromisoformat(last) - timedelta(days=5)).isoformat() if last else default_start
        groups.setdefault(start, []).append(tk)
    stored: dict[str, int] = {}
    reload: list[str] = []
    chunks = [(start, tks[i:i + batch]) for start, tks in groups.items() for i in range(0, len(tks), batch)]
    for i, (start, chunk) in enumerate(chunks):
        if i:
            time.sleep(1.0)
        downloaded = download(chunk, start, log=log)
        with conn:
            for tk, df in downloaded.items():
                if _adjustment_changed(conn, tk, df, tol=ETF_TOLERANZ if tk in genau else 0.02):
                    reload.append(tk)   # Split/Dividende: alte bereinigte Kurse passen nicht mehr
                    continue
                rows = _price_rows(tk, df)
                if rows:
                    _write_prices(conn, rows, changed_only=changed_only)
                    stored[tk] = len(rows)
        if progress:
            progress(len(chunk))
    if reload:
        log(f"{len(reload)} Werte mit Split/Dividenden-Anpassung komplett neu geladen: {', '.join(reload[:10])}")
        histories: dict[str, list[str]] = {}
        for tk in reload:
            first = conn.execute("SELECT MIN(date) FROM prices WHERE ticker=?", (tk,)).fetchone()[0]
            histories.setdefault(first or default_start, []).append(tk)
        for start, tks in histories.items():
            for i in range(0, len(tks), batch):
                time.sleep(1.0)
                downloaded = download(tks[i:i + batch], start, log=log)
                with conn:
                    for tk, full in downloaded.items():
                        rows = _price_rows(tk, full)
                        new_days = {row[1] for row in rows}
                        old_days = {day for (day,) in conn.execute("SELECT date FROM prices WHERE ticker=?", (tk,))}
                        if not rows or not old_days.issubset(new_days):
                            log(f"[yellow]{tk}: vollständige Kurshistorie fehlt, bisherige Kurse bleiben erhalten[/yellow]")
                            continue
                        delete_prices(conn, tk)
                        _write_prices(conn, rows)
                        stored[tk] = len(rows)
    return stored


# Vergleichsreihen mit Dividenden: so genau müssen gespeicherte und neu geladene Kurse passen, sonst ganz neu laden
ETF_TOLERANZ = 0.0005


def _adjustment_changed(conn: sqlite3.Connection, ticker: str, new: pd.DataFrame, tol: float = 0.02) -> bool:
    """Weicht der neu geladene Kurs an schon gespeicherten Tagen um mehr als 2 % ab, hat Yahoo die
    Historie rückwirkend bereinigt (Split, Sonderdividende). Dann muss die ganze Reihe neu geladen werden,
    sonst entsteht ein falscher Kurssprung (z. B. −50 % bei einem 2:1-Split)."""
    if new is None or new.empty:
        return False
    closing = dict(zip(new.index.strftime("%Y-%m-%d"), new["Close"]))
    old = conn.execute("SELECT date, close FROM prices WHERE ticker=? AND date BETWEEN ? AND ?",
                       (ticker, min(closing), max(closing)))
    for day, prior in old:
        current = closing.get(day)
        if pd.isna(prior) or pd.isna(current):
            continue
        changed = abs(current / prior - 1) > tol if prior else current != 0
        if changed:
            return True
    return False


def backfill(conn: sqlite3.Connection, tickers: list[str], years: int = 20, log=print, progress=None) -> int:
    """Längere Historie nachladen (für Backtests über mehrere Marktzyklen: 2008, 2011, 2018, 2020, 2022)."""
    target = date.today() - timedelta(days=int(365.25 * years))
    n = 0
    for tk in tickers:
        first = conn.execute("SELECT MIN(date) AS d FROM prices WHERE ticker=?", (tk,)).fetchone()["d"]
        if first and pd.Timestamp(first).date() <= target + timedelta(days=30):
            if progress:
                progress(1)
            continue
        full = download([tk], target.isoformat(), log=log).get(tk)
        if full is not None and len(full) and (not first or full.index.min().date() < pd.Timestamp(first).date()):
            delete_prices(conn, tk)
            store_prices(conn, tk, full)
            n += 1
        if progress:
            progress(1)
        time.sleep(0.5)
    return n


def backfill_many(conn: sqlite3.Connection, tickers: list[str], years: int = 6, batch: int = 40, log=print) -> int:
    """Wie backfill, aber 40 Werte je Abruf (für viele Werte auf einmal, z. B. wenn ein Markt neu in den
    Signal-Scan kommt und bisher nur zwei Jahre Kurse für den Screener hatte)."""
    target = date.today() - timedelta(days=int(365.25 * years))
    todo = []
    for tk in tickers:
        first = conn.execute("SELECT MIN(date) AS d FROM prices WHERE ticker=?", (tk,)).fetchone()["d"]
        if not first or pd.Timestamp(first).date() > target + timedelta(days=30):
            todo.append(tk)
    n = 0
    for i in range(0, len(todo), batch):
        for tk, full in download(todo[i:i + batch], target.isoformat(), log=log).items():
            if full is None or not len(full):
                continue
            first = conn.execute("SELECT MIN(date) AS d FROM prices WHERE ticker=?", (tk,)).fetchone()["d"]
            if not first or full.index.min().date() < pd.Timestamp(first).date():
                delete_prices(conn, tk)
                store_prices(conn, tk, full)
                n += 1
        conn.commit()
        time.sleep(1.0)
    return n


_FX: dict = {}


def _prices_stamp(conn: sqlite3.Connection) -> tuple:
    """Ändert sich bei jedem neu geschriebenen Kurs."""
    return conn.execute("PRAGMA database_list").fetchone()[2], prices_version(conn)


def fx_series(conn: sqlite3.Connection, currency: str = "USD") -> pd.Series:
    """Devisenkurs: Einheiten von `currency` je Euro (Standard EUR/USD, Dollar je Euro). Leer, wenn nicht geladen.
    GBp (Pence, so notiert Yahoo London) = Pfund je Euro × 100. Zwischengespeichert bis zum nächsten Kursupdate:
    ein Scan fragt den Kurs mehrere hundert Mal ab (vorher rund 7 Sekunden je Scan)."""
    from . import markets
    base = "GBP" if currency == "GBp" else currency
    key = (_prices_stamp(conn), currency)
    hit = _FX.get(key)
    if hit is not None:
        return hit
    ticker = markets.FX_TICKERS.get(base)
    df = load_prices(conn, ticker) if ticker else pd.DataFrame()
    if df.empty:
        out = pd.Series(dtype=float)
    else:
        # Schutz gegen kaputte Zeilen (falsch zugeordnete Downloads, Ausreißer): EUR/USD lag seit 1999 zwischen 0,82 und 1,60
        lo, hi = markets.FX_RANGE.get(base, (0.0, float("inf")))
        c = df["Close"]
        out = c[(c > lo) & (c < hi)]
        if currency == "GBp":
            out = out * 100.0
    if len(_FX) > 40 or any(k[0] != key[0] for k in _FX):
        _FX.clear()
    _FX[key] = out
    return out


def fx_rate(conn: sqlite3.Connection, currency: str, on: pd.Timestamp | None = None) -> float:
    """Faktor, mit dem ein Kurs in `currency` multipliziert wird, um EUR zu erhalten."""
    if currency in ("EUR", "", None):
        return 1.0
    fx = fx_series(conn, currency)
    if fx.empty:
        from . import markets
        tk = markets.FX_TICKERS.get("GBP" if currency == "GBp" else currency, f"EUR{currency}=X")
        raise RuntimeError(f"Devisenkurs {tk} fehlt in der Datenbank. Bitte 'find-stocks daten update' ausführen.")
    if on is not None:
        cut = fx[fx.index <= on]
        # Kein Kurs am Tag oder davor: den ältesten vorhandenen nehmen (liegt am nächsten am Tag),
        # nicht den neuesten. Sonst rechnet eine alte Buchung mit dem Kurs von heute.
        return 1.0 / float(cut.iloc[-1] if not cut.empty else fx.iloc[0])
    return 1.0 / float(fx.iloc[-1])


def fx_book(conn: sqlite3.Connection, currencies=None) -> dict[str, pd.Series]:
    """Alle geladenen Devisenkurse je Währung (für die Depot-Simulation mit Aktien in mehreren Währungen)."""
    from . import markets
    cur = list(currencies or list(markets.FX_TICKERS) + ["GBp"])
    out = {c: fx_series(conn, c) for c in cur if c != "EUR"}
    return {c: s for c, s in out.items() if not s.empty}
