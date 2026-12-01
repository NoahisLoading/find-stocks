# find-stocks

Konsolen-Screener, der US- und deutsche Aktien täglich nach **Long- und Short-Signalen** durchsucht und für jedes Signal einen kompletten Trade-Plan liefert:

- **Horizont**: Kurz (3–10 Tage), Swing (2–6 Wochen) oder Mittel (2–6 Monate), einstellbar oder automatisch nach Backtest
- **Stop-Loss, Ziele und Trailing ATR Stop (Chandelier)**, der ATR-Multiplikator wird **pro Aktie kalibriert**
- **Ordergröße** aus dem Profil (Startkapital, freies Cash, Risiko pro Trade oder `auto` nach Risikoklasse)
- **Gebühren** von Trade Republic (Bestpreis 1 €, Direktpreis 2 €) und Scalable Capital (FREE, PRIME+, gettex/Xetra) plus geschätzter Spread
- **Steuern** (Abgeltungssteuer, Soli, Kirchensteuer, Sparer-Pauschbetrag, Aktien- und allgemeiner Verlusttopf)
- **Verkaufsmeldungen** für offene Positionen (Stop, Ziel, Trendbruch, Signal gekippt, Zeitstop, Earnings)
- **News** als Veto, Earnings-Warnung, US-Insiderkäufe (SEC Form 4)
- **Backtest** nach Kosten mit Trefferquote pro Setup und Horizont

> **Wichtig:** Keine Anlage- oder Steuerberatung. Die Signale beruhen auf historischen Mustern und sind **keine Garantie**. Short läuft bei TR und Scalable nur über Knock-outs/Faktor-Zertifikate, die wertlos verfallen können. Laut BaFin verlieren rund drei von vier Turbo-Tradern Geld.

## Installation

```bash
git clone https://github.com/NoahisLoading/find-stocks.git
cd find-stocks
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

Daten und Profile liegen in `~/.find_stocks/` (änderbar mit der Umgebungsvariable `FIND_STOCKS_HOME`).

## Schnellstart

```bash
# 1. Profil mit Startkapital anlegen
find-stocks profil neu Haupt --kapital 1000 --broker tr --tarif bestpreis
find-stocks profil neu Test --kapital 100 --broker scalable --tarif prime --risiko 1 --max-risiko mittel
find-stocks tarife                       # alle Broker/Tarife

# 2. Indexlisten und Kurse laden (erstes Mal dauert einige Minuten)
find-stocks daten update                 # US + DE; nur DE: --markt de

# 3. Setups einmal historisch testen (liefert Trefferquoten für den Scan)
find-stocks backtest --profil Haupt

# 4. Täglich: Kandidaten finden
find-stocks scan --profil Haupt
find-stocks scan --profil Haupt --seite long --horizont swing --risiko-max mittel --news

# 5. Kauf eintragen, dann täglich prüfen, ob halten oder verkaufen
find-stocks kauf SAP.DE 2 --preis 210.50 --profil Haupt --horizont swing
find-stocks check --profil Haupt --news
find-stocks verkauf SAP.DE --preis 230 --profil Haupt

