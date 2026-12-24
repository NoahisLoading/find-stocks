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
# Renten- und Geldmarktfonds (nur geprüft, wenn der Wert ein Fonds ist): sonstiger Fonds nach § 20 InvStG, 0 %
# Teilfreistellung. "Treasury Wine Estates" oder "Corporate Office Properties" sind Aktien und bleiben Aktien.
_BOND = re.compile(r"(\bbonds?\b|anleihe|\btreasur(y|ies)\b|\bgovt\b|\bgovernment\b|\baggregate\b|\bcorporate\b|"
                   r"money[- ]market|geldmarkt|\bovernight\b|€str|\bestr\b|rate[- ]swap|floating[- ]rate)", re.I)
# Eindeutige Fondsnamen für Käufe ohne Angabe ("Aktie"): "MSCI Inc." oder "Invesco Ltd" sind Aktien
_FUND_STRICT = re.compile(r"(\betf\b|\bucits\b)", re.I)

# Instrumente, die steuerlich Investmentfonds sind (Teilfreistellung je Art, tax.FUND_EXEMPTION):
# "etf" = Aktien-ETF (30 %), "fonds" = sonstiger Fonds wie Renten- oder Geldmarkt-ETF (0 %). Für Kern, Kosten,
# TER und Vorabpauschale zählen beide als ETF.
FUND_INSTRUMENTS = ("etf", "fonds")
_ONLY_INSTRUMENT = object()


def is_fund_instrument(instrument: str | None) -> bool:
    """Ist das Instrument steuerlich ein Investmentfonds ("etf" oder "fonds")? ETCs sind keine Fonds."""
    return instrument in FUND_INSTRUMENTS


def zur_basis(instrument: str | None, ticker: str, name: str | None = None) -> bool:
    """Zählt eine Position in der Aufteilung zur ETF-Basis? Fonds und ETFs ja, Gold und andere ETCs auch, solange sie
    nicht gehebelt sind. Für die Steuer bleibt ein ETC kein Fonds (is_fund_instrument)."""
    return is_fund_instrument(instrument) or (instrument == "etc" and not is_leveraged(ticker, name))


def is_bond_fund(name: str | None) -> bool:
    """Renten-/Geldmarktfonds laut Name (nur sinnvoll, wenn der Wert ein Fonds ist)."""
    return bool(_BOND.search(name or ""))


def is_leveraged(ticker: str, name: str | None) -> bool:
    txt = name or ""
    if _LEV.search(txt):
        return True
    # "3GOL", "3LUS", "2NVD": Kürzel mit führender Hebelzahl (WisdomTree/GraniteShares/Leverage Shares). Nur ohne
    # Namen oder bei einem ETP-Emittenten, sonst trifft es Aktien wie 8TRA.DE (Traton) oder 3IN.L (3i Infrastructure).
    # Xetra-Gold heißt 4GLD.DE: Die 4 gehört zum Kürzel und ist kein Hebel.
    lead = bool(re.match(r"^[2-9][A-Z]{2,5}(\.[A-Z]{1,3})?$", ticker)) and ticker.split(".")[0] != "4GLD"
    return lead and (not txt.strip() or bool(_LEV_ISSUER.search(txt)))


def is_fund(ticker: str, name=_ONLY_INSTRUMENT, instrument: str = "aktie") -> bool:
    """Fonds/ETF/ETC laut Instrument, Sparplan-Liste oder Name (Rolle "kern").

    Kurzform `is_fund(instrument)`: nur das Instrument prüfen, True für "etf" und "fonds" (wie is_fund_instrument)."""
    if name is _ONLY_INSTRUMENT:
        return is_fund_instrument(ticker)
    if instrument in ("etf", "fonds", "etc", "etp"):
        return True
    if ticker in {e["ticker"] for e in config.settings().get("savings", {}).get("etfs", [])}:
        return True
    return bool(_FUND.search(name or ""))


def is_etc(name: str | None, asset_type: str | None = None) -> bool:
    """ETC/ETN/ETP laut Name oder Wertpapierart (z. B. "WisdomTree Physical Gold ETC")."""
    return bool(_ETC.search(name or "")) or bool(_ETC.search(asset_type or ""))


def instrument_of(ticker: str, name: str | None, asset_class: str | None = None,
                  asset_type: str | None = None) -> str:
    """Instrument für Steuer und Depot: "etc" (ETC/ETN/ETP), "fonds" (Renten-/Geldmarktfonds), "etf" (Aktienfonds)
    oder "aktie"."""
    if is_etc(name, asset_type):
        return "etc"
    if asset_class == "FUND" or is_fund(ticker, name):
        return "fonds" if is_bond_fund(name) else "etf"
    return "aktie"


