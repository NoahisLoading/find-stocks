"""Signale für alle gleich: was die Signalliste der App zeigt, ohne Bezug zu Depot oder Vermögen des Nutzers.

Der Scan rechnet je Profil Stückzahl, Positionsgröße und Limits (Depot voll, Sektor, Gesamtrisiko, Korrelation).
Das braucht das Papier-Profil (autopilot) weiter. In der App wäre es aber eine Eignungsprüfung für eine Person
(„passt zu dir / passt nicht“) und damit Anlageberatung. Deshalb gibt /api/scan die Signale ohne diese Felder aus.
Gesperrt bleibt ein Signal nur aus Gründen, die für alle gleich gelten (Datenproblem, Übernahme-Muster) oder die
der Nutzer selbst eingeschaltet hat (Marktampel im Profil, Aktie schon im eigenen Depot).
Die Positionsgröße rechnet der Nutzer selbst im Rechner des Signal-Blatts.
"""
from __future__ import annotations

from datetime import date

from .. import data, scanner
from . import market

# Gründe, die nicht vom Depot oder Vermögen abhängen
RULE_NOTES = ("Übernahme-Muster", "Datenproblem", scanner.MARKET_LIGHT_NOTE, "bereits im Depot")
# Felder, die aus Kapital, Risiko je Trade oder Depot-Limits des Profils entstehen
PERSONAL = ("shares", "position_eur", "risk_eur", "costs_eur", "costs_pct", "sizing_ok", "sizing_note", "crv_net", "net_pct")


def rule_note(c: dict) -> str | None:
    """Grund, warum die Regel des Signals heute nicht greift, oder None."""
    if c.get("sizing_ok", True):
        return None
    note = c.get("sizing_note") or ""
    return note if note in RULE_NOTES else None


def rule_ok(c: dict) -> bool:
    return rule_note(c) is None


def public(c: dict, held_by_author: set[str] | None = None) -> dict:
    out = {k: v for k, v in c.items() if k not in PERSONAL}
    out["rule_ok"] = rule_ok(c)
    out["rule_note"] = rule_note(c)
    out["country"] = market.COUNTRY.get(c.get("country"), c.get("country"))
    out["eigenbestand"] = c.get("ticker") in (held_by_author or set())   # Interessenkonflikt (offenlegung.py)
    return out


def datenstand(scan: dict, heute: date | None = None) -> dict:
    """Von wann die Kurse der Signale sind. Bei jedem Abruf neu beurteilt: Ein Scan im Speicher altert, ohne dass
    seine eigene Datenwarnung (vom Zeitpunkt des Scans) es merkt, etwa wenn der Tageslauf ausfällt."""
    tage = sorted({c["bar_date"][:10] for c in scan.get("cands", []) if c.get("bar_date")})
    ab = tage[0] if tage else str(scan.get("time") or "")[:10]
    return {"von": tage[0] if tage else None, "bis": tage[-1] if tage else None,
            "alt": bool(ab) and data.quote_is_stale(date.fromisoformat(ab), heute or date.today())}


def public_scan(scan: dict | None, conn=None) -> dict | None:
    if not scan:
        return scan
    from . import offenlegung
    held = offenlegung.eigenbestand(conn) if conn is not None else set()
    info = dict(scan.get("info") or {})
    info.pop("limits", None)   # Zusammenfassung der Depot-Limits des Profils
    ranked = sorted((public(c, held) for c in scan.get("cands", [])), key=lambda c: (c["rule_ok"], c.get("score") or 0),
                    reverse=True)
    out = {**scan, "cands": ranked, "info": info, "stand": datenstand(scan)}
    if conn is not None:
        out["offenlegung"] = offenlegung.payload(conn, scan.get("time"))
    return out
