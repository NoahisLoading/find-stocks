"""Yahoo-Loader für die drei Kennzahlen, die der Kandidaten-Prüfung (candidate_review) fehlen.

1. Gewinnüberraschung des letzten gemeldeten Quartals in % (mit Berichtdatum)
2. Schätzungsrevision: Änderung der Gewinnschätzung in 90 Tagen in %, für das am Stichtag noch laufende Geschäftsjahr
   (30 Tage und Zahl der Anhebungen/Senkungen kommen als Rohwerte mit). Yahoos „0y“ bleibt bis zum Jahresbericht auf
   dem schon beendeten Jahr stehen; nach dessen letztem Tag zählt deshalb „+1y“.
3. Free Cashflow der letzten 12 Monate mit Berichtswährung und Stichtag

Grundsätze:

- **Laden und Auswerten sind getrennt.** `lade` spricht mit Yahoo und speichert geprüfte Rohdaten, `stand` liest nur
  den Speicher und bewertet ihn zum Stichtag. Die App zeigt also nie Werte, die erst beim Öffnen entstehen.
- **Kein Wert ohne Beleg.** Jede Kennzahl hat einen Status. Nur `ok` geht an die Prüfung weiter (`felder`), alles
  andere bleibt dort leer und steht mit Grund in `luecken`. Nichts wird geschätzt oder aus einem anderen Feld ersetzt.
- **Fehler ist nicht „fehlt“.** Die öffentlichen yfinance-Tabellen sind bei HTTP 401/429 einfach leer; „Yahoo hat
  nichts“ und „Abruf gescheitert“ sähen gleich aus. Deshalb wird das Roh-JSON über die Sitzung von yfinance geholt.
- **Einheiten:** Überraschung und Revision sind Verhältnisse in derselben Währung, also ohne Umrechnung vergleichbar.
  Der Cashflow bleibt in der Berichtswährung (Shell: USD, Kurs in Pence) und wird nie in die Handelswährung gedeutet.

Schwellen für „veraltet“ (Kalendertage, fest, Änderung = neue VERSION):

- `MAX_BERICHT_TAGE`: Quartalsmelder berichten alle rund 91 Tage, vor dem Jahresbericht bis etwa 115. Danach ist die
  letzte Überraschung nicht mehr die aktuelle.
- `MAX_CASHFLOW_TAGE`: Halbjahresmelder: Stichtag 30. 6. bleibt bis zum Bericht Ende Februar der neueste (rund 240).
- `MAX_CASHFLOW_RUECKSTAND_TAGE`: Hat die Firma schon ein Quartal gemeldet, das mehr als eines weiter ist als der
  Cashflow, hinkt Yahoo hinterher.
- `SPLIT_SPERRE_TAGE`: Nach einem Split bereinigt Yahoo Ist, Schätzung und 90-Tage-Stand nicht sicher gleichzeitig.
- `MAX_ABRUF_TAGE`: Rohdaten, die seit Tagen nicht erneuert werden konnten, gelten nicht mehr (überbrückt ein Wochenende).
"""
from __future__ import annotations

import json
import math
import sqlite3
import time
from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, model_validator

from . import data, sql

VERSION = "E1"

MAX_BERICHT_TAGE = 120
MAX_CASHFLOW_TAGE = 250
MAX_CASHFLOW_RUECKSTAND_TAGE = 100
MAX_ABRUF_TAGE = 4
SPLIT_SPERRE_TAGE = 100
MIN_EPS_BASIS = 0.05            # Yahoo rundet den Gewinn je Aktie auf 2 Stellen: darunter ist der Prozentwert Rauschen
MAX_EPS_FAKTOR = 20.0           # Ist/Schätzung: darüber eher Split oder falsche Einheit als Überraschung
MAX_REVISION_FAKTOR = 3.0

FRISCH_STUNDEN = 20             # so lange kein neuer Abruf (Tageslauf einmal am Tag)
SPERRE_NACH_FEHLER_MIN = 30     # so lange kein neuer Versuch nach einem Fehler
PAUSE_S = 0.4                   # zwischen zwei Abrufen
MAX_FEHLER_IN_FOLGE = 3
TIMEOUT_S = 15

FELDER = ("eps_surprise_pct", "eps_revision_90d_pct", "free_cashflow")
TEILE = ("schaetzungen", "cashflow")

