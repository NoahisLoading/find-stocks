**Executive Summary**
Vier von fünf Titeln bleiben, TEVA wird gegen JPM getauscht. Wichtigste Verschiebung ist der Abbau des Health-Care-Klumpens zugunsten eines Zins-/Kredit-Faktors. Größtes Risiko ist die KI-Capex-Exponierung von GOOGL und AVGO, die genau am Faktor-Limit von 40 % liegt.

| Ticker | Action | Rolle | Sektor | Kurs / Delta | Haupttreiber | Hauptrisiko | Regel |
|---|---|---|---|---|---|---|---|
| GOOGL | KEEP | core_tech | Communication Services | 182.40 USD / +3.1 % 1M / +21.5 % YTD | Cloud-Beschleunigung (fundamental) | Kartellauflagen (regulatorisch) | Beobachten, keine Verfolgung nach Lauf |
| AVGO | WATCH_PULLBACK | ai_semis | Information Technology | 241.10 USD / +11.8 % 1M / +64.2 % YTD | KI-Netzwerkumsatz (fundamental) | Überdehnung nach Lauf, hohes Multiple | Erst bei Rücksetzer an Unterstützung prüfen |
| LLY | KEEP | healthcare_growth | Health Care | 812.00 USD / -6.4 % 1M / +4.9 % YTD | Volumenwachstum GLP-1 | Netto-Preisdruck | Rücksetzer ohne fundamentalen Bruch beobachten |
| TEVA | REPLACE | turnaround | Health Care | 17.20 USD / -9.7 % 1M / -18.3 % YTD | Generika-Cashflow | Opioid-Vergleich, Verschuldung | Aus der Liste, nur noch Ereignisbeobachtung |
| COST | KEEP | defensive_anchor | Consumer Staples | 905.50 USD / +0.4 % 1M / +9.1 % YTD | Stabiler Flächenumsatz | Hohes Multiple bei auslaufendem Gebühreneffekt | Tranchenweise nur bei Multiple-Entspannung prüfen |
| JPM | KEEP | rates_credit | Financials | 238.70 USD / +2.2 % 1M / +14.6 % YTD | Nettozinsertrag über Ausblick | Kreditzyklus, Zinssenkungen | Nach Investorentag keine Verfolgung, Rücksetzer abwarten |

**Gate- & Datenqualitäts-Hinweise**
- ai_capex liegt mit 2 von 5 Titeln genau am Limit von 40 %.
- JPM: ev_ebitda, fcf_yield_pct und net_debt_to_ebitda fehlen im Snapshot (bei Banken nicht aussagekräftig).
- TEVA: Research-Notiz zur Biosimilar-Pipeline vom 2026-09-15 ist veraltet.

