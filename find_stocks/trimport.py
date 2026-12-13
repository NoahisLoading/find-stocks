"""PDF-Abrechnungen und CSV-Transaktionsexporte von Trade Republic ins Depot einlesen.

Ablauf: `preview` liest die PDFs, erkennt Art, ISIN, Stückzahl, Kurs, Gebühr, Steuer und Datum und prüft, ob die
Abrechnung schon eingelesen wurde. Erst `book` bucht, in der Reihenfolge der Ausführung (Käufe vor Verkäufen am
selben Tag). Gebucht werden die echten Beträge der Abrechnung: Gebühr, einbehaltene Steuer und Quellensteuer statt
der Schätzungen der App. Grund und Gefühl fürs Trade-Journal lassen sich beim Import oder später eintragen.

Erkannt werden das ältere Layout (deutsche Zahlen, "2 Stk.", "ISIN: ...", "Ex-Tag") und das Layout seit 2026
(Punkt als Dezimaltrenner, "5.000000 Stücke", "Ex-Datum", Kurs-Zeilen wie "1.1539 USD/EUR"). Nicht eingelesen
werden Kosteninformationen, Stornos, Zinsen, Steuerkorrekturen, Vorabpauschalen (bucht die App selbst) und
Kapitalmaßnahmen: sie erscheinen als "übersprungen" mit Grund.

Doppelte Importe: jede Abrechnung bekommt einen Schlüssel (Order- bzw. Ausführungsnummer, sonst Art, ISIN, Datum,
Stückzahl und Betrag). Er steht nach dem Buchen in `tr_imports`. Zusätzlich warnt die Vorschau, wenn ein Kauf oder
Verkauf schon von Hand eingetragen aussieht; eine geschätzte Dividende der App wird durch die echte ersetzt.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import math
import re
import sqlite3
from datetime import date, datetime

import pandas as pd

from . import config, csvimport, data, dividends, portfolio, rules, tax, tradejournal, universe
from . import sql

SCHEMA = """
CREATE TABLE IF NOT EXISTS tr_imports (
    profile TEXT NOT NULL, doc_key TEXT NOT NULL, kind TEXT NOT NULL, isin TEXT, ticker TEXT, date TEXT,
    shares REAL, amount REAL, trade_ids TEXT, file TEXT, imported TEXT NOT NULL,
    PRIMARY KEY (profile, doc_key)
);
CREATE TABLE IF NOT EXISTS tr_isin (isin TEXT PRIMARY KEY, ticker TEXT NOT NULL, name TEXT, updated TEXT);
"""

KIND_LABEL = {"kauf": "Kauf", "verkauf": "Verkauf", "sparplan": "Sparplan", "dividende": "Dividende",
              "einzahlung": "Einzahlung", "auszahlung": "Auszahlung"}
CASH_KINDS = ("einzahlung", "auszahlung")
MAX_FILE_BYTES = 5_000_000
MAX_PDF_PAGES = 20
MAX_CSV_ROWS = 5_000
CSV_KINDS = {"BUY": "kauf", "SELL": "verkauf", "SAVINGS_PLAN": "sparplan",
             "SAVINGS_PLAN_EXECUTED": "sparplan", "DIVIDEND": "dividende", "DISTRIBUTION": "dividende"}


class ImportError_(ValueError):
    pass


def ensure_schema(conn: sqlite3.Connection) -> None:
    for stmt in SCHEMA.strip().rstrip(";").split(";"):
        conn.execute(stmt)


# ------------------------------------------------------------------ PDF -> Text

def extract_text(pdf: bytes) -> str:
    """Text aller Seiten. pypdf ist reines Python und steckt im Docker-Image."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(pdf))
    if len(reader.pages) > MAX_PDF_PAGES:   # Abrechnungen haben 1 bis 3 Seiten; große PDFs bremsen den Server
        raise ImportError_(f"PDF hat {len(reader.pages)} Seiten, höchstens {MAX_PDF_PAGES} erlaubt")
    return "\n".join((pg.extract_text() or "") for pg in reader.pages)


# ------------------------------------------------------------------ Zahlen, ISIN

_NUM = r"-?\d[\d.,]*"
_AMT = re.compile(rf"({_NUM})\s+([A-Z]{{3}})\b(?!/)")
_DATE = r"(\d{2}\.\d{2}\.\d{4})"


def to_num(s: str, de: bool = True) -> float:
    """'1.234,56' / '1,234.56' / '0.91' / '5.000000' -> float. `de`: Dokument schreibt deutsche Zahlen."""
    t = s.strip().replace("−", "-").replace(" ", "")
    neg = t.startswith("-")
    t = t.lstrip("+-")
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t:
        t = t.replace(",", "") if not de and re.fullmatch(r"\d{1,3}(,\d{3})+", t) else t.replace(",", ".")
    elif "." in t and de and re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "")
    v = float(t)
    return -v if neg else v


def _iso(d: str | None) -> str | None:
    if not d:
        return None
    return datetime.strptime(d, "%d.%m.%Y").date().isoformat()


def isin_ok(isin: str) -> bool:
    """Prüfziffer nach ISO 6166 (Luhn über die in Ziffern umgerechneten Zeichen)."""
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin or ""):
        return False
    digits = "".join(str(int(c, 36)) for c in isin[:-1])
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            d = d - 9 if d > 9 else d
        total += d
    return (10 - total % 10) % 10 == int(isin[-1])


# ------------------------------------------------------------------ Text -> Buchung

# Vorabpauschale: die App bucht sie selbst am ersten Werktag des Jahres (vorabpauschale.py). Die Abrechnung wird
# deshalb nicht gebucht (sonst doppelt), auch ohne echte Beispieldatei wäre das Lesen von Betrag und Steuer unsicher.
VAP_SKIP = ("Vorabpauschale: bucht die App selbst am ersten Werktag des Jahres (Depot › Steuer), die Abrechnung wird "
            "nicht zusätzlich gebucht. Weicht die Steuer ab, im Depot unter Steuer von Hand anpassen")

_SKIP = [
    (r"UMSATZÜBERSICHT|KONTOÜBERSICHT",
     "Kontoauszug (Sammelübersicht): bitte die einzelnen Abrechnungen je Order oder Dividende einlesen"),
    (r"STORNO|Stornierung", "Storno einer Abrechnung: bitte die ursprüngliche Buchung in der App von Hand prüfen"),
    (r"KOSTENINFORMATION|Kosteninformation|Ex-ante", "Kosteninformation vor der Order, keine Buchung"),
    (r"ZINSABRECHNUNG|Zinsabrechnung|Zinsen\b", "Zinsabrechnung (Zinsen aufs Guthaben bucht die App nicht)"),
    (r"Steuerkorrektur|STEUERKORREKTUR|Steuerliche Korrektur", "Steuerkorrektur: im Depot unter Steuer von Hand anpassen"),
    (r"Vorabpauschale|VORABPAUSCHALE", VAP_SKIP),
    (r"KAPITALMASSNAHME|Kapitalmaßnahme|Aktiensplit|Spin-?off|Ausbuchung|Einbuchung|Depotübertrag",
     "Kapitalmaßnahme oder Übertrag: bitte von Hand eintragen"),
]


