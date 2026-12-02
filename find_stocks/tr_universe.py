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
