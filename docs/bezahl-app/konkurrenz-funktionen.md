# Fehlende Funktionen der Konkurrenz: Spezifikation Prio 1

Stand 11. 12. 2026. Teil 9 des Plans „find-stocks als Bezahl-App“ (Claude-Doc, Abschnitt „Funktionen der Konkurrenz,
die noch fehlen“). **Nur Spezifikation.** Code für die Bezahl-Version erst nach Noahs Freigabe und mindestens
60 Vorverkäufen. Die Spezifikation beschreibt, was gebaut wird, woran es hängt und wann es fertig ist.

## Ergebnis des Sinn-Checks

Vier der fünf Prio-1-Punkte bleiben. Zwei Einschätzungen im Plan stimmen nach dem Abgleich mit dem Code nicht:

| Funktion | Plan sagt | Befund | Folge |
| --- | --- | --- | --- |
| Broker-Importe | je Broker 2–4 Tage | Stimmt, aber zuerst fehlt ein gemeinsames Datenmodell für Kontobewegungen (Ein-/Auszahlung, Zinsen, Steuerkorrektur). Ohne das stimmen später die Rendite-Kennzahlen nicht. | Reihenfolge: Datenmodell, dann Umzugs-Import (Parqet/Portfolio Performance), dann einzelne Broker |
| Bank-Anbindung | Prio 1, 2–3 Wochen | PSD2-Kontozugriff deckt Girokonten, nicht Depots. Depot-Abruf gibt es nur über Spezialanbieter (wealthAPI, brokerize) mit Lücken bei Trade Republic und Scalable, also genau bei unserer Zielgruppe. Preise nur auf Anfrage. | **Auf Prio 2 schieben**, nach den ersten 100 Kunden. Der Umzugs-Import deckt den Bedarf beim Start. Entscheidung bei Noah |
| Rendite-Kennzahlen | 3–5 Tage | Stimmt. Kurse und Trades liegen schon vor, die tägliche Depotbewertung muss neu gebaut werden. | bleibt |
| ETF-Durchleuchtung | 1 Woche | Die Daten sind das Problem: iShares verbietet die kommerzielle Nutzung der Bestandslisten. Twelve Data liefert Zusammensetzungen erst ab dem Ultra-/Enterprise-Tarif, UCITS-Abdeckung ungeprüft. | bleibt Prio 1, aber erst nach Datentest; Fallback: nur Länder/Branchen |
| Dividenden-Prognose | 3–4 Tage, „nur Kalender“ | Gibt es schon zum großen Teil: `dividends.payload` rechnet 12 Monate voraus, netto nach Quellensteuer, Freibetrag und Teilfreistellung. Es fehlen iCal, Monatsansicht, Sparplan-Zuwachs und eine lizenzierte Datenquelle. | Aufwand 2–3 Tage |

Jede Funktion soll mit dem Kern von find-stocks verbunden sein (Steuer vor dem Verkauf, ehrlicher Vergleich mit dem
ETF). Sonst ist sie nur ein Nachbau und kein Grund, von Parqet oder getquin zu wechseln.

Keine der vier Funktionen ist Anlageberatung: alle zeigen nur, was im eigenen Depot ist oder war. Hinweise bleiben
neutral (kein „verkaufen“, kein „umschichten“).

---

## 1. Broker-Importe

**Ziel:** Ein Kunde mit Depot bei einem der großen deutschen Broker hat sein Depot in unter 10 Minuten vollständig
in der App: Bestände, Einstandskurse nach FIFO, Gebühren, gezahlte Steuer, Dividenden, Ein- und Auszahlungen.

**Warum zuerst:** Ohne vollständiges Depot funktionieren Steuer-Lotse, ETF-Vergleich und Rendite nicht. Bei der
Konkurrenz ist der Import das Erste, was ein neuer Kunde tut.

### Heute

`find_stocks/trimport.py` liest Trade-Republic-PDFs (zwei Layouts) und den TR-CSV-Export. Gebucht werden Kauf,
Verkauf, Sparplan und Dividende. Übersprungen werden Zinsen, Stornos, Steuerkorrekturen und Kapitalmaßnahmen.
Einzahlungen entstehen nur indirekt (ein Kauf, für den das Cash nicht reicht, legt einen Eintrag in `deposits` an).
Auszahlungen gibt es nicht.