def _kind(text: str) -> tuple[str | None, str | None, str]:
    """(Art, Grund fürs Überspringen, Ausführungsart)."""
    booked = bool(re.search(r"VERRECHNUNGSKONTO", text))
    for pat, why in _SKIP:
        if "Kosteninformation" in why and booked:
            continue   # Hinweis auf die Kosteninformation in einer echten Abrechnung
        if re.search(pat, text):
            return None, why, ""
    if re.search(r"Sparplanausführung|Sparplan\s*ausgeführt|Saveback|Round ?up", text, re.I):
        return "sparplan", None, "Sparplan"
    m = re.search(r"((?:Market|Limit|Stop-?Market|Stop-?Limit)-Order\s+)?Verkauf\s+am", text)
    if m:
        return "verkauf", None, (m.group(1) or "").strip()
    m = re.search(r"((?:Market|Limit|Stop-?Market|Stop-?Limit)-Order\s+)?\bKauf\s+am", text)
    if m:
        return "kauf", None, (m.group(1) or "").strip()
    if re.search(r"Dividende\s+mit|DIVIDENDE|Barausschüttung|Ausschüttung|AUSSCHÜTTUNG|Ertragsgutschrift", text):
        return "dividende", None, ""
    return None, "Keine Trade-Republic-Abrechnung erkannt (Kauf, Verkauf, Sparplan oder Dividende)", ""


def _section(text: str, start: str, ends: list[str]) -> str:
    m = re.search(start, text)
    if not m:
        return ""
    rest = text[m.end():]
    cut = min([x.start() for x in (re.search(e, rest) for e in ends) if x] or [len(rest)])
    return rest[:cut]


def _sum_lines(block: str, label: str, de: bool) -> float | None:
    vals = [to_num(m.group(1), de) for m in re.finditer(rf"(?:{label})[^\n]*?\s({_NUM})\s+EUR\b(?!/)", block)]
    return sum(vals) if vals else None


def parse_text(text: str, file: str = "") -> dict:
    """Eine Abrechnung als Text -> Buchungsvorschlag. Felder fehlen nie; `errors` sagt, was nicht lesbar war."""
    text = text.replace("\r", "").replace("\xa0", " ")
    out = {"file": file, "kind": None, "order_type": "", "isin": None, "name": None, "date": None, "ex_date": None,
           "pay_date": None, "shares": None, "price": None, "price_ccy": "EUR", "gross_eur": None, "fee": 0.0,
           "tax": 0.0, "withholding": 0.0, "fx_rate": None, "net": None, "doc_id": None, "errors": [], "notes": []}
    kind, skip, otype = _kind(text)
    if skip:
        out["skip"] = skip
        return out
    out["kind"], out["order_type"] = kind, otype

    totals = re.findall(rf"GESAMT\s+({_NUM})\s+([A-Z]{{3}})\b(?!/)", text)
    de = not any(re.search(r"\d\.\d{2}$", t[0]) for t in totals) or any(re.search(r"\d,\d{2}$", t[0]) for t in totals)

    isins = [x for x in re.findall(r"\b([A-Z]{2}[A-Z0-9]{9}\d)\b", text) if isin_ok(x)]
    out["isin"] = isins[0] if isins else None
    if not out["isin"]:
        out["errors"].append("ISIN nicht gefunden")

    # Positionsblock: von der Kopfzeile bis zur ersten GESAMT-Zeile
    pos_block = _section(text, r"POSITION\s+ANZAHL[^\n]*\n", [r"\bGESAMT\b", r"\bABRECHNUNG\b"]) or text
    m = re.search(rf"({_NUM})\s*(?:Stk\.|Stücke|Stück)", pos_block) or re.search(rf"({_NUM})\s*(?:Stk\.|Stücke|Stück)", text)
    if m:
        out["shares"] = abs(to_num(m.group(1), de))
        after = _AMT.search(pos_block[m.end():] if m.string is pos_block else text[m.end():])
        if after:
            out["price"], out["price_ccy"] = to_num(after.group(1), de), after.group(2)
    else:
        out["errors"].append("Stückzahl nicht gefunden")
    first = next((ln.strip() for ln in pos_block.split("\n") if ln.strip()), "")
    name = re.sub(rf"\s+{_NUM}\s*(?:Stk\.|Stücke|Stück).*$", "", first)
    name = re.sub(rf"(\s+{_NUM}\s+[A-Z]{{3}})+\s*$", "", name).strip()
    out["name"] = name or None

    gross = to_num(totals[0][0], de) if totals else None
    gross_ccy = totals[0][1] if totals else "EUR"

    abr = _section(text, r"\bABRECHNUNG\b", [r"\bBUCHUNG\b", r"VERRECHNUNGSKONTO"])
    if not abr:   # Layout ohne Überschrift: bis zur Buchung
        abr = _section(text, r"\bGESAMT\b", [r"\bBUCHUNG\b", r"VERRECHNUNGSKONTO"])
    fee = _sum_lines(abr, r"Fremdkostenzuschlag|Fremdkostenpauschale|Fremde Spesen|Gebühr|Provision|Orderentgelt|"
                          r"Transaktionskosten", de)
    out["fee"] = round(abs(fee), 2) if fee else 0.0
    t = _sum_lines(abr, r"Kapitalertrags?steuer|Solidaritätszuschlag|Kirchensteuer", de)
    out["tax"] = round(-t, 2) if t else 0.0     # Abzug positiv, Erstattung negativ

    fxm = re.search(rf"Zwischensumme\s+({_NUM})\s+([A-Z]{{3}})/([A-Z]{{3}})\s+({_NUM})\s+EUR", abr)
    if fxm:
        out["fx_rate"] = to_num(fxm.group(1), de)   # Fremdwährung je Euro
    qm = re.search(rf"Quellensteuer[^\n]*?\s({_NUM})\s+([A-Z]{{3}})\b(?!/)", abr)
    if qm:
        q = abs(to_num(qm.group(1), de))
        if qm.group(2) != "EUR":
            q = q / out["fx_rate"] if out["fx_rate"] else None
            if q is None:
                out["errors"].append("Quellensteuer in Fremdwährung ohne Umrechnungskurs")
        out["withholding"] = round(q or 0.0, 2)

    if gross is not None:
        if gross_ccy == "EUR":
            out["gross_eur"] = abs(gross)
        elif out["fx_rate"]:
            out["gross_eur"] = round(abs(gross) / out["fx_rate"], 2)
        else:
            out["errors"].append(f"Betrag in {gross_ccy} ohne Umrechnungskurs")
    elif out["shares"] and out["price"] and out["price_ccy"] == "EUR":
        out["gross_eur"] = round(out["shares"] * out["price"], 2)

    book = _section(text, r"VERRECHNUNGSKONTO[^\n]*\n", [r"\n\s*\n\s*\n", r"Seite \d", r"Dieses Dokument"])
    bm = re.search(rf"{_DATE}\s+({_NUM})\s+EUR", book) if book else None
    if bm:
        out["pay_date"] = _iso(bm.group(1))
        out["net"] = round(to_num(bm.group(2), de), 2)
    elif len(totals) > 1 or (totals and kind != "dividende"):
        last = [x for x in totals if x[1] == "EUR"]
        if last:
            out["net"] = round(to_num(last[-1][0], de), 2)
    if out["net"] is None:
        out["errors"].append("Gutschrift/Belastung nicht gefunden")
    elif kind == "dividende":
        # Brutto in Euro = Gutschrift + Steuer + Quellensteuer (unabhängig davon, wo umgerechnet wird)
        out["gross_eur"] = round(abs(out["net"]) + out["tax"] + out["withholding"], 2)
        out["errors"] = [e for e in out["errors"] if "Umrechnungskurs" not in e or "Quellensteuer" in e]
    if out["gross_eur"] is None and not any("Umrechnungskurs" in e for e in out["errors"]):
        out["errors"].append("Betrag nicht gefunden")

    dm = re.search(rf"\bam\s+{_DATE}", text)
    out["date"] = _iso(dm.group(1)) if dm else None
    em = re.search(rf"Ex-(?:Tag|Datum)\s+{_DATE}", text)
    out["ex_date"] = _iso(em.group(1)) if em else None
    if kind == "dividende":
        out["date"] = out["pay_date"] or out["date"]
    if not out["date"]:
        hm = re.search(rf"DATUM\s+{_DATE}", text)
        out["date"] = _iso(hm.group(1)) if hm else out["pay_date"]
    if not out["date"]:
        out["errors"].append("Datum nicht gefunden")

    ids = [m.group(2) for m in re.finditer(r"\b(ORDER|AUSFÜHRUNG|SPARPLAN)\s+([0-9A-Za-z]{4,}(?:-[0-9A-Za-z]{2,})+)", text)]
    out["doc_id"] = ids[-1] if ids else None

    _plausible(out)
    return out


