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


def min_position_eur(fm: FeeModel, account_size: float) -> float:
    """Kleinste sinnvolle Position: Kauf + Verkauf kosten höchstens 1 % (unter 1.000 € Konto: 2 %)."""
    s = config.settings()
    small = account_size < s.get("small_account_below", 1000)
    return fm.min_position(s.get("small_account_max_fee_pct", 2.0) if small else s["max_fee_pct_of_position"])


def auto_risk_pct(equity: float, fm: FeeModel, account_size: float | None = None) -> float:
    """Risiko je Trade bei Einstellung "auto", skaliert mit der Depotgröße.

    Die Gebühr soll höchstens fee_vs_risk_warn_pct (10 %) des Risikos fressen (Recherche, Kap. 6):
    R_min = Roundtrip-Gebühr der Mindestposition / 10 %  (TR: 2 € / 10 % = 20 €).
    r = R_min / Depot, mindestens default_risk_pct (1 %), höchstens auto_risk_max_pct (2 %, Klasse offensiv).
    Ergebnis: 1.000 € -> 2 %, 1.500 € -> 1,33 %, ab 2.000 € -> 1 %.
    """
    s = config.settings()
    base = float(s["default_risk_pct"])
    top = float(s.get("auto_risk_max_pct", 2.0))
    if equity <= 0:
        return base
    p_min = min_position_eur(fm, account_size if account_size is not None else equity)
    r_min_eur = fm.round_trip(p_min) / (float(s.get("fee_vs_risk_warn_pct", 10.0)) / 100)
    return float(min(top, max(base, r_min_eur / equity * 100)))


def open_risk_pct(risk_setting: str, equity: float, fm: FeeModel, account_size: float | None = None) -> float:
    """Gesamtrisiko aller offenen Positionen in % (vor Marktlage-Faktor).

    Feste Einstellung: Klasse aus der Recherche (<=0,5 % -> 4 %, <=1 % -> 6 %, darüber 8 %).
    "auto": gleitend zwischen ausgewogen (6 % bei r = 1 %) und offensiv (8 % bei r = 2 %).
    """
    s = config.settings()
    caps = s["max_open_risk_pct"]
    if risk_setting == "auto":
        base = float(s["default_risk_pct"])
        top = float(s.get("auto_risk_max_pct", 2.0))
        r = auto_risk_pct(equity, fm, account_size)
        t = 0.0 if top <= base else (r - base) / (top - base)
        return float(caps["balanced"] + (caps["offensive"] - caps["balanced"]) * min(1.0, max(0.0, t)))
    try:
        r = float(risk_setting)
    except (TypeError, ValueError):
        r = float(s["default_risk_pct"])
    return float(caps["conservative"] if r <= 0.5 else caps["balanced"] if r <= 1.0 else caps["offensive"])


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

    risk_setting: Prozentzahl als Text (z. B. "1.5") oder "auto" (Risiko nach Depotgröße und Risikoklasse).
    gap_buffer_pct: zusätzlicher Abstand für Kurslücken über den Stop hinaus.
    risk_mult: Abschläge (Vol-Spike, Drawdown, Short halbe Größe, Earnings …), multiplikativ.
    max_risk_pct: Obergrenze, z. B. ¼-Kelly aus dem Backtest.
    account_size: Startkapital des Profils für die Kleinkonto-Regel. Ohne Angabe zählt `capital`.
        Grund: Der Depotwert schwankt. Fällt er knapp unter die Grenze, sprang die Mindestgröße sonst um.

    Kernformel: Stück = floor( Kapital × r / (|Einstieg − Stop| + Gap-Puffer) )
    """
    s = config.settings()
    acct = account_size if account_size is not None else capital
    if risk_setting == "auto":
        risk_pct = auto_risk_pct(capital, fm, acct) * risk_factor(cls)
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
    small = acct < s.get("small_account_below", 1000)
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
    if max_value <= 0:
        return Sizing(False, 0, 0, 0, risk_pct, "zu wenig freies Kapital")
    if not fm.fractional and max_value < entry_eur:
        return Sizing(False, 0, 0, 0, risk_pct,
                      f"1 Aktie kostet {entry_eur:.0f} €, frei sind nur {max_value:.0f} € (nur ganze Stücke)")
    # shares == 0 heißt hier: ganze Stücke und das Risiko reicht nicht für eins -> Mindestgröße unten prüfen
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
                          f"{'halbe' if mult == 0.5 else f'{mult:g}×'} Größe {value:.0f} € < Mindestgröße {min_pos:.0f} €: aussetzen")
        if bumped_value <= max_value + 1e-6 and bumped_risk <= max_risk_eur:
            return Sizing(True, round(bumped, 3), round(bumped_value, 2), round(bumped_risk, 2),
                          round(bumped_risk / capital * 100, 2),
                          f"auf Mindestgröße {min_pos:.0f} € angehoben (Risiko {bumped_risk / capital * 100:.1f} %)")
        if bumped_value > max_value + 1e-6:
            why = (f"Position {value:.0f} € < {min_pos:.0f} € (Gebühren > {fee_limit:g} %), "
                   f"für {min_pos:.0f} € fehlt freies Kapital")
        else:
            why = (f"Stop zu weit fürs Depot: Mindestposition {min_pos:.0f} € hätte {bumped_risk:.0f} € Risiko "
                   f"({bumped_risk / capital * 100:.1f} % > {max_risk_eur / capital * 100:.1f} %)")
        return Sizing(False, shares, round(value, 2), round(shares * per_share_risk, 2), risk_pct, why)
    return Sizing(True, shares, round(value, 2), round(shares * per_share_risk, 2), risk_pct)