### Umfang

1. **Gemeinsames Format** (Vorarbeit, 3 Tage). Jeder Import liefert eine Liste von Buchungen in einem Format:
   `art` (kauf, verkauf, sparplan, dividende, einzahlung, auszahlung, zins, steuerkorrektur, gebuehr, split,
   kapitalmassnahme), `datum`, `valuta`, `isin`, `name`, `stueck`, `kurs`, `waehrung`, `devisenkurs`,
   `brutto_eur`, `gebuehr`, `steuer`, `quellensteuer`, `netto`, `beleg_id`, `quelle` (Broker und Datei),
   `fehler`, `hinweise`. Das heutige Feld-Set von `parse_text` ist die Grundlage. Neue Tabelle `cash_flows`
   (Profil, Datum, Betrag, Art, Quelle) ersetzt `deposits` und kennt auch Auszahlungen.
   Vorschau, Doppelt-Erkennung (`doc_key`), Reihenfolge und Buchen bleiben wie heute, nur broker-unabhängig.
   Die Broker-Erkennung läuft am Inhalt (Absender, BIC, Kopfzeile), nicht am Dateinamen.
2. **Umzugs-Import** (2 Tage): CSV-Export von Parqet und Portfolio Performance. Damit kommt jeder Kunde mit
   seinem kompletten Verlauf bei jedem Broker rein, den diese Tools schon lesen. Das ist der schnellste Weg zu
   „alle Broker“ und zielt genau auf Wechsler.
3. **Scalable Capital** (2 Tage): offizieller CSV-Export aller Transaktionen (seit 12/2024 im PRIME- und
   PRIME+-Broker). Für den Free-Broker zusätzlich PDF-Abrechnungen (Baader-Layout, 3 Tage).
4. **Einzelne PDF-Broker**, je 3–4 Tage, Reihenfolge nach Wartelisten-Angaben: ING, comdirect, Consorsbank,
   flatex. Die Warteliste fragt deshalb „Bei welchem Broker bist du?“.

### Regeln

- Belege werden nach dem Import gelöscht, nur die Buchungen bleiben (siehe Cybersecurity im Plan). Größe je Datei
  höchstens 5 MB, höchstens 5.000 Zeilen je CSV wie heute.
- Was nicht sicher erkannt wird, wird nicht gebucht, sondern mit Grund als „übersprungen“ gezeigt.
- Kapitalmaßnahmen (Split, Spin-off) werden erst erkannt und angezeigt, gebucht nach Bestätigung durch den Kunden.
- Kein fremder Code: Portfolio Performance steht unter der Eclipse Public License 1.0. Dessen Importer werden nicht
  kopiert. Als Testmaterial dienen anonymisierte Abrechnungen von Testkunden (Namen, IBAN, Depotnummer geschwärzt).

### Fertig, wenn

- Je Broker mindestens 20 echte, anonymisierte Belege aller Arten als Test-Fixtures, alle Tests grün.
- Nach dem Import stimmen Bestand und Einstand je Position auf den Cent mit der Depotübersicht des Brokers überein
  (bei 5 Testkunden geprüft).
- Ein zweiter Import derselben Dateien bucht nichts doppelt.

**Aufwand:** 3 Tage Format, 2 Tage Umzugs-Import, 2–5 Tage Scalable, 3–4 Tage je weiterem Broker. Zum Start:
Format, Umzug, Scalable, ING, comdirect, also etwa 3 Wochen.

**Hängt an:** Mehrbenutzer-Umbau (Belege je Kunde getrennt), Datenquelle für ISIN-zu-Kurs (Teil Daten).

---

## 2. Rendite-Kennzahlen

**Ziel:** Der Kunde sieht für jeden Zeitraum (1 M, 3 M, lfd. Jahr, 1 J, 3 J, seit Start, frei wählbar) zwei Zahlen:
die zeitgewichtete Rendite (TTWROR) und den internen Zinsfuß (IZF). Und daneben dieselben Zahlen für den Welt-ETF
mit genau seinen Ein- und Auszahlungen.

