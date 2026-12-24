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


# 2. Überlebens-Verzerrung als Vorbehalt bei Backtest-Zahlen mit heutigen Indexlisten
SURV = "mit heutigen Indexlisten gerechnet, das macht das Ergebnis zu gut"


def _fn(js: str, name: str) -> str:
    start = js.index(f"function {name}(")
    end = js.find("\nfunction ", start + 10)
    end2 = js.find("\nasync function ", start + 10)
    ends = [e for e in (end, end2) if e > 0]
    return js[start:min(ends) if ends else len(js)]


def test_markt_schwach_nennt_ueberlebens_verzerrung():
    from find_stocks import markets
    assert "heutigen Indexlisten" in markets.EVIDENCE_TEXT["schwach"]
    js = APP.read_text(encoding="utf-8")
    m = re.search(r"const MARKET_EV = \{(.*?)\n\};", js, re.S)
    assert "heutigen Indexlisten" in re.search(r"schwach: \{[^}]*\}", m.group(1)).group(0)


def test_backtest_karten_nennen_ueberlebens_verzerrung():
    js = APP.read_text(encoding="utf-8")
    assert f'const SURV = "{SURV}"' in js
    for name in ("gewinnwachstumCard", "trendfolgeCard", "backtestCard", "drawKernPlan"):
        assert "SURV" in _fn(js, name), name
    assert re.search(r"Backtest \(\$\{SURV\}\): \$\{num\(st\.win_rate", js)


# 3. Kein Beratungston
def test_vergleich_urteil_ist_rechnung():
    from find_stocks import vergleich
    for diff in (50.0, -50.0):
        t = vergleich.verdict({"months": 20, "diff": diff, "closed": 12}, [12, 18])["text"]
        assert not re.search(r"lohnt|bessere Wahl|Weitermachen|Folgerung", t), t


def test_kein_rat_in_app_scanner_kerncheck_push():
    js = APP.read_text(encoding="utf-8")
    for bad in ("lieber auf mehrere", "18.000 Mittel-Trades", "Nur mit Absicht", "Kaufe über"):
        assert bad not in js, bad
    sc = _read("find_stocks/scanner.py")
    for bad in ("am besten ab 15:30", "am besten vormittags", "deshalb nur mit Limit kaufen"):
        assert bad not in sc, bad
    kc = _read("find_stocks/web/kerncheck.py")
    for bad in ("Lass Anfang Januar", "den größten Teil dorthin"):
        assert bad not in kc, bad
    from find_stocks import push
    assert "umschicht" not in push.SHORT["rebalancing"].lower()


# 4. README und Navigationspfade
def test_readme_evidenz_tabelle_wie_signals():
    from find_stocks.signals import SETUPS
    readme = _read("README.md")
    rows = dict(re.findall(r"^\| `(\w+)` \|.*\| ([^|]+) \|$", readme, re.M))
    for name, spec in SETUPS.items():
        assert rows.get(name, "").strip() == spec[3], name


def test_readme_ohne_empfehlung_und_alte_pfade():
    readme = _read("README.md")
    for bad in ("US- und deutsche Aktien", "Empfehlung (halten", "rot = verkaufen", "ob halten oder verkaufen",
                "Profil › Push-Alarme", "Depot › Kern und Screener", "Heatmap › Screener gegen ETF",
                "Einzahlungen werden nicht erfasst", "(Umschichten"):
        assert bad not in readme, bad
    assert "15 Märkte" in readme


def test_pfade_in_cli_und_docs():
    cli = _read("find_stocks/cli.py")
    assert "Heatmap › Backtest" not in cli
    assert "halten oder verkaufen?" not in cli
    assert "Depot › Kern und Screener" not in _read("docs/kern-optimierung.md")


# 5. Methodentext der Offenlegung
def test_offenlegung_methode_vollstaendig():
    from find_stocks.web import offenlegung
    m = offenlegung.METHODE
    assert "Qualität" in m and "Value" in m and "nicht getestet" in m
    assert "Kursdaten ab 2004" not in m
    assert "12/2006" in m and "2012" in m
    assert "heutigen Indexlisten" in m