def _plausible(o: dict) -> None:
    """Passen Kurs, Betrag, Gebühr, Steuer und Buchung zusammen? Sonst Hinweis 'bitte prüfen'."""
    if o["errors"] or o["gross_eur"] is None or o["net"] is None:
        return
    if o["kind"] in ("kauf", "sparplan"):
        expect = -(o["gross_eur"] + o["fee"])
    elif o["kind"] == "verkauf":
        expect = o["gross_eur"] - o["fee"] - o["tax"]
    else:
        expect = o["gross_eur"] - o["withholding"] - o["tax"]
    if abs(abs(expect) - abs(o["net"])) > 0.03:
        o["notes"].append(f"Beträge passen nicht ganz zusammen (gerechnet {tax._de(abs(expect))} €, gebucht "
                          f"{tax._de(abs(o['net']))} €). Bitte mit der Abrechnung vergleichen.")
    if o["shares"] and o["price"] and o["price_ccy"] == "EUR" and o["kind"] != "dividende":
        if abs(o["shares"] * o["price"] - o["gross_eur"]) > max(0.05, o["gross_eur"] * 0.01):
            o["notes"].append("Stückzahl × Kurs weicht vom Betrag ab. Bitte prüfen.")


def doc_key(o: dict) -> str:
    if o.get("transaction_id"):
        return "csv:" + o["transaction_id"]
    if o.get("doc_id"):
        return f"{o['kind']}:{o['doc_id']}"
    raw = f"{o['kind']}|{o['isin']}|{o['date']}|{o['ex_date']}|{o['shares']:.6f}|{o['net']}" if o.get("shares") is not None \
        else f"{o['kind']}|{o['isin']}|{o['date']}|{o['net']}"
    return o["kind"] + ":" + hashlib.sha1(raw.encode()).hexdigest()[:16]


def parse_csv(raw: bytes | str, file: str) -> list[dict]:
    """Offiziellen TR-Transaktionsexport lesen. Der Betrag ist brutto, Gebühren und Steuern sind vorzeichenbehaftet."""
    text = raw.decode("utf-8-sig") if isinstance(raw, (bytes, bytearray)) else raw.removeprefix("\ufeff")
    header = text.split("\n", 1)[0]
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=";" if ";" in header else ",", strict=True)
    if reader.fieldnames is None:
        raise ImportError_("Leere CSV-Datei")
    reader.fieldnames = [field.strip().lower() for field in reader.fieldnames]
    required = {"date", "type", "symbol", "shares", "amount", "fee", "tax", "currency",
                "asset_class", "account_type", "transaction_id"}
    missing = required - set(reader.fieldnames)
    if missing or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ImportError_("Ungültige CSV-Spalten" + (": " + ", ".join(sorted(missing)) + " fehlen" if missing else ""))
    items = []
    corrections = set()
    skipped = {}
    for number, row in enumerate(reader, 2):
        if number > MAX_CSV_ROWS + 1:
            raise ImportError_(f"Mehr als {MAX_CSV_ROWS} CSV-Zeilen. Bitte in kürzeren Zeiträumen exportieren.")
        name = f"{file} · Zeile {number}"
        if None in row or any(value is None for value in row.values()):
            items.append({"file": name, "errors": ["CSV-Zeile hat eine falsche Anzahl Spalten"]})
            continue
        r = {key: value.strip() for key, value in row.items()}
        kind = CSV_KINDS.get(r["type"].upper())
        account, asset, currency = (r[key].upper() for key in ("account_type", "asset_class", "currency"))
        isin = r["symbol"].upper()
        if any(tag in r["type"].upper() for tag in ("CORRECT", "CANCEL", "REVERS")) and account == "DEFAULT":
            corrections.add(isin)
        reason = None
        if account != "DEFAULT":
            reason = "Anderes Konto"
        elif "VORAB" in r["type"].upper():
            reason = VAP_SKIP
        elif not kind:
            reason = r["type"] or "Unbekannte Buchungsart"
        elif asset not in ("STOCK", "FUND"):
            reason = "Andere Wertpapierart"
        elif currency != "EUR":
            reason = "Abrechnung in Fremdwährung"
        if reason:
            skipped[reason] = skipped.get(reason, 0) + 1
            continue
        errors = []
        item = {"file": name, "transaction_id": r["transaction_id"], "kind": kind, "isin": isin,
                "date": r["date"], "name": r.get("name") or isin, "price_ccy": "EUR",
                "ex_date": None, "withholding": 0.0, "errors": errors, "notes": [],
                "asset_class": asset, "time": r.get("datetime") or ""}
        try:
            amount, fee, tax_amount = (float(r[key].replace(",", ".") or ("nan" if key == "amount" else "0"))
                                       for key in ("amount", "fee", "tax"))
            shares = abs(float(r["shares"].replace(",", "."))) if r["shares"] else None
            gross = round(-amount if kind in ("kauf", "sparplan") else amount, 2)
            if fee > 0 or (kind in ("kauf", "sparplan") and tax_amount != 0) or (kind == "dividende" and fee != 0):
                raise ValueError
            item.update(shares=shares, gross_eur=gross, fee=-fee, tax=-tax_amount,
                        net=round(amount + fee + tax_amount, 2))
            if kind == "dividende" and (not isin.startswith("DE") or r.get("original_currency", "").upper() not in ("", "EUR")):
                # Der Export trennt deutsche Steuer und Quellensteuer nicht verlässlich.
                item["pdf_required"] = "Bitte die PDF-Abrechnung für diese Dividende einlesen"
            if r.get("price") and kind != "dividende":
                stated_price = float(r["price"].replace(",", "."))
                if not math.isfinite(stated_price) or shares is None or stated_price <= 0 or \
                        abs(stated_price * shares - gross) > max(0.05, gross * 0.001):
                    errors.append("Stückzahl, Kurs und Bruttobetrag passen nicht zusammen")
        except ValueError:
            errors.append("Betrag, Gebühr, Steuer oder Stückzahl ungültig")
        items.append(item)
    for item in items:
        if item.get("isin") in corrections:
            item["pdf_required"] = "CSV enthält eine Korrektur für dieses Wertpapier. Bitte die PDF-Abrechnung prüfen"
    items.extend({"file": file, "skip": f"{count} CSV-Zeilen übersprungen ({reason})"}
                 for reason, count in sorted(skipped.items()))
    return items


