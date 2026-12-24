# find-stocks

Konsolen-Screener, der Aktien aus 15 Märkten (USA mit S&P 500/400/600, Deutschland, Euro-Länder, Großbritannien, Schweiz und Skandinavien, Japan, Australien, Kanada, China, Hongkong und Singapur, Indien, Südkorea, Taiwan; `signal_markets` in `config/settings.yaml`) täglich nach **Long- und Short-Signalen** seiner Regeln durchsucht und für jedes Signal den Trade-Plan nach diesen Regeln rechnet:

- **Horizont**: Kurz (3–10 Tage), Swing (2–6 Wochen) oder Mittel (2–6 Monate), einstellbar oder automatisch nach Backtest
- **Stop-Loss, Ziele und Trailing ATR Stop (Chandelier)**, der ATR-Multiplikator wird **pro Aktie kalibriert**
- **Trailing-Stop und Trailing-Take-Profit in ATR** je Profil einschaltbar (Einstellungen › Kauf- und Verkaufsregeln), Start in R und Abstand wählbar, Standard aus: Im Test kosteten sie Rendite (`docs/experimente.md`, Runde 8d)
- **Ordergröße** aus dem Profil (Startkapital, freies Cash, Risiko pro Trade oder `auto` nach Risikoklasse)
- **Gebühren** von Trade Republic (Bestpreis 1 €, Direktpreis 2 €) und Scalable Capital (FREE, PRIME+, gettex/Xetra) plus geschätzter Spread
- **Steuern** (Abgeltungssteuer, Soli, Kirchensteuer, Sparer-Pauschbetrag, Aktien- und allgemeiner Verlusttopf). In der App unter Depot → Steuer: Freibetrag und Verlusttöpfe, was jede Position heute nach Gebühren und Steuer netto bringt (ETFs mit 30 % Teilfreistellung), Live-Vorschau im Verkaufsformular, Hinweise zum Jahresende und „Steuerstand anpassen“ für Werte aus der Broker-Abrechnung
- **Regel-Meldungen** für offene Positionen (Stop, Ziel, Trendbruch, Signal gekippt, Zeitstop, Earnings)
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
find-stocks daten update                 # alle Märkte + Zinsen/VIX/Kreditspread; nur DE: --markt de
find-stocks daten update --aus-datei snapshot.json   # fehlende Aktien und Sektoren aus einem Datenstand ergänzen
find-stocks daten historie               # einmalig 20 Jahre Kurse für Backtests über mehrere Crashs (2008, 2011, 2020, 2022)
find-stocks daten info                   # Sektor, Land, Qualität, Value, Days-to-Cover (monatlich reicht)

# 3. Setups einmal historisch testen (liefert Trefferquoten für den Scan)
#    In der App: Aktien-Ideen › Regeltests › „Backtest neu rechnen“ (gleicher Standardlauf, eigener Prozess)
find-stocks backtest --profil Haupt
#    Ohne lange Kurshistorie (z. B. Cloud): Trefferquoten aus einem Datenstand übernehmen
find-stocks backtest --profil Haupt --aus-datei snapshot.json

# 4. Täglich: Kandidaten finden
find-stocks scan --profil Haupt
find-stocks scan --profil Haupt --seite long --horizont swing --risiko-max mittel --news
find-stocks scan --profil Haupt --sektoren   # Sektor-Übersicht je Markt mit Trend und Zinsbeta

# 5. Kauf eintragen, dann täglich prüfen, ob eine Ausstiegsregel ausgelöst hat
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

## App im Browser und auf dem iPhone

```bash
find-stocks web          # öffnet http://localhost:8765
find-stocks web --lan    # zusätzlich im WLAN, Adresse wird angezeigt
```

Die App zeigt Depot, Hinweise, Marktlage, Zinsen, Signale mit Kursverlauf, Positionen mit dem Stand der eigenen Regeln (keine Regel ausgelöst, neuer Stop laut Regel, Regel ausgelöst), Sektoren, Klumpenlimits und Backtest. Käufe und Verkäufe kannst du direkt eintragen. Auf dem iPhone die angezeigte Adresse in Safari öffnen und „Teilen › Zum Home-Bildschirm“ wählen, dann startet sie wie eine App.

