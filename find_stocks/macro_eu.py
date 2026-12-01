"""Zinsen, Kreditspreads und Inflation für Euroraum und USA aus kostenlosen amtlichen Quellen.

- FRED (Federal Reserve Bank of St. Louis), CSV ohne Schlüssel: EZB-Einlagensatz, Fed-Leitzins, Bund 10 Jahre
  (Monatswert), Hochzins-Spreads Euro und USA (ICE BofA OAS), Inflation Euroraum (HICP) und USA (CPI).
- EZB Data Portal: tägliche Rendite der Euro-Staatsanleihen mit AAA-Rating, 3 Monate und 10 Jahre (Zinskurve Euroraum).

Gespeichert wie Kurse in der Tabelle prices unter Kürzeln "FRED:<id>" bzw. "EZB:<name>" (Wert in "close").
"""
from __future__ import annotations

import io
import sqlite3
from dataclasses import dataclass, field

import pandas as pd

FRED = {
    "ECBDFR": "EZB-Einlagensatz",
    "DFF": "Fed Funds (US-Leitzins)",
    "IRLTLT01DEM156N": "Bundesanleihe 10 Jahre (Monat)",
    "BAMLHE00EHYIOAS": "Hochzins-Spread Euro",
    "BAMLH0A0HYM2": "Hochzins-Spread USA",
    "CP0000EZ19M086NEST": "Verbraucherpreise Euroraum (Index)",
    "CPIAUCSL": "Verbraucherpreise USA (Index)",
}
ECB = {
    "EU10Y": "YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y",
    "EU3M": "YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_3M",
}
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={id}&cosd={start}"
ECB_URL = "https://data-api.ecb.europa.eu/service/data/{key}?format=csvdata&startPeriod={start}"
UA = {"User-Agent": "find-stocks/0.1 (private screener)"}


def parse_fred_csv(text: str) -> pd.Series:
    df = pd.read_csv(io.StringIO(text))
    dcol = df.columns[0]
    s = pd.to_numeric(df[df.columns[1]], errors="coerce")   # "." = kein Wert
    s.index = pd.to_datetime(df[dcol])
    return s.dropna()


def parse_ecb_csv(text: str) -> pd.Series:
    df = pd.read_csv(io.StringIO(text))
    s = pd.to_numeric(df["OBS_VALUE"], errors="coerce")
    s.index = pd.to_datetime(df["TIME_PERIOD"])
    return s.dropna().sort_index()


def _store(conn: sqlite3.Connection, key: str, s: pd.Series) -> int:
    rows = [(key, d.strftime("%Y-%m-%d"), float(v)) for d, v in s.items()]
    conn.executemany("INSERT OR REPLACE INTO prices (ticker, date, open, high, low, close, volume) "
                     "VALUES (?,?,NULL,NULL,NULL,?,0)", [(k, d, v) for k, d, v in rows])
    conn.commit()
    return len(rows)


def update(conn: sqlite3.Connection, years: int = 20, log=print) -> dict[str, int]:
    """Alle Reihen laden (vollständig, die Reihen sind klein). Fehler einzelner Reihen werden gemeldet, nicht geworfen."""
    import requests

    start = (pd.Timestamp.today() - pd.DateOffset(years=years)).strftime("%Y-%m-%d")
    out = {}
    for sid in FRED:
        try:
            r = requests.get(FRED_URL.format(id=sid, start=start), headers=UA, timeout=30)
            r.raise_for_status()
            out[f"FRED:{sid}"] = _store(conn, f"FRED:{sid}", parse_fred_csv(r.text))
        except Exception as exc:  # noqa: BLE001
            log(f"FRED {sid}: {exc}")
    for name, key in ECB.items():
        try:
            r = requests.get(ECB_URL.format(key=key, start=start), headers=UA, timeout=30)
            r.raise_for_status()
            out[f"EZB:{name}"] = _store(conn, f"EZB:{name}", parse_ecb_csv(r.text))
        except Exception as exc:  # noqa: BLE001
            log(f"EZB {name}: {exc}")
    return out