def _parse_any_csv(raw: bytes | str, name: str) -> list[dict]:
    """Trade-Republic-Export am Spaltensatz erkennen, sonst den allgemeinen Umzugs-Import (Parqet, Portfolio
    Performance, eigene Tabelle) nehmen."""
    text = raw.decode("utf-8-sig", errors="replace") if isinstance(raw, (bytes, bytearray)) else raw
    head = text.split("\n", 1)[0].lower()
    if all(c in head for c in ("transaction_id", "account_type", "asset_class")):
        return parse_csv(raw, name)
    return csvimport.parse(raw, name)


def _validate_item(it: dict) -> None:
    """Auch beim Buchen die normalisierten Felder prüfen, unabhängig vom Dateiformat."""
    if it.get("kind") in CASH_KINDS:
        try:
            if date.fromisoformat(it["date"]).isoformat() != it["date"] or not math.isfinite(it["gross_eur"]) \
                    or it["gross_eur"] <= 0 or not re.fullmatch(r"[a-zA-Z0-9-]{1,100}", it.get("transaction_id") or ""):
                raise ValueError
        except (ValueError, TypeError, KeyError):
            it["errors"].append("Datum, Betrag oder Kennung ungültig")
        return
    try:
        if it["kind"] not in KIND_LABEL or not isin_ok(it["isin"] or "") or date.fromisoformat(it["date"]).isoformat() != it["date"]:
            raise ValueError
        for field in ("gross_eur", "fee", "tax", "withholding", "net"):
            if not math.isfinite(it[field]):
                raise ValueError
        if it["gross_eur"] <= 0 or it["fee"] < 0 or it["withholding"] < 0:
            raise ValueError
        shares = it.get("shares")
        if (shares is None and it["kind"] != "dividende") or (shares is not None and (not math.isfinite(shares) or shares <= 0)):
            raise ValueError
        if it.get("transaction_id") is not None:
            if not re.fullmatch(r"[a-zA-Z0-9-]{1,100}", it["transaction_id"]) or it.get("asset_class") not in ("STOCK", "FUND"):
                raise ValueError
            sign = -1 if it["kind"] in ("kauf", "sparplan") else 1
            expected = sign * it["gross_eur"] - it["fee"] - it["tax"] - it["withholding"]
            if abs(expected - it["net"]) > 0.005:
                it["errors"].append("Bruttobetrag, Abzüge und Nettobetrag stimmen nicht überein")
        if it.get("price") is not None and (not math.isfinite(it["price"]) or it["price"] < 0):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        it["errors"].append("Datum, ISIN, Transaktions-ID oder Buchungswerte ungültig")


def _fingerprint(it: dict, amount: str) -> tuple:
    """Gemeinsame Merkmale für CSV und PDF. PDF-Ausführungsnummer und CSV-ID können sich unterscheiden."""
    kind = "kauf" if it["kind"] == "sparplan" else it["kind"]
    shares = None if kind in ("dividende", *CASH_KINDS) else round(it["shares"] or 0, 6)
    return kind, it["isin"], it["date"], shares, round(abs(it[amount] or 0) * 100)


# ------------------------------------------------------------------ ISIN -> Ticker

def remember_ticker(conn: sqlite3.Connection, isin: str, ticker: str, name: str | None = None) -> None:
    ensure_schema(conn)
    sql.upsert(conn, "tr_isin", (isin, ticker, name, date.today().isoformat()))


def resolve_ticker(conn: sqlite3.Connection, isin: str | None, lookup=None) -> tuple[str | None, str]:
    """(Ticker, Quelle). Reihenfolge: früher zugeordnet, ETF-Liste, Trade-Republic-Liste, Yahoo-Suche."""
    if not isin:
        return None, ""
    ensure_schema(conn)
    r = conn.execute("SELECT ticker FROM tr_isin WHERE isin=?", (isin,)).fetchone()
    if r:
        return r["ticker"], "zugeordnet"
    for e in config.settings().get("savings", {}).get("etfs", []):
        if e.get("isin") == isin:
            return e["ticker"], "ETF-Liste"
    from . import tr_universe

    d = tr_universe._load() or {}
    hits = [t for t, v in d.get("tickers", {}).items() if v.get("isin") == isin]
    if hits:
        return sorted(hits, key=lambda t: (not t.endswith(".DE"), t))[0], "TR-Liste"
    lookup = lookup or universe.isin_to_ticker
    try:
        t = lookup(isin, "de" if isin.startswith("DE") else "us")
    except Exception:  # noqa: BLE001  (Yahoo nicht erreichbar)
        t = None
    return (t, "Yahoo-Suche") if t else (None, "")


# ------------------------------------------------------------------ Vorschau

