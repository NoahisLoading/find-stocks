"""Legt Produkte, Preise und Gutscheine aus katalog.py in Stripe an. Wiederholbar: Was schon passt, bleibt.

Ablauf: `plan()` vergleicht Katalog und Stripe und liefert Schritte; `ausfuehren()` führt sie aus.
Ohne --ausfuehren zeigt die Befehlszeile nur die Vorschau.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from . import katalog as k
from .stripe_api import Stripe, StripeFehler


@dataclass
class Schritt:
    text: str
    tun: Callable[[], dict] | None = None    # None = nur Hinweis, nichts zu tun
    fehler: bool = False


@dataclass
class Plan:
    schritte: list[Schritt] = field(default_factory=list)

    @property
    def fehler(self) -> list[str]:
        return [s.text for s in self.schritte if s.fehler]

    @property
    def aenderungen(self) -> list[Schritt]:
        return [s for s in self.schritte if s.tun is not None]


def _hole(stripe: Stripe, pfad: str) -> dict | None:
    try:
        return stripe.get(pfad)
    except StripeFehler as exc:
        if exc.status == 404:
            return None
        raise


def preis_params(p: k.Preis) -> dict:
    params = {"product": p.produkt, "currency": k.WAEHRUNG, "unit_amount": p.betrag, "tax_behavior": "inclusive",
              "lookup_key": p.lookup_key, "nickname": p.lookup_key,
              "metadata": {"quelle": "find-stocks katalog", "nur_einladung": p.nur_einladung}}
    if p.intervall:
        params["recurring"] = {"interval": k.STRIPE_INTERVALL[p.intervall]}
    return params


def gutschein_params(g: k.Gutschein) -> dict:
    params = {"id": g.id, "name": g.name, "percent_off": g.prozent, "duration": g.dauer,
              "applies_to": {"products": list(g.produkte)}, "metadata": {"quelle": "find-stocks katalog"}}
    if g.dauer == "repeating":
        params["duration_in_months"] = g.monate
    return params


def _preis_passt(ist: dict, p: k.Preis) -> bool:
    rec = ist.get("recurring") or {}
    return (ist.get("unit_amount") == p.betrag and ist.get("currency") == k.WAEHRUNG
            and (rec.get("interval") if rec else None) == (k.STRIPE_INTERVALL[p.intervall] if p.intervall else None)
            and ist.get("product") == p.produkt)


def plan(stripe: Stripe) -> Plan:
    out = Plan()
    if (f := k.pruefe_untergrenzen()):
        out.schritte += [Schritt("Katalog: " + t, fehler=True) for t in f]
        return out

    for prod in k.PRODUKTE:
        ist = _hole(stripe, f"/products/{prod.id}")
        if ist is None:
            out.schritte.append(Schritt(f"Produkt {prod.id} anlegen", lambda prod=prod: stripe.post(
                "/products", {"id": prod.id, "name": prod.name, "description": prod.beschreibung})))
        elif ist.get("name") != prod.name or ist.get("description") != prod.beschreibung or not ist.get("active", True):
            out.schritte.append(Schritt(f"Produkt {prod.id} aktualisieren", lambda prod=prod: stripe.post(
                f"/products/{prod.id}", {"name": prod.name, "description": prod.beschreibung, "active": True})))
        else:
            out.schritte.append(Schritt(f"Produkt {prod.id} passt"))

    for p in k.PREISE:
        treffer = stripe.get("/prices", {"lookup_keys": [p.lookup_key], "active": True}).get("data", [])
        ist = treffer[0] if treffer else None
        if ist is None:
            out.schritte.append(Schritt(f"Preis {p.lookup_key} anlegen ({k.euro(p.betrag)})",
                                        lambda p=p: stripe.post("/prices", preis_params(p))))
        elif ist.get("tax_behavior") not in (None, "unspecified", "inclusive"):
            out.schritte.append(Schritt(f"Preis {p.lookup_key} hat tax_behavior={ist.get('tax_behavior')}; "
                                        "das lässt sich nicht ändern. Preis von Hand archivieren.", fehler=True))
        elif not _preis_passt(ist, p):
            def ersetzen(p=p, alt=ist["id"]):
                neu = stripe.post("/prices", {**preis_params(p), "transfer_lookup_key": True})
                stripe.post(f"/prices/{alt}", {"active": False})
                return neu
            out.schritte.append(Schritt(
                f"Preis {p.lookup_key} ersetzen: {k.euro(ist.get('unit_amount') or 0)} → {k.euro(p.betrag)} "
                "(laufende Abos behalten den alten Preis)", ersetzen))
        else:
            out.schritte.append(Schritt(f"Preis {p.lookup_key} passt ({k.euro(p.betrag)})"))

    for g in k.GUTSCHEINE:
        ist = _hole(stripe, f"/coupons/{g.id}")
        if ist is None:
            out.schritte.append(Schritt(f"Gutschein {g.id} anlegen ({g.name})",
                                        lambda g=g: stripe.post("/coupons", gutschein_params(g))))
            continue
        gleich = (float(ist.get("percent_off") or 0) == float(g.prozent) and ist.get("duration") == g.dauer
                  and (ist.get("duration_in_months") or None) == (g.monate if g.dauer == "repeating" else None))
        if not gleich:
            out.schritte.append(Schritt(f"Gutschein {g.id} weicht ab und ist in Stripe nicht änderbar: im Katalog "
                                        "eine neue ID vergeben (z. B. mit _2) und die alte löschen.", fehler=True))
        else:
            out.schritte.append(Schritt(f"Gutschein {g.id} passt"))
    return out


def ausfuehren(p: Plan) -> list[str]:
    if p.fehler:
        raise StripeFehler("Nicht ausgeführt, erst diese Punkte lösen: " + "; ".join(p.fehler))
    erledigt = []
    for s in p.aenderungen:
        s.tun()
        erledigt.append(s.text)
    return erledigt
