"""Stripe-Bezahlseite (Checkout), Vorverkaufs-Link und Kooperations-Abos."""
from __future__ import annotations

import time

from . import katalog as k
from .angebot import Angebot
from .stripe_api import Stripe, StripeFehler

_PREIS_IDS: dict[tuple[str, str], tuple[str, float]] = {}
_CACHE_SEKUNDEN = 600


def preis_id(stripe: Stripe, lookup_key: str) -> str:
    """Stripe-Preis-ID zu einer Kennung (10 Minuten zwischengespeichert)."""
    key = (stripe.key[-8:], lookup_key)
    hit = _PREIS_IDS.get(key)
    if hit and time.time() - hit[1] < _CACHE_SEKUNDEN:
        return hit[0]
    data = stripe.get("/prices", {"lookup_keys": [lookup_key], "active": True}).get("data", [])
    if not data:
        raise StripeFehler(f"Preis {lookup_key} fehlt in Stripe: erst `find-stocks bezahlung einrichten --ausfuehren`.")
    _PREIS_IDS[key] = (data[0]["id"], time.time())
    return data[0]["id"]


def sitzung_params(angebot: Angebot, preis: str, *, erfolg_url: str, abbruch_url: str, kunden_ref: str,
                   email: str | None = None, kunde: str | None = None, geworben_von: str | None = None) -> dict:
    """Parameter für POST /checkout/sessions. Getrennt von der Anfrage, damit es ohne Stripe prüfbar ist."""
    meta = {"kunden_ref": kunden_ref, "preis": angebot.preis}
    if angebot.creator:
        meta["creator"] = angebot.creator
    if geworben_von:
        meta["geworben_von"] = geworben_von
    abo: dict = {"metadata": meta}
    if angebot.probetage:
        abo["trial_period_days"] = angebot.probetage
        # Ohne hinterlegte Zahlungsart endet das Abo still nach der Probezeit (Gründer, Empfehlung).
        abo["trial_settings"] = {"end_behavior": {"missing_payment_method": "cancel"}}
    params: dict = {
        "mode": "subscription",
        "line_items": [{"price": preis, "quantity": 1}],
        "success_url": erfolg_url, "cancel_url": abbruch_url,
        "client_reference_id": kunden_ref,
        "locale": "de",
        "billing_address_collection": "auto",
        "consent_collection": {"terms_of_service": "required"},
        "subscription_data": abo,
        "metadata": meta,
    }
    if angebot.promo:
        params["discounts"] = [{"promotion_code": angebot.promo}]
    elif angebot.gutschein:
        params["discounts"] = [{"coupon": angebot.gutschein}]
    if kunde:
        params["customer"] = kunde
    elif email:
        params["customer_email"] = email
    return params


def sitzung(stripe: Stripe, angebot: Angebot, **kw) -> dict:
    """Legt die Bezahlseite an; Rückgabe enthält `url`, auf die die App weiterleitet."""
    params = sitzung_params(angebot, preis_id(stripe, angebot.preis), **kw)
    return stripe.post("/checkout/sessions", params, idem=f"checkout-{kw['kunden_ref']}-{angebot.preis}-{int(time.time() // 600)}")


def vorverkauf_link(stripe: Stripe, erfolg_url: str, stueck: int = 100) -> dict:
    """Zahlungslink für den Gründer-Vorverkauf (Einmal-Zahlung, höchstens `stueck` Verkäufe)."""
    return stripe.post("/payment_links", {
        "line_items": [{"price": preis_id(stripe, "gruender_vorverkauf"), "quantity": 1}],
        "restrictions": {"completed_sessions": {"limit": stueck}},
        "after_completion": {"type": "redirect", "redirect": {"url": erfolg_url}},
        "customer_creation": "always",
        "consent_collection": {"terms_of_service": "required"},
        "metadata": {"art": "gruender_vorverkauf"},
        "payment_intent_data": {"metadata": {"art": "gruender_vorverkauf"}},
    }, idem=f"vorverkauf-{stueck}-{erfolg_url}")


def kooperations_abo(stripe: Stripe, email: str, creator: str, monate: int = 12) -> dict:
    """Gratis-Abo für einen Creator: Plus mit Probezeit ohne Zahlungsart, endet danach von selbst."""
    kunde = stripe.post("/customers", {"email": email, "metadata": {"kooperation": True, "creator": creator}},
                        idem=f"kunde-kooperation-{email}")
    return stripe.post("/subscriptions", {
        "customer": kunde["id"],
        "items": [{"price": preis_id(stripe, "plus_jahr")}],
        "trial_period_days": min(730, round(monate * 365 / 12)),
        "trial_settings": {"end_behavior": {"missing_payment_method": "cancel"}},
        "metadata": {"kooperation": True, "creator": creator},
    }, idem=f"abo-kooperation-{email}-{monate}")


def creator_anlegen(stripe: Stripe, code: str, creator: str, satz: float = k.PROVISION_STANDARDSATZ) -> dict:
    """Zwei Stripe-Aktionscodes (Jahr/Monat) für einen Creator; nur für Erstkunden."""
    out = {}
    for iv, suffix in ((k.JAHR, "J"), (k.MONAT, "M")):
        promo = stripe.post("/promotion_codes", {
            "promotion": {"type": "coupon", "coupon": k.RABATTE["creator"].gutschein[iv]},
            "code": f"{code}-{suffix}",
            "restrictions": {"first_time_transaction": True},
            "metadata": {"creator": creator, "provision": satz},
        }, idem=f"promo-{code}-{suffix}")
        out[iv] = promo["id"]
    return out