def _fx_at(conn: sqlite3.Connection, currency: str, on: str) -> float:
    fx = data.fx_rate(conn, currency, pd.Timestamp(on))
    from . import markets
    if not markets.fx_plausible(currency, fx):
        raise ImportError_(f"Wechselkurs {currency}→EUR unplausibel ({fx:.4f})")
    return fx


def _signal(conn: sqlite3.Connection, ticker: str, on: str) -> dict | None:
    """Signal der App für diesen Kauf (bis 7 Tage vorher): liefert Setup, Stop, Ziel und Horizont."""
    r = conn.execute("SELECT * FROM signal_journal WHERE ticker=? AND side='long' AND date BETWEEN ? AND ? "
                     "ORDER BY date DESC LIMIT 1", (ticker, sql.shift_day(on, -7), on)).fetchone()
    return dict(r) if r else None


def _manual_twin(conn: sqlite3.Connection, profile: str, it: dict, linked: set[int]) -> dict | None:
    """Ein von Hand eingetragener Trade, der genauso aussieht (gleiche Aktie, Art, Stückzahl, ±3 Tage)."""
    action = "verkauf" if it["kind"] == "verkauf" else "kauf"
    rows = conn.execute("SELECT t.* FROM trades t WHERE profile=? AND ticker=? AND action=? AND date BETWEEN ? AND ?",
                        (profile, it["ticker"], action, sql.shift_day(it["date"], -3), sql.shift_day(it["date"], 3))).fetchall()
    for r in rows:
        if r["id"] not in linked and abs(r["shares"] - it["shares"]) < 1e-4:
            return dict(r)
    return None


def _estimated_dividends(conn: sqlite3.Connection, profile: str, it: dict) -> list[dict]:
    """Von der App geschätzte Dividenden (Yahoo, Gutschrift am Ex-Tag), die diese Abrechnung ersetzt.
    Der Tageslauf schreibt je Position gut: bei mehreren Käufen derselben Aktie gibt es mehrere Schätzungen
    für eine einzige Abrechnung. Alle vom selben Ex-Tag werden ersetzt."""
    if not it.get("ticker"):
        return []
    ex = it.get("ex_date")
    # Die Schätzung steht auf dem Ex-Tag oder, wenn der Zahltag bekannt war, auf dem Zahltag (bis 45 Tage danach)
    q = ("SELECT * FROM trades WHERE profile=? AND ticker=? AND action='dividende' AND reason='Dividende' AND "
         + "date BETWEEN ? AND ? ORDER BY date " + ("ASC" if ex else "DESC") + ", id")
    hi = it["date"]
    lo, hi = (sql.shift_day(ex, -5), max(sql.shift_day(ex, 5), min(sql.shift_day(ex, 45), sql.shift_day(hi, 5)))) if ex \
        else (sql.shift_day(hi, -45), hi)
    rows = [dict(r) for r in conn.execute(q, (profile, it["ticker"], lo, hi)).fetchall()]
    return [r for r in rows if r["date"] == rows[0]["date"]] if rows else []


def _active_plan(conn: sqlite3.Connection, profile: str, ticker: str) -> bool:
    try:
        return bool(conn.execute("SELECT 1 FROM savings_plans WHERE profile=? AND ticker=? AND active=1",
                                 (profile, ticker)).fetchone())
    except sqlite3.OperationalError:
        return False


def preview(conn: sqlite3.Connection, profile: str, files: list[tuple[str, bytes | str]], lookup=None) -> dict:
    """PDF-Abrechnungen oder CSV-Transaktionsexporte lesen und prüfen, ohne zu buchen."""
    ensure_schema(conn)
    prof = portfolio.get_profile(conn, profile)
    items = []
    for name, raw in files:
        if len(raw) > MAX_FILE_BYTES:
            items.append({"file": name, "status": "fehler", "errors": ["Datei größer als 5 MB"], "notes": []})
            continue
        if name.lower().endswith(".csv"):
            try:
                items.extend(_parse_any_csv(raw, name))
            except (UnicodeDecodeError, csv.Error, ImportError_, csvimport.CsvError) as exc:
                items.append({"file": name, "status": "fehler", "errors": [f"CSV nicht lesbar ({exc})"], "notes": []})
            continue
        if isinstance(raw, (bytes, bytearray)):
            try:
                text = extract_text(bytes(raw))
            except Exception as exc:  # noqa: BLE001
                items.append({"file": name, "status": "fehler", "errors": [f"PDF nicht lesbar ({exc})"], "notes": []})
                continue
        else:
            text = raw
        items.append(parse_text(text, name))
    if len(items) > MAX_CSV_ROWS + 60:
        raise ImportError_("Bitte weniger Einträge auf einmal lesen")
    items.sort(key=lambda x: (x.get("kind") is None, _order(x)))   # wie ausgeführt; Unlesbares ans Ende
    return _check(conn, prof, items, lookup)


