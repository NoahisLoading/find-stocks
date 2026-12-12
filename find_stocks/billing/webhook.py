"""Stripe-Nachrichten (Webhooks): Signatur prüfen, Abo-Stände und Vorverkäufe speichern.

Stripe signiert jede Nachricht mit dem Webhook-Geheimnis (whsec_…). Ohne gültige Signatur, oder wenn sie
älter als 5 Minuten ist, wird die Nachricht verworfen. Jedes Ereignis wird nur einmal verarbeitet.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import time
from datetime import datetime, timezone

from .. import config
from ..sql import insert_ignore
from .speicher import ensure_schema

TOLERANZ_SEKUNDEN = 300
GEHEIMNIS_DATEI = "stripe_webhook_secret"
ABO_EREIGNISSE = ("customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted")


class SignaturFehler(ValueError):
    pass


def geheimnis() -> str | None:
    s = os.environ.get("STRIPE_WEBHOOK_SECRET")
    if s:
        return s.strip()
    try:
        return (config.home_dir() / GEHEIMNIS_DATEI).read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def signatur(payload: bytes, secret: str, zeit: int) -> str:
    return hmac.new(secret.encode(), f"{zeit}.".encode() + payload, hashlib.sha256).hexdigest()


def pruefe(payload: bytes, kopf: str | None, secret: str, jetzt: float | None = None) -> dict:
    """Gibt das Ereignis zurück oder wirft SignaturFehler."""
    if not kopf:
        raise SignaturFehler("Stripe-Signatur fehlt")
    teile: dict[str, list[str]] = {}
    for teil in kopf.split(","):
        if "=" in teil:
            a, b = teil.split("=", 1)
            teile.setdefault(a.strip(), []).append(b.strip())
    try:
        zeit = int(teile["t"][0])
    except (KeyError, ValueError):
        raise SignaturFehler("Zeitstempel fehlt") from None
    if abs((jetzt or time.time()) - zeit) > TOLERANZ_SEKUNDEN:
        raise SignaturFehler("Signatur zu alt")
    soll = signatur(payload, secret, zeit)
    if not any(hmac.compare_digest(soll, v) for v in teile.get("v1", [])):
        raise SignaturFehler("Signatur stimmt nicht")
    try:
        return json.loads(payload)
    except ValueError:
        raise SignaturFehler("Kein JSON") from None


def _iso(ts: int | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None


def _jetzt() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def verarbeite(conn: sqlite3.Connection, ereignis: dict) -> dict:
    """Speichert, was die App aus einem Ereignis braucht. Rückgabe für Protokoll und Test."""
    ensure_schema(conn)
    eid, typ = ereignis.get("id"), ereignis.get("type", "")
    if not eid:
        raise ValueError("Ereignis ohne ID")
    if conn.execute("SELECT 1 FROM billing_events WHERE id=?", (eid,)).fetchone():
        return {"ok": True, "doppelt": True}
    obj = (ereignis.get("data") or {}).get("object") or {}
    ergebnis: dict = {"ok": True, "typ": typ}

    if typ in ABO_EREIGNISSE:
        items = (obj.get("items") or {}).get("data") or [{}]
        item = items[0]
        preis = (item.get("price") or {}).get("lookup_key")
        ende = item.get("current_period_end") or obj.get("current_period_end")
        status = "canceled" if typ.endswith("deleted") else obj.get("status", "unbekannt")
        conn.execute(
            "INSERT INTO billing_abos (abo, kunde, status, preis, laufzeit_ende, kuendigung_zum_ende, creator, geaendert) "
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(abo) DO UPDATE SET status=excluded.status, preis=excluded.preis, "
            "laufzeit_ende=excluded.laufzeit_ende, kuendigung_zum_ende=excluded.kuendigung_zum_ende, "
            "creator=COALESCE(excluded.creator, billing_abos.creator), geaendert=excluded.geaendert",
            (obj["id"], obj.get("customer"), status, preis, _iso(ende), int(bool(obj.get("cancel_at_period_end"))),
             (obj.get("metadata") or {}).get("creator"), _jetzt()))
        ergebnis.update(abo=obj["id"], status=status)
    elif typ == "checkout.session.completed" and obj.get("mode") == "payment" and obj.get("payment_status") == "paid" \
            and ((obj.get("metadata") or {}).get("art") == "gruender_vorverkauf" or obj.get("payment_link")):
        # Einziger Zahlungslink ist der Gründer-Vorverkauf (checkout.vorverkauf_link).
        insert_ignore(conn, "billing_gruender",
                      (obj["id"], obj.get("customer"), (obj.get("customer_details") or {}).get("email"),
                       obj.get("amount_total") or 0, _jetzt()), columns=("sitzung", "kunde", "email", "betrag", "bezahlt"))
        ergebnis["gruender"] = conn.execute("SELECT COUNT(*) FROM billing_gruender WHERE erstattet IS NULL").fetchone()[0]

    conn.execute("INSERT INTO billing_events (id, typ, erhalten) VALUES (?,?,?)", (eid, typ, _jetzt()))
    conn.commit()
    return ergebnis


def abo_aktiv(conn: sqlite3.Connection, kunde: str) -> bool:
    """Hat der Kunde Plus/Pro? (aktiv, in Probezeit oder kurz im Zahlungsverzug)"""
    ensure_schema(conn)
    return conn.execute("SELECT 1 FROM billing_abos WHERE kunde=? AND status IN ('active','trialing','past_due')",
                        (kunde,)).fetchone() is not None
