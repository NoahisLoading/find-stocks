"""Verlauf einer Anlage und ETF-Sparplan als Vergleichsmaßstab.

Jede Anlage liefert dasselbe: `Verlauf` mit Vermögen nach Steuern je Monat. So stehen ETF, Immobilie und
später weitere Bereiche nach denselben Regeln nebeneinander.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .. import tax


@dataclass
class Verlauf:
    name: str
    monate: list[float] = field(default_factory=list)   # Vermögen nach Steuern am Ende jedes Monats
    eingezahlt: float = 0.0

    def nach_jahren(self, jahre: int) -> float:
        i = jahre * 12 - 1
        return self.monate[min(i, len(self.monate) - 1)] if self.monate else 0.0


def etf_sparplan(start: float, monatlich: list[float], rendite_pa: float, church_tax: float = 0.0,
                 freibetrag: float = 1000.0, name: str = "ETF-Sparplan") -> Verlauf:
    """Startbetrag plus Monatsbeträge (eine Zahl je Monat) bei konstanter Rendite p. a.

    Vermögen nach Steuern = Wert minus Steuer, die bei Verkauf in diesem Monat fiele
    (Abgeltungssteuer mit 30 % Teilfreistellung, ein Freibetrag, keine Vorabpauschale). Das ist eine
    Schätzung, keine Steuerberatung."""
    r = (1 + rendite_pa) ** (1 / 12) - 1
    wert, kosten = start, start
    v = Verlauf(name, eingezahlt=start + sum(monatlich))
    for m in monatlich:
        wert = wert * (1 + r) + m
        kosten += m
        gewinn = wert - kosten
        steuer = max(tax.taxable_part(gewinn, "etf") - freibetrag, 0.0) * tax.combined_rate(church_tax)
        v.monate.append(wert - steuer)
    return v