def _check(conn: sqlite3.Connection, prof: dict, items: list[dict], lookup=None, *, resolve: bool = True) -> dict:
    profile = prof["name"]
    known = {r["doc_key"]: dict(r) for r in conn.execute("SELECT * FROM tr_imports WHERE profile=?", (profile,))}
    linked = {int(x) for row in known.values() for x in (row["trade_ids"] or "").split(",") if x}
    tickers_by_isin = {}
    seen_by_format = {True: set(), False: set()}
    for key, row in known.items():
        seen_by_format[key.startswith("csv:")].add(_fingerprint(row, "amount"))
    held: dict[str, float] = {}
    for p in portfolio.open_positions(conn, profile):
        if p["side"] == "long" and p["instrument"] in ("aktie", "etf", "etc", "fonds"):
            held[p["ticker"]] = held.get(p["ticker"], 0.0) + p["shares"]
    seen: set[str] = set()
    # Bei gleichem Vorgang in derselben Auswahl hat die detailliertere PDF-Abrechnung Vorrang.
    for it in sorted(items, key=lambda x: bool(x.get("transaction_id"))):
        it.setdefault("notes", [])
        it.setdefault("errors", [])
        if it.get("status") == "fehler":
            continue
        if it.get("skip"):
            it.update(status="übersprungen", on=False)
            if VAP_SKIP in it["skip"]:
                it["notes"].append(_vap_note(conn, profile))
            continue
        if not it["errors"]:
            _validate_item(it)
        if it["errors"]:
            it.update(status="fehler", on=False)
            continue
        it["key"] = doc_key(it)
        it["label"] = KIND_LABEL[it["kind"]]
        it["on"] = True
        it["status"] = "neu"
        if it["key"] in known:
            k = known[it["key"]]
            it.update(status="doppelt", on=False)
            it["notes"].insert(0, f"Schon eingelesen am {k['imported'][:10]}" + (f" ({k['file']})" if k.get("file") else ""))
            continue
        if it["key"] in seen:
            it.update(status="doppelt", on=False)
            it["notes"].insert(0, "Dieselbe Abrechnung ist in dieser Auswahl zweimal enthalten")
            continue
        seen.add(it["key"])
        is_csv = bool(it.get("transaction_id"))
        fingerprint = _fingerprint(it, "net")
        if fingerprint in seen_by_format[not is_csv]:
            it.update(status="doppelt", on=False)
            it["notes"].insert(0, "PDF und CSV enthalten einen Vorgang mit denselben Buchungsdaten")
            continue
        if it.get("pdf_required"):
            it.update(status="fehler", on=False)
            it["errors"].append(it["pdf_required"])
            continue
        seen_by_format[is_csv].add(fingerprint)
        if it["kind"] in CASH_KINDS:
            it.setdefault("ticker", None)
            continue
        if not it.get("ticker") and resolve:
            isin = it["isin"]
            if isin not in tickers_by_isin:
                tickers_by_isin[isin] = resolve_ticker(conn, isin, lookup)
            it["ticker"], it["ticker_source"] = tickers_by_isin[isin]
        if not it.get("ticker"):
            it.update(status="pruefen", on=False)
            it["notes"].append("Kürzel unbekannt: bitte eintragen (z. B. SAP.DE, AAPL), dann ist der Eintrag ausgewählt")
    # Bestände der Reihe nach fortschreiben: Verkäufe brauchen eine offene Position
    for it in sorted([x for x in items if x.get("status") in ("neu", "pruefen")], key=_order):
        if not it.get("ticker"):
            continue
        if it["kind"] == "sparplan" and _active_plan(conn, profile, it["ticker"]):
            it["on"] = False
            it["notes"].append("Läuft in der App schon als Sparplan und würde doppelt zählen. Nur ankreuzen, wenn du "
                               "den Sparplan dort löschst.")
        if it["kind"] in ("kauf", "sparplan", "verkauf"):
            twin = _manual_twin(conn, profile, it, linked)
            if twin:
                it["on"] = False
                it["status"] = "pruefen"
                it["twin"] = twin["id"]
                it["notes"].append(f"Sieht aus wie dein Eintrag vom {twin['date']} ({twin['shares']:g} Stück). Nur "
                                   "ankreuzen, wenn es ein weiterer Trade ist.")
                if it["kind"] != "verkauf":
                    held[it["ticker"]] = held.get(it["ticker"], 0.0)   # schon im Bestand enthalten
                continue
        if it["kind"] in ("kauf", "sparplan"):
            if it["on"]:
                held[it["ticker"]] = held.get(it["ticker"], 0.0) + it["shares"]
        elif it["kind"] == "verkauf":
            have = held.get(it["ticker"], 0.0)
            if have + 1e-6 < it["shares"]:
                it.update(status="fehler", on=False)
                it["errors"].append(f"Im Depot der App {'nur ' + format(have, 'g') if have else 'keine'} Stück "
                                    f"{it['ticker']}. Erst den Kauf einlesen oder eintragen.")
            else:
                held[it["ticker"]] = have - it["shares"]
        elif it["kind"] == "dividende":
            ests = _estimated_dividends(conn, profile, it)
            if ests:
                it["replaces"] = ests[0]["id"]
                n = len(ests)
                it["notes"].append(f"Ersetzt {'die geschätzte Gutschrift' if n == 1 else f'{n} geschätzte Gutschriften'} "
                                   f"der App vom {ests[0]['date']} "
                                   f"({tax._de(sum(e['net_pnl'] or 0 for e in ests))} €)")
    ok = [x for x in items if x.get("on")]
    return {"items": items, "count": len(items), "bookable": len(ok),
            "sum": {k: round(sum(x["net"] or 0 for x in ok if x["kind"] == k), 2) for k in KIND_LABEL},
            "cash": prof["cash"]}


def _vap_note(conn: sqlite3.Connection, profile: str) -> str:
    """Hinweis, welche Vorabpauschalen die App in diesem Profil schon gebucht hat."""
    rows = conn.execute("SELECT substr(date,1,4) y, COALESCE(SUM(gross_pnl),0) v, COALESCE(SUM(tax),0) t FROM trades "
                        "WHERE profile=? AND action='vorabpauschale' GROUP BY substr(date,1,4) ORDER BY 1",
                        (profile,)).fetchall()
    if not rows:
        return "Die App hat in diesem Profil noch keine Vorabpauschale gebucht."
    return "Schon von der App gebucht: " + "; ".join(
        f"{int(r['y']) - 1}: {tax._de(r['v'])} €, Steuer {tax._de(r['t'])} €" for r in rows) + "."


def _order(it: dict) -> tuple:
    day = it.get("date") or ""
    rank = {"einzahlung": -1, "kauf": 0, "sparplan": 0, "dividende": 1, "verkauf": 2, "auszahlung": 3}.get(it.get("kind"), 3)
    # Originalzeitpunkte nutzen. PDFs ohne Uhrzeit behalten die bisherige Reihenfolge.
    fallback = day + ("T00:00:00" if rank <= 0 else "T23:59:59")
    return day, it.get("time") or fallback, rank


# ------------------------------------------------------------------ Buchen

def book(conn: sqlite3.Connection, profile: str, items: list[dict], lookup=None) -> dict:
    """Ausgewählte Vorschläge erneut auf Plausibilität und Dubletten prüfen und atomar ins Depot buchen."""
    ensure_schema(conn)
    if len(items) > MAX_CSV_ROWS + 60:
        raise ImportError_("Bitte weniger Einträge auf einmal buchen")
    fields = ("file", "kind", "order_type", "isin", "name", "date", "ex_date", "pay_date", "shares", "price", "price_ccy",
              "gross_eur", "fee", "tax", "withholding", "fx_rate", "net", "doc_id", "errors", "skip",
              "transaction_id", "asset_class", "asset_type", "time", "pdf_required")
    chosen = []
    for raw in items:
        if not raw.get("on"):
            continue
        it = {k: raw.get(k) for k in fields}
        it["errors"] = list(it["errors"] or [])
        it["notes"] = []
        it["ticker"] = (raw.get("ticker") or "").strip().upper() or None
        if not it["errors"] and not it["skip"] and it["ticker"] is None and isin_ok(it["isin"] or ""):
            it["ticker"], it["ticker_source"] = resolve_ticker(conn, it["isin"], lookup)
        chosen.append((it, raw.get("journal") or {}, bool(raw.get("twin"))))
    done, failed = [], []
    # Wer gleichzeitig dieselben Unterlagen importiert, muss den Dublettenabgleich nach der ersten Buchung ausführen.
    with conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        else:
            conn.execute("UPDATE profiles SET name=name WHERE name=?", (profile,))
        prof = portfolio.get_profile(conn, profile)
        checked = _check(conn, prof, [c[0] for c in chosen], resolve=False)["items"]
        for (_, journal, twin_ok), chk in sorted(zip(chosen, checked), key=lambda x: _order(x[1])):
            if chk["status"] == "pruefen" and chk.get("twin") and twin_ok and chk["ticker"]:
                chk["status"] = "neu"   # bewusst als weiterer Trade angekreuzt
            cash = chk.get("kind") in CASH_KINDS
            if chk["status"] != "neu" or (not cash and not chk.get("ticker")) or (not chk["on"] and not twin_ok):
                failed.append({"file": chk.get("file"), "error": "; ".join(chk.get("errors") or chk.get("notes") or [chk["status"]])})
                continue
            conn.execute("SAVEPOINT import_row")
            try:
                res = _book_one(conn, profile, chk, journal)
                if not cash:
                    remember_ticker(conn, chk["isin"], chk["ticker"], chk.get("name"))
                conn.execute("INSERT INTO tr_imports VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                             (profile, chk["key"], chk["kind"], chk["isin"], chk["ticker"], chk["date"], chk.get("shares"),
                              chk["net"], ",".join(str(x) for x in res["trade_ids"]), chk.get("file"),
                              datetime.now().isoformat(timespec="seconds")))
            except (ValueError, RuntimeError, sqlite3.IntegrityError) as exc:
                conn.execute("ROLLBACK TO import_row")
                failed.append({"file": chk.get("file"), "error": str(exc)})
            else:
                done.append({"file": chk.get("file"), "kind": chk["kind"], "ticker": chk["ticker"], "date": chk["date"], **res})
            finally:
                conn.execute("RELEASE import_row")
    return {"booked": done, "failed": failed, "cash": portfolio.get_profile(conn, profile)["cash"]}