```json
{
  "as_of_date": "2026-12-18",
  "horizon": "12M / 2027",
  "base_currency": "EUR",
  "stayed_with_prior_list": false,
  "executive_summary": "Vier von fünf Titeln bleiben, TEVA wird gegen JPM getauscht. Wichtigste Verschiebung ist der Abbau des Health-Care-Klumpens zugunsten eines Zins-/Kredit-Faktors. Größtes Risiko ist die KI-Capex-Exponierung von GOOGL und AVGO, die genau am Faktor-Limit von 40 % liegt.",
  "positions": [
    {
      "ticker": "GOOGL",
      "action": "KEEP",
      "role": "core_tech",
      "sector": "Communication Services",
      "price_snapshot": {"price": 182.40, "currency": "USD", "delta_1m_pct": 3.1, "delta_ytd_pct": 21.5},
      "factor_tags": ["ai_capex", "cloud"],
      "thesis_status": "intact",
      "rationale": "Preis: moderater Lauf ohne Überdehnung. Fundamental: Cloud beschleunigt laut Q3. Bewertung: Forward-KGV 20.8 ohne Multiple-Expansion.",
      "main_risk": "Regulatorisch: Auflagen im Suchgeschäft nach vertagtem Urteil.",
      "execution_rule": "Beobachten, keine Verfolgung nach Lauf; Urteil zu Abhilfemaßnahmen abwarten.",
      "data_gaps": [],
      "sources": [
        {"headline": "Cloud-Umsatz wächst schneller als erwartet", "source": "Quartalsbericht Q3", "published_at": "2026-10-29", "stale_flag": true},
        {"headline": "Kartellverfahren: Urteil zu Abhilfemaßnahmen vertagt", "source": "Gerichtsmitteilung", "published_at": "2026-12-09", "stale_flag": false}
      ]
    },
    {
      "ticker": "AVGO",
      "action": "WATCH_PULLBACK",
      "role": "ai_semis",
      "sector": "Information Technology",
      "price_snapshot": {"price": 241.10, "currency": "USD", "delta_1m_pct": 11.8, "delta_ytd_pct": 64.2},
      "factor_tags": ["ai_capex", "semis"],
      "thesis_status": "extended",
      "rationale": "Preis: starker Lauf, erhöhtes Rücksetzer-Risiko. Fundamental: KI-Umsatz über Vorjahr, Ausblick über Konsens. Bewertung: Forward-KGV 34.5 nach Multiple-Expansion.",
      "main_risk": "Bewertung: Multiple-Kompression bei nachlassender KI-Capex.",
      "execution_rule": "Keine Verfolgung nach Lauf; erst bei Rücksetzer an Unterstützung prüfen.",
      "data_gaps": [],
      "sources": [
        {"headline": "KI-Netzwerkchips treiben Rekordumsatz", "source": "Quartalsbericht Q4", "published_at": "2026-12-11", "stale_flag": false}
      ]
    },
    {
      "ticker": "LLY",
      "action": "KEEP",
      "role": "healthcare_growth",
      "sector": "Health Care",
      "price_snapshot": {"price": 812.00, "currency": "USD", "delta_1m_pct": -6.4, "delta_ytd_pct": 4.9},
      "factor_tags": ["glp1_pricing"],
      "thesis_status": "challenged",
      "rationale": "Preis: Rücksetzer nach Erstattungsrunde. Fundamental: Volumen steigt, Netto-Preise sinken, kein Bruch. Bewertung: Forward-KGV 38.1 bleibt anspruchsvoll.",
      "main_risk": "Fundamental: anhaltender Netto-Preisdruck bei GLP-1.",
      "execution_rule": "Rücksetzer ohne fundamentalen Bruch beobachten; nächste Preisrunde abwarten.",
      "data_gaps": [],
      "sources": [
        {"headline": "Preisdruck bei GLP-1 nach Erstattungsrunde", "source": "Branchenreport", "published_at": "2026-12-02", "stale_flag": false}
      ]
    },
    {
      "ticker": "TEVA",
      "action": "REPLACE",
      "role": "turnaround",
      "sector": "Health Care",
      "price_snapshot": {"price": 17.20, "currency": "USD", "delta_1m_pct": -9.7, "delta_ytd_pct": -18.3},
      "factor_tags": ["generics", "litigation"],
      "thesis_status": "stale",
      "rationale": "Preis: anhaltende Schwäche. Fundamental: neue Ansprüche im Opioid-Vergleich, Nettoverschuldung 3.6x EBITDA. Bewertung: niedriges KGV spiegelt Rechtsrisiko.",
      "main_risk": "Rechtsrisiko: Vergleich verteuert sich.",
      "execution_rule": "Aus der Liste; nur noch ereignisbezogen beobachten.",
      "data_gaps": ["ev_ebitda"],
      "sources": [
        {"headline": "Opioid-Vergleich: neue Forderungen von Bundesstaaten", "source": "Nachrichtenagentur", "published_at": "2026-12-05", "stale_flag": false},
        {"headline": "Biosimilar-Pipeline: Zulassung erwartet", "source": "Research-Notiz", "published_at": "2026-09-15", "stale_flag": true}
      ]
    },
    {
      "ticker": "COST",
      "action": "KEEP",
      "role": "defensive_anchor",
      "sector": "Consumer Staples",
      "price_snapshot": {"price": 905.50, "currency": "USD", "delta_1m_pct": 0.4, "delta_ytd_pct": 9.1},
      "factor_tags": ["defensive_staples"],
      "thesis_status": "intact",
      "rationale": "Preis: seitwärts. Fundamental: vergleichbarer Umsatz im Rahmen. Bewertung: Forward-KGV 47.2, empfindlich für Multiple-Kompression.",
      "main_risk": "Bewertung: hohes Multiple bei auslaufendem Gebühreneffekt.",
      "execution_rule": "Tranchenweise nur bei Multiple-Entspannung prüfen.",
      "data_gaps": [],
      "sources": [
        {"headline": "Flächenumsatz stabil, Mitgliedsgebühren-Effekt läuft aus", "source": "Monatszahlen", "published_at": "2026-12-04", "stale_flag": false}
      ]
    },
    {
      "ticker": "JPM",
      "action": "KEEP",
      "role": "rates_credit",
      "sector": "Financials",
      "price_snapshot": {"price": 238.70, "currency": "USD", "delta_1m_pct": 2.2, "delta_ytd_pct": 14.6},
      "factor_tags": ["rates_credit"],
      "thesis_status": "intact",
      "rationale": "Preis: ruhiger Aufwärtstrend. Fundamental: Ausblick für Zinsertrag angehoben, Kreditqualität stabil. Bewertung: Forward-KGV 13.1.",
      "main_risk": "Zinssensitivität: sinkender Nettozinsertrag bei Zinssenkungen.",
      "execution_rule": "Nach Investorentag keine Verfolgung; Rücksetzer abwarten.",
      "data_gaps": ["ev_ebitda", "fcf_yield_pct", "net_debt_to_ebitda"],
      "sources": [
        {"headline": "Nettozinsertrag über Ausblick", "source": "Investorentag", "published_at": "2026-11-24", "stale_flag": false}
      ]
    }
  ],
  "replacements": [
    {"out": "TEVA", "in": "JPM", "reason": "Rechtsrisiko und veraltete Pipeline-These; JPM baut den Health-Care-Klumpen ab und bringt einen neuen Faktor.", "gate_impact": "Health Care von 3 auf 1 Titel, rates_credit neu mit 20 %."}
  ],
  "risk_gate_report": {
    "watchlist_size_ok": true,
    "sector_cap_ok": true,
    "factor_concentration_ok": true,
    "sector_counts": {"Communication Services": 1, "Information Technology": 1, "Health Care": 1, "Consumer Staples": 1, "Financials": 1},
    "factor_shares_approx": {"ai_capex": 0.4, "cloud": 0.2, "semis": 0.2, "glp1_pricing": 0.2, "defensive_staples": 0.2, "rates_credit": 0.2},
    "violations_or_notes": ["ai_capex liegt mit 2 von 5 Titeln genau am Limit von 40 %.", "JPM: Bilanzkennzahlen fehlen im Snapshot."]
  }
}
```