Schutz ohne Passwort: Die App nimmt nur Anfragen an, deren Adresse lokal ist (localhost, IP-Adresse, Name ohne Punkt, `.local`, `.ts.net` für Tailscale). Änderungen (Kauf, Verkauf, Push, Profil löschen) gehen nur als JSON von der App selbst, damit keine fremde Webseite im selben Browser etwas über `127.0.0.1:8765` buchen kann. Eine andere Adresse (z. B. eigener DNS-Name) mit `FIND_STOCKS_ALLOWED_HOSTS=name1,name2` erlauben.

Solange `find-stocks web` läuft, startet werktags um 22:20 Uhr (nach US-Börsenschluss, einstellbar unter `web.auto_time`) der **Tageslauf**: Kurse laden, Positionen prüfen und Stops nachziehen, Scan, wöchentlich die Indexlisten und monatlich die Fundamentaldaten. Das Ergebnis erscheint in der App als Hinweis (rot = Ausstiegsregel ausgelöst, orange = neuer Stop laut Regel oder Warnung, grün = neues Signal). Den Lauf kannst du auch per Knopf starten. Zusätzlich holt die App werktags ab 8 Uhr stündlich (`web.early_from`, `web.early_minutes`) die Schlusskurse der Börsen, die schon geschlossen haben: morgens Asien, ab etwa 18 Uhr Europa. Diese Zwischenläufe laden nur Kurse, Signale und Hinweise kommen weiter aus dem Tageslauf. Der Mac muss dafür an sein und das Terminal-Fenster offen bleiben (oder Docker, siehe unten).

**Depotkurse aktualisieren** auf Start oder im Depot ruft die Kurse des ausgewählten Profils ab, einschließlich
Sparplänen, Watchlist, Vergleichsindizes und benötigten Wechselkursen. Der vollständige Tageslauf ist separat
startbar und lädt zusätzlich das Marktuniversum, Fundamentaldaten, Makrodaten und Signale.
Beim Öffnen von Depot oder Watchlist erscheinen zuerst die gespeicherten Kurse. Danach prüft die App im Hintergrund
die Reihen der jeweiligen Ansicht. Erfolgreich geprüfte Reihen werden 15 Minuten lang wiederverwendet.

## Push-Alarme aufs iPhone (ntfy, kostenlos)