def _book_one(conn: sqlite3.Connection, profile: str, it: dict, journal: dict) -> dict:
    if it["kind"] in CASH_KINDS:
        return _book_cash(conn, profile, it)
    sec = universe.ensure_security(conn, it["ticker"], commit=False)
    ccy = sec["currency"]
    if it["kind"] in ("kauf", "sparplan"):
        return _book_buy(conn, profile, it, journal, sec, ccy)
    if it["kind"] == "verkauf":
        return _book_sell(conn, profile, it, journal, ccy)
    return _book_dividend(conn, profile, it, ccy)


def _book_cash(conn, profile, it) -> dict:
    """Ein- oder Auszahlung: Cash und Kapital ändern sich, für die Rendite ein Geldfluss von außen."""
    amount = it["gross_eur"] if it["kind"] == "einzahlung" else -it["gross_eur"]
    p = portfolio.get_profile(conn, profile)
    if amount < 0 and -amount > p["cash"] + 0.005:
        raise ValueError(f"Auszahlung {tax._de(-amount)} € größer als das Cash im Profil ({tax._de(p['cash'])} €)")
    conn.execute("UPDATE profiles SET capital=capital+?, cash=cash+? WHERE name=?", (amount, amount, profile))
    conn.execute("INSERT INTO deposits (profile, date, amount, source) VALUES (?,?,?,?)",
                 (profile, it["date"], amount, "CSV-Import"))
    return {"trade_ids": [], "deposit": amount, "amount": round(amount, 2)}


def _book_buy(conn, profile, it, journal, sec, ccy) -> dict:
    fx = 1.0 if ccy == "EUR" else _fx_at(conn, ccy, it["date"])
    price = it["gross_eur"] / it["shares"] / fx          # Kurs in Handelswährung des Tickers
    instrument = rules.instrument_of(it["ticker"], it.get("name") or sec.get("name"), it.get("asset_class"),
                                     it.get("asset_type"))
    sig = _signal(conn, it["ticker"], it["date"]) if instrument == "aktie" else None
    if it["kind"] == "sparplan" or instrument in ("etf", "etc", "fonds"):
        horizon, setup, stop, tp1, k = "kern", "manuell", None, None, None
    elif sig:
        horizon, setup, stop, tp1, k = sig["horizon"], sig["setup"], sig["stop"], sig["tp1"], sig.get("k")
    else:
        horizon, setup, stop, tp1, k = "mittel", "manuell", None, None, None
    j = dict(journal)
    if not j.get("grund"):
        j["grund"] = "Langfristig (Kern, Sparplan)" if horizon == "kern" else ("Signal der App" if sig else None)
    p = portfolio.get_profile(conn, profile)
    need = round(it["gross_eur"] + it["fee"] - p["cash"], 2)
    deposit = 0.0
    if need > 0:
        # Geld kam von außen (Einzahlung): wie im Wochenbericht empfohlen das Startkapital mit anheben
        deposit = need
        conn.execute("UPDATE profiles SET capital=capital+?, cash=cash+? WHERE name=?", (deposit, deposit, profile))
        # Datum merken: der Wochenbericht rechnet die Einzahlung nicht als Gewinn und legt sie im ETF-Vergleich
        # erst ab diesem Tag an
        conn.execute("INSERT INTO deposits (profile, date, amount, source) VALUES (?,?,?,?)",
                     (profile, it["date"], deposit, "TR-Abrechnung"))
    pos = portfolio.buy(conn, profile, it["ticker"], it["shares"], price, instrument=instrument, horizon=horizon,
                        setup=setup, stop=stop, tp1=tp1, k=k, currency=ccy, fx=fx, on=it["date"], journal=j,
                        fee=it["fee"], commit=False)
    conn.execute("UPDATE trades SET reason=? WHERE id=?", (setup if sig else "TR-Abrechnung", pos["trade_id"]))
    return {"trade_ids": [pos["trade_id"]], "position_id": pos["id"], "deposit": deposit,
            "signal": sig["setup"] if sig else None, "amount": -round(it["gross_eur"] + it["fee"], 2)}


def _book_sell(conn, profile, it, journal, ccy) -> dict:
    fx = 1.0 if ccy == "EUR" else _fx_at(conn, ccy, it["date"])
    price = it["gross_eur"] / it["shares"] / fx
    left, ids, net = it["shares"], [], 0.0
    charged_fee, charged_tax, credited_cash = 0.0, 0.0, 0.0
    while left > 1e-9:
        pos = portfolio.find_position(conn, profile, it["ticker"], securities_only=True)
        part = min(left, pos["shares"])
        fraction_sold = (it["shares"] - left + part) / it["shares"]
        total_fee = round(it["fee"] * fraction_sold, 2)
        total_tax = round(it["tax"] * fraction_sold, 2)
        r = portfolio.sell(conn, profile, it["ticker"], price, fx, part, reason="TR-Abrechnung", on=it["date"],
                           journal=journal, fee=round(total_fee - charged_fee, 2),
                           actual_tax=round(total_tax - charged_tax, 2), commit=False,
                           securities_only=True)
        charged_fee, charged_tax = total_fee, total_tax
        credited_cash += r["cash_back"] - r["tax"]
        ids.append(r["trade_id"])
        net += r["net"]
        left -= part
    amount = round(it["gross_eur"] - it["fee"] - it["tax"], 2)
    adjustment = round(amount - credited_cash, 2)
    if adjustment:
        conn.execute("UPDATE profiles SET cash=cash+? WHERE name=?", (adjustment, profile))
    return {"trade_ids": ids, "amount": amount, "net_pnl": round(net, 2)}