SCHEMA = """
CREATE TABLE IF NOT EXISTS ertragsdaten (
    ticker TEXT NOT NULL, teil TEXT NOT NULL,
    abgerufen TEXT, daten TEXT,            -- letzter erfolgreicher Abruf (UTC) und geprüfte Rohdaten (JSON)
    versuch TEXT NOT NULL, fehler TEXT,    -- letzter Versuch (UTC); fehler NULL = er hat geklappt
    PRIMARY KEY (ticker, teil)
);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


# ------------------------------------------------------------------ Quelle (austauschbar)

class AbrufFehler(RuntimeError):
    """Abruf gescheitert. `gedrosselt`: betrifft jeden Ticker, weitere Versuche schaden nur."""

    def __init__(self, text: str, gedrosselt: bool = False, nur_ticker: bool = False):
        super().__init__(text)
        self.gedrosselt = gedrosselt
        self.nur_ticker = nur_ticker      # sagt nichts über die nächsten Ticker (z. B. unbekanntes Kürzel)


Quelle = Callable[[str, str], dict]   # (ticker, teil) -> Roh-JSON von Yahoo

_BASIS = "https://query2.finance.yahoo.com"
_MODULE = "earnings,earningsTrend,financialData,price,defaultKeyStatistics"
_DROSSEL_CODES = (401, 403, 429, 999)   # 401 „Invalid Crumb“ ist die Folge eines gedrosselten Crumb-Abrufs


def yahoo(ticker: str, teil: str) -> dict:
    """Roh-JSON von Yahoo über die Sitzung von yfinance (Cookie und Crumb), Fehler als `AbrufFehler`."""
    from yfinance.data import YfData
    if teil == "schaetzungen":
        url = f"{_BASIS}/v10/finance/quoteSummary/{ticker}"
        params = {"modules": _MODULE, "corsDomain": "finance.yahoo.com", "formatted": "false", "symbol": ticker}
    else:
        jetzt = int(time.time())
        url = f"{_BASIS}/ws/fundamentals-timeseries/v1/finance/timeseries/{ticker}"
        params = {"symbol": ticker, "type": "trailingFreeCashFlow", "period1": jetzt - 3 * 365 * 86400,
                  "period2": jetzt + 86400}
    try:
        return YfData().get_raw_json(url, params=params, timeout=TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001  yfinance und curl_cffi werfen je Version andere Klassen
        raise _einordnen(exc) from exc


def _einordnen(exc: Exception) -> AbrufFehler:
    if isinstance(exc, AbrufFehler):
        return exc
    code = getattr(getattr(exc, "response", None), "status_code", None)
    name = type(exc).__name__
    if code in _DROSSEL_CODES or "RateLimit" in name:
        return AbrufFehler("Yahoo drosselt oder verweigert den Zugriff" + (f" (HTTP {code})" if code else ""), True)
    if code == 404:
        return AbrufFehler("Yahoo kennt das Kürzel nicht (HTTP 404)", nur_ticker=True)
    if code:
        return AbrufFehler(f"Yahoo antwortet mit HTTP {code}")
    if "timeout" in name.lower() or "timed out" in str(exc).lower():
        return AbrufFehler("Zeitüberschreitung bei Yahoo")
    return AbrufFehler(f"Abruf gescheitert ({name})")


# ------------------------------------------------------------------ Rohformat von Yahoo (streng geprüft)

def _raw(v: Any) -> Any:
    """Yahoo liefert Zahlen als {"raw": 1.5, "fmt": "1.5"} oder blank, fehlende als {}."""
    return v.get("raw") if isinstance(v, dict) else v


Zahl = Annotated[Annotated[float, Field(strict=True)] | None, BeforeValidator(_raw)]
Anzahl = Annotated[Annotated[int, Field(strict=True, ge=0)] | None, BeforeValidator(_raw)]
Epoche = Annotated[Annotated[int, Field(strict=True, gt=0)] | None, BeforeValidator(_raw)]
Waehrung = Annotated[str, Field(pattern=r"^([A-Z]{3}|GBp)$")]


class _Yahoo(BaseModel):
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)


class _YQuartal(_Yahoo):
    actual: Zahl = None
    estimate: Zahl = None
    periodEndDate: Epoche = None
    reportedDate: Epoche = None


class _YChart(_Yahoo):
    quarterly: list[_YQuartal] = []


class _YEarnings(_Yahoo):
    earningsChart: _YChart = _YChart()


class _YEpsTrend(_Yahoo):
    current: Zahl = None
    vor_30: Zahl = Field(None, alias="30daysAgo")
    vor_90: Zahl = Field(None, alias="90daysAgo")
    epsTrendCurrency: Waehrung | None = None


class _YRevisions(_Yahoo):
    upLast30days: Anzahl = None
    downLast30days: Anzahl = None


class _YTrendZeile(_Yahoo):
    period: str
    endDate: date | None = None
    epsTrend: _YEpsTrend = _YEpsTrend()
    epsRevisions: _YRevisions = _YRevisions()


class _YTrend(_Yahoo):
    trend: list[_YTrendZeile] = []


class _YPrice(_Yahoo):
    symbol: str
    currency: Waehrung | None = None


class _YFinancial(_Yahoo):
    financialCurrency: Waehrung | None = None


class _YCashflow(_Yahoo):
    asOfDate: date
    periodType: Literal["TTM"]
    currencyCode: Waehrung | None = None
    reportedValue: Zahl = None


# ------------------------------------------------------------------ geprüfte Rohdaten (Speicher)

class _Satz(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Quartal(_Satz):
    periode_bis: date
    gemeldet_am: date | None = None
    ist: float
    schaetzung: float | None = None


class Schaetzung(_Satz):
    """Gewinnschätzung für ein Geschäftsjahr (Yahoo „0y“ oder „+1y“)."""
    periode_bis: date | None = None
    heute: float | None = None
    vor_30: float | None = None
    vor_90: float | None = None
    waehrung: str | None = None
    hoch_30: int | None = None
    runter_30: int | None = None


class Schaetzungen(_Satz):
    handelswaehrung: str | None = None
    berichtswaehrung: str | None = None
    quartal: Quartal | None = None          # letztes Quartal mit gemeldetem Gewinn
    jahr: Schaetzung | None = None          # „0y“
    folgejahr: Schaetzung | None = None     # „+1y“
    split_am: date | None = None            # letzter Aktiensplit
    formatfehler: dict[str, str] = {}       # Feld -> Text, wenn Yahoo dafür etwas Unerwartetes liefert
    archiv: dict[str, Any] = {}             # Rohwerte ohne Regel fürs Schattenprotokoll (lies_archiv)


class Cashflow(_Satz):
    stichtag: date | None = None
    wert: float | None = None
    waehrung: str | None = None


def boersentag(epoche: int, ticker: str) -> date:
    """Kalendertag an der Heimatbörse. Genau 0 Uhr UTC heißt bei Yahoo „Tag ohne Uhrzeit“ und bleibt dieser Tag
    (umgerechnet nach New York wäre es sonst der Vortag)."""
    zeit = datetime.fromtimestamp(epoche, timezone.utc)
    if epoche % 86400 == 0:
        return zeit.date()
    hours = data.exchange_hours(ticker)
    return zeit.astimezone(ZoneInfo(hours[0]) if hours else timezone.utc).date()


def _formatfehler(exc: ValidationError) -> str:
    e = exc.errors()[0]
    return f"unerwartetes Format von Yahoo ({'.'.join(str(x) for x in e['loc'])}: {e['type']})"


def _pruefe_symbol(got: str | None, ticker: str) -> None:
    if (got or "").upper() != ticker.upper():
        raise AbrufFehler(f"Antwort gehört zu {got or 'keinem Kürzel'}, nicht zu {ticker}")


# Werte, die Yahoo nur mit heutigem Stand liefert und die sich später nicht nachholen lassen. Sie kommen in denselben
# Antworten mit und gehen ohne Bewertung ins Schattenprotokoll, unter Yahoos eigenen Namen. Keine Regel liest sie.
_ARCHIV_JAHRE = ("0q", "+1q", "0y", "+1y")
_ARCHIV_SCHAETZUNG = {
    "epsTrend": ("current", "7daysAgo", "30daysAgo", "60daysAgo", "90daysAgo", "epsTrendCurrency"),
    "epsRevisions": ("upLast7days", "upLast30days", "downLast7Days", "downLast30days"),
    "earningsEstimate": ("low", "high", "numberOfAnalysts", "yearAgoEps"),
    "revenueEstimate": ("avg", "numberOfAnalysts", "yearAgoRevenue", "revenueCurrency"),
}
_ARCHIV_MODUL = {
    "price": ("currency", "exchange", "marketCap", "regularMarketPrice", "regularMarketTime"),
    "financialData": ("financialCurrency", "targetLowPrice", "targetMeanPrice", "targetMedianPrice", "targetHighPrice",
                      "recommendationMean", "numberOfAnalystOpinions", "totalCash", "totalDebt", "ebitda", "totalRevenue",
                      "operatingCashflow", "freeCashflow", "grossMargins", "operatingMargins", "returnOnAssets",
                      "returnOnEquity"),
    "defaultKeyStatistics": ("mostRecentQuarter", "enterpriseValue", "sharesOutstanding", "impliedSharesOutstanding",
                             "bookValue", "trailingEps", "forwardEps", "lastSplitFactor", "lastSplitDate"),
}


def _auswahl(quelle: Any, felder: Iterable[str]) -> dict:
    """Nur einfache Werte (Zahl, kurzer Text), Fehlendes und Unerwartetes fällt weg."""
    out = {}
    for f in felder:
        v = _raw(quelle.get(f)) if isinstance(quelle, dict) else None
        if isinstance(v, str) and v:
            out[f] = v[:40]
        elif isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            out[f] = v
    return out


def lies_archiv(res: dict) -> dict[str, Any]:
    """Rohwerte fürs Schattenprotokoll. Wirft nie: Ein kaputtes Feld fehlt, die drei Kennzahlen bleiben unberührt."""
    def liste(modul: str, *pfad: str) -> list:
        v: Any = res.get(modul)
        for p in pfad:
            v = v.get(p) if isinstance(v, dict) else None
        return v if isinstance(v, list) else []

    out: dict[str, Any] = {m: w for m, felder in _ARCHIV_MODUL.items() if (w := _auswahl(res.get(m), felder))}
    zeilen = {}
    for z in liste("earningsTrend", "trend"):
        if isinstance(z, dict) and z.get("period") in _ARCHIV_JAHRE:
            teile = {t: w for t, felder in _ARCHIV_SCHAETZUNG.items() if (w := _auswahl(z.get(t), felder))}
            if teile:
                zeilen[z["period"]] = {**_auswahl(z, ("endDate",)), **teile}
    quartale = [w for q in liste("earnings", "earningsChart", "quarterly")
                if (w := _auswahl(q, ("periodEndDate", "reportedDate", "actual", "estimate")))]
    termine = [t for t in liste("earnings", "earningsChart", "earningsDate") if isinstance(t, int)]
    if zeilen:
        out["earningsTrend"] = zeilen
    if quartale:
        out["quarterly"] = quartale
    if termine:   # nächster Termin laut Yahoo, auch außerhalb des Scan-Horizonts
        out["earningsDate"] = termine[:2]
    return out


def lies_schaetzungen(roh: dict, ticker: str) -> Schaetzungen:
    """Roh-JSON von quoteSummary -> geprüfte Rohdaten. Ein kaputtes Feld betrifft nur seine Kennzahl."""
    try:
        res = roh["quoteSummary"]["result"][0]
        preis = _YPrice.model_validate(res["price"])
    except (KeyError, IndexError, TypeError) as exc:
        raise AbrufFehler("Antwort von Yahoo ist leer oder unvollständig") from exc
    except ValidationError as exc:
        raise AbrufFehler(_formatfehler(exc)) from exc
    _pruefe_symbol(preis.symbol, ticker)
    out = Schaetzungen(handelswaehrung=preis.currency, archiv=lies_archiv(res))
    for modul, feld in (("earnings", "eps_surprise_pct"), ("earningsTrend", "eps_revision_90d_pct")):
        if not isinstance(res.get(modul), dict):   # leere Listen heißen „hat nichts“, ein fehlender Teil heißt Teilausfall
            out.formatfehler[feld] = f"Antwort von Yahoo ohne den Teil „{modul}“"
    split = _raw((res.get("defaultKeyStatistics") or {}).get("lastSplitDate")) \
        if isinstance(res.get("defaultKeyStatistics"), dict) else None
    if isinstance(split, int) and split > 0:
        out.split_am = boersentag(split, ticker)
    try:
        out.berichtswaehrung = _YFinancial.model_validate(res.get("financialData") or {}).financialCurrency
    except ValidationError as exc:
        out.formatfehler["berichtswaehrung"] = _formatfehler(exc)
    try:
        qs = _YEarnings.model_validate(res.get("earnings") or {}).earningsChart.quarterly
        gemeldet = [q for q in qs if q.actual is not None and q.periodEndDate]
        if gemeldet:
            q = max(gemeldet, key=lambda x: x.periodEndDate)
            out.quartal = Quartal(
                periode_bis=boersentag(q.periodEndDate, ticker), ist=q.actual, schaetzung=q.estimate,
                gemeldet_am=boersentag(q.reportedDate, ticker) if q.reportedDate else None)
    except ValidationError as exc:
        out.formatfehler["eps_surprise_pct"] = _formatfehler(exc)
    try:
        zeilen = _YTrend.model_validate(res.get("earningsTrend") or {}).trend
        for z in zeilen:
            if z.period not in ("0y", "+1y"):
                continue
            satz = Schaetzung(
                periode_bis=z.endDate, heute=z.epsTrend.current, vor_30=z.epsTrend.vor_30, vor_90=z.epsTrend.vor_90,
                waehrung=z.epsTrend.epsTrendCurrency, hoch_30=z.epsRevisions.upLast30days,
                runter_30=z.epsRevisions.downLast30days)
            if z.period == "0y":
                out.jahr = satz
            else:
                out.folgejahr = satz
    except ValidationError as exc:
        out.formatfehler["eps_revision_90d_pct"] = _formatfehler(exc)
    return out


def lies_cashflow(roh: dict, ticker: str) -> Cashflow:
    """Roh-JSON der Zeitreihe -> jüngster 12-Monats-Cashflow. Leere Reihe = Yahoo hat keinen."""
    try:
        reihen = roh["timeseries"]["result"]
        reihe = next(r for r in reihen if r["meta"]["type"][0] == "trailingFreeCashFlow")
        symbol = reihe["meta"]["symbol"][0]
    except (KeyError, IndexError, TypeError, StopIteration) as exc:
        raise AbrufFehler("Antwort von Yahoo ist leer oder unvollständig") from exc
    _pruefe_symbol(symbol, ticker)
    try:
        werte = [_YCashflow.model_validate(x) for x in reihe.get("trailingFreeCashFlow") or [] if x]
    except ValidationError as exc:
        raise AbrufFehler(_formatfehler(exc)) from exc
    werte = [w for w in werte if w.reportedValue is not None]
    if not werte:
        return Cashflow()
    w = max(werte, key=lambda x: x.asOfDate)
    return Cashflow(stichtag=w.asOfDate, wert=w.reportedValue, waehrung=w.currencyCode)


_LESER = {"schaetzungen": (lies_schaetzungen, Schaetzungen), "cashflow": (lies_cashflow, Cashflow)}


# ------------------------------------------------------------------ Laden mit Speicher

def _jetzt(jetzt: datetime | None) -> datetime:
    return (jetzt or datetime.now(timezone.utc)).astimezone(timezone.utc)


def faellig(zeile: dict | None, jetzt: datetime) -> bool:
    if zeile is None:
        return True
    if zeile["fehler"]:
        return datetime.fromisoformat(zeile["versuch"]) <= jetzt - timedelta(minutes=SPERRE_NACH_FEHLER_MIN)
    return datetime.fromisoformat(zeile["abgerufen"]) <= jetzt - timedelta(hours=FRISCH_STUNDEN)


def _zeilen(conn: sqlite3.Connection, tickers: Iterable[str]) -> dict[tuple[str, str], dict]:
    ensure_schema(conn)
    out = {}
    for tk in dict.fromkeys(tickers):
        for r in conn.execute("SELECT * FROM ertragsdaten WHERE ticker=?", (tk,)):
            out[(r["ticker"], r["teil"])] = dict(r)
    return out


def _merke_fehler(conn: sqlite3.Connection, tk: str, teil: str, jetzt: datetime, text: str) -> None:
    """Fehler festhalten, frühere Rohdaten samt Abrufzeit unangetastet lassen (sie altern sichtbar weiter)."""
    sql.upsert(conn, "ertragsdaten", (tk, teil, jetzt.isoformat(timespec="seconds"), text[:300]),
               ["ticker", "teil", "versuch", "fehler"])
    conn.commit()


def lade(conn: sqlite3.Connection, tickers: Iterable[str], quelle: Quelle = yahoo, jetzt: datetime | None = None,
         pause: float = PAUSE_S, fortschritt: Callable[[int, int], None] | None = None) -> dict:
    """Fällige Rohdaten holen und speichern, zwei Abrufe je Ticker. Wirft nie wegen eines einzelnen Tickers.

    Drosselt Yahoo, endet die Reihe sofort: Jeder weitere Abruf würde scheitern und die Sperre verlängern. Die übrigen
    Ticker behalten ihren bisherigen Stand und bekommen denselben Grund eingetragen."""
    jetzt = _jetzt(jetzt)
    tickers = list(dict.fromkeys(tickers))
    alt = _zeilen(conn, tickers)
    offen = [(tk, teil) for tk in tickers for teil in TEILE if faellig(alt.get((tk, teil)), jetzt)]
    ergebnis = {"abrufe": 0, "geladen": 0, "fehler": 0, "abbruch": None}
    in_folge = 0
    for i, (tk, teil) in enumerate(offen):
        if ergebnis["abbruch"]:
            _merke_fehler(conn, tk, teil, jetzt, ergebnis["abbruch"])
            ergebnis["fehler"] += 1
            continue
        if i and pause:
            time.sleep(pause)
        ergebnis["abrufe"] += 1
        try:
            satz = _LESER[teil][0](quelle(tk, teil), tk)
        except Exception as exc:  # noqa: BLE001  ein Ticker darf die Reihe nicht abbrechen
            fehler = _einordnen(exc)
            _merke_fehler(conn, tk, teil, jetzt, str(fehler))
            ergebnis["fehler"] += 1
            in_folge += not fehler.nur_ticker
            if fehler.gedrosselt or in_folge >= MAX_FEHLER_IN_FOLGE:
                ergebnis["abbruch"] = str(fehler)
        else:
            in_folge = 0
            stempel = jetzt.isoformat(timespec="seconds")
            sql.upsert(conn, "ertragsdaten", (tk, teil, stempel, satz.model_dump_json(), stempel, None),
                       ["ticker", "teil", "abgerufen", "daten", "versuch", "fehler"])
            conn.commit()
            ergebnis["geladen"] += 1
        if fortschritt:
            fortschritt(i + 1, len(offen))
    return ergebnis


# ------------------------------------------------------------------ Auswerten zum Stichtag

Status = Literal["ok", "veraltet", "fehlt", "unplausibel", "fehler", "nicht geladen"]


class Kennzahl(BaseModel):
    """Ein Wert mit Herkunft. `wert` ist auch bei „veraltet“ gefüllt, damit die App ihn als alt zeigen kann;
    weitergereicht wird nur `gueltig`."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    status: Status
    wert: float | None = None
    grund: str = ""
    stichtag: date | None = None         # Ende der Periode, für die der Wert gilt
    gemeldet_am: date | None = None      # nur Überraschung: Tag der Veröffentlichung
    waehrung: str | None = None
    roh: dict[str, float | int | None] = {}

    @model_validator(mode="after")
    def _ehrlich(self) -> Kennzahl:
        if self.status == "ok" and self.wert is None:
            raise ValueError("status ok ohne Wert")
        if self.status != "ok" and not self.grund:
            raise ValueError(f"status {self.status} ohne Grund")
        if self.wert is not None and self.status not in ("ok", "veraltet"):
            raise ValueError(f"status {self.status} mit Wert")
        return self

    @property
    def gueltig(self) -> float | None:
        return self.wert if self.status == "ok" else None


