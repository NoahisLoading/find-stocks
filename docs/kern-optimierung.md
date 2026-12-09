# ETF-Kern optimieren (Runde 18, 9. 12. 2026)

Frage: Was bringt beim ETF-Kern sicheres Geld, statt auf eine bessere Kaufregel zu hoffen? Durchgerechnet wurden
Kosten, Sparplan-Rhythmus, Freibetrag, Vorabpauschale und Rebalancing. Keine Kaufempfehlung, nur Rechnungen.

Daten: Welt-ETF in Euro aus den gespeicherten Yahoo-Kursen (`etf-kurse-20261205.csv.gz`): S&P 500 in Euro bis
03/2008, MSCI ACWI in Euro bis 09/2009, danach iShares Core MSCI World (EUNL.DE). 2004 bis 11/2026, 8,7 % p. a.
Steuer: 26,375 %, Teilfreistellung 30 %, Freibetrag 1.000 €, Vorabpauschale mit Basiszins. Gebühr Trade Republic
1 € je Order, Spread 0,05 % je Seite. Aufruf: `python -m find_stocks.runde18 --csv etf-kurse-20261205.csv.gz`.

## Ergebnis in einem Satz je Punkt

| Stellschraube | Effekt | Was tun |
|---|---|---|
| Sparplan statt Einzelkauf | 1 € je Order sind bei 50 € Rate 2 %; über 30 Jahre rund 1.100 € weniger | ETF nur per Sparplan kaufen (bei TR 0 €) |
| Laufende Kosten (TER) | 0,20 % gegen 0,12 %: bei 50 €/Monat in 20 Jahren rund 230 €, in 30 Jahren rund 840 € | Kein Muss. Wenn, nur den Sparplan umstellen, Bestand nicht verkaufen. Tracking-Differenz vergleichen |
| Rhythmus | Monatlich am Monatsanfang ist am besten. Am 16.: −0,5 %, vierteljährlich −1 %, einmal im Jahr −2 bis −5 % (10 Jahre) | Monatlich kurz nach Geldeingang (Noahs Plan am 2. passt) |
| Freibetrag nutzen | Jährlich im Dezember ETF-Gewinne bis zum Freibetrag verkaufen und sofort zurückkaufen: +1 bis +5 % Endvermögen, historisch 50 €/Monat über 22 Jahre +2.300 € | Jeden Dezember, sobald der Buchgewinn es hergibt; die App rechnet es vor |
| Vorabpauschale | Für 2026 (Basiszins 3,20 %) klein, vom Freibetrag 2027 gedeckt, wenn der Freistellungsauftrag steht | Freistellungsauftrag bei TR prüfen, Anfang Januar etwas Geld auf dem Konto lassen |
| Screener-Grenze (Rebalancing) | Mit laufender Sparrate in den Kern wird die Grenze fast nie gerissen. Ohne Sparrate hält „Dezember, nur im Freibetrag“ die Grenze bei 12–13 % ohne Steuer unterwegs | Neues Geld nur in den Kern; im Dezember steuerfrei umschichten; Notbremse ab 5 Punkten über der Grenze |
| Kern aus zwei ETFs | Rebalancing ändert die Rendite mal nach oben, mal nach unten (Schwellenländer +0,5 bis +1 %, Nasdaq −9 %); es begrenzt das Risiko | Sparrate in den untergewichteten ETF lenken, Verkäufe nur über ±5 Punkte |

## A) Sparplan-Rhythmus

Gleiches Geld (50 € im Monat, Gehalt am 1.), unterschiedliche Ausführung. Endwert gegenüber „monatlich am 2.“,
Median über alle Startmonate 2004 bis 2016 (10 Jahre) bzw. 2004 bis 2006 (20 Jahre), Geld wartet ohne Zins:

| Rhythmus | 10 Jahre | 20 Jahre |
|---|---|---|
| monatlich am 16. | −0,53 % | −0,22 % |
| zweimal im Monat (2./16.) | −0,26 % | −0,11 % |
| wöchentlich | −0,50 % | −0,12 % |
| vierteljährlich | −1,07 % | −0,34 % |
| einmal im Jahr (Dezember) | −5,33 % | −2,01 % |

Mit 2 % Zins auf das wartende Geld schrumpfen die Abstände kaum. Grund: Geld, das früher im Markt ist, wächst
länger. Häufiger als monatlich bringt nichts.

