"""Depot-Regeln: welche Rolle eine Position spielt und was daraus folgt (Regelwerk, siehe README).

Rollen
- trade      Einzelwert mit Stop (Satellit). Zählt für Limits, Risiko und Signale.
- kern       breiter Fonds/ETF ohne Stop (Sparplan, Saveback). Langfristig, kein Stop, zählt nicht für
             Trading-Limits. Stops auf breite Indizes kosten eher Rendite (Kaminski/Lo 2014: Nutzen nur bei Trends).
- hebel      Hebel-/Faktorprodukt mit täglichem Reset. Verliert in Seitwärtsphasen durch Volatilität
             (Drag ≈ −½·L·(L−1)·σ²·T), daher nur kurz halten und immer mit Stop (CFA FAJ 2020).
- ohne_stop  Einzelaktie ohne Stop: kein Schutz, zählt als Trading-Position.
- restposten Wert so klein, dass der Verkauf mehr als 10 % kostet (TR: unter 10 €). Liegen lassen,
             kein Verkaufs- oder Stop-Alarm, zählt nirgends mit. Höchstverlust = Restwert.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import config
from .fees import FeeModel

ROLE_TEXT = {
    "trade": "Trade (mit Stop)",
    "kern": "Langfristig gehalten (Kern, kein Stop)",
    "hebel": "Hebelprodukt",
    "ohne_stop": "Einzelwert ohne Stop",
    "restposten": "Restposten",
}
# Rollen, die für Positionszahl, Sektor-/Länderlimit und Trading-Kapital zählen
TRADING_ROLES = {"trade", "hebel", "ohne_stop"}

# Hebel-ETPs und Hebelzertifikate. Bewusst eng: "Daily Journal", "Bear Creek Mining", "Ultra Clean" oder
# "Short Treasury" sind keine Hebelprodukte.
_LEV = re.compile(r"(\b[2-9]x\b|\bx[2-9]\b|\(-?[2-9]x\)|\bleveraged?\b|\bultra(pro|short)\b|"
                  r"\bproshares\b.*\b(ultra|short)\b|\bdirexion\b.*\b(bull|bear)\b|"
                  r"\bdaily\b.*\b(bull|bear|inverse)\b|\b(bull|bear)\b.*\bdaily\b|"
                  r"\bknock[- ]?out\b|\bturbo\b.*\b(long|short|call|put|open[- ]end)\b|\bmini[- ]?future\b|"
                  r"\bfaktor[- ]?(zertifikat|optionsschein)?\b.*\b(long|short)\b|\b(long|short)\b.*\bfaktor\b)",
                  re.I)
# Emittenten von Hebel-ETPs: nur bei ihnen zählt ein Kürzel mit führender Hebelzahl ("3GOL", "3LUS", "2NVD")
_LEV_ISSUER = re.compile(r"(wisdomtree|leverage shares|graniteshares|\betp\b|\betc\b|\betn\b)", re.I)
_FUND = re.compile(r"(\betf\b|\betc\b|\bucits\b|ishares|vanguard|xtrackers|amundi|spdr|lyxor|invesco|"
                   r"wisdomtree|msci|ftse|s&p 500|stoxx|\bindex\b)", re.I)


# ETC, ETN, ETP: Schuldverschreibungen, keine Fonds (keine Teilfreistellung, Verluste in den allgemeinen Topf)
_ETC = re.compile(r"(\bet[cnp]s?\b|xetra[- ]gold|euwax gold)", re.I)


def is_leveraged(ticker: str, name: str | None) -> bool:
    txt = name or ""
    if _LEV.search(txt):
        return True
    # "3GOL", "3LUS", "2NVD": Kürzel mit führender Hebelzahl (WisdomTree/GraniteShares/Leverage Shares). Nur ohne
    # Namen oder bei einem ETP-Emittenten, sonst trifft es Aktien wie 8TRA.DE (Traton) oder 3IN.L (3i Infrastructure).
    lead = bool(re.match(r"^[2-9][A-Z]{2,5}(\.[A-Z]{1,3})?$", ticker))
    return lead and (not txt.strip() or bool(_LEV_ISSUER.search(txt)))


def is_fund(ticker: str, name: str | None, instrument: str = "aktie") -> bool:
    if instrument in ("etf", "etc", "etp"):
        return True
    if ticker in {e["ticker"] for e in config.settings().get("savings", {}).get("etfs", [])}:
        return True
    return bool(_FUND.search(name or ""))


def is_etc(name: str | None, asset_type: str | None = None) -> bool:
    """ETC/ETN/ETP laut Name oder Wertpapierart (z. B. "WisdomTree Physical Gold ETC")."""
    return bool(_ETC.search(name or "")) or bool(_ETC.search(asset_type or ""))


def instrument_of(ticker: str, name: str | None, asset_class: str | None = None,
                  asset_type: str | None = None) -> str:
    """Instrument für Steuer und Depot: "etc" (ETC/ETN/ETP), "etf" (Fonds) oder "aktie"."""
    if is_etc(name, asset_type):
        return "etc"
    if asset_class == "FUND" or is_fund(ticker, name):
        return "etf"
    return "aktie"


def dust_limit_eur(fm: FeeModel) -> float:
    """Unter diesem Wert kostet der Verkauf mehr als `dust_fee_pct` (10 %) der Position."""
    pct = float(config.settings().get("rules", {}).get("dust_fee_pct", 10.0))
    fee = fm.order_fee(0.0)
    return fee / (pct / 100) if fee > 0 else 0.0


@dataclass
class Role:
    role: str
    label: str
    notes: list[str]


def classify(pos: dict, name: str | None, value_eur: float, fm: FeeModel) -> Role:
    r = config.settings().get("rules", {})
    lev = is_leveraged(pos["ticker"], name)
    notes: list[str] = []
    dust = dust_limit_eur(fm)
    if value_eur is not None and value_eur == value_eur and 0 <= value_eur < dust:
        fee = fm.order_fee(value_eur)
        notes.append(f"Restposten {value_eur:.2f} €: Verkauf kostet {fee:.2f} € "
                     f"({fee / value_eur * 100 if value_eur else 100:.0f} % des Werts). Liegen lassen, "
                     f"mehr als {value_eur:.2f} € kann nicht verloren gehen.".replace(".", ","))
        return Role("restposten", ROLE_TEXT["restposten"], notes)
    if lev:
        days = int(r.get("leveraged_max_days", 20))
        notes.append("Hebelprodukt mit täglichem Reset: verliert in Seitwärtsphasen Wert, auch wenn der Basiswert "
                     "gleich bleibt. Nur kurz halten.")
        if pos.get("stop") is None:
            notes.append("Kein Stop hinterlegt: Hebelprodukte immer mit Stop halten.")
        held = _days_held(pos)
        if held is not None and held > days * 1.45:   # Handelstage -> Kalendertage
            notes.append(f"Seit {held} Tagen gehalten (Richtwert höchstens {days} Handelstage): Verkauf prüfen.")
        return Role("hebel", ROLE_TEXT["hebel"], notes)
    if pos.get("stop") is None:
        if is_fund(pos["ticker"], name, pos.get("instrument", "aktie")):
            return Role("kern", ROLE_TEXT["kern"], notes)
        notes.append("Einzelaktie ohne Stop: Verlust nicht begrenzt. Stop setzen oder bewusst als Langfristwert führen.")
        return Role("ohne_stop", ROLE_TEXT["ohne_stop"], notes)
    return Role("trade", ROLE_TEXT["trade"], notes)


def _days_held(pos: dict) -> int | None:
    from datetime import date
    try:
        return (date.today() - date.fromisoformat(str(pos["entry_date"])[:10])).days
    except (KeyError, ValueError):
        return None


@dataclass
class Split:
    trading: list[dict]          # Positionen, die für Limits zählen
    roles: dict[int, Role]       # Position-ID -> Rolle
    values: dict[int, float]     # Position-ID -> Wert in EUR
    core_eur: float
    dust_eur: float
    trading_eur: float           # Wert der Trading-Positionen

    def trading_equity(self, cash: float) -> float:
        """Kapital für Trades: Cash + Trading-Positionen (Kern und Restposten zählen nicht)."""
        return cash + self.trading_eur


def split(positions: list[dict], values: dict[int, float], names: dict[str, str | None], fm: FeeModel) -> Split:
    roles: dict[int, Role] = {}
    trading, core, dust, tr_val = [], 0.0, 0.0, 0.0
    for p in positions:
        v = values.get(p["id"], 0.0)
        ro = classify(p, names.get(p["ticker"]), v, fm)
        roles[p["id"]] = ro
        if ro.role == "kern":
            core += v
        elif ro.role == "restposten":
            dust += v
        else:
            trading.append(p)
            tr_val += v
    return Split(trading, roles, values, core, dust, tr_val)


def core_hint(core_eur: float, equity: float) -> str | None:
    """Empfehlung Kern/Satellit (Daumenregel 70–80 % Kern, justETF). Nur Hinweis, keine Sperre."""
    r = config.settings().get("rules", {})
    target = float(r.get("core_target_pct", 70.0))
    if equity <= 0:
        return None
    share = core_eur / equity * 100
    if share + 1e-9 >= target:
        return None
    return (f"Kern (breite ETFs) {share:.0f} % des Depots. Faustregel: {target:.0f}–80 % Kern, Einzelaktien nur mit "
            f"dem Rest. Neues Geld zuerst in den Sparplan, bis das passt.")
