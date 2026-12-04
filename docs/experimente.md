# Vorab-Karten der Experimente (Mittel-Horizont, momentum_trend long)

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
