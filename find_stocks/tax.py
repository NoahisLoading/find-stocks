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
          "tax_paid": 0.0, "taxed_stock_base": 0.0, "taxed_other_base": 0.0, "allowance_stock": 0.0}
    conn.execute("INSERT INTO tax_state (profile, year, allowance_used, stock_loss_pot, general_loss_pot, tax_paid, "
                 "taxed_stock_base, taxed_other_base, allowance_stock) VALUES (:profile,:year,:allowance_used,"
                 ":stock_loss_pot,:general_loss_pot,:tax_paid,:taxed_stock_base,:taxed_other_base,:allowance_stock)", st)
    return st


def _save(conn: sqlite3.Connection, st: dict) -> None:
    conn.execute("UPDATE tax_state SET allowance_used=:allowance_used, stock_loss_pot=:stock_loss_pot, "
                 "general_loss_pot=:general_loss_pot, tax_paid=:tax_paid, taxed_stock_base=:taxed_stock_base, "
                 "taxed_other_base=:taxed_other_base, allowance_stock=:allowance_stock WHERE profile=:profile AND year=:year", st)


def apply(st: dict, pnl: float, is_stock: bool, allowance: float, church_tax: float = 0.0) -> TaxResult:
    """Verrechnet einen realisierten Gewinn/Verlust (nach Gebühren) mit dem Jahresstand `st` (wird geändert)."""
    rate = combined_rate(church_tax)
    st.setdefault("allowance_stock", 0.0)   # Teil des Freibetrags, den Aktiengewinne belegen
    restricted = is_stock and STOCK_LOSS_RESTRICTION
    if pnl >= 0:
        gain = pnl
        notes = []
        # 1. Verlusttöpfe
        if is_stock and st["stock_loss_pot"] > 0:
            use = min(gain, st["stock_loss_pot"])
            st["stock_loss_pot"] -= use
            gain -= use
            notes.append(f"{_de(use)} € mit Aktien-Verlusttopf verrechnet")
        if gain > 0 and st["general_loss_pot"] > 0:
            use = min(gain, st["general_loss_pot"])
            st["general_loss_pot"] -= use
            gain -= use
            notes.append(f"{_de(use)} € mit allgemeinem Verlusttopf verrechnet")
        # 2. Freibetrag
        free = max(0.0, allowance - st["allowance_used"])
        use_allow = min(gain, free)
        st["allowance_used"] += use_allow
        if is_stock:
            st["allowance_stock"] += use_allow
        gain -= use_allow
        if use_allow:
            notes.append(f"{_de(use_allow)} € steuerfrei (Freibetrag)")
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
    freed = 0.0
    st["tax_paid"] -= refund
    if rest > 0:
        # Verluste geben bereits verbrauchten Freibetrag wieder frei (Broker-Logik): allgemeine Verluste
        # jeden, Aktienverluste nur den Teil, den Aktiengewinne belegt haben (sie werden mit ihnen verrechnet)
        if restricted:
            back = min(rest, st["allowance_stock"])
            st["allowance_stock"] -= back
        else:
            back = min(rest, st["allowance_used"])
            st["allowance_stock"] -= max(0.0, back - (st["allowance_used"] - st["allowance_stock"]))
        st["allowance_used"] -= back
        rest -= back
        if back > 0:
            freed = back
        if restricted:
            st["stock_loss_pot"] += rest
        else:
            st["general_loss_pot"] += rest
    pot = "Aktien-Verlusttopf" if restricted else "allgemeiner Verlusttopf"
    note = f"Erstattung {_de(refund)} €" if refund else ""
    if freed:
        note = (note + "; " if note else "") + f"{_de(freed)} € Freibetrag wieder frei"
    if rest > 0:
        note = (note + "; " if note else "") + f"{_de(rest)} € in {pot}"
    return TaxResult(round(-refund, 2), 0.0, 0.0, note or "Verlust verrechnet")


def realize(conn: sqlite3.Connection, profile: dict, year: int, pnl: float, is_stock: bool,
            *, commit: bool = True) -> TaxResult:
    st = _state(conn, profile["name"], year, profile["allowance"])
    res = apply(st, pnl, is_stock, profile["allowance"], profile.get("church_tax", 0.0))
    _save(conn, st)
    if commit:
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


def set_state(conn: sqlite3.Connection, profile: dict, year: int, **values: float) -> dict:
    """Steuerstand von Hand korrigieren (z. B. Verlusttöpfe aus dem Vorjahr laut Broker-Abrechnung).

    Erlaubt: allowance_used, stock_loss_pot, general_loss_pot, tax_paid. None = unverändert."""
    allowed = {"allowance_used", "stock_loss_pot", "general_loss_pot", "tax_paid"}
    st = _state(conn, profile["name"], year, profile["allowance"])
    for k, v in values.items():
        if k not in allowed or v is None:
            continue
        v = float(v)
        if k != "tax_paid" and v < 0:
            raise ValueError("Freibetrag und Verlusttöpfe dürfen nicht negativ sein")
        st[k] = v
    st["allowance_used"] = min(st["allowance_used"], profile["allowance"])
    st["allowance_stock"] = min(st.get("allowance_stock") or 0.0, st["allowance_used"])
    _save(conn, st)
    conn.commit()
    return summary(conn, profile, year)


