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
    # Makro-Ampel (Runde 11, makro_ampel.py): Arbeitslosenquote; der Rest nur zur Anzeige
    "UNRATE": "Arbeitslosenquote USA",
    "SAHMREALTIME": "Sahm-Regel USA (Echtzeit)",
    "BAA10Y": "Kreditaufschlag Baa − 10 Jahre USA",
    "T10Y3M": "Zinskurve USA 10 Jahre − 3 Monate",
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


# Ersatzquellen, falls fred.stlouisfed.org nicht antwortet (kommt vor: Timeouts aus manchen Netzen).
# Gleicher Inhalt, gespeichert unter demselben FRED-Kürzel, damit state() unverändert bleibt.
ECB_FALLBACK = {
    "ECBDFR": "FM/D.U2.EUR.4F.KR.DFR.LEV",            # EZB-Einlagensatz (Änderungstage)
    "IRLTLT01DEM156N": "IRS/M.DE.L.L40.CI.0000.EUR.N.Z",  # Bund 10 J. (Konvergenzrendite, Quelle der OECD-Reihe)
}
NYFED_EFFR = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json?startDate={start}&endDate={end}"
BLS_URL = "https://api.bls.gov/publicAPI/v1/timeseries/data/"   # ohne Schlüssel: max. 10 Jahre je Abruf
BLS_CPI = "CUSR0000SA0"   # = FRED CPIAUCSL (saisonbereinigt)
# HICP Euroraum direkt von Eurostat (ECOICOP 2, Index 2015=100). Die alten HICP-Reihen bei FRED/EZB enden
# mit der Umstellung im Dezember 2025; Eurostat ist die Originalquelle und aktuell.
EUROSTAT_HICP = ("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr"
                 "?geo=EA&coicop18=TOTAL&unit=I15&sinceTimePeriod={start}")


def parse_eurostat(js: dict) -> pd.Series:
    idx = js["dimension"]["time"]["category"]["index"]
    vals = js.get("value", {})
    s = pd.Series({pd.Timestamp(f"{t}-01"): float(vals[str(i)]) for t, i in idx.items() if str(i) in vals})
    return s.sort_index()


def parse_nyfed_effr(js: dict) -> pd.Series:
    rows = js.get("refRates", [])
    s = pd.Series({pd.Timestamp(r["effectiveDate"]): float(r["percentRate"]) for r in rows if r.get("percentRate") is not None})
    return s.sort_index()


def parse_bls(js: dict) -> pd.Series:
    data = js["Results"]["series"][0]["data"]
    s = pd.Series({pd.Timestamp(f"{d['year']}-{d['period'][1:]}-01"): float(d["value"])
                   for d in data if d["period"].startswith("M") and d["period"] != "M13"
                   and d["value"].replace(".", "", 1).isdigit()})   # "-" = fehlender Monat
    return s.sort_index()


def _fallback(conn: sqlite3.Connection, sid: str, start: str, requests) -> int | None:
    """Ersatzquelle für eine FRED-Reihe. None, wenn es keine gibt (Hochzins-Spreads nur bei FRED)."""
    if sid in ECB_FALLBACK:
        r = requests.get(ECB_URL.format(key=ECB_FALLBACK[sid], start=start[:7] if "/M." in ECB_FALLBACK[sid] else start),
                         headers=UA, timeout=30)
        r.raise_for_status()
        return _store(conn, f"FRED:{sid}", parse_ecb_csv(r.text))
    if sid == "DFF":
        end = pd.Timestamp.today().strftime("%Y-%m-%d")
        st = max(start, (pd.Timestamp.today() - pd.DateOffset(years=5)).strftime("%Y-%m-%d"))
        r = requests.get(NYFED_EFFR.format(start=st, end=end), headers=UA, timeout=30)
        r.raise_for_status()
        return _store(conn, "FRED:DFF", parse_nyfed_effr(r.json()))
    if sid == "CPIAUCSL":
        y = pd.Timestamp.today().year
        r = requests.post(BLS_URL, json={"seriesid": [BLS_CPI], "startyear": str(y - 9), "endyear": str(y)},
                          headers=UA, timeout=30)
        r.raise_for_status()
        return _store(conn, "FRED:CPIAUCSL", parse_bls(r.json()))
    return None


def update(conn: sqlite3.Connection, years: int = 20, log=print) -> dict[str, int]:
    """Alle Reihen laden (vollständig, die Reihen sind klein). Fehler einzelner Reihen werden gemeldet, nicht geworfen.

    Antwortet FRED nicht (Timeout), werden die übrigen FRED-Abrufe übersprungen und Ersatzquellen genutzt:
    EZB Data Portal (Einlagensatz, Bund 10 J., HICP), New York Fed (Fed Funds), BLS (CPI USA).
    """
    import requests

    start = (pd.Timestamp.today() - pd.DateOffset(years=years)).strftime("%Y-%m-%d")
    out = {}
    fred_down = False
    for sid in FRED:
        if not fred_down:
            try:
                # ohne eigenen User-Agent: FRED bricht Anfragen mit "find-stocks/…" ab (8. 12. 2026 geprüft)
                r = requests.get(FRED_URL.format(id=sid, start=start), timeout=20)
                r.raise_for_status()
                out[f"FRED:{sid}"] = _store(conn, f"FRED:{sid}", parse_fred_csv(r.text))
                continue
            except (requests.Timeout, requests.ConnectionError) as exc:
                fred_down = True
                log(f"FRED nicht erreichbar ({type(exc).__name__}), nutze Ersatzquellen")
            except Exception as exc:  # noqa: BLE001
                log(f"FRED {sid}: {exc}")
        try:
            n = _fallback(conn, sid, start, requests)
            if n is None:
                log(f"{sid}: keine Ersatzquelle (nur FRED)")
            else:
                out[f"FRED:{sid}"] = n
        except Exception as exc:  # noqa: BLE001
            log(f"Ersatz für {sid}: {exc}")
    try:  # Inflation Euroraum immer aus der aktuellen Eurostat-Reihe
        r = requests.get(EUROSTAT_HICP.format(start=start[:7]), headers=UA, timeout=30)
        r.raise_for_status()
        hicp = parse_eurostat(r.json())
        if len(hicp) > 13:
            conn.execute("DELETE FROM prices WHERE ticker='FRED:CP0000EZ19M086NEST'")
            out["FRED:CP0000EZ19M086NEST"] = _store(conn, "FRED:CP0000EZ19M086NEST", hicp)
    except Exception as exc:  # noqa: BLE001
        log(f"Eurostat HICP: {exc}")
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