def _book_dividend(conn, profile, it, ccy) -> dict:
    prof = portfolio.get_profile(conn, profile)
    ex = it.get("ex_date") or it["date"]
    pos = conn.execute("SELECT * FROM positions WHERE profile=? AND ticker=? AND entry_date<=? ORDER BY open DESC, id DESC "
                       "LIMIT 1", (profile, it["ticker"], ex)).fetchone()
    pos = dict(pos) if pos else None
    instrument = pos["instrument"] if pos else rules.instrument_of(it["ticker"], it.get("name"), it.get("asset_class"))
    gross, qst, de_tax, net = it["gross_eur"], it["withholding"], it["tax"], it["net"]
    year = int(it["date"][:4])
    ests = _estimated_dividends(conn, profile, it)
    est = ests[0] if ests else None
    st = tax._state(conn, profile, year, prof["allowance"])
    if est:
        # Alle geschätzten Gutschriften ersetzen (eine je Position): Cash und gezahlte Steuer um die Differenz
        # korrigieren, die Abrechnung bleibt als eine Buchung stehen, die übrigen Schätzungen entfallen
        w, _ = dividends.withholding(it["ticker"], instrument)
        est_de = sum((e["tax"] or 0.0) - (e["gross_pnl"] or 0.0) * w for e in ests)
        est_net = sum(e["net_pnl"] or 0.0 for e in ests)
        est_year = int(str(est["date"])[:4])
        if est_year != year:
            # Schätzung lag in einem anderen Steuerjahr (Ex-Tag im Dezember, Zahltag im Januar): dort zurückdrehen
            # (Freibetrag und Topf wie eine Stornobuchung, gezahlte Steuer genau um die geschätzte Steuer) und die
            # Abrechnung im Jahr des Zahltags neu verrechnen
            old = tax._state(conn, profile, est_year, prof["allowance"])
            paid = old["tax_paid"]
            base = sum(tax.taxable_part(e["gross_pnl"] or 0.0, instrument) for e in ests)
            tax.apply(old, -base, False, prof["allowance"], prof.get("church_tax", 0.0))
            old["tax_paid"] = paid - est_de
            tax._save(conn, old)
            st = tax._state(conn, profile, year, prof["allowance"])
            r = dividends.net_dividend(st, gross, it["ticker"], instrument, prof["allowance"], prof.get("church_tax", 0.0))
            st["tax_paid"] += de_tax - r["tax"]
        else:
            st["tax_paid"] += de_tax - est_de
        tax._save(conn, st)
        conn.execute("UPDATE profiles SET cash=cash+? WHERE name=?", (net - est_net, profile))
        conn.execute("UPDATE trades SET date=?, gross_pnl=?, tax=?, net_pnl=?, shares=?, reason='Dividende (TR-Abrechnung)' "
                     "WHERE id=?", (it["date"], gross, round(qst + de_tax, 2), net,
                                    it.get("shares") or sum(e["shares"] or 0 for e in ests), est["id"]))
        for e in ests[1:]:
            conn.execute("DELETE FROM trades WHERE id=?", (e["id"],))
        trade_id = est["id"]
    else:
        # Freibetrag und Töpfe wie im Dividenden-Kalender fortschreiben, die gezahlte Steuer auf die Abrechnung setzen
        r = dividends.net_dividend(st, gross, it["ticker"], instrument, prof["allowance"], prof.get("church_tax", 0.0))
        st["tax_paid"] += de_tax - r["tax"]
        tax._save(conn, st)
        conn.execute("UPDATE profiles SET cash=cash+? WHERE name=?", (net, profile))
        per_share = (it["price"] if it.get("price") is not None else gross / it["shares"]) if it.get("shares") else 0.0
        cur = conn.execute("INSERT INTO trades (profile, position_id, ticker, side, instrument, action, shares, price, fee, date, "
                           "gross_pnl, tax, net_pnl, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (profile, pos["id"] if pos else None, it["ticker"], "long", instrument, "dividende",
                            it.get("shares") or 0.0, per_share, 0.0, it["date"], gross, round(qst + de_tax, 2), net,
                            "Dividende (TR-Abrechnung)"))
        trade_id = cur.lastrowid
    if pos:
        from . import corporate

        corporate.ensure_schema(conn)
        now = datetime.now().isoformat(timespec="seconds")
        sql.insert_ignore(conn, "corp_actions",
                     (pos["id"], "dividende", ex, it.get("price"), net, round(qst + de_tax, 2), now))
        sql.upsert(conn, "corp_actions",
                     (pos["id"], "dividende_tr", it["date"], it.get("price"), net, round(qst + de_tax, 2), now))
        # Weitere Käufe derselben Aktie vor dem Ex-Tag: die Abrechnung deckt sie mit ab, der Tageslauf
        # soll für sie nichts mehr schätzen
        for (pid,) in conn.execute("SELECT id FROM positions WHERE profile=? AND ticker=? AND open=1 AND entry_date<=? "
                                   "AND id<>?", (profile, it["ticker"], ex, pos["id"])).fetchall():
            sql.insert_ignore(conn, "corp_actions",
                         (pid, "dividende", ex, it.get("price"), 0.0, 0.0, now))
            sql.insert_ignore(conn, "corp_actions",
                         (pid, "dividende_tr", it["date"], it.get("price"), 0.0, 0.0, now))
    return {"trade_ids": [trade_id], "amount": net, "replaced": bool(est), "position_id": pos["id"] if pos else None}


def decode_upload(f: dict) -> tuple[str, bytes]:
    """Upload aus dem Browser: {"name", "data"} mit data = Base64 (ggf. als data:-URL)."""
    raw = f.get("data") or ""
    if "," in raw[:100] and raw.startswith("data:"):
        raw = raw.split(",", 1)[1]
    try:
        return str(f.get("name") or "Abrechnung.pdf")[:200], base64.b64decode(raw, validate=False)
    except (ValueError, TypeError) as exc:
        raise ImportError_(f"Datei {f.get('name')} nicht lesbar") from exc


def history(conn: sqlite3.Connection, profile: str, limit: int = 30) -> list[dict]:
    ensure_schema(conn)
    return [dict(r) for r in conn.execute("SELECT * FROM tr_imports WHERE profile=? ORDER BY imported DESC, date DESC LIMIT ?",
                                          (profile, limit))]

