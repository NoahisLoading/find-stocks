"""Prüfung 13. 12. 2026: App-Texte passen zu den belegten Testergebnissen (docs/experimente.md, docs/kern-optimierung.md)
und klingen nicht wie Anlageberatung."""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PKG = REPO / "find_stocks"
APP = PKG / "web" / "static" / "app.js"


def _read(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


# 1. Evidenz-Etiketten der Setups
def test_evidenz_der_drei_setups_nicht_belegt():
    from find_stocks.signals import SETUPS
    assert SETUPS["momentum_trend"][3] == "schwach"      # Runde 3/9: zeitpunktgenau kein Vorteil je Trade
    assert SETUPS["insider_cluster"][3] == "nicht belegt"  # Runde 27
    assert SETUPS["dtc_short"][3] == "nicht belegt"        # Runde 22
    assert all(v[3] != "belegt" for v in SETUPS.values())


def test_app_kennt_etikett_schwach():
    js = APP.read_text(encoding="utf-8")
    m = re.search(r"const SETUP_EV = \{(.*?)\n\};", js, re.S)
    assert m, "SETUP_EV fehlt in app.js"
    block = m.group(1)
    assert re.search(r'schwach: \{ col: "orange", tip: "[^"]*heutigen Indexlisten', block)