def tax_free_room(st: dict, allowance: float) -> dict:
    """Wie viel Gewinn (nach Gebühren) ließe sich jetzt noch ohne Steuer realisieren?

    Aktien: Aktien-Verlusttopf + allgemeiner Topf + Freibetrag. Sonstiges: allgemeiner Topf + Freibetrag.
    ETFs (Teilfreistellung 30 %): der Rahmen reicht für einen um 1/0,7 größeren Gewinn."""
    left = max(0.0, allowance - st["allowance_used"])
    other = st["general_loss_pot"] + left
    return {"aktie": round(st["stock_loss_pot"] + other, 2), "sonstige": round(other, 2),
            "etf": round(other / (1 - FUND_EXEMPTION["etf"]), 2), "allowance_left": round(left, 2)}


def depot_view(st: dict, allowance: float, items: list[dict], church_tax: float = 0.0,
               today: "date | None" = None) -> dict:
    """Steuer-Vorschau für offene Positionen gegen den Jahresstand `st` (wird nicht verändert).

    items: {"ticker", "name", "instrument", "pnl"} mit pnl = Gewinn/Verlust nach Kauf- und Verkaufsgebühr in Euro.
    Je Position: Steuer, wenn nur sie heute verkauft würde. Gesamt: alles heute verkaufen (der Broker
    verrechnet innerhalb eines Jahres alles miteinander, deshalb zuerst Verluste, dann Gewinne)."""
    from datetime import date as _date
    today = today or _date.today()
    rows = []
    for it in items:
        instr = it.get("instrument", "aktie")
        is_stock = instr == "aktie"
        taxable = taxable_part(it["pnl"], instr)
        r = apply(dict(st), taxable, is_stock, allowance, church_tax)
        note = r.note
        if instr in FUND_EXEMPTION and it["pnl"]:
            note = f"{FUND_EXEMPTION[instr] * 100:.0f} % Teilfreistellung; " + note
        rows.append({**it, "is_stock": is_stock, "taxable": round(taxable, 2), "tax": r.tax,
                     "net": round(it["pnl"] - r.tax, 2), "note": note})
    sim = dict(st)
    total_tax = 0.0
    for row in sorted(rows, key=lambda x: x["taxable"]):
        total_tax += apply(sim, row["taxable"], row["is_stock"], allowance, church_tax).tax
    pnl = sum(r["pnl"] for r in rows)
    room = tax_free_room(st, allowance)

    hints = []
    gains = [r for r in rows if r["pnl"] > 0]
    year_end = today.month == 12
    if room["allowance_left"] > 0 and year_end:
        fit = [r["ticker"] for r in gains if r["tax"] <= 0]
        hints.append(f"Freibetrag: {_de(room['allowance_left'])} € übrig, er verfällt am 31.12. "
                     + (f"Einzeln steuerfrei verkaufen ginge jetzt bei {', '.join(fit)}. " if fit else "")
                     + "Wer weiter dabeibleiben will, kann verkaufen und neu kaufen: Der höhere Einstand senkt "
                       "die Steuer später, kostet aber Gebühren und Spread.")
    losers = [r for r in rows if r["tax"] < 0]
    if losers and st["tax_paid"] > 0:
        best = min(losers, key=lambda x: x["tax"])
        hints.append(f"Dieses Jahr hast du {_de(st['tax_paid'])} € Steuer gezahlt. Ein Verkauf mit Verlust bringt sie "
                     f"teilweise zurück, z. B. {best['ticker']}: etwa {_de(-best['tax'])} € Erstattung.")
    if st["stock_loss_pot"] > 0:
        hints.append(f"Im Aktien-Verlusttopf liegen {_de(st['stock_loss_pot'])} €. Sie zählen nur gegen Gewinne "
                     "aus Einzelaktien, nicht gegen ETFs oder Dividenden, und werden ins nächste Jahr vorgetragen.")
    if year_end and today.day <= 15:
        hints.append("Hast du ein zweites Depot? Bis 15.12. beim Broker eine Verlustbescheinigung beantragen, dann "
                     "lassen sich Verluste dort mit Gewinnen hier in der Steuererklärung verrechnen.")
    return {"positions": rows, "pnl": round(pnl, 2), "tax_all": round(total_tax, 2),
            "net_all": round(pnl - total_tax, 2), "room": room, "hints": hints}


def _de(v: float) -> str:
    return f"{v:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")
