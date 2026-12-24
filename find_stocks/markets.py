"""Märkte des Universums: Indexlisten, Handelswährung, Vergleichsindex und ob der Signal-Scan sie prüft.

Ein Markt ist hier eine Gruppe von Aktien, die gemeinsam gerankt wird (Composite-Rang, Sektor-z-Werte) und einen
gemeinsamen Vergleichsindex hat. Die beiden ursprünglichen Märkte "us" (S&P 500, Nasdaq-100) und "de" (DAX-Familie,
Euro Stoxx 50) bleiben unverändert. Alle anderen Märkte sind eigene Gruppen: Kämen etwa die S&P-400-Werte in den Markt
"us", würden sie mit den S&P-500-Werten zusammen gerankt und die bisherigen Signale verschieben.

Welche Märkte der tägliche Signal-Scan prüft, steht in settings.yaml unter `signal_markets` (seit Runde 9 alle). Wie belastbar
ein Signal in seinem Markt ist, steht in config/signal_evidence.yaml (evidence()). Bis Runde 7 erschienen alle anderen
nur in Screener, Suche und Heatmap. Grundlage ist der Test in Runde 7 (docs/experimente.md).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import config


@dataclass(frozen=True)
class Market:
    key: str
    label: str               # für Anzeigen
    indices: tuple[str, ...]  # Indexlisten (universe.INDEX_SOURCES)
    benchmark: str            # Yahoo-Kürzel des Vergleichsindex (in Handelswährung)
    benchmark_label: str
    country: str              # Rückfall, wenn Yahoo kein Land kennt
    # Zuschlag auf den geschätzten Spread in Prozent (Hin und Rück), weil die Aktie bei Trade Republic
    # an einem deutschen Handelsplatz in Euro gehandelt wird, oft außerhalb der Handelszeit der Heimatbörse
    spread_extra_pct: float = 0.0
    long_only: bool = True    # Shorts (Turbo Puts) gibt es praktisch nur auf US- und deutsche Werte
    currencies: tuple[str, ...] = field(default_factory=tuple)
    # Index-ETF desselben Markts, bei Yahoo um Ausschüttungen bereinigt: der Vergleich mit Dividenden für das Alpha
    # (vergleichsindex.py, Auswahl und Grenzen in docs/experimente.md, Runde 34). `benchmark` bleibt für Marktampel,
    # Betas und Anzeigen und ist außer bei SPY und DAX ein Kursindex ohne Dividenden.
    etf: str = ""


MARKETS: dict[str, Market] = {m.key: m for m in [
    Market("us", "USA (S&P 500, Nasdaq-100)", ("sp500", "nasdaq100"), "SPY", "S&P 500", "USA",
           spread_extra_pct=0.05, long_only=False, currencies=("USD",), etf="SPY"),
    Market("de", "Deutschland und Euro-Großwerte", ("dax", "mdax", "sdax", "tecdax", "eurostoxx50"), "^GDAXI",
           "DAX", "Deutschland", long_only=False, currencies=("EUR",), etf="^GDAXI"),
    Market("us_mid", "USA Mittelwerte (S&P 400)", ("sp400",), "^SP400", "S&P MidCap 400", "USA",
           spread_extra_pct=0.10, currencies=("USD",), etf="IJH"),
    Market("us_small", "USA Nebenwerte (S&P 600)", ("sp600",), "^SP600", "S&P SmallCap 600", "USA",
           spread_extra_pct=0.15, currencies=("USD",), etf="IJR"),
    Market("eu", "Euro-Länder (Frankreich, Niederlande, Italien, Spanien, Finnland, Portugal)",
           ("cac40", "aex", "amx", "ftsemib", "ibex35", "omxh25", "psi"), "^STOXX", "STOXX Europe 600", "Europa",
           currencies=("EUR",), etf="EXSA.DE"),
    Market("uk", "Großbritannien (FTSE 100, FTSE 250)", ("ftse100", "ftse250"), "^FTSE", "FTSE 100",
           "Großbritannien", spread_extra_pct=0.10, currencies=("GBp",), etf="CUKX.L"),
    Market("ch_nord", "Schweiz und Skandinavien (SMI, SMIM, OMXS30, OMXC25, OBX)",
           ("smi", "smim", "omxs30", "omxc25", "obx"), "^STOXX", "STOXX Europe 600", "Europa",
           spread_extra_pct=0.10, currencies=("CHF", "SEK", "DKK", "NOK"), etf="EXSA.DE"),
    Market("jp", "Japan (Nikkei 225)", ("nikkei225",), "^N225", "Nikkei 225", "Japan",
           spread_extra_pct=0.25, currencies=("JPY",), etf="1330.T"),
    Market("au", "Australien (S&P/ASX 200)", ("asx200",), "^AXJO", "S&P/ASX 200", "Australien",
           spread_extra_pct=0.25, currencies=("AUD",), etf="STW.AX"),
    Market("ca", "Kanada (S&P/TSX 60)", ("tsx60",), "^GSPTSE", "S&P/TSX Composite", "Kanada",
           spread_extra_pct=0.15, currencies=("CAD",), etf="XIC.TO"),
    # China vor "asien": Hang-Seng-Werte, die auch im HSCEI stehen (Tencent, Alibaba, Banken), zählen zu China.
    # In "asien" bleiben die übrigen Hongkonger Werte und Singapur.
    Market("cn", "China (Hongkong-Listings, Hang Seng China Enterprises)", ("hscei",), "^HSCE",
           "Hang Seng China Enterprises", "China", spread_extra_pct=0.25, currencies=("HKD",), etf="FXI"),
    Market("asien", "Hongkong und Singapur (Hang Seng, STI)", ("hsi", "sti"), "^HSI", "Hang Seng", "Asien",
           spread_extra_pct=0.25, currencies=("HKD", "SGD"), etf="2800.HK"),
    Market("in", "Indien (Nifty 50, Nifty Next 50)", ("nifty50", "niftynext50"), "^NSEI", "Nifty 50", "Indien",
           spread_extra_pct=0.40, currencies=("INR",), etf="NIFTYBEES.NS"),
    Market("kr", "Südkorea (KOSPI 200)", ("kospi200",), "^KS11", "KOSPI", "Südkorea",
           spread_extra_pct=0.30, currencies=("KRW",), etf="069500.KS"),
    Market("tw", "Taiwan (Taiwan 50)", ("tw50",), "^TWII", "TAIEX", "Taiwan",
           spread_extra_pct=0.30, currencies=("TWD",), etf="006208.TW"),
]}

# Märkte, deren Heimatbörse während der deutschen Handelszeit geschlossen ist (breitere Spreads bei TR/Scalable)
ASIA_PACIFIC = ("jp", "au", "cn", "asien", "in", "kr", "tw")

ORIGINAL = ("us", "de")

# Börsenkürzel-Endung bei Yahoo -> Handelswährung. GBp = britische Pence (Yahoo notiert London in Pence).
SUFFIX_CURRENCY = {
    ".L": "GBp", ".SW": "CHF", ".ST": "SEK", ".CO": "DKK", ".OL": "NOK", ".T": "JPY", ".AX": "AUD",
    ".TO": "CAD", ".V": "CAD", ".HK": "HKD", ".SI": "SGD", ".NS": "INR", ".BO": "INR", ".KS": "KRW", ".KQ": "KRW",
    ".TW": "TWD", ".TWO": "TWD", ".SS": "CNY", ".SZ": "CNY",
}
EUR_SUFFIXES = (".DE", ".F", ".MU", ".SG", ".DU", ".HM", ".BE", ".HA", ".MI", ".PA", ".AS", ".BR", ".MC",
                ".VI", ".LS", ".HE", ".IR")
SUFFIX_MARKET = {".L": "uk", ".SW": "ch_nord", ".ST": "ch_nord", ".CO": "ch_nord", ".OL": "ch_nord", ".T": "jp",
                 ".AX": "au", ".TO": "ca", ".V": "ca", ".HK": "asien", ".SI": "asien", ".NS": "in", ".BO": "in",
                 ".KS": "kr", ".KQ": "kr", ".TW": "tw", ".TWO": "tw", ".SS": "cn", ".SZ": "cn"}

# Yahoo-Devisenkurs: Einheiten der Währung je Euro. Pence laufen über das Pfund (× 100).
FX_TICKERS = {"USD": "EURUSD=X", "GBP": "EURGBP=X", "CHF": "EURCHF=X", "SEK": "EURSEK=X", "DKK": "EURDKK=X",
              "NOK": "EURNOK=X", "JPY": "EURJPY=X", "AUD": "EURAUD=X", "CAD": "EURCAD=X", "HKD": "EURHKD=X",
              "SGD": "EURSGD=X", "INR": "EURINR=X", "KRW": "EURKRW=X", "TWD": "EURTWD=X", "CNY": "EURCNY=X"}
# Plausible Spanne je Euro seit 2000 (Schutz gegen kaputte Zeilen)
FX_RANGE = {"USD": (0.7, 1.8), "GBP": (0.55, 1.05), "CHF": (0.85, 1.75), "SEK": (8.0, 13.5), "DKK": (7.2, 7.7),
            "NOK": (7.0, 13.5), "JPY": (85.0, 200.0), "AUD": (1.2, 2.2), "CAD": (1.15, 1.85), "HKD": (6.5, 11.5),
            "SGD": (1.3, 2.2), "INR": (40.0, 130.0), "KRW": (1000.0, 2000.0), "TWD": (28.0, 50.0),
            "CNY": (6.0, 11.5)}
# Grober Euro-Wert je Einheit für Umsatzfilter und Spread-Klasse (wie bisher 0,9 für den Dollar)
APPROX_EUR = {"EUR": 1.0, "USD": 0.9, "GBp": 0.0115, "GBP": 1.15, "CHF": 1.05, "SEK": 0.088, "DKK": 0.134,
              "NOK": 0.085, "JPY": 0.006, "AUD": 0.6, "CAD": 0.66, "HKD": 0.115, "SGD": 0.68,
              "INR": 0.0105, "KRW": 0.00068, "TWD": 0.028, "CNY": 0.13}



def fx_plausible(currency: str, fx: float) -> bool:
    """EUR je Einheit `currency` in der Spanne seit 2000? Früher galt pauschal 0,3–3: das sperrte Käufe in
    HK$, Yen, Kronen und britischen Pence (z. B. 0,117 für HKD), obwohl der Kurs stimmte."""
    import math
    if not math.isfinite(fx) or fx <= 0:
        return False
    if currency in ("EUR", "", None):
        return abs(fx - 1) < 1e-9
    pence = currency == "GBp"
    lo_hi = FX_RANGE.get("GBP" if pence else currency)
    if not lo_hi:
        return 0 < fx < 1e6
    per_eur = 1 / (fx * 100 if pence else fx)   # Einheiten je Euro
    return lo_hi[0] * 0.8 <= per_eur <= lo_hi[1] * 1.25


# Kurz-Zeichen für Anzeigen (Kurs "123,45 HK$")
SYMBOL = {"EUR": "€", "USD": "$", "GBp": "p", "GBP": "£", "JPY": "¥", "HKD": "HK$", "SGD": "S$", "AUD": "A$",
          "CAD": "C$", "CHF": "CHF", "SEK": "skr", "DKK": "dkr", "NOK": "nkr", "INR": "₹", "KRW": "₩", "TWD": "NT$",
          "CNY": "CN¥"}


def get(key: str) -> Market:
    return MARKETS[key]


def all_keys() -> list[str]:
    return list(MARKETS)


def signal_keys() -> list[str]:
    """Märkte im täglichen Signal-Scan (settings.yaml: signal_markets). Unbekannte Einträge werden ignoriert."""
    keys = config.settings().get("signal_markets") or list(ORIGINAL)
    return [k for k in keys if k in MARKETS]


def benchmark(key: str) -> str:
    """Vergleichsindex; settings.yaml (benchmarks) hat Vorrang, damit die bisherigen Werte (SPY, ^GDAXI) gelten."""
    return (config.settings().get("benchmarks") or {}).get(key) or MARKETS[key].benchmark


def benchmarks(keys: list[str] | None = None) -> dict[str, str]:
    return {k: benchmark(k) for k in (keys or all_keys())}


def etf_tickers(keys: list[str] | None = None) -> list[str]:
    """Vergleichsreihen mit Dividenden (vergleichsindex.py), jede einmal."""
    return list(dict.fromkeys(MARKETS[k].etf for k in (keys or all_keys())))


def currency_of(ticker: str) -> str:
    t = ticker.upper()
    if t.startswith("^") or "=" in t:
        return ""
    if t.endswith(EUR_SUFFIXES):
        return "EUR"
    for suf, cur in SUFFIX_CURRENCY.items():
        if t.endswith(suf.upper()):
            return cur
    return "USD"


def market_of_suffix(ticker: str) -> str:
    """Markt für eine Aktie außerhalb der Indexlisten (z. B. 'pruefe'): nach der Börsen-Endung."""
    t = ticker.upper()
    if t.endswith(EUR_SUFFIXES):
        return "de"
    for suf, m in SUFFIX_MARKET.items():
        if t.endswith(suf.upper()):
            return m
    return "us"


def approx_eur(currency: str) -> float:
    return APPROX_EUR.get(currency or "USD", 0.9)


def fx_tickers() -> list[str]:
    return list(FX_TICKERS.values())


def label(key: str) -> str:
    return MARKETS[key].label if key in MARKETS else key


def spread_extra(key: str) -> float:
    if key in MARKETS:
        return MARKETS[key].spread_extra_pct
    return float(config.brokers().get("us_spread_extra_pct", 0.0)) if key == "us" else 0.0


# ---------------------------------------------------------------- Belastbarkeit je Markt (Runde 9, 12, 34)

EVIDENCE_TEXT = {
    "belastbar": "Im Rückblick belastbar: verdient mehr als ein Index-ETF des Markts mit Dividenden und schlägt den "
                 "Welt-ETF nach Steuern in beiden Hälften (Runde 9 und 34).",
    "schwach": "Schwach belegt: die Signale verdienen im Rückblick mehr als ein Index-ETF des Markts mit Dividenden, "
               "schlagen aber im Depot nach Kosten und Steuern den Welt-ETF nicht verlässlich (Runde 9 und 34). Mit "
               "heutigen Indexlisten gerechnet: Das macht das Ergebnis zu gut.",
    "nicht belegt": "Nicht belegt: in diesem Markt verdienten die Signale im Rückblick nicht verlässlich mehr als der "
                    "eigene Index, mit Dividenden gerechnet (Runde 9 und 34; Shorts Runde 11: Verlust je Trade). Ein "
                    "Vorteil gegenüber einem Index-ETF ist nicht gezeigt.",
    "ungetestet": "Ungetestet: für diese Regel in diesem Markt gibt es keinen eigenen Rückblick-Test.",
}


# Hinweise je Markt, die an jedem Signal stehen (Runde 12, docs/experimente.md)
MARKET_NOTE = {
    "in": "Indische Aktien gibt es bei Trade Republic nicht (TR-Liste 12/2026 ohne eine einzige INE-ISIN); nur über "
          "andere Broker oder als ADR (anderer Kurs, Stops nicht übertragbar).",
    "kr": "Koreanische Aktien gibt es bei Trade Republic nicht (TR-Liste 12/2026 ohne KR-ISIN). Kursdaten vor 2011 "
          "teils fehlerhaft.",
    "tw": "Taiwanische Aktien gibt es bei Trade Republic nicht (TR-Liste 12/2026 ohne TW-ISIN; TSMC nur als ADR). "
          "'Belastbar' beruht auf der heutigen Taiwan-50-Liste mit 49 Aktien: Die Überlebens-Verzerrung ist hier "
          "besonders groß (die Liste enthält die Gewinner der letzten Jahre).",
}


def _evidence_file():
    from pathlib import Path
    return Path(__file__).parent / "config" / "signal_evidence.yaml"


def evidence_table() -> dict:
    """Etiketten je Regel und Markt aus config/signal_evidence.yaml (geschrieben von runde9 --etiketten)."""
    import yaml
    p = _evidence_file()
    try:
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}


def evidence(setup: str, market: str, table: dict | None = None) -> str:
    """belastbar / schwach / nicht belegt / ungetestet für ein Setup in einem Markt."""
    t = evidence_table() if table is None else table
    return (t.get(setup) or {}).get(market) or "ungetestet"


def auswahl(setup: str, market: str, table: dict | None = None) -> str:
    """Etikett für Reihenfolge und Papier-Profil: der eingefrorene Stand unter `auswahl`, sonst evidence().

    Ein neues Etikett soll sagen, was belegt ist, aber nicht nebenbei ändern, welche Aktien oben stehen und welche die
    laufenden Vorwärtstests aufnehmen. Eine andere Auswahl wäre eine neue Regel (docs/experimente.md, Runde 34)."""
    t = evidence_table() if table is None else table
    return ((t.get("auswahl") or {}).get(setup) or {}).get(market) or evidence(setup, market, t)
