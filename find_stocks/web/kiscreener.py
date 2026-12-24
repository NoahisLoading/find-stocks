"""KI-Screener: eine Frage in Alltagssprache wird von Claude in Filter übersetzt.

Claude sieht nur die Liste der Spalten (Name, Bedeutung, Einheit) und die vorhandenen Sektoren/Länder,
nie die Kennzahlen selbst. Gefiltert wird hier im Code auf den echten Zeilen des Screeners. So kann die
KI keine Zahlen erfinden; im schlimmsten Fall wählt sie einen unpassenden Filter, und der steht sichtbar
unter dem Ergebnis.

Schlüssel: Umgebungsvariable ANTHROPIC_API_KEY oder Datei <home>/anthropic_api_key (eine Zeile).
Der Schlüssel verlässt den Server nie und wird nie an die App geschickt.
"""
from __future__ import annotations

import json
import os

from .. import config

MODEL = "claude-opus-5-5"

# Spalte -> (Bedeutung, Einheit/Hinweis)
FIELDS: dict[str, tuple[str, str]] = {
    "name": ("Firmenname", "Text"),
    "ticker": ("Börsenkürzel", "Text, z. B. NVDA oder SAP.DE"),
    "market": ("Markt", "Text: 'us' oder 'de' (de = Euro-Börse)"),
    "sector": ("Sektor", "Text, nur Werte aus der Sektorliste"),
    "industry": ("Branche", "Text, englisch (Yahoo), Teilwort erlaubt mit op 'contains'"),
    "country": ("Land des Firmensitzes", "Text, nur Werte aus der Länderliste"),
    "indices": ("Indizes, in denen die Aktie ist", "Text, z. B. 'S&P 500', 'Nasdaq 100', 'DAX', 'MDAX', 'SDAX', 'TecDAX'; op 'contains'"),
    "price_eur": ("Kurs in Euro", "Zahl in Euro"),
    "cap_eur": ("Börsenwert", "Zahl in Euro, z. B. 10000000000 = 10 Mrd."),
    "trailing_pe": ("KGV (letzte 12 Monate)", "Zahl"),
    "forward_pe": ("KGV erwartet", "Zahl"),
    "revenue_growth": ("Umsatzwachstum zum Vorjahr", "Dezimal, 0.2 = 20 %"),
    "earnings_growth": ("Gewinnwachstum zum Vorjahr", "Dezimal, 0.2 = 20 %"),
    "gross_margin": ("Bruttomarge", "Dezimal, 0.5 = 50 %"),
    "profit_margin": ("Nettomarge", "Dezimal, 0.1 = 10 %"),
    "operating_margin": ("Operative Marge", "Dezimal"),
    "roe": ("Eigenkapitalrendite", "Dezimal, 0.15 = 15 %"),
    "dividend_yield": ("Dividendenrendite", "Dezimal, 0.03 = 3 %"),
    "payout_ratio": ("Ausschüttungsquote", "Dezimal, 0.6 = 60 %"),
    "debt_to_equity": ("Verschuldung zu Eigenkapital", "Prozentzahl wie bei Yahoo, 100 = Schulden so hoch wie Eigenkapital"),
    "ev_to_ebitda": ("Unternehmenswert zu EBITDA", "Zahl"),
    "price_to_book": ("Kurs-Buchwert-Verhältnis", "Zahl"),
    "beta": ("Beta zum Markt", "Zahl, 1 = schwankt wie der Markt"),
    "r1d": ("Kursänderung 1 Tag", "Prozent, 2 = +2 %"),
    "r1w": ("Kursänderung 1 Woche", "Prozent"),
    "r1m": ("Kursänderung 1 Monat", "Prozent"),
    "r3m": ("Kursänderung 3 Monate", "Prozent"),
    "ytd": ("Kursänderung seit 1. Januar", "Prozent"),
    "r1y": ("Kursänderung 1 Jahr", "Prozent"),
    "mom": ("Momentum 12-1 (12 Monate ohne letzten Monat)", "Prozent"),
    "near_high": ("Kurs in Prozent vom 52-Wochen-Hoch", "Prozent, 100 = am Hoch, 90 = 10 % darunter"),
    "atr_pct": ("Tägliche Schwankung (ATR 14)", "Prozent vom Kurs"),
    "risk_idx": ("Risikoklasse", "Zahl: 0 niedrig, 1 mittel, 2 hoch, 3 sehr hoch"),
    "signal": ("Aktuelles Signal des Scanners", "Text 'long' oder 'short'; op 'exists' für 'hat ein Signal'"),
    "own": ("Im eigenen Depot", "Wahrheitswert 'true'/'false'"),
    "watch": ("Auf der Watchlist", "Wahrheitswert 'true'/'false'"),
}
OPS = [">=", "<=", ">", "<", "=", "!=", "contains", "exists"]


