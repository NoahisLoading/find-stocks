"""Risikoklassen pro Aktie und Positionsgröße aus dem Profil."""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import config
from .fees import FeeModel

CLASS_ORDER = ["niedrig", "mittel", "hoch", "sehr hoch"]


def risk_class(atr_pct: float, gap_p95: float | None = None, turnover_eur: float | None = None,
               earnings_soon: bool = False, instrument: str = "aktie") -> str:
    """Einstufung nach Tagesschwankung, Kurslücken, Liquidität, Earnings und Instrument."""
    classes = config.settings()["risk_classes"]
    idx = len(classes) - 1
    for i, c in enumerate(classes):
        if atr_pct <= c["max_atr_pct"]:
            idx = i
            break
    if gap_p95 is not None and gap_p95 > 3.0:
        idx += 1
    if turnover_eur is not None and turnover_eur < 5_000_000:
        idx += 1
    if earnings_soon:
        idx += 1
    if instrument == "knockout":
        idx = max(idx, CLASS_ORDER.index("hoch"))
    return CLASS_ORDER[min(idx, len(CLASS_ORDER) - 1)]


def class_allowed(cls: str, max_class: str) -> bool:
    return CLASS_ORDER.index(cls) <= CLASS_ORDER.index(max_class)


def risk_factor(cls: str) -> float:
    for c in config.settings()["risk_classes"]:
        if c["name"] == cls:
            return float(c["risk_factor"])
    return 0.5


@dataclass
class Sizing:
    ok: bool
    shares: float
    position_value: float
    risk_eur: float
    risk_pct: float
    reason: str = ""


def size_position(capital: float, cash: float, entry_eur: float, stop_eur: float, risk_setting: str,
                  cls: str, fm: FeeModel, gap_buffer_pct: float = 0.0, risk_mult: float = 1.0,
                  max_risk_pct: float | None = None, account_size: float | None = None) -> Sizing:
    """Stückzahl so, dass beim Stop höchstens das eingestellte Risiko verloren geht.

    risk_setting: Prozentzahl als Text (z. B. "1.5") oder "auto" (Risiko nach Risikoklasse).
    gap_buffer_pct: zusätzlicher Abstand für Kurslücken über den Stop hinaus.
    risk_mult: Abschläge (Vol-Spike, Drawdown, Short halbe Größe, Earnings …), multiplikativ.
    max_risk_pct: Obergrenze, z. B. ¼-Kelly aus dem Backtest.
    account_size: Startkapital des Profils für die Kleinkonto-Regel. Ohne Angabe zählt `capital`.
        Grund: Der Depotwert schwankt. Fällt er knapp unter die Grenze, sprang die Mindestgröße sonst um.

    Kernformel: Stück = floor( Kapital × r / (|Einstieg − Stop| + Gap-Puffer) )
    """
    s = config.settings()
    if risk_setting == "auto":
        risk_pct = s["default_risk_pct"] * risk_factor(cls)
    else:
        risk_pct = float(risk_setting)
    risk_pct *= risk_mult
    if max_risk_pct is not None and max_risk_pct > 0:
        risk_pct = min(risk_pct, max_risk_pct)
    risk_eur = capital * risk_pct / 100
    per_share_risk = abs(entry_eur - stop_eur) + entry_eur * gap_buffer_pct / 100
    if per_share_risk <= 0 or entry_eur <= 0:
        return Sizing(False, 0, 0, 0, risk_pct, "Stop ungültig")
    shares = risk_eur / per_share_risk
    small = (account_size if account_size is not None else capital) < s.get("small_account_below", 1000)
    max_pos_pct = 100.0 if small else s["max_position_pct"]
    fee_limit = s.get("small_account_max_fee_pct", 2.0) if small else s["max_fee_pct_of_position"]
    max_value = min(cash, capital * max_pos_pct / 100)
    if shares * entry_eur > max_value:
        shares = max_value / entry_eur
    if not fm.fractional:
        shares = math.floor(shares)
    else:
        shares = math.floor(shares * 1000) / 1000
    value = shares * entry_eur
    if shares <= 0 or value <= 0:
        return Sizing(False, 0, 0, 0, risk_pct, "zu wenig freies Kapital")
    min_pos = fm.min_position(fee_limit)
    if value < min_pos:
        # Kleines Konto: auf die Mindestgröße anheben, wenn das Risiko dann noch vertretbar ist
        bumped = min_pos / entry_eur
        if not fm.fractional:
            bumped = math.ceil(bumped)
        bumped_value = bumped * entry_eur
        bumped_risk = bumped * per_share_risk
        # Abschläge (halbe Größe bei Earnings, Short-Momentum, Vol-Spike …) gelten auch für die Kleinkonto-Grenze.
        # Sonst hebt die Mindestgröße eine halbierte Position wieder auf volle 200 € und der Abschlag verpufft.
        mult = min(1.0, max(0.0, risk_mult))
        max_risk_eur = capital * s.get("max_risk_pct_small_account", 3.0) / 100 * mult
        if mult < 1.0 and min_pos > value / mult + 1e-6:
            return Sizing(False, shares, round(value, 2), round(shares * per_share_risk, 2), risk_pct,
                          f"verkleinerte Größe ({mult:g}×) {value:.0f} € liegt unter der Mindestgröße {min_pos:.0f} €: "
                          "aussetzen statt auf volle Größe anheben")
        if bumped_value <= max_value + 1e-6 and bumped_risk <= max_risk_eur:
            return Sizing(True, round(bumped, 3), round(bumped_value, 2), round(bumped_risk, 2),
                          round(bumped_risk / capital * 100, 2),
                          f"auf Mindestgröße {min_pos:.0f} € angehoben (Risiko {bumped_risk / capital * 100:.1f} %)")
        return Sizing(False, shares, round(value, 2), round(shares * per_share_risk, 2), risk_pct,
                      f"Position {value:.0f} € < {min_pos:.0f} € (Gebühren > {fee_limit:g} %)")
    return Sizing(True, shares, round(value, 2), round(shares * per_share_risk, 2), risk_pct)
