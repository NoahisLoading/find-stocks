"""Umzugs-Import: Buchungen aus einer beliebigen CSV-Datei (Parqet-Export, Portfolio Performance, eigene Tabelle).

Die Spalten werden am Namen erkannt (deutsch und englisch, Groß-/Kleinschreibung egal). Gelesen werden Kauf,
Verkauf, Dividende, Einzahlung und Auszahlung in Euro. Alles andere (Zinsen, Gebühren- oder Steuerbuchungen,
Fremdwährung, Krypto, Anleihen) erscheint als „übersprungen“ mit Grund. Die Zeilen laufen danach durch dieselbe
Vorschau, Doppelt-Erkennung und Buchung wie der Trade-Republic-Import (`trimport`).

Beträge: Stückzahl × Kurs ist der Bruttobetrag. Fehlt der Kurs, gilt der Betrag der Zeile: bei Kauf inklusive
Gebühr, bei Verkauf nach Gebühr und Steuer, bei Dividende nach Steuer. Gebühr und Steuer werden als positive Zahl
gelesen, egal wie die Quelle sie vorzeichnet. Quellensteuer wird nicht getrennt ausgewiesen und zählt als Steuer.
"""
from __future__ import annotations

import csv
import hashlib
import io
import math
import re
from datetime import date, datetime

COLUMNS: dict[str, tuple[str, ...]] = {
    "date": ("date", "datum", "datetime", "buchungsdatum", "handelstag", "date (of value)", "valuta"),
    "time": ("time", "uhrzeit", "zeit"),
    "type": ("type", "typ", "art", "buchungsart", "transaktionsart", "transaction type", "vorgang"),
    "isin": ("isin", "identifier"),
    "name": ("holdingname", "name", "wertpapier", "wertpapiername", "security name", "bezeichnung", "titel"),
    "shares": ("shares", "stück", "stueck", "anzahl", "quantity", "menge", "stücke"),
    "price": ("price", "kurs", "preis", "price per share", "kurs je stück"),
    "amount": ("amount", "betrag", "wert", "value", "gesamtbetrag", "gesamtpreis", "total"),
    "gross": ("gross amount", "bruttobetrag", "brutto"),
    "fee": ("fee", "fees", "gebühren", "gebuehren", "gebühr", "gebuehr", "kosten", "provision"),
    "tax": ("tax", "taxes", "steuern", "steuer"),
    "currency": ("currency", "währung", "waehrung", "buchungswährung", "transaction currency", "transaktionswährung"),
    "asset": ("assettype", "asset type", "asset_type", "wertpapierart", "anlageklasse", "asset class"),
}

TYPES: dict[str, str] = {}
for _kind, _names in {
    "kauf": ("buy", "kauf", "einlieferung", "transferin", "transfer in", "transfer (inbound)", "delivery (inbound)",
             "sparplan", "savings plan", "sparplanausführung", "kauf (sparplan)"),
    "verkauf": ("sell", "verkauf", "auslieferung", "transferout", "transfer out", "transfer (outbound)",
                "delivery (outbound)"),
    "dividende": ("dividend", "dividende", "dividenden", "ausschüttung", "ausschuettung", "distribution", "ertrag"),
    "einzahlung": ("deposit", "einlage", "einzahlung", "überweisung (eingang)"),
    "auszahlung": ("withdrawal", "removal", "entnahme", "auszahlung", "überweisung (ausgang)"),
}.items():
    for _n in _names:
        TYPES[_n] = _kind
SKIP_TYPES = {"interest": "Zinsen", "zinsen": "Zinsen", "zins": "Zinsen", "interest charge": "Zinsen",
              "fees": "Gebührenbuchung", "gebühren": "Gebührenbuchung", "cost": "Gebührenbuchung",
              "fees refund": "Gebührenbuchung", "taxes": "Steuerbuchung", "steuern": "Steuerbuchung",
              "tax refund": "Steuerbuchung", "steuerrückerstattung": "Steuerbuchung"}
# Depotübertrag nach außen: kein Verkauf (kein Steuerereignis, kein Geld), wird übersprungen
TRANSFER_OUT = {"auslieferung", "transferout", "transfer out", "transfer (outbound)", "delivery (outbound)"}
FUND_WORDS = ("etf", "fund", "fonds", "etc", "etp")
OTHER_ASSETS = ("crypto", "krypto", "bond", "anleihe", "derivat", "derivative", "option", "certificate", "zertifikat",
                "cash", "commodity", "rohstoff", "realestate")