**Warum find-stocks das besser kann:** Parqet und getquin zeigen die Rendite. find-stocks zeigt zusätzlich, ob sich
der Aufwand gelohnt hat: „Dein IZF 6,1 % im Jahr, derselbe Geldfluss im Welt-ETF 8,4 %.“ Das ist die Frage, die
der Plan in den Mittelpunkt stellt.

### Heute

`vergleich.depot_vs_etf` vergleicht jeden Screener-Trade mit einem Schatten-Trade im ETF. `whole_depot_vs_etf`
vergleicht das ganze Profil, aber nur ohne importiertes Altdepot. Eine tägliche Depotbewertung gibt es nicht.

### Rechnung

- **Tägliche Bewertung** `V_t`: Cash plus Stück × Schlusskurs × Devisenkurs je offener Position, rekonstruiert
  aus `trades` und `cash_flows`. Wird nachts für den Vortag fortgeschrieben, bei einem Import ab dem ältesten
  geänderten Tag neu gerechnet.
- **TTWROR:** Tagesrenditen `r_t = (V_t − F_t) / V_{t−1} − 1`, mit `F_t` = Ein- minus Auszahlungen am Tag t
  (Zufluss zum Tagesende gebucht). Zeitraum: Produkt aller `(1 + r_t)` minus 1. Annualisiert nur ab 1 Jahr.
- **IZF:** Zinssatz, bei dem der Barwert aller Zahlungen plus Anfangs- und Endwert null ist. Lösung per
  Newton-Verfahren mit Bisektion als Rückfall; tagesgenau (Act/365).
- Dividenden, Zinsen und Steuererstattungen bleiben im Depot (kein Abfluss). Gebühren und Steuern mindern die
  Rendite. Ein Schalter zeigt die Rendite **nach Steuer** (Standard) oder vor Steuer.
- **ETF-Schatten:** jede Einzahlung am selben Tag in den Welt-ETF (Kaufkosten und Spread wie heute in
  `vergleich.settings`), jede Auszahlung aus ihm. Daraus TTWROR und IZF des Schattens.

### Anzeige

- Depot-Seite: zwei Zahlen oben, darunter eine kurze Erklärung in einem Satz je Zahl („Wie gut waren deine
  Entscheidungen“ / „Was dein Geld wirklich verdient hat“).
- Linie des Depotwerts und des Schattens über die Zeit, Ein-/Auszahlungen als Punkte.
- Tabelle je Kalenderjahr: TTWROR, IZF, Schatten, Differenz in Euro.
- Je Position: Gewinn in Euro und IZF der Position, damit Sparplan-Positionen fair aussehen.

### Fertig, wenn

- Unit-Tests mit Handbeispielen (eine Einzahlung, zwei Einzahlungen bei steigendem und fallendem Kurs, Auszahlung,
  Dividende, Split), Ergebnisse gegen Portfolio Performance mit denselben Buchungen auf 0,01 Prozentpunkte gleich.
- Bewertung eines Depots mit 5 Jahren Verlauf und 50 Positionen in unter 2 Sekunden.

**Aufwand:** 4–5 Tage. **Hängt an:** Datenmodell `cash_flows` aus Teil 1, historische Kurse aus einer
lizenzierten Quelle (Teil Daten).

---

## 3. ETF-Durchleuchtung

**Ziel:** Der Kunde sieht, was über seine ETFs und Einzelaktien zusammen wirklich im Depot steckt: nach Firma,
Land, Branche und Währung. Und wie viel seiner Einzelaktien er über die ETFs ohnehin schon besitzt.

**Warum find-stocks das besser kann:** Die Konkurrenz zeigt die Verteilung. find-stocks verbindet sie mit dem
Kern-und-Screener-Plan: „Apple ist über deinen Welt-ETF schon 4,1 % deines Depots, mit der Einzelaktie 9,3 %.“
Das passt zur offenen Frage einer Klumpen-Warnung (Runde 29) und bleibt reine Information.

### Daten (die eigentliche Hürde)

- iShares-Bestandslisten stehen frei als CSV im Netz, die Nutzungsbedingungen verbieten aber jede kommerzielle
  Nutzung und Weitergabe. Nicht verwenden.
