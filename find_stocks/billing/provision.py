"""Creator-Provisionen und Empfehlungs-Guthaben aus bezahlten Stripe-Rechnungen.

Rechenregeln (Konfigurationsplan, Abschnitt Creator-Codes):
- zählt nur, was in den ersten 12 Monaten des Abos bezahlt wurde
- erst 14 Tage nach Zahlung (Widerrufsfrist), nicht erstattet, nicht angefochten
- Provision vom Netto-Betrag (ohne Umsatzsteuer), Satz je Creator
- je Creator unter 25 € nichts auszahlen; die Rechnungen kommen im nächsten Lauf wieder
- jede Rechnung wird höchstens einmal bezahlt (Tabelle billing_provisionen)
Das Skript überweist nichts. Es liefert eine Liste für Noah und die Buchhaltung.
"""
from __future__ import annotations

import csv
import io
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from . import katalog as k
from .speicher import ensure_schema
from .stripe_api import Stripe


@dataclass(frozen=True)
class Rechnung:
    id: str
    kunde: str
    creator: str | None
    geworben_von: str | None
    bezahlt_am: datetime
    abo_start: datetime
    netto: int            # Cent ohne Umsatzsteuer
    erstattet: int = 0    # Cent
    angefochten: bool = False


@dataclass(frozen=True)
class Posten:
    rechnung: str
    creator: str
    netto: int
    provision: int


def _monate_spaeter(d: datetime, monate: int) -> datetime:
    m = d.month - 1 + monate
    jahr, monat = d.year + m // 12, m % 12 + 1
    tag = min(d.day, [31, 29 if jahr % 4 == 0 and (jahr % 100 or jahr % 400 == 0) else 28, 31, 30, 31, 30, 31, 31,
                      30, 31, 30, 31][monat - 1])
    return d.replace(year=jahr, month=monat, day=tag)


def zaehlt(r: Rechnung, stichtag: datetime) -> bool:
    return (r.netto > 0 and not r.angefochten and r.erstattet == 0
            and r.bezahlt_am <= stichtag - timedelta(days=k.WIDERRUF_TAGE)
            and r.bezahlt_am < _monate_spaeter(r.abo_start, k.PROVISION_MONATE))