MAX_ROWS = 5_000


class CsvError(ValueError):
    pass


def _norm(h: str) -> str:
    return re.sub(r"\s+", " ", (h or "").strip().strip('"').lower().replace("_", " "))


def mapping(header: list[str]) -> dict[str, str]:
    """Spalte je Feld; erste passende Spalte gewinnt, Felder ohne Spalte fehlen."""
    names = {_norm(h): h for h in header}
    out = {}
    for field, opts in COLUMNS.items():
        for o in opts:
            if o in names and names[o] not in out.values():
                out[field] = names[o]
                break
    return out


def is_generic(header: list[str]) -> bool:
    m = mapping(header)
    return {"date", "type"} <= m.keys() and ("isin" in m or "amount" in m)


def to_float(s: str | None) -> float | None:
    """'1.234,56' / '1234,56' / '1,234.56' / '-12.5' / '' -> float oder None."""
    t = (s or "").strip().replace("−", "-").replace(" ", "").replace(" ", "").replace("€", "")
    t = t.removeprefix("EUR").removesuffix("EUR")
    if not t:
        return None
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t:
        t = t.replace(".", "").replace(",", ".") if t.count(",") == 1 else t.replace(",", "")
    elif t.count(".") > 1:
        t = t.replace(".", "")
    v = float(t)
    if not math.isfinite(v):
        raise ValueError
    return v