- Twelve Data `etfs/world/composition`: Branchen, Länder, Anlageklassen und Top-Positionen mit Gewicht, 200 Credits je
  Abruf, erst ab Ultra (privat) bzw. Enterprise (Firma). Ob UCITS-ETFs an Xetra abgedeckt sind, steht nicht in der
  Doku.
- Vor dem Bau im Teil Daten prüfen: die 30 meistgehaltenen ETFs der Testkunden (z. B. VWCE, IWDA/EUNL, SXR8,
  EIMI) bei Twelve Data und Eulerpool abrufen, Abdeckung und Aktualität notieren, Lizenz für Anzeige an Kunden
  schriftlich bestätigen lassen.
- Abruf monatlich je ETF, nicht je Kunde. Bei 150 verschiedenen ETFs sind das 150 Abrufe im Monat.

### Stufen

1. **Länder, Branchen, Währungen** aus der ETF-Aufteilung plus Einzelaktien. Reicht, wenn nur Top-10-Positionen
   verfügbar sind.
2. **Firmen:** Top-Positionen je ETF plus Einzelaktien, zusammengeführt per ISIN. Unbekannter Rest als „übrige
   Firmen im ETF“.
3. **Überschneidung:** je Einzelaktie der Anteil, der schon über ETFs gehalten wird.

### Anzeige

Balken je Dimension (Land, Branche, Währung, Top-20-Firmen), Schalter „nur ETFs / nur Einzelaktien / alles“,
Datum der ETF-Daten sichtbar. Text neutral: „steckt zu x % in …“, keine Empfehlung.

### Fertig, wenn

- Datentest bestanden: mindestens 25 der 30 häufigsten ETFs mit Länder- und Branchenaufteilung, Stand höchstens
  45 Tage alt.
- Summe aller Anteile je Dimension 100 % (± 0,5 durch Rundung), getestet.

**Aufwand:** 1 Woche nach bestandenem Datentest. **Fallback:** Liefert keine bezahlbare Quelle die Daten, nur
Stufe 1 aus den Angaben in den Factsheets der Anbieter (Ländergewicht von Hand je ETF gepflegt, Top 30 ETFs), und
Stufen 2–3 auf später schieben.

---

## 4. Dividenden-Prognose

**Ziel:** Der Kunde sieht, wie viel Dividende in den nächsten 12 Monaten kommt, je Monat und je Zahlung,
**netto nach Quellensteuer und deutscher Steuer**, und kann die Termine in seinen Kalender übernehmen.

**Warum find-stocks das besser kann:** DivvyDiary und getquin zeigen meist brutto oder pauschal netto.
find-stocks rechnet schon heute mit dem echten Freibetrag des Jahres, dem Verlusttopf, anrechenbarer Quellensteuer
je Land und Teilfreistellung für ETFs, und zeigt die zurückholbare Quellensteuer (Schweiz, Frankreich, Dänemark).

### Heute

`find_stocks/dividends.py`: Prognose 365 Tage, angekündigt oder geschätzt (fortgeschrieben aus dem Abstand der
letzten Zahlungen), netto je Zahlung, Summen für 30 Tage und das laufende Jahr, erhaltene Dividenden je Jahr.
Datenquelle ist Yahoo, kommerziell nicht erlaubt.

### Neu

1. **Monatsansicht:** Balken je Monat für 12 Monate, netto, angekündigt und geschätzt farblich getrennt.
2. **Sparplan-Zuwachs:** Für Positionen mit aktivem Sparplan werden die bis zum Ex-Tag hinzugekauften Stücke
   mitgerechnet (schaltbar).
3. **Dividendenwachstum:** Schätzung mit der letzten Zahlung (wie heute), optional mit dem mittleren
   Wachstum der letzten 5 Jahre. Standard bleibt vorsichtig: letzte Zahlung.
4. **Kennzahlen:** Rendite auf den Einstand (Yield on Cost), Netto je Monat im Schnitt.
5. **iCal-Abo:** persönliche Adresse `…/kalender/<zufälliges Token>.ics` mit Ex-Tag und Zahltag je Position.
   Nur Ticker, Datum und Betrag netto, kein Name des Kunden. Token im Konto jederzeit neu erzeugbar (alte Adresse
   ungültig). Kalender-Apps rufen etwa stündlich ab; die Datei wird einmal täglich erzeugt und zwischengespeichert.
