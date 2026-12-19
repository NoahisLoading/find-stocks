"""Ziele und Sparplan: aus Zielbetrag, Dauer oder Sparrate das jeweils Fehlende rechnen. Reine Rechnung.

Das Ziel ist ein Vermögen nach Steuern (ETF-Sparplan wie in vergleich.py, konstante Rendite). Optional
steigt die Sparrate jedes Jahr (Dynamik) und das Ziel wird in heutiger Kaufkraft gemeint (Inflation).
Eine Rendite von 6 % ist eine Annahme, kein Versprechen: darum rechnet jede Antwort auch mit 2 Punkten weniger.
"""
from __future__ import annotations

from . import vergleich

MAX_JAHRE = 60


def _raten(rate: float, monate: int, dynamik: float) -> list[float]:
    return [rate * (1 + dynamik) ** (m // 12) for m in range(monate)]


def _verlauf(start: float, rate: float, rendite: float, monate: int, dynamik: float, church: float,
             freibetrag: float) -> vergleich.Verlauf:
    return vergleich.etf_sparplan(start, _raten(rate, monate, dynamik), rendite, church, freibetrag)


def ziel_nominal(ziel: float, jahre: float, inflation: float) -> float:
    return ziel * (1 + inflation) ** jahre


def rate_fuer_ziel(ziel: float, start: float, rendite: float, jahre: int, dynamik: float = 0.0,
                   inflation: float = 0.0, church: float = 0.0, freibetrag: float = 1000.0) -> float:
    """Monatliche Anfangs-Sparrate, mit der das Ziel nach `jahre` Jahren erreicht wird (Vermögen nach Steuern)."""
    if ziel <= 0 or jahre <= 0 or start < 0:
        raise ValueError("Ziel und Dauer müssen positiv sein")
    ziel_n, n = ziel_nominal(ziel, jahre, inflation), jahre * 12
    if _verlauf(start, 0.0, rendite, n, dynamik, church, freibetrag).monate[-1] >= ziel_n:
        return 0.0
    lo, hi = 0.0, max(ziel_n / n, 1.0)
    while _verlauf(start, hi, rendite, n, dynamik, church, freibetrag).monate[-1] < ziel_n:
        hi *= 2
        if hi > 1e9:
            raise ValueError("Das Ziel ist mit dieser Annahme nicht erreichbar")
    for _ in range(50):
        mid = (lo + hi) / 2
        if _verlauf(start, mid, rendite, n, dynamik, church, freibetrag).monate[-1] >= ziel_n:
            hi = mid
        else:
            lo = mid
    return hi


def dauer_fuer_ziel(ziel: float, start: float, rate: float, rendite: float, dynamik: float = 0.0,
                    inflation: float = 0.0, church: float = 0.0, freibetrag: float = 1000.0) -> int | None:
    """Monate bis zum Ziel bei fester Anfangsrate, None wenn es in 60 Jahren nicht erreicht wird."""
    if ziel <= 0 or rate < 0 or start < 0:
        raise ValueError("Ziel muss positiv sein, Rate darf nicht negativ sein")
    v = _verlauf(start, rate, rendite, MAX_JAHRE * 12, dynamik, church, freibetrag)
    for m, wert in enumerate(v.monate, 1):
        if wert >= ziel_nominal(ziel, m / 12, inflation):
            return m
    return None


def eingezahlt(start: float, rate: float, monate: int, dynamik: float) -> float:
    return start + sum(_raten(rate, monate, dynamik))
