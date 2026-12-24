# Vorab-Karten der Experimente (Mittel-Horizont, momentum_trend long)

## Vorwärtstest für neue Signalregeln

- Vor dem ersten beobachteten Handelstag die Karte mit eindeutiger Regelversion, Datum, Einstieg, Ausstieg,
  Anlageuniversum, Datenquellen und handelsüblichen Ausführungskosten ins Repo aufnehmen.
- Vergleichsregel und Benchmark, Mindestzahl abgeschlossener Trades, frühesten Auswertungstermin und zulässigen
  Rückgang vorher festlegen. Rendite nach Kosten, Depotentwicklung und Rückgang über dieselbe Zeitspanne messen.
- Historische Nachrechnungen gesondert kennzeichnen. Für den eigentlichen Vorwärtstest zählen nur zeitnah
  gespeicherte Beobachtungen. Die Auswertung weist offene, nicht ausgeführte und abgeschlossene Signale getrennt aus.
- Ändern sich Regel, Datenfilter oder Erfolgskriterien, eine neue Version als getrennten Versuch protokollieren.
  Eine Regel bleibt bis zur dokumentierten Entscheidung im Vorwärtstest. Ein positives Zwischenresultat allein
  schaltet die Regel nicht als Kaufsignal frei.

Festgelegt am 2. Dezember 2026, bevor ein Ergebnis gerechnet wurde. Grundlage: Recherche „Neue Techniken finden“.
Änderungen an Varianten oder Kriterien nach dem ersten Lauf zählen als neue Versuche und werden hier mit Datum ergänzt.

Gemeinsame Regeln:
- Vergleich gepaart gegen die heutige Regel (`basis`): gleiche Aktien, gleiche Tage, nur eine Änderung.
- Position 200 €, Trade Republic Bestpreis (1 € je Order), Spread nach `fees.spread_pct`.
- Entwicklungszeitraum bis zum Lock-box-Datum, die Lock-box wird genau einmal ausgewertet.
- **Erfolgskriterium:** Ø Netto je Trade über der Basis (gepaarte Differenz je Einstiegsmonat > 0, t > 2) im
  Entwicklungszeitraum **und** Differenz in der Lock-box ebenfalls > 0. Zusätzlich darf die grobe Jahresrendite
  mit 4 Plätzen nicht schlechter sein als die Basis. Erst dann wird die Variante Standard.
- Versuchszähler: 8 Varianten plus Basis. Jede weitere Variante wird hier eingetragen.

## A: Kauf über den kostenlosen Sparplan

- **Hypothese:** Die gesparte Kaufgebühr (1 € auf 200 € = 0,5 %) ist größer als der Nachteil, nur am 2. und 16.
  eines Monats einsteigen zu können und keine Limit-Regel zu haben.
- **Gegenpartei:** keine, das ist eine reine Kostenersparnis. Trade Republic finanziert Sparpläne über den Spread
  und die Bündelung der Ausführung.
- **Varianten:** `A1_sparplan` (Termine, Kauf 0 €), `A0_nur_termine` (Termine, Kauf 1 €, misst nur den Zeitversatz),
  `A2_sparplan_lag3` (Signal 3 Handelstage vor dem Termin, falls der Plan Vorlauf braucht).
- **Grenzen:** Ausführungskurs = Eröffnung des Termintags (real: irgendwann am Tag). Ein Einzelaktien-Sparplan muss
  nach der ersten Ausführung pausiert oder gelöscht werden, sonst kauft er weiter.

## B: Momentum-Qualität (Frog in the Pan)

- **Hypothese:** Anleger reagieren zu langsam auf viele kleine Nachrichten. Momentum aus vielen kleinen, gleichmäßigen
  Schritten hält deshalb länger als Momentum aus wenigen Sprüngen (Da, Gurun & Warachka 2014).
- **Gegenpartei:** Anleger mit begrenzter Aufmerksamkeit, die nur auf große Bewegungen reagieren.
- **Messung:** ID = sign(Rendite Monate 12 bis 2) · (Anteil negativer Tage − Anteil positiver Tage), sektorneutraler
  z-Wert von −ID.
- **Varianten:** `B1_fip_gewicht` (Gewicht 0,15 im Composite), `B2_fip_filter` (Einstieg nur bei z > 0).

## E: Seltener verkaufen

- **Hypothese:** Bei 1 € je Order und Spread kostet jeder unnötige Verkauf mehr, als ein etwas schwächerer Rang an
  Rendite verliert. Ein breiteres Halteband senkt den Umschlag (Novy-Marx & Velikov 2016).
- **Gegenpartei:** keine, Kostenseite.
- **Varianten:** `E1_band70`, `E2_band60` (Ausstieg erst unter 70 % bzw. 60 % Composite-Rang), `E3_min63`
  (Halteband erst nach 63 Handelstagen prüfen).
- **Nicht testbar im Trade-für-Trade-Backtest:** „Tausch nur, wenn der Ersatz die Kosten klar schlägt“ braucht eine
  Depot-Simulation und folgt später, wenn E überhaupt wirkt.

## C: Short-term Momentum nach Umschlag (nachgetragen 2. 12. 2026, nach Lauf 1)

- **Hypothese:** Bei viel gehandelten Aktien ist der Gewinn des Vormonats Information und setzt sich bis zu 12 Monate
  fort, bei wenig gehandelten ist er Liquiditätsdruck und dreht (Medhat & Schmeling 2022, 22 Industrieländer,
  übersteht Kosten).
- **Gegenpartei:** Liquiditätsgeber bei illiquiden Titeln (Umkehr), Unterreaktion auf öffentliche Information bei
  liquiden Titeln (Fortsetzung).
- **Messung:** Vormonatsrendite × (2 · Umschlag-Rang − 1), Umschlag = Ø Volumen 21 Tage / Aktienzahl
  (heutige Marktkapitalisierung / heutiger Kurs).
- **Varianten:** `C1_stmom_gewicht` (Gewicht 0,15), `C2_stmom_filter` (kein Einstieg bei z < 0).

## S: Saisonalität im selben Kalendermonat (nachgetragen 2. 12. 2026)

- **Hypothese:** Aktien, die in einem Kalendermonat früher überdurchschnittlich liefen, tun das wieder (Heston &
  Sadka 2008). In Deutschland stammt ein großer Teil der Momentum-Rendite daraus (Hofmann & Keiber 2021).
  Gegenargument: Bei JKP repliziert das Thema Saisonalität schlecht.
- **Messung:** Ø Rendite desselben Monats in bis zu 10 Vorjahren (mindestens 3).
- **Variante:** `S1_saison_gewicht` (Gewicht 0,15).

Versuchszähler damit: 11 Varianten plus Basis.

## Aufruf

```
find-stocks experiment --lockbox 2019-01-01 --csv experiment.csv     # Entwicklungszeitraum
find-stocks experiment --lockbox 2019-01-01 --lockbox-zeigen         # einmalig: Lock-box
```

## Protokoll

**Lauf 1, 2. 12. 2026, Demo-Datenbank (585 Aktien, Kurse ab Dezember 2020, Signale ab Ende 2021).** Trennung
Entwicklung bis Ende 2024, Prüfung 2025–2026. Gepaarte Differenz je Trade gegen die Basis (t in Klammern):

| Variante | Entwicklung | Prüfung 2025–26 | Ø Haltetage |
|---|---|---|---|
| basis (Ø netto je Trade) | +1,24 % | +4,30 % | 67 |
| A1_sparplan | +0,83 (1,2) | −2,55 (−1,7) | 69 |
| A0_nur_termine | +0,33 (0,5) | −3,05 (−2,0) | 69 |
| A2_sparplan_lag3 | +1,52 (1,9) | −1,66 (−1,2) | 66 |
| B1_fip_gewicht | +0,76 (0,9) | +0,69 (0,3) | 71 |
| B2_fip_filter | +0,06 (0,1) | +0,87 (0,6) | 69 |
| E1_band70 | +0,58 (1,3) | +1,43 (1,3) | 83 |
| E2_band60 | +1,46 (2,1) | +1,78 (1,5) | 96 |
| E3_min63 | +0,33 (0,8) | +1,16 (1,8) | 77 |

Damit sind die Jahre 2021–2026 gesehen. Für den 20-Jahre-Lauf gilt deshalb **2006–2020 als unberührte Prüfung**
(`--lockbox 2021-01-01` und nur den Teil `dev` als Prüfung lesen).

**Lauf 2, 2. 12. 2026, echte Datenbank auf Noahs Mac (657 Aktien, Kurse ab Dezember 2006).** Prüfung = 2006–2020
(vorher nicht angesehen), 2021–2026 schon aus Lauf 1 bekannt. Gepaarte Differenz je Trade gegen die Basis (t):

| Variante | 2006–2020 (Prüfung) | 2021–2026 | Ø Haltetage | Jahresrendite grob, 4 Plätze (06–20 / 21–26) | Urteil |
|---|---|---|---|---|---|
| basis (Ø netto) | +2,28 % | +3,12 % | 67 | 1,3 % / 6,8 % | |
| A1_sparplan | +0,88 (1,6) | −0,43 (−0,6) | 71 | 9,8 / 14,3 | offen |
| A0_nur_termine | +0,38 (0,7) | −0,93 (−1,3) | 71 | 8,3 / 12,8 | |
| A2_sparplan_lag3 | +0,23 (0,5) | −0,25 (−0,3) | 68 | 8,2 / 14,9 | |
| B1_fip_gewicht | +0,51 (1,5) | +0,05 (0,1) | 70 | 11,1 / 5,7 | nicht belegt |
| B2_fip_filter | +0,20 (0,8) | −0,28 (−0,5) | 68 | 4,7 / 9,2 | nein |
| E1_band70 | +1,12 (4,6) | +0,60 (1,7) | 86 | 7,2 / 13,9 | bestanden |
| **E2_band60** | **+1,81 (4,8)** | **+1,07 (2,4)** | 101 | **16,4 / 19,4** | **bestanden, neuer Standard** |
| E3_min63 | +0,64 (2,9) | +0,90 (2,6) | 80 | 7,1 / 8,9 | bestanden |
| C1_stmom_gewicht | −0,86 (−3,0) | −1,02 (−1,7) | 53 | 2,4 / 35,3 | nein, schadet |
| C2_stmom_filter | +0,24 (0,8) | −0,46 (−1,3) | 68 | 4,5 / 16,6 | nein |
| S1_saison_gewicht | −0,82 (−3,2) | −1,41 (−2,4) | 52 | 6,0 / 16,1 | nein, schadet |

Folge: `rank_exit` im Mittel-Horizont für Long von 0,80 auf 0,60 (E2 ist damit die neue Basis). Shorts bleiben über `rank_exit_short` bei 0,80, weil E2 nur für Long getestet wurde. Offen: Alpha gegen den Index
(längeres Halten nimmt mehr Marktrendite mit), Kombination E2 + E3 als neuer, eigener Versuch, Tausch-Schwelle in
einer Depot-Simulation. Die groben Jahresrenditen mit 4 Plätzen schwanken stark (2008: −62 % statt −81 %) und
enthalten den Survivorship-Bias der heutigen Indexlisten.

# Runde 2: eigene Ideen (festgelegt 4. 12. 2026, vor dem ersten Lauf)

Neue Basis: aktuelle Regel mit Halteband 60 %. Rahmen wie im echten Depot: etwa 1.600 €, 3 Plätze, Position 530 €
(Roundtrip-Gebühr 0,38 %). Neu gemessen wird das **Alpha** je Trade (Netto minus Indexrendite im selben Zeitraum)
und das schlechteste Jahr mit 3 Plätzen. Eigener Versuchszähler: 7 Varianten plus Basis.

Beide Zeiträume sind für die Basis schon bekannt, für die neuen Varianten nicht. **Erfolgskriterium:** gepaarte
Differenz > 0 mit t > 2 in 2006–2020 **und** > 0 in 2021–2026, Alpha nicht schlechter als die Basis. Für N1/N2
(Risikofilter) gilt stattdessen: schlechtestes Jahr deutlich besser, Jahresrendite höchstens 1 Prozentpunkt schlechter.

| Variante | Idee und Begründung | Wer verliert auf der anderen Seite? |
|---|---|---|
| N1_marktampel | Keine neuen Käufe, wenn der Index unter seiner 200-Tage-Linie liegt. Momentum-Gewinner fallen in Bärenmärkten am tiefsten (2008: −62 % mit 4 Plätzen). | Risikofilter, kein Alpha: Ziel ist ein kleinerer Absturz |
| N2_ruhiger_markt | Keine neuen Käufe, wenn die Index-Volatilität (20 Tage) über ihrem 80. Perzentil des Jahres liegt. Momentum-Crashes kommen in hektischen Phasen (Barroso & Santa-Clara). | Risikofilter |
| N3_risiko_momentum | Eigene Formel: 12-1-Rendite geteilt durch die Jahresvolatilität, Gewicht 0,15. Bevorzugt Gewinner, die mit wenig Schwankung gestiegen sind. | Anleger, die Lotterie-Aktien mit großen Sprüngen überzahlen |
| N4_news_spruenge | Eigene Formel: Kurslücken ≥ 1 ATR bei ≥ 2-fachem Volumen in 63 Tagen zählen (oben +1, unten −1), Gewicht 0,15. Bewegungen mit Nachricht laufen weiter, ohne Nachricht drehen sie (Chan 2003). Lücke plus Volumen dient als Ersatz für die Nachricht. | Anleger, die auf Nachrichten zu langsam reagieren |
| N5_kauf_am_ruecksetzer | Gleiches Signal, aber Kauf nur an Tagen, an denen das Tagestief höchstens 0,25 ATR über der MA20 liegt. Kaufen auf Rücksetzern statt Hinterherlaufen. | Kurzfristige Verkäufer, die bei kleinen Rücksetzern aussteigen |
| N6_auswahl_52w | Bei knappen Plätzen zuerst die Aktie nächst am 52-Wochen-Hoch (George & Hwang). Betrifft nur die Auswahl, nicht die Trades. | Anker am 52-Wochen-Hoch |
| N7_auswahl_comp | Bei knappen Plätzen allein nach Composite-Rang statt nach dem Mischscore 0,6 · Composite + 0,4 · Momentum. | - |

N6 und N7 ändern nur, welche Trades mit 3 Plätzen genommen werden. Für sie zählen die Jahresrendite und das Alpha
mit 3 Plätzen, nicht der Ø je Trade.

```
find-stocks experiment --runde 2 --positionsgroesse 530 --plaetze 3 --lockbox 2021-01-01 --lockbox-zeigen
```

**Lauf Runde 2, 4. 12. 2026, echte Datenbank (691 Aktien ab Dezember 2006), 3 Plätze à 530 €.**

| Variante | Differenz je Trade 06–20 (t) | 21–26 (t) | Alpha je Trade 06–20 / 21–26 | Jahresrendite 3 Plätze 06–20 / 21–26 | schlechtestes Jahr 06–20 / 21–26 | Urteil |
|---|---|---|---|---|---|---|
| basis | (Ø +4,72 %) | (Ø +5,30 %) | 0,53 / 0,81 | 15,8 / 27,7 | −51,1 / +13,7 | |
| N1_marktampel | −0,91 (−2,2) | −0,40 (−1,0) | 1,05 / 0,80 | 13,7 / 20,2 | **−28,0** (2008: −15,9) / −12,3 | nicht bestanden: Rendite deutlich schlechter |
| N2_ruhiger_markt | −0,73 (−2,5) | −0,12 (−0,3) | 0,48 / 0,83 | 13,4 / 20,5 | −58,8 / −19,3 | nein |
| N3_risiko_momentum | +0,83 (2,2) | +1,11 (1,2) | 0,82 / 1,15 | 10,1 / 12,2 | −69,0 / −18,2 | Kandidat: je Trade besser, mit 3 Plätzen schlechter |
| N4_news_spruenge | +0,79 (1,7) | −0,25 (−0,4) | 0,76 / 0,71 | 10,4 / 3,4 | −73,9 / −11,5 | nein |
| N5_kauf_am_ruecksetzer | +0,38 (0,7) | +0,51 (0,5) | 0,56 / 0,46 | 13,5 / 15,5 | −43,0 / −14,2 | nein |
| N6_auswahl_52w | – | – | – | 17,8 / 18,1 | −68,8 / −19,7 | nein, uneinheitlich |
| N7_auswahl_comp | – | – | – | 13,2 / 22,8 | −55,4 / +5,2 | nein |

Keine Variante erfüllt das vorab festgelegte Kriterium. Auffällig: Mit nur 3 Plätzen entscheiden wenige Trades über
ein Jahr (Basis 2016: +98 %). Kleine Änderungen an der Auswahl verschieben die Jahresrendite um ±10 Punkte, ohne dass
sich die Qualität der Signale ändert. Für Entscheidungen zählt deshalb die gepaarte Differenz je Trade, die
Depot-Zahlen zeigen eher die Streuung, die man mit 3 Positionen tragen muss.
# Realistischer Backtest: Depot nach Steuern gegen Welt-ETF, Marktampel, Überlebens-Verzerrung (4. 12. 2026)

Frage: Lohnt sich der Screener mit echtem Geld (Trade Republic, etwa 1.600 €, 3 Plätze) gegenüber einem
ETF-Sparplan? Neu ist `depotsim.py`: Die Backtest-Trades laufen durch ein kleines Depot, so wie es bei TR wäre.
Ganze Stücke, 1 € je Order, Spread je Aktie, US-Aktien zum Euro-Dollar-Kurs, Abgeltungsteuer mit Soli,
Freibetrag 1.000 € je Jahr, Aktien-Verlusttopf. Maßstab ist dasselbe Startkapital am ersten Tag im Welt-ETF
(Vorabpauschale, Steuer beim Verkauf am Ende; vor 09/2009 S&P 500 in Euro, danach MSCI World, ab Laden
Vanguard FTSE All-World). Weil mit 3 Plätzen wenige Trades über ein Jahr entscheiden und der Score im Backtest
nichts voraussagt, wird die Auswahl unter den Signalen eines Tages 200-mal zufällig gezogen.

Daten: echte Datenbank vom Mac (688 Aktien aus S&P 500, Nasdaq-100, DAX-Familie, Euro Stoxx 50, ab 12/2006),
Setups wie im Live-Scan (nur Long, bester Horizont laut Backtest: momentum_trend, pullback, breakout im Mittel-Horizont).

| Lauf, 12/2007 bis 12/2026, 1.600 € Start | Screener nach Steuern pro Jahr: Median (10 % bis 90 % der Läufe) | ETF nach Steuern | Screener besser als ETF | größter Rückgang (Median) |
|---|---|---|---|---|
| Standard (heutige Indexlisten) | +9,4 % (+5,0 bis +13,2) | +8,7 % | 63 % der Läufe | −51 % (ETF −40 %) |
| mit Marktampel | +11,3 % (+8,0 bis +15,3) | +8,7 % | 84 % der Läufe | −34 % (ETF −40 %) |
| nur S&P 500, heutige Mitglieder | +8,8 % (+4,9 bis +12,8) | +8,8 % | 50 % der Läufe | −49 % |
| nur S&P 500, zeitpunktgenau | +6,9 % (+3,8 bis +10,8) | +8,8 % | 27 % der Läufe | −52 % |

Was Kosten und Steuern ausmachen (Standard, ein Lauf mit Auswahl nach Score): ohne Steuern, Gebühren und Spread und
mit Bruchstücken +9,0 % im Jahr, mit Gebühren, Spread und ganzen Stücken +6,5 %, nach Steuern +6,2 %. Bei 1.600 €
fressen vor allem die festen 1 € je Order und die ganzen Stücke Rendite; die Steuer bleibt dank Freibetrag klein,
solange das Depot klein ist. Der ETF zahlt bis zum Verkauf fast keine Steuer und nur auf 70 % des Gewinns.

**Marktampel** (keine neuen Käufe, solange der Index unter seiner 200-Tage-Linie liegt; gleiche Regel wie N1):
Im Depot deutlich besser, vor allem weil 2008 fast ganz ausgelassen wird (−32 % statt −59 % im Einzel-Lauf). Je
Trade bringt sie wenig (+0,2 Prozentpunkte), und in Runde 2 hat N1 das vorab festgelegte Kriterium verfehlt. Der
Vorteil hängt also an wenigen Bärenmärkten (2008, 2022). Deshalb bleibt sie ein Schalter, standardmäßig aus.

**Überlebens-Verzerrung**: Wikipedia führt für den S&P 500 das Aufnahmedatum der heutigen Mitglieder und eine Liste
der Änderungen. Kauft der Backtest nur an Tagen, an denen die Aktie wirklich im Index war, sinkt momentum_trend je
Trade von +4,99 % auf +3,93 % netto und das Alpha gegen den S&P 500 von +0,75 auf −0,49 Prozentpunkte. Im Depot
sind es rund 2 Prozentpunkte weniger im Jahr, und der Screener schlägt den ETF nur noch in 27 % der Läufe.
Ausgeschiedene Firmen ließen sich kaum ergänzen: Von 345 seit 2007 ausgeschiedenen Firmen hat Yahoo für 244 keine
Kurse mehr (Übernahmen, Pleiten), 90 weitere Ticker sind neu vergeben oder in der Datenbank zu kurz, brauchbar
waren 11. Eine Stichprobe direkt bei Yahoo zeigt: Nach `find-stocks daten ausgeschiedene` kommen vor allem
abgestiegene Firmen dazu (z. B. AAL, VFC, KSS, Macy's), Pleiten und Übernahmen bleiben unsichtbar. Die echte
Verzerrung ist also größer als die gemessenen 2 Prozentpunkte. Vor 2011 ist die Änderungsliste lückenhaft, für
die deutschen Indizes gibt es keine.

**Ehrliches Fazit**: Nach Steuern, echten Kosten und mit zeitpunktgenauer Indexliste ist der Screener im Backtest
nicht besser als ein Welt-ETF, eher etwas schlechter und mit tieferen Rückgängen. Mit Marktampel sieht es besser
aus, das hängt aber an wenigen Krisenjahren. Die Entscheidung sollte der Vorwärtstest gegen den ETF liefern
(`find-stocks vergleich`, App: Heatmap › Screener gegen ETF), nach 12 bis 18 Monaten.

# Runde 3: Eigene Regeln je Sektor oder je Aktie? (festgelegt 4. 12. 2026, vor dem ersten Lauf)

**Frage:** Bringt es etwas, für einzelne Sektoren oder Aktien eigene Regeln zu verwenden?

**Warum nicht einfach die beste Regel je Aktie suchen:** Bei rund 700 Aktien und 6 Regeln findet sich für fast jede
Aktie eine, die im Rückblick glänzt. Das ist reines Overfitting. Eine einzelne Aktie hat in 20 Jahren nur etwa 5 bis
15 Mittel-Trades. Deshalb wird das *Verfahren* getestet, nicht die Einzelregel: Jedes Jahr ab 2012 wird je Gruppe
nur mit den Daten davor gewählt (Walk-forward mit wachsendem Fenster), und gezählt wird nur das jeweilige Folgejahr.

**Regel-Menü** (alle schon einzeln getestet, keine neuen Parameter): `basis` (Halteband 60 %), `band70`, `band50`,
`einstieg95` (Einstieg erst ab Rang 95 %), `risiko_momentum` (N3), `marktampel` (N1).

**Verfahren:**

| Verfahren | Gruppe | Wahl | Mindest-Trades im Training |
|---|---|---|---|
| global | alle Aktien | beste Regel des Menüs, jedes Jahr neu (Kontrolle) | 100 |
| sektor_regel | Markt + Sektor | beste Regel | 30 je Regel |
| sektor_sperre | Markt + Sektor | Standardregel oder Sektor sperren, wenn bisher netto < 0 | 30 |
| aktie_regel | Aktie | beste Regel | 8 je Regel |
| aktie_sperre | Aktie | Standardregel oder Aktie sperren, wenn bisher netto < 0 | 5 |

**Daten:** zeitpunktgenaue S&P-500-Liste mit ausgeschiedenen Firmen (PR 14), sonst heutige Listen. 3 Plätze à
530 €, TR Bestpreis, Spread. Zusätzlich die Depot-Simulation nach Kosten und **Steuern** (depotsim, 100 Läufe mit
zufälliger Auswahl unter gleichwertigen Signalen) gegen den Welt-ETF, ab 2012.

**Erfolgskriterium:** gepaarte Differenz je Trade gegen `basis` > 0 mit t > 2 über 2012–2026 **und** Median der
Depot-Läufe nach Steuern mindestens so gut wie `basis`. Versuchszähler: 5 Verfahren.

```
python -m find_stocks.spezial --testjahre-ab 2012
```

**Lauf Runde 3, 4. 12. 2026, echte Datenbank (1.832 Aktien ab Dezember 2006), Testjahre 2012–2026.** Achtung: Die
zeitpunktgenaue S&P-500-Liste war noch nicht geladen, gerechnet wurde mit heutigen Indexmitgliedern
(Survivorship-Bias).

| Verfahren | Ø netto je Trade | Differenz je Trade (t) | Alpha je Trade | Depot nach Steuern, Median 100 Läufe (p10–p90) | schlägt ETF in % der Läufe | Wahl im Folgejahr gleich |
|---|---|---|---|---|---|---|
| basis | 5,41 % | – | 0,69 | 11,4 % (7,3–13,8) | 41 | – |
| global | 5,50 % | +0,19 (0,8) | 0,72 | 11,3 % (7,9–15,5) | 43 | 93 % |
| sektor_regel | 5,19 % | +0,21 (0,6) | 0,56 | 10,2 % (6,1–13,9) | 31 | 79 % |
| sektor_sperre | 5,27 % | +0,03 (0,3) | 0,57 | 10,4 % (6,8–14,3) | 29 | 95 % |
| aktie_regel | 5,36 % | +0,07 (0,7) | 0,70 | 12,0 % (8,7–15,8) | 56 | 88 % |
| aktie_sperre | 5,42 % | +0,16 (1,0) | 0,80 | 14,6 % (11,0–18,7) | 85 | 92 % |

Welt-ETF nach Steuern im selben Zeitraum: 11,7 % pro Jahr.

**Urteil:** Kein Verfahren besteht, alle Differenzen je Trade liegen im Rahmen des Zufalls (t ≤ 1,0). Je Sektor
gewählte Regeln sind sogar leicht schlechter. Der Grund steht in der Sektortabelle: Wie gut ein Sektor vor 2012 lief,
sagt kaum etwas über die Zeit danach (DE Finanzen −7,8 % → +6,4 %, US Zyklischer Konsum +12,5 % → +4,5 %).
`aktie_sperre` (Aktien sperren, die mit der Regel bisher netto verloren haben) sieht im Depot gut aus
(Median 14,6 % statt 11,4 %), ist je Trade aber nicht signifikant. Kandidat für **genau einen** Nachtest mit der
zeitpunktgenauen Liste (`find-stocks daten ausgeschiedene`), nicht übernehmen.

Nebenbefund: Die Standardregel liegt nach Steuern im Median der Läufe (11,4 %) etwa beim Welt-ETF (11,7 %) und
schlägt ihn nur in 41 % der Läufe.

**Nachtest Runde 3 mit zeitpunktgenauer Liste, 4. 12. 2026.** Nach `find-stocks daten ausgeschiedene`: 584 US-Werte
mit Mitgliedszeiten im S&P 500, davon 84 ausgeschiedene Firmen mit brauchbaren Kursen (195 ohne Kurse bei Yahoo,
die Verzerrung ist also kleiner, aber nicht weg). US-Werte ohne S&P-500-Historie fallen heraus, zusammen 925 Aktien.
Vorab galt: Nur `aktie_sperre` zählt (ein Versuch).

| Verfahren | Ø netto je Trade | Differenz (t) | Alpha je Trade | Depot nach Steuern, Median (p10–p90) | schlägt ETF |
|---|---|---|---|---|---|
| basis | 4,66 % | – | **−0,36** | 10,8 % (7,0–14,9) | 39 % |
| aktie_sperre | 4,85 % | +0,27 (1,8) | −0,20 | 9,5 % (6,0–13,7) | 28 % |
| sektor_sperre | 4,72 % | +0,25 (1,8) | −0,33 | 10,9 % (7,2–14,4) | 43 % |
| (übrige) | | ≤ +0,15 | | ≤ 10,9 % | ≤ 39 % |

Welt-ETF nach Steuern: 11,7 % pro Jahr.

**Urteil:** `aktie_sperre` besteht nicht (t 1,8, im Depot schlechter als die Basis). Wichtiger: Ohne den größten Teil
des Survivorship-Bias fällt das Alpha der Standardregel je Trade von +0,69 % auf −0,36 %. Die Trades verdienen im Schnitt
nicht mehr als der Index im selben Zeitraum, und das Depot liegt nach Steuern im Median unter dem Welt-ETF.

# Runde 4: Nur bei Marktstärke kaufen, Momentum plus Qualität (festgelegt 5. 12. 2026, vor dem ersten Lauf)

**Frage:** Gibt es eine Regel, die den Welt-ETF nach Kosten und Steuern im Depot schlägt? Bisher nicht: Mit
zeitpunktgenauer Liste liegt die Standardregel bei 10,8 % pro Jahr, der ETF bei 11,7 % (Runde 3, ab 2012).

**Varianten** (Kaufsperre heißt: keine neuen Käufe, laufende Positionen laufen nach ihren Regeln weiter):

| Variante | Regel | Begründung |
|---|---|---|
| R1_ampel200 | Kauf nur, wenn der Index über seiner 200-Tage-Linie liegt (wie N1) | Momentum-Gewinner fallen in Bärenmärkten am tiefsten. Hier zum ersten Mal als Depot-Test über alle Jahre. |
| R2_breite | Kauf nur, wenn mehr als die Hälfte der Aktien des Marktes über ihrer 200-Tage-Linie liegt | Marktbreite statt Index: reagiert, wenn wenige große Werte den Index tragen |
| R3_abs_momentum | Kauf nur, wenn der Index in den letzten 12 Monaten gestiegen ist | Absolutes Momentum (Antonacci 2014), langsamer als die 200-Tage-Linie, weniger Fehlsignale |
| Q1_risiko_momentum | Momentum je Volatilität mit Gewicht 0,15 (wie N3) | In Runde 2 je Trade besser (t 2,2 / 1,2), im Depot aber nicht |
| Q2_ruhige_aktien | Kauf nur bei Aktien, die weniger schwanken als ihr Sektor (z-Wert niedrige Volatilität > 0) | Qualität aus dem Kurs: Qualitätsfirmen schwanken weniger (Asness, Frazzini & Pedersen 2019) |
| K1_ampel_plus_qualitaet | R1 und Q1 zusammen | Kombination der beiden stärksten Kandidaten aus Runde 2 |

**Was nicht getestet wird:** Qualität aus Bilanzdaten (Gewinnwachstum, Bruttomarge, Verschuldung). Die Datenbank
kennt nur den heutigen Stand, ein Backtest damit würde die Zukunft kennen. Ehrlich testbar wäre das erst mit
zeitpunktgenauen Bilanzdaten (z. B. SEC EDGAR für US-Aktien ab etwa 2009).

**Rahmen:** 3 Plätze, 1.600 € Start, TR Bestpreis, ganze Stücke, Spread, Abgeltungsteuer mit Freibetrag und
Verlusttopf (depotsim). 200 Läufe mit zufälliger Auswahl unter den Signalen eines Tages. Zeitraum ab 2012
(wie Runde 3), dazu getrennt die Hälften 2012–2018 und 2019–2026.

**Erfolgskriterium** (alle Punkte): Median der 200 Läufe nach Steuern über dem ETF nach Steuern **und** über der
Basis, ETF in mindestens 60 % der Läufe geschlagen, und der Median liegt in **beiden** Hälften über dem ETF.
Versuchszähler: 6 Varianten. Läuft der Test zuerst mit heutigen Indexlisten (Survivorship-Bias zugunsten der
Aktien): Eine Variante, die dort schon scheitert, scheitert erst recht mit zeitpunktgenauer Liste. Besteht eine,
muss sie den Nachtest mit zeitpunktgenauer Liste bestehen, bevor sie Standard wird.

```
python -m find_stocks.runde4 --testjahre-ab 2012
```

**Lauf Runde 4, 5. 12. 2026, Kursdaten vom Mac (Export 4. 12., 1.832 Aktien ab Dezember 2006), heutige
Indexlisten, Test ab 2012, ETF = iShares MSCI World (EUNL) in Euro nach Steuern.** Je Trade gepaart gegen die Basis:

| Variante | Ø netto je Trade | Alpha je Trade | Differenz (t) |
|---|---|---|---|
| basis | 5,43 % | 0,71 | – |
| R1_ampel200 | 4,88 % | 0,71 | −0,50 (−1,5) |
| R2_breite | 4,79 % | 0,70 | −0,41 (−1,2) |
| R3_abs_momentum | 5,27 % | 0,94 | −0,22 (−0,7) |
| Q1_risiko_momentum | 6,04 % | 1,07 | +1,20 (2,6) |
| Q2_ruhige_aktien | 4,86 % | 0,04 | −0,33 (−1,1) |
| K1_ampel_plus_qualitaet | 5,24 % | 0,96 | +0,32 (0,6) |

Depot nach Kosten und Steuern, % pro Jahr, Median der 200 Läufe (in Klammern: ETF im selben Zeitraum, Anteil der
Läufe über dem ETF):

| Variante | 2012–2026 | 2012–2018 | 2019–2026 | größter Rückgang (Median) | Urteil |
|---|---|---|---|---|---|
| basis | 11,8 (ETF 12,0; 48 %) | 11,2 (10,6; 56 %) | 14,4 (14,1; 55 %) | −34 % (ETF −19 %) | |
| R1_ampel200 | 11,3 (38 %) | 11,6 (66 %) | 9,4 (ETF 13,0; 22 %) | −29 % | nein |
| R2_breite | 13,0 (66 %) | 15,5 (86 %) | 10,1 (ETF 13,2; 28 %) | −28 % | nein, nur erste Hälfte |
| R3_abs_momentum | 11,5 (42 %) | 11,8 (65 %) | 11,1 (ETF 13,0; 36 %) | −35 % | nein |
| Q1_risiko_momentum | 13,5 (70 %) | 8,9 (ETF 10,6; 34 %) | 20,6 (95 %) | −33 % | nein, nur zweite Hälfte |
| Q2_ruhige_aktien | 12,1 (51 %) | 10,6 (50 %) | 16,3 (70 %) | −24 % | nein |
| K1_ampel_plus_qualitaet | 11,0 (36 %) | 10,5 (50 %) | 9,4 (24 %) | −32 % | nein |

Kaufsperre aktiv ab 2012: USA 11 bis 15 % der Handelstage, Deutschland 22 bis 25 %.

**Urteil:** Keine Variante besteht, obwohl die heutigen Indexlisten die Aktien noch begünstigen. Ein Nachtest mit
zeitpunktgenauer Liste ist deshalb nicht nötig, er kann das Ergebnis nur verschlechtern. Die beiden Varianten, die
über den ganzen Zeitraum vorn liegen, tun das jeweils nur in einer Hälfte: Die Marktbreite (R2) half 2012–2018 und
schadete 2019–2026 (schnelle Erholungen 2020 und 2023 verpasst), Risiko-Momentum (Q1) war 2012–2018 schlechter als
der ETF und 2019–2026 viel besser. Das ist Zeitraum-Glück, keine verlässliche Regel. Die Marktampel (R1) kostet
seit 2012 Rendite: Nach 2008 gab es kaum lange Bärenmärkte, dafür viele kurze Fehlsignale.

Bemerkenswert bleibt Q1 je Trade: +1,20 Prozentpunkte (t 2,6), nach +0,83 (t 2,2) und +1,11 (t 1,2) in Runde 2.
Die Zeiträume überlappen, das ist keine unabhängige Bestätigung. Im Depot mit 3 Plätzen kommt der Vorteil aber nicht
verlässlich an. Keine Änderung an den Standardregeln, die Marktampel bleibt standardmäßig aus.

Gesamtbild nach vier Runden und 30 Varianten: Die Spanne zwischen den 10 % schlechtesten und den 10 % besten Läufen
liegt bei 7 bis 8 Prozentpunkten pro Jahr, nur weil an einem Tag ein anderes von mehreren gleichwertigen Signalen
gekauft wird. Mit 3 Plätzen entscheidet also vor allem der Zufall, ob der Screener den ETF schlägt. Der ETF hat
dabei sicher den kleineren Rückgang (−19 % statt −28 bis −35 %) und die Steuerstundung.

# Runde 5: Screener auf Sektor- und Länder-ETFs (festgelegt 5. 12. 2026, vor dem ersten Lauf)

**Frage:** Schlägt eine Screener-Regel den Welt-ETF nach Kosten und Steuern, wenn sie statt Einzelaktien ganze
Sektoren oder Länder kauft? Die Idee: Ein ETF streut über viele Firmen, also entscheidet weniger der Zufall einer
einzelnen Aktie, und die Einbrüche sollten kleiner sein. Gegenpartei: Sektor- und Ländermomentum ist gut belegt
(Moskowitz & Grinblatt 1999, Asness, Moskowitz & Pedersen 2013) und wird mit langsamer Umschichtung großer Anleger
erklärt. Dagegen spricht, dass es in den letzten 15 Jahren schwächer war und ein Welt-ETF schon die Gewinner enthält.

**Daten:** Tageskurse (inkl. Ausschüttungen) von Yahoo, geladen am 5. 12. 2026 auf dem Mac, in Euro umgerechnet.
Bei Trade Republic sind nur UCITS-ETFs handelbar. Vor allem die Länder- und US-Sektor-UCITS-ETFs gibt es erst seit
2015 bis 2018, deshalb dienen die älteren US-ETFs mit demselben Index als **Stellvertreter** (Kurs fast gleich,
Unterschied vor allem Quellensteuer und Kostenquote, rund 0,2 bis 0,4 Prozentpunkte pro Jahr zugunsten des
Stellvertreters). Die STOXX-600-Sektor-ETFs von iShares (EXV1.DE …) sind echte UCITS-ETFs, die es bei TR gibt.

| Gruppe | ETFs | in der App kaufbar als |
|---|---|---|
| sektor_us | 9 bis 11 S&P-500-Sektoren (XLB … XLY, XLRE ab 2015, XLC ab 2018) | SPDR S&P US Select Sector UCITS / iShares S&P 500 Sektor UCITS |
| sektor_eu | 19 STOXX-Europe-600-Sektoren (EXV1.DE … EXI5.DE) | dieselben |
| laender | 21 Länder (EWJ, EWG, EWU, … , INDA ab 2012, SPY für die USA) | iShares/Xtrackers MSCI-Länder-UCITS |
| alle | alle drei zusammen | |

**Regeln** (Entscheidung einmal im Monat nach Schluss, Kauf und Verkauf zum Schlusskurs des nächsten Handelstags):

| Regel | Einstieg | Ausstieg |
|---|---|---|
| V1_screener | wie momentum_trend: 12-1-Monats-Momentum im obersten Fünftel der Gruppe, Kurs über MA200, MA50 über MA200 | Rang unter 60 % (Halteband wie die Standardregel) oder Kurs unter MA200 |
| V2_top3_12m | die 3 stärksten nach 12-1-Monats-Momentum, nur wenn das Momentum > 0 ist (absolutes Momentum) | nicht mehr unter den besten 5 oder Momentum ≤ 0 |
| V3_top3_6m | wie V2, aber 6-Monats-Momentum | wie V2 |

Freie Plätze bleiben Bargeld (ohne Zinsen), wie beim Screener. Versuchszähler: 3 Regeln × 4 Gruppen = 12 Varianten.

**Rahmen:** 1.600 € Start, 3 Plätze, je Kauf ein Drittel des aktuellen Depotwerts, TR 1 € je Order, Spread
0,15 % (Sektoren) bzw. 0,25 % (Länder), Bruchstücke erlaubt. Steuer: Abgeltungsteuer mit Soli, Freibetrag 1.000 €,
30 % Teilfreistellung, Verluste in den allgemeinen Topf, Vorabpauschale für Positionen über den Jahreswechsel
(ab 2018). Ausschüttungen werden wie bei einem thesaurierenden Fonds behandelt (leicht günstig für die Regel).
Maßstab: Welt-ETF (VWCE ← EUNL ← SPY, wie in der App) mit Startkapital am ersten Tag, nach Steuern.
Streuung: 20 Läufe, die sich nur im Entscheidungstag unterscheiden (1. bis 20. Handelstag des Monats).

**Zeitraum:** 2008 bis 11/2026 (Signale brauchen 12 Monate Vorlauf), Hälften 2008–2016 und 2017–2026, dazu 2012–2026
zum Vergleich mit Runde 3 und 4.

**Erfolgskriterium** (alle Punkte): Median der 20 Läufe nach Steuern über dem ETF im ganzen Zeitraum **und** in
beiden Hälften, ETF in mindestens 60 % der Läufe geschlagen, größter Rückgang (Median) nicht mehr als 5 Prozentpunkte
tiefer als beim ETF. Weil 12 Varianten getestet werden, zählt eine Variante, die nur knapp besteht, als Kandidat für
den Vorwärtstest, nicht als bewiesen. Besteht keine, kommt die ETF-Rotation nicht als Kaufsignal in die App.

```
python -m find_stocks.etf_rotation --kurse etf-kurse-20261205.csv.gz
```

**Lauf Runde 5, 5. 12. 2026.** 70 ETF-Kursreihen von Yahoo (Mac, 5. 12. 2026). Die STOXX-600-Sektor-ETFs gibt
es bei Yahoo erst ab 2008, ihre Signale beginnen deshalb 2009. Depot nach Kosten und Steuern, % pro Jahr, Median
der 20 Läufe (in Klammern: Anteil der Läufe über dem Welt-ETF):

| Gruppe | Regel | 2008–2026 | 2008–2016 | 2017–2026 | 2012–2026 | größter Rückgang | Orders/Jahr | Urteil |
|---|---|---|---|---|---|---|---|---|
| Welt-ETF | | 8,6 | 7,0 | 10,7 | 11,7 | −35 % | | |
| S&P 500 (SPY in Euro) | | 11,8 | 10,5 | 12,9 | 14,5 | −35 % | | |
| sektor_us | V1_screener | 9,6 (90 %) | 9,4 (100 %) | 9,3 (15 %) | 11,5 (50 %) | −20 % | 8 | nein |
| sektor_us | **V2_top3_12m** | **12,9 (100 %)** | **13,8 (100 %)** | **12,8 (95 %)** | **14,1 (100 %)** | **−20 %** | 8 | **formal bestanden** |
| sektor_us | V3_top3_6m | 8,4 (40 %) | 7,8 (80 %) | 8,3 (10 %) | 10,7 (20 %) | −27 % | 13 | nein |
| sektor_eu | V1 / V2 / V3 | 4,4 / 5,7 / 3,9 | 7,0 / 6,4 / 5,0 | 1,8 / 4,6 / 2,5 | 5,0 / 6,9 / 4,5 | −39 / −27 / −32 % | 9–19 | nein |
| laender | V1 / V2 / V3 | 3,8 / 4,0 / 3,8 | 3,7 / −1,2 / 2,4 | 3,4 / 8,0 / 4,4 | 4,3 / 6,9 / 6,3 | −36 / −33 / −36 % | 9–20 | nein |
| alle | V1 / V2 / V3 | 7,3 / 6,9 / 3,6 | 6,0 / 5,0 / 0,4 | 7,6 / 7,9 / 6,3 | 8,9 / 9,6 / 7,1 | −27 / −30 / −37 % | 10–25 | nein |

**Urteil:** Eine von 12 Varianten besteht das vorab festgelegte Kriterium: die 3 stärksten US-Sektoren nach
12-1-Momentum mit absolutem Momentum (V2). Der Nachtest gegen den S&P 500 zeigt aber, woher der Vorsprung kommt:
Gegen den eigenen Markt ist V2 nur 2008–2016 besser (13,8 % statt 10,5 %, weil die Regel 2008 rechtzeitig in
Bargeld ging), 2017–2026 gleichauf (12,8 % gegen 12,9 %, in 50 % der Läufe vorn) und seit 2012 leicht schlechter
(14,1 % gegen 14,5 %). Der Rest des Abstands zum Welt-ETF ist, dass die USA besser liefen als die Welt. Bei 12
Versuchen ist ein Treffer auch per Zufall zu erwarten. Echter Nutzen bleibt der kleinere Absturz (−20 % statt −35 %),
der aber an 2008 hängt. Länder- und Europa-Sektor-Rotation verlieren deutlich gegen den Welt-ETF: Wer zwischen
Ländern wechselt, war seit 2008 fast immer zu spät dran, und die USA, das stärkste Land, liegen nur als eines
von 21 im Topf.

Folge: V2 auf US-Sektoren kommt als **Kandidat zum Beobachten** in die App (Heatmap › Sektor-Rotation USA, mit den
SPDR-UCITS-Gegenstücken), nicht als Kaufsignal. Die Regel ist ohne Spielraum und lässt sich jederzeit aus den Kursen
nachrechnen, ein Vorwärtstest braucht deshalb keinen eigenen Speicher. Entscheidung frühestens nach einem Bärenmarkt
oder 3 Jahren: Erst dann zeigt sich, ob der kleinere Absturz trägt. Grenzen: US-ETFs als Stellvertreter (Quellensteuer
der UCITS rund 0,2 bis 0,3 Prozentpunkte pro Jahr nicht abgezogen), Ausschüttungen wie thesaurierend behandelt,
Kauf zum Schlusskurs statt Eröffnung.

# Runde 6: Momentum plus Bilanz-Qualität, zeitpunktgenau (festgelegt 5. 12. 2026, vor dem ersten Lauf)

**Frage:** Hilft Qualität aus der Bilanz (Gewinn, Bruttogewinn, Gewinnwachstum, Verschuldung) dem Momentum-Screener,
wenn der Backtest jede Zahl erst ab ihrer Veröffentlichung kennt? Bisher war das nicht testbar (Runde 4). Wichtig
auch für den Live-Scan: Dort zählt Qualität (ROA + Bruttomarge, heutiger Stand von Yahoo) schon mit 25 % im
Composite, obwohl der Backtest sie nie gesehen hat.

**Daten:** SEC EDGAR "companyfacts" (`find_stocks/edgar.py`). Jede Zahl trägt ihr Veröffentlichungsdatum (`filed`),
sie gilt ab dem Kalendertag danach. Gewinn, Umsatz, Bruttogewinn und operativer Cashflow als Summe der letzten
12 Monate (Geschäftsjahr, sonst Vorjahr + laufendes Jahr − Vorjahreszeitraum), Bilanzsumme, Verbindlichkeiten und
Eigenkapital zum letzten Stichtag. Es zählt immer die **erste** Veröffentlichung einer Zahl (spätere Korrekturen
nicht). Werte, deren Stichtag mehr als 15 Monate zurückliegt, gelten als veraltet. Nur US-Aktien.

**Varianten** (Versuchszähler 5):

| Variante | Regel | Begründung |
|---|---|---|
| F1_qualitaet_live | ROA + Bruttomarge, Gewicht 0,25 | genau der Qualitäts-Baustein des Live-Scans |
| F2_bruttogewinn | Bruttogewinn je Bilanzsumme, Gewicht 0,15 | Novy-Marx (2013): die robusteste Profitabilitätskennzahl |
| F3_gewinnwachstum | Veränderung des 12-Monats-Gewinns je Bilanzsumme, Gewicht 0,15 | Gewinn-Momentum: Anleger reagieren zu langsam auf Gewinnänderungen |
| F4_qualitaet_filter | Kauf nur, wenn der breite Qualitätswert > 0 ist | „Momentum nur bei Qualitätsfirmen“, weniger Absturz-Kandidaten |
| F5_qualitaet_breit | breiter Qualitätswert, Gewicht 0,25 | Qualität als Ganzes statt einer Kennzahl (Asness, Frazzini & Pedersen) |

Breiter Qualitätswert = Mittel der Sektor-z-Werte von ROA, Bruttogewinn/Bilanzsumme, Gewinnwachstum, niedriger
Verschuldung (Verbindlichkeiten/Bilanzsumme) und Cashflow-Qualität ((operativer Cashflow − Gewinn)/Bilanzsumme),
mindestens 3 der 5 vorhanden.

**Rahmen:** wie Runde 4 (3 Plätze, 1.600 € Start, Position 530 €, TR Bestpreis, ganze Stücke, Spread, Steuern,
200 Läufe), aber nur US-Aktien, weil EDGAR nur US-Firmen hat. Test ab 2012 (XBRL für alle Firmen ab 2011), Hälften
2012–2018 und 2019–2026.

**Erfolgskriterium** (alle Punkte): wie Runde 4 (Median nach Steuern über ETF und Basis, ETF in ≥ 60 % der Läufe
geschlagen, Median in beiden Hälften über dem ETF) **und** je Trade gepaart besser als die Basis mit t > 2.

**Folge für den Live-Scan (vorab festgelegt):** Der Qualitäts-Baustein im Live-Scan bleibt, solange F1 nicht klar
schadet. Klar schaden heißt: je Trade t < −2 **oder** Depot-Median in beiden Hälften mehr als 1 Prozentpunkt unter
der Basis. Dann wird `composite_weights.quality` auf 0 gesetzt.

```
python -m find_stocks.edgar laden --csv sec_facts.csv.gz     # auf dem Mac, braucht Zugang zu sec.gov
python -m find_stocks.runde6 --testjahre-ab 2012
```

**Lauf Runde 6, 5. 12. 2026.** SEC-Daten: 1.566 US-Ticker, 1.550 mit CIK (15 über den Namen), 1.540 Firmen mit
Kennzahlen, 86.281 Veröffentlichungen ab April 2009. Getestet über die 513 US-Aktien der heutigen Indexlisten
(Kurse vom Mac, Export 4. 12.), davon 509 mit Kennzahlen. Anteil mit Kennzahl am Jahresanfang: 2012 70 %, 2015 81 %,
2019 87 %, 2026 96 %. ETF = iShares MSCI World (EUNL) in Euro nach Steuern.

Je Trade gepaart gegen die Basis (t in Klammern):

| Variante | Ø netto je Trade | Alpha je Trade | 2012–2026 | 2012–2018 | 2019–2026 |
|---|---|---|---|---|---|
| basis | 6,38 % | 0,82 | – | – | – |
| F1_qualitaet_live | 6,28 % | 0,34 | +0,60 (1,0) | +1,29 (1,8) | −0,02 (0,0) |
| F2_bruttogewinn | 6,88 % | 1,06 | −0,07 (−0,1) | +0,59 (0,8) | −0,66 (−0,8) |
| F3_gewinnwachstum | 6,85 % | 1,30 | +0,76 (1,1) | +0,52 (0,7) | +0,97 (0,9) |
| F4_qualitaet_filter | 6,05 % | 0,38 | −0,92 (−1,8) | −1,40 (−2,2) | −0,50 (−0,6) |
| F5_qualitaet_breit | 6,87 % | 1,03 | +0,67 (1,0) | +0,46 (0,6) | +0,86 (0,9) |

Depot nach Kosten und Steuern, % pro Jahr, Median der 200 Läufe (Anteil der Läufe über dem ETF):

| Variante | 2012–2026 (ETF 12,0) | 2012–2018 (ETF 10,5) | 2019–2026 (ETF 14,2) | größter Rückgang (Median) | Urteil |
|---|---|---|---|---|---|
| basis | 12,7 (56 %) | 11,1 (57 %) | 17,7 (72 %) | −29 % (ETF −19 %) | |
| F1_qualitaet_live | 13,3 (68 %) | 12,4 (74 %) | 16,0 (74 %) | −28 % | nein, je Trade t 1,0 |
| F2_bruttogewinn | 15,9 (93 %) | 17,1 (98 %) | 14,1 (50 %) | −41 % | nein |
| F3_gewinnwachstum | 14,1 (79 %) | 15,4 (92 %) | 18,5 (84 %) | −31 % | nein, je Trade t 1,1 |
| F4_qualitaet_filter | 11,2 (38 %) | 13,1 (76 %) | 15,0 (59 %) | −25 % | nein |
| F5_qualitaet_breit | 16,2 (91 %) | 14,6 (83 %) | 14,3 (54 %) | −30 % | nein, je Trade t 1,0 |

**Urteil:** Keine Variante besteht. F1, F3 und F5 erfüllen alle Depot-Punkte, aber je Trade liegt keine Differenz
über t = 1,1, das vorab verlangte t > 2 verfehlen alle deutlich. Die Depot-Vorteile kommen also eher aus der
Auswahl einzelner großer Gewinner (Spanne p10–p90 weiterhin 7 bis 12 Punkte) als aus besseren Signalen. Qualität als
Pflicht-Filter (F4) schadet: weniger als halb so viele Trades, je Trade schlechter (t −1,8). Keine Änderung an den
Standardregeln.

Folge für den Live-Scan nach der Vorab-Regel: F1 schadet nicht (t +1,0, Depot in keiner Hälfte mehr als 1 Punkt unter
der Basis, 2019–2026 −1,7 Punkte, 2012–2018 +1,3), der Qualitäts-Baustein mit 25 % bleibt. Er hilft aber auch nicht
nachweisbar.

Einziger Kandidat für später: **Gewinnwachstum (F3)** ist als einzige Variante in beiden Hälften je Trade positiv und
im Depot über ETF und Basis. Ein Nachtest lohnt erst mit mehr unabhängigen Daten (zeitpunktgenaue S&P-500-Liste,
die im Cloud-Export fehlt, oder einige Jahre Vorwärtstest), nicht mit einer weiteren Variante auf denselben Jahren.
Grenzen: heutige Indexlisten (Survivorship-Bias zugunsten der Aktien, betrifft alle Varianten), nur US, Kennzahlen
2012 erst für 70 % der Aktien.

# Runde 6b: Gewinnwachstum im Vorwärtstest (festgelegt 5. 12. 2026, vor dem ersten Live-Tag)

**Frage:** Hält der Vorsprung von F3_gewinnwachstum (Runde 6) auf Tagen, die kein Backtest gesehen hat?

**Ablauf** (`find_stocks/gewinnwachstum.py`, läuft im Tageslauf der App, Schritt „Gewinnwachstum beobachten“):
Ab dem **7. 12. 2026** spielt der Tageslauf jeden Abend die Backtest-Regel für **Basis** und **F3** (Gewicht 0,15,
sonst unverändert) ab diesem Tag auf den aktuellen Kursen nach. Nur US-Aktien. SEC-Zahlen werden höchstens einmal
pro Woche neu geladen (Kontakt-Adresse nur lokal: `sec_user_agent` im Datenordner oder `SEC_USER_AGENT` in `.env`)
und zählen ab dem Tag nach ihrer Veröffentlichung. Jeder Trade landet in der Tabelle `gw_trades`; Signaltag,
Kauftag und Kaufkurs bleiben nach dem ersten Eintrag eingefroren, beendete Trades werden nicht mehr verändert.
Die Treffer des Tages stehen in `gw_hits`. **Kein Kaufsignal**: Scan, Composite und Alarme bleiben unverändert.
Korrektur der Messung (24. 12. 2026): Das Depot bewertet Positionen nach einem Aktiensplit auf der Kursbasis des Kaufs
(`depotsim.kurse_zum_kaufkurs`). Vorher zählten sie zwischen Kauf und Verkauf z. B. nur ein Zehntel. Regel und
Kriterien unverändert.

**Messung:** je Trade in Euro gegen den Welt-ETF im selben Zeitraum, gepaart F3 gegen Basis je Einstiegsmonat,
und als Depot (1.600 €, 3 Plätze, TR 1 € je Order, Spread, Abgeltungsteuer) gegen den Welt-ETF nach Steuern.

**Erfolgskriterium** (erste Auswertung am **7. 6. 2027**, frühestens ab 30 beendeten F3-Trades; alle Punkte):
1. Depot F3 nach Steuern über dem Welt-ETF,
2. Depot F3 über der Basis,
3. je Trade im Schnitt vor dem ETF,
4. gepaart je Monat im Schnitt vor der Basis.

Vorher zeigen App und Wochenbericht nur „zu früh“. Auch wenn alle Punkte erfüllt sind, wird F3 erst nach der
zweiten Auswertung am **6. 12. 2027** (12 Monate) für die Standardregeln erwogen. Ein halbes Jahr mit 3 Plätzen ist
statistisch dünn; es prüft vor allem, ob der Backtest-Vorsprung nicht sofort verschwindet.

```
python -m find_stocks.gewinnwachstum lauf          # wie im Tageslauf: SEC bei Bedarf, nachspielen, auswerten
python -m find_stocks.gewinnwachstum               # letzte Auswertung anzeigen
python -m find_stocks.gewinnwachstum sec           # SEC-Zahlen sofort neu laden
```

Probelauf mit dem Export vom 4. 12. 2026 (Start testweise 1. 6. 2026, nur zur Prüfung der Technik, zählt nicht):
513 US-Aktien, 509 mit SEC-Zahlen, rund 2 Minuten. 173 F3- und 183 Basis-Trades. Diese Monate lagen schon im
Testzeitraum von Runde 6 und sind deshalb kein Vorwärtstest.

# Runde 7: Tragen die Signale auch auf Nebenwerten und weiteren Ländern? (festgelegt 6. 12. 2026, vor dem ersten Lauf)

**Frage:** Der tägliche Signal-Scan prüft bisher nur die Märkte, auf denen die Regeln getestet sind (S&P 500,
Nasdaq-100, DAX-Familie, Euro Stoxx 50; rund 700 Aktien). Funktioniert dieselbe Regel auch auf US-Mittel- und
Nebenwerten, den übrigen Euro-Ländern und neuen Ländern? Nur Märkte, die den Test bestehen, kommen in den Scan,
der Rest bleibt in Screener, Suche und Heatmap.

**Gegenpartei / Begründung:** Momentum ist in vielen Ländern belegt (Asness, Moskowitz & Pedersen 2013, auch
Japan schwach), bei kleinen Werten oft stärker, aber dort fressen Spread und Umsatzfilter einen Teil. Dazu kommen
für Aktien außerhalb von Euro und Dollar höhere Spreads bei Trade Republic (Handel in Euro an deutschen Plätzen,
oft während die Heimatbörse geschlossen ist).

**Regel:** unverändert die Standardregel (momentum_trend long, Mittel-Horizont, Einstieg ab Composite-Rang 90 %,
Halteband 60 %, bestehende Exits: ATR-Stop, Chandelier-Trailing, Zeitstops), nur Long. Jeder Markt wird **für sich**
gerankt und mit seinem eigenen Index verglichen, genau so, wie er in den Scan käme. Die bisherigen Signale in
"us" und "de" ändern sich dadurch nicht.

| Markt (Schlüssel) | Indexlisten | Vergleichsindex | Währung | Spread-Zuschlag |
|---|---|---|---|---|
| us_mid | S&P MidCap 400 | ^SP400 | USD | +0,10 % |
| us_small | S&P SmallCap 600 | ^SP600 | USD | +0,15 % |
| eu | CAC 40, AEX, AMX, FTSE MIB, IBEX 35, OMXH25, PSI (ohne Euro-Stoxx-Werte) | STOXX Europe 600 | EUR | – |
| uk | FTSE 100, FTSE 250 (ohne Investment Trusts) | FTSE 100 | GBp | +0,10 % |
| ch_nord | SMI, SMIM, OMXS30, OMXC25, OBX | STOXX Europe 600 | CHF, SEK, DKK, NOK | +0,10 % |
| jp | Nikkei 225 | Nikkei 225 | JPY | +0,25 % |
| au | S&P/ASX 200 | S&P/ASX 200 | AUD | +0,25 % |
| ca | S&P/TSX 60, S&P/TSX Composite | S&P/TSX Composite | CAD | +0,15 % |
| asien | Hang Seng, Straits Times | Hang Seng | HKD, SGD | +0,25 % |

Spread je Aktie wie bisher nach Tagesumsatz (in Euro umgerechnet), plus Zuschlag. Schwellenländer (Indien, Brasilien,
Korea, Taiwan, China A) fehlen: Kurse gibt es, aber bei Trade Republic sind sie als Einzelaktien kaum handelbar.

**Kontrolle:** der heutige Scan ("us" + "de") mit demselben Code.

**Rahmen:** wie Runde 4 (3 Plätze, 1.600 € Start, Position 530 €, TR Bestpreis 1 € je Order, ganze Stücke, Spread,
Abgeltungsteuer mit Freibetrag und Verlusttopf, 200 Läufe mit zufälliger Auswahl unter den Signalen eines Tages),
Kurse in Euro zum jeweiligen Tageskurs. Test ab 2012, Hälften 2012–2018 und 2019–2026. Kurse ab 12/2006 von Yahoo,
heutige Indexlisten (Survivorship-Bias, für alle Märkte und die Kontrolle gleich; bei Nebenwerten fehlen zusätzlich
die Aufsteiger, die heute in einem größeren Index stehen).

**Erfolgskriterium je Markt** (alle Punkte):
1. mindestens 150 Trades ab 2012,
2. Ø Alpha je Trade gegen den eigenen Index (netto nach Kosten) in **beiden** Hälften > 0,
3. Depot nur mit den Signalen dieses Marktes: Median nach Steuern 2012–2026 höchstens 1 Prozentpunkt unter der
   Kontrolle, in jeder Hälfte höchstens 2 Punkte darunter,
4. größter Rückgang (Median) höchstens 5 Punkte tiefer als bei der Kontrolle.

**Warum nicht „schlägt den Welt-ETF“:** Die Kontrolle selbst schlägt den ETF nach Steuern nicht verlässlich
(Runde 3, 4 und 6). Die Frage hier ist, ob ein Markt den Scan **nicht schlechter** macht und seine Signale dort
überhaupt etwas taugen (Alpha gegen den eigenen Markt). Der Vergleich mit dem ETF wird trotzdem gezeigt, ebenso das
Depot „Kontrolle plus Markt“ (so sähe der Scan nach der Aufnahme aus), beides nur als Information.

Versuchszähler: 8 Märkte. Bei 8 Versuchen besteht einer womöglich per Zufall; ein Markt, der nur knapp besteht, kommt
trotzdem in den Scan, weil die Regel nicht verändert wird und der Vorwärtstest (`find-stocks vergleich`) ihn mit
abdeckt. Wer nicht besteht, bleibt in Screener und Suche.

```
python -m find_stocks.runde7 laden       # Indexlisten, 20 Jahre Kurse, Indizes, Devisen (Mac, braucht Yahoo)
python -m find_stocks.runde7 test        # Ergebnis-Tabellen und Urteil
python -m find_stocks.runde7 laufzeit    # wie viel länger der Scan-Aufbau mit allen Märkten dauert
```

**Lauf Runde 7, 6. 12. 2026, Kopie der echten Datenbank auf Noahs Mac.** 1.910 Kursreihen ab 12/2006 neu von
Yahoo geladen (Aktien, Vergleichsindizes, Devisen). Abweichungen von der Karte: Kanada lief nur mit dem
S&P/TSX 60 (59 Werte, die Composite-Liste war im Code nicht eingetragen), die SMIM-Liste hatte 26 statt 28 Werte,
FTSE 100 90 statt 100. Die Japan-Liste war im ersten Lauf kaputt (Jahreszahlen statt Codes) und wurde mit der
korrigierten Liste (225 Werte) einmal nachgerechnet; nur dieser zweite Lauf zählt.

Je Trade gegen den eigenen Index, netto nach Kosten, Ø Alpha in Prozentpunkten (t in Klammern):

| Markt | Trades ab 2012 | 2012–2026 | 2012–2018 | 2019–2026 |
|---|---|---|---|---|
| Kontrolle (us + de) | 4.105 | +0,99 (2,6) | +1,32 (3,1) | +0,73 (1,2) |
| us_mid | 2.308 | +1,88 (3,7) | +1,68 (2,6) | +2,02 (2,8) |
| us_small | 3.033 | +0,12 (0,2) | −0,00 (0,0) | +0,19 (0,3) |
| eu | 884 | +1,68 (2,6) | +1,77 (2,1) | +1,62 (1,7) |
| uk | 1.197 | +0,99 (1,5) | +3,27 (3,4) | −0,36 (−0,4) |
| ch_nord | 791 | +2,67 (3,7) | +3,03 (3,0) | +2,40 (2,4) |
| jp | 1.429 | +0,24 (0,4) | +1,92 (2,7) | −1,28 (−1,6) |
| au | 783 | +3,32 (4,1) | +3,50 (3,0) | +3,23 (3,0) |
| ca | 439 | +2,62 (3,2) | +2,34 (2,3) | +2,88 (2,2) |
| asien | 526 | +5,98 (4,1) | +1,35 (1,3) | +9,27 (3,9) |

Depot nach Kosten und Steuern, % pro Jahr, Median der 200 Läufe (in Klammern: Anteil der Läufe über dem Welt-ETF).
„+ Kontrolle“ = Scan mit dem Markt zusammen (nur Information):

| Markt | 2012–2026 (ETF ≈ 11,6) | 2012–2018 (ETF ≈ 10,5) | 2019–2026 (ETF ≈ 13,2) | größter Rückgang | mit Kontrolle 2012–2026 | Urteil |
|---|---|---|---|---|---|---|
| Kontrolle | 11,9 (54 %) | 6,7 (16 %) | 18,1 (90 %) | −39 % | – | |
| us_mid | 8,9 (26 %) | 8,5 | 7,7 | −39 % | 12,3 | nein, Depot zu schwach |
| us_small | 10,0 (30 %) | 13,9 | 7,4 | −46 % | 12,2 | nein, kein Alpha |
| eu | 8,9 (6 %) | 0,3 | 20,0 | −34 % | 10,6 | nein |
| uk | 3,5 (0 %) | 8,1 | −2,0 | −48 % | 8,5 | nein, schadet |
| ch_nord | 10,0 (10 %) | 7,8 | 11,0 | −27 % | 12,3 | nein, 2019–26 zu schwach |
| jp | 8,5 (11 %) | 14,6 | 7,8 | −43 % | 12,8 | nein, kein Alpha seit 2019 |
| au | 7,5 (2 %) | 6,5 | 8,2 | −33 % | 11,7 | nein |
| **ca** | **11,4 (42 %)** | **5,2** | **19,3** | **−22 %** | **12,4** | **bestanden** |
| asien | 9,3 (7 %) | 2,9 | 14,9 | −34 % | 12,0 | nein |

**Urteil:** Einer von 9 Märkten besteht das vorab festgelegte Kriterium: **Kanada (S&P/TSX 60)**. Alpha je Trade in
beiden Hälften deutlich positiv (t 2,3 und 2,2), Depot nur 0,5 Punkte unter der Kontrolle, in den Hälften 1,5 Punkte
darunter bzw. 1,2 darüber, kleinerer Rückgang (−22 % statt −39 %). Den Welt-ETF schlägt auch Kanada allein nicht
(11,4 % gegen 11,6 %, in 42 % der Läufe), das war nicht verlangt. Bei 9 Versuchen ist ein Treffer auch per Zufall
möglich, und mit 59 Aktien ist der Markt klein. Folge laut Karte: Kanada kommt in den Signal-Scan
(`signal_markets: [us, de, ca]`), alle anderen Märkte bleiben in Screener, Suche und Heatmap. Der Vorwärtstest
(`find-stocks vergleich`) deckt Kanada mit ab.

Auffällig: Fast alle Märkte haben je Trade ein positives Alpha gegen ihren Index (Ausnahmen: US-Nebenwerte,
Großbritannien und Japan seit 2019), im Depot mit 3 Plätzen kommt es aber nicht an. Gründe: höhere Spreads, und
in vielen dieser Märkte lief der Index selbst schwächer als der Welt-ETF, so dass auch ein Alpha von 2 bis 3 Punkten
je Trade den ETF nicht einholt. US-Mittelwerte, Schweiz/Skandinavien und Japan heben das Depot zusammen mit der
Kontrolle leicht (12,3 bis 12,8 % statt 11,9 %), allein bestehen sie das Kriterium nicht. Das ist kein Grund, sie
nachträglich aufzunehmen.

Laufzeit: Aufbau des Scan-Kontexts heute 700 Aktien in 11 s, mit allen Märkten 2.741 Aktien in 40 s. Mit Kanada
kommen 59 Aktien dazu, das ändert am Tageslauf praktisch nichts. Der Kursabruf für Screener und Suche wächst um rund
1.000 Auslandswerte (etwa 1 bis 2 Minuten), die wöchentlichen Fundamentaldaten beim ersten Mal um 15 bis 20 Minuten.

Handelbarkeit bei Trade Republic: Neue Werte der Signal-Märkte werden über den Firmennamen mit der TR-Liste
(Instrument-Universe-PDF) abgeglichen (`python -m find_stocks.tr_universe abgleich --liste …`), weil Yahoo für
Auslandsaktien oft keine oder falsche ISINs liefert. Werte ohne eindeutigen Treffer bleiben im TR-Profil ausgeblendet.

# Runde 8: Trailing Take-Profit im Mittel-Horizont (festgelegt 6. 12. 2026, vor dem ersten Lauf)

**Frage:** Bringt ein nachziehender Take-Profit mehr als die heutigen Ausstiege? Heute hat der Mittel-Horizont kein
Kursziel: Er verkauft über das Halteband (Composite-Rang unter 60 %, monatlich geprüft), den weiten Notfall-Stop
(4 × ATR22 unter dem Einstieg, wird nicht nachgezogen) oder nach 252 Handelstagen. Ein Chandelier-Stop ab dem
ersten Tag war früher schlechter als der Notfall-Stop (Kommentar in settings.yaml). Neu ist die Idee, erst **nach
einem Gewinnziel** nachzuziehen: Der Gewinn läuft weiter, wird aber ab dem Ziel gesichert.

**Hypothese:** Nach einem großen Anstieg sind Rücksetzer häufiger der Anfang einer Umkehr. Ein Stop, der erst ab
dem Ziel und dann enger nachzieht, gibt weniger Gewinn zurück als das monatlich geprüfte Halteband.
**Gegenargument:** Momentum-Gewinner laufen oft weiter (die großen Gewinner machen den Großteil der Rendite), und
jeder zusätzliche Verkauf kostet 1 € Gebühr, Spread und sofort fällige Steuer. Studien zu Trailing-Stops finden
meist weniger Rückgang, aber nicht mehr Rendite.

**Maß:** 1 R = Abstand Einstieg bis Notfall-Stop = 4 × ATR22. Bei Aktien über ihrer 200-Tage-Linie ab 2012 ist das
im Median 8 % (10 % bis 90 %: 5 bis 14 %). +2 R ist also typisch +16 %, +3 R typisch +25 %. Nachziehen heißt
Chandelier wie in Kurz/Swing: höchstes Hoch der letzten 22 Handelstage minus k × ATR22, nur nach oben.

**Varianten** (Versuchszähler 5; Halteband, Notfall-Stop und Zeitstop laufen in allen Varianten weiter):

| Variante | Regel | Begründung |
|---|---|---|
| T1_ziel_3r | festes Ziel +3 R, dort ganz verkaufen | klassischer Take-Profit als Vergleich |
| T2_trail_ab_2r_k3 | ab +2 R Chandelier mit 3 × ATR22 | Trailing-TP, Abstand wie die frühere Chandelier-Variante |
| T3_trail_ab_2r_k2 | ab +2 R Chandelier mit 2 × ATR22 | enger, sichert mehr, verkauft öfter |
| T4_trail_ab_3r_k2 | ab +3 R Chandelier mit 2 × ATR22 | erst bei großem Gewinn eng |
| T5_teil_2r_rest_k3 | bei +2 R halbe Position verkaufen, Rest ab dann mit 3 × ATR22 | Teilverkauf plus Trailing, wie Ziel 1 bei Kurz |

**Ausführung im Backtest:** Ziele und Teilverkauf zum Zielkurs (bei Kurslücke darüber zum Eröffnungskurs), der
nachgezogene Stop gilt ab dem Folgetag, bei Kurslücke darunter zum Eröffnungskurs. Der Teilverkauf kostet eine
zusätzliche Order (1 €). Vereinfachung: Im Depot wird die verkaufte Hälfte erst mit dem Rest gutgeschrieben (Geld
und Steuer etwas später als in echt).

**Rahmen:** wie Runde 4 (US + Deutschland, heutige Indexlisten, momentum_trend long im Mittel-Horizont,
3 Plätze, 1.600 € Start, Position 530 €, TR Bestpreis, ganze Stücke, Spread, Abgeltungsteuer mit Freibetrag und
Verlusttopf, 200 Läufe). Test ab 2012, Hälften 2012–2018 und 2019–2026. Daten: Export vom 4. 12. 2026.

**Erfolgskriterium** (alle Punkte, wie Runde 6): Depot-Median nach Steuern 2012–2026 über dem Welt-ETF **und** über
der Basis, ETF in ≥ 60 % der Läufe geschlagen, Median in **beiden** Hälften über dem ETF, **und** je Trade gepaart
besser als die Basis mit t > 2. Besteht eine Variante, folgt vor einer Änderung der Standardregeln ein Nachtest mit
zeitpunktgenauer S&P-500-Liste auf dem Mac (der Cloud-Export hat keine Indexänderungen). Besteht keine, bleiben
die Ausstiege, wie sie sind.

```
python -m find_stocks.runde8 --testjahre-ab 2012
```

**Lauf Runde 8, 6. 12. 2026, Kursdaten vom Mac (Export 4. 12.), 690 Aktien aus US- und deutschen Indexlisten,
heutige Listen, Test ab 2012, ETF = iShares MSCI World (EUNL) in Euro nach Steuern.**

Je Trade gepaart gegen die Basis (t in Klammern):

| Variante | Trades | Ø netto je Trade | Alpha je Trade | Ø Haltetage | 2012–2026 | 2012–2018 | 2019–2026 |
|---|---|---|---|---|---|---|---|
| basis | 4.103 | 5,97 % | 0,96 | 103 | – | – | – |
| T1_ziel_3r | 5.414 | 3,75 % | 0,20 | 73 | −1,81 (−4,6) | −1,93 (−3,5) | −1,70 (−3,0) |
| T2_trail_ab_2r_k3 | 6.099 | 3,04 % | 0,06 | 62 | −2,36 (−5,4) | −2,69 (−4,6) | −2,07 (−3,2) |
| T3_trail_ab_2r_k2 | 6.444 | 2,72 % | −0,03 | 58 | −2,62 (−5,8) | −2,84 (−4,7) | −2,42 (−3,6) |
| T4_trail_ab_3r_k2 | 5.269 | 3,84 % | 0,18 | 76 | −1,82 (−4,7) | −1,86 (−3,7) | −1,78 (−3,1) |
| T5_teil_2r_rest_k3 | 6.099 | 2,90 % | −0,07 | 62 | −2,49 (−5,5) | −2,82 (−4,7) | −2,21 (−3,3) |

Ausstiege ab 2012: Basis 50 % Notfall-Stop, 35 % Halteband, 15 % Zeitstop. Mit Trailing-TP enden 26 bis 38 % der
Trades am Ziel oder nachgezogenen Stop; T5 verkauft bei 38 % der Trades die Hälfte.

Depot nach Kosten und Steuern, % pro Jahr, Median der 200 Läufe (Anteil der Läufe über dem ETF):

| Variante | 2012–2026 (ETF 12,0) | 2012–2018 (ETF 10,6) | 2019–2026 (ETF 14,1) | größter Rückgang (Median) | Gebühren | Urteil |
|---|---|---|---|---|---|---|
| basis | 11,7 (46 %) | 6,7 (16 %) | 18,3 (83 %) | −39 % (ETF −19 %) | 246 € | |
| T1_ziel_3r | 13,2 (66 %) | 15,3 (88 %) | 13,8 (48 %) | −29 % | 336 € | nein, je Trade t −4,6 |
| T2_trail_ab_2r_k3 | 12,1 (51 %) | 12,2 (63 %) | 15,5 (65 %) | −32 % | 380 € | nein |
| T3_trail_ab_2r_k2 | 12,1 (52 %) | 13,6 (78 %) | 13,1 (44 %) | −30 % | 410 € | nein |
| T4_trail_ab_3r_k2 | 13,8 (70 %) | 17,5 (90 %) | 12,4 (40 %) | −30 % | 302 € | nein, je Trade t −4,7 |
| T5_teil_2r_rest_k3 | 11,6 (46 %) | 11,6 (58 %) | 14,9 (58 %) | −32 % | 380 € | nein |

**Urteil:** Keine Variante besteht. Je Trade ist **jede** Variante klar schlechter als die heutige Regel, in beiden
Hälften (t −3,0 bis −5,8), auch beim Alpha gegen den Index, das die kürzere Haltedauer berücksichtigt (0,96 → −0,07
bis 0,20). Ein Ziel bei +16 bis +25 % schneidet genau die großen Momentum-Gewinner ab, die den Großteil der Rendite
bringen, und jeder zusätzliche Verkauf kostet Gebühr und Spread (Gebühren +23 bis +67 %). Im Depot liegen T1 und T4
über den ganzen Zeitraum vorn, aber nur, weil die Basis 2012–2018 schwach war; 2019–2026 sind alle fünf Varianten
schlechter als die Basis. Das ist dasselbe Zeitraum-Muster wie in Runde 4. Einziger klarer Vorteil: Der größte
Rückgang im Depot sinkt von −39 % auf −29 bis −32 %. Keine Änderung an den Standardregeln: Der Mittel-Horizont
bleibt ohne Kursziel und ohne Trailing-Stop.

Hinweis: Die Basis liegt 2012–2018 im Depot deutlich unter dem Wert aus Runde 4 (6,7 statt 11,2 % bei gleichem
Rahmen; je Trade 5,97 statt 5,43 %). Die Ursache ist nicht geklärt (Datenbank neu aus demselben Export aufgebaut).
Für das Urteil zählt nur der Vergleich im selben Lauf auf denselben Daten, und je Trade ist der Abstand groß.
Grenzen: heutige Indexlisten (Survivorship-Bias, betrifft alle Varianten gleich), nur momentum_trend im
Mittel-Horizont, Kurz- und Swing-Horizont (die schon einen Trailing-Stop haben) nicht getestet.

# Runde 8b: Trailing-ATR-Ausstieg vervollständigen (festgelegt 6. 12. 2026, nach Runde 8, vor dem ersten Lauf)

**Anlass:** Noah möchte den Trailing-ATR-Take-Profit vollständig geprüft haben. Runde 8 hat drei Kombinationen aus
Startpunkt und Abstand getestet (ab +2 R mit 3 oder 2 ATR, ab +3 R mit 2 ATR). Es fehlen der reine Trailing-ATR-Stop
ab dem ersten Tag, ein früher Start und ein weiter Abstand, außerdem Kurz und Swing, wo die App heute schon in ATR
nachzieht und Kurz ein festes Ziel bei +2 R hat. Alle Varianten zählen als weitere Versuche (Runde 8 + 8b: 10).

**Teil A, Mittel-Horizont** (momentum_trend, Rahmen wie Runde 8, Basis unverändert):

| Variante | Regel |
|---|---|
| T6_trail_atr_k3 | Chandelier 3 × ATR22 ab dem ersten Tag (reiner Trailing-ATR-Ausstieg) |
| T7_trail_ab_1r_k3 | ab +1 R (typisch +8 %) Chandelier 3 × ATR22 |
| T8_trail_ab_2r_k4 | ab +2 R Chandelier 4 × ATR22 (weit) |

**Teil B, Kurz und Swing** (Long-Setups mit ihrem Standard-Horizont: breakout im Kurz-, pullback im
Swing-Horizont; gleiche Signale und Einstiege wie `backtest.run`, Basis = heutige Einstellungen):

| Variante | Basis heute | Regel |
|---|---|---|
| K1_kurz_trail_statt_ziel | Ziel +2 R fest, Chandelier 2 × ATR14 ab +1 R | kein festes Ziel; ab +2 R Chandelier 1,5 × ATR14 |
| S1_swing_eng_ab_2r | Chandelier 2,5 × ATR14 ab Einstieg, Break-even ab +2 R | zusätzlich ab +2 R Chandelier 1,5 × ATR14 |

**Erfolgskriterium:** wie Runde 8 (Depot-Median über ETF und Basis, ≥ 60 % der Läufe über dem ETF, beide Hälften
über dem ETF, je Trade gepaart t > 2). In Teil B läuft das Depot nur mit den Trades des jeweiligen Setups.

Zusätzlich wird geprüft, warum die Basis 2012–2018 im Depot von Runde 4 abweicht (6,7 statt 11,2 %).

```
python -m find_stocks.runde8 --teil b-mittel --testjahre-ab 2012
python -m find_stocks.runde8 --teil b-kurz-swing --testjahre-ab 2012
```

**Abweichung der Basis zu Runde 4 geklärt:** Runde 4 lief über alle 1.832 Aktien des Exports, also auch über die Werte,
die nur im Screener stehen (S&P 400/600, weitere Euro-Länderindizes). `research.load` lädt heute nur die 690
gescannten Aktien. Mit allen 1.832 Aktien ergibt die Basis wieder genau die Werte von Runde 4 (5,43 % je Trade,
Depot 11,7 / 11,2 / 14,0 % pro Jahr). Runde 8 und 8b rechnen mit den 690 Aktien, die die App tatsächlich scannt.

**Lauf Runde 8b, Teil A (Mittel), 6. 12. 2026, gleiche Daten und gleicher Rahmen wie Runde 8.**

| Variante | Trades | Ø netto je Trade | Ø Tage | Diff. je Trade 2012–2026 | 2012–2018 | 2019–2026 | Depot 2012–2026 (ETF 12,0) | 2012–2018 (10,6) | 2019–2026 (14,1) | Rückgang |
|---|---|---|---|---|---|---|---|---|---|---|
| basis | 4.103 | 5,97 % | 103 | – | – | – | 11,7 (46 %) | 6,7 | 18,3 | −39 % |
| T6_trail_atr_k3 | 13.564 | 0,62 % | 20 | −4,63 (−7,8) | −4,84 (−5,9) | −4,45 (−5,2) | 2,3 (0 %) | 6,6 | 3,7 | −45 % |
| T7_trail_ab_1r_k3 | 8.220 | 1,74 % | 40 | −3,53 (−6,6) | −3,82 (−5,3) | −3,28 (−4,2) | 12,2 (52 %) | 13,1 | 13,1 | −30 % |
| T8_trail_ab_2r_k4 | 5.762 | 3,32 % | 67 | −2,03 (−4,5) | −2,37 (−4,2) | −1,73 (−2,5) | 15,1 (80 %) | 15,9 | 17,2 | −32 % |

Ein reiner Trailing-ATR-Stop ab dem ersten Tag (T6) ist mit Abstand das Schlechteste: Fast jeder Trade endet nach
im Schnitt 20 Tagen am nachgezogenen Stop, die Gebühren steigen auf das Fünffache (1.200 € statt 246 €). Je früher
und enger nachgezogen wird, desto schlechter. **T8** (ab +2 R mit weitem Abstand 4 × ATR22) erfüllt als einzige
Variante alle Depot-Punkte (15,1 % gegen ETF 12,0 %, beide Hälften über dem ETF, 80 % der Läufe), ist aber je Trade
klar schlechter als die Basis (t −4,5) und 2019–2026 im Depot unter der Basis (17,2 gegen 18,3 %). Nach dem vorab
festgelegten Kriterium besteht sie nicht. Der Depot-Vorsprung kommt aus 2012–2018, wo die Basis schwach war.

**Lauf Runde 8b, Teil B (Kurz und Swing), 6. 12. 2026, 690 Aktien, gleicher Depot-Rahmen.**

| Setup / Variante | Trades | Ø netto je Trade | Diff. je Trade (t) | 2012–2018 | 2019–2026 | Depot 2012–2026 (ETF 12,0) | 2012–2018 | 2019–2026 |
|---|---|---|---|---|---|---|---|---|
| breakout/kurz basis (Ziel +2 R fest) | 3.978 | −0,05 % | – | – | – | −6,4 | −2,5 | −8,7 |
| K1_kurz_trail_statt_ziel | 3.962 | −0,13 % | −0,07 (−2,9) | −0,07 (−2,2) | −0,07 (−1,9) | −6,4 | −1,7 | −11,8 |
| pullback/swing basis | 20.799 | 0,14 % | – | – | – | 2,0 | 2,0 | 0,9 |
| S1_swing_eng_ab_2r | 21.138 | 0,10 % | −0,06 (−2,5) | −0,04 (−1,9) | −0,07 (−1,8) | −2,9 | 0,8 | −4,4 |

Beide Varianten sind etwas schlechter als heute. Wichtiger ist: Breakout im Kurz- und Pullback im Swing-Horizont
verdienen nach Kosten schon in der Basis praktisch nichts (Depot −6,4 % bzw. +2,0 % pro Jahr gegen 12,0 % beim
ETF). Darum schickt die App diese Setups über den besten Backtest-Horizont ohnehin in den Mittel-Horizont. An einem
Kurz- oder Swing-Trade ändert ein anderer Ausstieg daran nichts.

**Gesamturteil Runde 8 und 8b (10 Varianten):** Keine Variante besteht. Im Mittel-Horizont gilt: je früher und je
enger der ATR-Stop nachzieht, desto schlechter je Trade; der reine Trailing-ATR-Stop ab dem ersten Tag ist das
Schlechteste. Einziger Beobachtungs-Kandidat ist T8 (ab +2 R mit 4 × ATR22): im Depot über ETF und Basis in beiden
Hälften, je Trade aber klar schlechter (t −4,5) und 2019–2026 unter der Basis. Keine Änderung an den
Standardregeln, die App zieht im Mittel-Horizont weiter nicht nach.

# Runde 8c: Faktor je Aktie statt fest (festgelegt 10. 12. 2026 nach einem Probelauf mit 25 Aktien, vor dem ersten vollen Lauf)

**Anlass:** Noah fragt, ob ein nachgezogener Stop besser wird, wenn der ATR-Faktor zur Aktie passt statt fest 2, 3
oder 4 zu sein. Die ATR selbst passt sich schon an jede Aktie an; fest war in Runde 8/8b nur der Faktor. Außerdem
rechnet der Live-Scan den Notfall-Stop schon mit einem Faktor je Aktie (exits.calibrate_k, MAE-Methode, 85. Perzentil
der Rücksetzer in früheren Gewinner-Phasen, geschrumpft zu 4, Grenzen 2–5), alle Backtests aber mit festem 4 × ATR22.
Das wird hier erstmals mitgeprüft.

**Hypothese:** Ein Faktor, der zur normalen Schwankung der Aktie passt, wirft seltener bei gewöhnlichen Rücksetzern
raus und sichert trotzdem Gewinne. **Gegenargument:** Runde 8/8b: Jedes Nachziehen kostete je Trade, weil die großen
Gewinner abgeschnitten werden; ein anderer Faktor ändert daran womöglich nichts.

**Varianten** (Versuchszähler +5, mit Runde 8/8b zusammen 15; Halteband, Zeitstop laufen überall weiter; 1 R bleibt
4 × ATR22 außer bei K0):

| Variante | Regel |
|---|---|
| T8_trail_ab_2r_k4 | Referenz aus Runde 8b: ab +2 R Chandelier fest 4 × ATR22 (wird nicht neu gezählt) |
| K0_kalib_stop | Notfall-Stop mit Faktor je Aktie wie live (calibrate_k nur mit Daten bis zum Signaltag), kein Nachziehen |
| A1_kalib_trail_ab_2r | ab +2 R Chandelier mit Faktor je Aktie (calibrate_k bis Signaltag) |
| A2_kalib_trail_start | Chandelier mit Faktor je Aktie ab dem ersten Tag |
| A3_volklasse_ab_2r | ab +2 R Chandelier, Faktor nach Schwankungsklasse: ATR22/Kurs ÷ Median aller Aktien im Test am Signaltag; < 0,8 ruhig k 5, > 1,25 wild k 3, sonst k 4 |

**Rahmen und Erfolgskriterium:** wie Runde 8 (US + Deutschland, gescannte Aktien, momentum_trend long Mittel,
3 Plätze, 1.600 €, Position 530 €, TR Bestpreis, Spread, Abgeltungsteuer, 200 Läufe, Test ab 2012, Hälften 2012–2018
und 2019–2026). Alle Punkte: Depot-Median über ETF **und** Basis, ETF in ≥ 60 % der Läufe geschlagen, beide Hälften
über dem ETF, je Trade gepaart besser als die Basis mit t > 2. Zusätzlich berichtet: größter Rückgang. Besteht eine
Variante, folgt vor jeder Änderung an der App ein Nachtest mit zeitpunktgenauer S&P-500-Liste. Besteht K0 deutlich
**nicht** (je Trade t < −2), wird das als offene Frage zum Live-Stop gemeldet, ohne Änderung ohne Noahs Entscheid.

Daten: DB-Kopie .find_stocks_demo/runde7/home (Kurse bis 6. 12. 2026), daher Basis nicht zahlengleich mit Runde 8.

```
python -m find_stocks.runde8 --teil c --testjahre-ab 2012
python -m find_stocks.runde8 --teil c --testjahre-ab 2012 --zeitpunktgenau
```

**Lauf Runde 8c, 10. 12. 2026, DB-Kopie runde7/home (Kurse bis 6. 12.), 690 Aktien us + de, Test ab 2012.**
Je Trade gepaart gegen die Basis (t in Klammern), Depot nach Kosten und Steuern % p. a. (Anteil Läufe über ETF):

| Variante | Trades | Ø netto je Trade | Diff. 2012–2026 | 2012–2018 | 2019–2026 | Depot 2012–2026 (ETF 11,7) | 2012–2018 (10,6) | 2019–2026 (13,5) | Rückgang |
|---|---|---|---|---|---|---|---|---|---|
| basis | 4.105 | 5,97 % | – | – | – | 11,9 (54 %) | 6,7 | 18,1 | −39 % |
| T8_trail_ab_2r_k4 | 5.764 | 3,32 % | −2,02 (−4,5) | −2,37 (−4,2) | −1,72 (−2,5) | 15,2 (84 %) | 15,9 | 16,3 | −32 % |
| K0_kalib_stop | 3.801 | 6,76 % | +0,71 (3,2) | +0,93 (3,7) | +0,51 (1,5) | 14,8 (89 %) | 11,6 | 15,3 | −27 % |
| A1_kalib_trail_ab_2r | 5.437 | 3,68 % | −1,77 (−4,2) | −2,06 (−3,7) | −1,52 (−2,4) | 12,9 (70 %) | 14,5 | 17,4 | −28 % |
| A2_kalib_trail_start | 7.168 | 2,28 % | −3,13 (−6,4) | −3,35 (−5,1) | −2,94 (−4,1) | 14,8 (78 %) | 15,1 | 16,3 | −31 % |
| A3_volklasse_ab_2r | 5.691 | 3,30 % | −2,10 (−4,7) | −2,27 (−3,9) | −1,95 (−2,9) | 12,5 (59 %) | 12,5 | 14,4 | −33 % |

Nach dem Vorab-Kriterium besteht nur K0. Darum wie festgelegt der Nachtest zeitpunktgenau (S&P 500 mit
Mitgliedszeiten, `--zeitpunktgenau`, gleiche Daten; nur 10 von 346 ausgeschiedenen Firmen haben Kurse, der Nachtest
mildert die Überlebens-Verzerrung also nur teilweise):

| Variante | Trades | Diff. je Trade 2012–2026 | 2012–2018 | 2019–2026 | Depot 2012–2026 (ETF 11,7) | 2012–2018 (10,6) | 2019–2026 (13,5) | Rückgang |
|---|---|---|---|---|---|---|---|---|
| basis | 3.552 | – | – | – | 13,3 (76 %) | 11,9 | 12,2 | −31 % |
| T8_trail_ab_2r_k4 | 4.958 | −1,99 (−5,2) | −2,49 (−4,8) | −1,55 (−2,8) | 11,9 (52 %) | 9,8 | 13,6 | −31 % |
| K0_kalib_stop | 3.285 | +0,60 (2,8) | +0,54 (2,3) | +0,66 (1,9) | 12,1 (57 %) | 12,6 | 11,7 | −34 % |
| A1_kalib_trail_ab_2r | 4.676 | −1,85 (−5,0) | −2,27 (−4,7) | −1,48 (−2,7) | 10,7 (33 %) | 9,1 | 14,0 | −31 % |
| A2_kalib_trail_start | 6.245 | −3,15 (−6,8) | −3,41 (−5,6) | −2,93 (−4,3) | 9,0 (22 %) | 9,9 | 9,7 | −34 % |
| A3_volklasse_ab_2r | 4.875 | −2,01 (−5,3) | −2,41 (−4,7) | −1,66 (−3,0) | 10,6 (33 %) | 10,4 | 11,8 | −33 % |

**Urteil:** Ein Faktor je Aktie macht das Nachziehen nicht besser. A1 (je Aktie) ist je Trade etwas weniger schlecht
als der feste Faktor (−1,77 statt −2,02), aber weiter klar schlechter als gar nicht nachzuziehen, in beiden Hälften
und zeitpunktgenau (t −4 bis −7). Ab dem ersten Tag (A2) bleibt das Schlechteste. Die Schwankungsklasse (A3) hilft
nicht. Keine Änderung: Der Mittel-Horizont zieht weiter nicht nach.
K0 (Notfall-Stop je Aktie, so wie der Live-Scan ihn schon setzt) ist je Trade in beiden Läufen besser (+0,6 bis
+0,7 %, t 2,8 bis 3,2), besteht zeitpunktgenau im Depot aber nicht (12,1 gegen Basis 13,3 %, 57 % der Läufe, 2019–2026
unter dem ETF). Die App behält den kalibrierten Stop (live seit jeher so); Lücke: Alle Backtests rechnen den Stop fest
mit 4 × ATR22 und bilden den Live-Stop damit nicht genau ab. Versuchszähler jetzt 15.
Logs: .find_stocks_demo/runde8c/ (lauf-heute.log, lauf-pit.log), DB slim.db.gz (nur us/de-Kurse).

# Runde 8d: Trailing-Stop und Trailing-Take-Profit zusammen (festgelegt 24. 12. 2026, vor dem Lauf)

**Anlass:** Noah möchte beides in der App haben, in ATR. Das ist sein Entscheid und hängt nicht am Ergebnis. Der Lauf
liefert nur die Zahlen, die neben den Schaltern stehen. Standard für alle Profile bleibt „aus“, das Papier-Profil und
die laufenden Vorwärtstests bleiben unberührt.

**Neu gegenüber Runde 8 bis 8c:** beide Regeln gleichzeitig, und die Basis ist die Regel, wie sie live läuft
(Notfall-Stop mit Faktor je Aktie, calibrate_k nur mit Daten bis zum Signaltag). 1 R ist damit der echte Abstand zum
Anfangs-Stop, nicht fest 4 × ATR22.

**Regel:** Der Trailing-Stop zieht ab seinem Start mit dem Faktor der Aktie unter dem höchsten Hoch der letzten 22
Handelstage nach. Der Trailing-Take-Profit übernimmt ab seinem Start mit engerem Abstand. Es gibt immer nur einen Stop,
den höheren von beiden, und er sinkt nie. Er gilt ab dem Folgetag.

**Varianten** (Versuchszähler +5, mit Runde 8 bis 8c zusammen 20; Halteband und Zeitstop laufen überall weiter):

| Variante | Trailing-Stop | Trailing-Take-Profit |
|---|---|---|
| basis | aus (Notfall-Stop je Aktie, wie live) | aus |
| D1_sl2_tp3 (Voreinstellung in der App) | ab +2 R, Faktor je Aktie | ab +3 R, 2 × ATR22 |
| D2_sl0_tp3 | ab Kauf, Faktor je Aktie | ab +3 R, 2 × ATR22 |
| D3_sl2 | ab +2 R, Faktor je Aktie | aus |
| D4_tp3 | aus | ab +3 R, 2 × ATR22 |
| D5_sl0 | ab Kauf, Faktor je Aktie | aus |

Die Voreinstellung D1 steht vor dem Lauf fest (T4 und A1 waren je Trade die am wenigsten schlechten Fassungen) und wird
nicht nach dem Ergebnis ausgetauscht.

**Rahmen und Erfolgskriterium:** wie Runde 8c (US + Deutschland, momentum_trend long Mittel, 3 Plätze, 1.600 €,
Position 530 €, TR Bestpreis, Spread, Abgeltungsteuer, 200 Läufe, Test ab 2012, Hälften 2012–2018 und 2019–2026).
Kurse am 24. 12. 2026 neu von Yahoo geladen (heutige Indexlisten), daher nicht zahlengleich mit Runde 8c.

```
python -m find_stocks.runde8 --teil d --testjahre-ab 2012
```

**Lauf Runde 8d, 24. 12. 2026, 667 Aktien us + de, Kurse bis 24. 12. 2026, Test ab 2012.** Je Trade gepaart gegen die
Basis (t in Klammern), Depot nach Kosten und Steuern % p. a., Median aus 200 Läufen (Anteil der Läufe über dem ETF):

| Variante | Trades | Ø netto je Trade | Ø Tage | Diff. 2012–2026 | 2012–2018 | 2019–2026 | Depot 2012–2026 (ETF 12,5) | 2012–2018 (10,6) | 2019–2026 (14,2) | Rückgang |
|---|---|---|---|---|---|---|---|---|---|---|
| basis (wie live) | 3.736 | 6,75 % | 115 | – | – | – | 16,8 (87 %) | 15,8 | 21,0 | −28 % |
| D1_sl2_tp3 | 4.871 | 4,31 % | 84 | −2,06 (−4,4) | −2,51 (−4,2) | −1,66 (−2,4) | 12,3 (45 %) | 10,5 | 13,7 | −26 % |
| D2_sl0_tp3 | 7.270 | 2,16 % | 46 | −4,03 (−7,0) | −4,69 (−6,4) | −3,45 (−4,0) | 12,5 (50 %) | 13,3 | 11,9 | −30 % |
| D3_sl2 | 4.614 | 4,71 % | 89 | −1,77 (−4,2) | −2,13 (−3,6) | −1,45 (−2,4) | 13,8 (65 %) | 14,6 | 13,3 | −26 % |
| D4_tp3 | 4.435 | 5,00 % | 94 | −1,39 (−3,3) | −1,64 (−3,3) | −1,16 (−1,8) | 12,2 (46 %) | 11,9 | 9,9 | −26 % |
| D5_sl0 | 6.947 | 2,33 % | 49 | −3,91 (−7,0) | −4,55 (−6,2) | −3,35 (−4,0) | 13,0 (57 %) | 12,4 | 15,6 | −30 % |

**Urteil:** Keine Variante besteht. Jede ist je Trade in beiden Hälften schlechter als die Live-Regel ohne Nachziehen und
im Depot im Median 3 bis 5 Punkte pro Jahr schlechter. Die Voreinstellung D1 liegt damit auf Höhe des Welt-ETF, der
größte Rückgang im Depot sinkt kaum (−26 statt −28 %). Der frühere Vorteil beim Rückgang (Runde 8: −39 auf rund −30 %)
kam gegen den festen Stop von 4 × ATR22; der Stop je Aktie, der live gilt, leistet das schon allein. Ab dem Kauf
nachgezogen bleibt am teuersten je Trade. Das Trailing ist deshalb ein Schalter mit genannten Kosten, kein Standard.
Versuchszähler jetzt 20.

Grenzen: heutige Indexlisten (Überlebens-Verzerrung, alle Varianten gleich, die absoluten Renditen sind zu hoch). Die
Listen von Nasdaq 100 und TecDAX waren beim Laden nicht erreichbar, Aktien nur aus diesen beiden fehlen. Verkäufe durch
Halteband und Zeitstop rechnet simulate seit dem 13. 12. zur nächsten Eröffnung, auch deshalb nicht mit 8c vergleichbar.
Dass Tagesprüfung, Chart-Linie und Backtest dieselbe Regel rechnen, prüft tests/test_trailing.py.

# Runde 9: Neue Regel „Trendfolge am 52-Wochen-Hoch“ und Belastbarkeit je Markt (festgelegt 8. 12. 2026, vor dem ersten Lauf)

**Anlass:** Noah möchte Kaufsignale für alle Aktien der App (rund 1.830 in Screener und Suche), nicht nur für die
Signal-Märkte us, de und ca, und eine eigene, neu entwickelte Regel, die getestet funktioniert. Wo eine Regel nicht
besteht, soll die App das offen zeigen statt die Signale zu verschweigen.

**Frage A (neue Regel):** Schlägt eine reine Trendfolge-Regel ohne Ranking den Welt-ETF nach Kosten und Steuern,
und in welchen Märkten? Alle bisherigen Regeln ranken Aktien innerhalb ihres Markts (Composite). Diese Regel
schaut nur auf die eigene Kursreihe und funktioniert deshalb in jedem Markt gleich.

**Hypothese:** Neue Hochs werden von Anlegern unterschätzt (Anker am 52-Wochen-Hoch, George & Hwang 2004), und die
großen Gewinner machen den Großteil der Rendite (Bessembinder 2018). Eine Regel, die am neuen Hoch kauft und den
Gewinner mit einem **weiten** Nachzieh-Stop sehr lange laufen lässt, fängt diese Ausreißer und verkauft selten.
Seltener Verkauf heißt weniger Gebühren, weniger Spread und spätere Steuer (Steuerstundung), genau das, woran die
bisherigen Regeln im Depot scheitern. Angelehnt an Wilcox & Crittenden (2005, „Does Trend Following Work on
Stocks?“). **Gegenargument:** Runde 8/8b: Nachzieh-Stops waren je Trade schlechter, je enger, desto schlechter, und
der Breakout im Kurz-Horizont verdient nach Kosten nichts. Hier ist der Stop aber 6- bis 10-mal so weit wie dort und
der Einstieg ohne Momentum-Rang. Ohne Ranking kauft die Regel in Hausse-Phasen sehr viele Aktien gleichzeitig: Bei 3
Plätzen entscheidet dann der Zufall, welche (das bilden die 200 Läufe ab).

**Regel** (beide Varianten gleich bis auf k):
- Universum: alle Werte des Markts aus den heutigen Indexlisten, Kurs ≥ 2, Ø Tagesumsatz (20 Tage) ≥ 2 Mio. €.
- Einstieg: Schlusskurs über dem höchsten Schlusskurs der 252 Handelstage davor (neues 52-Wochen-Schlusshoch),
  Schlusskurs über der 200-Tage-Linie und 50-Tage-Linie über der 200-Tage-Linie. Kauf zum Eröffnungskurs des
  nächsten Handelstags.
- Ausstieg: Nachzieh-Stop = höchster Schlusskurs seit dem Kauf − k × ATR22 (vom jeweiligen Tag), steigt nur.
  Anfangs-Stop = Kaufkurs − k × ATR22. Schließt der Kurs unter dem Stop, wird am nächsten Handelstag zur Eröffnung
  verkauft. Kein Zeitstop, kein Kursziel. Trades, die bei Datenende noch laufen, werden zum letzten Schlusskurs
  bewertet.
- Nach einem Verkauf braucht ein neuer Kauf derselben Aktie ein neues 52-Wochen-Schlusshoch.

| Variante | k | Abstand typisch (ATR22 ≈ 2 % des Kurses) |
|---|---|---|
| TF10 (Hauptvariante) | 10 | rund 20 % unter dem Hoch |
| TF6 (Empfindlichkeit) | 6 | rund 12 % unter dem Hoch |

**Frage B (Belastbarkeit je Markt):** Wie belastbar sind die heutigen Signale (momentum_trend long, Mittel-Horizont,
unveränderte Regel, „Standardregel“) in jedem der 11 Märkte, gemessen mit derselben Skala? Das ergibt das Etikett,
das die App an jedes Signal schreibt, wenn der Scan auf alle Märkte ausgeweitet wird.

**Rahmen:** wie Runde 7 (heutige Indexlisten, Kurse ab 12/2006 von Yahoo, jeder Markt gegen seinen eigenen Index,
TR Bestpreis, Spread nach Umsatz plus Auslandszuschlag aus markets.py, Depot mit 1.600 € Start, 3 Plätzen, ganzen
Stücken, Euro-Umrechnung, Abgeltungsteuer mit Freibetrag und Verlusttopf, 200 Läufe mit zufälliger Auswahl bei
mehr Signalen als Plätzen). Test ab 2012, Hälften 2012–2018 und 2019–2026. Welt-ETF wie in der App
(VWCE ← EUNL ← SPY in Euro, nach Steuern). Je Markt läuft ein Depot nur mit den Signalen dieses Markts, dazu ein
Depot „alle Märkte zusammen“, so wie die App die Signale nach der Ausweitung zeigt.

**Erfolgskriterium je Markt und Regel (Skala für das Etikett):**
- **belastbar**, wenn alle Punkte gelten:
  1. mindestens 100 Trades ab 2012,
  2. Ø Alpha je Trade gegen den eigenen Index (netto nach Kosten) in **beiden** Hälften > 0 und über 2012–2026 mit
     t ≥ 2,
  3. Depot nach Steuern: Median über dem Welt-ETF 2012–2026 **und** in beiden Hälften, ETF in ≥ 60 % der Läufe
     geschlagen,
  4. größter Rückgang (Median) höchstens 5 Prozentpunkte tiefer als beim ETF im selben Zeitraum.
- **schwach**, wenn 1 und 2 gelten (die Signale verdienen mehr als der eigene Index), das Depot aber nicht besteht.
- **nicht belegt** in allen anderen Fällen.

**Folge (vorab):** Der Signal-Scan wird auf alle Märkte ausgeweitet; jedes Signal trägt das Etikett seines Markts
für seine Regel, „nicht belegt“ mit deutlicher Warnung. Die neue Regel kommt nur in den Märkten als Kaufsignal in
die App, in denen sie **belastbar** ist; bestehen beide Varianten irgendwo, gilt die mit mehr bestandenen Märkten
(bei Gleichstand TF10). Besteht sie nirgends, bleibt sie draußen und dieses Protokoll ist das Ergebnis.

**Versuchszähler:** 2 Varianten × 11 Märkte = 22 Prüfungen für die neue Regel (die Standardregel wird nur
eingestuft, nicht verändert). Bei 22 Prüfungen ist ein „belastbar“ per Zufall möglich; ein Markt, der nur knapp
besteht, gilt in der App als „belastbar im Rückblick“, und der Vorwärtstest (Signal-Journal) deckt ihn ab.

**Bekannte Grenzen:** heutige Indexlisten (Überlebens-Verzerrung, Runde 3: in den USA verschwindet damit der größte
Teil des Alphas der Standardregel); in den Märkten außer us/de/ca beginnen viele Kursreihen bei Yahoo später als 2006.

```
python -m find_stocks.runde9 --db KOPIE.db            # beide Fragen, Tabellen nach runde9-ergebnis/
```

**Lauf Runde 9, 8. 12. 2026, Kopie der echten Datenbank auf Noahs Mac.** 2.017 Kursreihen ab 12/2006 neu von Yahoo
geladen (`runde7 laden`), 2.783 Aktien in 11 Märkten mit Kursen, 200 Depot-Läufe je Zeitraum. Abweichung zu Runde 7:
Der Spread richtet sich jetzt nach dem Umsatz in Euro (vorher in Handelswährung, was Yen- und Pence-Werte in die
günstigste Spread-Stufe schob); die Standardregel ist deshalb in Japan, Großbritannien und Asien etwas schlechter als
in Runde 7. Lauf in drei Teilen parallel (`--regel standard`, `--regel TF10`, `--regel TF6`); jede Regel rechnet
ohnehin für sich (eigener Zufallsstart je Depot-Rechnung).

Je Trade gegen den eigenen Index (Alpha netto, % je Trade, t in Klammern), Trades ab 2012:

| Markt | Standard: Trades | 2012–2026 | 2012–2018 | 2019–2026 | TF10: Trades | Ø Tage | 2012–2026 | 2012–2018 | 2019–2026 | TF6: 2012–2026 |
|---|---|---|---|---|---|---|---|---|---|---|
| us | 3.254 | +0,94 (2,1) | +1,23 (2,7) | +0,70 (0,9) | 3.686 | 248 | +4,98 (5,6) | +7,59 (7,5) | +3,10 (2,3) | +1,33 (4,3) |
| de | 859 | +1,69 (2,2) | +1,98 (1,8) | +1,48 (1,4) | 958 | 224 | +6,35 (4,5) | +8,75 (5,2) | +4,75 (2,3) | +2,33 (4,0) |
| us_mid | 2.331 | +1,83 (3,6) | +1,75 (2,7) | +1,88 (2,6) | 2.566 | 239 | +6,93 (6,6) | +7,66 (5,5) | +6,45 (4,4) | +2,10 (4,4) |
| us_small | 3.033 | +0,14 (0,3) | −0,20 (−0,3) | +0,35 (0,5) | 3.336 | 220 | +3,07 (3,7) | +5,46 (3,9) | +1,68 (1,6) | +0,60 (1,7) |
| eu | 884 | +1,72 (2,6) | +1,77 (2,1) | +1,68 (1,8) | 969 | 234 | +10,64 (7,5) | +12,16 (6,3) | +9,68 (4,9) | +3,02 (6,1) |
| uk | 1.202 | +0,60 (0,9) | +2,50 (2,7) | −0,62 (−0,7) | 1.208 | 238 | +4,08 (3,6) | +9,97 (5,8) | +0,60 (0,4) | +1,90 (3,4) |
| ch_nord | 807 | +3,17 (4,4) | +4,02 (3,9) | +2,57 (2,6) | 838 | 233 | +11,22 (7,5) | +18,80 (5,9) | +6,47 (4,7) | +3,45 (6,9) |
| jp | 1.429 | +0,09 (0,2) | +1,77 (2,5) | −1,44 (−1,7) | 1.767 | 200 | +4,96 (4,5) | +4,98 (3,8) | +4,95 (2,8) | +1,96 (4,0) |
| au | 767 | +3,42 (3,9) | +3,38 (2,8) | +3,44 (3,0) | 829 | 233 | +7,41 (4,8) | +14,81 (3,8) | +4,10 (3,0) | +1,92 (3,2) |
| ca | 439 | +2,58 (3,1) | +2,31 (2,3) | +2,84 (2,2) | 374 | 285 | +14,37 (4,8) | +17,99 (3,6) | +12,05 (3,3) | +3,61 (3,8) |
| asien | 538 | +5,21 (4,4) | +1,32 (1,2) | +8,22 (4,3) | 566 | 228 | +15,33 (6,8) | +11,64 (3,3) | +17,91 (6,2) | +6,80 (5,8) |
| alle | 15.543 | +1,33 (6,8) | +1,54 (6,3) | +1,18 (4,1) | 17.097 | 232 | +6,20 (16,4) | +8,55 (15,8) | +4,67 (9,1) | +1,93 (12,6) |

Depot nach Kosten und Steuern, % pro Jahr, Median der 200 Läufe (in Klammern: Anteil der Läufe über dem Welt-ETF), größter Rückgang 2012–2026 (Median). Welt-ETF: 11,5 / 10,5 / 13,3 % pro Jahr, Rückgang −19 %:

| Markt | Standard 2012–2026 | 2012–2018 | 2019–2026 | Rückgang | TF10 2012–2026 | 2012–2018 | 2019–2026 | Rückgang | TF6 2012–2026 | Etikett Standard | TF10 | TF6 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| us | 14,1 (78 %) | 13,8 | 18,3 | −28 % | 13,8 (92 %) | 19,7 | 8,9 | −26 % | 13,8 (81 %) | schwach | schwach | schwach |
| de | 12,9 (81 %) | 7,8 | 13,7 | −23 % | 12,2 (78 %) | 6,2 | 19,2 | −35 % | 13,4 (94 %) | schwach | schwach | schwach |
| us_mid | 7,7 (12 %) | 1,7 | 10,2 | −46 % | 10,9 (34 %) | 13,7 | 11,9 | −31 % | 7,3 (5 %) | schwach | schwach | schwach |
| us_small | 11,7 (53 %) | 21,4 | 3,8 | −46 % | 7,7 (20 %) | 17,0 | 6,6 | −63 % | 5,1 (2 %) | nicht belegt | schwach | nicht belegt |
| eu | 8,8 (8 %) | 0,3 | 20,0 | −34 % | 10,8 (0 %) | 11,9 | 8,8 | −27 % | 11,2 (43 %) | schwach | schwach | schwach |
| uk | 1,7 (0 %) | 4,0 | −2,3 | −52 % | 7,6 (0 %) | 8,3 | 2,1 | −53 % | 3,6 (0 %) | nicht belegt | schwach | schwach |
| ch_nord | 13,3 (88 %) | 11,8 | 14,3 | −29 % | 14,5 (100 %) | 25,1 | 4,7 | −48 % | 8,0 (0 %) | schwach | schwach | schwach |
| jp | 8,2 (9 %) | 14,3 | 7,4 | −43 % | 5,8 (0 %) | 1,0 | 6,9 | −42 % | 14,2 (96 %) | nicht belegt | schwach | schwach |
| au | 10,0 (16 %) | 4,6 | 14,1 | −37 % | −0,8 (0 %) | −4,5 | 6,8 | −41 % | −0,1 (0 %) | schwach | schwach | schwach |
| ca | 11,3 (40 %) | 5,1 | 19,0 | −22 % | 12,4 (100 %) | 13,7 | 13,7 | −27 % | 10,3 (0 %) | schwach | schwach | schwach |
| asien | 6,6 (1 %) | −0,2 | 14,8 | −33 % | 13,9 (100 %) | 19,8 | 14,1 | −48 % | 10,0 (8 %) | schwach | schwach | schwach |
| alle | 11,2 (48 %) | 12,2 | 14,7 | −39 % | 11,0 (43 %) | 15,2 | 7,2 | −33 % | 8,2 (20 %) | schwach | schwach | schwach |

**Urteil Frage A (neue Regel):** **Keine Variante ist in irgendeinem Markt belastbar.** TF10 ist trotzdem das
auffälligste Ergebnis aller Runden: Als einzige Regel verdient sie je Trade in **allen 11 Märkten** mehr als der
eigene Index, auch in den drei Märkten, in denen die Standardregel nichts taugt (US-Nebenwerte, Großbritannien,
Japan), über alle Märkte +6,2 % je Trade (t 16,4) bei rund 230 Tagen Haltedauer. Im Depot mit 3 Plätzen kommt das
nicht verlässlich an: Über alle Märkte 11,0 % pro Jahr gegen 11,5 % beim ETF, 2019–2026 nur 7,2 % gegen 13,3 %.
Am nächsten dran sind Kanada (12,4 %, beide Hälften über dem ETF, 100 % der Läufe, aber Rückgang −27 % statt
höchstens −24 %) und Asien (13,9 %, beide Hälften über dem ETF, Rückgang −48 %). Beides sind Fehlschläge nach dem
vorab festgelegten Kriterium, kein „knapp bestanden“. Gründe: Mit 3 Plätzen und ohne Ranking entscheidet der
Zufall, welche der vielen gleichzeitigen Hoch-Signale gekauft werden; der weite Stop gibt bei Gewinnern
im Schnitt 20 % vom Hoch zurück, und die großen Ausreißer, die das Alpha je Trade tragen, landen nur selten in den
3 Plätzen. Dazu kommt die Überlebens-Verzerrung (heutige Indexlisten), die eine Kaufen-am-Hoch-Regel besonders
begünstigt, weil sie die Aufsteiger enthält. TF6 (enger Stop) ist je Trade klar schwächer als TF10, wie in Runde 8.
Folge laut Karte: Die Trendfolge kommt **nicht** als Kaufsignal in die App.

**Urteil Frage B (Etiketten der Standardregel):** Kein Markt ist belastbar. „Schwach“ (verdient mehr als der eigene
Index, schlägt den ETF nach Steuern nicht verlässlich): USA, Deutschland, US-Mittelwerte, Euro-Länder,
Schweiz/Skandinavien, Australien, Kanada, Asien. „Nicht belegt“ (in einer Hälfte kein Alpha oder t < 2): US-Nebenwerte,
Großbritannien, Japan. Die USA allein liegen im Depot über dem ETF (14,1 %, 78 % der Läufe), scheitern aber am
Rückgang (−28 % statt höchstens −24 %). Kanada, in Runde 7 nach dem milderen Kriterium „nicht schlechter als die
Kontrolle“ aufgenommen, ist auf dieser Skala ebenfalls nur schwach (11,3 % gegen 11,5 %).

Folge: Der Signal-Scan läuft seit 8. 12. 2026 über alle 11 Märkte (`signal_markets`), jedes Signal zeigt in der App
„Markt: schwach“ oder „Markt: nicht belegt“ (rot, mit Warnung). Etiketten in `find_stocks/config/signal_evidence.yaml`
(`python -m find_stocks.runde9 --urteile …/urteil.csv` bzw. `--etiketten`). Andere Setups (Pullback, Breakout,
Insider, Shorts) wurden in Runde 9 nicht je Markt geprüft und tragen „ungetestet“.

**Offen:** TF10 als Vorwärtstest mitschreiben (ohne Kaufsignal), weil das Alpha je Trade über alle Märkte und
beide Hälften trägt; vorher wäre ein Nachtest mit zeitpunktgenauer S&P-500-Liste nötig (Runde 3), um die
Überlebens-Verzerrung abzuschätzen.

# Runde 9b: Trendfolge TF10 im Vorwärtstest (festgelegt 8. 12. 2026, vor dem ersten Live-Tag)

**Anlass:** TF10 ist die erste Regel mit Alpha je Trade in allen 11 Märkten und beiden Hälften, im Depot mit
3 Plätzen aber nicht vor dem Welt-ETF (Runde 9). Sie wird deshalb **kein Kaufsignal**, sondern läuft ab 8. 12. 2026
jeden Tag über alle Aktien des Signal-Scans mit (`find_stocks/trendfolge.py`, Karte „Beobachtung Trendfolge“ in der
Heatmap). Regel unverändert wie in Runde 9 (k = 10).

**Woran es liegt (Nachtrag aus der Probe auf 2025–2026):** Die Rendite je Trade ist stark schief. Ø netto +10 %,
Median nur +1,6 %: Wenige große Gewinner tragen den Schnitt. Mit 3 Plätzen und zufälliger Auswahl landet man meist
beim Median-Trade, deshalb verliert das Depot gegen den ETF, obwohl der Schnitt je Trade vorn liegt. Das ist kein
Fehler des Vorwärtstests, sondern die Eigenschaft der Regel.

**Prüfung (vorab):** erste Auswertung am 7. 12. 2027, zweite am 5. 12. 2028, jeweils frühestens ab 30 beendeten
Trades. „Hält“ nur, wenn alle drei Punkte gelten: (1) Depot (1.600 €, 3 Plätze, Median von 50 Läufen) nach Kosten
und Steuern über dem Welt-ETF, (2) je Trade im Schnitt in Euro vor dem ETF im selben Zeitraum, (3) dieser Vorsprung
mit t ≥ 2. Vor der ersten Auswertung zeigt die App „zu früh“. Auch wenn die Regel hält, wird sie erst nach der
zweiten Auswertung Kaufsignal.

```
python -m find_stocks.trendfolge lauf        # nachspielen und auswerten (läuft sonst im Tageslauf)
python -m find_stocks.trendfolge             # nur Auswertung anzeigen
```

**Korrektur der Messung (24. 12. 2026, Noahs Entscheid, vor der ersten Auswertung).** Regel, Kriterien und Termine
oben gelten unverändert. Korrigiert ist nur die Rechnung:

1. **Aktiensplit:** Yahoo rechnet nach einem Split die ganze Kursreihe um, der eingefrorene Kaufkurs blieb auf dem alten
   Stand. Aus +341 % wurden im Test nach einem 10:1-Split −56 %. Weicht die gespeicherte Eröffnung des Kauftags jetzt
   mehr als 2 % vom notierten Kaufkurs ab (Split, Sonderdividende), zählt die Rendite innerhalb der neuen Reihe.
   Kleinere Korrekturen der Eröffnung ändern weiter nichts. Betroffene Aktien nennt jeder Lauf (`kursbasis_geaendert`).
2. **Signal nach dem Split verschwunden** (z. B. Kurs jetzt unter dem Mindestkurs von 2): Der gekaufte Trade läuft nach
   der Regel weiter. Vorher blieb er mit altem Ergebnis offen.
3. **Offene Trades** zählen im Depot (Punkt 1 des Kriteriums) mit dem letzten Kurs. Vorher fehlten sie dort ganz. Bei rund
   230 Handelstagen Laufzeit hätte das Depot zur ersten Auswertung vor allem die ausgestoppten Verlierer gesehen.
4. **Laufzeit im Depot** auf den Tag genau statt auf 0,1 Jahre gerundet.

Das Protokoll wird bei jedem Lauf neu durchgerechnet, frühere Zwischenstände korrigieren sich damit von selbst.
Bekannt und bewusst **nicht** geändert: Kriterium (3) nimmt das t je Trade. Trades überlappen sich stark, deshalb
erreicht t ≥ 2 auch der Zufall deutlich öfter als in 5 % der Fälle. Das Urteil „hält“ steht darum nie allein auf
diesem Punkt.

# Runde 11: Bullen-/Bärenfilter je Sektor und Land, Makrodaten als Risiko-Ampel (festgelegt 8. 12. 2026, vor dem ersten Lauf)

**Anlass:** Seit dem 2. 12. sind Noahs drei Käufe mit dem US-Markt gefallen. Noah fragt, ob man sich gegen
marktweite Rückgänge schützen kann: Long nur, wenn Sektor oder Land im Aufwärtstrend sind, Short nur im Abwärtstrend,
und ob echte Wirtschaftsdaten (Zinskurve, Kreditaufschläge, Arbeitsmarkt, Inflation) helfen. **Hauptziel ist ein
kleinerer größter Rückgang ohne deutlich schlechtere Rendite**, nicht mehr Rendite.

**Was es schon gibt:** Runde 4: Marktampel (Index über MA200), Marktbreite und absolutes Index-Momentum als
Kaufsperre fielen für us+de durch (zu spät, Fehlsignale nach schnellen Erholungen). Runde 5: Sektor-/Länder-Rotation
mit ETFs, nur Top-3-US-Sektoren teilweise. Shorts erzeugt die App heute schon nur, wenn der Index des Markts unter
seiner 200-Tage-Linie liegt.

**Gegenargumente vorab:** Trendfilter auf Monatsbasis kosten in Märkten mit schnellen Erholungen (2020, 2023) mehr
als sie bei langen Bärenmärkten sparen; seit 2012 gab es nur zwei kurze Bärenmärkte. Die Zinskurve kündigt
Rezessionen 6 bis 24 Monate vorher an, oft viel zu früh für den Aktienmarkt (2019 invertiert, Absturz erst durch
Corona; 2022 invertiert, danach Hausse). Makrodaten werden spät veröffentlicht und teils nachträglich revidiert.

## Teil A: Makro-Ampel auf den Gesamtmarkt (lange Historie mit drei großen Bärenmärkten)

**Daten:** S&P 500 Total Return (^SP500TR) und S&P 500 Kursindex (^GSPC) von Yahoo, in USD. FRED: Zinskurve
10 Jahre − 3 Monate (T10Y3M, täglich), Kreditaufschlag Moody's Baa − 10 Jahre (BAA10Y, täglich; die
Hochzins-Aufschläge von ICE gibt es bei FRED nur noch für 3 Jahre), Sahm-Regel in Echtzeit (SAHMREALTIME, aus den
damals bekannten Daten berechnet), Arbeitslosenquote (UNRATE), Verbraucherpreise (CPIAUCSL), 3-Monats-T-Bill
(TB3MS) als Zins für Bargeld. Einkaufsmanagerindex (ISM) gibt es nicht frei mit Historie, er fehlt deshalb.

**Zeitpunktgenau:** Tagesreihen mit dem Wert des Vortags. Arbeitsmarktzahlen eines Monats erst ab dem 10. Tag des
Folgemonats, Inflation ab dem 20. Tag des Folgemonats. UNRATE und CPI sind der heutige Datenstand (Revisionen sind
bei beiden klein); die Sahm-Reihe ist echt zeitpunktgenau.

**Regeln** („Risiko aus“ heißt: ganz in Bargeld, sonst ganz im Index):

| Regel | Risiko aus, wenn |
|---|---|
| T0_trend | S&P 500 unter seiner 200-Tage-Linie (Vergleich: reine Kursregel ohne Makro) |
| M1_zinskurve | Zinskurve 10J − 3M unter 0 (invertiert) |
| M2_kredit | Baa-Aufschlag mehr als 0,5 Prozentpunkte über seinem Schnitt der letzten 252 Handelstage |
| M3_arbeitsmarkt | Sahm-Regel in Echtzeit ≥ 0,5 |
| M4_inflation | Inflation zum Vorjahr ≥ 4 % und höher als 6 Monate zuvor |
| M5_wachstum_trend | Arbeitslosenquote über ihrem 12-Monats-Schnitt **und** S&P 500 unter der 200-Tage-Linie |
| M6_ampel | mindestens 2 von 4: M1, M2, M3, T0 |

**Rahmen:** Entscheidung einmal im Monat, Wechsel zum Schlusskurs des nächsten Handelstags. 20 Läufe, die sich nur
im Entscheidungstag unterscheiden (1. bis 20. Handelstag des Monats), Median. Kosten 0,2 % je Wechsel (Gebühr und
Spread). Bargeld verzinst mit dem T-Bill-Satz. Steuer: 26,375 % × 70 % (Teilfreistellung) auf realisierte Gewinne bei
jedem Verkauf mit Verlusttopf, Zinsen 26,375 %; Kaufen und Halten zahlt erst beim Verkauf am Ende (Steuerstundung).
Zeitraum 1990–11/2026, Hälften 1990–2007 und 2008–2026. Maßstab: Kaufen und Halten desselben Index.

**Erfolgskriterium** (alle Punkte, Median der 20 Läufe):
1. größter Rückgang 1990–2026 mindestens 10 Prozentpunkte kleiner als bei Kaufen und Halten,
2. Rendite nach Kosten und Steuern 1990–2026 höchstens 1,0 Prozentpunkte pro Jahr unter Kaufen und Halten,
3. in **beiden** Hälften kleinerer größter Rückgang als Kaufen und Halten und Rendite höchstens 2 Prozentpunkte darunter.

## Teil B: Bullenfilter für die Kaufsignale (Einzelaktien)

**Regeln** (Standardregel momentum_trend long, Mittel-Horizont, unverändert; Kaufsperre heißt: keine neuen Käufe):

| Variante | Regel |
|---|---|
| B1_sektor_bulle | Kauf nur, wenn der Sektor der Aktie im eigenen Markt über seiner 200-Tage-Linie liegt. Sektorindex = gleichgewichteter Index aller Aktien des Markts aus diesem Sektor (Tagesrenditen auf ±50 % begrenzt, mindestens 5 Aktien, sonst keine Sperre). |
| B2_land_bulle | Kauf nur, wenn der Index des eigenen Markts über seiner 200-Tage-Linie liegt (R1 aus Runde 4, jetzt für alle 11 Märkte) |
| B3_makro | Kauf nur bei „Risiko an“ nach der besten in Teil A bestandenen Makro-Regel, sonst nach M6_ampel (US-Makrodaten für alle Märkte), täglich mit denselben Veröffentlichungsfristen |
| B4_sektor_und_land | B1 und B2 zusammen |
| B5_sektor_ausstieg | B1, und zusätzlich wird eine offene Position verkauft, sobald ihr Sektorindex unter seiner 200-Tage-Linie schließt (Schlusskurs des nächsten Handelstags) |

**Rahmen:** wie Runde 9 (11 Märkte, heutige Indexlisten, Kurse ab 12/2006, TR Bestpreis, Spread nach Umsatz in Euro,
Depot 1.600 € Start, 3 Plätze, ganze Stücke, Euro, Abgeltungsteuer mit Freibetrag und Verlusttopf, 200 Läufe).
Test ab 2012, Hälften 2012–2018 und 2019–2026. Bewertet wird das Depot „alle Märkte zusammen“, so wie die App die
Signale zeigt; us und de werden zusätzlich gezeigt.

**Erfolgskriterium** (alle Punkte, Depot „alle Märkte“, Median der Läufe):
1. größter Rückgang 2012–2026 mindestens 5 Prozentpunkte kleiner als ohne Filter (basis),
2. Rendite nach Steuern 2012–2026 höchstens 1 Prozentpunkt pro Jahr unter basis und höchstens 1 Prozentpunkt unter
   dem Welt-ETF,
3. in **beiden** Hälften kleinerer Rückgang als basis und Rendite höchstens 2 Prozentpunkte unter basis.

## Teil C: Bärenfilter für die Short-Signale

Short-Setup momentum_down (Composite-Rang ≤ 10 %, Kurs unter MA200, Mittel-Horizont), mit Gebühren, Spread und
den geschätzten Finanzierungskosten eines Turbo-Puts wie im Backtest (`fees.knockout_cost_pct`). Der Schutz vor
Momentum-Crash (`rebound`) bleibt außen vor.

| Variante | Short nur, wenn |
|---|---|
| C0_markt_baer | der Index des Markts unter seiner 200-Tage-Linie liegt (heutige App-Regel) |
| C1_sektor_baer | der Sektorindex (wie B1) unter seiner 200-Tage-Linie liegt, egal wo der Markt steht |
| C2_markt_und_sektor | beides |

**Erfolgskriterium je Variante**, Trades ab 2012 über alle Märkte: Ø netto je Trade > 0 in **beiden** Hälften und
2012–2026 mit t ≥ 2. C1 oder C2 ersetzen C0 nur, wenn sie das erfüllen **und** je Trade besser sind als C0
(Welch-t ≥ 2).

**Folge (vorab):** Was besteht, kommt in die Signale (Kaufsperre, Verkaufshinweis oder Short-Filter) und wird hier
mit Datum eingetragen. Was nicht besteht, kommt höchstens als Anzeige ohne Wirkung in die App, klar als „nicht
bestanden“ gekennzeichnet.

**Versuchszähler:** 7 (Teil A) + 5 (Teil B) + 3 (Teil C) = 15 Prüfungen. Bei 15 Prüfungen ist ein knappes Bestehen
auch per Zufall möglich; das wird im Urteil berücksichtigt.

**Bekannte Grenzen:** Teil A nur USA (die langen Makroreihen gibt es frei nur für die USA). Teil B und C mit heutigen
Indexlisten (Überlebens-Verzerrung, gilt für Filter und basis gleich; bei Shorts ungünstig, weil Pleitewerte fehlen).

```
python -m find_stocks.runde11 makro                 # Teil A
python -m find_stocks.runde11 aktien --db KOPIE.db  # Teil B und C
```

**Nachtrag vor der Echtzeit-Prüfung (8. 12. 2026, nach dem Lauf von Teil A, vor der Prüfung):** Eine Regel, die in
Teil A besteht und die Arbeitslosenquote nutzt, gilt nur dann als bestanden, wenn sie das Kriterium auch mit den
damals veröffentlichten Werten besteht (ALFRED-Stand vom 10. jedes Monats statt heutigem Datenstand). Das ist eine
Prüfung der Datenqualität, keine neue Variante.

**Lauf Runde 11, 8. 12. 2026.** Teil A: FRED-Reihen und Yahoo-Indizes vom 8. 12. 2026, ALFRED-Stände der
Arbeitslosenquote vom 10. jedes Monats 1989–2026 (455 Abrufe). Teil B und C: Kopie der Datenbank aus Runde 9
(2.937 Kursreihen ab 12/2006), 11 Märkte, 200 Depot-Läufe; die Basis trifft Runde 9 genau (11,2 % pro Jahr,
Rückgang −39 %).

**Teil A**, S&P 500 Total Return in USD nach Kosten und Steuern, Median der 20 Entscheidungstage:

| Regel | 1990–2026 | Rückgang | 1990–2007 | Rückgang | 2008–2026 | Rückgang | Risiko aus | Wechsel/Jahr | Urteil |
|---|---|---|---|---|---|---|---|---|---|
| Kaufen und Halten | 10,1 % | −55 % | 9,4 % | −47 % | 9,9 % | −52 % | | | |
| T0_trend | 7,2 % | −31 % | 6,9 % | −24 % | 7,5 % | −31 % | 24 % | 1,5 | nein (Rendite) |
| M1_zinskurve | 8,1 % | −57 % | 9,0 % | −48 % | 7,3 % | −52 % | 12 % | 0,4 | nein |
| M2_kredit | 7,8 % | −59 % | 6,5 % | −59 % | 9,1 % | −34 % | 7 % | 0,6 | nein |
| M3_arbeitsmarkt (Sahm) | 8,6 % | −37 % | 9,1 % | −37 % | 8,2 % | −34 % | 19 % | 0,3 | nein (Rendite −1,5) |
| M4_inflation | 9,8 % | −47 % | 7,5 % | −47 % | 12,3 % | −34 % | 10 % | 0,6 | nein (Rückgang) |
| **M5_wachstum_trend** | **9,1 %** | **−35 %** | **8,8 %** | **−27 %** | **9,9 %** | **−35 %** | 14 % | 0,8 | **bestanden** |
| M6_ampel | 8,4 % | −34 % | 8,7 % | −30 % | 8,3 % | −34 % | 14 % | 0,9 | nein (Rendite −1,6) |

Echtzeit-Prüfung M5 (ALFRED, damals veröffentlichte Arbeitslosenquote): 9,4 % / −35 %, 1990–2007 9,6 % / −27 %,
2008–2026 9,5 % / −35 %, **besteht ebenfalls**.

Nachgerechnet, nicht Teil des Kriteriums (wo kommt der Vorteil her?):

| M5 gegen Kaufen und Halten | Rendite K&H | Rendite M5 | Rückgang K&H | Rückgang M5 |
|---|---|---|---|---|
| S&P 500, 2016–2026 (nach Veröffentlichung der Regel) | 12,7 % | 8,9 % | −34 % | −34 % |
| S&P 500, Jahr 2020 | 13,9 % | 5,1 % | −34 % | −34 % |
| Welt-ETF in Euro, 2008–2026 | 8,3 % | 8,3 % | −44 % | −33 % |
| Welt-ETF in Euro, 2016–2026 | 10,1 % | 7,5 % | −33 % | −33 % |

**Urteil Teil A:** Eine von 7 Regeln besteht, „Wachstum + Trend“ (M5): Risiko aus nur, wenn die Arbeitslosigkeit
steigt **und** der Index unter seiner 200-Tage-Linie liegt. Sie halbiert fast den größten Rückgang (−35 % statt
−55 %) und kostet 0,6 bis 0,9 Prozentpunkte pro Jahr, mit echten Echtzeitdaten. Die doppelte Bedingung ist der
Grund: Die reine Kursregel (T0) springt bei jedem Rücksetzer raus und kostet 3 Punkte pro Jahr; der Arbeitsmarkt
allein (M3) kommt zu spät zurück. Aber: Der ganze Schutz stammt aus zwei langen Rezessions-Bärenmärkten
(2000–2002, 2008). In schnellen Crashs ohne vorherigen Arbeitsmarkt-Einbruch (2020, 2022) schützt sie nicht, 2020
ging sie erst im April nach dem Tief raus und kostete Rendite; seit 2016 lag sie 3 bis 4 Punkte pro Jahr hinter Kaufen und
Halten. Zinskurve und Kreditaufschlag allein schützen gar nicht (Rückgang gleich oder größer). Bei 7 Versuchen ist
ein Treffer auch per Zufall möglich, die Regel ist aber seit 2016 veröffentlicht und nicht hier gefunden.

**Teil B**, Depot „alle Märkte“ nach Kosten und Steuern (Median, in Klammern Anteil der Läufe über dem ETF),
Welt-ETF 11,5 / 10,6 / 13,3 %, Rückgang −19 %:

| Variante | 2012–2026 | Rückgang | 2012–2018 | Rückgang | 2019–2026 | Rückgang | Urteil |
|---|---|---|---|---|---|---|---|
| basis | 11,2 (48 %) | −39 % | 12,2 | −23 % | 14,7 | −34 % | |
| B1_sektor_bulle | 10,2 (37 %) | −33 % | 11,5 | −24 % | 12,0 | −27 % | nein (Rendite, 1. Hälfte) |
| B2_land_bulle | 10,3 (38 %) | −35 % | 9,9 | −23 % | 13,3 | −31 % | nein |
| B3_makro (M5, Echtzeit) | 10,6 (42 %) | −38 % | 13,5 | −23 % | 11,4 | −36 % | nein |
| B4_sektor_und_land | 7,4 (12 %) | −39 % | 8,7 | −23 % | 8,7 | −32 % | nein |
| B5_sektor_ausstieg | 10,0 (31 %) | −30 % | 9,2 | −23 % | 10,8 | −29 % | nein (Rendite −1,2, 1. Hälfte) |

Je Trade ändert kein Kauffilter das Alpha (B1, B2, B4 je +1,4 % gegen +1,3 % basis, t 7); B5 macht es negativ
(−0,4 %, t −2,6), weil der Sektor-Ausstieg Gewinner vor der Erholung verkauft. Sperre ab 2012: Sektor 17–28 % der
Aktien-Tage, Markt 14–44 % der Handelstage. Japan und Asien haben in der Datenbank keine Sektoren, dort sperrt B1 nie.

**Urteil Teil B:** Keine Variante besteht. B1 (Sektor) und B5 (Sektor-Ausstieg) verkleinern den Rückgang über den
ganzen Zeitraum um 6 bis 9 Punkte, kosten aber 1,0 bis 1,2 Punkte pro Jahr und in der ersten Hälfte keinen
kleineren Rückgang. Der Länderfilter (= R1 aus Runde 4) scheitert jetzt auch über 11 Märkte. Die Makro-Ampel hilft
den Einzelaktien nicht: Seit 2012 stand sie nur in einzelnen Monaten auf „aus“ (1/2019, 4/2020, 12/2022, 10/2023, 3–4/2025, 3/2026), jeweils erst nach dem Rückgang.

**Teil C**, Shorts momentum_down über alle Märkte, je Trade nach Kosten inkl. Turbo-Finanzierung:

| Variante | Trades ab 2012 | netto je Trade | t | Alpha | Treffer | 2012–2018 | 2019–2026 | Urteil |
|---|---|---|---|---|---|---|---|---|
| C0_markt_baer (heutige Regel) | 7.150 | −8,3 % | −35 | −4,0 % | 24 % | −8,0 % | −8,5 % | nein |
| C1_sektor_baer | 5.669 | −8,6 % | −29 | −4,2 % | 24 % | −7,8 % | −9,0 % | nein (Welch-t −0,8) |
| C2_markt_und_sektor | 4.393 | −9,8 % | −31 | −4,9 % | 23 % | −8,6 % | −10,4 % | nein (Welch-t −3,8) |

**Urteil Teil C:** Kein Bärenfilter macht die Shorts profitabel, der Sektorfilter macht sie eher schlechter. Wichtiger
Befund nebenbei: Schon die heutige Short-Regel verliert in diesem Test je Trade deutlich, in beiden Hälften (die
Aktien steigen nach dem Signal im Schnitt weiter mit dem Markt, drei von vier Trades enden im Minus). Die heutigen
Indexlisten benachteiligen Shorts (Pleitewerte fehlen), das erklärt aber kaum −8 % je Trade. Die Short-Signale
sollten als „nicht belegt“ gelten, bis ein eigener Test mit zeitpunktgenauer Liste etwas anderes zeigt.

**Folge (laut Vorab-Karte):** In die Kauf- und Short-Signale kommt **nichts**. Die bestandene Makro-Regel M5 kommt
als **Makro-Ampel** auf die Startseite (Hinweis für den ETF-Kern, kein automatischer Verkauf, mit der Einschränkung
oben) und meldet einen Wechsel als Hinweis (`find_stocks/makro_ampel.py`). Nebenbei gefunden: FRED bricht Anfragen
mit dem eigenen User-Agent der App ab, deshalb fehlten in der echten Datenbank seit Langem die Hochzins-Spreads;
die App fragt FRED jetzt ohne eigenen User-Agent.

```
python -m find_stocks.runde11 makro [--echtzeit] --cache ORDNER
python -m find_stocks.runde11 aktien --db KOPIE.db --nur B1_sektor_bulle … [--echtzeit --makro-regel M5_wachstum_trend]
```

**Nachtrag 8. 12. 2026 (mit Noah abgestimmt):** Das Short-Setup momentum_down heißt in der App jetzt „nicht belegt“
(rot, in allen 11 Märkten, `config/signal_evidence.yaml`), statt „belegt“. Die Zins-/Kredit-Vorsicht in den
Positionslimits (`limits.py`) bleibt, trägt aber den Hinweis, dass sie nicht getestet ist.

# Runde 12: China, Indien, Südkorea, Taiwan (8. 12. 2026)

**Frage:** Wie belastbar ist die Standardregel (momentum_trend long, Mittel-Horizont, unverändert) in den vier neuen
Märkten? Skala, Rahmen, Kosten, Welt-ETF und 200 Depot-Läufe **unverändert wie Runde 9** (vorab festgelegt, nichts
angepasst). Versuchszähler: 5 weitere Einstufungen (cn, in, kr, tw, dazu asien neu, weil die H-Aktien aus dem Hang
Seng jetzt zu China zählen).

**Märkte (markets.py):**
- `cn` China: Hang Seng China Enterprises (50 Werte, Hongkong-Listings: H-Aktien, Red Chips, Kaiman-Firmen wie
  Tencent und Alibaba), Vergleich ^HSCE. Steht vor `asien`, damit die 40 HSCEI-Werte im Hang Seng zu China zählen;
  `asien` hat danach 75 Werte (übriges Hongkong plus Singapur). Chinesische ADRs in den USA sind nicht eigens
  aufgenommen: die großen sind fast alle zusätzlich in Hongkong gelistet (PDD steht im Nasdaq-100).
- `in` Indien: Nifty 50 + Nifty Next 50 (100 Werte, NSE, INR), Vergleich ^NSEI.
- `kr` Südkorea: KOSPI 200 (200 Werte, KRW), Vergleich ^KS11 (KOSPI; ^KS200 hat bei Yahoo keine Historie).
- `tw` Taiwan: Taiwan 50 (50 Werte, Liste von zh.wikipedia, englische Namen von Yahoo), Vergleich ^TWII.

**Datenqualität (Kopie der Datenbank, 20 Jahre Yahoo):** alle 400 neuen Werte haben Kurse, ab 2011 rund drei
Viertel. Nach der üblichen Bereinigung (`data.clean_prices`) bleiben 26 Tagessprünge über 50 %, fast alle vor 2011
oder echte Ereignisse (Abspaltungen bei HD Hyundai 2017, Vedanta-Aufspaltung 04/2026, Börsengang Midea HK 10/2024).
Auffällig sind nur koreanische Reihen 2006–2008 (LG Uplus, Taihan Cable: mehrfach hin und her springende Kurse);
sie betreffen den Testzeitraum ab 2012 nicht. Singapurer REITs haben viele unveränderte Tage (geringe Tick-Größe),
das ist kein Fehler.

**Trade Republic (TR-Liste 12/2026, 14.812 ISINs):** keine einzige indische (INE), koreanische (KR) oder taiwanische
(TW) ISIN. Diese 350 Werte stehen jetzt als „nicht handelbar“ in tr_stocks.json (statt „ungeprüft“) und fehlen im
TR-Profil. China: 45 von 50 handelbar (Namensabgleich plus 4 von Hand geprüfte Namen). Nicht bei TR: China Mobile,
CNOOC, SMIC (US-Sanktionsliste), CG Services, China Feihe.

**Ergebnis (Alpha je Trade gegen den eigenen Index, netto; Depot nach Steuern, Median, Anteil der Läufe über dem
Welt-ETF 11,4–11,5 %):**

| Markt | Trades | Alpha 2012–2026 (t) | 2012–2018 | 2019–2026 | Depot % p. a. | 2012–2018 | 2019–2026 | Rückgang | Etikett |
|---|---|---|---|---|---|---|---|---|---|
| cn | 304 | +7,38 (4,3) | +8,01 | +6,92 | 17,0 (100 %) | 16,8 | 17,9 | −35 % | schwach |
| asien (neu) | 369 | +4,81 (3,6) | +0,45 | +7,97 | 9,2 (8 %) | 6,2 | 18,9 | −32 % | schwach |
| in | 606 | +4,28 (2,3) | +0,42 | +6,64 | 10,1 (26 %) | 3,5 | 17,0 | −40 % | schwach |
| kr | 936 | −0,64 (−0,4) | +1,14 | −1,81 | 10,1 (26 %) | −0,9 | 19,0 | −46 % | nicht belegt |
| tw | 306 | +4,30 (2,6) | +5,32 | +3,46 | 14,7 (100 %) | 11,1 | 20,3 | −20 % | belastbar |

**Urteil:** Taiwan besteht als erster Markt überhaupt alle vier Punkte der Skala und bekommt nach der Regel das
Etikett **belastbar**. Ehrlich gelesen ist das schwächer, als es klingt: (1) Die Liste sind die heutigen 50 größten
Werte Taiwans; bei so wenigen Werten wirkt die Überlebens-Verzerrung besonders stark (Runde 3: in den USA verschwand
damit der Großteil des Alphas). (2) 2019–2026 ist das Alpha je Trade nicht mehr signifikant (t 1,2). (3) Bei Trade
Republic ist keine taiwanische Aktie handelbar. Die App schreibt das an jedes Taiwan-Signal. China verdient je Trade
klar mehr als der eigene Index und liegt im Depot in allen Läufen über dem ETF, scheitert aber am Rückgang (−35 %
statt höchstens −24 %): schwach. Indien und das neue Asien: Alpha nur in der zweiten Hälfte nennenswert, Depot
unter dem ETF: schwach. Südkorea: kein Alpha, nicht belegt. Shorts gibt es in den neuen Märkten nicht (long_only,
Etikett momentum_down „nicht belegt“ wie überall).

```
python -m find_stocks.runde7 laden --markt cn asien in kr tw --db KOPIE.db
python -m find_stocks.runde9 --db KOPIE.db --markt cn asien in kr tw --regel standard
python -m find_stocks.tr_universe abgleich --liste tr_liste.txt --markt cn in kr tw

# Runde 13: VIX-Positionsgröße und ICT-Muster aus dem alten Scanner v82 (festgelegt 8. 12. 2026, vor dem ersten Lauf)

**Anlass:** Noah hat den alten Scanner v82 (Repo stock-scanner, Branch v82-archiv) geprüft haben wollen. Fast alles
dort gibt es in find-stocks schon. Ungetestet sind zwei Ideen: die Positionsgröße nach dem VIX und die
„ICT“-Chartmuster (Fair Value Gap, Order Block, Liquidity Sweep, Break of Structure), die v82 als Bonus in seinen
Score rechnet. Noah wollte beide nach dem üblichen Protokoll getestet haben.

**Gegenargumente vorab:** Zu ICT-Mustern gibt es keine Studien; es sind Regeln aus dem Daytrading-Umfeld, die
für Tageskerzen und Haltedauern von Monaten nicht gedacht sind. Runde 8/8b zeigte, dass kurzfristige Einstiege nach
Kosten nichts verdienen. Ein hoher VIX fällt meist mit dem Ende eines Rückgangs zusammen; wer dann weniger kauft,
verpasst oft die Erholung (wie die Kaufsperren in Runde 4 und 11).

## Teil A: VIX steuert Kauf und Positionsgröße (Standardregel unverändert)

VIX = Schlusskurs von ^VIX am Signaltag (US-Angstindex, für alle Märkte), Regeln genau wie in v82
(`sc_market.get_vix_risiko_scaler`, `get_marktregime`):

| Variante | Regel |
|---|---|
| V1_vix_sperre | keine neuen Käufe, wenn VIX > 35 |
| V2_vix_skala | Positionsgröße = Platzgröße × Faktor: VIX < 15 → 1,2; 15–25 → 1,0; 25–35 linear von 1,0 auf 0,7; ab 35 → 0,4 (höchstens das freie Bargeld) |

**Erfolgskriterium** (Depot „alle Märkte“, Median der Läufe), bestanden auf einem der beiden Wege:
- **Risiko-Weg** (wie Runde 11 Teil B): größter Rückgang 2012–2026 mindestens 5 Punkte kleiner als basis, Rendite
  höchstens 1 Punkt pro Jahr unter basis und höchstens 1 Punkt unter dem Welt-ETF, in beiden Hälften kleinerer
  Rückgang als basis und Rendite höchstens 2 Punkte unter basis.
- **Rendite-Weg** (wie Runde 4): Rendite nach Steuern 2012–2026 über basis und über dem ETF, ETF in ≥ 60 % der
  Läufe geschlagen, in beiden Hälften über dem ETF.

## Teil B: ICT-Muster als eigene Kaufregel

Muster genau wie in v82 (`sc_scoring.py`), auf Tageskerzen, nur mit Daten bis zum Signaltag:
- Bullisches Fair Value Gap: Tief von Kerze 3 über dem Hoch von Kerze 1; Lücke = Hoch 1 bis Tief 3; Kerze 3 in den
  letzten 18 Tagen. „In der Lücke“: Schlusskurs zwischen beiden Grenzen.
- Bullischer Order Block: rote Kerze (Schluss < Eröffnung), danach steigt der Schluss von Tag +1 bis Tag +3 um mehr als
  1,5 %; Zone = Schluss bis Eröffnung der roten Kerze, rote Kerze 3 bis 49 Tage zurück. „Am Order Block“: Schluss in
  der Zone.
- Bullischer Liquidity Sweep: Tagestief unter dem tiefsten Tief der 20 Tage davor, Schluss darüber, gestern oder
  vorgestern (v82 wertet den heutigen Tag nicht).
- Break of Structure: Schluss über dem höchsten Hoch der 20 Tage davor.
- ICT-Score wie v82: ±2 Fair Value Gap, ±2 Order Block, ±1 Sweep, ±1 Break of Structure (bärische Muster spiegelbildlich).

| Variante | Kaufsignal (jeweils zusätzlich Kurs über MA200, Kurs ≥ 2, Ø Umsatz wie im Scan) |
|---|---|
| I1_fvg | Schluss heute in einer bullischen Lücke, gestern nicht |
| I2_order_block | Schluss heute an einem bullischen Order Block, gestern nicht |
| I3_sweep | bullischer Liquidity Sweep am Signaltag (Schluss zurück über dem alten Tief) |
| I4_ict_score | ICT-Score heute ≥ 3, gestern < 3 |

Kauf zur Eröffnung am nächsten Tag (mit der Lückenregel des Scans), Ausstieg mit den unveränderten Regeln des
Mittel-Horizonts (Notfall-Stop 4 × ATR22, Halteband Composite-Rang ≥ 60 %, höchstens 252 Tage), ein Trade je Aktie
gleichzeitig.

**Erfolgskriterium** je Variante, alle Märkte zusammen: die Skala „belastbar“ aus Runde 9 (≥ 100 Trades ab 2012,
Alpha je Trade gegen den eigenen Index in beiden Hälften > 0 und 2012–2026 t ≥ 2, Depot nach Steuern über dem ETF
ganz und in beiden Hälften, ETF in ≥ 60 % der Läufe geschlagen, Rückgang höchstens 5 Punkte tiefer als beim ETF).

## Teil C: ICT-Score als Filter der Standardregel

| Variante | Regel |
|---|---|
| C1_ict_filter | Standardsignal nur, wenn der ICT-Score am Signaltag > 0 ist (so wirkt der Bonus in v82) |

**Erfolgskriterium:** wie Runde 4 (Rendite-Weg oben): über basis und ETF 2012–2026, ≥ 60 % der Läufe, beide
Hälften über dem ETF.

**Rahmen (alle Teile):** wie Runde 11 Teil B (11 Märkte, heutige Indexlisten, Kurse ab 12/2006, TR Bestpreis,
Spread nach Umsatz in Euro, Depot 1.600 € Start, 3 Plätze, ganze Stücke, Euro, Abgeltungsteuer mit Freibetrag und
Verlusttopf, 200 Läufe mit zufälliger Auswahl). Test ab 2012, Hälften 2012–2018 und 2019–2026. Datenbank: Kopie aus
Runde 7/9 (`.find_stocks_demo/runde7/home/find_stocks.db`, Kurse bis 4. 12. 2026). Kontrolle: basis muss Runde 11
treffen (11,2 % pro Jahr, Rückgang −39 %).

**Folge (vorab):** Was besteht, kommt in die App (V1/V2 in die Positionsgröße, I-Regeln als Kaufsignal mit Etikett,
C1 als Filter). Was nicht besteht, kommt nicht in die App.

**Versuchszähler:** 2 (A, je zwei Wege) + 4 (B) + 1 (C) = 7 Varianten.

```
python -m find_stocks.runde13 --db KOPIE.db [--nur V1_vix_sperre …] [--laeufe 200]
```

**Lauf Runde 13, 8. 12. 2026.** Datenbank-Kopie aus Runde 7 (`.find_stocks_demo/runde7/home/find_stocks.db`, Kurse
bis 4. 12. 2026; die Kopie aus Runde 9 liegt nicht mehr auf dem Mac), 2.800 Aktien in 11 Märkten, 200 Depot-Läufe,
Lauf in der Cloud in vier Teilen (`--nur …`), jeder Teil mit derselben basis. Vorab geprüft: Die ICT-Muster
liefern Tag für Tag denselben Score wie `score_ict` aus v82 (400 Testtage, keine Abweichung).

**Kontrolle nicht getroffen:** basis liegt hier im Depot bei 9,8 % pro Jahr (Runde 11: 11,2 %), Rückgang −40 %
(−39 %); je Trade gleich (Alpha +1,31 %, t 6,6). Grund ist die andere Datenbank-Kopie (2.800 statt 2.783 Aktien,
andere Kursstände). Alle Urteile unten vergleichen gepaart mit der basis auf denselben Daten; dass schon 17 Aktien
mehr das Depot der basis um 1,4 Punkte verschieben, zeigt, wie stark das Depot mit 3 Plätzen vom Zufall abhängt.

Depot „alle Märkte“ nach Kosten und Steuern (Median, in Klammern Anteil der Läufe über dem ETF), Welt-ETF 11,7 /
10,6 / 13,5 %, Rückgang ETF −19 %; je Trade: Alpha netto gegen den eigenen Index des Markts:

| Variante | 2012–2026 | Rückgang | 2012–2018 | 2019–2026 | Rückgang 2019–2026 | Trades | Alpha je Trade (t) | Urteil |
|---|---|---|---|---|---|---|---|---|
| basis | 9,8 (28 %) | −40 % | 12,6 | 11,1 | −35 % | 15.517 | +1,31 % (6,6) | |
| V1_vix_sperre | 9,6 (29 %) | −39 % | 13,4 | 10,6 | −34 % | 15.459 | +1,31 % (6,7) | nein |
| V2_vix_skala | 8,8 (23 %) | −39 % | 12,8 | 10,0 | −33 % | 15.517 | +1,31 % (6,6) | nein |
| I1_fvg | 6,1 (12 %) | −48 % | 7,4 | 5,3 | −44 % | 100.427 | +0,24 % (5,0) | nein (schwach) |
| I2_order_block | 8,1 (20 %) | −43 % | 8,4 | 8,0 | −40 % | 94.909 | +0,29 % (5,7) | nein (schwach) |
| I3_sweep | 8,5 (30 %) | −41 % | 9,3 | 6,2 | −37 % | 48.844 | +0,49 % (6,6) | nein (schwach) |
| I4_ict_score | 10,8 (40 %) | −39 % | 10,0 | 12,9 | −38 % | 47.431 | +0,40 % (5,2) | nein (schwach) |
| C1_ict_filter | 11,7 (50 %) | −42 % | 12,9 | 11,2 | −44 % | 13.827 | +1,17 % (5,6) | nein |

**Urteil Teil A (VIX):** Beide fallen durch. Die Sperre ab VIX 35 greift ab 2012 nur an 1,7 % der Tage und ändert
fast nichts. Die Skala kostet 1 Punkt pro Jahr und verkleinert den Rückgang um 1 Punkt: Sie kauft nach einem
Einbruch, wenn die Kurse günstig sind, kleiner und in ruhigen Phasen (VIX unter 15) größer.

**Urteil Teil B (ICT als eigene Regel):** Alle vier sind nur „schwach“: Sie verdienen je Trade etwas mehr als der
eigene Index (+0,2 bis +0,5 %, ein Drittel bis ein Sechstel der Standardregel), aber im Depot schlagen sie weder den
ETF noch die basis, und der Rückgang ist gleich oder größer. Die t-Werte sind zu hoch angegeben, weil sich bei
50.000 bis 100.000 Trades viele zeitlich überlappen. Die Muster lösen drei- bis sechsmal so viele Käufe aus wie
die Standardregel und tragen kaum Information.

**Urteil Teil C (ICT-Filter):** Fällt durch. Das Depot liegt zwar 1,9 Punkte über basis und gleichauf mit dem ETF,
aber nur in der Hälfte der Läufe vorn, in 2019–2026 unter dem ETF und mit größerem Rückgang (−42 statt −40 %). Je
Trade ist der Filter sogar etwas **schlechter** als basis (+1,17 statt +1,31 %); der Vorsprung im Depot kommt also
nicht aus besseren Trades, sondern aus dem Zufall, welche Trades die 3 Plätze bekommen.

**Folge (laut Vorab-Karte):** Nichts davon kommt in die App. v82 bleibt Archiv.

```
python -m find_stocks.runde13 --db KOPIE.db --nur V1_vix_sperre V2_vix_skala   # usw., Ergebnisse nach runde13-ergebnis/
```

# Runde 14: Maschinelles Lernen statt fester Regel (festgelegt 8. 12. 2026, vor dem ersten Lauf)

**Frage (Noah):** Liefert ein ML-Modell (Gradient Boosting auf Kurs-, Makro- und Bilanz-Merkmalen) bessere
Kaufsignale als die heutige Regel (Composite-Rang ≥ 90 %, Kurs über MA200, Halteband 60 %)?

**Erwartung vorab:** eher kein Bestehen. Gründe: Überanpassung trotz Walk-forward, und die in der Literatur
berichteten ML-Gewinne (Gu/Kelly/Xiu 2020 u. a.) stammen zum großen Teil aus kleinen, teuren Werten und gelten
vor Kosten. Die Merkmale überschneiden sich stark mit dem Composite (Momentum, Volatilität, Nähe zum Hoch).

**Gegenpartei:** wer sollte uns die Rendite überlassen? Wenn das Modell etwas findet, dann eher
Verhaltensmuster (Unterreaktion), die die Regel schon grob ausnutzt; ein Mehrwert müsste aus Wechselwirkungen
kommen (z. B. Momentum wirkt nur bei ruhigem Markt).

**Daten:** DB-Kopie aus Runde 12/13 (11 Märkte, ~3.200 Werte inkl. Screener-only, Kurse ab 12/2006), SEC-Bilanzen
zeitpunktgenau (`edgar.pit_metrics`, gültig ab Tag nach Veröffentlichung, nur US), Makro nur aus Reihen in der DB
(VIX, 10J-Zins ^TNX, 3M-Zins ^IRX, je Markt der eigene Index). FRED/Arbeitslosigkeit ist aus der Cloud nicht
erreichbar und fehlt deshalb; das ist vorab so festgelegt, nicht nachträglich.

**Merkmale (alle mit Daten bis einschließlich Schlusskurs Tag t, Kauf zur Eröffnung t+1):**
- Kurs (je Markt und Tag in Ränge 0–1 umgerechnet): Momentum 12-1, 6-1, 3 M, 1 M; Nähe zu 52W-Hoch/-Tief; RSI 14
  und 3; MACD-Histogramm/Kurs; ATR %; Volatilität 1 J und 60 T; Volumen-Verhältnis; Umsatz (log, EUR);
  Abstand zu MA50/MA200, MA50/MA200; Composite- und Momentum-Rang der heutigen Regel; Momentum 12-1 minus Index.
- Makro (roh, je Markt): Index über/unter MA200 (Abstand), Index-Momentum 12 M, Index-Volatilität 20 T,
  VIX, VIX/1-J-Median, ^TNX, ^TNX − ^IRX, Änderung ^TNX über 3 M.
- Bilanz (US, sonst leer; Rang je Markt und Tag): ROA, Bruttomarge, Bruttogewinn/Bilanzsumme, Gewinnwachstum,
  Umsatzwachstum, Verschuldung, Accruals.

**Ziel:** Rang der Überrendite gegenüber dem eigenen Index von Eröffnung t+1 bis Schluss t+64 (63 Handelstage),
je Markt und Tag 0–1. Trainingsstichprobe jeder 5. Handelstag.

**Training, strikt zeitpunktgenau:** Walk-forward, jährlich neu, wachsendes Fenster ab 2008. Modell für Testjahr J
sieht nur Stichproben, deren Ziel-Zeitraum mehr als 21 Handelstage (Embargo) vor dem 1. 1. J endet (purged).
Ein einziges, vorab festes Modell ohne Tuning: `HistGradientBoostingRegressor(learning_rate=0.05, max_iter=300,
max_leaf_nodes=31, min_samples_leaf=500, l2_regularization=1.0, random_state=0)`. Testjahre 2012–2026.

**Varianten (4 Versuche):**
- `M1_kurs`: ML-Rang aus Kurs-Merkmalen ersetzt den Composite-Rang: Kauf bei ML-Rang ≥ 90 % (je Markt und Tag)
  plus alle Grundfilter der Regel (Kurs > MA200, Mindestpreis, Mindestumsatz, Limit-Regel); Halteband ebenfalls
  über den ML-Rang (60 %, monatlich), Notfall-Stop und 252 Tage wie Mittel.
- `M2_kurs_makro`: wie M1, Merkmale Kurs + Makro.
- `M3_alles`: wie M1, Merkmale Kurs + Makro + Bilanz.
- `F1_ml_filter`: heutige Regel unverändert, aber nur Signale mit M3-Rang ≥ 50 %.

**Kosten und Steuern:** wie immer TR 1 € je Order, Spread nach Umsatz/Markt, Depot-Simulation 1.600 €, 3 Plätze,
200 Läufe mit zufälliger Auswahl, Abgeltungsteuer mit Pauschbetrag, Vergleich Welt-ETF nach Steuern.

**Bestehen (je Variante):** Skala aus Runde 9 „belastbar“ (≥ 100 Trades; Alpha je Trade gegen den eigenen Index
in beiden Hälften > 0 und t ≥ 2 gesamt; Depot nach Steuern über dem Welt-ETF gesamt und in beiden Hälften 2012–2018
und 2019–2026, in ≥ 60 % der Läufe; größter Rückgang höchstens 5 Punkte schlechter als der ETF) **und** Depot-Median
gesamt über der heutigen Regel. Ausgewiesen wird dreifach: gegen ETF nach Steuern, Alpha je Trade gegen den eigenen
Markt und größter Rückgang, jeweils gesamt und je Zeithälfte. Nur bei Bestehen wird Noah gefragt, ob etwas in die
App kommt.

**Nur zur Einordnung (kein Kriterium):** Rang-Korrelation (IC) zwischen Vorhersage und echtem Ziel je Testjahr,
und getrennt nach Umsatz-Drittel (klein/mittel/groß), um zu sehen, ob das Modell vor Kosten überhaupt etwas
findet und wo.

```
python -m find_stocks.runde14 --db KOPIE.db --sec sec_facts.csv.gz
```

**Lauf Runde 14, 8. 12. 2026.** DB-Kopie aus Runde 12/13 (11 Märkte, 3.155 Aktien mit Kursen, heutige
Indexlisten), SEC-Bilanzen für 1.540 US-Firmen. 15 Testjahre × 3 Merkmalssätze = 45 Modelle, zuletzt 1,4 Mio.
Trainingszeilen. Depot 1.600 €, 3 Plätze, 200 Läufe, nach Kosten und Steuern. Welt-ETF nach Steuern 11,7 % p. a.,
größter Rückgang −19 %.

| Variante | Trades | Alpha je Trade (t) | 2012–2018 | 2019–2026 | Depot % p. a. (über ETF) | 2012–2018 | 2019–2026 | Rückgang | Stufe |
|---|---|---|---|---|---|---|---|---|---|
| basis | 15.517 | +1,31 (6,6) | +1,54 | +1,15 | 9,8 (28 %) | 12,6 | 11,1 | −40 % | – |
| M1_kurs | 20.548 | +2,81 (14,2) | +1,76 | +3,84 | 16,5 (84 %) | 14,5 | 22,8 | −38 % | schwach |
| M2_kurs_makro | 24.789 | +2,35 (13,7) | +1,94 | +2,71 | 14,5 (76 %) | 12,4 | 16,3 | −39 % | schwach |
| M3_alles | 21.805 | +2,49 (13,4) | +2,33 | +2,61 | 17,3 (86 %) | 11,1 | 24,5 | −42 % | schwach |
| F1_ml_filter | 11.437 | +1,94 (8,4) | +2,04 | +1,86 | 15,3 (82 %) | 13,3 | 19,2 | −33 % | schwach |

Alle vier schaffen ≥ 100 Trades, Alpha in beiden Hälften und Depot über ETF und Regel, scheitern aber am Rückgang
(erlaubt höchstens −24 %). Nach der Vorab-Regel: **nicht bestanden**. Je Markt uneinheitlich: In den USA
M1 +3,0 % Alpha je Trade, in Deutschland +0,3 % (t 0,5) und 2019–2026 negativ; M2 in Deutschland im Depot 0,2 % p. a.
Rang-Korrelation (IC) vor Kosten nur 0,01–0,06, im Mittel kaum Unterschied zwischen kleinen und großen Werten
(die Vorab-Vermutung „Effekt vor allem bei kleinen Werten“ trifft hier nicht zu).

**Nachtest S&P 500 zeitpunktgenau (nach dem Hauptlauf ergänzt, nicht vorab festgelegt, wie Runde 3).** Verdacht:
Ein Modell, das auf heutigen Indexlisten lernt, lernt die Überlebens-Verzerrung mit (wer heute im Index ist, hat
überlebt). Daher nur USA, Universum = S&P-500-Mitglieder am jeweiligen Tag plus 84 ausgeschiedene Firmen mit Kursen
(195 ohne Kurse bei Yahoo, Verzerrung also kleiner, nicht weg); Training, Ziel-Rang und Einstieg nur an
Mitgliedstagen. Gleiche Modelle und Regeln.

| Variante | Trades | Alpha je Trade (t) | 2012–2018 | 2019–2026 | Depot % p. a. (über ETF) | 2012–2018 | 2019–2026 | Rückgang |
|---|---|---|---|---|---|---|---|---|
| basis | 2.973 | −0,97 (−3,0) | −0,19 | −1,54 | 10,3 (32 %) | 15,7 | 6,7 | −30 % |
| M1_kurs | 6.623 | −0,39 (−2,5) | −0,25 | −0,48 | 15,1 (80 %) | 17,0 | 15,1 | −31 % |
| M2_kurs_makro | 5.746 | −0,32 (−1,8) | −0,19 | −0,43 | 10,5 (36 %) | 6,5 | 15,0 | −37 % |
| M3_alles | 3.692 | −0,50 (−2,0) | −0,24 | −0,71 | 11,7 (50 %) | 6,2 | 17,2 | −35 % |
| F1_ml_filter | 2.172 | −0,82 (−2,2) | −0,40 | −1,14 | 9,5 (18 %) | 8,9 | 9,5 | −39 % |

IC je Jahr im Mittel 0,012–0,020, in 6–7 von 15 Jahren negativ. Ohne den Großteil der Überlebens-Verzerrung
verdient keine Variante je Trade mehr als der S&P 500 im selben Zeitraum. Dass M1 im Depot trotzdem über dem
Welt-ETF liegt, ist US-Marktrendite in einem konzentrierten 3-Plätze-Depot (2012–2026 lief der S&P 500 dem
Welt-ETF weit voraus), kein Können: Alpha negativ, Rückgang −31 % statt −19 %.

**Urteil:** Kein ML-Modell besteht, weder im Hauptlauf (Rückgang) noch im zeitpunktgenauen Nachtest (Alpha
negativ). Der glänzende Hauptlauf (+2,5 bis +2,8 % je Trade, t > 13) ist zum größten Teil gelernte
Überlebens-Verzerrung: Ein flexibles Modell nutzt die Verzerrung der heutigen Indexlisten stärker aus als die
feste Regel. Nichts kommt in die App. Lehre für künftige Runden: ML-Ideen nur noch mit zeitpunktgenauem Universum
bewerten.

```
python -m find_stocks.runde14 --db KOPIE.db --sec sec_facts.csv.gz
python -m find_stocks.runde14 --db KOPIE.db --zeitpunktgenau
```

# Runde 15: Analysten-Scoring aus belegten Faktoren (festgelegt 8. 12. 2026, vor dem ersten Lauf)

**Frage:** Bringt ein Multi-Faktor-Score, wie ihn quantitative Analysten bauen (Bewertung, Qualität, Investitionen,
Kapitalrückfluss, Gewinnüberraschung, Momentum, ruhiger Kurs), dem Screener etwas, wenn jede Zahl erst ab ihrer
Veröffentlichung bekannt ist? Anlass: ein Punkte-Score mit festen geschätzten Punkten (200-Tage-Abstand 20,
6 Monate 20, 12 Monate 15, Rücksetzer 10, Dividende 15, ruhiger Kurs 10, neue Branche 10), bei dem 55 von 100 Punkten
dasselbe messen (Momentum).

**Grundlage (Literatur, kurz):** Belegt und nach Veröffentlichung noch vorhanden, aber schwächer (McLean/Pontiff
2016; Jensen/Kelly/Pedersen 2023, 153 Faktoren in 13 Themen): Value, Profitabilität/Qualität, Investitionen (wenig
Bilanzwachstum), Momentum, niedriges Risiko, Gewinn-Momentum/-Überraschung (PEAD, seit 2006 deutlich schwächer),
Aktienrückkauf statt Kapitalerhöhung. Dividendenrendite ist kein eigener Faktor neben Value. Profis rechnen je
Kennzahl z-Werte je Sektor (Value-Vergleich Bank gegen Softwarefirma ist sinnlos), kappen Ausreißer, mitteln je Thema
und gewichten die Themen gleich oder nach Risiko (MSCI Diversified Multi-Factor, S&P DJI Factor Scores), nicht nach
geschätzten Punkten. Analystenziele und Schätzungsrevisionen wären ein eigenes Thema, aber dafür gibt es keine
kostenlose zeitpunktgenaue Historie; sie werden hier **nicht** getestet (Ersatz: Reaktion des Kurses auf die
Quartalszahlen).

**Daten:** SEC EDGAR wie Runde 6, zusätzlich Aktienzahl (dei), verwässerte Aktien, Dividenden, Rückkäufe,
Kapitalerhöhungen, Investitionen (`edgar.EXTRA`). Gilt ab dem Kalendertag nach der Veröffentlichung, höchstens
15 Monate nach dem Stichtag. Börsenwert = Kurs × Aktienzahl; Aktiensplits werden aus runden Sprüngen der Aktienzahl
erkannt, die Dividendenbereinigung der Kurse wird mit der eigenen Dividendenrendite zurückgerechnet. Nur US-Aktien.

**Bausteine** (je Kennzahl z-Wert je Sektor, gekappt bei ±3, Thema = Mittel der vorhandenen Kennzahlen):

| Kürzel | Thema | Kennzahlen |
|---|---|---|
| V | Bewertung | Gewinn/Börsenwert, Buchwert/Börsenwert, Umsatz/Börsenwert, op. Cashflow/Börsenwert |
| Q | Qualität | Bruttogewinn/Bilanzsumme, ROA, Cashflow-Qualität, niedrige Verschuldung |
| I | Investitionen | − Wachstum der Bilanzsumme über 12 Monate |
| R | Kapitalrückfluss | − Veränderung der Aktienzahl über 12 Monate, (Dividenden + Rückkäufe − Kapitalerhöhungen)/Börsenwert |
| E | Gewinnüberraschung | SUE (Veränderung des 12-Monats-Gewinns zum Vorquartal / Streuung der letzten 8), Kursreaktion 3 Tage um die Meldung gegen den Markt (gilt bis 100 Tage) |
| M | Momentum | wie im Scan (Residual-Momentum) |
| L | ruhiger Kurs | wie im Scan (− Volatilität) |
| D | Dividende | Dividenden/Börsenwert (nur zur Information, nicht im Score) |
| G | Gewinnwachstum | wie F3 aus Runde 6 (nur zur Information, nicht im Score) |

**Analysten-Score S** = Mittel der Themen V, Q, I, R, E, M, L mit **gleichem Gewicht** (vorab fest, nicht
optimiert), mindestens 4 Themen vorhanden.

**Teil A, Faktor-Labor (Querschnitt):** an jedem Monatsende alle US-Aktien mit Kurs ≥ 2 $, Rang-Korrelation (IC)
des Bausteins mit der Rendite des Folgemonats, und Rendite des besten Fünftels minus Mittel aller (gleich gewichtet,
vor Kosten). Ein Baustein **trägt**, wenn der IC über 2012–2026 im Mittel mit t > 2 positiv ist **und** in beiden
Hälften (2012–2018, 2019–2026) positiv. Versuchszähler 10 (9 Bausteine + S).

**Teil B, Depot** (Rahmen wie Runde 6: 3 Plätze, 1.600 € Start, Position 530 €, TR, Spread, Steuern, 200 Läufe,
Test ab 2012):

| Variante | Regel |
|---|---|
| basis | aktuelle Regel |
| B1_score_gewicht | aktuelle Regel, S mit Gewicht 0,35 im Composite |
| B2_score_veto | aktuelle Regel, Kauf nur wenn S > 0 (über dem Sektor-Schnitt) |
| B3_score_depot | eigene Regel: am Monatsende die Aktien mit S im obersten Zehntel kaufen (Auswahl nach S), verkaufen am Monatsende, wenn S unter das oberste Fünftel fällt |

**Erfolgskriterium** wie Runde 6 (Median nach Steuern über ETF und Basis, ≥ 60 % der Läufe über dem ETF, beide
Hälften über dem ETF) und je Trade: B1/B2 gepaart gegen die Basis t > 2, B3 Alpha gegen den S&P 500 je Trade t > 2.
Zusätzlich berichtet: Alpha je Trade gegen den eigenen Markt, größter Rückgang, je Hälfte.

**Folge für die App (vorab):** Ein Kaufkriterium wird S nur, wenn eine B-Variante besteht. Bausteine, die in Teil A
tragen, darf die App als Erklärung zeigen („spricht dafür / dagegen“), mit Etikett „belegt“; die übrigen nur mit
„nicht belegt“ oder gar nicht. Die feste Punkteliste wird durch nichts ersetzt, was hier durchfällt.

**Lauf Runde 15, 8. 12. 2026.** SEC-Daten neu geladen mit den Zusatzposten (548 Firmen, 1,78 Mio. Zahlen, ab April
2009), Kurse vom Mac bis 8. 12. 2026. 513 US-Aktien der heutigen Indexlisten; zweiter Lauf zeitpunktgenau mit
S&P-500-Mitgliedszeiten (520 Werte, aber nur 21 von 346 ausgeschiedenen Firmen mit Kursen, die Verzerrung bleibt
also größtenteils). Börsenwert für 25 Aktien verworfen (SEC-Aktienzahl passt nicht zu Yahoo, meist mehrere
Aktiengattungen). Stichprobe plausibel: Apple Mitte 2014 Börsenwert 564 Mrd. $, KGV 14,9; Microsoft Mitte 2019
1.025 Mrd. $, KGV 29. Abdeckung 2012: Bewertung 65 %, Qualität 70 %, 2019: 79/87 %.

Teil A, IC mit der Rendite des Folgemonats (t), heutige Listen / zeitpunktgenau:

| Baustein | IC 2012–2026 (t) | 1. Hälfte | 2. Hälfte | bestes Fünftel % p. a. | zeitpunktgenau IC (t) | trägt |
|---|---|---|---|---|---|---|
| V Bewertung | 0,000 (0,0) | −0,008 | +0,008 | +1,4 | +0,008 (0,8) | nein |
| Q Qualität | −0,008 (−1,1) | −0,011 | −0,006 | −0,4 | −0,009 (−1,1) | nein |
| I Investitionen | −0,007 (−1,1) | −0,010 | −0,004 | −0,2 | −0,003 (−0,4) | nein |
| R Kapitalrückfluss | +0,001 (0,1) | −0,003 | +0,005 | +1,2 | +0,008 (1,2) | nein |
| E Gewinnüberraschung | +0,002 (0,3) | +0,004 | −0,001 | +1,6 | −0,004 (−0,6) | nein |
| M Momentum | +0,001 (0,1) | +0,004 | −0,001 | +2,3 | −0,004 (−0,5) | nein |
| L ruhiger Kurs | −0,026 (−2,0) | −0,025 | −0,027 | −4,7 | −0,016 (−1,2) | nein (schadet eher) |
| D Dividende | −0,009 (−1,1) | −0,014 | −0,005 | −1,2 | +0,004 (0,4) | nein |
| G Gewinnwachstum | −0,004 (−0,6) | −0,004 | −0,003 | +1,6 | −0,008 (−1,3) | nein |
| S Analysten-Score | −0,013 (−1,5) | −0,015 | −0,011 | −2,2 | −0,007 (−0,9) | nein |

Die Themen messen tatsächlich Verschiedenes (mittlere Korrelation meist unter 0,3; am engsten Bewertung,
Kapitalrückfluss und Dividende mit 0,22–0,27). Kontrolle der Rechnung: 12-1-Momentum und 1-Monats-Umkehr allein
haben in diesen großen US-Werten 2012–2026 ebenfalls IC um 0.

Teil B, je Trade (Alpha gegen S&P 500, t über Einstiegsmonate) und Depot nach Steuern, Median % p. a. (Anteil der
Läufe über dem ETF), heutige Listen:

| Variante | Trades | gepaart vs Basis (t) | Alpha je Trade (t) | 2012–2026 (ETF 12,0) | 2012–2018 (10,5) | 2019–2026 (14,1) | Rückgang | Urteil |
|---|---|---|---|---|---|---|---|---|
| basis | 3.268 | – | +0,77 (2,1) | 12,7 (56 %) | 11,0 | 17,4 | −29 % | |
| B1_score_gewicht | 3.016 | +0,87 (1,4) | +0,71 (2,8) | 13,8 (72 %) | 14,0 | 17,7 | −31 % | nein, je Trade t 1,4 |
| B2_score_veto | 2.909 | +0,21 (0,4) | +0,61 (1,9) | 13,8 (77 %) | 14,2 | 17,4 | −29 % | nein, je Trade t 0,4 |
| B3_score_depot | 1.722 | – | +0,41 (0,7) | 13,2 (69 %) | 16,0 | 11,7 (40 %) | −30 % | nein |

Zeitpunktgenau (ETF 12,0): basis 10,0 (22 %), B1 9,3 (10 %, gepaart t 2,0), B2 11,0 (36 %), B3 11,7 (50 %), Alpha
je Trade B3 −1,08 (t −1,5). Keine Variante über dem ETF.

**Urteil:** Kein Baustein trägt, der Analysten-Score auch nicht, keine Depot-Variante besteht. Mit den heutigen
Listen sehen B1 und B2 im Depot gut aus (über ETF und Basis in beiden Hälften), je Trade ist der Vorteil aber
nicht gesichert (t 1,4 und 0,4), und zeitpunktgenau liegen alle Varianten unter dem ETF. Das passt zur Literatur:
In großen US-Werten waren Value, Qualität und niedrige Volatilität 2012–2026 schwach (Growth- und Tech-Rallye),
die Faktor-Prämien sind seit ihrer Veröffentlichung kleiner geworden, und unser Universum (≈ 500 Großwerte, heutige
Listen) ist genau der Teil des Markts, in dem sie am kleinsten sind. Der Test sagt nicht, dass die Faktoren
nirgends wirken, sondern dass sie dem Screener in diesem Universum nichts Messbares hinzufügen.

Folge (vorab festgelegt): S wird kein Kaufkriterium, Standardregeln und Composite bleiben unverändert. Kein Baustein
darf in der App als „belegt“ erscheinen. Eine reine Einordnung je Aktie („im Sektorvergleich teuer / verwässert die
Aktionäre / Bilanz wächst stark“) wäre nur als Erklärung mit dem Etikett „nicht belegt, kein Kaufsignal“ zulässig.

```
python -m find_stocks.edgar laden --db KOPIE.db --csv sec_facts_r15.csv.gz      # auf dem Mac (SEC)
python -m find_stocks.runde15 --db KOPIE.db [--zeitpunktgenau] [--nur-labor] [--csv ORDNER]
```

# Runde 16: Faktor-ETFs als Beimischung zum Welt-ETF (festgelegt 9. 12. 2026, vor dem ersten Lauf)

**Frage:** Bringt es nach Kosten und Steuern mehr, 20 % der Sparrate statt in den Welt-ETF in einen Faktor-ETF
(Small-Cap-Value, Value, Momentum, Qualität, Minimum-Volatilität, Multi-Faktor) zu stecken, statt Einzelaktien selbst
auszuwählen? Anlass: Runden 1–15 fanden keine Einzelaktien-Regel, die den Welt-ETF nach Steuern schlägt.

**Hypothese (Literatur):** Die Faktor-Prämien (Fama/French 1993 und 2015, Carhart 1997, Asness/Moskowitz/Pedersen
2013, Frazzini/Pedersen 2014) sind außerhalb kleiner US-Großwert-Universen größer, vor allem bei kleinen Werten.
Ein Faktor-ETF erntet sie billig (TER 0,25–0,30 %, kostenloser Sparplan), ohne Einzelaktien-Gebühren und ohne
Steuern auf Umschichtungen (die macht der Fonds steuerfrei). **Gegenpartei:** Anleger, die Wachstumswerte, Lotterie-
Aktien und hohe Volatilität überbezahlen; Risiko-Ausgleich (kleine Value-Werte fallen in Krisen stärker).
**Dagegen spricht:** Prämien seit Veröffentlichung kleiner (McLean/Pontiff 2016), Value 2007–2020 lange schwach,
Runde 15 fand in großen US-Werten 2012–2026 keinen tragenden Faktor.

**Varianten** (je 80 % Welt + 20 % Faktor; Versuchszähler 6 plus Kontrolle 100 % Welt):

| Kürzel | Faktor | Lange Reihe (Stellvertreter, Ken French, USD, ab 7/1990) | Echter UCITS-ETF (Xetra, Euro) |
|---|---|---|---|
| F1_scv | Small-Cap-Value | Developed, SMALL HiBM (6 Size/BM) | 50/50 SPDR MSCI USA SCV Weighted (IE00BSPLC413) + Europe SCV (IE00BSPLC298) |
| F2_value | Value | Developed, BIG HiBM | iShares Edge MSCI World Value (IE00BP3QZB59) |
| F3_momentum | Momentum | Developed, BIG HiPRIOR (6 Size/Prior 12-2) | iShares Edge MSCI World Momentum (IE00BP3QZ825) |
| F4_quality | Qualität/Profitabilität | Developed, BIG HiOP (6 Size/OP) | iShares Edge MSCI World Quality (IE00BP3QZ601) |
| F5_minvol | Minimum-Volatilität | **nur USA**: Portfolios on Variance, Lo 20 (ab 7/1963, gegen US-Markt) | iShares MSCI World Min Vol (IE00B8FHGS14) |
| F6_multi | Multi-Faktor | je 1/3 F2, F3, F4 (monatlich ausgeglichen) | iShares World Multifactor (IE00BZ0PKT83) |

Welt = Developed Mkt (Mkt-RF + RF) bzw. echte Reihe wie in der App (VWCE, davor EUNL). Die Stellvertreter sind
**Papier-Portfolios ohne Kosten** und schärfer als die MSCI-Faktorindizes (oberstes/unterstes Drittel). Deshalb
werden von ihnen abgezogen: TER (Welt 0,20 %, Faktor 0,30 %, F6 0,50 %) und ein Umsetzungsabschlag für Handel und
Verwässerung (F1 0,5 %, F2 0,3 %, F3 0,8 %, F4 0,3 %, F5 0,3 %, F6 0,5 % p. a.). Wie gut ein Stellvertreter den
echten ETF trifft, wird in der Überschneidung gemessen und berichtet (Korrelation, Renditeabstand), ändert die
Abschläge aber nicht. Währung: Stellvertreter in USD, beide Seiten gleich betroffen, nur der Abstand zählt.
Zusätzlich (nur berichtet, kein Kriterium): US-ETFs mit langer Historie (IJS, VBR, IWN, SPHQ, USMV, MTUM, QUAL)
gegen SPY in Euro, und die US-Reihen von Ken French ab 1963.

**Rechnung:** (a) Zeitgewichtet: Mix monatlich auf 80/20 gehalten, nach Kosten. (b) Sparplan 500 €/Monat, feste
Aufteilung 80/20 ohne Verkäufe (wie ein TR-Sparplan), Vorabpauschale je Fonds jährlich (Basiszins ab 2018), am Ende
Verkauf mit Abgeltungsteuer, 30 % Teilfreistellung, 1.000 € Freibetrag; Rendite = interner Zinsfuß nach Steuern.
(c) Nur berichtet: jährlich auf 80/20 zurück mit Verkäufen (Steuer auf realisierte Gewinne). Außerdem 10 % und
30 % Beimischung nur als Empfindlichkeit.

**Erfolgskriterium** (alle fünf, je Variante):
1. Stellvertreter 1990–2026: monatliche Überrendite Faktor minus Welt nach Abschlägen, Mittel t > 2.
2. Zeitgewichteter Mix über der Welt in beiden Hälften (7/1990–6/2008 und 7/2008–Ende).
3. Sparplan nach Steuern (Zinsfuß) über die ganze Stellvertreter-Zeit über der Welt.
4. Größter Rückgang des Mix höchstens 2 Prozentpunkte tiefer als bei der Welt.
5. Echte ETFs seit Auflage (Sparplan nach Steuern): höchstens 0,5 Prozentpunkte p. a. hinter der Welt (die
   Zeit ist mit ~11 Jahren zu kurz für einen Vorsprung als Pflicht, ein klarer Rückstand widerlegt aber).

**Folge für die App (vorab):** Nur eine bestandene Variante darf im Kern-Plan als Vorschlag erscheinen („20 %
Faktor-Beimischung, belegt“), und erst nach Noahs Entscheid. Besteht 1–4, aber nicht 5: Kandidat, nur im Protokoll.
Sonst bleibt der Kern 100 % Welt-ETF.

```
python -m find_stocks.runde16 laden --ordner DATEN       # auf dem Mac (Ken French + Yahoo)
python -m find_stocks.runde16 rechnen --ordner DATEN [--csv ORDNER]
```

**Lauf Runde 16, 9. 12. 2026.** Ken French Data Library (Stand Oktober 2026) und Yahoo (Mac, 9. 12. 2026, feste
Xetra-Ticker in Euro: ZPRV, ZPRX, IS3S, IS3R, IS3Q, IQQ0, IBCZ; Welt VWCE, davor EUNL). Erster Ladeversuch hatte über
die Yahoo-Suche London-Ticker (USD/GBp) erwischt, wurde vor jeder Rechnung verworfen. Momentum-Reihe erst ab 11/1990.

Teil A, Stellvertreter nach TER und Umsetzungsabschlag, 20 % Beimischung (Welt 1990–2026: 8,25 % p. a., Sparplan
nach Steuern 8,09 %; Min-Vol gegen US-Markt: 10,82 % / 10,01 %):

| Variante | Faktor − Welt % p. a. (t) | Mix − Welt 1. / 2. Hälfte | Sparplan n. St. Mix (Welt) | Rückgang Mix (Welt) | 10-J.-Fenster vorn | Kriterien | Urteil |
|---|---|---|---|---|---|---|---|
| F1_scv | +1,56 (1,3) | +0,91 / −0,16 | 8,34 (8,09) | −53,7 (−53,8) | 65 % | ✗✗✓✓✓ | nein |
| F2_value | +0,09 (0,1) | +0,22 / −0,24 | 8,02 (8,09) | −55,3 (−53,8) | 40 % | ✗✗✗✓✓ | nein |
| F3_momentum | +0,83 (0,7) | +0,54 / −0,16 | 8,16 (8,10) | −53,6 (−53,8) | 72 % | ✗✗✓✓✓ | nein |
| F4_quality | +0,75 (1,4) | +0,19 / +0,19 | 8,28 (8,09) | −52,6 (−53,8) | 84 % | ✗✓✓✓✓ | nein, t 1,4 |
| F5_minvol (USA) | −0,50 (−0,4) | +0,06 / +0,06 | 10,00 (10,01) | −48,0 (−50,5) | 81 % | ✗✓✗✓✗ | nein |
| F6_multi | +0,31 (0,8) | +0,27 / −0,11 | 8,13 (8,10) | −53,9 (−53,8) | 42 % | ✗✗✓✓✓ | nein |

Jährlich zurück auf 80/20 (mit Steuer auf Verkäufe) ändert den Sparplan um höchstens 0,08 PP. 10 % bzw. 30 %
Beimischung verschieben die Ergebnisse nur proportional (bestes Ergebnis F1 mit 30 %: Sparplan 8,46 statt 8,09 %).

Teil B, echte UCITS-ETFs in Euro seit Auflage, 20 % Beimischung:

| Variante | ETF | seit | Faktor − Welt % p. a. (t) | Mix (Welt) % p. a. | Sparplan n. St. Mix (Welt) | Rückgang Mix (Welt) |
|---|---|---|---|---|---|---|
| F1_scv | ZPRV + ZPRX | 3/2015 | −0,38 (−0,1) | 10,09 (10,28) | 10,39 (10,49) | −22,6 (−19,1) |
| F2_value | IS3S | 11/2014 | −0,44 (−0,2) | 11,27 (11,38) | 10,65 (10,45) | −20,3 (−19,1) |
| F3_momentum | IS3R | 11/2014 | +0,19 (0,1) | 11,41 (11,38) | 10,58 (10,45) | −17,8 (−19,1) |
| F4_quality | IS3Q | 11/2014 | −1,32 (−0,7) | 11,10 (11,38) | 10,47 (10,45) | −18,6 (−19,1) |
| F5_minvol | IQQ0 | 12/2012 | −3,56 (−0,9) | 11,74 (12,45) | 10,00 (10,54) | −17,9 (−19,1) |
| F6_multi | IBCZ | 10/2015 | −0,69 (−0,7) | 11,67 (11,83) | 10,61 (10,67) | −19,3 (−19,1) |

Treffer der Stellvertreter (Überrendite gegen Welt, gleiche Monate): SCV, Value, Momentum gut (Korrelation 0,67–0,71,
Abstand −0,02 bis +0,36 PP p. a.). Quality, Min-Vol und Multi schlecht (Korrelation 0,05–0,41, Stellvertreter
1,6–3,5 PP p. a. besser als der echte ETF): Für diese drei sind die langen Reihen zu optimistisch.

Nur berichtet: US-Small-Cap-Value ab 1963 +4,4 % p. a. über dem Markt (t 3,2), aber Rückgang −61 % statt −50 %;
die echten US-SCV-ETFs seit 2004 lagen alle hinter dem S&P 500 (IJS −0,5, VBR −0,2, IWN −1,4 PP p. a.). Min-Vol
USA ab 1963 ohne Mehrrendite (t −0,2), aber kleinerer Rückgang (−43 statt −50 %). US-ETFs seit 2013: MTUM +0,7,
QUAL −0,2, VLUE −0,5, USMV −2,6, SPLV −3,2 PP p. a. gegen SPY, alle t < 1,4.

**Urteil:** Keine Variante besteht. Am nächsten kommen Quality (Kriterien 2–5 erfüllt, aber t 1,4, und der
Stellvertreter überschätzt den echten ETF um ~3 PP) und Small-Cap-Value (in der langen Reihe +0,25 PP im Sparplan,
aber nur in der ersten Hälfte vorn und t 1,3). Die Prämien sind da, aber bei 20 % Beimischung bleibt nach Kosten
höchstens ein Viertelprozentpunkt im Jahr übrig, und der ist statistisch nicht von Glück zu unterscheiden. Mit
echten ETFs seit 2014/15 liegt der Unterschied je nach Faktor zwischen −0,5 und +0,2 PP im Sparplan. Min-Vol
senkt den Rückgang, kostet aber Rendite. Momentum ist in beiden Datenquellen leicht vorn, aber t 0,7 bzw. 0,1.

Folge (vorab festgelegt): Der Kern bleibt 100 % Welt-ETF, kein Faktor-Vorschlag in der App. Wer trotzdem einen
Faktor beimischen will, verliert nach diesen Daten wenig (Rückgang praktisch gleich), gewinnt aber auch nichts
Belegbares; dann am ehesten SCV (lange US-Historie t 3,2) mit Geduld für Jahrzehnte ohne Vorsprung.

# Runde 17: Analysten-Scoring auf US-Mittel- und Nebenwerte (festgelegt 9. 12. 2026, vor dem ersten Lauf)

**Frage:** Trägt das Analysten-Scoring aus Runde 15 bei kleineren US-Werten (S&P 400 und S&P 600), wo die Forschung
stärkere Faktorprämien findet (weniger Analysten, langsamere Verarbeitung von Nachrichten, mehr Fehlbewertung)?

**Was gleich bleibt:** Bausteine V, Q, I, R, E, M, L (D und G nur zur Information), Score S mit gleichem Gewicht,
Varianten basis, B1_score_gewicht, B2_score_veto, B3_score_depot, Depot-Rahmen (3 Plätze, 1.600 €, 530 €, TR,
Spread, Steuern, 200 Läufe) und das Erfolgskriterium aus Runde 15. Nichts wird an die Nebenwerte angepasst.

**Was anders ist:** Jeder Markt für sich (S&P 400 gegen ^SP400, S&P 600 gegen ^SP600, z-Werte je Sektor innerhalb des
Markts). Spread mit dem Zuschlag des Markts (markets.py). Alpha je Trade gegen den eigenen Index.

**Zeitpunktgenau (maßgeblich):** Lehre aus Runde 14: Nur dieser Lauf zählt. Indexzugehörigkeit aus alten Versionen
der Wikipedia-Listen, je Quartal die erste Version (daten/runde17/index_historie.json.gz). Eine Aktie gilt ab der
Version, in der sie steht, bis zur nächsten Version ohne sie. Das nutzt nie Wissen aus der Zukunft, ist aber grob:
2011–2013 wurde die S&P-400-Liste kaum gepflegt (Änderungen kommen dort bis zu ein Jahr zu spät). Ausgeschiedene
Firmen werden mit Yahoo-Kursen und SEC-Zahlen (CIK aus der Liste, sonst Name, sonst Ticker) nachgeladen; Firmen ohne
Kurse fehlen (meist übernommen oder pleite), das bleibt eine Verzerrung unbekannter Richtung.

| Markt | Listen ab | Test | Teilung |
|---|---|---|---|
| S&P 400 | Januar 2011 | 2012–2026 | 2019 |
| S&P 600 | Februar 2019 (bis Anfang 2021 als S&P 1000 minus S&P 400) | 2020–2026 | 2023 |

Der S&P-600-Test ist kurz (7 Jahre); er kann eine Regel eher verwerfen als belegen. Zusätzlich läuft jeder Markt mit
den heutigen Listen ab 2012 (nur zum Vergleich, verzerrt).

**Hypothesen (vorab):**
1. Qualität (Q) und Gewinnüberraschung (E) tragen bei Nebenwerten (Literatur: Junk-Aktien und PEAD vor allem bei
   kleinen Werten). Erwartung IC > 0, t > 2 mindestens im S&P 600.
2. Bewertung (V) ist positiv, aber schwach (Value 2012–2020 weltweit schlecht).
3. Der Gesamtscore S schlägt im Faktor-Labor seinen Markt (IC > 0), im Depot nach Kosten und Steuern aber
   wahrscheinlich nicht den Welt-ETF, weil 3 Plätze zu wenig streuen und Spreads bei Nebenwerten höher sind.

**Versuchszähler:** 2 Märkte × 10 Bausteine im Labor, 2 Märkte × 3 Varianten im Depot. Bei 20 Labor-Tests ist ein
zufälliges t > 2 zu erwarten; ein Baustein zählt nur, wenn er auch in beiden Hälften positiv ist.

**Folge für die App (vorab):** wie Runde 15. Ein Kaufkriterium nur, wenn eine Variante zeitpunktgenau besteht, und dann
erst nach Noahs Entscheid. Bausteine, die tragen, dürfen in der Analysten-Einordnung als „belegt bei Nebenwerten“
erscheinen.

Aufruf (auf dem Mac, nur auf einer Kopie der Datenbank):

```
python -m find_stocks.runde17 laden --db KOPIE.db
python -m find_stocks.runde17 test --db KOPIE.db --csv ORDNER
```

**Lauf Runde 17, 9. 12. 2026** (Mac, DB-Kopie aus Runde 7, Kurse bis 4. 12. 2026). 1.948 Ticker je in den Listen,
842 heute in keinem US-Index; 255 Kursreihen neu von Yahoo, SEC-Zahlen für 1.375 Ticker (4,1 Mio. Zahlen).
Zeitpunktgenau mit Kursen: S&P 400 676 Aktien (43 von 443 ausgeschiedenen), Anteil der damaligen Mitglieder mit
Kursen 2011 51 %, 2016 56 %, 2019 71 %, 2021 78 %; S&P 600 841 Aktien (164 von 550 ausgeschiedenen), 2020 57 %,
2022 73 %, 2024 82 %. In den frühen Jahren fehlt also fast die Hälfte der Mitglieder (meist übernommen oder pleite).

Teil A, Analysten-Score S, IC (t): S&P 400 heute 0,001 (0,2), zeitpunktgenau 0,013 (1,6); S&P 600 heute 0,006 (0,6),
zeitpunktgenau 0,016 (1,3). Hypothese 1 (Q und E tragen bei Nebenwerten) nicht bestätigt. Einzige tragende Bausteine:
S&P 400 zeitpunktgenau Bewertung V (IC 0,018, t 2,1) und Kapitalrückfluss R (0,020, t 2,9), beide Hälften positiv;
bei 20 Labor-Tests ist das schwach (ein zufälliger Treffer ist zu erwarten), in den heutigen Listen und im S&P 600
nicht.

Teil B, Urteil: **keine Variante besteht, in keinem der vier Läufe.** Je Trade (t gepaart gegen die Basis):

| Lauf | B1 Gewicht | B2 Veto | B3 Score-Depot | B3 je Trade, Hälften |
|---|---|---|---|---|
| S&P 400 heute | 0,5 | −0,4 | 2,1 | 2012–18 +0,7 PP, 2019–26 +3,9 PP |
| S&P 400 zeitpunktgenau | 0,9 | −0,3 | 2,7 | +3,1 PP (t 2,5), +3,1 PP (t 1,6) |
| S&P 600 heute | 0,6 | −0,3 | 1,5 | 2020–22 +3,7 PP, 2023–26 +1,0 PP |
| S&P 600 zeitpunktgenau | 0,3 | −0,8 | −0,8 | 2020–22 +2,9 PP, 2023–26 −2,9 PP |

B3 im S&P 400 ist je Trade auffällig, verfehlt aber im Depot nach Steuern „≥ 60 % der Läufe über dem ETF“ und „beide
Hälften“; im S&P 600 kippt es zeitpunktgenau ins Minus. Depotzahlen: .find_stocks_demo/runde17/ergebnis/*-depot.csv.

**Folge:** Nichts in Regeln oder App. Hypothese 3 bestätigt (Score schlägt den ETF nach Kosten nicht). Das
Analysten-Scoring ist damit auch bei Nebenwerten erledigt. V und R im S&P 400 bleiben ein schwacher Hinweis, kein
Kandidat für eine Regel.

# Runde 18: ETF-Kern optimieren (9. 12. 2026)

Keine Kaufregel, sondern Sparplan-Rhythmus, Freibetrag jährlich nutzen und Rebalancing (Screener-Grenze, Kern aus
zwei ETFs) auf dem Welt-ETF in Euro 2004–2026. Ergebnis und Tabellen: [kern-optimierung.md](kern-optimierung.md).
Kurz: monatlich am Monatsanfang ist am besten (einmal im Jahr −2 bis −5 %), Freibetrag im Dezember nutzen bringt
+1 bis +5 % Endvermögen, Rebalancing ist Risikokontrolle; mit Sparrate in den Kern hält sich die Screener-Grenze
von selbst, sonst Dezember im Freibetrag umschichten. In der App als Kern-Check (Depot › Kern und Screener).

```
python -m find_stocks.runde18 --csv etf-kurse-20261205.csv.gz
```


# Runde 17b: Analysten-Score-Depot S&P 400 als Vorwärtstest (festgelegt 9. 12. 2026, vor dem Start)

**Anlass:** In Runde 17 war B3 (eigenes Score-Depot) im S&P 400 je Trade auffällig (zeitpunktgenau +3,1 PP gegen die
Basis in beiden Hälften, t 2,7 über den ganzen Zeitraum; in den Hälften t 2,5 und 1,6, siehe Tabelle Runde 17),
bestand aber das Depot-Kriterium nicht. Noah wollte es anpassen; auf denselben Daten wäre das
Überanpassung (Lehre aus Runde 14). Stattdessen läuft die Regel **unverändert** ab 9. 12. 2026 als Beobachtung mit
(`find_stocks/analystendepot.py`, Tageslauf-Schritt „Analysten-Depot Mittelwerte beobachten“, Karte im Heatmap-Tab).
Kein Kaufsignal, Scan und Signale unverändert.

**Regel:** wie B3 in Runde 15/17. Heutige S&P-400-Werte (vorwärts ist die heutige Liste zeitpunktgenau), Score aus
V, Q, I, R, E, M, L mit gleichem Gewicht, am Monatsende oberstes Zehntel kaufen, unter dem obersten Fünftel am
Monatsende verkaufen, jeweils zur Eröffnung am nächsten Handelstag; wer aus dem Index fällt, wird am nächsten
Monatsende verkauft. SEC-Zahlen der Mittelwerte lädt der Tageslauf höchstens wöchentlich. Einstieg wird beim ersten
Eintrag eingefroren (Tabelle `ad_trades`).
Korrektur der Messung (24. 12. 2026): Das Depot bewertet Positionen nach einem Aktiensplit auf der Kursbasis des Kaufs
(`depotsim.kurse_zum_kaufkurs`). Vorher konnte ein Split allein den Rückgang aus Punkt 4 erzeugen. Regel und Kriterien
unverändert.

**Prüfung (vorab):** erste Auswertung 7. 12. 2027, zweite 5. 12. 2028, jeweils ab 30 Trades (offene zum Tageskurs).
Der Vorsprung **hält**, wenn alle vier Punkte erfüllt sind:
1. Depot 1.600 €, 3 Plätze, nach Kosten und Steuern über dem Welt-ETF.
2. Je Trade in Euro im Schnitt vor dem Welt-ETF im selben Zeitraum.
3. Je Trade im Schnitt vor dem S&P 400 (Alpha gegen den eigenen Markt).
4. Größter Rückgang des Depots höchstens 10 Prozentpunkte schlechter als der des ETF.

Ein Kaufsignal kommt nur in Frage, wenn beide Auswertungen halten, und dann erst nach Noahs Entscheid. Hält die
erste nicht, ist das Analysten-Scoring endgültig erledigt.

Probelauf auf der DB-Kopie aus Runde 17 mit Start 1. 1. 2026 (nur Technik, liegt im Testzeitraum von Runde 17 und
zählt nicht): 131 Trades, Ø +9,9 % je Trade, +3,6 PP vor dem ETF, +3,5 PP vor dem S&P 400, Laufzeit rund 2,5 Minuten,
zweiter Lauf ohne doppelte Einträge.

# Runde 19: Findet Stock-Screener v2 früher, und taugt seine Auswahl mit anderem Ausstieg? (festgelegt 9. 12. 2026, vor dem ersten Lauf)

**Frage (Noah):** „Das vom Stock-Screener findet Aktien schon sehr früh, vielleicht so etwas Ähnliches“, vor allem
je Horizont. Im Vergleich vom 8. 12. 2026 verlor v2 (strict-medium-v5) je Trade −0,56 % gegen den Index, vor allem
durch enge Stops (~11 Tage) und Gebühren. Hypothese, die hier ehrlich geprüft wird: Die **Auswahl** ist gut (früh),
nur der **Ausstieg** schlecht.

**Erwartung vorab:** eher kein Bestehen. Die v2-Auswahl ist ein klassischer Trend-Score (Golden Cross, EMA-Kreuz,
ADX, RSI 45–65, Nähe zum Hoch); im Test vom 8. 12. lag das Kaufsignal vor Kosten nur +0,4 % je 20 Tage vorn. „Früh“
wirkt oft so, weil man sich an die Treffer erinnert (Genmab, Moderna), nicht an die vielen Fehlstarts. Im Vergleich
vom 8. 12. hatte find-stocks Genmab, Biogen und Takeda sogar früher als v2.

**Auswahl v2:** Nachbau aus dem Quellcode wie am 8. 12. (Medium-Score technical-score-v2 ≥ 70, Kurs > SMA200,
SMA50 > SMA200, EMA20 > EMA50, nicht überhitzt, Einstiegslage entry_quality v1, Kauf zur Eröffnung t+1 nur bis zum
v2-Höchstkurs). Earnings-Sperre historisch nicht nachbildbar, fehlt. **Kontrolle:** find-stocks-Standardauswahl
(Composite-Rang ≥ 90 %, Kurs > MA200, Limit-Regel 0,5 ATR).

**Ausstiege, je Horizont (7 Versuche je Auswahl):** find-stocks-Ausstieg `kurz`, `swing`, `mittel` (backtest.simulate,
wie in der App) und feste Haltedauer 21/63/126/252 Handelstage (≈ 1/3/6/12 Monate). Je Aktie höchstens eine Position.
Zuordnung: kurz = kurz, 1 M; swing = swing; mittel = mittel, 3 M, 6 M; lang = 12 M.

**„Früher?“:** Neuaufnahme = erster Signaltag nach ≥ 20 Handelstagen ohne Signal. Für jede find-stocks-Neuaufnahme:
gab es in den 126 Handelstagen davor (inkl. desselben Tags) eine v2-Neuaufnahme derselben Aktie, wie viele Tage
vorher (letzte davor), und welche Rendite gegen den eigenen Index lag zwischen v2-Kauf (Eröffnung nach v2-Tag) und
find-stocks-Kauf („Vorlauf-Alpha“, t-Wert mit Monats-Clustern). Zufallserwartung: Anteil aller Aktien-Tage mit einer
v2-Neuaufnahme in den 126 Tagen davor. Dazu Folgerendite 1/3/6/12 M nach jeder Neuaufnahme (v2 und find-stocks),
getrennt nach „die andere Auswahl folgt binnen 126 T“ und „folgt nie“ (Fehlstarts).

**Universen:** (1) heutige Indexlisten, alle 11 Märkte der DB-Kopie aus Runde 12/13; (2) Pflicht-Nachtest nach
Runde 14: USA mit zeitpunktgenauer S&P-500-Liste (Signal nur an Tagen im Index, ausgeschiedene Firmen mit Kursen).

**Kosten und Steuern:** TR 1 € je Order, Spread nach Umsatz/Markt, Depot 1.600 €, 3 Plätze, 200 Läufe, Abgeltungsteuer
mit Pauschbetrag, Welt-ETF nach Steuern. Ausgewiesen: gegen ETF nach Steuern, Alpha je Trade gegen eigenen Markt,
größter Rückgang, gesamt und 2012–2018 / 2019–2026.

**Bestehen H1 (je Ausstieg, v2-Auswahl):** (a) heutige Listen, alle Märkte: Stufe „belastbar“ der Runde-9-Skala,
(b) S&P 500 zeitpunktgenau: Alpha je Trade > 0 in beiden Hälften und t ≥ 2 gesamt, (c) Depot-Median 2012–2026 über
der find-stocks-Auswahl mit demselben Ausstieg. 7 Versuche, also ist ein einzelnes knappes Bestehen mit Vorsicht zu
lesen.

**Bestehen H2 „früher“:** ≥ 50 % der find-stocks-Neuaufnahmen haben einen v2-Vorläufer, Median-Vorlauf ≥ 10
Handelstage, Anteil ≥ 1,5 × Zufallserwartung. **H3 „Vorlauf lohnt“:** Vorlauf-Alpha > 0 in beiden Hälften und
t ≥ 2 gesamt. H2 und H3 müssen in beiden Universen gelten.

**Folgen:** H1 bestanden → Noah fragen, ob die v2-Auswahl mit diesem Ausstieg als Signal in die App kommt. Nur H2 und
H3 bestanden → Noah eine Liste „Frühe Kandidaten“ (ohne Kaufsignal, nur Beobachtung) anbieten. Sonst nichts in die
App.

```
python -m find_stocks.runde19 --db KOPIE.db [--laeufe 200]
```

**Nachtrag 9. 12. 2026, nach einem Probelauf (nur Kanada + S&P 500 zeitpunktgenau, 5 Depot-Läufe), vor dem
Hauptlauf:** H3 („Vorlauf lohnt“) ist falsch gebaut. Ob find-stocks später ein Signal gibt, hängt davon ab, dass
der Kurs zwischendurch gestiegen ist (das Signal braucht einen hohen Momentum-Rang). Die Vorlauf-Rendite vom v2-Tag
zum find-stocks-Tag ist deshalb mechanisch positiv; am v2-Tag weiß man aber nicht, ob find-stocks folgt. H3 wird
nur noch zur Beschreibung ausgewiesen, nicht als Kriterium. **Ersatz H3b:** Folge-Alpha **aller**
v2-Neuaufnahmen gegen den eigenen Index, je Horizont 1/3/6/12 M getrennt: > 0 in beiden Hälften und t (Monats-
Cluster) ≥ 2 gesamt, in beiden Universen. Eine „Frühe Kandidaten“-Liste käme nur für einen Horizont in Frage, der
H2 und H3b besteht. Außerdem behoben: Trades trugen alle den Depot-Horizont „mittel“, sodass die Depot-Simulation
kurz/swing/lang-Trades teils verwarf; jetzt trägt jeder Trade seinen Horizont.

**Lauf Runde 19, 9. 12. 2026.** DB-Kopie aus Runde 12/13 (11 Märkte, heutige Indexlisten) und S&P 500
zeitpunktgenau (583 US-Werte, davon 84 ausgeschiedene mit Kursen). Depot 1.600 €, 3 Plätze, 200 Läufe, nach Kosten
und Steuern; Welt-ETF nach Steuern 11,6 % p. a., größter Rückgang −19 %. CSVs: Projektdateien find-stocks/runde19/.

*H2 „früher“: bestanden.* 89,5 % der find-stocks-Neuaufnahmen (zeitpunktgenau 91,6 %) hatte v2 schon vorher auf der
Liste, im Median 35 Handelstage (≈ 7 Wochen) vorher; Zufall wäre 56 % bzw. 52 %.

*Aber:* v2 meldet etwa viermal so viele Neuaufnahmen wie find-stocks (69.905 zu 18.514). Nur ein Drittel davon wird
später auch find-stocks-Signal. Die Hälfte wird es nie, und genau die liegen hinter dem Index (S&P 500
zeitpunktgenau −2,4 % nach 3 M, t −7,9). Am v2-Tag ist nicht erkennbar, welche Gruppe es wird.

*H3 (nur beschreibend, siehe Nachtrag):* Vorlauf-Alpha +4,4 % (zeitpunktgenau +2,7 %), mechanisch, weil nur Fälle
gezählt werden, in denen find-stocks später folgte.

*H3b „früh lohnt“: durchgefallen, alle Horizonte.* Folge-Alpha aller v2-Neuaufnahmen gleicht der von find-stocks
(heutige Listen 3 M +1,19 % vs +1,15 %, 12 M +5,0 % vs +4,3 %). Zeitpunktgenau beide negativ (3 M −0,38 % vs −0,37 %,
12 M −1,45 % vs −2,19 %).

*H1 je Ausstieg: keiner besteht.* Alpha je Trade gesamt 2012–2026 (heutige Listen / S&P 500 zeitpunktgenau):

| Horizont | Ausstieg | v2 | find-stocks |
|---|---|---|---|
| kurz | kurz | −0,56 / −0,52 | −0,55 / −0,47 |
| kurz | 1 M fest | −0,27 / −0,60 | −0,32 / −0,55 |
| swing | swing | −0,55 / −0,61 | −0,51 / −0,48 |
| mittel | mittel | +0,44 / −0,55 | +1,31 / −0,97 |
| mittel | 3 M fest | +0,54 / −0,84 | +0,43 / −0,71 |
| mittel | 6 M fest | +1,82 / −1,12 | +1,76 / −1,04 |
| lang | 12 M fest | +4,52 / −1,63 | +3,89 / −2,15 |

Depot-Median nach Steuern (heutige Listen, gesamt): v2 kurz −6,5, swing −6,5, mittel 5,7, 1 M 6,6, 3 M 11,0,
6 M 12,4, 12 M 9,1 % p. a.; find-stocks mittel 9,8, 3 M 11,9, 6 M 15,5, 12 M 11,1. Rückgang bei allen v2-Varianten
−36 bis −67 % (ETF −19 %). Zeitpunktgenau liegt nur v2 3 M gesamt mit 14,1 % über dem ETF, aber 2019–2026 bei −0,3 %
und je Trade −0,84 % (t −7,1): Zufall der Depotauswahl, keine Stärke.

**Ergebnis:** Der Eindruck „v2 findet früh“ stimmt, er bringt aber nichts. v2 hat die späteren Gewinner früh auf
der Liste, nur zusammen mit doppelt so vielen Fehlstarts, und im Schnitt ist eine v2-Auswahl genauso gut wie eine
find-stocks-Auswahl. Die positiven Zahlen mit heutigen Indexlisten verschwinden mit zeitpunktgenauer Liste bei
beiden Regeln (wie Runde 14). Kurz und swing verlieren bei beiden schon an den Kosten. Nichts in die App, auch keine
„Frühe Kandidaten“-Liste (H3b nicht bestanden). Neben der Hauptfrage: Auch die find-stocks-Auswahl hat
zeitpunktgenau gegen den S&P 500 je Trade kein positives Alpha, passend zu Runde 14 und dazu, dass der Welt-ETF
der Kern bleibt.

# Runde 19b: Lassen sich die frühen v2-Kandidaten filtern? (festgelegt 9. 12. 2026, vor dem ersten Lauf)

**Frage (Noah):** „Kann man das irgendwie noch filtern oder verbessern?“ Runde 19 zeigte, dass v2 die späteren
Gewinner früh auf der Liste hat, aber zusammen mit doppelt so vielen Fehlstarts.

**Erwartung vorab:** eher kein Bestehen. Die naheliegenden Filter (Rang, Momentum, Markt, Ruhe, Hoch) stecken schon
in der find-stocks-Regel, und die zeigte zeitpunktgenau selbst kein positives Alpha. Ein Filter, der die Fehlstarts
aussortiert, macht die Auswahl vermutlich einfach wieder zur find-stocks-Auswahl, nur ohne den Zeitvorsprung.

**Grundmenge:** alle v2-Neuaufnahmen aus Runde 19 (gleiche Definition, gleiche Daten). **Filter (8, fest):**
F1 Composite-Rang am v2-Tag ≥ 70 %; F2 Residual-Momentum-Rang ≥ 70 %; F3 eigener Index über MA200; F4 Volatilität
60 T unter dem Markt-Median des Tages; F5 Kurs ≥ 95 % des 52W-Hochs; F6 v2-Score ≥ 85; F7 = F1 + F3; F8 = F1 + F4.

**Messung:** Folge-Alpha gegen den eigenen Index 3/6/12 M ab Eröffnung t+1, t mit Monats-Clustern, gesamt und je
Hälfte; heutige Listen aller Märkte und S&P 500 zeitpunktgenau. Kurz/swing nicht mehr, sie scheiterten an den Kosten.

**Bestehen (je Filter und Haltedauer):** in beiden Universen Alpha > 0 in beiden Hälften, t ≥ 3 gesamt (strenger
als sonst, weil 24 Versuche), ≥ 300 Neuaufnahmen; und zeitpunktgenau gesamt über v2 ohne Filter und über den
find-stocks-Neuaufnahmen. **Folge:** Erst ein bestandener Filter bekommt einen Trade- und Depottest wie Runde 19
(H1, nach Steuern gegen ETF, Rückgang); nur wenn auch der besteht, wird Noah gefragt, ob er in die App kommt.

```
python -m find_stocks.runde19b --db KOPIE.db
```

**Lauf Runde 19b, 9. 12. 2026.** Gleiche Daten wie Runde 19. 69.905 v2-Neuaufnahmen (heutige Listen), 14.026 im
S&P 500 zeitpunktgenau. **Kein Filter besteht, bei keiner Haltedauer.** Zeitpunktgenau ist jeder Filter gesamt
negativ (6 M: ohne Filter −0,74 %, F1 −0,74, F2 −0,58, F3 −0,59, F4 −1,51, F5 −0,84, F6 −0,95, F7 −0,51,
F8 −1,59; find-stocks −0,93). Muster: 2012–2018 leicht positiv, 2019–2026 klar negativ, bei allen Filtern gleich.
Die Trefferquote (Anteil über Index nach 6 M) bleibt mit jedem Filter bei 43–46 %; kein Filter trennt Gewinner von
Fehlstarts. Ruhige Aktien (F4, F8) sind am schlechtesten. Mit heutigen Listen sehen F2 (Momentum) und F3 (Markt)
am besten aus, das ist aber dieselbe Überlebens-Verzerrung wie in Runde 14. Kein Folgetest, nichts in die App.
CSVs: Projektdateien find-stocks/runde19b/.

# Runde 20: Nachkaufen, Aufstocken und Risiko senken (festgelegt 9. 12. 2026, vor dem ersten Lauf)

**Frage (Noah):** Sollte die App bei Positionen auch „Nachkaufen“ und andere Schritte vorschlagen, die das Risiko
senken? Heute gibt es nur Halten, Stop nachziehen und Verkaufen.

**Erwartung vorab:** Verbilligen (Nachkaufen nach Verlust) schadet eher: Momentum-Aktien, die fallen, fallen oft
weiter, und der Notfall-Stop liegt bei −1 R. Aufstocken bei Gewinn passt zum Momentum, kostet aber Einstiegsrendite.
Halbieren und Volatilitäts-Deckel senken den Rückgang vermutlich, aber auch die Rendite. Die Warnung „vor
Quartalszahlen halbieren“ lässt sich nicht testen, weil historische Termine fehlen (wie in Runde 19).

**Rahmen:** dieselben Trades wie die Standardregel (momentum_trend, Mittel-Horizont, Halteband 60 %, Notfall-Stop
4 × ATR22), nur die investierte Menge ändert sich. Budget je Trade überall gleich (530 €); bei 50 % Start bleibt der
Rest als Reserve im Depot liegen, bis die Regel auslöst. Ausführung zur Eröffnung nach dem Auslöse-Schluss, jede
Zusatz-Order mit Gebühr. Depot je Trade mit eigener Wertreihe (Anteil zum Kurs, Reserve als Bargeld).

| Variante | Regel |
|---|---|
| N1_verbilligen_05r | 50 % Start, +50 % bei Schluss ≤ Einstieg − 0,5 R (−2 ATR22) |
| N2_verbilligen_10 | 50 % Start, +50 % bei −10 % |
| S1_gestaffelt_21t | 50 % Start, +50 % am 21. Handelstag, wenn die Position noch läuft |
| P1_aufstocken_1r | 50 % Start, +50 % bei Schluss ≥ Einstieg + 1 R |
| P2_aufstocken_10 | 50 % Start, +50 % bei +10 % |
| H1_halbieren_05r | 100 % Start, Hälfte verkaufen bei Schluss ≤ Einstieg − 0,5 R |
| V1_vol_deckel | Anteil = min(1, Markt-Median ATR22/Kurs ÷ eigene ATR22/Kurs), Rest Reserve |

**Messung:** je Trade in % des Budgets, gepaart gegen basis (t über Einstiegsmonate), beide Hälften 2012–2018 und
2019–2026; Risiko je Trade (5-%-Quantil, Anteil Trades mit mehr als 10 % Verlust); Depot nach Kosten und Steuern,
3 Plätze, 1.600 €, 200 Läufe. Zwei Universen: heutige Listen US + DE und S&P 500 zeitpunktgenau (Pflicht seit
Runde 14).

**Bestehen, Rendite:** wie Runde 8 (je Trade t > 2 gegen basis, Depot über ETF und basis, ≥ 60 % der Läufe, beide
Hälften über ETF), in beiden Universen. **Bestehen, Risiko (neu, weil Noah das Risiko senken will):** Median-Rückgang
im Depot mindestens 5 Punkte kleiner als basis, gesamt und in beiden Hälften, bei höchstens 0,5 Punkten weniger
Jahresrendite gesamt, in beiden Universen. **Folge:** Nur eine Variante, die eines der beiden Kriterien besteht, kommt
als Hinweis im Depot in Frage, und erst nach Noahs Entscheid. Sonst bleibt es bei Halten/Verkaufen.

```
python -m find_stocks.runde20 --db KOPIE.db --aus runde20
python -m find_stocks.runde20 --db KOPIE.db --zeitpunktgenau --aus runde20
```

**Lauf Runde 20, 9. 12. 2026, echte Datenbank auf Noahs Mac (Kopie).** Heutige Listen: 691 Aktien, 4.106 Trades ab
2012. Zeitpunktgenau: 759 Aktien (84 ausgeschiedene S&P-500-Firmen mit Kursen), 3.763 Trades.
**Keine Variante besteht, weder bei der Rendite noch beim Risiko, in keinem Universum.**

Je Trade gepaart gegen basis, Differenz in % des Budgets (t), heutige Listen / zeitpunktgenau:

| Variante | Differenz | Ø investiert | Trades > 10 % Verlust | Depot % p. a. gesamt | Rückgang |
|---|---|---|---|---|---|
| basis | – | 100 % | 17 % / 17 % | 14,5 / 11,1 | −26 / −29 |
| N1_verbilligen_05r | −2,34 (−8,1) / −2,01 (−7,7) | 63 % | 5 % / 5 % | 10,0 / 8,3 | −23 / −24 |
| N2_verbilligen_10 | −2,83 (−8,5) / −2,62 (−8,4) | 52 % | 3 % / 2 % | 9,3 / 6,8 | −23 / −23 |
| S1_gestaffelt_21t | −0,93 (−7,4) / −0,80 (−6,6) | 78 % | 15 % / 15 % | 13,1 / 10,2 | −26 / −26 |
| P1_aufstocken_1r | −1,34 (−8,7) / −1,30 (−8,5) | 69 % | 12 % / 12 % | 12,1 / 8,3 | −25 / −29 |
| P2_aufstocken_10 | −1,37 (−8,8) / −1,35 (−8,6) | 68 % | 12 % / 13 % | 11,9 / 8,0 | −26 / −29 |
| H1_halbieren_05r | −0,72 (−6,9) / −0,82 (−7,0) | 87 % | 10 % / 10 % | 12,9 / 9,0 | −27 / −30 |
| V1_vol_deckel | −0,48 (−4,1) / −0,32 (−3,6) | 94 % | 11 % / 13 % | 13,0 / 10,8 | −25 / −28 |

ETF 11,5 % p. a., Rückgang −19 %. Alle Differenzen in beiden Hälften negativ.

**Ergebnis:** Nachkaufen nach Verlust macht die einzelnen Verluste kleiner, aber nur, weil im Schnitt ein Drittel
bis die Hälfte des Geldes ungenutzt liegt; die Rendite fällt um 4 bis 5 Punkte im Jahr, und der Depot-Rückgang
wird kaum kleiner (−26 → −23). Gleiches Risiko bekäme man billiger mit kleinerer Position oder mehr ETF. Aufstocken
bei Gewinn und gestaffelt kaufen kosten Rendite ohne Risiko-Vorteil. Halbieren bei −0,5 R und der
Volatilitäts-Deckel senken weder den Rückgang um 5 Punkte noch halten sie die Rendite. Zeitpunktgenau liegt schon
die Grundregel mit 11,1 % unter dem ETF (11,5 %, nur 43 % der Läufe vorn), wie in Runde 14/19. Nichts in die App,
kein „Nachkaufen“-Hinweis. Was das Risiko wirklich senkt, bleibt der größere ETF-Anteil (Kern-Check).
Logs/CSVs: Projekt Aktien/find-stocks/.find_stocks_demo/runde20/.

# Runde 21: Unternehmensmeldungen (SEC 8-K) als News im Signal

**Anlass (9. 12. 2026):** Micron meldete den Neustart von 35 Mrd. $ Rückkäufen, Kurs +10 %, Composite-Rang 97 %,
aber noch 7 % unter der 200-Tage-Linie, also kein Signal. Noah möchte, dass News die Signale beeinflussen.

**Daten:** Yahoo liefert nur News der letzten Tage, für einen Rückblick unbrauchbar. Zeitpunktgenau und kostenlos
gibt es nur die SEC-Pflichtmeldungen 8-K (data.sec.gov/submissions) mit Meldedatum und Ereignis-Nummern, nur US.
Die Nummer sagt, was gemeldet wurde, nicht ob es gut ist. Die Richtung kommt aus der Kursreaktion gegen den S&P 500
vom Schluss vor dem Meldetag bis zum Schluss des ersten Handelstags danach. Bekannt erst an diesem Schluss.

**Vorab-Karte (fest vor dem Lauf):**

| Variante | Regel |
|---|---|
| basis | Standardregel momentum_trend, Mittel |
| L1_lockern_gut | nach guter Meldung (Item 2.02, Reaktion ≥ +2 %) reicht 10 Handelstage lang Kurs > 0,90 × MA200 |
| R1_news_rang | Saldo gute − schlechte Meldungen in 63 Handelstagen, z-Wert im Sektor, Gewicht 0,15 im Composite |
| V1_veto_schlecht | kein Einstieg 21 Handelstage nach schlechter Meldung (2.02 mit ≤ −2 % oder hartes Ereignis) |
| V2_veto_hart | kein Einstieg 63 Handelstage nach 1.03, 2.06, 3.01, 4.01 oder 4.02 |

Kriterium wie Runde 15: Depot nach Kosten und Steuern über ETF und Basis, ≥ 60 % der Läufe, beide Hälften über
dem ETF, je Trade gegen basis t > 2. Gewertet wird zeitpunktgenau (S&P-500-Mitglieder am Tag), heutige Listen nur
zur Information. Grenzen: nur US; Rückkauf-Meldungen stehen meist unter Item 8.01 ohne eindeutige Richtung und
sind daher nur über Quartalszahlen-Reaktionen erfasst (Kapitalrückfluss selbst trug in Runde 15 nicht, t 0,1).

```
python -m find_stocks.runde21 laden --db KOPIE.db
python -m find_stocks.runde21 test --db KOPIE.db --zeitpunktgenau --csv runde21
```

**Lauf Runde 21, 9. 12. 2026, echte Datenbank auf Noahs Mac (Kopie).** 570 US-Ticker, 165.367 8-K-Meldungen
(rund 6.500 je Jahr seit 2008), daraus 13.139 gute, 12.554 schlechte und 709 harte Ereignisse.
Zeitpunktgenau 581 Aktien, 2.966 Basis-Trades ab 2012. **Keine Variante besteht, in keinem Universum.**

Je Trade gepaart gegen basis, Differenz in % des Budgets (t), zeitpunktgenau / heutige Listen:

| Variante | gesamt | 2012–18 | 2019–26 | Depot % p. a. gesamt | Rückgang | Urteil |
|---|---|---|---|---|---|---|
| basis | – | – | – | 8,9 / 14,3 | −37 / −27 | |
| L1_lockern_gut | −0,01 (−0,1) / −0,01 (−0,3) | −0,05 / 0,00 | +0,03 / −0,02 | 8,3 / 14,1 | −36 / −28 | nein |
| R1_news_rang | +0,23 (0,5) / +0,35 (0,7) | +0,60 / +0,82 | −0,09 / −0,06 | 11,6 / 13,0 | −29 / −37 | nein |
| V1_veto_schlecht | −0,11 (−0,6) / −0,11 (−0,6) | −0,13 / −0,16 | −0,09 / −0,05 | 9,8 / 14,3 | −33 / −24 | nein |
| V2_veto_hart | −0,08 (−1,7) / +0,01 (0,2) | −0,10 / −0,01 | −0,07 / +0,04 | 8,4 / 14,3 | −36 / −29 | nein |

ETF 11,6 % p. a. (2012–18: 10,5, 2019–26: 13,3), Rückgang −19 %.

**Ergebnis:** Die Lockerung nach guten Meldungen ändert fast nichts (nur ~10 Trades mehr, Differenz 0). Das Veto
verhindert kaum Verluste: Nach schlechten Meldungen laufen die Signale im Schnitt so gut wie andere. Der
Meldungs-Saldo im Rang hilft nur 2012–18 und kippt 2019–26 (Depot heutige Listen 21,3 → 5,6 % p. a.), je Trade
nirgends t > 1,2. Wie Runde 2 (Kurssprünge) und Runde 15 (Gewinnüberraschung, Rückfluss): Was in Meldungen steckt,
ist im Kurs und damit im Momentum-Rang schon drin. News bleiben in der App Hinweis und Veto für sehr schlechte
Schlagzeilen, kein Teil der Kaufregel. Logs/CSVs: Projekt Aktien/find-stocks/.find_stocks_demo/runde21/.

# Runde 22: Neue Short-Regeln (festgelegt 9. 12. 2026, vor dem ersten Lauf)

**Anlass:** Noah sieht nie Short-Signale. Grund: Alle heutigen Short-Setups verlieren im Backtest nach Kosten
(Runde 11 Teil C: momentum_down −8,3 % je Trade), die App blendet sie aus. Noah: „dann entwickle neue Regeln“.
Umsetzung bei Trade Republic nur über Knock-out-Puts/Faktor-Shorts, daher immer mit Turbo-Kosten
(`fees.knockout_cost_pct`: Finanzierung + Spread) und 1 € je Order.

**Teil A, Index-Shorts** (Turbo Put auf S&P 500 bzw. DAX; Daten: SPY, ^GDAXI). Signal am Tagesschluss, Einstieg
zur nächsten Eröffnung, Ausstieg zur Eröffnung nach dem ersten Schluss ohne Signal.

| Variante | Short, solange |
|---|---|
| A1_unter_ma200 | Index unter seiner 200-Tage-Linie |
| A2_ma200_nervoes | A1 und 20-Tage-Volatilität nervös (≥ 1,25 × Median des Vorjahres oder ≥ 25 % p. a.) |
| A3_ma200_12m | A1 und 12-Monats-Rendite des Index < 0 |
| A4_ma200_breite | A1 und weniger als 40 % der Indexaktien über ihrer 200-Tage-Linie |

**Teil B, Einzelaktien-Shorts**, zeitpunktgenau S&P 500 (nur Tage echter Mitgliedschaft, ausgeschiedene Firmen mit
Kursen dabei, `survivorship.prepare`). Einstieg zur nächsten Eröffnung, Ausstieg nach 63 Handelstagen oder am Stop
Einstieg + 3 × ATR22 (wie eine Knock-out-Barriere, Prüfung am Tageshoch, Lücke zum Eröffnungskurs). Je Aktie nur ein
offener Trade. Kennzahlen aus SEC EDGAR, nur was am Signaltag veröffentlicht war.

| Variante | Short, wenn |
|---|---|
| B1_verwaesserung | Aktienzahl ≥ 10 % über Vorjahr (Pontiff/Woodgate) und Kurs unter MA200 |
| B2_gewinnschock | Gewinnüberraschung SUE ≤ −1 und Kursreaktion auf die Zahlen ≤ −5 % gegen den Markt (Post-Earnings-Drift), erste 5 Handelstage, Kurs unter MA50 |
| B3_lotterie | Idiosynkratische Volatilität (60 T gegen Index) im obersten Zehntel und 12-1-Momentum im untersten Drittel des Index, Kurs unter MA200 |
| B4_belegt_im_baer | B1 oder B2, aber nur wenn der S&P 500 unter seiner 200-Tage-Linie liegt |

**Erfolgskriterium (je Variante, Trades ab 2012):**
- Teil A, je Markt: Ø netto je Trade > 0 in **beiden** Hälften (2012–2018, 2019–2026) **und** Summe aller Short-Renditen
  nach Kosten 2012–2026 > 0. Zusätzlich als Absicherung geprüft (nur Hinweis, kein eigenes Bestehen): Index + 50 % Short
  während des Signals gegen Index allein, Rendite p. a. und größter Rückgang.
- Teil B: Ø netto je Trade > 0 in **beiden** Hälften, 2012–2026 mit t ≥ 2, und Ø Alpha gegen einen Index-Short im
  selben Zeitraum > 0. Heutige Indexlisten laufen nur zur Information mit; es zählt zeitpunktgenau.

**Versuchszähler:** 4 Varianten A × 2 Märkte + 4 Varianten B = 12 Prüfungen. Bei 12 Prüfungen kann ein knappes
Bestehen Zufall sein; das wird im Urteil berücksichtigt.

**Folge (vorab):** Was besteht, wird Noah als Short-Regel vorgeschlagen und kommt nur mit seiner Zustimmung in die App
(Signal mit Turbo-Put-Plan). Was nicht besteht, kommt nicht in die App; die heutigen Short-Setups bleiben „nicht
belegt“ und ausgeblendet.

**Bekannte Grenzen:** Yahoo hat Kurse pleitegegangener Firmen meist nicht (gerade die besten Shorts fehlen, das
benachteiligt Teil B). SEC-Zahlen nur für US-Firmen. Turbo-Kosten geschätzt, Leihe/Hard-to-borrow nicht modelliert.
Index-Short gegen SPY (Total Return), also Dividenden gegen den Short gerechnet.

```
python -m find_stocks.runde22 --db KOPIE.db --aus runde22
```

**Lauf Runde 22, 9. 12. 2026, Datenbank-Kopie (Stand 6. 12.) mit SEC-Zahlen aus Runde 15.** Zeitpunktgenau: 583
S&P-500-Werte, davon 84 ausgeschiedene Firmen mit Kursen. **Keine der 12 Prüfungen besteht.**

Teil A, Index-Shorts je Trade nach Kosten (2012–2018 / 2019–2026), Summe 2012–2026:

| Variante | USA | DAX |
|---|---|---|
| A1_unter_ma200 | −2,7 / −2,6 %, Summe −89 % | −1,9 / −1,8 %, Summe −97 % |
| A2_ma200_nervoes | −3,1 / −2,0 %, −70 % | −2,6 / −1,6 %, −100 % |
| A3_ma200_12m | −2,4 / −3,6 %, −75 % | −2,5 / −2,9 %, −93 % |
| A4_ma200_breite | −1,9 / −3,4 %, −70 % | −1,7 / −1,3 %, −50 % |

Trefferquote 6 bis 27 %: Der Index fällt meist nur kurz unter die 200-Tage-Linie und dreht dann wieder, der Short
wird mit Verlust geschlossen. Nur 2007–2011 (Finanzkrise) waren einzelne Varianten im Plus (Info, nicht gewertet).
Als Absicherung (Index + 50 % Short) wird der größte Rückgang um 4 bis 13 Punkte kleiner, kostet aber 0,4 bis
3,5 Punkte Rendite im Jahr (2012–2026 gesamt 1,2 bis 2,8 Punkte).

Teil B, Einzelaktien-Shorts zeitpunktgenau, je Trade nach Kosten:

| Variante | Trades ab 2012 | 2012–2018 | 2019–2026 | t | Alpha | Treffer | Stop |
|---|---|---|---|---|---|---|---|
| B1_verwaesserung | 641 | −4,7 % | −4,1 % | −8,5 | −1,8 % | 28 % | 60 % |
| B2_gewinnschock | 421 | −4,4 % | −5,4 % | −8,1 | −2,2 % | 28 % | 63 % |
| B3_lotterie | 2.401 | −3,5 % | −4,2 % | −11,6 | −1,3 % | 31 % | 60 % |
| B4_belegt_im_baer | 346 | −7,4 % | −6,3 % | −9,6 | −2,7 % | 22 % | 66 % |

**Ergebnis:** Auch Short-Regeln aus belegten Anomalien verlieren nach Kosten klar, in beiden Hälften und sogar gegen
einen Index-Short (Alpha negativ). Die Anomalien wirken in der Forschung vor allem bei kleinen, illiquiden Aktien und
gleichgewichtet über tausende Titel; im S&P 500 mit Turbo-Kosten (~1,3 % je Trade) und Stop bleibt nichts übrig.
Sechs von zehn Trades enden am Stop, weil Short-Kandidaten sehr schwankungsfreudig sind. **Folge laut Vorab-Karte:**
Nichts in die App, Short bleibt „nicht belegt“ und ausgeblendet. Ergebnisse: Projektdateien find-stocks/runde22/.

# Runde 22b: Short-Regeln nachgeprüft (festgelegt 9. 12. 2026, vor dem Lauf)

**Anlass:** Noah: „sicher? recherchiere mal wie shorten funktioniert und dann schau nochmal“. Recherche
(HSBC „Finanzierungskosten“, Hong/Li/Ni/Scheinkman/Yan zu Days-to-Cover, Finominal/CFA „Shorting lousy stocks“,
Faber 10-Monats-Linie) ergab drei mögliche Schwächen von Runde 22:

1. **Turbo-Finanzierung:** Beim Turbo Put sinkt der Basispreis täglich um Referenzzins minus Marge; bei hohen Zinsen
   kostet der Put fast nichts oder bringt sogar Zins. Runde 22 rechnete pauschal 2,5 % p. a. Marge ohne Zins.
   Jetzt: Kosten = max(Marge − Referenzzins, 0,5 % p. a.) wie in der App (USA ^IRX, DAX EZB-Einlagensatz).
2. **Tägliche Index-Signale erzeugen Fehlsignale.** Profis prüfen Trendfolge meist nur am Monatsende (Faber).
3. **Stops und Haltedauer:** Studien messen Shorts ohne Stop über einen Monat. Runde 22 stoppte bei 3 × ATR22
   (60 % der Trades).

| Variante | Regel |
|---|---|
| A5_faber_monat | Index-Short, nur am Monatsende geprüft: Schluss unter der 10-Monats-Linie (Monatsschlüsse) → Short bis zum ersten Monatsende darüber |
| A6_faber_12m | A5 und 12-Monats-Rendite < 0 am Monatsende |
| B5_verwaesserung_1m | B1, 21 Handelstage, kein Stop |
| B6_gewinnschock_1m | B2, 21 Handelstage, kein Stop |
| B7_lotterie_1m | B3, 21 Handelstage, kein Stop |

Alle mit Kosten nach Punkt 1. Zusätzlich (nur Information): Runde-22-Varianten A1–A4 und B1–B4 neu mit Kosten nach
Punkt 1, und für alle Varianten die Rendite **vor** Kosten. Kriterien wie Runde 22 (A je Markt, B zeitpunktgenau).
**Versuchszähler:** 12 + 2 × 2 + 3 = 19 Prüfungen. Folge wie Runde 22.

```
python -m find_stocks.runde22 --db KOPIE.db --nachtest --aus runde22
```

**Lauf Runde 22b, 9. 12. 2026.** **Keine der 7 neuen Prüfungen besteht; die alten 12 bleiben auch mit richtiger
Zins-Finanzierung durch.** Die Zinsen ändern je Trade nur 0,05 bis 0,2 Punkte. Entscheidend: **Schon vor Kosten
verlieren alle Short-Regeln.**

| Variante | 2012–2018 netto | 2019–2026 netto | vor Kosten 2012–2026 | Treffer |
|---|---|---|---|---|
| A5_faber_monat USA (12 Trades) | −9,2 % | −6,7 % | −6,5 % | 0 % |
| A6_faber_12m USA (6) | −10,8 % | −7,6 % | −8,2 % | 0 % |
| A5_faber_monat DAX (13) | −6,0 % | −5,6 % | −4,3 % | 15 % |
| A6_faber_12m DAX (9) | −4,9 % | −16,5 % | −7,3 % | 0 % |
| B5_verwaesserung_1m (1.134) | −2,8 % | −2,9 % | −1,9 % | 37 % |
| B6_gewinnschock_1m (424) | −2,6 % | −2,8 % | −1,7 % | 37 % |
| B7_lotterie_1m (4.031) | −2,1 % | −2,6 % | −1,4 % | 42 % |

Die Monats-Regel schützt beim Halten von Cash (Faber), als Short aber verliert sie: Der Index steht am Monatsende
unter der Linie meist schon nach dem Rückgang und erholt sich danach (z. B. Short ab 1. 9. 2015, März 2020, Januar
2023). Ohne Stop und mit einem Monat Haltedauer verlieren die Einzelaktien-Shorts weniger, aber auch vor Kosten und
gegen den Index (Alpha −1,2 bis −1,4 % je Monat). Das passt zu Finominal (CFA Institute 2023): Im S&P 500 brachte das
Shorten von teuren, schwachen, schwankenden oder schrumpfenden Aktien 2005–2022 nichts oder Verlust; die Belege für
Short-Anomalien kommen vor allem aus kleinen, teuren-zu-shortenden Aktien (Hong u. a., Days-to-Cover:
gleichgewichtet 1,2 % je Monat, wertgewichtet nur 0,6 %, vor Kosten). Grenze bleibt: 195 ausgeschiedene Firmen ohne
Yahoo-Kurse (Pleiten fehlen), das benachteiligt Shorts. **Folge:** unverändert nichts in die App.

# Runde 23: Buffett-Check (festgelegt 9. 12. 2026, vor dem ersten Lauf)

**Frage:** Hilft der „Buffett-Check“ (Faustregeln aus Mary Buffett/David Clark, „Warren Buffett and the
Interpretation of Financial Statements“, 2008, verbreitet als Tabelle von Brian Feroldi) als Filter für die
Signale oder als eigene Rangliste im Screener, wenn jede Zahl erst ab ihrer Veröffentlichung bekannt ist?

**Was neu ist gegenüber Runde 6 und 15:** Dort wurden Qualitätskennzahlen (ROA, Bruttogewinn je Bilanzsumme,
Gewinnwachstum, Verschuldung, Cashflow-Qualität) als z-Werte **im Sektorvergleich** getestet. Der Buffett-Check
nutzt dagegen **feste Schwellen** und zählt erfüllte Regeln, und er prüft Dinge, die bisher fehlten:
Kostenstruktur (Vertriebs-/Verwaltungs-, Forschungs- und Abschreibungskosten je Bruttogewinn), Zinslast je
operatives Ergebnis, Kasse gegen Finanzschulden, Investitionen je Gewinn, wachsende Gewinnrücklagen. Banken,
Versicherer, Versorger und Immobilienfirmen werden nicht geprüft.

**Regeln** (`find_stocks/buffett.py`, 12-Monats-Werte zum letzten Stichtag, Kern = ★):

| Regel | Schwelle |
|---|---|
| ★ Bruttomarge | > 40 % |
| Vertriebs- und Verwaltungskosten / Bruttogewinn | < 30 % |
| Forschungskosten / Bruttogewinn (keine Angabe = 0) | < 30 % |
| Abschreibungen / Bruttogewinn | < 10 % |
| Zinsaufwand / operatives Ergebnis (Verlust = nicht erfüllt) | < 15 % |
| ★ Nettomarge | > 20 % |
| ★ Gewinn positiv und über Vorjahr (statt EPS, Splits verzerren) | ja |
| ★ Kasse > lang- und kurzfristige Finanzschulden | ja |
| Verbindlichkeiten / (Eigenkapital + eigene Aktien) | < 0,8 |
| keine Vorzugsaktien | ja |
| Gewinnrücklagen über Vorjahr | ja |
| Netto-Aktienrückkäufe 12 Monate (Rückkauf − Ausgabe) | > 0 |
| ★ Investitionen / Gewinn (Verlust = nicht erfüllt) | < 25 % |

Weggelassen: Steuerquote. Voller Check = Anteil erfüllter Regeln (mindestens 9 messbar), Kern = Anteil der 5
Kern-Regeln (mindestens 4 messbar). Neue SEC-Posten in `edgar.EXTRA`: sga, rnd, dep, interest, stdebt, retained,
treasury, pref.

**Teil A (Labor, nur Information für die App):** IC mit der Rendite des Folgemonats für voll, Kern und jede Regel
einzeln, dazu Mehrrendite des besten und des schlechtesten Fünftels (Schutz vor schlechten Aktien). „Trägt“ = t > 2
und IC in beiden Hälften positiv.

**Teil B, Varianten (Versuchszähler 4):**

| Variante | Regel |
|---|---|
| B1_filter_kern | Kauf nur, wenn mindestens 60 % des Kerns erfüllt (oder nicht prüfbar) |
| B2_filter_voll | Kauf nur, wenn mindestens 50 % des vollen Checks erfüllt (oder nicht prüfbar) |
| B3_gewicht | Punkte (voll) als Sektor-z-Wert mit Gewicht 0,25 im Composite |
| B4_buffett_depot | eigenes Depot: am Monatsende oberstes Zehntel nach Punkten kaufen, unter dem obersten Fünftel verkaufen |

**Rahmen:** wie Runde 15 (513 US-Aktien der heutigen Indexlisten, 3 Plätze, 1.600 € Start, Position 530 €, TR,
Steuern, 200 Läufe, Test ab 2012, Hälften 2012–2018 und 2019–2026), zweiter Lauf zeitpunktgenau mit
S&P-500-Mitgliedszeiten.

**Erfolgskriterium:** wie Runde 15 (Median nach Steuern über ETF und Basis, ≥ 60 % der Läufe über dem ETF, beide
Hälften über dem ETF, je Trade gepaart gegen die Basis t > 2, bei B4 Alpha je Trade t > 2) **und** im
zeitpunktgenauen Lauf Depot-Median über dem ETF und Alpha je Trade > 0.

**Folge (vorab festgelegt):** Besteht eine Variante, kommt sie als Filter bzw. Rangliste in die App (Noah
entscheidet). Besteht keine, zeigt die App den Check nur als Einordnung im Steckbrief mit dem Etikett „nicht belegt,
kein Kaufsignal“. Trägt die Schutz-Seite (schlechtestes Fünftel in beiden Läufen mit t < −2), darf die Karte das
als „belegt“ nennen.

```
python -m find_stocks.runde23 --db KOPIE.db --laden --sec-csv sec_facts_r23.csv.gz   # auf dem Mac (SEC)
python -m find_stocks.runde23 --db KOPIE.db [--zeitpunktgenau] [--nur-labor] [--csv ORDNER]
```

**Lauf Runde 23, 9. 12. 2026.** SEC-Daten neu geladen mit den Buffett-Posten (513 US-Aktien, alle mit CIK,
2,2 Mio. Zahlen), Kurse vom Mac. Nicht geprüft (Finanzen, Versorger, Immobilien): 132 Aktien (zeitpunktgenau 140).
Mit Wert am Jahresanfang 2012: 187, 2026: 291 Aktien; Median 58 % der Regeln erfüllt, 2026 erfüllen 106 Aktien den
Kern zu mindestens 60 %.

Teil A, IC mit der Rendite des Folgemonats (t), heutige Listen / zeitpunktgenau:

| Baustein | IC (t) heute | 1. / 2. Hälfte | bestes Fünftel % p. a. | schlechtestes Fünftel % p. a. (t) | IC (t) zeitpunktgenau | trägt |
|---|---|---|---|---|---|---|
| voller Check | −0,007 (−0,8) | −0,010 / −0,004 | −0,8 | **+5,4 (3,4)** | 0,000 (0,0) | nein |
| Kern | +0,004 (0,5) | +0,001 / +0,007 | −0,1 | +1,3 (1,2) | +0,007 (0,7) | nein |
| Vertrieb/Verwaltung < 30 % | +0,015 (1,5) | +/+ | +2,7 | −1,8 (−2,1) | +0,015 (1,4) | nein |
| Forschung < 30 % | −0,023 (−2,3) | −/− | −2,0 | – | −0,016 (−1,9) | nein (eher schädlich) |
| Zinslast < 15 % | −0,021 (−2,6) | −/− | −3,0 | +4,9 (4,0) | −0,014 (−1,6) | nein (eher schädlich) |
| Kasse > Schulden | +0,013 (1,6) | +/+ | +3,3 | −1,3 (−2,2) | +0,007 (0,9) | nein |
| keine Vorzugsaktien | +0,014 (2,5) | +/+ | +0,1 | – | +0,018 (2,8) | formal ja (fast alle erfüllen es, kaum Spreizung) |
| Netto-Rückkäufe | −0,005 (−0,8) | −/− | −1,5 | +4,5 (3,3) | +0,016 (2,5) | nur zeitpunktgenau |
| übrige (Bruttomarge, Abschreibungen, Nettomarge, Gewinn, Verschuldung, Rücklagen, Investitionen) | \|t\| ≤ 1,7 | | | | \|t\| ≤ 1,7 | nein |

Teil B, je Trade und Depot nach Steuern, Median % p. a. (Anteil der Läufe über dem ETF):

| Variante | Trades | gepaart vs Basis (t) | Alpha je Trade (t) | heute 2012–2026 (ETF 11,6) | 2012–18 / 2019–26 | zeitpunktgenau 2012–2026 | Alpha zeitpunktgenau (t) | Urteil |
|---|---|---|---|---|---|---|---|---|
| basis | 3.256 | – | +0,88 (2,0) | 14,3 (80 %) | 13,8 / 18,7 | 8,9 (10 %) | −1,01 (−1,2) | |
| B1_filter_kern | 2.038 | −0,64 (−1,2) | +0,01 (0,8) | 13,2 (74 %) | 14,3 / 16,9 | 10,9 (38 %) | −1,31 (−1,3) | nein |
| B2_filter_voll | 2.839 | −0,45 (−1,0) | +0,37 (1,0) | 14,9 (85 %) | 13,2 / 18,7 | 8,7 (13 %) | −1,24 (−2,0) | nein |
| B3_gewicht | 3.107 | −0,56 (−1,0) | +0,14 (0,5) | 15,2 (87 %) | 14,8 / 15,3 | 14,6 (82 %) | −0,96 (−1,8) | nein |
| B4_buffett_depot | 265 | – | +15,75 (2,0) | 16,0 (92 %) | 14,0 / 13,1 | 15,4 (94 %) | +12,55 (1,5) | nein, t 2,0 / 1,5 |

**Urteil:** Keine Variante besteht. Als Filter (B1, B2) und als Baustein (B3) macht der Check die einzelnen Trades
in beiden Läufen schlechter (gepaart t −0,5 bis −1,3). Die Schutz-Idee hält nicht: Das schlechteste Fünftel nach
dem vollen Check lief mit heutigen Listen sogar besser als der Durchschnitt (+5,4 % p. a., t 3,4), zeitpunktgenau
ohne Unterschied. Vor allem Zinslast und Netto-Rückkäufe zeigen verkehrt herum: Firmen mit Schulden und ohne
Rückkäufe liefen 2012–2026 nicht schlechter. Einzige Auffälligkeit ist B4 (eigenes Depot aus den Firmen mit den
meisten erfüllten Regeln, Haltedauer oft Jahre): im Depot in beiden Läufen klar über dem ETF, je Trade aber nur
t 2,0 bzw. 1,5 bei nur 265 Trades, 2019–2026 mit heutigen Listen unter der Basis, und der Median-Trade liegt unter
dem Index (−0,7 %). Das ist eher Glück einzelner langer Gewinner
als ein belegter Vorteil. Nebenbefund: zeitpunktgenau fällt die Basis 2019–2026 auf 6,1 % p. a. (heute 18,7 %),
die Überlebens-Verzerrung der heutigen Listen ist dort groß.

**Folge (vorab festgelegt):** Nichts in Regeln, Filter oder Screener-Rangliste. Der Check steht im Steckbrief nur als
Einordnung (`/api/buffett`, Karte „Buffett-Check“, US-Aktien) mit dem Etikett „nicht belegt, kein Kaufsignal“.
Logs und CSVs: Projekt Aktien/find-stocks/.find_stocks_demo/runde23/.
# Runde 25: Faktor-Momentum, also den gerade starken Faktor halten (festgelegt 10. 12. 2026, vor dem ersten Lauf)

**Frage:** Runde 16 hat feste Faktor-Beimischungen geprüft (keine besteht). Hilft es, den Faktor zu **wechseln**,
also jeweils den zu halten, der zuletzt gut lief? Anlass: Noah fragte, ob man mit Filtern die Zeitpunkte finden
kann, in denen eine Regel passt. Faktor-Momentum ist dafür die am besten belegte Form.

**Hypothese (Literatur):** Faktoren mit guter 12-Monats-Rendite laufen im Folgemonat weiter gut
(Ehsani/Linnainmaa 2022, Gupta/Kelly 2019, Arnott u. a. 2023). **Dagegen:** Asness u. a. (2017) „Contrarian factor
timing is deceptively difficult“; die Belege stammen aus Long-Short-Faktoren vor Kosten und vor Steuern. Bei uns ist
jeder Wechsel ein Verkauf mit Abgeltungsteuer.

**Daten:** wie Runde 16 (Ken French Developed, ab 7/1990, USD; echte Xetra-ETFs in Euro). Auswahl aus vier Faktoren
mit Developed-Stellvertreter: SCV, Value, Momentum, Qualität (Min-Vol nur USA, daher nicht). Abschläge je Faktor
(TER + Umsetzung) und Welt wie Runde 16. Signal am Monatsende t aus den Renditen der Monate t−11 bis t (nach
Abschlägen), gehalten im Monat t+1. Erst ab 7/1991 (11/1991, sobald Momentum 12 Monate hat).

**Varianten** (20 % „Rotationsteil“, 80 % Welt; Versuchszähler 4 plus Kontrolle 100 % Welt):

| Kürzel | Regel |
|---|---|
| R1_top1 | Rotationsteil im Faktor mit der höchsten 12-Monats-Rendite, monatlich geprüft |
| R2_top1_welt | wie R1, aber nur wenn dieser Faktor die Welt über 12 Monate schlägt, sonst Welt |
| R3_positiv | gleich verteilt auf alle Faktoren mit 12-Monats-Rendite über der Welt (Gupta/Kelly), keiner: Welt |
| R4_top1_quartal | wie R1, aber nur zum Quartalsende geprüft (weniger Wechsel) |

**Kosten:** je Wechsel 0,10 % Spread auf den umgeschichteten Betrag (zeitgewichtet und Sparplan), im Sparplan
zusätzlich 1 € je Order. **Sparplan** wie Runde 16 (500 €/Monat, 80/20, Vorabpauschale, Teilfreistellung 30 %,
1.000 € Freibetrag, Verkauf am Ende), aber: Fällt ein Faktor aus dem Rotationsteil, wird er **ganz verkauft**
(Gewinn versteuert, Verlust in den Topf) und der Erlös in den/die neuen gesteckt. Faktoren, die bleiben, werden nicht
ausgeglichen; neue Raten gehen nach der aktuellen Auswahl.

**Erfolgskriterium** (alle fünf, wie Runde 16): 1. Rotationsteil minus Welt monatlich nach Kosten (vor Steuern),
t > 2. 2. Mix in beiden Hälften (bis 6/2008, ab 7/2008) über der Welt. 3. Sparplan nach Steuern über der Welt.
4. Größter Rückgang Mix höchstens 2 PP tiefer als Welt. 5. Dieselbe Regel mit den echten ETFs (IS3S, IS3R, IS3Q,
ZPRV+ZPRX; Signal aus deren eigenen Kursen, ab 12 Monaten nach dem spätesten Start): Sparplan nach Steuern höchstens
0,5 PP p. a. hinter der Welt.
Nur berichtet: Wechsel pro Jahr, Anteil Monate je Faktor, 100 % Rotation statt 20 %, und zum Vergleich die beste feste
Beimischung aus Runde 16 im selben Zeitraum.

**Folge:** Nur eine bestandene Variante darf als Vorschlag in den Kern-Plan, und erst nach Noahs Entscheid. Sonst
bleibt der Kern 100 % Welt und das Thema Faktor-Timing ist abgeschlossen.

```
python -m find_stocks.runde25 --ordner DATEN_RUNDE16 [--csv ORDNER]
```

**Lauf Runde 25, 10. 12. 2026** (Daten aus Runde 16: Ken French Stand Oktober 2026, Xetra-Kurse 9. 12. 2026).
Spread gerechnet als 0,10 % **je Seite** (Verkauf und Kauf). Welt 11/1991–10/2026: 8,54 % p. a., Sparplan nach
Steuern 8,11 %.

| Variante | Rotation − Welt % p. a. (t) | Mix − Welt 1. / 2. Hälfte | Sparplan n. St. Mix (Welt) | Rückgang Mix (Welt) | Wechsel/Jahr | Echte ETFs ab 3/2016: Sparplan Mix (Welt) | Kriterien | Urteil |
|---|---|---|---|---|---|---|---|---|
| R1_top1 | +3,43 (2,86) | +1,08 / +0,47 | 8,70 (8,11) | −53,0 (−53,8) | 2,0 | 11,46 (10,74), t 1,0 | ✓✓✓✓✓ | besteht |
| R2_top1_welt | = R1 (der beste Faktor lag nie unter der Welt) | | | | | 11,38 (10,74) | ✓✓✓✓✓ | besteht (= R1) |
| R3_positiv | +1,73 (2,06) | +0,77 / +0,06 | 8,53 (8,11) | −53,2 (−53,8) | 3,7 | 11,04 (10,74), t −0,5 | ✓✓✓✓✓ | besteht knapp |
| R4_top1_quartal | +1,14 (0,97) | +0,46 / +0,08 | 8,20 (8,11) | −53,4 (−53,8) | 1,4 | 11,33 (10,74) | ✗✓✓✓✓ | nein |

R1 hielt SCV 34 %, Qualität 27 %, Momentum 23 %, Value 16 % der Monate. Feste 20-%-Beimischung im selben Zeitraum
zum Vergleich: Sparplan 8,03–8,32 %. 100 % Rotation (nur berichtet): R1 12,2 % p. a., Sparplan 10,23 % statt 8,11 %,
Rückgang −49,7 statt −53,8 %.

**Robustheit (nachträglich, nur berichtet, nicht Teil der Kriterien):**

| Prüfung (R1, Rotationsteil − Welt) | % p. a. | t | 1. / 2. Hälfte |
|---|---|---|---|
| Basis (12 Monate) | +3,43 | 2,86 | +4,99 / +2,02 |
| Signal einen Monat älter | +1,22 | 1,02 | +2,54 / +0,02 |
| Signal zwei Monate älter | +1,14 | 0,96 | +3,26 / −0,77 |
| Rückblick 1 / 3 / 6 / 9 / 18 Monate | +2,1 bis +2,8 | 1,9 bis 2,4 | 2. Hälfte −0,9 bis +0,8 |
| ohne SCV | +2,31 | 2,09 | +3,56 / +1,17 |
| ohne Momentum-Faktor | +3,80 | 3,85 | +5,51 / +2,25 |
| 1991–99 / 2000–08 / 2009–16 / 2017–26 | +3,2 / +6,1 / +2,3 / +2,1 | 1,4 / 1,9 / 1,5 / 1,0 | |
| Zufälliger Faktor je Monat (500 Läufe) | Mittel −0,94, 95 % ≤ +0,64, Bestwert +2,82 | | |

**Einordnung:** Formal bestehen R1 (= R2) und knapp R3, und mit den echten ETFs seit 2016 liegt R1 im Sparplan
0,7 PP p. a. vorn (t nur 1,0). Der Vorsprung hängt aber fast ganz am **letzten Monat**: Ist das Signal einen Monat
älter, bleiben +1,2 % (t 1,0) und in der zweiten Hälfte nichts. Die Überrenditen von SCV, Value und Qualität
gegenüber der Welt sind von Monat zu Monat positiv korreliert (0,12–0,15), das ist der eigentliche Effekt (passt zu
Ehsani/Linnainmaa: Faktor-Momentum ist am stärksten über einen Monat). Andere Rückblicke liegen in der zweiten Hälfte
um null, die Wirkung nimmt über die Jahrzehnte ab (seit 2017 t 1,0). Die Stellvertreter sind Papier-Portfolios
(oberstes Drittel, halbjährlich neu gebildet), die echten MSCI-Faktor-ETFs bilden sie für Qualität schlecht ab
(Runde 16).

**Folge:** Kandidat, aber kein Beleg, der für den Kern reicht. Nicht in die App ohne Noahs Entscheid. Vorschlag:
als Vorwärtstest mit den echten ETFs beobachten (wie Runde 9b), Auswertung nach 12 und 24 Monaten.

# Runde 25b: Faktor-Rotation als Vorwärtstest (festgelegt 10. 12. 2026, vor dem Start; Noahs Entscheid)

**Was:** R1 aus Runde 25 läuft ohne Geld mit (`find_stocks/faktorrotation.py`, Tageslauf-Schritt „Faktor-Rotation
beobachten“, Karte unter Screener › Lernen › Tests). Am Ende jedes Monats wird aus den echten Xetra-ETFs (IS3S, IS3R,
IS3Q, ZPRV+ZPRX je zur Hälfte) der Faktor mit der höchsten 12-Monats-Rendite gewählt und für den Folgemonat
eingefroren protokolliert (`fr_monate`). Erster gehaltener Monat: Januar 2027 (Wahl Ende Dezember 2026).

**Gemessen:** Rendite des Rotationsteils je Monat (nach 0,10 % Spread je Seite bei einem Wechsel) gegen den Welt-ETF
(VWCE) und gegen eine feste, gleich gewichtete Mischung der vier Faktoren, verkettet seit Start. Vor Steuern; die
Steuer der Wechsel kostete in Runde 25 rund 0,1 PP p. a. im Sparplan.

**Termine und Kriterium:** Zwischenstand am 10. 1. 2028 (12 Monate). Entschieden wird am 10. 1. 2029 (24 Monate):
Rotationsteil vor dem Welt-ETF **und** vor der festen Mischung. Sonst ist Faktor-Timing erledigt und der Kern bleibt
100 % Welt. Auch wenn es hält, geht nichts ohne Noahs Entscheid in den Kern-Plan (24 Monate reichen statistisch nicht
für einen Beleg, nur gegen einen klaren Widerspruch).

# Runde 26: Hebel in jungen Jahren (Lebenszyklus), festgelegt 10. 12. 2026, vor dem ersten Lauf

**Frage:** Noah spart klein (50 €/Monat) und lange. Bringt es nach Steuern mehr Endvermögen, in den ersten Jahren
ganz oder teilweise einen täglich gehebelten 2x-Aktien-ETF zu besparen, ohne dass die schlechtesten Verläufe
schlechter werden? Keine Aktienauswahl, sondern Risiko über die Lebenszeit verteilen.

**Hypothese (Literatur):** Ayres/Nalebuff („Lifecycle Investing“, 2008/2010): Junge Anleger haben fast ihr ganzes
Vermögen noch in künftigen Sparraten und sind deshalb über die Zeit schlecht gestreut; anfangs 2:1 gehebelt und
später ohne Hebel bringt mehr Erwartungswert bei gleichen oder besseren schlechtesten Fällen. **Dagegen:** täglicher
Hebel verliert bei hoher Schwankung (Volatilitätsabschlag), Finanzierungskosten, 1929–32 und 2000–09 hätten einen
2x-Fonds fast ausgelöscht; die Studie nutzte Kredit/Optionen, keine täglich gehebelten ETFs.

**Daten:** (A) USA monatlich 7/1926–10/2026 (Ken French Markt + risikofreier Zins), 30-Jahres-Sparpläne mit Start
in jedem Monat (rund 840 Fenster, überlappend). Täglicher 2x wird monatlich angenähert:
R2 = 2·r − r² − (rf + 0,3 %/12) − TER, also Volatilitätsabschlag (L²−L)/2·σ² mit σ² ≈ r² des Monats.
(B) S&P 500 täglich 2/1993–12/2026 (SPY inkl. Dividenden), echter täglicher 2x-Nachbau mit Finanzierung zum
risikofreien Zins + 0,3 % p. a., 20-Jahres-Fenster. Kosten: Welt-ETF TER 0,20 %, 2x-ETF TER 0,60 %. Steuer wie
Runde 16 (Vorabpauschale ab 2018, 30 % Teilfreistellung auch für den 2x-ETF, 1.000 € Freibetrag, Verkauf am Ende).
Währung USD, beide Seiten gleich betroffen.

**Varianten** (500 € ist egal, gerechnet wird je Sparrate; Kontrolle K0 = 100 % 1x):

| Kürzel | Sparplan |
|---|---|
| H1_voll | alle Raten in den 2x-ETF, nie verkaufen |
| H2_lebenszyklus | in den ersten 10 Jahren alle Raten in den 2x-ETF, danach alle in den 1x-ETF, nichts verkaufen |
| H3_haelfte | jede Rate halb 2x, halb 1x |

**Erfolgskriterium** (alle drei, je Variante, in A; B muss die Richtung bestätigen):
1. Median-Endvermögen nach Steuern mindestens 10 % über K0.
2. 5-%-Quantil des Endvermögens (schlechte Fenster) nicht unter dem von K0.
3. In B (20 Jahre, täglich echt) Median über K0 und 5-%-Quantil höchstens 10 % unter K0.
Nur berichtet: größter Rückgang des Depots, schlechtestes Fenster, Anteil Fenster vor K0.

**Folge:** Nur eine bestandene Variante darf als Idee für den Kern-Plan erscheinen, nach Noahs Entscheid und mit
deutlichem Risiko-Hinweis. Sonst bleibt der Kern ungehebelt.

```
python -m find_stocks.runde26 --ordner DATEN_RUNDE16 [--csv ORDNER]
```

**Lauf Runde 26, 10. 12. 2026.** 50 €/Monat, Endwerte nach Steuern in USD. **Nach der vorab festgelegten Rechnung
besteht keine Variante.**

| Variante | A: Median vs K0 | A: 5-%-Quantil vs K0 | A: schlechtester Rückgang | B (1993–2026, täglich): Median / 5 % vs K0 | Kriterien | Urteil |
|---|---|---|---|---|---|---|
| H1_voll | +16,7 % | −27,5 % | −96 % | +62 % / +5,5 % | ✓✗✓ | nein |
| H2_lebenszyklus | +6,7 % | −14,0 % | −96 % | +37 % / −2,9 % | ✗✗✓ | nein |
| H3_haelfte | +2,7 % | −9,9 % | −85 % | +31 % / +1,9 % | ✗✗✓ | nein |

K0 (30 Jahre, 18.000 € eingezahlt): Median 106.000 $, 5 % 69.000 $, Depot-Rückgang im Median −45 %, schlimmster −66 %.

**Wichtig, nachträglich geprüft (nur berichtet):** Die vorab gewählte Näherung für den täglichen Hebel (Abschlag r²)
ist zu streng. Am S&P 500 1993–2026 liefert sie 13,0 % p. a., der echte tägliche 2x-Nachbau 14,3 %. Mit dem daran
geeichten Abschlag 0,5·r² (14,3 %) sieht A so aus: H1 Median +52 %, 5 % −7 % (nein); **H2 Median +34 %, 5 % +2 %;
H3 Median +19 %, 5 % +0,2 %**, beide würden alle drei Kriterien erfüllen. Ob die Eichung für die 1930er stimmt
(viel höhere Tagesschwankung), ist offen. Schlimmster Depot-Rückgang bleibt −85 bis −96 % (1929–32), im Median −64
bis −77 %. Ein UCITS-Produkt gibt es: Amundi MSCI World (2x) Leveraged (FR0014010HV4).

**Einordnung:** Ob Hebel in jungen Jahren hilft, hängt an einer Annahme, die sich mit Monatsdaten nicht sauber prüfen
lässt. Sicher ist der Preis: Zwischendurch fällt das Depot fast sicher einmal um zwei Drittel oder mehr, und wer dann
verkauft, verliert alles, was der Hebel bringen sollte. **Folge:** nicht bestanden nach Vorab-Regel, Kandidat nach
geeichter Rechnung. Nichts in die App ohne Noahs Entscheid. Ein sauberer Test bräuchte Tagesdaten ab 1926
(Ken French Daily, auf dem Mac ladbar).

**Nachtest mit Tagesdaten ab 1926, 10. 12. 2026 (Mac, Ken French Daily, Stand CRSP 202610).** Echter täglicher
2x-Nachbau (2·r − (rf + 0,30 %) − 0,60 % TER, täglich), gleiche 845 Fenster à 30 Jahre. K0 kommt auf fast dasselbe
wie mit Monatsdaten (Median 104.800 $ statt 106.200 $), die Daten passen also zusammen.

| Variante | A täglich: Median vs K0 | 5-%-Quantil vs K0 | vor K0 in % der Fenster | Rückgang Median / schlimmster | Kriterien | Urteil |
|---|---|---|---|---|---|---|
| H1_voll | +89 % | +34 % | 99,8 % | −76 % / −95 % | ✓✓✓ | besteht |
| H2_lebenszyklus | +62 % | +35 % | 99,6 % | −73 % / −95 % | ✓✓✓ | besteht |
| H3_haelfte | +41 % | +20 % | 99,8 % | −64 % / −84 % | ✓✓✓ | besteht |

**Einordnung:** Mit den sauberen Tagesdaten bestehen alle drei Varianten, und zwar deutlich. Die Monats-Näherung r²
war viel zu streng. Drei Vorbehalte: 1. Bis etwa 1970 hingen Tagesrenditen positiv zusammen (ein guter Tag folgte
eher einem guten Tag). Davon profitiert ein täglich neu gehebelter ETF, heute ist dieser Zusammenhang weg. Im
modernen Teil B (SPY 1993–2026) liegt H2 im 5-%-Quantil knapp unter K0 (−2,9 %), H1 und H3 knapp darüber. 2. Der
Rückgang zwischendurch ist riesig, im Median zwei Drittel bis drei Viertel. Wer dann verkauft, hat den Vorteil weg.
3. Der Effekt hängt stark an der Datenfrequenz, das allein ist ein Warnsignal. **Folge:** besteht nach Vorab-Kriterien
im Nachtest, Kandidat. Nichts in die App und kein Sparplan-Vorschlag ohne Noahs Entscheid.

**Zusatzprüfung (nur berichtet, `find_stocks/runde26_check.py`):** Die Tages-Autokorrelation war bis in die 1990er
positiv (0,05 bis 0,29), seit 2000 ist sie negativ (2020er −0,15). Trotzdem bleibt der Vorteil, wenn nur spätere
Startjahre zählen:

| Start ab | Fenster | H1 Median / 5 % vs K0 | H2 Median / 5 % | H3 Median / 5 % | Rückgang H3 Median / schlimmster |
|---|---|---|---|---|---|
| 1926 | 845 | +89 / +34 % | +62 / +35 % | +41 / +20 % | −64 / −84 % |
| 1950 | 563 | +66 / +24 % | +44 / +25 % | +34 / +14 % | −65 / −73 % |
| 1970 | 323 | +103 / +29 % | +72 / +32 % | +51 / +15 % | −68 / −73 % |
| 1980 | 203 | +79 / +32 % | +64 / +35 % | +40 / +17 % | −68 / −72 % |

Der Vorteil hängt also nicht an der Zeit vor 1970. Die Fenster ab 1980 laufen aber großteils durch die starken
1980er/90er, und die negative Autokorrelation seit 2000 steckt nur im Ende der Fenster und in Teil B (SPY ab 1993,
20 Jahre: H2 5 % −2,9 %). Ergebnis bleibt Kandidat, der Preis ist ein zwischenzeitlicher Rückgang von zwei Dritteln.

# Runde 27: Insider-Käufe (SEC Form 4), festgelegt 10. 12. 2026, vor dem ersten Lauf

**Frage:** Lohnt es, US-Aktien zu kaufen, kurz nachdem Vorstände oder Aufsichtsräte selbst Aktien am Markt gekauft
haben? Bisher ungetestet (Runde 9 nennt Insider als „ungetestet“).

**Hypothese (Literatur):** Lakonishok/Lee 2001, Cohen/Malloy/Pomorski 2012 („opportunistische“ Insider), Alldredge/
Blank 2019 (Käufe mehrerer Insider): Insider-Käufe sagen Überrendite voraus, vor allem gemeinsame Käufe und kleine
Firmen. **Dagegen:** Der Effekt ist seit 2002 (Meldung binnen 2 Tagen) kleiner, sitzt in Nebenwerten, und neuere
Arbeiten finden nach Veröffentlichung kaum noch etwas für Nachkäufer.

**Daten:** SEC „Insider Transactions Data Sets“ (alle Form-4-Meldungen ab 2006), nur Käufe am Markt (Code P) von
Direktoren oder Officers, Meldetag = Signaltag. Kurse wie Runde 17/19 (S&P 500/400/600). Kauf zur Eröffnung am
Handelstag nach der Meldung, Verkauf nach 126 Handelstagen (rund 6 Monate). Höchstens ein Signal je Aktie in 6 Monaten.

**Varianten** (Versuchszähler 3):

| Kürzel | Signal |
|---|---|
| I1_kauf | mindestens 25.000 $ Käufe von Organen an einem Meldetag |
| I2_gruppe | mindestens 3 verschiedene Organe kaufen binnen 30 Tagen (je mindestens 10.000 $) |
| I3_chef | CEO, CFO oder President kauft mindestens 100.000 $ |

**Erfolgskriterium** (alle drei, S&P 500 zeitpunktgenau wie Runde 14/19): 1. Alpha je Trade gegen den S&P 500
(SPY, gleicher Zeitraum) nach Kosten, t (Monats-Cluster) ≥ 2 über 2012–2026. 2. Alpha in beiden Hälften (2012–18,
2019–26) positiv. 3. Depot (1.600 €, 3 Plätze, TR-Kosten, Steuer, Median von 200 Läufen) 2012–2026 über dem
Welt-ETF nach Steuern. Nur berichtet: heutige Indexlisten S&P 500/400/600 (Überlebens-Verzerrung).

**Folge:** Nur eine bestandene Variante darf als Vorwärtstest oder Signal vorgeschlagen werden, nach Noahs Entscheid.

# Runde 28: Superinvestoren nachkaufen (SEC 13F), festgelegt 10. 12. 2026, vor dem ersten Lauf

**Frage:** Bringt es etwas, Käufe bekannter Value-Investoren aus ihren 13F-Meldungen nachzubilden, die erst bis zu
45 Tage nach Quartalsende öffentlich werden?

**Hypothese:** Martin/Puthenpurackal 2008 (Berkshire nachkaufen schlug den Markt), Cohen/Polk/Silli 2010 („Best
ideas“: größte Positionen schlagen den Markt). **Dagegen:** 45 Tage Verzug, nur Long-Bestände zum Quartalsende,
und die Liste der Manager ist heute bekannt, **weil** sie gut waren (Verzerrung zugunsten der Regel).

**Daten:** SEC „Form 13F Data Sets“ (ab 2013), 18 Manager (Liste in `runde27.MANAGER`: Berkshire, Pershing Square,
Baupost, Appaloosa, Greenlight, Akre, Himalaya, Third Point, ValueAct, Duquesne, Lone Pine, Viking, Fairholme,
Southeastern, Tweedy Browne, Pabrai, Gardner Russo, Tiger Global). Nur Aktien ohne Optionen, erste Originalmeldung
je Quartal, Meldetag = Signaltag. Zuordnung Name → Ticker über SEC-Namensliste und Kurs-DB (Anteil wird berichtet).

**Varianten** (Versuchszähler 3): S1_neu = neue Position mit ≥ 1 % Gewicht, 12 Monate halten. S2_mehrere = Aktie
liegt neu bei mindestens 3 der Manager, 12 Monate halten. S3_top3 = die 3 größten Positionen je Manager, bis zur
nächsten Meldung halten.

**Erfolgskriterium und Folge:** wie Runde 27.

```
python -m find_stocks.runde27 laden-insider --ordner DATEN     # Mac
python -m find_stocks.runde27 laden-13f --ordner DATEN         # Mac
python -m find_stocks.runde27 rechnen --db KOPIE.db --ordner DATEN --aus ERGEBNIS
```

**Lauf Runde 27 und 28, 10. 12. 2026 (Mac).** Daten: 833.099 Insider-Käufe (Form 4, 81 Quartalsdateien), 906
13F-Meldungen der 18 Manager (2013Q2 bis Mai 2026, die neueste SEC-Datei liegt unter einem anderen Pfad und fehlt),
im Schnitt 60 % des Depotwerts einem Ticker zugeordnet (39 % Pershing bis 77 % Akre). DB-Kopie aus Runde 17
(917 S&P-500-Änderungen, Kurse 2006 bis Dez. 2026). **Keine der 6 Varianten besteht.**

| Variante | Trades (zeitpunktgenau) | Alpha je Trade, t | Alpha 2012–18 / 2019–26 | Depot 2012–26 vs ETF | Kriterien | nur berichtet: heutige Listen, Alpha (t) |
|---|---|---|---|---|---|---|
| I1_kauf | 2.276 | −0,95 %, t −0,4 | +0,21 / −1,93 | 11,7 vs 11,8 % | ✗✗✗ | +2,49 % (4,9) |
| I2_gruppe | 268 | −2,55 %, t −0,8 | −2,16 / −2,84 | 11,0 vs 11,4 % | ✗✗✗ | +3,42 % (2,5) |
| I3_chef | 576 | −1,23 %, t −0,8 | −0,11 / −1,88 | 8,0 vs 11,5 % | ✗✗✗ | +2,38 % (3,2) |
| S1_neu | 710 | +4,46 %, t 1,6 | +1,59 / +6,30 | 13,6 vs 11,0 % | ✗✓✓ | +7,00 % (2,8) |
| S2_mehrere | 163 | +2,22 %, t 0,8 | +0,31 / +4,10 | 10,6 vs 11,3 % | ✗✓✗ | +4,46 % (1,6) |
| S3_top3 | 1.859 | +0,05 %, t 0,8 | +0,25 / −0,10 | 13,1 vs 11,2 % | ✗✗✓ | +0,08 % (0,9) |

Depot = Median von 200 Läufen, % p. a. nach Steuern. Haltedauer Insider 6 Monate, S1/S2 12 Monate.

**Einordnung:** Insider-Käufe sehen nur mit den heutigen Indexlisten gut aus (t bis 4,9). Das ist
Überlebens-Verzerrung: Firmen, deren Vorstände kauften und die danach abstürzten, sind heute nicht mehr im Index.
Zeitpunktgenau ist das Alpha in allen drei Varianten negativ, im S&P 500 lohnt Nachkaufen nach Meldung nicht.
Bei den Superinvestoren kommt S1_neu (neue Positionen) am nächsten: +4,5 % je Trade, Depot über dem ETF, aber
t 1,6, 2012–18 nur +1,6 % und das Depot schlägt den ETF 2019–26 nur in 8 % der Läufe. Dazu kommt die vorab
genannte Verzerrung, dass die 18 Manager heute ausgewählt sind, weil sie gut waren. **Folge:** nicht bestanden,
nichts in die App. Kein Vorwärtstest vorgeschlagen.

# Runde 29: Depot gegen Marktrückgänge schützen (festgelegt 10. 12. 2026, vor dem ersten Lauf)

**Anlass:** Am 10. 12. 2026 fällt der US-Markt um ~2 % (CPI 3,7 %, Zinsangst, Unruhe um KI-Rechenzentren). Noahs
Hauptdepot (CSX, IEX, NDSN, nur Industriewerte, Mittel-Horizont) fällt mit. Noah: „es muss da doch eine Lösung
geben“. Schon durchgefallen: Marktampel/Breite/Index-Momentum (Runde 4), Bullen/Bären- und Makro-Sperren (11),
VIX-Sperre/-Skala (13), ML-Timing (14), Trailing-Stops (8/8b/8c), Nachkaufen/Halbieren/Vol-Deckel je Trade (20),
Index-Shorts als eigene Regel (22/22b). Offen sind Regeln auf **Depotebene**: Streuung der Positionen und eine
Absicherung, die die Aktien nicht anfasst (keine Verkäufe, also keine Steuer auf die Aktiengewinne).

**Basis:** Standardregel (momentum_trend, Mittel), USA + Deutschland, 3 Plätze, 1.600 €, TR-Kosten, Steuer,
zeitpunktgenau (S&P 500 mit Mitgliedszeiten). Heutige Indexlisten laufen nur zur Information mit.

**Teil A, Auswahl streuen** (gleiche Trades, nur andere Auswahl, wenn ein Platz frei ist):

| Variante | Regel |
|---|---|
| K1_sektor_max1 | höchstens eine Position je Sektor |
| K2_korr_06 | Kandidat fällt weg, wenn seine Tagesrenditen der letzten 126 Handelstage mit einer gehaltenen Position zu mehr als 0,6 korrelieren |
| B1_beta_12 | Kandidat fällt weg, wenn das Ø-Beta des Depots (252 T gegen den eigenen Index) mit ihm über 1,2 läge |

**Teil B, Absicherung auf Depotebene** (Aktien bleiben unverändert, dazu ein Absicherungs-Konto auf den S&P 500,
Nennwert = Absicherungsquote × Depotwert, täglich bewertet, Gewinn/Verlust monatlich abgerechnet und als
Termingeschäft versteuert, allgemeiner Verlusttopf):

| Variante | Regel |
|---|---|
| H1_put_dauer | immer gekauft: Put auf den S&P 500, 3 Monate, 10 % aus dem Geld, alle 63 Handelstage gerollt. Preis nach Black-Scholes mit Vola = VIX + 6 Punkte (Schiefe), Zins ^IRX, 3 % Spread auf die Prämie |
| H2_ma200_absichern | Short S&P 500 (Turbo Put) über 100 % des Depots, sobald der S&P 500 unter 98 % seiner 200-Tage-Linie schließt, bis zum ersten Schluss über der Linie |
| V1_vol_ziel | Volatility Targeting: Absicherungsquote = 1 − 15 % / Vola des S&P 500 (21 T, p. a.), zwischen 0 und 1, freitags angepasst, nur bei Änderung ≥ 0,1 |

Short-Kosten wie Runde 22b: Finanzierung max(2,5 % − Referenzzins, 0,5 %) p. a., 0,4 % Spread je Umschichtung,
1 € je Order. Entscheidung am Schluss, wirksam ab dem nächsten Tag.

**Ereignis-Filter um CPI/FOMC (nicht gerechnet, Begründung vorab):** Die Datenbank hat keine historischen Termine,
der Cloud-Container erreicht weder Fed noch BLS. Inhaltlich: Im Mittel-Horizont (Monate) verschiebt eine Kaufpause
von zwei Tagen nur den Einstieg; eine Absicherung über die Termine verliert laut Lucca/Moench (2015, „The
Pre-FOMC Announcement Drift“) eher, weil der Markt vor Fed-Terminen im Schnitt steigt. Nachholen nur, wenn Noah es will.

**Erfolgskriterium (je Variante, vorab):** „Schutz“ wie Runde 20, gemessen am Depot (Median von 200 Läufen, nach
Kosten und Steuern): größter Rückgang mindestens **5 Punkte kleiner als basis**, gesamt 2012–2026 **und** in beiden
Hälften (2012–2018, 2019–2026), bei höchstens **0,5 Punkten weniger Rendite p. a.** gesamt. **Bestanden** nur, wenn
zusätzlich das abgesicherte Depot gesamt **über dem Welt-ETF** liegt. Zeitpunktgenau zählt.
**Versuchszähler:** 6 Prüfungen.

**Folge (vorab):** Was besteht, wird Noah als Depot-Regel bzw. Absicherungshinweis vorgeschlagen und kommt nur mit
seiner Zustimmung in die App. Was nicht besteht, kommt nicht in die App. Ein reiner Warnhinweis „Klumpen in einem
Sektor“ ist auch ohne Renditebeleg vertretbar (Risiko, nicht Rendite), aber nur nach Rückfrage bei Noah.

**Bekannte Grenzen:** Put-Preise sind geschätzt (keine historischen Optionskurse); die Absicherung läuft in Dollar-
Punkten, Währung wie bei einem Quanto-Produkt ignoriert. Rückgang wird mit Monatsschlüssen gemessen, Tagestiefs
fehlen. Mit 3 Plätzen ist das Depot ohnehin stark gebündelt; Teil A kann deshalb wenig ändern.

```
python -m find_stocks.runde29 --db KOPIE.db --zeitpunktgenau --aus runde29
```

**Lauf Runde 29, 10. 12. 2026** (DB-Kopie runde8c/slim, US + DE, zeitpunktgenau, 200 Läufe, 3 Plätze, 1.600 €).
**Keine der 6 Prüfungen besteht.**

Depot nach Kosten und Steuern, Median % p. a. / größter Rückgang (Monatsschlüsse, Median der Läufe):

| Variante | 2012–2026 | 2012–2018 | 2019–2026 | schlägt ETF (Läufe) | heutige Listen 2012–2026 (Info) |
|---|---|---|---|---|---|
| basis | 13,3 % / −31 | 11,9 % / −18 | 12,2 % / −27 | 76 % | 11,9 % / −39 |
| K1_sektor_max1 | 12,4 % / −28 | 12,2 % / −16 | 12,9 % / −25 | 61 % | 14,6 % / −34 |
| K2_korr_06 | 12,9 % / −29 | 11,3 % / −19 | 13,1 % / −26 | 70 % | 12,3 % / −39 |
| B1_beta_12 | 11,6 % / −28 | 11,5 % / −17 | 10,3 % / −26 | 50 % | 11,3 % / −31 |
| H1_put_dauer | 9,1 % / −33 | 8,4 % / −18 | 6,1 % / −33 | 11 % | 7,4 % / −41 |
| H2_ma200_absichern | 7,6 % / −39 | 9,5 % / −21 | 2,2 % / −37 | 6 % | 6,1 % / −46 |
| V1_vol_ziel | 10,4 % / −33 | 10,2 % / −20 | 7,2 % / −30 | 30 % | 9,0 % / −41 |
| Welt-ETF | 11,7 % / −19 | 10,6 % / −13 | 13,5 % / −19 | | |

Nur auf den S&P 500 selbst (Info, vor Steuern, Tagesschlüsse 2012–2026): ohne Absicherung 14,5 % p. a. / −34 %,
Dauer-Put 9,9 % / −25 %, 200-Tage-Linie 8,8 % / −26 %, Vola-Ziel 11,7 % / −20 %.

**Einordnung:**
- Die Absicherungen tun beim **Index** genau das Erwartete: Rückgang −34 → −20 bis −26 %, Preis 3 bis 6 Punkte
  Rendite im Jahr. Beim **3-Aktien-Depot** machen sie den Rückgang sogar größer. Grund: Die großen Rückgänge des
  Depots kommen meist nicht vom Markt. Tiefpunkt des Depots (deterministischer Lauf 2019–2026) war Mai 2023, als der
  S&P 500 schon stieg (Momentum-Aktien drehten); der Markt-Tiefpunkt Sept. 2022 traf das Depot kaum (−15 % gegen −24 %).
  2020 sicherten Vola-Ziel und 200-Tage-Linie erst nach dem Absturz ab und verloren in der Erholung.
- Der Dauer-Put kostet ~4,7 % des Depots im Jahr und schützt nur bei schnellen Abstürzen (2020). 2022 fiel der
  Markt langsam, kein Quartal erreichte den Basispreis 10 % unter Kurs.
- **K1 Sektor-Grenze** ist die einzige Regel, die in **beiden Hälften** Rendite und Rückgang leicht verbessert
  (+0,3/+0,7 Punkte, Rückgang 2 Punkte kleiner) und mit heutigen Listen klar besteht (14,6 vs 11,9 %, −34 vs −39).
  Zeitpunktgenau gesamt aber −0,9 Punkte und nur 3 Punkte weniger Rückgang → nach Vorab-Kriterium nicht bestanden.
  Die App hat bereits ein Sektor-Limit für Kaufsignale (`limits.py`, bei 3 Positionen höchstens eine je Sektor) und
  die Klumpen-Ampel; dieses Limit ist damit nicht belegt, schadet aber auch nicht verlässlich.

**Folge laut Vorab-Karte:** Nichts davon kommt als Regel oder Absicherungshinweis in die App. Ein Warnhinweis
„Klumpen in einem Sektor“ für gekaufte Positionen nur nach Rückfrage bei Noah. Ergebnisse: Projektdateien
find-stocks/runde29/.

# Runde 35: Besser streuen bei ähnlicher Rendite (festgelegt 24. 12. 2026, vor dem ersten Lauf)

**Anlass:** Noahs Hauptdepot kaufte am 2. 12. 2026 drei Aktien am selben Tag, alle aus der Industrie (CSX, IEX, NDSN),
und fiel mit dem Markt. Noah fragt, wie sich das begrenzen lässt, ohne Rendite zu verlieren: eine Position je Branche,
mehr Plätze, gestaffelt kaufen, an schwachen Tagen nicht kaufen.

**Was es schon gibt:** Runde 29 prüfte „höchstens eine je Sektor“ nur mit 3 Plätzen (−0,9 Punkte Rendite, Rückgang
3 Punkte kleiner, nicht bestanden). Runde 20 prüfte das Staffeln **innerhalb** einer Position. Offen sind mehr Plätze,
Sektor-Grenze bei mehr Plätzen und das Staffeln **zwischen** den Positionen.

**Warum die App drei Industriewerte zuließ (am Code geprüft, kein Test; am 24. 12. nach dem Lauf berichtigt):** Bis zum
2. 12. mittags waren die Limits nur Warnungen, ein zweiter Klick buchte trotzdem. So kamen die drei Werte bei einem
Sektorlimit von 1 ins Depot (Commit 2e8278d, seitdem sperrt die App solche Käufe). Zuerst stand hier, das Limit selbst
habe drei erlaubt; das wäre nur für einen starken Sektor im ruhigen Markt möglich gewesen. Heute darf ein starker Sektor
2 von 3 Plätzen füllen.

**Basis:** Standardregel (momentum_trend long, Mittel-Horizont, Halteband, Notfall-Stop) unverändert, 3 Plätze ohne
Sektor-Grenze, USA + Deutschland, zeitpunktgenau (S&P 500 mit Mitgliedszeiten). Dieselben Trades für alle Varianten, nur
die Auswahl bei freiem Platz ist anders. Rechnung nach der Methodik vom 13. 12. 2026 (`depotsim` mit festem Zeitfenster,
Ränge nur über die Mitglieder des Tages). TR Bestpreis, Spread, ganze Stücke, Abgeltungsteuer mit Freibetrag.

**Teil A, Plätze und Sektor-Grenze** (3 × 3, die Basis ist eine davon, also 8 Prüfungen):

| Sektor-Grenze | 3 Plätze | 5 Plätze | 10 Plätze |
|---|---|---|---|
| frei | Basis | P5_frei | P10_frei |
| app: wie `limits.py` heute (1 bis 3 Plätze, sonst 2; +1 für starke Sektoren bei ruhigem Markt, −1 für schwache; höchstens die Hälfte der Plätze) | P3_app | P5_app | P10_app |
| max1: höchstens eine Position je Sektor, ohne Zuschlag | P3_max1 | P5_max1 | P10_max1 |

Startkapital **5.000 €** (Hauptrechnung, damit auch 10 Plätze über der Mindestposition von 200 € liegen), dazu
1.600 € und 1.000 € (Noahs Hauptdepot) zur Information.

**Teil B, Kaufzeitpunkt** (gerechnet auf P5_max1, 2 Prüfungen):

| Variante | Regel |
|---|---|
| E1_staffel | höchstens ein neuer Kauf je 5 Handelstage |
| E2_schwacher_tag | kein Kauf, wenn der Index des eigenen Markts am Signaltag 1 % oder mehr verloren hat; das Signal darf am nächsten Tag neu entstehen |

Dazu die **Starttag-Probe**: ein neues Depot an jedem Monatsanfang 2012 bis 2025, Ergebnis nach 12 Monaten. Gemessen
wird, wie schlecht ein unglücklicher Start ausgeht (10-%-Quantil über alle Starttage und Läufe).

**Gegenprobe (anderes Universum, nicht für die Entscheidung über die Variante, aber für das Vertrauen):** Teil A mit
Europa, Großbritannien, Schweiz/Norden, Kanada und Australien (heutige Listen). Dazu USA + Deutschland mit heutigen Listen.

**Kriterium Teil A** (Median von 200 Läufen, nach Kosten und Steuern, 5.000 €, gegen die Basis; die Grenzen standen
schon in der Ideen-Tabelle zu Runde 33):
1. Rendite 2012–2026 höchstens 0,5 Punkte pro Jahr unter der Basis, in beiden Hälften (2012–2018, 2019–2026)
   höchstens 2 Punkte darunter,
2. größter Rückgang 2012–2026 mindestens 5 Punkte kleiner und in keiner Hälfte größer.

**Kriterium Teil B** (gegen P5_max1): 10-%-Quantil der Starttag-Probe mindestens 2 Punkte besser **und** Rendite
2012–2026 höchstens 0,5 Punkte pro Jahr schlechter.

Berichtet wird außerdem das 10-%-Quantil der Läufe (wie schlecht Pech bei der Auswahl ausgeht) und der Abstand zum
Welt-ETF. „Bestanden“ heißt nur: gleiche Rendite mit weniger Risiko **als die Basis**, nicht besser als der ETF.

**Erwartung vorab:** Mehr Plätze verkleinern die Spanne zwischen Glück und Pech deutlich und den Rückgang etwas; die
mittlere Rendite bleibt ungefähr gleich, weil der Score innerhalb der Signale nichts voraussagt. Die Sektor-Grenze hilft
zusätzlich wenig. Staffeln und schwache Tage meiden verändern langfristig fast nichts.

**Versuchszähler:** 10 Prüfungen. **Folge:** Was besteht, wird Noah als Änderung der Limits vorgeschlagen und kommt nur
mit seiner Zustimmung in die App. Papier-Profil und laufende Vorwärtstests bleiben unberührt.

```
python -m find_stocks.runde35 --db KOPIE.db --zeitpunktgenau --aus runde35
python -m find_stocks.runde35 --db KOPIE.db --aus runde35                       # heutige Listen, Information
python -m find_stocks.runde35 --db KOPIE.db --markt eu uk ch_nord ca au --aus runde35   # Gegenprobe
```

**Lauf Runde 35, 24. 12. 2026.** Kurse aus der DB-Kopie runde8c/slim (bis 4. 12. 2026), für den zeitpunktgenauen Lauf
ergänzt um 82 ausgeschiedene S&P-500-Firmen mit brauchbaren Kursen (von 346; Yahoo, Sektoren aus der Kopie runde21).
758 Aktien, 4.523 Trades. Gegenprobe: 792 Aktien, 4.815 Trades, frisch von Yahoo. 200 Läufe, 5.000 €, nach Kosten und
Steuern. **Von 10 Prüfungen besteht eine: P5_frei (5 statt 3 Plätze, ohne Sektor-Grenze).**

Teil A, Median % pro Jahr / größter Rückgang 2012–2026 (Welt-ETF 12,1 % / −18):

| Variante | USA + DE zeitpunktgenau (zählt) | 2012–2018 | 2019–2026 | Urteil | Gegenprobe andere Länder | heutige Listen USA + DE |
|---|---|---|---|---|---|---|
| P3_frei (Basis) | 12,1 / −25 | 13,1 / −14 | 12,7 / −26 | | 9,8 / −37 | 13,3 / −30 |
| P3_app | 11,3 / −25 | 13,2 / −14 | 11,0 / −24 | nein | 10,1 / −36 | 14,2 / −30 |
| P3_max1 | 11,8 / −23 | 12,3 / −14 | 12,2 / −23 | nein (Rückgang) | 10,6 / −35 | 14,4 / −28 |
| **P5_frei** | **12,9 / −20** | **13,5 / −13** | **13,3 / −22** | **bestanden** | 10,7 / −32 | 13,7 / −23 |
| P5_app | 11,1 / −22 | 12,7 / −12 | 9,9 / −26 | nein | 13,3 / −31 | 13,4 / −23 |
| P5_max1 | 10,8 / −21 | 11,0 / −13 | 10,5 / −24 | nein | 12,7 / −32 | 12,8 / −21 |
| P10_frei | 12,2 / −19 | 13,2 / −13 | 10,4 / −24 | nein (2. Hälfte −2,3 statt −2,0) | 11,7 / −29 | 13,5 / −18 |
| P10_app | 9,7 / −18 | 9,9 / −12 | 9,9 / −19 | nein (Rendite) | 10,1 / −27 | 12,9 / −17 |
| P10_max1 | 9,4 / −17 | 11,5 / −10 | 8,2 / −19 | nein (Rendite) | 9,6 / −25 | 13,7 / −16 |

Pech bei der Auswahl (10-%-Quantil der Läufe, zeitpunktgenau): 3 Plätze 9,4 %, 5 Plätze 10,9 %, 10 Plätze 10,7 %.
Mit 1.600 € Start P3_frei 12,9 / −26 und P5_frei 13,5 / −21, mit 1.000 € 12,8 / −26 und 12,7 / −21. 10 Plätze
kaufen unter 2.000 € gar nichts, weil jede Position unter der Mindestgröße von 200 € läge.

Teil B (gegen P5_max1, zeitpunktgenau):

| Variante | % pro Jahr | Rückgang | nach 12 Monaten: Median | 10-%-Quantil | Starts mit Verlust | Urteil |
|---|---|---|---|---|---|---|
| P5_max1 | 10,8 | −21 | +9,7 % | −4,5 % | 20 % | |
| E1_staffel | 9,4 | −21 | +10,5 % | −4,8 % | 20 % | nein |
| E2_schwacher_tag | 11,8 | −24 | +9,8 % | −6,8 % | 24 % | nein |

**Einordnung:**
- **Mehr Plätze** ist der einzige Hebel, der in allen drei Datensätzen in dieselbe Richtung zeigt: Rückgang 5,7 / 4,9 /
  7,3 Punkte kleiner, Rendite 0,8 / 0,9 / 0,4 Punkte höher (die beiden USA-Datensätze überschneiden sich). Die Rendite selbst ist nicht belegbar besser (Differenz je
  Kalenderjahr t 0,6 und −0,1), „gleich“ ist die richtige Lesart. Die Gegenprobe verfehlt die 5 Punkte um 0,1.
- **Sektor-Grenze:** kein verlässliches Ergebnis. Bei 5 Plätzen kostet max1 zeitpunktgenau 2,1 Punkte im Jahr, bringt in
  den anderen Ländern 2,0 und kostet mit heutigen Listen 0,9; der Rückgang ändert sich um höchstens 2 Punkte in beide
  Richtungen. In den USA verdrängt sie Technologie und Industrie (Ø +6,5 bis +6,8 % je Trade) zugunsten von Basiskonsum
  und Immobilien (+0,9 bis +2,0 %). Das passt zu Runde 29. Die Grenze der App bleibt damit ein unbelegtes Sicherheitsnetz.
- **Staffeln und schwache Tage meiden** verhindern schlechte Starts nicht und bestehen nicht.
- **Gegen den Welt-ETF:** P5_frei liegt 0,8 Punkte darüber (67 % der Läufe), in den anderen Ländern 1,4 darunter. Von 264
  ausgeschiedenen Firmen fehlen die Kurse, die echten Zahlen sind also eher schlechter. Der ETF bleibt mit −18 % ruhiger.

**Nachgerechnet, nicht Teil des Kriteriums:** So wie die App kleine Depots führt (Positionen zu 20 %, Rest Bargeld ohne
Zinsen), zeitpunktgenau / andere Länder: 3 Positionen 8,5 / −16 und 7,3 / −26, 4 Positionen 11,2 / −18 und 9,7 / −29,
5 Positionen 12,9 / −20 und 10,7 / −32. Wer von 3 × 20 % auf 5 × 20 % geht, holt also Rendite, trägt aber auch etwas mehr
Rückgang, weil mehr Geld investiert ist.

**Grenzen:** ein einziger Kursverlauf, Rückgang mit Monatsschlüssen, `app` ohne Marktbreite, Zins-Vorsicht und
Länderlimit, 28 Trades (Gegenprobe 216) ohne Sektor-Angabe laufen ungebremst.

**Folge:** In der App ändert sich ohne Noahs Entscheid nichts. Vorgeschlagen wird: 5 Plätze statt 2 bis 3 für Depots ab
etwa 1.100 €. Heute lässt `limits.py` dort bei einem Stop-Abstand von 14 % nur 2 bis 3 Positionen zu (Gesamtrisiko).

**Entscheid, 24. 12. 2026:** Noah hat zugestimmt („Ja, bis zu 5 Aktien“). Eingebaut in `limits.py` (`small_depot`):

| Depot | ruhiger Markt | nervös | Bärenmarkt | Verlust, wenn alle Stops greifen (ruhig, TR) |
|---|---|---|---|---|
| ab 900 € | 4 | 3 | 2 | höchstens 120 € (bei 900 € 13,3 %), vorher 8 % |
| ab 1.100 € | 5 | 3 bis 4 | 3 | höchstens 150 € (bei 1.100 € 13,6 %, bei 2.000 € 7,5 %), vorher 6 bis 8 % |
| ab 5.000 € | wie bisher | | | |

- Der Betrag ist Positionen × Mindestposition (200 €) × 15 % Stop-Abstand. Das höhere Risiko gibt es nur für mehr
  Aktien: Mit 3 Aktien sind es 90 €, erst mit der vierten 120 € und mit der fünften 150 €. Mehr als 3 % des Depots darf eine einzelne
  angehobene Position weiterhin nicht riskieren (`risk.size_position`).
- **Marktlage:** Bisher bestimmte der schwächste aller 15 Märkte die Stufe. Am 24. 12. standen sieben davon unter ihrer
  200-Tage-Linie (etwa Korea und Japan), damit gälte dauerhaft „Bärenmarkt“ und auch mit der neuen Regel wären nur 2 bis 3
  Aktien möglich. Für diese Depots zählt deshalb die schwächere Stufe aus USA und Deutschland, den beiden Märkten des
  Tests. Am 24. 12. war das „nervös“ (USA), also 3 Aktien ab 900 € und bis zu 4 ab 1.100 €.
- **Probe mit echten Kursen** (Stand 4. 12. 2026, USA + DE, Testprofile, ruhiger Markt angenommen): 950 und 1.000 € ergeben
  4 kaufbare Aktien mit zusammen 100 und 112 € Risiko, 1.100 bis 1.600 € ergeben 5 mit 143 bis 145 €.
- **Nicht getestet, nur vorsichtig gewählt:** Bei diesen Depots dürfen höchstens 2 Aktien im selben Sektor liegen, auch im
  starken (vorher bis zu 3 von 5). Der Test sagt zur Sektor-Grenze nichts Verlässliches; die Grenze soll nur den Anlass
  dieser Runde verhindern. Auch die Abstufung nach Marktlage und das Länderlimit (im ruhigen Markt höchstens 3 von 4
  oder 4 von 5 Aktien aus einem Land, nur im Scan) sind ungetestet und unverändert.
- **Unberührt:** Papier-Profil (`autopilot`) und Signal-Journal rechnen ohne die neue Regel. Sonst kämen mehr Signale mit
  200 € statt der Standardgröße und damit höheren Kosten in den laufenden Vorwärtstest.
- Der Echtgeld-Versuch läuft damit als Version 2 weiter (Vermerk dort).

# Runde 24: Oliver Kells Regeln und „Bad stocks“-Warnzeichen (festgelegt 10. 12. 2026, vor dem ersten Lauf)

**Anlass:** Noah schickte Infografiken (Oliver Kell „983 % in einem Jahr“, „How to spot bad stocks“) und sagte
„erst prüfen“. Qualitäts-Kennzahlen allgemein sind mit Runde 6, 15 und 23 erledigt (keine besteht). Neu sind
(A) Kells Ein- und Ausstiege und (B) die sechs festen Warnzeichen als Ausschluss.

**Gegenpartei:** Kells 983 % sind ein einzelnes Wettbewerbsjahr (US Investing Championship 2020) mit Hebel und
Ermessen; ein Jahr belegt keine Regel. Kurze Ausbruchs-Trades mit engem Stop zahlen je Trade Gebühr, Spread und
Steuer; Breakout/Kurz verdiente in Runde 8b nach Kosten nichts. Warnzeichen wie „Gewinn > Cashflow“ (Accruals) und
schwache Margen waren in Runde 6/23 als Filter schädlich oder wirkungslos.

**Teil A, Regeln (alle Long, Kauf zur Eröffnung nach dem Signal, je Aktie eine Position):**

| Variante | Einstieg | Ausstieg |
|---|---|---|
| K1_base_break | Basis = 15 Tage davor, Hoch/Tief ≤ +15 %; Schluss über dem Basis-Hoch, über EMA10 und EMA20, EMA10 > EMA20; Volumen ≥ 1,5 × Ø 50 Tage | Stop = Tief des Signaltags (bei Lücke Eröffnung); Schluss unter EMA10 **und** EMA20 → Verkauf zur nächsten Eröffnung |
| K2_wedge_pop | Vortag Schluss an/unter der höheren EMA; Hochs der letzten 5 Tage unter denen der 5 Tage davor; Spanne der 10 Tage ≤ 4 × ATR14; Schluss über EMA10 und EMA20; Volumen ≥ 1,5 × Ø 50 Tage | wie K1 |
| K3_kell_voll | K1 oder K2 | wie K1, zusätzlich beim ersten Schluss ≥ EMA10 + 3 × ATR14 (Exhaustion Extension) die Hälfte zur nächsten Eröffnung verkaufen |
| K3r_risiko1 | wie K3 | wie K3; im Depot Kells Positionsgröße: 1 % des Depots Risiko bis zum Stop, höchstens ⅓ des Depots, bis 6 Positionen |

Kein Ranking, kein Marktfilter; bei knappen Plätzen zuerst höheres 12-1-Momentum (Kell kauft Marktführer).
Märkte us, de, ca (die Signalmärkte), dazu USA zeitpunktgenau (S&P 500 mit ausgeschiedenen Firmen). Vergleich:
eigener Index je Trade (Alpha), Depot 1.600 €, 3 Plätze, TR-Kosten, Steuern, 200 Läufe gegen den Welt-ETF, und die
Standardregel auf denselben Aktien.

**Kriterium A (je Variante und Markt):** ≥ 100 Trades ab 2012; Alpha je Trade in beiden Hälften (2012–2018,
2019–2026) > 0 und t ≥ 2; Depot-Median über dem ETF gesamt und in beiden Hälften, in ≥ 60 % der Läufe; Depot über
der Standardregel. **Bestanden** nur, wenn USA heute **und** USA zeitpunktgenau bestehen; de/ca zur Einordnung.

**Teil B, Warnzeichen (USA, SEC EDGAR zeitpunktgenau, TTM, gültig ab dem Tag nach der Meldung):** Bruttomarge
< 10 %, Umsatzwachstum < 2 %, Nettogewinn > operativer Cashflow, EBITDA-Marge (EBIT + Abschreibungen) < 3 %,
Nettomarge < 1 %, Zinsdeckung (EBIT / Zinsaufwand) < 1,5 (ohne Zinsaufwand keine Warnung). Gezählt nur bei
mindestens 4 prüfbaren Zeichen; Finanzen, Immobilien, Versorger nicht geprüft (Kauf erlaubt).

| Variante | Regel |
|---|---|
| W1_ein_zeichen | Standardregel, kein Kauf bei ≥ 1 Warnzeichen |
| W2_zwei_zeichen | Standardregel, kein Kauf bei ≥ 2 Warnzeichen |

Labor (nur Information): Folgemonatsrendite der Aktien mit ≥ 1/2/3 Warnzeichen und mit jedem Zeichen einzeln
gegen den Schnitt aller geprüften Aktien. **Kriterium B** wie Runde 23: Depot über ETF und Basis, ≥ 60 % der Läufe,
beide Hälften, gepaart je Trade t > 2, heute **und** zeitpunktgenau.

**Versuchszähler:** A 4 Varianten × 4 Läufe (us, de, ca, us zeitpunktgenau), B 2 × 2 = 20 Prüfungen.
**Folge:** Nichts in die App, bevor Noah das Ergebnis gesehen hat; auch bei „bestanden“ entscheidet Noah.

```
python -m find_stocks.runde24 kell --db KOPIE.db --aus runde24
python -m find_stocks.runde24 kell --db KOPIE.db --aus runde24 --zeitpunktgenau
python -m find_stocks.runde24 warn --db KOPIE.db --aus runde24            # braucht sec_facts aus Runde 23
python -m find_stocks.runde24 warn --db KOPIE.db --aus runde24 --zeitpunktgenau
```

**Lauf Runde 24, 10. 12. 2026 (Mac, DB-Kopie aus Runde 23 + sec_facts_r23).** **Keine der 20 Prüfungen besteht.**

Teil A, Kell, je Trade nach Kosten gegen den eigenen Index (2012–2026):

| Variante | USA heute | USA zeitpunktgenau | DE | CA | Treffer | Haltetage |
|---|---|---|---|---|---|---|
| Standardregel (Vergleich) | +0,88 % (t 1,9) | −1,01 % (t −3,1) | +1,68 % | +2,56 % | 40–47 % | ~100 |
| K1_base_break | −0,45 % (t −9,3) | −0,65 % (t −15,2) | −0,58 % | −0,26 % | 27–29 % | 13 |
| K2_wedge_pop | −0,32 % (t −4,4) | −0,62 % (t −10,1) | −0,42 % | −0,57 % | 24–29 % | 10 |
| K3_kell_voll | −0,48 % (t −13,0) | −0,67 % (t −18,9) | −0,56 % | −0,43 % | 26–28 % | 12 |

Depot 1.600 €, 3 Plätze, nach Kosten und Steuern, % p. a. 2012–2026 (ETF 11,6): USA heute K1 5,0 / K2 −4,4 /
K3 2,8 / K3r (1 % Risiko) −2,5, Standardregel 14,3; USA zeitpunktgenau K1 −2,1 / K2 −6,4 / K3 −5,5 / K3r −6,4,
Standardregel 8,9; DE und CA alle Kell-Varianten −6 bis −1 %. Größter Rückgang −41 bis −78 % (ETF −19 %). Gebühren
1.300–3.100 € über den Zeitraum statt ~210 € bei der Standardregel. Nur K1 USA 2012–2018 kam mit 10,0 % in die Nähe
des ETF (10,9 %).

Warum: Rund 1.000 Trades im Jahr, Haltedauer ~2 Wochen, nur gut jeder vierte Trade im Plus. Schon **vor** Kosten
liegen die Kell-Trades unter dem Index (Netto ≈ 0 % je Trade bei ~0,5 % Kosten, Index im selben Zeitraum +0,4 %).
Der enge Stop unter dem Tief des Signaltags wird in rund der Hälfte der Trades ausgelöst; Ausbrüche mit Volumen laufen
im Schnitt nicht weiter, als der Index ohnehin steigt. Kells Ergebnis (ein Jahr, Wettbewerb, Ermessen bei der Auswahl)
lässt sich als feste Regel nicht nachbauen.

Teil B, Warnzeichen (USA):

| | heute | zeitpunktgenau |
|---|---|---|
| Labor: Aktien mit ≥ 2 Warnzeichen, Folgemonat gegen Schnitt | **+8,4 % p. a.** (t 3,4) | +2,9 % p. a. (t 1,3) |
| Labor: ≥ 1 Warnzeichen | +1,6 % (t 2,0) | +0,3 % (t 0,4) |
| Labor: Gewinn > Cashflow | +0,1 % | −0,6 % (t −0,5) |
| Standard-Trades, die W1 sperrt: Ø netto | 9,2 % (übrige 5,2 %) | 6,6 % (übrige 3,6 %) |
| W1 je Trade gepaart | −0,74 PP (t −1,7) | −0,95 PP (t −2,5) |
| W2 je Trade gepaart | −0,45 PP (t −1,6) | −0,38 PP (t −1,9) |
| Depot W1 / W2 / Basis, ETF 11,6 | 16,0 / 14,4 / 14,3 | 9,8 / 7,7 / 8,9 |

Kein Warnzeichen trennt schlechte Aktien ab; Aktien mit Warnzeichen liefen im Folgemonat eher **besser** (heute
deutlich, zeitpunktgenau nicht belegt). Der Filter sperrt gerade Trades, die überdurchschnittlich liefen. Das bessere
W1-Depot „heute“ hängt an wenigen Ausreißern 2019–2026 (28 %) und kehrt sich zeitpunktgenau um (unter dem ETF, in
2019–2026 nur 3 % der Läufe über dem ETF). Passt zu Runde 6/23: Qualitäts-Ausschlüsse schaden den Momentum-Signalen.

**Folge:** Nichts in die App. Kell-Regeln nicht als Signal; Warnzeichen nicht als Filter. Ergebnisse:
Projekt Aktien/find-stocks/.find_stocks_demo/runde24/ (4 Logs, 16 CSVs).

# Runde 30: Eigene Anlagemodelle je Vermögensstufe gegen die Standardmischung (11. 12. 2026)

Frage (Noah): Die recherchierten Standardmodelle (fester Mix aus Welt-ETF und sicherem Teil, einmal im Jahr
zurücksetzen, Töpfe im Ruhestand) mit eigenen Regeln verbessern. Code: `find_stocks/runde30.py`, Daten:
`daten/runde30/` (Shiller-Reihe S&P Composite mit Dividenden, CPI und 10-Jahres-Zins ab 1871; Goldpreis ab 1972;
github.com/datasets, PDDL). Aufruf: `python -m find_stocks.runde30`.

Annäherungen: US-Aktien stehen für den Welt-ETF, alles in USD und real. Anleihen = 7-jährige Staatsanleihe aus der
10-Jahres-Rendite. Tagesgeld = 10-Jahres-Rendite − 1,5 Punkte (keine freie Reihe für kurze Zinsen). Shiller-Kurse
sind Monatsmittel; das glättet und schönt Trendregeln. Steuer: 26,375 %, Teilfreistellung 30 % auf Aktien-ETF,
Verlusttopf, Gold steuerfrei (physisch, > 1 Jahr), Tagesgeld-Zinsen jährlich besteuert, 0,1 % Kosten je Umschichtung.

**Kriterium:** gegenüber der statischen Mischung mit gleichem Ø-Aktienanteil in beiden Hälften (1926–1975,
1976–2026; Gold: 1972–1999, 2000–2026) entweder höhere Rendite nach Steuer bei nicht größerem Rückgang, oder
höchstens 0,2 Punkte weniger Rendite bei mindestens 5 Punkten kleinerem Rückgang. Das Fenster 1980–1999 (Start am
Gold-Hoch) und die rollierenden 10-Jahres-Fenster kamen nach dem ersten Lauf als Härtetest dazu.

| Modell | Ergebnis | Urteil |
|---|---|---|
| E1 Umschichten nur bei ±10 Punkten Abweichung statt jährlich | +0,17 / +0,12 Punkte Rendite gegen die statische Mischung mit gleichem Ø-Aktienanteil (Korrektur 13. 12. 2026, siehe unten), Rückgang 2,9 / 1,4 Punkte kleiner, ein Drittel weniger Umschlag | kleiner Vorteil, besteht knapp |
| E2 Crash-Reserve (55/45, nach −25 % +15 Punkte Aktien) | −0,35 / −0,27 Punkte, Rückgang größer | durchgefallen |
| E3 Bewertung (CAPE-Rang, 60 ± 15) | 1926–75 +0,07, 1976–2026 −0,01 Punkte; Rückgang einmal 2 Punkte größer, einmal 2 kleiner | durchgefallen (kein Effekt) |
| E4 Trend 10 Monate (Aktienteil halbieren) | +0,48 / −0,17 Punkte, Rückgang 5 / 2 Punkte kleiner, 36 % Umschlag | durchgefallen (zweite Hälfte, Datenglättung) |
| E5/E6 15 % Gold (55/30/15, Band ±10) | 1972–99 +0,36, 2000–26 +1,16 Punkte; Rückgang −23 statt −36 bzw. −24 statt −28 % | besteht, aber 1980–99 −1,5 Punkte; in 10-Jahres-Fenstern Rendite nur in 53 % besser, Rückgang in 73 % kleiner |
| E7 70/15/15 statt 80/20 | 1972–2026 6,2 statt 5,6 %, Rückgang −34 statt −43 % | wie E6: Risikobremse, kein sicherer Renditegewinn |
| Sicherer Teil: Anleihen statt Tagesgeld | 60/40 mit Anleihen 4,8 statt 4,0 % (1926–2026) | Anleihen besser, Tagesgeld-Reihe nur angenähert |
| Sparer: Stufen-Gleitpfad (85 % → 55 % Aktien mit dem Vermögen) gegen fest 67 % | Median 405 statt 424 Tsd., schlechteste 10 % 287 statt 278 Tsd., Median-Rückgang −57 statt −68 Tsd. € | Tausch: weniger Rückgang in €, etwas weniger Median |
| Ruhestand: Töpfe (3 Jahre Tagesgeld, 4 Jahre Anleihen, Rest Aktien) gegen feste Mischung mit gleichem Aktienanteil | 4 % Entnahme: pleite in 9,9 % statt 2,8 % der Startjahre; 4,5 %: 23,9 statt 11,3 % | Töpfe schlechter; Regel „Aktien nur nach Plus-Jahr verkaufen“ hilft nur bei 5 % |

**Folge:** Keine Timing-Regel (Crash-Reserve, CAPE, Trend) verbessert die Mischung verlässlich; das deckt sich mit
Runde 4 und 29. Was hilft, ist Struktur: Bandregel statt Kalender, Anleihen als sicherer Teil neben dem Notgroschen,
10–15 % Gold als Risikobremse (nicht als Renditequelle), im Ruhestand eine feste Mischung mit jährlichem Zurücksetzen
statt starrer Töpfe (Töpfe nur für 1–2 Jahre Entnahmen als Puffer). Nichts in die App; Ergebnis im Dokument
„Anlagemodelle nach Vermögensstufe“.

**Korrektur (13. 12. 2026, Gesamtprüfung):** Die ursprünglich genannten +0,29 / +0,26 Punkte für E1 waren der
Vorsprung gegen 60/40 mit jährlichem Zurücksetzen, nicht gegen die statische Mischung mit gleichem Ø-Aktienanteil,
die das Kriterium verlangt. E1 hält im Schnitt 62,3 % (1926–1975) bzw. 62,6 % (1976–2026) Aktien. Gegen diese
Mischung: 4,36 statt 4,19 % (+0,17 Punkte, Rückgang −48,1 statt −51,0 %) und 5,64 statt 5,52 % (+0,12 Punkte,
Rückgang −28,6 statt −30,0 %). Das Kriterium (höhere Rendite bei nicht größerem Rückgang, beide Hälften) ist
weiter erfüllt, das Urteil „besteht knapp“ bleibt. Nachrechnung: `runde30.simulate` mit `band({"eq": .6, "bd": .4}, .10)`
gegen `static` mit dem Ø-Aktienanteil von E1, je Hälfte.

# Runde 31: Dollar-Index als Warnsignal (festgelegt 13. 12. 2026, vor dem ersten Lauf)

**Anlass:** Noah zeigt ein Video mit der These: Steigt der US-Dollar-Index (DXY), wird weltweit Geld (Dollar-
Liquidität) knapp und Aktien fallen, also den DXY beobachten. Noah fragt, ob find-stocks das aufnehmen soll, und
will auch die Sharpe Ratio sehen. Schon durchgefallen: Makro-Sperren (Runde 11, nur „Wachstum + Trend“ als Hinweis),
VIX (13), Absicherungen auf Depotebene (29). Ein Dollar-Filter ist eine Regel derselben Art.

**Daten:** DXY (Yahoo `DX-Y.NYB`, seit 1971), S&P 500 TR und Kursindex (Yahoo), FRED: TB3MS (Zins USD),
DEXUSEU (Euro-Kurs seit 1999), IR3TIB01EZM156N (3-Monats-Zins Euroraum). Alle Regeln nur mit Schlusskursen bis zum
Vortag.

**Regeln** („Risiko aus“ = ganz in Bargeld bzw. keine neuen Käufe):

| Regel | Risiko aus, wenn |
|---|---|
| T0_trend | S&P 500 unter 200-Tage-Linie (Vergleich aus Runde 11, nicht mitgezählt) |
| D1_dollar_6m | DXY in 126 Handelstagen um mehr als 6 % gestiegen (die Zahl aus dem Video) |
| D2_dollar_trend | DXY über seiner 200-Tage-Linie |
| D3_dollar_3m | DXY in 63 Handelstagen um mehr als 4 % gestiegen |
| D4_dollar_und_trend | D2 **und** S&P 500 unter 200-Tage-Linie |
| D5_dollar6m_und_trend | D1 **und** S&P 500 unter 200-Tage-Linie |

**Teil A, ETF-Kern** (Rahmen wie Runde 11 Teil A: monatliche Entscheidung, 20 Läufe je Entscheidungstag, 0,2 % je
Wechsel, Steuer mit Teilfreistellung und Verlusttopf, Zinsen auf Bargeld versteuert). S&P 500 TR steht für den
Welt-ETF. Zweimal gerechnet: in USD 1990–2026 (Hälften 1990–2007, 2008–2026) und in Euro 1999–2026 (Hälften
1999–2012, 2013–2026), weil ein steigender Dollar für einen Euro-Anleger US-Aktien teurer macht und Verluste
teilweise ausgleicht.

**Teil B, Kaufsignale im Depot** (Rahmen wie Runde 29: Standardregel, USA + Deutschland, 3 Plätze, 1.600 €,
TR-Kosten, Steuer, zeitpunktgenau, 200 Läufe, 2012–2026, Hälften 2012–2018 und 2019–2026):
S1_sperre_dollar_6m (keine neuen Käufe bei D1), S2_sperre_dollar_trend (keine neuen Käufe bei D2),
A1_absichern_dollar_6m (Short S&P 500 über 100 % des Depots, solange D1 an ist, Kosten wie Runde 29).

**Kennzahlen:** Rendite nach Kosten und Steuern, größter Rückgang (Monatsschlüsse) und **Sharpe Ratio** (Monats-
renditen, p. a., ohne Zinsabzug, damit Depot, ETF und Bargeld-Regel denselben Maßstab haben).

**Erfolgskriterium (vorab):**
- Teil A, je Regel und Währung: Kriterium Runde 11 A (Rückgang gesamt ≥ 10 Punkte kleiner, Rendite gesamt höchstens
  1 Punkt unter Kaufen und Halten, in beiden Hälften Rückgang kleiner und Rendite höchstens 2 Punkte darunter)
  **und** Sharpe gesamt mindestens so hoch wie Kaufen und Halten.
- Teil B: Kriterium Runde 29 (Rückgang überall ≥ 5 Punkte kleiner als basis, Rendite höchstens 0,5 Punkte darunter,
  über dem Welt-ETF) **und** Sharpe gesamt mindestens wie basis. Zeitpunktgenau zählt.
- Versuchszähler: 10 (Teil A) + 3 (Teil B) = 13 Prüfungen.

**Folge (vorab):** Besteht eine Regel in Teil A in **beiden** Währungen, wird sie Noah als Hinweis für den ETF-Kern
(wie die Makro-Ampel) vorgeschlagen; besteht eine in Teil B, als Kaufsperre. Sonst kommt nichts als Signal in die
App. Eine reine Info-Anzeige des Dollar-Trends nur nach Rückfrage bei Noah.

**Bekannte Grenzen:** S&P 500 statt MSCI World (dieselbe Wahl wie Runde 11; der Welt-ETF ist zu ~70 % USA). Der DXY
misst den Dollar gegen sechs Währungen, Euro mit 58 %. Monatliche Entscheidung verpasst schnelle Wechsel.

```
python -m find_stocks.runde31 kern --aus runde31
python -m find_stocks.runde31 aktien --db KOPIE.db --zeitpunktgenau --aus runde31
```

**Lauf Runde 31, 13. 12. 2026** (Mac, Kern mit Yahoo/FRED; Depot mit DB-Kopie runde8c/slim, US + DE,
zeitpunktgenau, 200 Läufe). **Keine der 13 Prüfungen besteht**, auch nicht mit Sharpe.

Teil A, Median der 20 Läufe, Rendite % p. a. nach Kosten und Steuern / größter Rückgang / Sharpe:

| Regel | USD 1990–2026 | Euro 1999–2026 | Risiko aus (Tage) |
|---|---|---|---|
| Kaufen und Halten | 9,98 % / −55 / 0,78 | 8,01 % / −64 / 0,61 | 0 % |
| T0_trend (Vergleich) | 7,14 % / −31 / 0,69 | 7,47 % / −32 / 0,67 | 25 % |
| D1_dollar_6m | 8,87 % / −43 / 0,75 | 7,32 % / −50 / 0,59 | 15 % |
| D2_dollar_trend | 6,52 % / −34 / 0,75 | 5,09 % / −41 / 0,53 | 51 % |
| D3_dollar_3m | 7,88 % / −46 / 0,66 | 6,60 % / −55 / 0,52 | 16 % |
| D4_dollar_und_trend | 8,65 % / −47 / 0,72 | 7,29 % / −45 / 0,59 | 12 % |
| D5_dollar6m_und_trend | 9,94 % / −53 / 0,78 | 8,73 % / −53 / 0,66 | 5 % |

Teil B, Depot 2012–2026 (Median % p. a. / Rückgang / Sharpe; Welt-ETF 11,7 % / −19 / 1,0):
basis 13,3 / −31 / 0,7; S1_sperre_dollar_6m 13,1 / −27 / 0,8; S2_sperre_dollar_trend 7,1 / −31 / 0,5;
A1_absichern_dollar_6m 10,4 / −32 / 0,6. S1 verkleinert den Rückgang nur gesamt (2012–2018 gleich, 2019–2026 −1
Punkt) und bleibt unter der Sharpe des ETF.

**Einordnung:**
- Die Dollar-Regeln senken den Rückgang, kosten aber Rendite, und die Sharpe wird nirgends verlässlich besser als
  beim Halten. Die reine Dollar-Bewegung (D1, D3) ist schlechter als die alte 200-Tage-Linie des Index.
- D5 (Dollar 6 M > +6 % **und** S&P unter 200-Tage-Linie) hat dieselbe bzw. bessere Sharpe (USD 0,78 = 0,78; Euro
  0,66 gegen 0,61), ist aber nur an 5–6 % der Tage an und macht 1990–2007 den Rückgang größer (−53 gegen −47). Wenn
  D5 an ist, war die Rendite der nächsten 3 Monate im Schnitt −0,8 % (USD) bzw. −2,8 % (Euro), 55–64 % der Fälle im
  Minus, sonst +3 %. Als Warnzeichen also nicht nichts, als Regel zu selten und zu unbeständig.
- Aus Euro-Sicht hilft der Dollar-Filter noch weniger: Steigt der Dollar, gewinnt der ETF in Euro dazu.

**Folge laut Vorab-Karte:** Nichts kommt als Signal, Kaufsperre oder Ampel in die App. Eine Info-Anzeige des
Dollar-Trends nur, wenn Noah sie will. Logs: Mac, .find_stocks_demo/runde31/.

# Methodik-Änderung 13. 12. 2026: ehrlichere Backtest-Statistik

Anlass: Gesamtprüfung vom 13. 12. 2026 (Prüfer-Funde 5, 6, 14 und Vorbefund 3). Keine Regel und kein Signal ändert
sich; geändert wird, wie die Belege gerechnet werden. Alle Zahlen der Runden 1–31 oben sind mit der alten Rechnung
entstanden und bleiben als Protokoll stehen.

| Punkt | alt | neu |
|---|---|---|
| t-Wert (backtest.stats, research.evaluate, runde7/runde9 `t_alpha`) | jeder Trade eine unabhängige Beobachtung | Monats-Cluster: Trades je Einstiegsmonat mitteln, t über die Monatsmittel (`backtest.t_cluster`, wie Runde 15/19). Der alte Wert steht als `t_stat_naiv` / `t_alpha_naiv` daneben |
| Deflated Sharpe | Sharpe je Trade, n = Zahl der Trades | Sharpe der Monatsmittel, n = Zahl der Monate |
| Schwellen | robust: t ≥ 3, DSR > 0,95; Etikett: t ≥ 2 | unverändert, aber mit dem Cluster-t |
| Ausstieg bei Trendbruch, Zeitstop, Halteband (backtest.simulate) | Schluss des Signaltags | Eröffnung des nächsten Handelstags (wie live und Runde 9); Stop und Ziel weiter im Tagesverlauf |
| Indexrendite je Trade (Alpha) | ab Schluss des Kauftags | ab Eröffnung des Kauftags; bei Verkauf zur Eröffnung bis zur Eröffnung |
| ETF-Vergleich (vergleich.etf_buy_hold) | Freibetrag nur beim Verkauf am Ende; Vorabpauschale im Kaufjahr ohne Zwölftel, ab Kaufkurs | Freibetrag jedes Jahr im Dezember genutzt (Gewinn bis zum Freibetrag realisieren und zurückkaufen, 2 Orders + Spread, wie Runde 18 B; Schalter `harvest_allowance`, in den Depot-Vergleichen Standard); Vorabpauschale mit Zwölftel-Kürzung und Kurs zum 1. 1. |
| Zeitfenster Depot und ETF (depotsim) | erster Kauf bis letzter Verkauf der jeweiligen Variante | Periodenanfang bis -ende (`DepotConfig.start/end`); CLI: Backtest-Beginn bis letzter Kurstag; runde9: je Zeitraum |
| Platzgröße im Depot | Depotwert zum Einstand | Depotwert zum Marktwert (Vortagsschluss) |
| Rückgang, Sharpe, Jahrestabelle | Depot nach gezahlter Steuer, ETF vor jeder Steuer | beide als Wert nach Verkauf an dem Tag (Spread, Gebühr, Steuer auf den Buchgewinn, beim ETF auch gezahlte Vorabpauschalen-Steuer) |
| Regelwahl im Depot-Backtest (Horizont, Setups) | Statistik desselben Zeitraums (Vorausschau) | walk-forward: für Käufe im Jahr Y nur Trades, die vor dem 1. 1. Y geschlossen wurden; unter 30 Trades Standard-Horizont, Setup zugelassen. Alt: `find-stocks backtest --regelwahl-gesamt` (wird nicht gespeichert) |
| Rang im zeitpunktgenauen Lauf | über alle geladenen Aktien, auch spätere Indexmitglieder | nur über die an dem Tag gültigen Mitglieder (`factors.build(members=…)`, `research.prepare(members=…)`) |
| Monatszins (runde11.switch_sim, runde31) | Monatsmittel ab dem 1. des eigenen Monats | erst ab dem Folgemonat |

**Wirkung auf synthetischen Daten** (keine Kursdaten in der Prüfumgebung; Zufallsmarkt mit gemeinsamem Markt-Anteil,
30–40 Aktien, 11–12 Jahre, nur zur Richtung):
- t-Werte: bei Setups mit vielen gleichzeitigen Trades fällt t deutlich (z. B. 2,36 → 1,70, 1,61 → 0,93), bei wenigen
  Trades je Monat bleibt er ähnlich. Prüfer-Simulation: ohne echten Effekt |t| > 3 je Trade in rund jedem dritten
  Lauf, mit Monats-Clustern wie erwartet selten. Ein Setup, das vorher knapp „robust“ war (t 3,09), ist es nicht mehr.
- Ausstieg zur Eröffnung: Netto je Trade ändert sich um wenige Hundertstel Prozentpunkte; Haltedauer +1 Tag.
- ETF mit jährlichem Freibetrag: Prüfer-Rechnung p3 (8–12 % Rendite, 1.600–10.000 € Start) +0,3 bis +0,7 Punkte
  im Jahr nach Steuern; bei kleinen Depots ohne spätere Gewinne über dem Freibetrag kostet es nur die Ordergebühren.
- Depot mit alter Regelwahl, aber neuer Rechnung (Zeitfenster, Marktwert, Ausstieg, ETF): Median der Läufe in den
  zwei synthetischen Datensätzen 15,7 → 13,8 % bzw. 2,2 → 4,7 % im Jahr, also keine feste Richtung. Mit Regelwahl
  walk-forward ändert sich mehr (15,7 → 5,0 % bzw. 2,2 → 8,1 %), weil in den ersten Jahren die Standard-Horizonte
  gelten und danach je Jahr andere Horizonte gewählt werden.

**Echte Zahlen neu rechnen (Mac):**

```
bash werkzeuge/neu_rechnen.sh --profil NAME --runde9-db KOPIE.db [--laeufe 200]
```

Das Skript sichert die gespeicherten Zahlen (und die SQLite-Datei), rechnet `find-stocks backtest` für jede bisher
gespeicherte Depot-Variante neu (App-Statistik und Depot-Backtest werden dabei wie immer gespeichert), rechnet
runde9 (drei Regeln parallel) in einen Ergebnisordner und druckt eine Tabelle alt/neu: t, DSR und Urteil je
Setup/Horizont, Depot-Rendite, ETF-Rendite und Sharpe je Variante, Markt-Etiketten mit t naiv und Cluster-t. Die
Etiketten der App schreibt es nicht; der Befehl dafür steht am Ende der Ausgabe. Datenquellen: App-Datenbank
(Kurse der Signal-Märkte, Welt-ETF-Reihe, Devisen, für „zeitpunktgenau“ die Indexlisten) und für runde9 die Kopie mit
20 Jahren Kursen aller Märkte (`runde7 laden`). Laufzeit geschätzt: 10–20 Minuten je Backtest-Variante, runde9 1–3
Stunden (mit `--laeufe 50` deutlich kürzer).

**Nicht umgestellt** (andere Dateien, nur gemeldet): runde4.per_trade/runde4.depot und die übrigen Runden rechnen
ihre Tabellen weiter mit dem alten t; die Runden, die `research.prepare` zeitpunktgenau nutzen (runde4, 6, 8, 13–15,
19–24, 29, gewinnwachstum, spezial), geben `members` noch nicht an `prepare` weiter; `t_stat_naiv` wird nicht in
`backtest_stats` gespeichert (Spalte fehlt in db.py); die Sektor-Indizes in factors.build bleiben über alle geladenen
Aktien.

**Neurechnung mit neuer Methodik (13. 12. 2026, Mac, Kurse bis 6. 12. 2026).** App-Statistik (tr:bestpreis, 18
Setup/Horizont-Zeilen): Urteile unverändert. Robust bleiben nur long/mittel breakout (t naiv 6,7 → Cluster 4,8),
momentum_trend (9,1 → 6,1) und pullback (9,0 → 5,1); alle Shorts und alle long kurz/swing verlieren weiter nach Kosten.
Das Universum ist seit 1. 12. etwa dreimal so groß, alt/neu vermischt daher Methodik und Universum. Markt-Etiketten
(runde9, Standardregel): einzige Änderung de schwach → nicht belegt (t Alpha 2,3 → 1,9); us 1,9 → 2,4, „alle“ 6,9 → 6,1
weiter schwach; cn/in/kr/tw nicht in der Datenkopie. Logs: ~/.find_stocks/neu-rechnen-20261213-2208/host auf dem Mac.


# Runde 32: Gehebelter ETF mit Trendfilter gegen den ungehebelten ETF (festgelegt 14. 12. 2026, vor dem ersten Lauf)

**Frage:** Noah will etwas, das den Welt-ETF nach Steuern schlägt. Neu gegenüber Runde 26 (Hebel ohne Filter) und
Runde 4/11/29 (Trend ohne Hebel): 2x-ETF nur über seiner 10-Monats-Linie, sonst Tagesgeld, mit Steuer auf jeden Wechsel.

**Varianten** (Sparplan 50 €/Monat, Signal am Monatsende auf den 1x-Index, wirksam ab dem Folgemonat, Wechsel kostet
0,1 %, Verkauf realisiert Gewinn mit Teilfreistellung 30 % und Freibetrag, Tagesgeldzins voll versteuert, Vorabpauschale
wie Runde 26): K0 1x halten; H3 halb 1x/halb 2x (Referenz aus Runde 26); T1 1x/Tagesgeld; L1 2x/Tagesgeld; L2 2x/1x.
Versuchszähler 3 (T1, L1, L2). Linie fest 10 Monate, Werte 6/8/12 nur als Robustheitsprüfung.

**Kriterien (alle):** (1) A: USA täglich ab 1926, 845 Fenster à 30 Jahre, Median-Endvermögen ≥ +10 % gegen K0;
(2) 5-%-Quantil ≥ K0; (3) Median in beiden Hälften der Startjahre (≤ 1960 / > 1960) über K0; (4) Median-Rückgang höchstens
10 Punkte tiefer als K0; (5) B: SPY täglich 1993–2026, 166 Fenster à 20 Jahre, Median über K0 und 5-%-Quantil ≥ −10 %.

**Lauf 14. 12. 2026** (`python -m find_stocks.runde32 --ordner DATEN [--sma N]`, Daten Runde 16). Linie 10 Monate:

| Variante | A Median / 5 % vs K0 | A Rückgang Median (K0 −44) | B Median / 5 % vs K0 | Kriterien | Urteil |
|---|---|---|---|---|---|
| T1_1x_trend | −31 % / −19 % | −23 | −11 % / −4 % | ✗✗✗✓✗ | nein |
| L1_2x_trend | +72 % / +13 % | −46 | +42 % / +38 % | ✓✓✓✓✓ | besteht |
| L2_2x_oder_1x | +73 % / +30 % | −56 | +58 % / +41 % | ✓✓✓✗✓ | nein (Rückgang) |
| H3 (Runde 26) | +41 % / +20 % | −64 | +31 % / +2 % | ✓✓✓✗✓ | nein (Rückgang) |

**Robustheit (nur berichtet), L1 gegen K0, A Median / 5 %:** Linie 6: +22 % / −29 % (nein); 8: +17 % / −32 % (nein);
10: +72 % / +13 % (ja); 12: +72 % / +33 % (ja). B ist bei allen Linien klar vorn (+42 bis +104 %).

**Urteil:** Formal besteht L1 mit der vorab festgelegten Linie. Aber das Ergebnis hängt an der Linie: Bei 6 und 8
Monaten fällt das 5-%-Quantil in A (1929–32 mit vielen Fehlsignalen und 2x-Hebel) 30 % unter den ungehebelten ETF.
Das ist **kein belastbarer Gewinner**, sondern ein Kandidat mit denselben Vorbehalten wie Runde 26 (Tagesdaten-
Nachbau, kein echtes Produkt mit Tracking-Fehler, ~45 Wechsel je 30 Jahre, USA-Daten, effektiv nur 3 unabhängige
30-Jahres-Zeiträume). Der Rückgang bleibt bei etwa −46 % (wie der ungehebelte ETF), nur im Mittel; schlimmster
Fall −64 %. Nichts in die App ohne Noahs Entscheid; als Vorwärtstest würde es ein Jahrzehnt dauern.


## Runde 32b: Linien-Ensemble (nach Runde 32 entwickelt, 14. 12. 2026)

**Idee (Noahs Wunsch, selbst entwickeln):** L1 hing an einer einzelnen Linie. Statt einer Linie mitteln: Anteil im 2x-ETF =
Anteil der Linien {6, 8, 10, 12 Monate}, über denen der 1x-Index am Monatsende liegt, Rest Tagesgeld (monatlich
angepasst, Übergewicht wird verkauft, Steuer anteilig auf den Gewinn, 0,1 % Kosten). **Ehrlicher Vorbehalt:** Entwickelt
*nach* Kenntnis der L1-Empfindlichkeit; deshalb zwei weitere Liniensätze (6–12 alle, 3/6/9/12) und ein fremder Markt als Gegenprobe.

`python -m find_stocks.runde32 --ordner DATEN --ensemble`. Sparplan 50 €/Monat nach Steuern, Median gegen 1x-ETF:

| Satz | A USA 1926 (30 J.): Median / 5 % | Hälften (≤1960 / >1960) | Rückgang Median (1x −44) / schlimmster | B SPY 1993 (20 J.): Median / 5 % | Rückgang B (1x −43) |
|---|---|---|---|---|---|
| E1 6/8/10/12 | +52 % / +0,1 % | +89 / +47 | −46 / −64 | +73 % / +64 % | −29 |
| E2 6–12 | +48 % / +0,6 % | +87 / +43 | −46 / −64 | +77 % / +67 % | −30 |
| E3 3/6/9/12 | +40 % / +4,1 % | +72 / +32 | −46 / −69 | +63 % / +52 % | −28 |

**Gegenprobe Developed World 1990–2026** (Ken French monatlich, 20-J.-Fenster, Hebel-Abschlag 0,5·r² bzw. streng r²): E1 Median
+59 % / +50 %, 5 % +53 % / +44 %, Rückgang −30 % gegen −49 %. Einzel-Linie L1 dort +41 % / +32 %.

**Urteil:** Alle drei Sätze erfüllen die Kriterien von Runde 32 (Rückgang höchstens 10 Punkte schlechter, in beiden Hälften
vorn), und die Aussage hängt nicht mehr an einer Linie. Das ist der bisher stärkste Kandidat gegen den ETF, **aber nicht
bewiesen:** Nachbau mit Tagesdaten statt echtem Produkt (Amundi MSCI World 2x, FR0014010HV4: Tracking, Finanzierung,
Handelbarkeit im TR-Sparplan offen), nach Kenntnis der Ergebnisse entwickelt, ~3 unabhängige 30-Jahres-Zeiträume, im
5-%-Quantil in A nur gleichauf mit dem 1x-ETF, Umschichtungen im Steuermodell stark vereinfacht (Tagesgeld ohne Freibetrag),
und die Rückgänge zwischendurch bleiben bei −46 % im Median, −64 % schlimmster Fall. Nichts in die App ohne Noahs Entscheid;
nächster ehrlicher Schritt wäre ein Vorwärtstest als Papier-Depot ab Januar 2027.

## Runde 32c: Hebel-Trend-Mix mit Anleihen als Ausweichanlage (eigene Entwicklung, 14. 12. 2026)

**Idee:** Im Ensemble von Runde 32b geht der Teil unter der Linie nicht ins Tagesgeld, sondern in einen Staatsanleihen-ETF
(Laufzeit 7 Jahre, aus der Shiller-10-Jahres-Rendite nachgebaut wie Runde 30, TER 0,1 %). Anleihen fallen in Aktien-
Bärenmärkten meist nicht mit; der Hebel-Teil läuft nur im Aufwärtstrend. Gold als Alternative getestet (nur ab 1972, Preis
monatlich, TER 0,2 %). Steuer der Ausweichanlage in der Hauptrechnung erst beim Verkauf (ohne Teilfreistellung), in der
strengen Rechnung jede positive Monatsrendite sofort mit 26,375 %.

Median Sparplan nach Steuern gegen 1x-ETF (Linien 6/8/10/12, 50 €/Monat):

| Ausweichanlage | A USA 1926, 30 J.: Median / 5 % | Hälften | Rückgang Median (1x −44) / schlimmster | B SPY 1993, 20 J.: Median / 5 % |
|---|---|---|---|---|
| Tagesgeld (32b) | +52 % / +0,1 % | +89 / +47 | −46 / −64 | +73 % / +64 % |
| **Anleihen** | **+97 % / +17 %** | +103 / +98 | −46 / −63 | **+105 % / +105 %** |
| Anleihen, Rendite laufend voll versteuert | +72 % / +1,5 % | +90 / +71 | −46 / −63 | +88 % / +87 % |
| Gold (nur 1972–2026, 30 J.) | +129 % / +34 % | +20 / +229 | −46 / −50 | (20 J.: +61 % / +12 %, 1. Hälfte −9 %) |

Gegenproben: 1941–1981 (Anleihen-Bärenmarkt, 20 J.) Anleihen +63 % / +10 % gegen Tagesgeld +52 % / +6 %. Developed World
1990–2026 (streng versteuert, Hebel-Abschlag 0,5·r²): +76 % / +70 %, Rückgang −30 % gegen −49 %.

**Urteil:** Bestes Ergebnis bisher und in allen Proben vorn, auch im Anleihen-Bärenmarkt der 1940er–80er und mit laufender
Steuer. Gold hilft im Median, ist aber in der ersten Hälfte schwach (Goldbärenmarkt 1980–2000). Vorbehalte wie 32b, dazu:
Anleihen-Reihe synthetisch (keine Kreditrisiken, kein echter ETF, Rendite ab 1871 aus Jahresdurchschnitten), 2022 mit
Aktien und Anleihen gleichzeitig im Minus ist in A/B enthalten, aber nur einmal; entwickelt nach Kenntnis von 32b. **Kandidat,
nicht bewiesen; nichts in die App ohne Noahs Entscheid.** Nächster ehrlicher Schritt: Vorwärtstest als Papier-Depot.

## Runde 32e: Wie weit trägt der Hebel mit 3x? Gibt es „25 % im Monat“? (14. 12. 2026, Noahs Wunsch)

`python -m find_stocks.runde32e --ordner DATEN_RUNDE16`. Täglicher 3x-Nachbau (3r − 2·(rf+0,3 %) − 0,75 % TER), USA 1926–2026, sonst wie 32c
(vier Linien, Anleihen als Ausweichanlage, streng versteuert, 50 €/Monat, 30 Jahre).

**Monatsrenditen der Anlage selbst:** 1x: bester Monat +39 %, ≥ 25 % in 3 von 1.204 Monaten. 2x: 17 Monate, schlechtester −51 %.
3x: 49 Monate ≥ 25 % (4 %), bester +150 %, aber 7 Monate ≤ −50 %, schlechtester −67 %. Ein Plus von 25 % **pro Monat dauerhaft** gibt es in keiner Reihe.

**Sparplan nach Steuern (Median gegen 1x-ETF, A):** 2x-Mix +72 % (5 % +1,5 %, Rückgang −46 / −63 %); **3x-Mix +235 %** (5 % −5,8 %,
Rückgang −66 / schlimmster −84 %). Endwert je eingezahltem Euro nach 30 Jahren: 1x 5,8 (5 %: 3,9), 2x-Mix 10,1 (3,9), 3x-Mix 19,7 (3,6); in keinem
Fenster unter der Einzahlung. Das sind grob 8 %, 11 % und 15 % im Jahr.

**Einordnung:** Mehr Hebel gibt mehr Median-Rendite, aber bei gleichem schlechtem Rand und tiefem Zwischenrückgang (−66 %, schlimmster −84 %).
Grenzen: ideale tägliche Nachbildung (kein Tracking-Fehler, keine Produktpause), 3x-UCITS-Produkte sind selten, 1929–32 hätten reale 3x-Fonds
mit Tagesbewegungen über 30 % ausgelöst werden können, Monatssignal. **Kein Kaufvorschlag;** als Experiment, nichts in die App.

## Runde 32d: Hebelanteil nach Depotgröße im Verhältnis zu den noch kommenden Raten (eigene Idee, 14. 12. 2026) – durchgefallen

**Idee:** Wie Lebenszyklus-Investieren, aber wertabhängig statt zeitabhängig: Hebelanteil = Trendanteil (32c) × min(1, c · noch kommende Raten / Depotwert);
je größer das Depot gegenüber der Zukunft, desto weniger Hebel; Band 10 Punkte. c vorab 1, Empfindlichkeit 0,5 und 2. Basis: 32c (Anleihen, streng versteuert).

**Ergebnis (Median gegen 1x-ETF, A USA 30 J. / B SPY 20 J. / Developed 20 J.):** 32c ohne: +72 / +88 / +76 %. c=1: −43 / −11 / +2 %. c=0,5: −53 / −25 / −14 %.
c=2: −34 / +4 / +21 %. Der Rückgang sinkt (−46 → −28 % in A bei c=1), aber das Depot wird mit 50 €/Monat schnell größer als die restlichen Raten, der Hebel
verschwindet früh und der Vorteil mit ihm. **Nicht bestanden, nichts in die App.** Eine Hebel-Obergrenze nach Depotgröße kostet hier mehr Rendite, als sie Risiko spart.

## Runde 32f: Hebel-Trend-Mix als Vorwärtstest (festgelegt 14. 12. 2026, Noahs Entscheid)

Papierdepot ohne Order, `find_stocks/hebeltrend.py`, Tabellen ht_monate/ht_state, Tageslauf-Schritt, `/api/hebeltrend`, Karte im Heatmap-Tab.
Regel: Monatsende, Anteil f = Anteil der Linien (6/8/10/12 Monatsschlüsse) unter dem Welt-ETF-Kurs; f im nachgebauten 2x-Welt-ETF
(2·r − Zins − 0,3 % − 0,6 % TER, Tagesrenditen des Welt-ETFs, Zins ^IRX), Rest in IEF (Dollar). Vor Steuern, Kosten 0,1 % je umgeschichtetem
Anteil. Start Januar 2027 (Wahl Ende Dezember 2026). Zwischenstand 10. 1. 2028, Entscheid 10. 1. 2031.
**Kriterium (vorab):** Mix über dem Welt-ETF und Rückgang höchstens 15 Punkte tiefer. Hält es nicht, bleibt der Kern 100 % Welt.
Nichts davon ändert Kern-Plan oder Signale.

# Echtgeld-Versuch Einzelaktien gegen den Welt-ETF (festgelegt 21. 12. 2026, vor dem Zwischenblick; Noahs Entscheid)

Kein neues Signal und keine Regeländerung: festgelegt wird, wie lange der Screener mit echtem Geld läuft und wann er
endet. Anlass: Runde 11 Teil B (Standardregel nach Kosten und Steuern 11,2 % pro Jahr gegen 11,5 % im Welt-ETF, mit
heutigen Indexlisten, also eher zu gut) und der realistische Depot-Backtest (zeitpunktgenau in 27 % der Läufe vor dem ETF).

- **Deckel:** Der Einzelaktien-Teil (Screener-Teil mit Cash) bleibt bei höchstens 10 % des Gesamtvermögens, wie die
  Obergrenze in der App (Kern › Stand). Kein Aufstocken über den Deckel, solange der Versuch läuft.
- **Regeln:** wie heute, Bullenfilter aus. Ändern sich Regel, Datenfilter oder Kriterien, beginnt eine neue Version mit
  eigenem Protokoll; der laufende Stand wird dabei getrennt ausgewiesen.
- **Messung:** `find-stocks vergleich` für die echten Profile: jeder Screener-Trade gegen denselben Euro-Betrag am selben
  Tag im Vanguard FTSE All-World, nach Gebühren, Spread und Steuern. Daneben der Vorwärtstest der Testprofile
  (`find-stocks journal`). Gezählt wird ab dem 1. 12. 2026.
- **Zwischenblick 1. 12. 2027:** Liegt der Screener-Teil mehr als 10 Prozentpunkte hinter dem Schatten-ETF, endet der
  Versuch und der Topf geht in den ETF.
- **Entscheid frühestens 1. 6. 2028** und erst mit mindestens 30 abgeschlossenen Signalen je mittelfristiger Regel
  (momentum_trend, breakout, pullback) im Vorwärtstest. Weiter nur, wenn der Screener-Teil nach Kosten und Steuern
  vor dem Schatten-ETF liegt. Sonst geht der Topf in den ETF.
- Ein positives Zwischenergebnis ändert nichts am Deckel; erst der Entscheid und danach Noah.

**Version 2, festgelegt 24. 12. 2026 (Noahs Entscheid nach Runde 35):** Echte Depots von 900 bis unter 5.000 € dürfen mehr
Aktien gleichzeitig halten (4 ab 900 €, 5 ab 1.100 €, höchstens 2 je Sektor). Version 2 beginnt mit dem ersten Kauf nach
dem Einspielen dieser Änderung. Käufe davor zählen zu Version 1 und werden getrennt ausgewiesen. Deckel, Messung,
Zwischenblick, Entscheid und alle Grenzwerte bleiben gleich und gelten weiter für den ganzen Versuch; Version 2 steht
zusätzlich einzeln daneben. Der Vorwärtstest der Signale ist nicht betroffen.

# Runde 33: Taugt die Kandidaten-Prüfung etwas? Schattenprotokoll statt Backtest oder ML (festgelegt 24. 12. 2026, vor dem ersten gezählten Tag)

**Anlass:** Die Kandidaten-Prüfung (`candidate_review.py`) bekommt Gewinnüberraschung, Schätzungsrevision und Free
Cashflow von Yahoo (`ertragsdaten.py`). Zu entscheiden war: Backtest, Machine Learning oder etwas Einfacheres?
Grundlage sind die in dieser Datei protokollierten Läufe. Kurse und Trades selbst liegen nicht im Repo, neu gerechnet
wurde nichts.

## Entscheid 1: kein Backtest

| Kennzahl | Was Yahoo liefert | Rückwirkend prüfbar? |
|---|---|---|
| Gewinnüberraschung | letzte 4 Quartale mit heutigem Stand | nein: Schätzung vor der Meldung nicht zeitpunktgenau belegt, 4 Punkte je Aktie |
| Schätzungsrevision 90 Tage | nur heute, 7, 30, 60, 90 Tage zurück | nein: keine Historie, morgen ist der heutige Stand weg |
| Free Cashflow 12 Monate | wenige Stichtage ohne Meldedatum | nein für Yahoo. Für US-Aktien zeitpunktgenau über die SEC, das war Runde 6 und 15 |

Verwandtes ist schon gemessen: SEC-Gewinnüberraschung (E) und Bewertung (V) hatten in Runde 15 im S&P 500 eine
Rang-Korrelation (IC) mit dem Folgemonat von 0,002 und 0,000 (heutige Listen), zeitpunktgenau −0,004 und 0,008. Im
S&P 400 zeitpunktgenau trugen in Runde 17 dagegen Bewertung (0,018, t 2,1) und Kapitalrückfluss (0,020, t 2,9).
Analystenschätzungen sind damit weder belegt noch widerlegt.

## Entscheid 2: Machine Learning jetzt nein

Das ist kein Vorurteil, sondern das Ergebnis von Runde 14 (45 Modelle, bis 1,4 Mio. Trainingszeilen):

- **Verzerrung:** M1 in den USA mit heutigen Indexlisten +3,0 % Alpha je Trade (alle Märkte +2,81 %, t 14,2),
  zeitpunktgenau im S&P 500 −0,39 % (t −2,5; beide t je Trade, also zu groß). Das Modell hat vor allem gelernt, wer
  überlebt hat. Je nach Datenkopie haben nur 10 bis 84 der ausgeschiedenen Firmen brauchbare Kurse.
- **Was dagegen spricht:** M1 lag zeitpunktgenau im Depot bei 15,1 % im Jahr, 80 % der Läufe über dem Welt-ETF (Regel
  10,3 %, 32 %). Das zählt hier nicht als Beleg: Alpha je Trade in beiden Hälften negativ, eine einzige Geschichte mit
  US-Vorsprung, 200 Läufe daraus sind keine 200 unabhängigen Proben.
- **Rauschen:** IC 0,012 bis 0,020, in 6 bis 7 von 15 Jahren negativ. Ein Trade streut im S&P 500 um rund 13 bis 18
  Prozentpunkte, über 11 Märkte um 25 bis 28 (aus Alpha, t und Zahl der Trades in Runde 14 zurückgerechnet).
- **Stichprobe:** 1,4 Mio. Zeilen klingen viel. 2012 bis 2026 sind aber nur rund 60 überschneidungsfreie Fenster von
  63 Handelstagen, und Aktien eines Tages fallen gemeinsam. Bei den neuen Kennzahlen ist die Stichprobe heute null.
- **Einfacher Vergleich:** Der feste Analysten-Score (Runde 15) liegt zeitpunktgenau unter dem Welt-ETF, die Regel in
  den meisten Läufen auch (Runden 3, 14, 15, 20, 21, 23: 8,9 bis 11,1 %). Ausnahme sind die Runden 8b und 29 mit 13,3
  gegen 11,7 %. Es gibt keine verlässliche einfache Regel, die ein Modell verfeinern könnte.
- **Hilfsaufgaben:** Auch dafür nein. Die Datenfehler aus dem Audit (Kurs in Pence geteilt durch Gewinn in Dollar,
  halbe Antworten, alte Stichtage) findet eine feste Prüfregel sicher und erklärbar. Für Marktphasen gibt es seit 2007
  nur eine Handvoll Bärenmärkte. Die einfachen Ampeln vor Aktienkäufen (Runden 4, 11 Teil B, 13, 29) haben nicht
  bestanden; bestanden hat nur die Makro-Ampel M5 für den Index (Runde 11 Teil A), und die ist eine feste Regel.

**Wiedervorlage ML** erst, wenn beides gilt: mindestens 24 Einstiegsmonate im Schattenprotokoll und H1 unten bestätigt.
Dann zuerst Ridge oder logistische Regression mit höchstens 6 Merkmalen gegen die feste Regel. Verworfen wird ML, wenn
dieses Basismodell in der letzten, unberührten Hälfte nach Kosten nicht vor der Regel und dem Welt-ETF liegt (t ≥ 2 über
Einstiegsmonate, Fenster überlappungsfrei oder mit Newey-West). Bei 24 Monaten sind das nur 12 Prüfmonate; realistisch
wird das erst später.

## Was realistisch mehr bringt (Rangliste)

| Rang | Ansatz | Beleg aus diesem Protokoll | Urteil |
|---|---|---|---|
| 1 | Datenqualität und zeitpunktgenaue Daten | Überlebens-Verzerrung kostet rund 2 Punkte im Jahr (realistischer Backtest 4. 12.; Runde 3: 0,6) und dreht das Vorzeichen des Alphas (Runde 3, 14); eine halbe Yahoo-Antwort löschte Qualität und Sektor einer Aktie im Bestand (im Audit nachgestellt, Häufigkeit unbekannt), an Qualität und Bewertung hängt rund ein Drittel des Composite | zuerst |
| 2 | Schattenprotokoll und Vorwärtstest | einziger Weg zu Revisionen und Überraschungen; jeder nicht gespeicherte Tag ist verloren | jetzt gestartet |
| 3 | Mehr Plätze statt 1 bis 3 | 10- bis 90-%-Band der Läufe +3,8 bis +10,8 % im Jahr (realistischer Backtest, S&P 500 zeitpunktgenau); bei der Trendfolge TF10 Ø-Trade +10 %, Median +1,6 % (Runde 9b); 17 Aktien mehr verschieben das Depot um 1,4 Punkte (Runde 13) | lohnt eine eigene Runde: senkt den Zufall, macht aus negativem Alpha kein positives. Bei 1.600 € kosten 10 Plätze 1,25 % statt 0,38 % Ordergebühr je Kauf und Verkauf |
| 4 | Feste Regeln aus Revision und Free Cashflow | V, Q, R, E einzeln ohne Wirkung im S&P 500 (Runde 15), V und R schwach im S&P 400 (Runde 17); Revisionen ungetestet | erst nach dem Vorwärtstest |
| 5 | Volatilitäts-Ziel, Sektor-Deckel | Vola-Ziel, Vola-Deckel und VIX-Skala nicht bestanden (13, 20, 29); ein Titel je Sektor auch nicht (29: −0,9 statt höchstens −0,5 Punkte Rendite, 3 statt 5 Punkte weniger Rückgang), das Limit gibt es schon | nichts Neues bauen |
| 6 | Machine Learning | siehe oben | nein |

## Vorwärtstest (Regelversion KP-1/E1)

- **Was gespeichert wird:** `kandidatenpruefung.tageslauf` führt drei Tabellen. `pruef_querschnitt`: jeden Handelstag
  24 Aktien des S&P 500, reihum in fester Zufallsreihenfolge, ohne Bezug zu Scan, Kapital oder Depot. `pruef_protokoll`:
  alle geprüften Long-Signale der App. `pruef_laeufe`: jeder Lauf mit Abbruchgrund, ausgelassenen und gesperrten
  Signalen, auch wenn kein Eintrag entstand. Je Eintrag: Stichtag, Erfassungszeit in UTC, Kursdatum, Kurs, die
  Kennzahlen mit Berichts- und Abrufdatum, Lücken mit Grund, Regelversion und die Rohwerte, die Yahoo morgen
  überschreibt (Schätzungen aller vier Perioden, Bilanz-Eckwerte, Marktwert). Der erste Eintrag des Tages gilt, nichts
  wird geändert oder nachgetragen. Einmal im Monat das Protokoll über die App herunterladen, das ist die Sicherung.
- **Warum ein Querschnitt:** Die Signalliste hat höchstens 25 Aktien je Profil, sortiert erst nach „fürs Depot
  umsetzbar“, dann nach Etikett, dann nach Score. Sie hängt also an Kapital, Depot, Limits und Broker, und sie ist zu
  klein: Bei einer realistischen Rangkorrelation von 0,03 fände sie einen echten Zusammenhang in 13 % der Fälle, der
  Querschnitt in 34 bis 60 % (Simulation unten). Kosten: 48 Abrufe je Handelstag. Drosselt Yahoo, bleiben die
  übrigen Aktien vorn in der Reihe und zählen nicht als „keine Daten“.
- **Kennzahl:** Schätzungsrevision 90 Tage für das am Stichtag laufende Geschäftsjahr. Ist das von Yahoo als „laufend“
  geführte Jahr schon zu Ende, aber noch nicht gemeldet, zählt das Folgejahr. Bis 100 Tage nach einem Aktiensplit gibt
  es keinen Wert, weil Yahoo alte und neue Stückzahl mischen kann.
- **Beginn:** Montag, 4. 1. 2027, letzter gezählter Einstiegsmonat Dezember 2028 (24 Monate). Einträge davor sind
  Probelauf und zählen nicht. Ändern sich die Regeln des Loaders, beginnt eine neue Regelversion; beide werden getrennt
  ausgewiesen.
- **Beobachtung:** jeder Eintrag des Querschnitts mit gültigem Wert. Einträge ohne Wert werden getrennt gezählt und
  keiner Gruppe zugeschlagen. Einstieg zur ersten Eröffnung in New York nach der Erfassungszeit, Ausstieg nach 63
  Handelstagen zum Schluss, ohne Stop (gemessen wird die Kennzahl, nicht der Ausstieg).
- **Kurse:** Einstieg und Ausstieg aus demselben, für die Auswertung vollständig neu geladenen Abruf. Das tägliche
  Nachladen lässt Dividenden unter 2 % weg (`data.py`). Der Kurs im Protokoll dient nur der Kontrolle, die gespeicherte
  Reihe nur für Aktien, die Yahoo inzwischen nicht mehr führt.
- **Aktien ohne Kurs am Ausstiegstag** (Übernahme, Pleite, Umbenennung) bleiben drin: letzter Kurs, danach Rendite 0. Ihre
  Zahl wird genannt. Kippt das Urteil, wenn sie mit −100 % zählen, gilt „unentschieden“.
- **Maß:** Rangkorrelation (Spearman) je Einstiegsmonat zwischen Kennzahl und Rendite in Dollar minus S&P-500-ETF mit
  Dividenden (SPY) im selben Zeitraum, dann t über die Monatswerte mit Newey-West (2 Monate, die Fenster überlappen).
  Das braucht keine Schwelle. Der Unterschied zwischen besserer und schlechterer Hälfte in Prozentpunkten wird
  zusätzlich berichtet.

| | Kennzahl | Nullhypothese |
|---|---|---|
| H1 (einzige Prüffrage) | Schätzungsrevision 90 Tage im Querschnitt | Rangkorrelation ≤ 0 |
| B1 (nur Bericht) | dieselbe Kennzahl nur auf den Long-Signalen der App: erster Eintrag je Aktie mit gültigem Wert, dann 63 Handelstage Pause | – |
| B2 (nur Bericht) | Gewinnüberraschung im Querschnitt | – |
| B3 (nur Bericht) | Free Cashflow durch Marktwert im Querschnitt, ohne Finanzwerte und Aktien ohne bekannten Sektor | – |

- **Versuchszähler:** 1 Prüffrage, 3 Beschreibungen ohne Urteil. Drei gleichrangige Fragen hätten eine höhere Hürde und
  damit noch weniger Aussicht auf eine Antwort bedeutet.
- **Kritischer Wert:** t ≥ 2,3, nicht 1,7. Newey-West ist bei 24 überlappenden Monaten zu großzügig; mit 2,3 liegt der
  Fehlalarm in der Simulation bei 4 bis 5 %.
- **Zwischenprüfungen nur der Daten, 5. 4. 2027 und 3. 4. 2028:** Haben weniger als 60 % der Einträge einen gültigen Wert
  für H1, taugt Yahoo dafür nicht und der Test endet. Renditen werden an diesen Tagen nicht angesehen.
- **Auswertung einmal, 16. 4. 2029:** mindestens 20 Einstiegsmonate mit je 300 gültigen Werten, sonst „unentschieden“.
  **Bestätigt** bei t ≥ 2,3. Ein Vorschlag an Noah braucht zusätzlich, dass die bessere Hälfte nach Spread und 2 €
  Ordergebühr auf 530 € in Euro vor dem Welt-ETF liegt; auch dann kein Automatismus. **Widerlegt**, wenn die
  Rangkorrelation plus 2,3 Standardfehler unter 0,03 bleibt (bei 15 Prozentpunkten Streuung rund 0,7 Punkte zwischen
  besserer und schlechterer Hälfte in 63 Tagen, kaum mehr als Gebühr und Spread). **Unentschieden** sonst. Außer bei
  „bestätigt“ bleibt die Ebene reine Anzeige und wird nicht mit anderen Schwellen neu versucht.
- **Ehrliche Erwartung** (Simulation mit Zufallszahlen: 500 Aktien je Monat, 24 Monate, dazu ein gemeinsamer Stil-Effekt,
  der die Rangkorrelation je Fenster um 0,03 oder 0,06 streuen lässt):

| wahre Rangkorrelation | bestätigt | widerlegt | unentschieden |
|---|---|---|---|
| 0 | 4 bis 5 % | 34 bis 60 % | 36 bis 61 % |
| 0,03 | 34 bis 60 % | 4 bis 5 % | 36 bis 61 % |
| 0,05 | 65 bis 94 % | 0 bis 1 % | 5 bis 34 % |

  „Unentschieden“ ist also gut möglich und kein Urteil gegen die Kennzahl. Der sichere Ertrag ist das zeitpunktgenaue
  Archiv.
- **Bekannte Grenzen:** H1 gilt für große US-Aktien, nicht für die übrigen Märkte der App. Yahoo rundet Gewinne je Aktie auf
  Cent, eine Überraschung nahe 0 ist deshalb Rundung. Viele europäische Firmen melden halbjährlich und haben dort keine
  Überraschung. Die Trend-Ebene ist bei `momentum_trend` durch die Auswahl fast immer erfüllt und wird nicht geprüft.

```
python -m find_stocks.ertragsdaten lade SAP.DE NVDA     # Rohwerte holen und Bewertung zeigen (läuft sonst im Tageslauf)
python -m find_stocks.ertragsdaten stand SAP.DE         # nur gespeicherter Stand
```

## Ideen für eigene Runden (noch nicht festgelegt, Karte vor dem Lauf)

| Idee | Nullhypothese | Maß | Verworfen, wenn |
|---|---|---|---|
| Lücken in den Fundamentaldaten | fehlende Qualitätswerte ändern kein Kaufsignal | Aktien, die mit vollständigen Werten die Schwelle 0,90 über- oder unterschreiten, heutiger Stand, ohne Renditen | keine Aktie wechselt (dann reiner Anzeigefehler) |
| 10 statt 3 Plätze (nur Kurse nötig, zeitpunktgenau rückrechenbar) | gleicher Rückgang, gleiche Streuung | Median, 10-%-Quantil und Rückgang aus 200 Läufen nach Kosten und Steuern, Kapital 1.600 und 5.000 € | Rückgang weniger als 5 Punkte kleiner oder Median mehr als 0,5 Punkte schlechter |
| „Robust“ am Alpha statt am Netto (`backtest.robust`) | das Urteil trennt Können vom steigenden Markt, Zufallskäufe derselben Aktien und Haltedauer bekommen es selten | Anteil „robust“ bei 200 Zufallsauswahlen je Setup, alte Prüfung gegen Prüfung mit t des Alphas ≥ 3 | höchstens 5 % der Zufallsauswahlen sind mit der alten Prüfung robust (dann bleibt sie) |


# Runde 34: Etiketten je Markt gegen einen Index mit Dividenden (festgelegt 24. 12. 2026, vor dem ersten Lauf)

**Anlass:** Prüfung vom 24. 12. 2026. Aktienkurse sind um Dividenden bereinigt, 12 der 14 Vergleichsindizes aus
`markets.py` sind aber reine Kursindizes (13 von 15 Märkten, STOXX 600 zählt doppelt). Jede Aktie „schlägt“ sie schon
durch die Dividende: bei 3 % im Jahr um 1,25 Punkte je 100 Handelstage. Dazu kommt ein zu großer t-Wert:
Monats-Cluster behandeln Einstiegsmonate als unabhängig, die Trades laufen aber über viele Monate. Noah hat die
Neurechnung am 24. 12. 2026 beauftragt.

**Frage:** Welche Märkte behalten ihr Etikett „schwach“ oder „belastbar“, wenn der Vergleich Dividenden enthält und der
t-Wert die Überlappung berücksichtigt? **Nullhypothese:** kein Alpha gegen einen Index-ETF.

**Unverändert wie Runde 9 und 12:** Regel (momentum_trend long, Mittel-Horizont), heutige Indexlisten, Kurse ab 12/2006,
Test ab 2012, Hälften 2012–2018 und 2019–2026, Kosten TR Bestpreis, 530 € je Trade, Mindestzahl 100 Trades, Schwelle
t ≥ 2. Kein Handelssignal und keine Regel ändert sich.

**Neu 1, die Vergleichsreihe.** Je Markt ein handelbarer Index-ETF, Kurse um Ausschüttungen bereinigt (`auto_adjust`),
also „Ausschüttung sofort wieder angelegt“. Der ETF enthält seine laufenden Kosten und Quellensteuern, er ist damit
etwas leichter zu schlagen als der reine Index, aber genau das, was man statt der Aktien kaufen könnte. Ausgesucht nur
nach Länge, Lücken und Gleichlauf mit dem Index (tägliche und wöchentliche Korrelation), ohne eine Trade-Rendite zu
rechnen:

| Markt | bisher (ohne Dividenden) | jetzt (mit Dividenden) | Abstand im Jahr seit 11/2011 |
|---|---|---|---|
| us | SPY (mit) | SPY, unverändert | 0,0 |
| de | ^GDAXI (mit) | ^GDAXI, unverändert | 0,0 |
| us_mid | ^SP400 | IJH | +1,6 |
| us_small | ^SP600 | IJR | +1,6 |
| eu, ch_nord | ^STOXX | EXSA.DE | +2,8 |
| uk | ^FTSE | CUKX.L (thesaurierend) | +3,8 |
| jp | ^N225 | 1330.T | +1,8 |
| au | ^AXJO | STW.AX | +3,7 |
| ca | ^GSPTSE | XIC.TO | +3,0 |
| cn | ^HSCE | FXI (FTSE China 50, in Dollar; der Hongkong-Dollar hängt fest am Dollar) | +3,6 |
| asien | ^HSI | 2800.HK | +3,2 |
| in | ^NSEI | NIFTYBEES.NS (thesaurierend) | +0,9 |
| kr | ^KS11 | 069500.KS (KOSPI 200) | +3,0 |
| tw | ^TWII | 006208.TW (ab 22. 6. 2012) | +5,2 |

Verworfen, weil die Reihe bei Yahoo kaputt oder zu kurz ist: ISF.L (keine einzige Ausschüttung), 1321.T und 1306.T
(Sprünge um Faktor 10 bis 100), 1329.T, 0050.TW (Sprung +75 % am 2. 1. 2014), 2828.HK (erst ab 4/2024), ^SP400TR, ^SP600TR,
^AXJT (leer oder zu kurz). Für China gibt es keine Reihe auf denselben Index; der Abstand enthält dort auch den
Unterschied der Indizes. Bei Taiwan gilt das ebenso (Taiwan 50 gegen breiten TAIEX).

Schutz gegen Datenfehler (`vergleichsindex.bereinigen`): Tage, an denen das Verhältnis ETF zu Kursindex um mehr als 5 %
vom Mittel (Median) der Tage davor und danach abweicht, fallen weg; springt das Verhältnis dauerhaft um mehr als 10 %,
zählt nur die Zeit nach dem Sprung. Hat ein Trade keine Vergleichsreihe, zählt er nicht mit (bisher zählte er still mit
Index = 0 %) und wird ausgewiesen. Fehlt sie bei mehr als 10 % der Trades eines Markts, gibt es für ihn kein Urteil.

**Neu 2, der t-Wert.** Weiter Mittel je Einstiegsmonat, Standardfehler aber nach Newey-West (1987, Bartlett-Gewichte) mit
mittlerer Haltedauer in Monaten (Handelstage / 21, aufgerundet) + 1 Verzögerungen. Simulation ohne echten Effekt (180
Monate, gemeinsamer Faktor 10 % Schwankung im Jahr, 100 Tage Haltedauer, 5 bis 20 Trades im Monat, je 4.000 Läufe):
|t| > 2 in 10 bis 12 % statt 14 bis 24 % der Läufe, |t| > 3 in 1 bis 2 % statt 3 bis 8 %. Sollwert wären 5 % und 0,3 %. Der
neue t-Wert ist also ehrlicher, aber weiter etwas zu groß.

**Urteil (vorab):** Für jeden Markt mit „schwach“ oder „belastbar“ (us, us_mid, eu, ch_nord, au, ca, cn, asien, in, tw):
- Alpha je Trade netto in **beiden** Hälften > 0 **und** neuer t-Wert 2012–2026 ≥ 2: Etikett bleibt.
- sonst: „nicht belegt“.
- Kein Markt wird in dieser Runde hochgestuft; „nicht belegt“ bleibt „nicht belegt“ und wird nicht nachgerechnet.
- Bei China muss das auch gegen 2800.HK gelten (Hang Seng), weil FXI einem anderen Index folgt. Es zählt das strengere.
- Der Depot-Teil der Skala vergleicht mit dem Welt-ETF, enthält Dividenden und wird nicht neu gerechnet.

**Kontrolle:** derselbe Lauf zusätzlich mit altem Index und altem t-Wert. Er soll die Größenordnung aus Runde 9 und 12
treffen und zeigt, ob ein Etikett wegen der Rechnung fällt oder wegen neuer Daten. Am Urteil ändert er nichts.

**Daten:** neu von Yahoo geladen am 24. 12. 2026 (`runde7 laden`). Abweichungen, weil Quellen in der Rechenumgebung gesperrt
sind: us ohne die rund 15 Nasdaq-100-Werte außerhalb des S&P 500; tw mit den 50 heute größten Firmen Taiwans nach
Börsenwert (Yahoo) statt der Taiwan-50-Liste.

**Folge (vorab):** Etiketten in `signal_evidence.yaml`. „Nicht belegt“ heißt in der App Warnung und Rang hinter belegten
Märkten. Das Papier-Profil (`autopilot.py`) kauft nur Signale ohne Warnhinweis, also keine mehr aus solchen Märkten; seine
Regeln ändern sich nicht, der Tag der Umstellung steht unten beim Ergebnis. Die laufenden Vorwärtstests (6b, 9b, 17b, 33)
behalten Vergleichsindex, Kriterien und Termine.

**Versuchszähler:** 10 Einstufungen, keine neue Regel. **Grenzen:** heutige Indexlisten (Überlebens-Verzerrung, macht das
Alpha zu groß), Schweiz/Skandinavien und Singapur gegen einen Index in anderer Währung (wie bisher). Ein Etikett, das
bleibt, ist deshalb eine Obergrenze und kein Beweis.

**Lauf 24. 12. 2026** (`python -m find_stocks.runde34 --db KOPIE.db`, rund 1.770 Kursreihen von Yahoo). Alpha je Trade netto in
Prozentpunkten, t in Klammern. „Bisher“ ist die Kontrolle mit altem Index und Monats-Clustern auf denselben Trades:

| Markt | Trades | bisher 2012–2026 | neu 2012–2026 | neu 2012–2018 | neu 2019–2026 | Etikett |
|---|---|---|---|---|---|---|
| us | 3.293 | +0,68 (1,6) | +0,68 (1,2) | +1,43 | +0,05 | schwach → nicht belegt |
| us_mid | 2.321 | +1,65 (2,3) | +0,93 (0,9) | +0,75 | +1,04 | schwach → nicht belegt |
| eu | 863 | +2,07 (1,9) | +0,92 (0,4) | +0,79 | +1,02 | schwach → nicht belegt |
| ch_nord | 788 | +2,69 (3,1) | +1,55 (1,8) | +1,82 | +1,34 | schwach → nicht belegt |
| au | 785 | +3,39 (4,5) | +1,53 (2,5) | +1,82 | +1,38 | **schwach bleibt** |
| ca | 438 | +2,47 (2,9) | +1,28 (1,9) | +1,20 | +1,36 | schwach → nicht belegt |
| cn gegen FXI | 284 | +8,21 (3,2) | +6,95 (2,9) | +8,31 | +5,95 | **schwach bleibt** |
| cn gegen 2800.HK | 284 | +8,21 (3,2) | +5,50 (2,3) | +6,70 | +4,62 | **schwach bleibt** |
| asien | 361 | +4,83 (3,4) | +3,39 (1,8) | −0,65 | +6,39 | schwach → nicht belegt |
| in | 607 | +4,45 (1,9) | +4,22 (1,9) | +0,29 | +6,63 | schwach → nicht belegt |
| tw | 303 | +6,12 (2,2) | +2,71 (1,0) | +3,04 | +2,49 | belastbar → nicht belegt |

**Datenlage:** Vergleichsreihe für alle Trades, nur in Taiwan für 293 von 303 (Reihe ab 22. 6. 2012). Verworfen seit 2012: vier
Tage bei FXI, drei bei NIFTYBEES.NS, einer bei 006208.TW. Die Nasdaq-100-Liste fand sich nach dem ersten Lauf doch noch
(en.wikipedia); mit den 15 fehlenden Werten steigt us von +0,60 (1,1) auf +0,68 (1,2), das Urteil ist in beiden Läufen
gleich, die Tabelle zeigt den vollständigen Lauf. Gegenprobe: eigene Rechnung für au, ca, eu und asien mit direkt
geladenen ETF-Kursen und einer zweiten Newey-West-Formel, auf zwei Stellen gleich.

**Urteil:** Acht von zehn Märkten verlieren ihr Etikett, auch der einzige „belastbare“. Woran es liegt:
- Der neue Vergleich kostet 0,2 (Indien) bis 3,4 Punkte Alpha je Trade (Taiwan; dort auch, weil der Taiwan 50 besser
  lief als der breite TAIEX), in den USA nichts, weil SPY die Dividenden schon enthielt. Den Rest macht der ehrlichere
  t-Wert.
- us und eu lagen auf den neuen Daten schon mit der alten Rechnung unter t = 2 (Runde 9 und 13. 12. 2026: darüber). Ihr
  Etikett hing also zusätzlich an Datenstand und Indexliste. Für Indien ist es der erste Lauf mit Monats-Clustern, je
  Trade gerechnet ist t wie in Runde 12 gleich 2,3.
- ch_nord, ca, asien und in liegen mit t 1,8 bis 1,9 knapp unter der Schwelle. „Nicht belegt“ heißt dort „nicht gezeigt“,
  nicht „widerlegt“.
- Australien und China bestehen mit t 2,3 bis 2,9. Bei zehn Prüfungen, einem t-Wert, der noch etwas zu groß ist, und
  heutigen Indexlisten ist das ein schwacher Hinweis und kein Beleg für einen Vorteil.

**Abweichung von der Karte (nach Kenntnis des Ergebnisses, 24. 12. 2026):** Die Karte sah vor, dass die neuen Etiketten auch
Reihenfolge und Papier-Profil ändern. Gerechnet war mit einzelnen Märkten, nicht mit acht. Dann rückten Australien und
China nach oben, das Papier-Profil kaufte nur noch dort, und Signal-Journal, Papier-Profil und Runde 33 bekämen
mitten im Lauf eine andere Auswahl. Deshalb ändern die Etiketten nur Anzeige und Warnung. Reihenfolge und Käufe des
Papier-Profils bleiben auf dem Stand vom 13. 12. 2026 (`auswahl` in `signal_evidence.yaml`, `markets.auswahl`). Am Urteil je
Markt ändert das nichts. Eine andere Auswahl wäre eine neue Regel mit eigener Karte.
Die Abweichung ist eine vorläufige Festlegung; Noah kann sie noch ändern (dann mit Datum hier vermerken).

Taiwan-Liste des Laufs (50 größte nach Börsenwert, 24. 12. 2026): 2330, 2454, 2317, 2308, 3711, 2881, 1303, 2882,
2412, 2382, 2383, 2891, 2303, 6669, 2408, 3037, 3017, 2345, 3443, 2887, 2885, 6505, 3653, 2395, 2327, 2884, 2886,
6446, 2357, 2002, 2603, 2059, 2880, 3008, 3231, 2890, 2301, 2883, 2892, 2344, 7769, 1216, 2379, 5880, 3045, 2360,
1301, 4904, 3661, 1326.
