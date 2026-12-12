"""Bezahlung mit Stripe (vorbereitet, Testmodus).

Aufbau:
    katalog     Preise, Rabatte, Untergrenze an einer Stelle (Quelle der Wahrheit)
    angebot     welcher Preis und welcher Rabatt für einen Kauf gilt (reine Logik, ohne Stripe)
    stripe_api  kleiner Stripe-Client über requests, verweigert Live-Schlüssel ohne ausdrückliche Freigabe
    einrichtung legt Produkte, Preise und Gutscheine aus dem Katalog in Stripe an (zuerst als Vorschau)
    checkout    baut die Stripe-Bezahlseite für einen Kauf
    webhook     prüft die Signatur von Stripe-Nachrichten und speichert Abo-Stände
    provision   rechnet Creator-Provisionen und Empfehlungs-Guthaben aus bezahlten Rechnungen
    speicher    SQLite-Tabellen für Creator-Codes, Abos, Ereignisse und Provisionen

Plan dazu: Claude-Doc „Bezahlung mit Stripe: Konfigurationsplan“.
"""
