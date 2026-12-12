"""Kleiner Stripe-Client über requests (keine zusätzliche Abhängigkeit).

Sicherheit:
- Live-Schlüssel (sk_live_/rk_live_) werden abgelehnt, solange nicht ausdrücklich `erlaube_live=True` gesetzt
  ist. Bis Noah ein Konto anlegt und freigibt, läuft alles im Testmodus.
- Schlüssel kommt aus STRIPE_SECRET_KEY oder der Datei ~/.find_stocks/stripe_secret_key, nie aus dem Code.
- Jede schreibende Anfrage trägt einen Idempotency-Key, damit Wiederholungen nichts doppelt anlegen.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Iterator

import requests

from .. import config

API = "https://api.stripe.com/v1"
API_VERSION = "2026-11-18.endive"   # fest, damit Antworten sich nicht unbemerkt ändern (Stand Dez. 2026)
SCHLUESSEL_DATEI = "stripe_secret_key"


class StripeFehler(RuntimeError):
    def __init__(self, text: str, status: int | None = None, code: str | None = None):
        super().__init__(text)
        self.status, self.code = status, code


def schluessel() -> str | None:
    key = os.environ.get("STRIPE_SECRET_KEY")
    if key:
        return key.strip()
    try:
        return (config.home_dir() / SCHLUESSEL_DATEI).read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def ist_live(key: str) -> bool:
    return key.startswith(("sk_live_", "rk_live_"))


def form(params: dict[str, Any], prefix: str = "") -> list[tuple[str, str]]:
    """Stripe erwartet verschachtelte Formulardaten: a[b][0][c]=…"""
    out: list[tuple[str, str]] = []
    for key, val in params.items():
        name = f"{prefix}[{key}]" if prefix else str(key)
        if val is None:
            continue
        if isinstance(val, dict):
            out += form(val, name)
        elif isinstance(val, (list, tuple)):
            for i, item in enumerate(val):
                if isinstance(item, dict):
                    out += form(item, f"{name}[{i}]")
                else:
                    out.append((f"{name}[{i}]", _wert(item)))
        else:
            out.append((name, _wert(val)))
    return out


def _wert(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


class Stripe:
    def __init__(self, key: str | None = None, *, erlaube_live: bool = False, session: requests.Session | None = None):
        key = key or schluessel()
        if not key:
            raise StripeFehler(f"Kein Stripe-Schlüssel: STRIPE_SECRET_KEY setzen oder "
                               f"{config.home_dir() / SCHLUESSEL_DATEI} anlegen (Testschlüssel sk_test_…).")
        if ist_live(key) and not erlaube_live:
            raise StripeFehler("Live-Schlüssel abgelehnt: Bis zur Freigabe läuft alles im Testmodus (sk_test_…).")
        if not key.startswith(("sk_", "rk_")):
            raise StripeFehler("Das ist kein geheimer Stripe-Schlüssel (sk_test_… oder rk_test_…).")
        self.key, self.live = key, ist_live(key)
        self.http = session or requests.Session()

    def _anfrage(self, methode: str, pfad: str, params: dict | None = None, idem: str | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self.key}", "Stripe-Version": API_VERSION}
        daten = form(params or {})
        if methode == "POST":
            headers["Idempotency-Key"] = idem or hashlib.sha256(
                (pfad + json.dumps(daten, sort_keys=True)).encode()).hexdigest()[:48]
            r = self.http.request(methode, API + pfad, data=daten, headers=headers, timeout=30)
        else:
            r = self.http.request(methode, API + pfad, params=daten, headers=headers, timeout=30)
        try:
            body = r.json()
        except ValueError:
            raise StripeFehler(f"Stripe antwortet nicht mit JSON (HTTP {r.status_code})", r.status_code) from None
        if r.status_code >= 400:
            err = body.get("error", {}) if isinstance(body, dict) else {}
            raise StripeFehler(err.get("message") or f"Stripe-Fehler HTTP {r.status_code}", r.status_code, err.get("code"))
        return body

    def get(self, pfad: str, params: dict | None = None) -> dict:
        return self._anfrage("GET", pfad, params)

    def post(self, pfad: str, params: dict | None = None, idem: str | None = None) -> dict:
        return self._anfrage("POST", pfad, params, idem)

    def delete(self, pfad: str) -> dict:
        return self._anfrage("DELETE", pfad)

    def alle(self, pfad: str, params: dict | None = None) -> Iterator[dict]:
        """Blättert durch eine Stripe-Liste (100 je Seite)."""
        params = dict(params or {}, limit=100)
        while True:
            seite = self.get(pfad, params)
            daten = seite.get("data", [])
            yield from daten
            if not seite.get("has_more") or not daten:
                return
            params["starting_after"] = daten[-1]["id"]
