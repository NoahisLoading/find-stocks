"""Welche Aktien aus dem Universum bei Trade Republic handelbar sind.

Quelle: die öffentliche Produktliste https://app.traderepublic.com/browse/stock (Name und ISIN je Aktie),
abgeglichen mit den Tickern des Universums. Ergebnis liegt in ~/.find_stocks/tr_stocks.json:

    {"generated": "2026-12-02", "source": "...", "tickers": {"SAP.DE": {"isin": "DE0007164600",
     "name": "SAP", "tradable": true}, ...}}

Ist die Datei da und hat das Profil den Broker "tr", zeigt der Scanner nur Aktien mit tradable=true.
Ticker, die in der Datei fehlen (z. B. nach einer Indexänderung), gelten als ungeprüft und werden ebenfalls
ausgeblendet, bis die Liste neu abgeglichen ist.
"""
from __future__ import annotations

import json

from . import config

_CACHE: dict = {"mtime": None, "data": None}


def _load() -> dict | None:
    f = config.home_dir() / "tr_stocks.json"
    try:
        mt = f.stat().st_mtime
    except OSError:
        return None
    if _CACHE["mtime"] != mt:
        _CACHE.update(mtime=mt, data=json.loads(f.read_text()))
    return _CACHE["data"]


def active(broker: str) -> bool:
    """Filter greift nur für Trade-Republic-Profile und nur, wenn die Liste vorhanden ist."""
    return broker == "tr" and _load() is not None


def tradable(ticker: str) -> bool | None:
    """True/False laut Liste, None wenn der Ticker (noch) nicht abgeglichen ist oder keine Liste existiert."""
    d = _load()
    if not d:
        return None
    entry = d.get("tickers", {}).get(ticker)
    return None if entry is None else bool(entry.get("tradable"))


def generated() -> str | None:
    d = _load()
    return d.get("generated") if d else None


# ---------------------------------------------------------------- Abgleich neuer Werte
#
# Yahoo kennt für Auslandsaktien meist keine oder eine falsche ISIN (Toyota bekam eine kanadische). Deshalb wird über
# den Firmennamen abgeglichen: Name aus der Indexliste gegen den Namen in der TR-Liste, nur unter ISINs des Landes.

COUNTRY_PREFIX = {"ca": ("CA",), "jp": ("JP",), "au": ("AU",), "uk": ("GB", "JE", "GG", "IE"),
                  "ch_nord": ("CH", "SE", "DK", "NO"), "asien": ("HK", "KYG", "BMG", "SG", "CNE"),
                  "cn": ("CNE", "HK", "KYG", "BMG"), "in": ("INE",), "kr": ("KR",), "tw": ("TW", "KYG"),
                  "us_mid": ("US",), "us_small": ("US",), "eu": ("FR", "NL", "IT", "ES", "FI", "PT", "BE", "LU")}
# Von Hand geprüfte Zuordnungen, wo der Indexname vom TR-Namen abweicht (Abgleich 08.12.2026 mit der TR-Liste)
MANUAL = {"0241.HK": "BMG0171K1018",   # Alibaba Health <-> Alibaba Health Information Technology
          "0386.HK": "CNE1000002Q2",   # Sinopec <-> China Petroleum & Chemical
          "2319.HK": "KYG210961051",   # Mengniu Dairy <-> China Mengniu Dairy
          "0960.HK": "KYG5635P1090"}   # Longfor Properties <-> Longfor Group
_STOP = {"inc", "corp", "corporation", "ltd", "limited", "co", "company", "plc", "the", "sa", "ag", "nv", "se",
         "class", "a", "b", "c", "sub", "voting", "shares", "common", "ord", "registered", "trust", "unit", "units",
         "reg", "shs", "of", "and", "cl", "lp", "l", "p", "oyj", "asa", "ab", "as", "spa", "holdings", "holding"}


# Wörter, in denen sich zwei Schreibweisen desselben Firmennamens unterscheiden dürfen
_GENERIC = {"group", "international", "intl", "global", "industries", "enterprises", "technologies", "technology",
            "com", "bancorp", "bancshares", "financial", "systems", "brands", "worldwide", "partners", "properties",
            "realty", "reit", "corporate", "gruppe", "groupe", "gruppo", "grupo", "kk", "kabushiki", "kaisha", "bhd",
            "tbk", "pcl", "ltda", "adr", "new", "n", "v", "s", "de", "trading"}


def norm_name(name: str) -> tuple[str, ...]:
    import re
    import unicodedata
    n = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower().replace("&", " and ")
    return tuple(t for t in re.split(r"[^a-z0-9]+", n) if t and t not in _STOP)


def read_tr_list(text: str) -> dict[str, str]:
    """TR-Liste als ISIN -> Name. Zeilen 'ISIN<Tab oder ;>Name'; Zeilen nur mit ISIN haben einen leeren Namen."""
    import re
    out = {}
    for line in text.splitlines():
        m = re.search(r"\b([A-Z]{2}[A-Z0-9]{9}\d)\b[\t;,| ]*(.*)", line)
        if m:
            out.setdefault(m.group(1), m.group(2).strip())
    return out