class Ertragsdaten(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str
    as_of_date: date
    abgerufen: datetime | None = None        # ältester der beiden erfolgreichen Abrufe
    letzter_fehler: str | None = None        # der letzte Versuch ist gescheitert (Werte können trotzdem noch gelten)
    handelswaehrung: str | None = None
    berichtswaehrung: str | None = None
    eps_surprise_pct: Kennzahl
    eps_revision_90d_pct: Kennzahl
    free_cashflow: Kennzahl

    def felder(self) -> dict:
        """Nur gültige Werte, passend für `candidate_review.from_candidate(c, extra)`."""
        out: dict = {f: getattr(self, f).wert for f in FELDER if getattr(self, f).gueltig is not None}
        if "eps_surprise_pct" in out:
            out["eps_reported_at"] = self.eps_surprise_pct.gemeldet_am
        if "free_cashflow" in out:
            out["free_cashflow_currency"] = self.free_cashflow.waehrung
            out["free_cashflow_as_of"] = self.free_cashflow.stichtag
        return out

    def luecken(self) -> dict[str, str]:
        """Feld -> Grund, warum es für die Prüfung leer bleibt."""
        return {f: f"{getattr(self, f).status}: {getattr(self, f).grund}" for f in FELDER
                if getattr(self, f).gueltig is None}


def _de(d: date) -> str:
    return f"{d.day}. {d.month}. {d.year}"


def _ueberraschung(q: Quartal | None, as_of: date) -> Kennzahl:
    if q is None:
        return Kennzahl(status="fehlt", grund="Yahoo hat kein gemeldetes Quartal")
    basis = dict(stichtag=q.periode_bis, gemeldet_am=q.gemeldet_am, roh={"ist": q.ist, "schaetzung": q.schaetzung})
    if q.schaetzung is None:
        return Kennzahl(status="fehlt", grund="Yahoo hat keine Schätzung zum letzten Quartal", **basis)
    if q.gemeldet_am is None:
        return Kennzahl(status="fehlt", grund="Berichtdatum fehlt, Alter nicht prüfbar", **basis)
    if q.gemeldet_am > as_of or q.gemeldet_am < q.periode_bis:
        return Kennzahl(status="unplausibel", grund=f"Berichtdatum {_de(q.gemeldet_am)} passt nicht zu Quartalsende "
                        f"{_de(q.periode_bis)} und Stichtag", **basis)
    if q.schaetzung < MIN_EPS_BASIS:
        return Kennzahl(status="unplausibel", grund="Schätzung negativ oder nahe null, Prozentwert ohne Aussage", **basis)
    if q.ist / q.schaetzung > MAX_EPS_FAKTOR or q.ist < -MAX_EPS_FAKTOR * q.schaetzung:
        return Kennzahl(status="unplausibel", grund="Gewinn und Schätzung weichen um ein Vielfaches ab "
                        "(Split oder andere Einheit?)", **basis)
    wert = round((q.ist / q.schaetzung - 1) * 100, 2)
    alter = (as_of - q.gemeldet_am).days
    if alter > MAX_BERICHT_TAGE:
        return Kennzahl(status="veraltet", wert=wert, grund=f"Bericht vom {_de(q.gemeldet_am)} ist {alter} Tage alt",
                        **basis)
    return Kennzahl(status="ok", wert=wert, **basis)


def _laufendes_jahr(s: Schaetzungen, as_of: date) -> Schaetzung | None:
    """Das Geschäftsjahr, das am Stichtag noch läuft. Zum Stichtag beendete Jahre zählen nicht mehr."""
    return next((j for j in (s.jahr, s.folgejahr) if j is not None and (j.periode_bis is None or j.periode_bis >= as_of)), None)


def _split_sperre(k: Kennzahl, split_am: date | None, as_of: date) -> Kennzahl:
    if k.wert is None or split_am is None or not 0 <= (as_of - split_am).days <= SPLIT_SPERRE_TAGE:
        return k
    return k.model_copy(update={"status": "unplausibel", "wert": None, "grund": f"Aktiensplit am {_de(split_am)}, Yahoo "
                                "bereinigt die Schätzungen nicht sicher gleichzeitig"})


def _revision(j: Schaetzung | None, as_of: date) -> Kennzahl:
    if j is None:
        return Kennzahl(status="fehlt", grund="Yahoo hat keine Schätzung für ein am Stichtag laufendes Geschäftsjahr")
    r30 = (round((j.heute / j.vor_30 - 1) * 100, 2)
           if j.heute is not None and j.vor_30 is not None and j.vor_30 >= MIN_EPS_BASIS else None)
    netto = j.hoch_30 - j.runter_30 if j.hoch_30 is not None and j.runter_30 is not None else None
    basis = dict(stichtag=j.periode_bis, waehrung=j.waehrung, roh={
        "heute": j.heute, "vor_30": j.vor_30, "vor_90": j.vor_90, "aenderung_30_pct": r30,
        "hoch_30": j.hoch_30, "runter_30": j.runter_30, "netto_30": netto})
    if j.heute is None or not j.vor_90:   # 0.0 steht bei Yahoo für „keine Schätzung vor 90 Tagen“
        return Kennzahl(status="fehlt", grund="Schätzung heute oder vor 90 Tagen fehlt", **basis)
    if j.periode_bis is None:
        return Kennzahl(status="fehlt", grund="Geschäftsjahr der Schätzung fehlt", **basis)
    if j.vor_90 < MIN_EPS_BASIS:
        return Kennzahl(status="unplausibel", grund="Schätzung vor 90 Tagen negativ oder nahe null, Prozentwert ohne "
                        "Aussage", **basis)
    faktor = j.heute / j.vor_90
    if faktor > MAX_REVISION_FAKTOR or 0 < faktor < 1 / MAX_REVISION_FAKTOR:
        return Kennzahl(status="unplausibel", grund="Schätzung hat sich um ein Vielfaches geändert (Split oder andere "
                        "Einheit?)", **basis)
    return Kennzahl(status="ok", wert=round((faktor - 1) * 100, 2), **basis)


def _cashflow(c: Cashflow, quartal: Quartal | None, as_of: date) -> Kennzahl:
    if c.wert is None or c.stichtag is None:
        return Kennzahl(status="fehlt", grund="Yahoo hat keinen 12-Monats-Cashflow")
    basis = dict(stichtag=c.stichtag, waehrung=c.waehrung, roh={"wert": c.wert})
    if c.waehrung is None:
        return Kennzahl(status="fehlt", grund="Währung des Cashflows fehlt", **basis)
    if c.stichtag > as_of:
        return Kennzahl(status="unplausibel", grund=f"Stichtag {_de(c.stichtag)} liegt in der Zukunft", **basis)
    alter = (as_of - c.stichtag).days
    if alter > MAX_CASHFLOW_TAGE:
        return Kennzahl(status="veraltet", wert=c.wert, grund=f"Stichtag {_de(c.stichtag)} ist {alter} Tage her", **basis)
    if quartal and (quartal.periode_bis - c.stichtag).days > MAX_CASHFLOW_RUECKSTAND_TAGE:
        return Kennzahl(status="veraltet", wert=c.wert, grund=f"Stand {_de(c.stichtag)}, gemeldet ist schon das Quartal "
                        f"bis {_de(quartal.periode_bis)}", **basis)
    return Kennzahl(status="ok", wert=c.wert, **basis)


def _teil(zeile: dict | None, teil: str, as_of: date) -> tuple[Any, datetime | None, tuple[Status, str] | None]:
    """(Rohdaten, Abrufzeit, Sperrgrund). Der Sperrgrund gilt für alle Kennzahlen dieses Teils."""
    if zeile is None:
        return None, None, ("nicht geladen", "noch nicht von Yahoo geladen")
    if not zeile["daten"]:
        return None, None, ("fehler", zeile["fehler"] or "Abruf gescheitert")
    abgerufen = datetime.fromisoformat(zeile["abgerufen"])
    try:
        satz = _LESER[teil][1].model_validate_json(zeile["daten"])
    except ValidationError:
        return None, None, ("fehler", "gespeicherte Rohdaten haben ein altes Format, neu laden")
    tag = abgerufen.astimezone().date()
    if tag > as_of:
        return satz, abgerufen, ("fehlt", f"erst am {_de(tag)} abgerufen, zum Stichtag nicht bekannt")
    if (as_of - tag).days > MAX_ABRUF_TAGE:
        return satz, abgerufen, ("veraltet", f"letzter erfolgreicher Abruf am {_de(tag)}"
                                 + (f", danach: {zeile['fehler']}" if zeile["fehler"] else ""))
    return satz, abgerufen, None


def _gesperrt(k: Kennzahl | None, sperre: tuple[Status, str]) -> Kennzahl:
    status, grund = sperre
    if status == "veraltet" and k is not None and k.wert is not None:
        return k.model_copy(update={"status": "veraltet", "grund": grund})
    return Kennzahl(status=status, grund=grund)


def werte_aus(ticker: str, schaetzungen: dict | None, cashflow: dict | None, as_of: date) -> Ertragsdaten:
    """Gespeicherte Zeilen eines Tickers zum Stichtag bewerten. Ohne Netz, ohne Uhr."""
    s, s_zeit, s_sperre = _teil(schaetzungen, "schaetzungen", as_of)
    c, c_zeit, c_sperre = _teil(cashflow, "cashflow", as_of)
    kz: dict[str, Kennzahl] = {}
    for feld, rechne in (("eps_surprise_pct", lambda: _ueberraschung(s.quartal, as_of)),
                         ("eps_revision_90d_pct", lambda: _revision(_laufendes_jahr(s, as_of), as_of))):
        if s is not None and feld in s.formatfehler:
            kz[feld] = Kennzahl(status="fehler", grund=s.formatfehler[feld])
            continue
        k = _split_sperre(rechne(), s.split_am, as_of) if s is not None else None
        kz[feld] = _gesperrt(k, s_sperre) if s_sperre else k
    k = _cashflow(c, s.quartal if s is not None else None, as_of) if c is not None else None
    kz["free_cashflow"] = _gesperrt(k, c_sperre) if c_sperre else k
    zeiten = [z for z in (s_zeit, c_zeit) if z]
    fehler = [z["fehler"] for z in (schaetzungen, cashflow) if z and z["fehler"]]
    return Ertragsdaten(ticker=ticker, as_of_date=as_of, abgerufen=min(zeiten) if zeiten else None,
                        letzter_fehler=fehler[0] if fehler else None,
                        handelswaehrung=s.handelswaehrung if s is not None else None,
                        berichtswaehrung=s.berichtswaehrung if s is not None else None, **kz)


def stand(conn: sqlite3.Connection, tickers: Iterable[str], as_of: date) -> dict[str, Ertragsdaten]:
    """Bewerteter Stand aus dem Speicher, ohne Abruf."""
    tickers = list(dict.fromkeys(tickers))
    z = _zeilen(conn, tickers)
    return {tk: werte_aus(tk, z.get((tk, "schaetzungen")), z.get((tk, "cashflow")), as_of) for tk in tickers}


def archiv(conn: sqlite3.Connection, tickers: Iterable[str], as_of: date) -> dict[str, dict]:
    """Rohwerte fürs Schattenprotokoll je Ticker mit Abrufzeit. Leer, wenn sie zum Stichtag nicht bekannt oder zu alt
    waren (gleiche Sperre wie bei den Kennzahlen). Bewusst nicht Teil von `Ertragsdaten`: Die Seite zeigt sie nicht."""
    tickers = list(dict.fromkeys(tickers))
    z = _zeilen(conn, tickers)
    out: dict[str, dict] = {}
    for tk in tickers:
        satz, abgerufen, sperre = _teil(z.get((tk, "schaetzungen")), "schaetzungen", as_of)
        out[tk] = {"abgerufen": abgerufen.isoformat(), **satz.archiv} if satz is not None and satz.archiv \
            and abgerufen is not None and sperre is None else {}
    return out


def main(argv: list[str] | None = None) -> int:
    import sys

    from . import db
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 2 or argv[0] not in ("lade", "stand"):
        print("Aufruf: python -m find_stocks.ertragsdaten lade <TICKER …> | stand <TICKER …>")
        return 2
    conn = db.connect()
    try:
        tickers = [t.upper() for t in argv[1:]]
        if argv[0] == "lade":
            print(json.dumps(lade(conn, tickers), ensure_ascii=False))
        for e in stand(conn, tickers, date.today()).values():
            print(e.model_dump_json(indent=1))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
