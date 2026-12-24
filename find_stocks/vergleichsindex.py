"""Vergleichsreihe mit Dividenden je Markt (Runde 34, docs/experimente.md).

Aktienkurse sind um Dividenden bereinigt, die meisten Yahoo-Indizes (^STOXX, ^N225 ...) aber reine Kursindizes. Jede
Aktie „schlägt“ sie schon durch ihre Dividende. Für die Frage „verdient die Regel mehr als der Index?“ steht deshalb je
Markt ein Index-ETF bereit, dessen Ausschüttungen wieder angelegt sind (markets.Market.etf). Marktampel, Betas und
Anzeigen bleiben beim Kursindex, ebenso die laufenden Vorwärtstests.

Fehlt die Reihe oder ist sie an den Tagen eines Trades nicht belegt, ist die Indexrendite `nan` („keine Daten“) und
nicht 0 %.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import backtest, data, markets

ABWEICHUNG = 0.05        # ein Tag, an dem ETF/Index so weit vom Median der Tage davor und danach liegt, ist ein Datenfehler
SPRUNG = 0.10            # verschiebt sich ETF/Index dauerhaft so weit, zählt nur die Zeit danach
FENSTER = 10             # Handelstage davor und danach
HOECHSTENS_ALT = 10      # Kalendertage, die der letzte Kurs höchstens alt sein darf (Feiertage)


def bereinigen(etf: pd.DataFrame, kurs: pd.DataFrame | None = None) -> tuple[pd.DataFrame, dict]:
    """Datenfehler der ETF-Reihe entfernen, geprüft am Verhältnis zum Kursindex `kurs` (falls vorhanden).

    Gibt (Reihe, Hinweise) zurück. Hinweise: `verworfen` (Tage) und `ab` (erster brauchbarer Tag). Nichts wird
    aufgefüllt: Verworfene Tage fehlen danach."""
    if etf is None or etf.empty:
        return pd.DataFrame(columns=["Open", "Close"]), {"verworfen": 0, "ab": None}
    out = etf[[c for c in ("Open", "Close") if c in etf.columns]].astype(float).sort_index()
    if "Open" not in out:
        out["Open"] = np.nan
    ok = np.isfinite(out["Close"]) & (out["Close"] > 0)
    verworfen = int((~ok).sum())
    out = out[ok]
    if kurs is not None and not kurs.empty and len(out):
        verh = (out["Close"] / kurs["Close"].reindex(out.index)).dropna()
        mitte = verh.rolling(2 * FENSTER + 1, center=True, min_periods=FENSTER).median()
        schlecht = verh.index[((verh / mitte - 1).abs() > ABWEICHUNG).to_numpy()]
        verworfen += len(schlecht)
        out, verh = out.drop(schlecht), verh.drop(schlecht)
        davor = verh.rolling(FENSTER, min_periods=FENSTER).median().shift(1)
        danach = verh[::-1].rolling(FENSTER, min_periods=FENSTER).median()[::-1]
        spruenge = verh.index[((danach / davor - 1).abs() > SPRUNG).to_numpy()]
        if len(spruenge):
            vorher = len(out)
            out = out[out.index > spruenge[-1]]
            verworfen += vorher - len(out)
    # Eröffnung weit weg vom Schluss desselben Tags: Tippfehler, dann gilt der Schluss des Vortags (bench_return)
    out.loc[~((out["Open"] / out["Close"] - 1).abs() < 2 * SPRUNG), "Open"] = np.nan
    return out, {"verworfen": verworfen, "ab": out.index[0].date().isoformat() if len(out) else None}


def reihe(conn, markt: str) -> tuple[pd.DataFrame, dict]:
    """Bereinigte Vergleichsreihe eines Markts aus der Datenbank, leer ohne gespeicherte Kurse."""
    m = markets.MARKETS[markt]
    etf = data.load_prices(conn, m.etf)
    index = markets.benchmark(markt)
    kurs = None if m.etf == index else data.load_prices(conn, index)
    out, info = bereinigen(etf, kurs)
    return out, {"ticker": m.etf, **info}


def reihen(conn, maerkte) -> dict[str, pd.DataFrame]:
    return {m: reihe(conn, m)[0] for m in dict.fromkeys(maerkte) if m in markets.MARKETS}


def rendite(r: pd.DataFrame | None, kauf, verkauf, seite: str = "long", zur_eroeffnung: bool = False) -> float:
    """Rendite der Vergleichsreihe im Zeitraum eines Trades in % (Regeln wie backtest.bench_return), nan ohne Daten."""
    if r is None or r.empty or pd.isna(kauf) or pd.isna(verkauf):
        return float("nan")
    k, v = pd.Timestamp(kauf), pd.Timestamp(verkauf)
    alt = pd.Timedelta(days=HOECHSTENS_ALT)
    tage = r.index
    if k <= tage[0]:   # kein Schlusskurs vor dem Kauf: Beginn der Reihe nicht als Kaufkurs ausgeben
        return float("nan")
    for tag in (k, v):
        i = tage.searchsorted(tag, side="right") - 1
        if tag - tage[i] > alt:
            return float("nan")
    return backtest.bench_return(r["Close"], r["Open"], k, v, seite, exit_at_open=zur_eroeffnung)


def ergaenzen(trades: list, vergleich: dict[str, pd.DataFrame]) -> list:
    """Trägt bei jedem Trade die Rendite der Vergleichsreihe seines Markts ein (`bench_div_pct`), nan ohne Daten."""
    for t in trades:
        kauf = t.entry_day if t.entry_day is not None else t.entry_date
        t.bench_div_pct = rendite(vergleich.get(t.market), kauf, t.exit_day, t.side, t.exit_at_open)
    return trades