def to_date(s: str | None) -> str | None:
    t = (s or "").strip()
    if not t:
        return None
    for fmt, n in (("%Y-%m-%d", 10), ("%d.%m.%Y", 10), ("%d.%m.%y", 8), ("%d/%m/%Y", 10)):
        try:
            return datetime.strptime(t[:n], fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _row_id(r: dict, seen: dict[str, int]) -> str:
    base = "|".join(f"{k}={v}" for k, v in sorted(r.items()))
    n = seen.get(base, 0)
    seen[base] = n + 1
    return "g-" + hashlib.sha1(f"{base}#{n}".encode()).hexdigest()[:24]


def parse(raw: bytes | str, file: str) -> list[dict]:
    """CSV -> Buchungsvorschläge im Format von `trimport.parse_text` (plus Einzahlung/Auszahlung)."""
    if isinstance(raw, (bytes, bytearray)):
        try:
            text = bytes(raw).decode("utf-8-sig")
        except UnicodeDecodeError:
            text = bytes(raw).decode("cp1252")
    else:
        text = raw.removeprefix("﻿")
    first = text.split("\n", 1)[0]
    delim = max((";", ",", "\t"), key=first.count)
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delim)
    if not reader.fieldnames:
        raise CsvError("Leere CSV-Datei")
    m = mapping(reader.fieldnames)
    if not {"date", "type"} <= m.keys():
        raise CsvError("Spalten für Datum und Art der Buchung nicht gefunden")
    items: list[dict] = []
    skipped: dict[str, int] = {}
    ids: dict[str, int] = {}

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    for number, row in enumerate(reader, 2):
        if number > MAX_ROWS + 1:
            raise CsvError(f"Mehr als {MAX_ROWS} Zeilen. Bitte in kürzeren Zeiträumen exportieren.")
        if None in row:
            items.append({"file": f"{file} · Zeile {number}", "errors": ["Zeile hat zu viele Spalten"], "notes": []})
            continue
        r = {k: (v or "").strip() for k, v in row.items() if k is not None}
        get = lambda f: r.get(m[f], "") if f in m else ""   # noqa: E731
        typ = _norm(get("type"))
        kind = TYPES.get(typ)
        if not kind:
            skip(SKIP_TYPES.get(typ, f"Art „{get('type') or 'leer'}“ nicht unterstützt"))
            continue
        asset = _norm(get("asset"))
        if asset == "cash" or (not get("isin") and not get("shares") and kind in ("kauf", "verkauf")):
            # Parqet bucht Geld aufs Verrechnungskonto als TransferIn/TransferOut einer Cash-Position
            if typ in ("transferin", "transfer in", "transfer (inbound)", "deposit"):
                kind = "einzahlung"
            elif typ in ("transferout", "transfer out", "transfer (outbound)", "withdrawal"):
                kind = "auszahlung"
            elif kind in ("kauf", "verkauf"):
                skip("Buchung ohne Wertpapier")
                continue
        if kind == "verkauf" and typ in TRANSFER_OUT:
            skip("Depotübertrag nach außen: kein Verkauf, keine Steuer, kein Geld; die Position bleibt in der App offen")
            continue
        cur = get("currency").upper()
        if cur and cur != "EUR":
            skip("Buchung in Fremdwährung")
            continue
        if asset and any(w in asset for w in OTHER_ASSETS) and kind not in ("einzahlung", "auszahlung"):
            skip("Andere Anlageart (z. B. Krypto, Anleihe)")
            continue
        name = f"{file} · Zeile {number}"
        errors: list[str] = []
        day = to_date(get("date"))
        if not day:
            errors.append("Datum nicht lesbar")
        elif day > date.today().isoformat():
            errors.append("Datum liegt in der Zukunft")
        try:
            shares, price, amount, gross_col, fee, taxv = (to_float(get(f)) for f in
                                                          ("shares", "price", "amount", "gross", "fee", "tax"))
        except ValueError:
            items.append({"file": name, "errors": ["Zahl nicht lesbar"], "notes": []})
            continue
        fee, taxv = abs(fee or 0.0), taxv or 0.0
        item = {"file": name, "kind": kind, "isin": (get("isin") or "").upper() or None, "name": get("name") or None,
                "date": day, "ex_date": None, "pay_date": None, "price_ccy": "EUR", "withholding": 0.0, "fee": fee,
                "errors": errors, "notes": [], "time": get("time") or "", "transaction_id": _row_id(r, ids),
                "asset_class": "FUND" if any(w in asset for w in FUND_WORDS) else "STOCK", "asset_type": asset or None,
                "source": "csv"}
        if kind in ("einzahlung", "auszahlung"):
            val = amount if amount is not None else gross_col
            if val is None or abs(val) < 0.005:
                errors.append("Betrag fehlt")
                val = 0.0
            item.update(isin=None, shares=None, price=None, tax=0.0, fee=0.0, gross_eur=round(abs(val), 2),
                        net=round(abs(val) if kind == "einzahlung" else -abs(val), 2))
            items.append(item)
            continue
        shares = abs(shares) if shares is not None else None
        price = abs(price) if price is not None else None
        tax_paid = abs(taxv)   # Quellen zeichnen Steuer unterschiedlich vor (Doku oben): immer als gezahlte Steuer
        if shares and price:
            gross = shares * price
            beleg = gross_col if gross_col is not None else amount
            # „1.000“ kann tausend oder eins heißen. Weicht der Betrag um mehr als das Doppelte ab, ist eine Zahl falsch
            # gelesen (Gebühr und Steuer erklären das nie)
            if kind in ("kauf", "verkauf") and beleg and not 0.5 <= gross / abs(beleg) <= 2:
                errors.append(f"Stück × Kurs ({gross:.2f} €) passt nicht zum Betrag ({abs(beleg):.2f} €), Tausenderpunkt?"
                              .replace(".", ","))
        elif gross_col is not None:
            gross = abs(gross_col)
        elif amount is not None:
            a = abs(amount)
            gross = a - fee if kind == "kauf" else (a + fee + tax_paid if kind == "verkauf" else a + tax_paid)
        else:
            gross = None
        if gross is None or gross <= 0:
            errors.append("Betrag nicht lesbar (Stück und Kurs oder Betrag fehlen)")
            gross = 0.0
        if kind != "dividende" and not shares:
            errors.append("Stückzahl fehlt")
        if not item["isin"]:
            errors.append("ISIN fehlt")
        if kind == "kauf":
            net = -(gross + fee)
            tax_paid = 0.0
        elif kind == "verkauf":
            net = gross - fee - tax_paid
        else:
            net = gross - tax_paid - fee
            if tax_paid:
                item["notes"].append("Quellensteuer und deutsche Steuer zusammen als Steuer gebucht")
        if price is None and shares:
            price = gross / shares
        item.update(shares=shares, price=price, gross_eur=round(gross, 2), tax=round(tax_paid, 2),
                    net=round(net, 2))
        items.append(item)
    items.extend({"file": file, "skip": f"{n} {'Zeile' if n == 1 else 'Zeilen'} übersprungen ({why})"}
                 for why, n in sorted(skipped.items()))
    if not any(i.get("kind") for i in items) and not any(i.get("errors") for i in items):
        raise CsvError("Keine lesbaren Buchungen gefunden")
    return items