## B) Freibetrag jährlich nutzen

Jedes Jahr im Dezember so viele ETF-Anteile verkaufen, dass der Gewinn den übrigen Freibetrag füllt (wegen der
Teilfreistellung bis 1.428 € Gewinn), und sofort zurückkaufen. Der höhere Einstand senkt die Steuer beim späteren
Verkauf dauerhaft, der Freibetrag des Jahres wäre sonst verfallen. Kosten: 2 Orders und Spread.

Historisch 2004–2025, am Ende alles auf einmal verkauft:

| Rate | ohne | mit | Vorteil | Kosten |
|---|---|---|---|---|
| 50 €/Monat | 42.276 € | 44.589 € | +2.313 € (+5,5 %) | 131 € |
| 100 €/Monat | 84.289 € | 86.584 € | +2.296 € (+2,7 %) | 99 € |
| 200 €/Monat | 168.001 € | 169.713 € | +1.711 € (+1,0 %) | 101 € |
| 500 €/Monat | 417.424 € | 418.811 € | +1.387 € (+0,3 %) | 105 € |

Monte Carlo (7 % Rendite, 16 % Schwankung, 400 Verläufe): Median +1,8 bis +4,7 % bei 50 €/Monat, in 9 von 10
Verläufen über 30 Jahre im Plus. Mit 300 € anderen Kapitalerträgen im Jahr (Zinsen) etwas weniger. Je größer
das Depot, desto mehr frisst die Vorabpauschale selbst den Freibetrag und desto kleiner der Effekt. Wer im
Ruhestand über viele Jahre verteilt verkauft, nutzt den Freibetrag auch dann, der Vorteil ist dann kleiner.

## C) Rebalancing

**C1 Screener-Grenze 10 %** (Screener-Ersatz: Nasdaq-100 bzw. Schwellenländer in Euro, ohne Teilfreistellung):

- Mit 200 € oder 50 € Sparrate (Start 1.000 €) in den Kern: Die Grenze wird nie oder kaum gerissen, Umschichten
  ist überflüssig.
- Ohne Sparrate (Start 10.000 €): Nie umschichten lässt den Screener auf 31 % (Nasdaq) bzw. 22 % steigen.
  „Jährlich auf 10 %“ und „Dezember, nur im Freibetrag“ halten ihn bei höchstens 13 %, letzteres ohne Steuer
  unterwegs. Ob Umschichten Rendite kostet, hängt davon ab, wer besser läuft (Nasdaq: −7 %, Schwellenländer:
  +4 %). Es ist Risikokontrolle, kein Renditehebel.

**C2 Kern aus zwei ETFs 80/20** (Vorbereitung für Faktor-ETFs): Ohne Rebalancing driftet die Beimischung auf 33 bis
45 %. Sparrate lenken hält sie bei 25 bis 33 % ohne einen Verkauf und ohne Steuer unterwegs; ein Band von ±5
Punkten mit Verkauf begrenzt auf rund 26 %, kostet aber Steuer unterwegs.

**Regel für die App:** Neues Geld in den Kern, im Dezember den Überschuss nur so weit umschichten, wie der
Freibetrag reicht. Liegt der Screener mehr als 5 Punkte über der Grenze, auch mit Steuer umschichten.

## Was die App jetzt zeigt

Depot › Kern und Screener › **Kern-Check** (`find_stocks/web/kerncheck.py`): Einzelkäufe mit Gebühr, laufende
Kosten gegen den günstigsten Welt-ETF der Liste, Rhythmus und Ausführungstag, Saveback-Mindestrate (TR, 50 €),
fehlender Freistellungsauftrag, geschätzte Vorabpauschale fürs laufende Jahr und ob der Freibetrag sie deckt,
und im Dezember „Freibetrag nutzen“ mit Verkaufsbetrag, gesparter Steuer und Kosten. Basiszins 2026 = 3,20 %
(vorher stand 2,53 % in den Einstellungen), TER-Liste auf Stand Dezember 2026.

Grenzen: Thesaurierende ETFs angenommen. Freistellungsaufträge bei mehreren Banken kennt die App nicht. Der Kurs
zum Jahresende ist der letzte gespeicherte. Schätzung, keine Steuerberatung.