def match_by_name(name: str, tr: dict[str, str], prefixes: tuple[str, ...]) -> str | None:
    """ISIN der TR-Liste mit passendem Namen (gleiche Wörter, oder alle Wörter des kürzeren im längeren und
    gleiches erstes Wort). Bei mehreren Treffern keiner (lieber ungeprüft als falsch)."""
    want = norm_name(name)
    if not want:
        return None
    exact, loose = [], []
    for isin, n in tr.items():
        if prefixes and not isin.startswith(prefixes):
            continue
        got = norm_name(n)
        if not got:
            continue
        if got == want:
            exact.append(isin)
        elif got[0] == want[0] and (set(want) <= set(got) or set(got) <= set(want)) \
                and set(want) ^ set(got) <= _GENERIC:
            loose.append(isin)   # nur allgemeine Zusatzwörter ("IG Group" ist nicht "IG Design Group")
    hits = exact or loose
    return hits[0] if len(set(hits)) == 1 else None


def merge(entries: dict[str, dict]) -> int:
    """Neue Einträge in tr_stocks.json übernehmen (vorhandene bleiben unverändert). Legt vorher eine Sicherung an."""
    import shutil
    from datetime import date
    f = config.home_dir() / "tr_stocks.json"
    d = json.loads(f.read_text()) if f.exists() else {"generated": date.today().isoformat(), "tickers": {}}
    if f.exists():
        bdir = config.home_dir() / "backups"
        bdir.mkdir(exist_ok=True)
        shutil.copy2(f, bdir / f"tr_stocks.vor-abgleich-{date.today():%Y%m%d}.json")
    new = {tk: e for tk, e in entries.items() if tk not in d["tickers"]}
    d["tickers"].update(new)
    d["abgleich_neu"] = date.today().isoformat()
    f.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    _CACHE.update(mtime=None, data=None)
    return len(new)


def match(secs: list[dict], tr: dict[str, str], log=print) -> dict[str, dict]:
    """Werte ohne Eintrag über den Namen mit der TR-Liste abgleichen. Nur Treffer werden eingetragen; Werte ohne
    eindeutigen Treffer bleiben ungeprüft (und im TR-Profil ausgeblendet)."""
    have = (_load() or {}).get("tickers", {})
    out, miss = {}, []
    for sec in secs:
        tk = sec["ticker"]
        if tk in have:
            continue
        isin = MANUAL.get(tk) if MANUAL.get(tk) in tr else None
        isin = isin or match_by_name(sec.get("name") or "", tr, COUNTRY_PREFIX.get(sec.get("market"), ()))
        pre = COUNTRY_PREFIX.get(sec.get("market"), ())
        if isin:
            out[tk] = {"isin": isin, "name": sec.get("name") or tk, "tradable": True, "via": "name"}
        elif pre and not any(i.startswith(pre[0]) for i in tr):   # erstes Kürzel = Heimatland
            # TR führt keine einzige Aktie dieses Landes (Indien, Südkorea, Taiwan, Stand 08.12.2026): sicher nicht
            # handelbar statt "ungeprüft"
            out[tk] = {"isin": None, "name": sec.get("name") or tk, "tradable": False, "via": "land_fehlt"}
        else:
            miss.append(tk)
    found = sum(1 for e in out.values() if e["tradable"])
    log(f"{len(out) + len(miss)} Werte ohne Eintrag, {found} über den Namen bei Trade Republic gefunden")
    return out, miss


def main(argv: list[str] | None = None) -> None:
    """python -m find_stocks.tr_universe abgleich --liste tr_liste.txt [--markt ca] [--trocken]

    tr_liste.txt: je Zeile ISIN und Name (Tab oder Semikolon), alle bei Trade Republic handelbaren Aktien, z. B. aus
    https://assets.traderepublic.com/assets/files/DE/Instrument_Universe_DE_en.pdf. Gleicht die Werte der
    Signal-Märkte (oder --markt) ab, die in tr_stocks.json noch fehlen."""
    import argparse
    from pathlib import Path

    from . import db, universe
    ap = argparse.ArgumentParser(prog="python -m find_stocks.tr_universe")
    ap.add_argument("aktion", choices=["abgleich"])
    ap.add_argument("--liste", required=True)
    ap.add_argument("--markt", nargs="+")
    ap.add_argument("--trocken", action="store_true", help="nur anzeigen, tr_stocks.json nicht ändern")
    ap.add_argument("--db")
    a = ap.parse_args(argv)
    tr = read_tr_list(Path(a.liste).read_text())
    print(f"{len(tr)} ISINs in der TR-Liste, {sum(1 for v in tr.values() if v)} mit Namen")
    conn = db.connect(Path(a.db) if a.db else None)
    secs = universe.load_markets(conn, a.markt) if a.markt else universe.load(conn)
    got, miss = match(secs, tr)
    for tk, e in sorted(got.items()):
        if e["isin"]:
            print(f"  {tk:12} {e['isin']}  {e['name']}  <->  {tr[e['isin']]}")
    nope = [tk for tk, e in got.items() if not e["isin"]]
    if nope:
        print(f"  {len(nope)} Werte nicht handelbar (TR führt keine Aktie ihres Landes)")
    for tk in miss:
        print(f"  ohne Treffer: {tk}")
    if not a.trocken:
        print(f"{merge(got)} neue Einträge in tr_stocks.json")


if __name__ == "__main__":
    main()