def api_key() -> str | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key.strip()
    p = config.home_dir() / "anthropic_api_key"
    try:
        return p.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def status() -> dict:
    return {"available": api_key() is not None, "model": os.environ.get("FIND_STOCKS_KI_MODEL") or MODEL,
            "key_file": str(config.home_dir() / "anthropic_api_key")}


SCHEMA = {
    "type": "object",
    "properties": {
        "filters": {"type": "array", "items": {
            "type": "object",
            "properties": {"field": {"type": "string", "enum": list(FIELDS)},
                           "op": {"type": "string", "enum": OPS},
                           "value": {"type": "string"}},
            "required": ["field", "op", "value"], "additionalProperties": False}},
        "sort_field": {"type": "string", "enum": list(FIELDS)},
        "sort_desc": {"type": "boolean"},
        "limit": {"type": "integer"},
        "explanation": {"type": "string"},
        "not_possible": {"type": "string"},
    },
    "required": ["filters", "sort_field", "sort_desc", "limit", "explanation", "not_possible"],
    "additionalProperties": False,
}


def _system(sectors: list[str], countries: list[str]) -> str:
    cols = "\n".join(f"- {k}: {d} ({u})" for k, (d, u) in FIELDS.items())
    return (
        "Du übersetzt Fragen eines deutschen Privatanlegers in Filter für einen Aktien-Screener. "
        "Du siehst keine Kursdaten und nennst keine Aktien und keine Zahlen über Firmen; der Screener filtert selbst.\n"
        "Verfügbare Spalten:\n" + cols + "\n"
        f"Sektoren: {', '.join(sectors)}\nLänder: {', '.join(countries)}\n"
        "Regeln: Nutze nur diese Spalten und Operatoren (>=, <=, >, <, =, !=, contains, exists). "
        "Zahlen als Text mit Punkt als Dezimaltrenner in der Einheit der Spalte. Bei 'exists' ist value leer. "
        "Wörter wie 'günstig', 'stark', 'groß' übersetzt du in nachvollziehbare Schwellen und nennst sie in explanation. "
        "explanation: 1 bis 3 kurze deutsche Sätze, welche Filter du gewählt hast und warum. "
        "Wenn ein Teil der Frage mit diesen Spalten nicht geht (z. B. Zukunftsprognosen, Kaufempfehlungen, News), "
        "schreibe das in not_possible, sonst leerer Text. Gib keine Anlageberatung. "
        "limit: wie viele Treffer gezeigt werden sollen, Standard 25, höchstens 100."
    )


def plan(question: str, sectors: list[str], countries: list[str], client=None) -> dict:
    """Frage -> Filterplan (von Claude, per Structured Output erzwungenes JSON)."""
    if client is None:
        import anthropic
        key = api_key()
        if not key:
            raise ValueError("Kein Claude-API-Schlüssel hinterlegt.")
        client = anthropic.Anthropic(api_key=key)
    resp = client.beta.messages.create(
        model=os.environ.get("FIND_STOCKS_KI_MODEL") or MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        system=_system(sectors, countries),
        messages=[{"role": "user", "content": question[:1000]}],
    )
    if resp.stop_reason == "refusal":
        raise ValueError("Claude hat die Frage abgelehnt. Bitte anders formulieren.")
    text = next((b.text for b in resp.content if b.type == "text"), None)
    if not text:
        raise ValueError("Keine Antwort von Claude.")
    return json.loads(text)