6. **Datenquelle:** Dividenden-Historie und angekündigte Termine aus dem lizenzierten Anbieter (Teil Daten).

### Fertig, wenn

- Prognose der letzten 12 Monate im Rückblick gegen tatsächlich gebuchte Dividenden der Testkunden geprüft:
  Abweichung der Jahressumme netto unter 10 %.
- iCal-Datei validiert (RFC 5545) und in Apple Kalender und Google Kalender abonniert getestet.

**Aufwand:** 2–3 Tage. **Hängt an:** Datenquelle, Broker-Importe (echte Bestände).

---

## 5. Bank-Anbindung (Vorschlag: Prio 2)

- PSD2-Kontoinformationsdienste (z. B. finAPI Access, ab 60 € netto im Monat bis 200 Nutzer) decken Zahlungskonten
  ab. Depot-Bestände sind nicht Teil von PSD2.
- Depot-Abruf bieten wealthAPI (BaFin-registrierter Kontoinformationsdienst) und brokerize (comdirect,
  Consorsbank, flatex). Trade Republic und Scalable sind dort nicht genannt; Preise nur auf Anfrage.
- Die Zielgruppe ist vor allem bei Trade Republic und Scalable. Dort bringt die Anbindung beim Start wenig.
- Dazu kommen Sicherheitsfragen (Zugangsdaten über Dritte) und laufende Kosten ab dem ersten Kunden.

**Vorschlag:** Prio 2, frühestens ab Stufe 2 (über 100 Kunden). Vorher Angebote von wealthAPI und brokerize
einholen und die Warteliste fragen, wie wichtig automatischer Abruf ist.

---

## Reihenfolge und Zeit

| Schritt | Inhalt | Tage | Hängt an |
| --- | --- | --- | --- |
| 1 | Gemeinsames Import-Format, `cash_flows` | 3 | Mehrbenutzer-Umbau |
| 2 | Umzugs-Import Parqet/Portfolio Performance | 2 | 1 |
| 3 | Rendite-Kennzahlen mit ETF-Schatten | 4–5 | 1, Daten |
| 4 | Dividenden-Prognose ausbauen, iCal | 2–3 | Daten |
| 5 | Scalable (CSV, dann PDF) | 2–5 | 1 |
| 6 | ING, comdirect (PDF) | 6–8 | 1, Testbelege |
| 7 | ETF-Durchleuchtung | 5 | Datentest |
| später | Consorsbank, flatex, Bank-Anbindung | je 3–4 / offen | Warteliste, Angebote |

Zusammen etwa 24–31 Arbeitstage, also 5–6 Wochen. Das passt zu den 5–7 Wochen im Plan, obwohl die Bank-Anbindung
herausfällt, weil das Import-Format und der Umzugs-Import neu dazukommen.

**Was vor dem Bauen gesammelt werden muss:** anonymisierte Belege von Testkunden je Broker (Wartelisten-Frage
„Würdest du uns geschwärzte Abrechnungen schicken?“), Ergebnis des Datentests, Noahs Entscheidung zur
Bank-Anbindung.

## Quellen

- [Scalable Capital: Export aller Broker-Transaktionen als CSV](https://at.scalable.capital/en/product-news/transactions-export) (12. 12. 2024)
- [Portfolio Performance: Lizenz EPL 1.0](https://help.portfolio-performance.info/en/about/)
- [Finanzfluss Copilot: zeitgewichtete Rendite und IZF](https://www.finanzfluss.de/copilot/hilfe/zeitgewichtete-rendite/)
- [iShares Nutzungsbedingungen](https://www.ishares.com/uk/professionals/en/compliance/terms-and-conditions)
- [Twelve Data: ETF composition](https://twelvedata.com/docs/llms/etfs/etf-composition.md)
- [finAPI Preise](https://www.finapi.io/en/prices/)
- [wealthAPI für Finanzplattformen](https://wealthapi.eu/en/financial-platforms-2/)

Alle abgerufen am 11. 12. 2026.
