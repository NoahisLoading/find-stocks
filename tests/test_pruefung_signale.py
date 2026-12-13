"""Tests zu den Funden der Gesamtprüfung (Signale, Live-Regeln, Backtest)."""
from __future__ import annotations

from find_stocks import news


# --- 1. News-Stichwörter an Wortgrenzen ---------------------------------------------------

def test_news_issued_ist_keine_klage():
    assert news.classify("Nvidia issued record revenue forecast")[0] != "klage_ermittlung"
    assert news.classify("Nvidia issued record revenue forecast")[0] == "zahlen_gut"


def test_news_teilwort_kein_treffer():
    assert news.classify("Company probed by regulators")[0] == "klage_ermittlung"
    assert news.classify("Investor sued the company")[0] == "klage_ermittlung"
    assert news.classify("Microprobes maker reports quarter")[0] == "sonstiges"
    assert news.classify("Bank defaults on bond payment")[0] == "insolvenz"


def test_news_mehrwortig_und_umlaute():
    assert news.classify("SAP hebt Prognose an")[0] == "prognose_hoch"
    assert news.classify("Firma XY: Übernahme durch Konkurrent")[0] == "uebernahme"
    assert news.classify("Übernahmeangebot für XY")[0] == "uebernahme"
    assert news.classify("XY kündigt Kapitalerhöhung an")[0] == "kapitalerhoehung"
    assert news.classify("Analysts see stock outperforming")[0] == "analyst_up"
    assert news.classify("Company raises guidance for 2027")[0] == "prognose_hoch"
    assert news.classify("Company to acquire rival")[0] == "uebernahme"
    assert news.classify("Company plans to acquireXY")[0] == "sonstiges"