def provisionen(rechnungen: list[Rechnung], saetze: dict[str, float], bereits: set[str],
                stichtag: datetime) -> tuple[list[Posten], dict[str, int], dict[str, int]]:
    """Reine Rechnung: (Posten zur Auszahlung, Summe je Creator, vorgetragen je Creator)."""
    je: dict[str, list[Posten]] = {}
    for r in rechnungen:
        if not r.creator or r.id in bereits or r.creator not in saetze or not zaehlt(r, stichtag):
            continue
        betrag = int((Decimal(r.netto) * Decimal(str(saetze[r.creator]))).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        je.setdefault(r.creator, []).append(Posten(r.id, r.creator, r.netto, betrag))
    auszahlen, summen, vortrag = [], {}, {}
    for creator, posten in sorted(je.items()):
        s = sum(p.provision for p in posten)
        if s < k.PROVISION_MINDESTAUSZAHLUNG:
            vortrag[creator] = s
        else:
            auszahlen += posten
            summen[creator] = s
    return auszahlen, summen, vortrag


def empfehlungen(rechnungen: list[Rechnung], bereits_geworbene: set[str], guthaben_je_werber: dict[str, int],
                 monatsbetrag: dict[str, int], stichtag: datetime) -> list[tuple[str, str, str, int]]:
    """Welche Werber jetzt ein Monats-Guthaben bekommen: (rechnung, werber, geworbener, cent).

    Je Geworbenem nur einmal (seine erste zählende Rechnung), je Werber höchstens 12 im Jahr.
    """
    out = []
    gezaehlt = dict(guthaben_je_werber)
    gesehen = set(bereits_geworbene)
    for r in sorted(rechnungen, key=lambda r: r.bezahlt_am):
        w = r.geworben_von
        if not w or r.kunde in gesehen or not zaehlt(r, stichtag) or w not in monatsbetrag:
            continue
        if gezaehlt.get(w, 0) >= k.EMPFEHLUNG_GUTHABEN_MAX_JE_JAHR:
            continue
        out.append((r.id, w, r.kunde, monatsbetrag[w]))
        gezaehlt[w] = gezaehlt.get(w, 0) + 1
        gesehen.add(r.kunde)
    return out


# ------------------------------------------------------------------ Stripe lesen

def _ts(v: int | None) -> datetime:
    return datetime.fromtimestamp(v or 0, timezone.utc)


def rechnung_aus_stripe(stripe: Stripe, inv: dict, abo_cache: dict[str, dict]) -> Rechnung | None:
    """Stripe-Rechnung (API 2026) in eine Rechnung für die Provision umwandeln."""
    details = ((inv.get("parent") or {}).get("subscription_details") or {})
    abo_id = details.get("subscription")
    if not abo_id or not inv.get("amount_paid"):
        return None
    if abo_id not in abo_cache:
        abo_cache[abo_id] = stripe.get(f"/subscriptions/{abo_id}")
    abo = abo_cache[abo_id]
    meta = {**(abo.get("metadata") or {}), **(details.get("metadata") or {})}
    steuer = sum(t.get("amount", 0) for t in inv.get("total_taxes") or [])
    erstattet, angefochten = 0, False
    for zahlung in stripe.alle("/invoice_payments", {"invoice": inv["id"]}):
        pi = (zahlung.get("payment") or {}).get("payment_intent")
        if not pi:
            continue
        intent = stripe.get(f"/payment_intents/{pi}", {"expand": ["latest_charge"]})
        charge = intent.get("latest_charge") or {}
        if isinstance(charge, dict):
            erstattet += charge.get("amount_refunded", 0)
            angefochten = angefochten or bool(charge.get("disputed"))
    erstattet += inv.get("post_payment_credit_notes_amount", 0) or 0
    return Rechnung(inv["id"], inv.get("customer"), meta.get("creator"), meta.get("geworben_von"),
                    _ts((inv.get("status_transitions") or {}).get("paid_at")), _ts(abo.get("start_date")),
                    inv["amount_paid"] - steuer, erstattet, angefochten)


def lauf(conn: sqlite3.Connection, stripe: Stripe, stichtag: datetime | None = None, speichern: bool = False) -> dict:
    """Holt bezahlte Rechnungen der letzten 13 Monate, rechnet Provisionen und Empfehlungen."""
    ensure_schema(conn)
    stichtag = stichtag or datetime.now(timezone.utc)
    seit = int((stichtag - timedelta(days=400)).timestamp())
    saetze = {r[0]: r[1] for r in conn.execute("SELECT creator, MAX(satz) FROM billing_creator GROUP BY creator")}
    bereits = {r[0] for r in conn.execute("SELECT rechnung FROM billing_provisionen")}
    cache: dict[str, dict] = {}
    rechnungen = []
    for inv in stripe.alle("/invoices", {"status": "paid", "created": {"gte": seit}}):
        r = rechnung_aus_stripe(stripe, inv, cache)
        if r:
            rechnungen.append(r)
    posten, summen, vortrag = provisionen(rechnungen, saetze, bereits, stichtag)

    jahr = stichtag.year
    geworbene = {r[0] for r in conn.execute("SELECT geworbener FROM billing_empfehlungen")}
    je_werber = {r[0]: r[1] for r in conn.execute(
        "SELECT werber, COUNT(*) FROM billing_empfehlungen WHERE jahr=? GROUP BY werber", (jahr,))}
    werber = {r.geworben_von for r in rechnungen if r.geworben_von}
    monatsbetrag = {w: _monatsbetrag(stripe, w) for w in werber}
    monatsbetrag = {w: b for w, b in monatsbetrag.items() if b}
    gutschriften = empfehlungen(rechnungen, geworbene, je_werber, monatsbetrag, stichtag)

    if speichern:
        jetzt = stichtag.isoformat(timespec="seconds")
        monat = stichtag.strftime("%Y-%m")
        for p in posten:
            conn.execute("INSERT OR IGNORE INTO billing_provisionen VALUES (?,?,?,?,?,?)",
                         (p.rechnung, p.creator, monat, p.netto, p.provision, jetzt))
        for rid, w, g, cent in gutschriften:
            stripe.post(f"/customers/{w}/balance_transactions",
                        {"amount": -cent, "currency": k.WAEHRUNG, "description": "Empfehlung: 1 Monat gratis",
                         "metadata": {"geworben": g, "rechnung": rid}}, idem=f"empfehlung-{rid}")
            conn.execute("INSERT OR IGNORE INTO billing_empfehlungen VALUES (?,?,?,?,?,?)", (rid, w, g, cent, jahr, jetzt))
        conn.commit()
    return {"posten": posten, "summen": summen, "vortrag": vortrag, "empfehlungen": gutschriften,
            "gespeichert": speichern}


def _monatsbetrag(stripe: Stripe, kunde: str) -> int | None:
    """Ein Monat des laufenden Abos des Werbers in Cent (Jahr / 12), None ohne aktives Abo."""
    for abo in stripe.alle("/subscriptions", {"customer": kunde, "status": "active"}):
        for item in (abo.get("items") or {}).get("data") or []:
            pr = item.get("price") or {}
            iv = (pr.get("recurring") or {}).get("interval")
            if pr.get("unit_amount"):
                return round(pr["unit_amount"] / 12) if iv == "year" else pr["unit_amount"]
    return None


def csv_text(posten: list[Posten]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["creator", "rechnung", "netto_eur", "provision_eur"])
    for p in posten:
        w.writerow([p.creator, p.rechnung, f"{p.netto / 100:.2f}".replace(".", ","),
                    f"{p.provision / 100:.2f}".replace(".", ",")])
    return buf.getvalue()
