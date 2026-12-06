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

def isin_of(ticker: str) -> str | None:
    """ISIN zu einem Yahoo-Kürzel (yfinance). None, wenn Yahoo keine kennt."""
    try:
        import yfinance as yf
        isin = yf.Ticker(ticker).isin
    except Exception:  # noqa: BLE001
        return None
    return isin if isinstance(isin, str) and len(isin) == 12 and isin[:2].isalpha() else None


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
    f.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    _CACHE.update(mtime=None, data=None)
    return len(new)


def match(tickers: list[str], tr_isins: set[str], names: dict[str, str] | None = None, log=print) -> dict[str, dict]:
    """Ticker ohne Eintrag über ihre ISIN mit der Liste der bei Trade Republic handelbaren ISINs abgleichen."""
    have = (_load() or {}).get("tickers", {})
    out = {}
    for tk in tickers:
        if tk in have:
            continue
        isin = isin_of(tk)
        out[tk] = {"isin": isin, "name": (names or {}).get(tk, tk), "tradable": bool(isin and isin in tr_isins),
                   "via": "isin-yahoo" if isin else "keine-isin"}
    log(f"{len(out)} Werte abgeglichen, davon {sum(e['tradable'] for e in out.values())} bei Trade Republic handelbar")
    return out


def main(argv: list[str] | None = None) -> None:
    """python -m find_stocks.tr_universe abgleich --isins tr_isins.txt [--markt ca]

    tr_isins.txt: eine ISIN je Zeile, alle bei Trade Republic handelbaren Aktien (z. B. aus dem Instrument-Universe-PDF).
    Gleicht alle Werte der Signal-Märkte (oder --markt) ab, die in tr_stocks.json noch fehlen."""
    import argparse
    import re
    from pathlib import Path

    from . import db, universe
    ap = argparse.ArgumentParser(prog="python -m find_stocks.tr_universe")
    ap.add_argument("aktion", choices=["abgleich"])
    ap.add_argument("--isins", required=True)
    ap.add_argument("--markt", nargs="+")
    ap.add_argument("--db")
    a = ap.parse_args(argv)
    isins = set(re.findall(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b", Path(a.isins).read_text()))
    print(f"{len(isins)} ISINs in der TR-Liste")
    conn = db.connect(Path(a.db) if a.db else None)
    secs = universe.load_markets(conn, a.markt) if a.markt else universe.load(conn)
    got = match([x["ticker"] for x in secs], isins, {x["ticker"]: x["name"] for x in secs})
    print(f"{merge(got)} neue Einträge in tr_stocks.json")
    for tk, e in sorted(got.items()):
        if not e["tradable"]:
            print(f"  nicht handelbar oder ohne ISIN: {tk} {e['name']} {e['isin'] or ''}")


if __name__ == "__main__":
    main()