# Einzelne Aktien prüfen, Depot, Steuer, Live-Trefferquote
find-stocks pruefe NVDA RHM.DE --profil Haupt
find-stocks depot --profil Haupt
find-stocks steuer --profil Haupt
find-stocks journal
```

Ticker sind Yahoo-Ticker: deutsche Aktien mit `.DE` (z. B. `SAP.DE`), US-Aktien ohne Endung (`AAPL`). Kurse von US-Aktien sind in USD, alle Beträge in Euro werden mit dem EUR/USD-Kurs umgerechnet.

## Optionale Schlüssel

| Variable | Wofür | Kosten |
|---|---|---|
| `SEC_USER_AGENT` | US-Insiderkäufe über SEC EDGAR (`scan --insider`), Wert z. B. `"Max Muster max@example.com"` | kostenlos |
| `ANTHROPIC_API_KEY` | News mit Claude bewerten statt mit Stichwörtern (`scan --news --ki`) | wenige Cent pro Tag |

Ohne Schlüssel läuft alles, nur ohne diese Extras.

## Wie die Signale entstehen

Die Setups stützen sich auf Effekte, die in der Forschung **nach Kosten** robust sind (Details: Recherche-Bericht im Projekt):

| Setup | Seite | Horizont | Idee |
|---|---|---|---|
| `momentum_trend` | Long | Mittel | Top 10 % Momentum (12-1 und 6-1 Monate) im Markt, nahe 52-Wochen-Hoch, über MA50/MA200 |
| `pullback` | Long | Swing | Top 20 % Momentum, Rücksetzer an MA20 oder RSI(3) < 30, dreht wieder hoch |
| `breakout` | Long | Kurz | Neues 55-Tage-Hoch mit 1,5-fachem Volumen bei gutem Momentum |
| `insider_cluster` | Long | Swing | Mehrere Insider kaufen am Markt (US, Form 4) |
| `momentum_down` | Short | Mittel | Schwächste 10 % Momentum, unter MA50/MA200, nahe 52-Wochen-Tief |
| `rebound_fail` | Short | Swing | Erholung im Abwärtstrend scheitert an MA20 |
| `breakdown` | Short | Kurz | Bruch des 55-Tage-Tiefs mit Volumen |

- **Marktfilter**: Long nur, wenn der Index (SPY bzw. DAX) über seiner 200-Tage-Linie liegt; Short nur darunter (`--short-im-bullenmarkt` erlaubt strengere Shorts).
- **Backtest-Filter**: Setups, die im Backtest nach Kosten verloren haben, werden im Scan ausgeblendet (`--alle` zeigt sie).
- **News** sind nur Veto/Hinweis, weil ihr Effekt nach 1–3 Tagen weg und nach Kosten kaum handelbar ist.

## Ausstieg

- **Stop** = Einstieg − k × ATR. k wird pro Aktie aus den typischen Gegenbewegungen erfolgreicher Trends (95. Perzentil, in ATR) bestimmt, zum Standardwert gezogen und auf 2–5 begrenzt.
- **Ziel 1** (Teilverkauf der Hälfte) und **Ziel 2** in Vielfachen des Risikos; bei Mittel läuft der Rest über den Trailing-Stop.
- **Trailing ATR Stop**: höchster Kurs seit Einstieg − k × ATR, nur nachziehen. Trade Republic (Bestpreis) hat seit Ende Oktober 2026 Trailing-Stop-Orders, Scalable nicht: dort meldet `check`, wohin der Stop gezogen werden muss.
- **Break-even** ab +1R, **Zeitstop** am Ende des Horizonts, **Trendbruch** unter MA50 (Swing/Mittel).

## Positionsgröße und Risiko

- Risiko pro Trade fest (z. B. `--risiko 1` = 1 % des Kapitals) oder `auto` (ruhige Aktien mehr, wilde weniger).
- Risikoklasse pro Aktie aus Tagesschwankung (ATR %), Kurslücken, Liquidität, Earnings im Horizont; Knock-outs mindestens „hoch“. Filter: `--risiko-max mittel`.
- Trades werden verworfen, wenn Gebühren mehr als 1 % der Position kosten (Mindestposition ca. 200 €). Kleine Positionen werden auf die Mindestgröße angehoben, solange das Risiko höchstens 3 % des Kapitals beträgt. Konten unter 1.000 € dürfen eine Position bis zum ganzen Kapital und Gebühren bis 2 % nutzen.

## Konfiguration

Gebühren, Spreads, Horizonte und Grenzen stehen in `find_stocks/config/brokers.yaml` und `settings.yaml`. Eigene Werte kannst du in `~/.find_stocks/brokers.yaml` bzw. `settings.yaml` überschreiben, z. B. wenn ein Broker die Preise ändert.

## Grenzen

- yfinance ist inoffiziell und wurde zeitweise von Yahoo gedrosselt; das Tool cacht lokal und lädt nur fehlende Tage nach.
- Indexlisten enthalten nur heutige Mitglieder: Backtests sehen dadurch eher zu gut aus (Überlebens-Verzerrung).
- Die Steuerberechnung ist eine Schätzung; die echte Abrechnung macht der Broker. Die Aktien-Verlustregel liegt beim BVerfG (2 BvL 3/21) und ist in `find_stocks/tax.py` abschaltbar.
- Knock-out-Produkte (WKN) sucht das Tool nicht, dafür gibt es keine freie Datenquelle. Es nennt die sinnvolle Barriere.

## Tests

```bash
pytest
```