# 6. Kern-Check-Zahlen wie docs/kern-optimierung.md, Renditeannahme gekennzeichnet
def test_kerncheck_zahlen_wie_doku():
    kc = _read("find_stocks/web/kerncheck.py")
    assert "unter 0,3 % Unterschied" not in kc
    assert "0,50 %" in kc                      # wöchentlich, 10 Jahre
    assert "1 bis 5 % mehr Endvermögen" not in kc
    assert "+0,3 %" in kc and "+5,5 %" in kc   # 500 € bzw. 50 € im Monat


def test_renditeannahme_sparplan_nach_steuern_gekennzeichnet():
    js = APP.read_text(encoding="utf-8")
    assert re.search(r"angenommenen 6,5 % im Jahr nach Steuern", js)
    assert "nach Steuern" in _read("find_stocks/web/kernplan.py").split("FALLBACK_CORE, FALLBACK_GAP =")[1].splitlines()[0]


# 7. Makro-Ampel nennt Euro-Zahlen für den Welt-ETF und den Monatsrhythmus
def test_makro_ampel_evidenz():
    from find_stocks import makro_ampel
    e = makro_ampel.EVIDENCE
    assert "Welt-ETF in Euro" in e and "8,3 %" in e and "−44 %" in e and "7,5 %" in e
    assert "einmal im Monat" in e


# 8. Keine ntfy-Tags: ntfy wandelt sie in Emojis um (Projektvorgabe: keine Emojis)
def test_keine_ntfy_tags():
    from find_stocks import push
    assert all(not v for v in push.TAGS.values())
    assert "rotating_light" not in _read("find_stocks/push.py")


# 9. Steuer-Hinweise ehrlich und vorsichtig
def test_steuer_hinweise():
    fn = _fn(APP.read_text(encoding="utf-8"), "taxExtraCards")
    assert "zählt sie als schon versteuert" not in fn
    assert "schon versteuert" not in _read("find_stocks/web/kerncheck.py")
    # seit der Buchung der Vorabpauschale (vorabpauschale.py) rechnet die App den Abzug beim Verkauf
    assert "rechnet das in der Vorschau noch nicht" not in fn
    assert "die App rechnet das in der Vorschau und beim Buchen ebenso" in fn
    assert "derselben Bank" in fn
    assert "verfällt die Anrechnung" not in fn and "Quellensteuertopf" in fn


# 10. Regeln ohne eigenen Test sind so gekennzeichnet
def test_regeln_ohne_test_gekennzeichnet():
    from find_stocks import regeln
    texts = {k: x for k, _t, x in regeln.RULES}
    for key in ("trendbruch", "zeitstop", "depotlimits"):
        assert "nicht" in texts[key].lower() and "getestet" in texts[key], key
    assert "oder dass sie nicht getestet ist" in APP.read_text(encoding="utf-8")


# 11. Analysten-Einordnung ohne Wertung
def test_einordnung_neutral():
    fn = _fn(APP.read_text(encoding="utf-8"), "renderEinordnung")
    assert "spricht das Thema dafür" not in fn
    assert '"spricht " +' not in fn and "Spricht dafür" not in fn and "Spricht dagegen" not in fn
    assert "Runde 15" in fn and "kein Baustein" in fn


# 12. Hinweis der zeitpunktgenauen Variante: alle Märkte außer S&P 500 mit heutigen Mitgliedern
def test_survivorship_hinweis_alle_maerkte():
    src = _read("find_stocks/survivorship.py")
    assert "Deutsche Indizes ohne Änderungsliste" not in src
    assert "Alle anderen Indizes" in src


# 13. "letzte 30 %" ist keine unabhängige Kontrolle
def test_letzte_30_prozent_keine_unabhaengige_kontrolle():
    hint = "keine unabhängige Kontrolle"
    assert hint in _read("find_stocks/cli.py")
    assert hint in _fn(APP.read_text(encoding="utf-8"), "backtestCard")


# 14. Korrekturen in docs/experimente.md
def test_experimente_korrekturen():
    doc = _read("docs/experimente.md")
    r30 = doc[doc.index("# Runde 30"):doc.index("# Runde 31")]
    assert "+0,29 / +0,26 Punkte Rendite, Rückgang gleich" not in r30
    assert "+0,17 / +0,12" in r30 and "Korrektur (13. 12. 2026" in r30
    r17b = doc[doc.index("# Runde 17b"):doc.index("# Runde 19:")]
    assert "t 2,5 und 1,6" in r17b