def _savings_tickers() -> set[str]:
    return {e["ticker"] for e in config.settings().get("savings", {}).get("etfs", [])}


def refine_instrument(conn, ticker: str, instrument: str, name: str | None = None) -> str:
    """Instrument beim Kauf aus dem Namen in `securities` nachschärfen (portfolio.buy).

    "aktie" mit Sparplan-Ticker oder eindeutigem Fondsnamen (ETF, UCITS) -> "etf"; ETC/ETN/ETP -> "etc";
    Renten-/Geldmarkt-ETF -> "fonds". Ohne Namen bleibt es beim angegebenen Instrument (außer Sparplan-Liste)."""
    if instrument not in ("aktie", "etf"):
        return instrument
    if name is None:
        try:
            row = conn.execute("SELECT name FROM securities WHERE ticker=?", (ticker,)).fetchone()
            name = row[0] if row else None
        except Exception:  # noqa: BLE001  (keine Tabelle: Angabe bleibt)
            name = None
    if instrument == "aktie" and (ticker in _savings_tickers() or _FUND_STRICT.search(name or "")):
        instrument = "etf"   # Aktien-ETF: steuerlich ein Fonds (Teilfreistellung, allgemeiner Verlusttopf)
    if is_etc(name):
        return "etc"         # ETC/ETN/ETP: kein Fonds, keine Teilfreistellung, allgemeiner Verlusttopf
    if instrument == "etf" and is_bond_fund(name):
        return "fonds"       # Renten-/Geldmarkt-ETF: sonstiger Fonds, 0 % Teilfreistellung
    return instrument


MIGRATION_INSTRUMENTS = "migration:instrument_fonds_etc"


def migrate_instruments(conn, force: bool = False) -> list[dict]:
    """Einmalig: offene Positionen (und ihre Trades) mit "etf"/"aktie" anhand des Namens in `securities` auf
    "etc", "fonds" oder "etf" umstellen (refine_instrument). Idempotent; merkt sich den Lauf in data_versions.
    Liefert die Änderungen [{profile, ticker, position_id, old, new}] und schreibt sie ins Log."""
    import logging

    from . import sql
    log = logging.getLogger(__name__)
    have = set(sql.tables(conn))
    if not {"positions", "securities"} <= have:
        return []
    if not force and "data_versions" in have and conn.execute(
            "SELECT 1 FROM data_versions WHERE name=?", (MIGRATION_INSTRUMENTS,)).fetchone():
        return []
    rows = conn.execute("SELECT p.id, p.profile, p.ticker, p.instrument, s.name FROM positions p "
                        "JOIN securities s ON s.ticker = p.ticker "
                        "WHERE p.open=1 AND p.instrument IN ('aktie','etf') AND s.name IS NOT NULL").fetchall()
    changes = []
    for r in rows:
        new = refine_instrument(conn, r[2], r[3], name=r[4])
        if new == r[3]:
            continue
        conn.execute("UPDATE positions SET instrument=? WHERE id=?", (new, r[0]))
        conn.execute("UPDATE trades SET instrument=? WHERE position_id=? AND instrument=?", (new, r[0], r[3]))
        changes.append({"profile": r[1], "ticker": r[2], "position_id": r[0], "old": r[3], "new": new})
        log.info("Instrument umgestellt: %s %s (Position %s) %s -> %s", r[1], r[2], r[0], r[3], new)
    # Merker ohne den Zähler zu erhöhen (sonst hielten Zwischenspeicher alle Daten für geändert)
    conn.execute(sql.VERSIONS_SCHEMA)
    seq = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM data_versions").fetchone()[0]
    sql.upsert(conn, "data_versions", (MIGRATION_INSTRUMENTS, seq))
    conn.commit()
    return changes


def position_value_eur(side: str, shares: float, entry_eur: float, px_eur: float | None) -> float:
    """Heutiger Wert einer Position in Euro. Long: Stück × Kurs. Short (über Zertifikat, vereinfacht wie beim
    Verkauf): Einsatz + Ergebnis = Stück × (Einstand + (Einstand − Kurs)), nicht unter 0. Ohne Kurs: Einstand."""
    if px_eur is None or not px_eur == px_eur:
        px_eur = entry_eur
    if side == "long":
        return shares * px_eur
    return max(0.0, shares * (2 * entry_eur - px_eur))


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
    return (f"ETF-Basis (breite ETFs) {share:.0f} % des Depots. Faustregel: {target:.0f}–80 % ETF-Basis, Einzelaktien nur mit "
            f"dem Rest. Neues Geld zuerst in den Sparplan, bis das passt.")