def _num(v: str) -> float | None:
    try:
        return float(str(v).replace(",", ".").strip())
    except ValueError:
        return None


def _match(row: dict, f: dict) -> bool:
    field, op, raw = f.get("field"), f.get("op"), f.get("value", "")
    if field not in FIELDS or op not in OPS:
        return True                                   # unbekannter Filter: ignorieren statt alles auszublenden
    v = row.get(field)
    if op == "exists":
        return v not in (None, "", False)
    if v is None:
        return False
    if isinstance(v, bool):
        want = str(raw).strip().lower() in ("true", "1", "ja", "yes")
        return (v == want) if op == "=" else (v != want) if op == "!=" else True
    if isinstance(v, (int, float)):
        x = _num(raw)
        if x is None:
            return True
        return {">=": v >= x, "<=": v <= x, ">": v > x, "<": v < x, "=": v == x, "!=": v != x}.get(op, True)
    s, t = str(v).lower(), str(raw).strip().lower()
    if op == "contains":
        return t in s
    if op == "=":
        return s == t
    if op == "!=":
        return s != t
    return True


def apply(rows: list[dict], p: dict) -> list[dict]:
    """Filterplan auf die echten Screener-Zeilen anwenden."""
    out = [r for r in rows if all(_match(r, f) for f in p.get("filters") or [])]
    key = p.get("sort_field")
    if key in FIELDS:
        has = [r for r in out if isinstance(r.get(key), (int, float)) and not isinstance(r.get(key), bool)]
        rest = [r for r in out if r not in has]
        out = sorted(has, key=lambda r: r[key], reverse=bool(p.get("sort_desc"))) + rest
    limit = p.get("limit") or 25
    return out[: max(1, min(100, int(limit)))]


def describe(f: dict) -> str:
    """Filter lesbar für die App, z. B. 'Umsatzwachstum zum Vorjahr ab 20 %'."""
    label, unit = FIELDS.get(f.get("field"), (f.get("field"), ""))
    op, raw = f.get("op"), f.get("value")
    if op == "exists":
        return label
    words = {">=": "ab", "<=": "bis", ">": "über", "<": "unter", "=": "=", "!=": "nicht", "contains": "enthält"}
    x = _num(raw)
    if x is not None and unit.startswith("Dezimal"):
        val = f"{x * 100:g} %".replace(".", ",")
    elif x is not None and unit.startswith("Prozent"):
        val = f"{x:g} %".replace(".", ",")
    elif x is not None and f.get("field") == "cap_eur":
        val = f"{x / 1e9:g}".replace(".", ",") + " Mrd. €"
    elif str(raw).lower() in ("true", "false") and unit.startswith("Wahrheitswert"):
        return label if (str(raw).lower() == "true") == (op == "=") else f"nicht {label[0].lower()}{label[1:]}"
    else:
        val = str(raw)
    return f"{label} {words.get(op, op)} {val}"


def run(conn, profile: str | None, scan: dict | None, question: str, client=None) -> dict:
    from . import market
    d = market.screener_payload(conn, profile, scan)
    p = plan(question, d["sectors"], d["countries"], client=client)
    rows = apply(d["rows"], p)
    total = len([r for r in d["rows"] if all(_match(r, f) for f in p.get("filters") or [])])
    return {"question": question, "explanation": p.get("explanation"), "not_possible": p.get("not_possible") or None,
            "filters": [describe(f) for f in p.get("filters") or []], "filters_raw": p.get("filters") or [],
            "sort": FIELDS.get(p.get("sort_field"), ("", ""))[0], "sort_key": p.get("sort_field"), "sort_desc": p.get("sort_desc"),
            "rows": rows, "total": total, "fund_date": d.get("fund_date")}