Der Server schickt wichtige Hinweise als Push-Nachricht über [ntfy](https://ntfy.sh), ohne Konto und ohne Kosten.

1. App **ntfy** aus dem App Store laden.
2. In find-stocks unter **Einstellungen (Zahnrad) › Benachrichtigungen** auf „Thema erzeugen“ tippen.
3. In ntfy auf + tippen, das angezeigte Thema eintragen (Server ntfy.sh) und abonnieren. Dann „Test senden“.

**Ruhe-Modus:** Aufs Handy kommt nur, was etwas zu tun verlangt. Jede Meldung höchstens einmal am Tag.

- **Sofort, im Handel** (alle 10 Minuten: Xetra 9–17:45 Uhr, USA 15:30–22:15 Uhr, Tagestief/-hoch aus 5-Minuten-Kursen): **Stop erreicht**, **Kurs nahe am Stop** (höchstens `push.stop_near_pct` = 2 % entfernt) und **Ziel erreicht**.
- **Eine Nachricht nach dem Tageslauf** („Heute zu tun“, wichtigste Punkte zuerst): Ausstiegsregel ausgelöst, neuer Stop laut Regel, Makro-Ampel wechselt (entschieden wird wie im Test einmal im Monat, am letzten Handelstag; der Zustand gilt bis zum nächsten Monatsende), neue Kaufsignale, Sparplan morgen fällig, Screener über der Obergrenze (höchstens alle 30 Tage), eigene Kursalarme der Watchlist. Endet der Tageslauf nach 21 Uhr, stellt ntfy sie erst um `push.morning` (07:30) zu.
- **Kaufsignale nur mit Platz:** Liegt der Screener-Teil über deiner Obergrenze (Kern › Stand), stehen neue Signale nur in der App. Profile ohne ETF-Kern haben keine Grenze.
- **Freitags eine Wochenzusammenfassung:** jedes Depot gegen den Welt-ETF und wie viele Hinweise nur in der App stehen (News, Watchlist-Termine, Marktnotizen, Dividenden ...). News, Watchlist und Marktnotizen lassen sich als Einzel-Push wieder zuschalten.

- Das Thema ist geheim wie ein Passwort: wer es kennt, liest mit. „Neues Thema“ erzeugt ein anderes.
- Optional eine App-Adresse (z. B. `http://192.168.178.20:8765`) eintragen, dann öffnet ein Tipp auf die Nachricht die App.
- Alternativ per Umgebungsvariable `FIND_STOCKS_NTFY_TOPIC` (z. B. in `.env` und `docker-compose.yml`).
- Der Stop-Wächter läuft nur, solange der Server läuft (Docker), und ersetzt **keine Stop-Order beim Broker**. Intervall: `push.stop_watch_minutes` in settings.yaml. Lief an einem Tag nichts und der Kurs hat den Stop berührt, meldet der nächste Tageslauf das nachträglich („Stop war am … erreicht“), solange derselbe Stop gilt und der Tag höchstens 20 Handelstage her ist.

Zusätzlicher Schutz: Wer das Thema kennt, kann mitlesen. Mit einem reservierten Thema (ntfy.sh-Konto) oder eigenem ntfy-Server mit Anmeldung den Zugangsschlüssel in `~/.find_stocks/ntfy_token` (eine Zeile) oder `FIND_STOCKS_NTFY_TOKEN` hinterlegen. Die App sendet ihn mit und zeigt nur an, ob einer hinterlegt ist.

## Abrechnungen von Trade Republic einlesen

Depot › Buchungen › „Abrechnungen oder CSV einlesen“: PDFs oder den CSV-Transaktionsexport auswählen, Vorschau prüfen, „Ausgewählte buchen“.
Im Terminal: `find-stocks import ~/Downloads/TR --profil Haupt` (Vorschau), mit `--buchen` buchen.

- Erkannt werden Käufe, Verkäufe, Sparplan-/Saveback-Ausführungen und Dividenden, im alten Layout und im Layout seit 2026.
- CSV erfasst EUR-Wertpapierbuchungen für Aktien und ETFs im Hauptkonto. Die Transaktions-ID erkennt Wiederholungen.
  PDF und CSV werden zusätzlich über Buchungsart, ISIN, Datum, Stückzahl und Betrag abgeglichen. In derselben Auswahl hat
  das passend zugeordnete PDF Vorrang. Dividenden mit unklarer Trennung von Quellensteuer und deutscher Steuer sowie
  Wertpapierbuchungen mit Korrekturen brauchen die PDF-Abrechnung.
- Das CSV-Ergebnis ist eine Wertpapierhistorie. Kartenumsätze, Zinsen und Kontotransfers werden übersprungen.
- Gebucht werden die echten Beträge: Gebühr, einbehaltene Steuer und Quellensteuer laut Abrechnung. Verlusttöpfe und
  Freibetrag rechnet die App weiter selbst, die gezahlte Steuer im Jahresstand stimmt danach mit TR überein.
- Doppelte: jede Abrechnung wird über ihre Ausführungsnummer wiedererkannt. Sieht ein Trade aus wie ein schon von Hand
  eingetragener, ist er nicht angekreuzt. Eine von der App geschätzte Dividende wird durch die echte ersetzt.
- Sparpläne, die in der App schon als Sparplan laufen, sind nicht angekreuzt (sonst doppelt gezählt).
- Reicht das Cash im Profil für einen Kauf nicht, gilt der Rest als Einzahlung und das Startkapital steigt mit.
- Kürzel: aus der ETF-Liste, der TR-Liste, früheren Importen oder der Yahoo-Suche; sonst in der Vorschau eintragen.
- Nicht eingelesen: Kosteninformationen, Stornos, Zinsen, Steuerkorrekturen, Kapitalmaßnahmen. Vorabpauschalen
  bucht die App selbst (siehe unten), die Abrechnung wird übersprungen und nicht zusätzlich gebucht.

**Vorabpauschale** (§ 18 InvStG): Am ersten Tageslauf ab dem ersten Werktag des Jahres bucht die App je ETF-Position
die Vorabpauschale des Vorjahres (Kurs 1.1. × Basiszins × 0,7, höchstens Wertzuwachs plus Ausschüttungen, minus
Ausschüttungen, Zwölftel für im Jahr gekaufte Anteile). Steuer im neuen Jahr (70 % steuerpflichtig, Freibetrag,
allgemeiner Topf), vom Cash abgezogen. Beim Verkauf mindert sie den Gewinn der verkauften Anteile (§ 19 InvStG),
in Vorschau und Buchung. Prüfen oder nachholen: `find-stocks vorabpauschale [--profil P] [--jahr 2026] [--trocken]`.

## Mac-App mit Docker (dauerhaft im Hintergrund)

Wie der bisherige Aktien Screener: Der Server läuft als Docker-Container `find_stocks` (`restart: unless-stopped`, Zeitzone Europe/Berlin für den 22:20-Tageslauf), die Mac-App ist ein natives Fenster darum.

```bash
# Datenordner festlegen (Profile, Positionen, Kurse); sonst ~/.find_stocks
echo "FIND_STOCKS_HOME=$HOME/.find_stocks" > .env
bash run.sh                    # Image bauen und Container starten (nur 127.0.0.1:8765)
bash mac/build.sh --install    # App nach ~/Applications/FindStocks.app
open ~/Applications/FindStocks.app
```

- Die App prüft beim Start, ob find-stocks antwortet. Wenn nicht, öffnet sie Docker Desktop, wartet bis zu 90 s und startet den Container über `run.sh --app` (ohne Neubau, wenn das Image existiert). Startprotokoll: `~/Library/Logs/find-stocks/startup.log`.
- Fenster schließen beendet die App nicht, Klick aufs Dock-Symbol holt das Fenster zurück. Den Container beendet die App nie, der Tageslauf läuft weiter, solange Docker läuft.
- Menü „Ansicht“: Neu laden (⌘R), Im Browser öffnen, Startprotokoll öffnen. Externe Links öffnen im Browser.
- Im Dock behalten: App starten, Rechtsklick aufs Dock-Symbol › Optionen › Im Dock behalten.
- **Update:** `git pull && docker compose build && docker compose up -d` (oder einfach `bash run.sh`). Ändert sich `mac/FindStocks.swift`, zusätzlich `bash mac/build.sh --install`.
- **Daten und Backup:** Alles liegt in einer SQLite-Datei, standardmäßig `~/.find_stocks/find_stocks.db` (Profile, Positionen, Trades, Steuerstand, Kurse). Für ein Backup diese Datei kopieren, am besten bei gestopptem Container (`docker compose stop`). Die Kurse lassen sich jederzeit neu laden, Trades und Steuerstand nicht.
- **Docker Desktop** muss in den Anmeldeobjekten stehen (Docker › Settings › General › „Start Docker Desktop when you sign in“), dann läuft der Tageslauf auch ohne geöffnete App.
- Die Konsole im Container: `docker exec -it find_stocks find-stocks scan --profil Haupt`.
- Für das iPhone im WLAN `FIND_STOCKS_BIND_ADDRESS=0.0.0.0` in `.env` setzen und `bash run.sh` ausführen. Es gibt keinen Login, also nur im eigenen WLAN.

## Optionale Schlüssel

| Variable | Wofür | Kosten |
|---|---|---|
| `SEC_USER_AGENT` | US-Insiderkäufe über SEC EDGAR (`scan --insider`), Wert z. B. `"Max Muster max@example.com"` | kostenlos |
| `ANTHROPIC_API_KEY` | News mit Claude bewerten statt mit Stichwörtern (`scan --news --ki`) | wenige Cent pro Tag |

Ohne Schlüssel läuft alles, nur ohne diese Extras.

**Kandidaten-Prüfung mit Claude** (`find_stocks/candidate_review.py`, Lesehilfe, kein Kaufsignal): Python rechnet die drei Ebenen (Ertragsdynamik, Qualität/Bewertung, Trend), übernimmt den Stop aus dem Scanner und zählt Sektor, Land und Währung. Das Modell schreibt nur Thesis, Bear-Case und Invalidierung; jede Antwort wird gegen die Eingabe geprüft (gleiche Ticker, gleicher Stop, nur belegte Felder), bei Fehlern höchstens einmal nachgefragt. Aufruf: `python -m find_stocks.candidate_review run eingabe.json` (Schema: `find_stocks/config/candidate_review_input.schema.json`), Modell über `FIND_STOCKS_REVIEW_MODEL` (Standard `claude-opus-5-5`).

**Prüfung in der App** (Aktien-Ideen › Prüfung, ohne Sprachmodell): zeigt je Long-Signal die drei Ebenen, die Datenlücken mit Grund, den Stand jeder Zahl und das Klumpenrisiko der Liste. Gewinnüberraschung, Schätzungsrevision und Free Cashflow lädt `find_stocks/ertragsdaten.py` von Yahoo (im Tageslauf oder über „Kennzahlen laden“, höchstens alle 20 Stunden). Veraltete, fehlende oder unplausible Werte bleiben „keine Daten“. Der Tageslauf schreibt alle geprüften Signale und täglich 24 Aktien des S&P 500 reihum unveränderlich ins Schattenprotokoll (`find_stocks/kandidatenpruefung.py`, Export auf der Seite; einmal im Monat herunterladen und sichern). Kriterien des Vorwärtstests: docs/experimente.md, Runde 33.

## Wie die Signale entstehen

Die Setups stützen sich auf Effekte, die in der Forschung **nach Kosten** beschrieben sind (Details: Recherche-Bericht im Projekt). Die eigenen Tests (docs/experimente.md) bestätigen das für keine Regel verlässlich: Mit zeitpunktgenauen Indexlisten fällt das Alpha je Trade der Standardregel auf −0,36 % (Runde 3), kein Markt ist belastbar (Runde 9), und gegen einen Index-ETF mit Dividenden bleibt nur in Australien und China ein schwacher Beleg (Runde 34). Jede Zeile im Scan zeigt die Evidenzstufe (Werte aus `signals.SETUPS`).

| Setup | Seite | Horizont | Idee | Evidenz |
|---|---|---|---|---|
| `momentum_trend` | Long | Mittel | Composite im obersten Dezil des Marktes | schwach |
| `insider_cluster` | Long | Swing | Mehrere Insider kaufen am Markt (US, Form 4) | nicht belegt |
| `breakout` | Long | Kurz | Neues 52-Wochen-Hoch bei Top-Momentum und Volumen | teilweise belegt |
| `pullback` | Long | Swing | Rücksetzer an MA20/RSI(3) < 30 bei Top-Momentum | Heuristik |
| `momentum_down` | Short | Mittel | Composite im untersten Dezil, halbe Größe | nicht belegt |
| `dtc_short` | Short | Swing | Days-to-Cover 5–15 Tage, negatives 12-1-Momentum, unter MA200 (nur US) | nicht belegt |
| `rebound_fail` | Short | Swing | Erholung im Abwärtstrend scheitert an MA20 | Heuristik |
| `breakdown` | Short | Kurz | Bruch des 20-Tage-Tiefs mit Volumen | Heuristik |

### Formeln

**Residual-Momentum** (Blitz/Huij/Martens 2011, Sharpe 0,48 statt 0,25): Monatsrenditen jeder Aktie werden über 36 Monate auf Markt und Sektor regressiert, `r = a + b_m·Markt + b_s·Sektor + e`. Signal = Summe der Residuen der Monate t−11 … t−1 geteilt durch ihre Standardabweichung. So zählt nur die firmeneigene Stärke, nicht der Rückenwind von Markt oder Branche.

**Composite** (Mittel-Horizont): Jeder Baustein wird je Land **und Sektor** in einen z-Wert umgerechnet (sektorneutral, auf ±3 begrenzt) und gewichtet gemittelt: Residual-Momentum 35 %, Qualität (ROA, Bruttomarge) 25 %, 52-Wochen-Hoch-Nähe 15 %, niedrige Volatilität 15 %, Value (1/KBV, 1/KGV) 10 %, Sektor-Trend 10 %. Einstieg im obersten Dezil, **Halteband**: halten, bis der Rang bei der monatlichen Prüfung (jeder 21. Handelstag nach dem Kauf, im Depot wie im Backtest) unter 60 % liegt (Novy-Marx/Velikov: senkt die Handelskosten; 60 % statt 80 % seit Experiment E2). Qualität und Value gibt es nur im Live-Scan, weil die Fundamentaldaten nicht zeitpunktgenau sind.

**Marktlage je Land**: Index über/unter MA200, 20-Tage-Volatilität (nervös ab 1,25 × Jahresmedian oder 25 %), Marktbreite (Anteil Aktien über MA200, unter 40 % = schmale Rally), Erholung nach Bärenmarkt (24 Monate negativ, letzter Monat positiv → Momentum-Crash-Gefahr, Daniel/Moskowitz). Shorts nur im Abwärtsmarkt und nicht in solchen Erholungen.

**Zinsen und Kredit** (`^TNX`, `^IRX`, `HYG/IEF`, `^VIX`): Zinsrichtung (10J über MA200 und +0,25 PP in 3 Monaten), Zinskurve 10J−3M (invertiert = Rezessions-Vorlauf), Kreditstress (HYG/IEF unter MA200 und −3 % in 3 Monaten), VIX über 25. Sie wirken als Regime-Filter, nicht als Einzelaktien-Signal: vorsichtigere Limits und engere Grenzen für zinsempfindliche Sektoren (Zinsbeta je Sektor). Außerdem rechnen sie als Kosten: Knock-out-Finanzierung = Marge − Referenzzins, und der Cash-Zins geht als Mindestrendite in die Rechnung ein, gegen die ein Trade nach dem Verfall-Abschlag verglichen wird.

**Übernahme-Filter**: Sprung über 15 % in den letzten 120 Tagen, danach 20-Tage-Volatilität unter 35 % der Jahresvolatilität → der Kurs klebt am Angebotspreis, die Aktie wird ausgeschlossen.

**Datenprüfung (fail closed)**: Jede Kursreihe wird gegen den Handelskalender ihres Index geprüft. Hängt sie mehr als 2 Handelstage hinterher, fehlen in den letzten 60 Handelstagen mehr als 3 Tage oder steht der Kurs 5 Tage ohne Umsatz still, meldet der Scan die Aktie nicht (mit `--alle` sichtbar, aber ohne Größe). Bei offenen Positionen erscheint eine Warnung, weil der Stop-Check sonst auf alten Kursen beruht. Sind die Indexkurse selbst älter als 2 Werktage, warnt der Scan vor dem Ergebnis.

**Screener gegen Welt-ETF (`find-stocks vergleich --profil …`)**: Jeder echte Screener-Trade wird mit einem Schatten-Trade verglichen: derselbe Euro-Betrag am selben Tag in den Vanguard FTSE All-World (`vergleich.etf` in settings.yaml), beim Verkauf derselbe Anteil wieder raus. Dazu das ganze Profil mit Cash gegen „Startkapital am ersten Tag in den ETF“ und ein Urteil (vor 12 Monaten „noch zu früh“). Die App zeigt das unter Depot › Rendite, für die Signale des Vorwärtstests unter Aktien-Ideen › Regeltests. ETF-Käufe und importierte Sparpläne zählen nicht als Screener-Trade.

**Wochenbericht (`find-stocks wochenbericht`)**: Alle Profile (Testprofile und echtes Depot) gegen den Welt-ETF über denselben Zeitraum: Startkapital am Tag, an dem das Profil angelegt wurde, gegen denselben Betrag an diesem Tag im ETF. Tabelle mit Wert, Ergebnis, ETF, Differenz, Veränderung zur Vorwoche sowie bester und schlechtester Position im Zeitraum. Läuft im Tageslauf mit, speichert einen Stand pro Tag (für die Wochenveränderung), schreibt `~/.find_stocks/berichte/wochenbericht-JJJJ-KWnn.md` und steht im Datenstand für den Chat. Ein- und Auszahlungen (Depot › Buchungen › „Ein- oder Auszahlung eintragen“, `/api/cashflow`, oder aus dem PDF-Import, Tabelle `deposits`) zählen nicht als Gewinn. Von Hand geändertes Startkapital ohne Eintrag dort erkennt der Bericht nicht.

**Depot-Backtest nach Steuern**: `find-stocks backtest` spielt die Trades zusätzlich mit einem kleinen Depot nach (`--kapital`, Standard Profil-Kapital, `--plaetze 3`): ganze Stücke, Gebühr je Order, Spread, Euro-Dollar-Kurs, Abgeltungsteuer mit Soli, Freibetrag und Aktien-Verlusttopf, am Ende alles verkauft und versteuert. Maßstab ist dasselbe Kapital im Welt-ETF mit Vorabpauschale. Weil mit 3 Plätzen wenige Trades entscheiden, laufen 200 Varianten mit zufälliger Auswahl unter den Signalen eines Tages (`--laeufe`). `--marktampel` rechnet mit Marktampel, `--zeitpunktgenau` nur mit den Tagen, an denen eine US-Aktie wirklich im S&P 500 war, plus ausgeschiedenen Firmen (vorher einmal `find-stocks daten ausgeschiedene`). Ergebnisse: docs/experimente.md. Ohne `--zeitpunktgenau` wird mit heutigen Indexlisten gerechnet, das macht das Ergebnis zu gut (Überlebens-Verzerrung).

**Index-Ampel** (im Terminal `--marktampel`, Standard aus): keine neuen Käufe, solange der Index des Markts unter seiner 200-Tage-Linie liegt. Signale erscheinen dann gesperrt und zählen nicht im Vorwärtstest. Schalter in der App unter Einstellungen › Kauf- und Verkaufsregeln oder `find-stocks profil aendern NAME --marktampel an`.

**Einstieg**: Kauf zur Eröffnung des nächsten Handelstags, solange sie höchstens 0,5 ATR (ATR des Horizonts am Signaltag) über dem Signal-Schluss liegt, wie im Backtest (`entry.max_gap_atr`). Die App nennt dafür ein Limit = Signal-Schluss + 0,5 ATR (`entry.limit_atr`); öffnet die Aktie darüber, gab es im Backtest keinen Kauf.

**Vorwärtstest (`find-stocks journal`)**: Jedes gemeldete Signal wird mit Kursdatum, k, Positionsgröße und Tarif gespeichert und nach Ablauf mit denselben Regeln wie der Backtest ausgewertet (Einstieg zur nächsten Eröffnung, keine Ausführung bei Lücke > 0,5 ATR, Stop, Trailing, Zeitstops), nach Gebühren, Spread und Knock-out-Kosten. Ein Signal, das mehrere Tage hintereinander erscheint, zählt einmal. Die Tabelle stellt das Live-Ergebnis neben den Backtest. Das Halteband im Mittel-Horizont rechnet mit dem Composite-Rang aus dem Kontext des letzten Scans (ohne Qualität/Value, wie im Backtest). Grenze: unter etwa 30 Signalen je Setup ist das Ergebnis vor allem Zufall.

## Ausstieg

| | Kurz | Swing | Mittel |
|---|---|---|---|
| Stop | 2 × ATR(14) | 2,5 × ATR(14) | 4 × ATR(22) |
| Trailing (Chandelier) | ab +1 R: 10-Tage-Hoch − k × ATR | 22-Tage-Hoch − k × ATR | aus (A/B-Variante: 3 × ATR(22)) |
| Ziel | +2 R als Alarm | keins (Profil-Schalter „Verkaufsziel +3 R“) | keins, Halteband (Profil-Schalter „Verkaufsziel +3 R“, Runde 8: je Trade −1,8 %) |
| Break-even | nein | ab +2 R | nein |
| Zeitstop | 10 Tage ohne +1 R, max. 15 | 25 Tage ohne +1 R, max. 40 | max. 12 Monate |

**k je Aktie (MAE-Methode)**: größter Rücksetzer vom laufenden Hoch (in ATR) in früheren Gewinner-Trends der Aktie, davon das 85. Perzentil. Geschrumpft zum Standardwert mit `w = n/(n+40)` und auf 2–5 begrenzt. Stops sind ein Risikowerkzeug, kein Renditewerkzeug (Kaminski/Lo), deshalb weit. Es gibt bei TR/Scalable kein OCO: Nur der Stop wird als Order gesetzt, Ziele sind Alarme.

## Positionsgröße und Risiko

- **Kernformel**: `Stück = floor(Kapital × r / (|Einstieg − Stop| + Gap-Puffer))`, r = Risiko je Trade (`--risiko 1` = 1 % oder `auto` nach Risikoklasse).
- **Abschläge**: Volatilitätssprung (ATR14/ATR100 > 1,5) halbe Größe; Depot über 10 % im Minus 20 % kleiner (Turtle-Regel); Short-Momentum halbe Größe; Quartalszahlen im Horizont halbe Größe (Kurz-Trades vor Zahlen gar nicht).
- **¼-Kelly-Obergrenze** aus dem Backtest: `f = p − (1 − p)/b`, b = Ø Gewinn / Ø Verlust; Risiko je Trade höchstens f/4.
- **Kostenregeln**: Gebühren > 1 % der Position → verwerfen oder auf Mindestgröße anheben (Risiko wird ausgewiesen); Warnung, wenn Kosten > 10 % des Risikos.
- **Dynamische Klumpenlimits** (je nach Marktlage „Bulle ruhig“, „Bulle nervös“, „Bär“; Kreditstress, inverse Kurve oder VIX > 25 machen eine Stufe vorsichtiger):
  - max. Positionen nach Kapital (unter 250 € 1, bis 900 € 3, ab 900 € 4, ab 1.100 € 5, ab 5.000 € 8–10) × 1,0 / 0,75 / 0,6
  - Gesamtrisiko aller offenen Stops 4/6/8 % (je nach Risiko je Trade) × 1,0 / 0,75 / 0,6. Zwischen 900 und 5.000 € darf es höher sein, damit 4 bis 5 Mindestpositionen passen: bei Trade Republic 120 € (4 Positionen) oder 150 € (5 Positionen), also höchstens rund 13,6 % des Depots. Als Marktlage zählt bei diesen Depots die schwächere aus USA und Deutschland, sonst die schwächste aller Märkte (Runde 35 in `docs/experimente.md`; gilt nicht fürs Papier-Profil)
  - je Sektor 2, +1 bei starkem Sektor im ruhigen Markt, −1 bei schwachem Sektor, nervösem Markt oder zinsempfindlichem Sektor bei steigenden Zinsen; zwischen 900 und 5.000 € nie mehr als 2
  - je Land höchstens 75 % / 60 % / 40 % der Long-Positionen
  - 60-Tage-Korrelation zu bestehenden Positionen höchstens 0,80 (nervös 0,70)
- `depot` zeigt die Aufteilung nach Sektor, Land und Währung.

## Backtest-Protokoll

`find-stocks backtest` zeigt je Setup und Horizont: Netto nach Gebühren und Spread, t-Statistik, **Deflated Sharpe Ratio** (Bailey/López de Prado, korrigiert für die Zahl der getesteten Varianten), **Alpha** nach Kosten gegen einen Index-ETF des Markts mit Dividenden im selben Zeitraum (t nach Newey-West, weil sich die Trades überlappen; „keine Daten“, solange die Vergleichsreihe fehlt), Netto bei **doppelten Kosten**, positive Kalenderjahre, die letzten 30 % als Out-of-Sample-Kontrolle. „Robust“ heißt: netto > 0, t ≥ 3, DSR > 0,95, mindestens 100 Trades und `n ≥ 9·(sd/Ø)²`, Mehrheit der Jahre positiv, letzte 30 % positiv. Das gelingt in steigenden Märkten auch Zufallskäufen; ob ein Setup mehr bringt als der Index, steht getrennt daneben (Alpha > 0 bei t ≥ 2). Plane mit der halben Backtest-Rendite (McLean/Pontiff: −58 % nach Veröffentlichung).

A/B-Tests (werden nicht gespeichert): `--makro` (keine neuen Longs bei Kreditstress), `--mittel-variante chandelier`, `--k 3` (fester Multiplikator, Robustheit über k = 2,5 … 4).

## Watchlist-Reviewer (Kontrakt für den KI-Prompt)
`find_stocks/watchlist_review.py` legt Eingabe und Ausgabe des Watchlist-Review-Prompts (`find_stocks/config/watchlist_review_prompt.md`) als Pydantic-Modelle fest. Die Antwort des Modells wird hart geprüft: nur Ticker, Kurse, Sektoren, Faktor-Tags und Quellen aus `tool_universe` und `recent_news`, erlaubte Actions (`KEEP`, `WATCH_PULLBACK`, `TRIM_OR_EXIT`, `REPLACE`), Datum je Quelle, `stale_flag` ab `stale_after_days`, `stayed_with_prior_list` passend zur Tickermenge. Listengröße, Sektor-Cap und Faktor-Anteil werden nachgerechnet (`RiskGates.fuer_kapital(betrag)` setzt sie passend zur Depotgröße: unter 1.000 € 3 Titel, bis 5.000 € 5, bis 25.000 € 8, darüber 10); ein verletztes Gate ist erlaubt, muss aber als `false` gemeldet und begründet sein.
```bash
python -m find_stocks.watchlist_review check eingabe.json antwort.md   # Antwort prüfen
python -m find_stocks.watchlist_review schema                          # JSON-Schemas in config/ neu schreiben
```
Beispiel mit Mock-Daten: `tests/fixtures/watchlist/`. Keine Anlageberatung.

## Konfiguration

Gebühren, Spreads, Horizonte und Grenzen stehen in `find_stocks/config/brokers.yaml` und `settings.yaml`. Eigene Werte kannst du in `~/.find_stocks/brokers.yaml` bzw. `settings.yaml` überschreiben, z. B. wenn ein Broker die Preise ändert.

## Grenzen

- yfinance ist inoffiziell und wurde zeitweise von Yahoo gedrosselt; das Tool cacht lokal und lädt nur fehlende Tage nach.
- Indexlisten enthalten nur heutige Mitglieder: Backtests sehen dadurch eher zu gut aus (Überlebens-Verzerrung).
- Die Steuerberechnung ist eine Schätzung; die echte Abrechnung macht der Broker. Die Aktien-Verlustregel liegt beim BVerfG (2 BvL 3/21) und ist in `find_stocks/tax.py` abschaltbar.
- Knock-out-Produkte (WKN) sucht das Tool nicht, dafür gibt es keine freie Datenquelle. Es nennt die sinnvolle Barriere.
- Fundamentaldaten und Short-Daten von Yahoo sind nicht zeitpunktgenau und für deutsche Aktien lückenhaft; Zinsdaten gibt es kostenlos nur für die USA (EZB-Satz in `settings.yaml` pflegen).

## Tests

```bash
pytest
```
