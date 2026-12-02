"""Steuer-Schätzung für Deutschland (Abgeltungssteuer) pro Profil und Kalenderjahr.

- Abgeltungssteuer 25 % + 5,5 % Soli, optional Kirchensteuer 8/9 % (Formel § 32d Abs. 1 EStG:
  Einkommensteuer = e / (4 + k))
- Sparer-Pauschbetrag (Freistellungsauftrag bei diesem Broker, einstellbar)
- Verlusttöpfe: Aktien-Verlusttopf (Aktienverluste nur gegen Aktiengewinne) und allgemeiner
  Topf (z. B. Knock-outs; seit JStG 2024 ohne 20.000-€-Grenze, gegen alle Erträge)
- Verluste im selben Jahr erstatten bereits gezahlte Steuer (macht der Broker automatisch)
- Verlusttöpfe werden ins nächste Jahr vorgetragen, der Freibetrag nicht

Nur eine Schätzung, keine Steuerberatung. Die echte Abrechnung macht der Broker.
Die Aktien-Verlustregel liegt beim BVerfG (2 BvL 3/21): STOCK_LOSS_RESTRICTION abschaltbar.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from . import config

STOCK_LOSS_RESTRICTION = True

# Teilfreistellung nach § 20 InvStG: bei Aktienfonds (mind. 51 % Aktien) sind 30 % der Gewinne steuerfrei,
# entsprechend zählen auch Verluste nur zu 70 %. ETFs und ETPs (z. B. Gold-ETCs) fallen nicht unter die
# Aktien-Verlustverrechnung, ihre Verluste gehen in den allgemeinen Topf (is_stock=False).
FUND_EXEMPTION = {"etf": 0.30}


def taxable_part(pnl: float, instrument: str) -> float:
    """Steuerlich zählender Teil eines realisierten Ergebnisses je Instrument."""
    return pnl * (1 - FUND_EXEMPTION.get(instrument, 0.0))


def combined_rate(church_tax: float = 0.0) -> float:
    """Gesamtbelastung inkl. Soli und Kirchensteuer, z. B. 0.26375 ohne Kirchensteuer."""
    s = config.settings()["tax"]
    k = church_tax
    income_tax = 1 / (4 + k) if k else s["rate"]
    return income_tax * (1 + s["soli"] + k)


@dataclass
class TaxResult:
    tax: float                 # positiv = Steuer, negativ = Erstattung
    taxable: float
    allowance_used: float
    note: str


def _state(conn: sqlite3.Connection, profile: str, year: int, allowance: float) -> dict:
    row = conn.execute("SELECT * FROM tax_state WHERE profile=? AND year=?", (profile, year)).fetchone()
    if row:
        return dict(row)
    prev = conn.execute("SELECT * FROM tax_state WHERE profile=? AND year<? ORDER BY year DESC LIMIT 1",
                        (profile, year)).fetchone()
    st = {"profile": profile, "year": year, "allowance_used": 0.0,
          "stock_loss_pot": prev["stock_loss_pot"] if prev else 0.0,
          "general_loss_pot": prev["general_loss_pot"] if prev else 0.0,
          "tax_paid": 0.0, "taxed_stock_base": 0.0, "taxed_other_base": 0.0}
    conn.execute("INSERT INTO tax_state VALUES (:profile,:year,:allowance_used,:stock_loss_pot,"
                 ":general_loss_pot,:tax_paid,:taxed_stock_base,:taxed_other_base)", st)
    return st


def _save(conn: sqlite3.Connection, st: dict) -> None:
    conn.execute("UPDATE tax_state SET allowance_used=:allowance_used, stock_loss_pot=:stock_loss_pot, "
                 "general_loss_pot=:general_loss_pot, tax_paid=:tax_paid, taxed_stock_base=:taxed_stock_base, "
                 "taxed_other_base=:taxed_other_base WHERE profile=:profile AND year=:year", st)


def apply(st: dict, pnl: float, is_stock: bool, allowance: float, church_tax: float = 0.0) -> TaxResult:
    """Verrechnet einen realisierten Gewinn/Verlust (nach Gebühren) mit dem Jahresstand `st` (wird geändert)."""
    rate = combined_rate(church_tax)
    restricted = is_stock and STOCK_LOSS_RESTRICTION
    if pnl >= 0:
        gain = pnl
        notes = []
        # 1. Verlusttöpfe
        if is_stock and st["stock_loss_pot"] > 0:
            use = min(gain, st["stock_loss_pot"])
            st["stock_loss_pot"] -= use
            gain -= use
            notes.append(f"{use:.2f} € mit Aktien-Verlusttopf verrechnet")
        if gain > 0 and st["general_loss_pot"] > 0:
            use = min(gain, st["general_loss_pot"])
            st["general_loss_pot"] -= use
            gain -= use
            notes.append(f"{use:.2f} € mit allgemeinem Verlusttopf verrechnet")
        # 2. Freibetrag
        free = max(0.0, allowance - st["allowance_used"])
        use_allow = min(gain, free)
        st["allowance_used"] += use_allow
        gain -= use_allow
        if use_allow:
            notes.append(f"{use_allow:.2f} € steuerfrei (Freibetrag)")
        tax = gain * rate
        st["tax_paid"] += tax
        st["taxed_stock_base" if is_stock else "taxed_other_base"] += gain
        return TaxResult(round(tax, 2), round(gain, 2), round(use_allow, 2), "; ".join(notes) or "voll steuerpflichtig")

    loss = -pnl
    refund_base = 0.0
    # Verlust im selben Jahr: zuerst bereits versteuerte Gewinne zurückrechnen
    if restricted:
        refund_base = min(loss, st["taxed_stock_base"])
        st["taxed_stock_base"] -= refund_base
    else:
        take = min(loss, st["taxed_other_base"])
        st["taxed_other_base"] -= take
        refund_base += take
        take2 = min(loss - refund_base, st["taxed_stock_base"])
        st["taxed_stock_base"] -= take2
        refund_base += take2
    rest = loss - refund_base
    refund = refund_base * rate
    st["tax_paid"] -= refund
    if rest > 0:
        # Allgemeine Verluste geben bereits verbrauchten Freibetrag wieder frei (Broker-Logik)
        if not restricted:
            back = min(rest, st["allowance_used"])
            st["allowance_used"] -= back
            rest -= back
        if restricted:
            st["stock_loss_pot"] += rest
        else:
            st["general_loss_pot"] += rest
    pot = "Aktien-Verlusttopf" if restricted else "allgemeiner Verlusttopf"
    note = f"Erstattung {refund:.2f} €" if refund else ""
    if rest > 0:
        note = (note + "; " if note else "") + f"{rest:.2f} € in {pot}"
    return TaxResult(round(-refund, 2), 0.0, 0.0, note or "Verlust verrechnet")


def realize(conn: sqlite3.Connection, profile: dict, year: int, pnl: float, is_stock: bool) -> TaxResult:
    st = _state(conn, profile["name"], year, profile["allowance"])
    res = apply(st, pnl, is_stock, profile["allowance"], profile.get("church_tax", 0.0))
    _save(conn, st)
    conn.commit()
    return res


def estimate(conn: sqlite3.Connection, profile: dict, year: int, pnl: float, is_stock: bool) -> TaxResult:
    """Wie realize, ohne zu speichern (für Vorschau: 'was bleibt nach Steuern?')."""
    st = dict(_state(conn, profile["name"], year, profile["allowance"]))
    return apply(st, pnl, is_stock, profile["allowance"], profile.get("church_tax", 0.0))


def summary(conn: sqlite3.Connection, profile: dict, year: int) -> dict:
    st = _state(conn, profile["name"], year, profile["allowance"])
    conn.commit()
    return {**st, "allowance_left": max(0.0, profile["allowance"] - st["allowance_used"]),
            "rate": combined_rate(profile.get("church_tax", 0.0))}