def series(conn: sqlite3.Connection, key: str) -> pd.Series:
    df = pd.read_sql_query("SELECT date, close FROM prices WHERE ticker=? ORDER BY date", conn, params=[key],
                           parse_dates=["date"])
    return df.set_index("date")["close"] if not df.empty else pd.Series(dtype=float)


def _yoy(s: pd.Series) -> float | None:
    if len(s) < 13:
        return None
    return float(s.iloc[-1] / s.iloc[-13] - 1) * 100


@dataclass
class Rates:
    available: bool = False
    ecb: float | None = None
    ecb_change_6m: float | None = None
    fed: float | None = None
    bund10: float | None = None
    eu10: float | None = None
    eu3m: float | None = None
    eu_curve: float | None = None
    hy_eu: float | None = None
    hy_eu_change_3m: float | None = None
    hy_us: float | None = None
    hy_us_change_3m: float | None = None
    infl_eu: float | None = None
    infl_us: float | None = None
    eu_stress: bool = False
    notes: list[str] = field(default_factory=list)


def _last(s: pd.Series, on=None) -> float | None:
    if on is not None:
        s = s[s.index <= on]
    return float(s.iloc[-1]) if len(s) else None


def _chg(s: pd.Series, days: int) -> float | None:
    if len(s) < 2:
        return None
    past = s[s.index <= s.index[-1] - pd.Timedelta(days=days)]
    return float(s.iloc[-1] - past.iloc[-1]) if len(past) else None


def state(conn: sqlite3.Connection) -> Rates:
    g = {k: series(conn, f"FRED:{k}") for k in FRED} | {k: series(conn, f"EZB:{k}") for k in ECB}
    r = Rates(available=any(len(v) for v in g.values()))
    if not r.available:
        return r
    r.ecb, r.ecb_change_6m = _last(g["ECBDFR"]), _chg(g["ECBDFR"], 182)
    r.fed = _last(g["DFF"])
    r.bund10 = _last(g["IRLTLT01DEM156N"])
    r.eu10, r.eu3m = _last(g["EU10Y"]), _last(g["EU3M"])
    if r.eu10 is not None and r.eu3m is not None:
        r.eu_curve = r.eu10 - r.eu3m
    r.hy_eu, r.hy_eu_change_3m = _last(g["BAMLHE00EHYIOAS"]), _chg(g["BAMLHE00EHYIOAS"], 91)
    r.hy_us, r.hy_us_change_3m = _last(g["BAMLH0A0HYM2"]), _chg(g["BAMLH0A0HYM2"], 91)
    r.infl_eu, r.infl_us = _yoy(g["CP0000EZ19M086NEST"]), _yoy(g["CPIAUCSL"])
    hy = g["BAMLHE00EHYIOAS"]
    if len(hy) > 260 and r.hy_eu_change_3m is not None:
        # Stress: Spread über seinem 1-Jahres-Schnitt und in 3 Monaten um mehr als 1 Prozentpunkt gestiegen
        r.eu_stress = bool(hy.iloc[-1] > hy.iloc[-260:].mean() and r.hy_eu_change_3m > 1.0)
    if r.eu_stress:
        r.notes.append(f"Euro-Kreditspreads +{r.hy_eu_change_3m:.1f} PP in 3 Monaten: Stresssignal Europa")
    if r.eu_curve is not None and r.eu_curve < 0:
        r.notes.append("Zinskurve Euroraum invertiert: Rezessions-Vorlauf")
    if r.ecb_change_6m is not None and abs(r.ecb_change_6m) >= 0.25:
        r.notes.append(f"EZB hat den Einlagensatz in 6 Monaten um {r.ecb_change_6m:+.2f} PP verändert")
    return r


def ecb_rate(conn: sqlite3.Connection | None) -> float | None:
    if conn is None:
        return None
    return _last(series(conn, "FRED:ECBDFR"))
