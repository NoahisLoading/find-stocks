# Bezahlung mit Stripe (vorbereitet, Testmodus)

Stand 12. 12. 2026. Code liegt bereit, ein echtes Stripe-Konto gibt es noch nicht. Plan: Claude-Doc
„Bezahlung mit Stripe: Konfigurationsplan“.

## Preise (brutto, `find_stocks/billing/katalog.py`)

| Preis | Betrag | Studenten −20 % | Aktion −20 % (1. Jahr) | Creator −15 % (1. Jahr) |
| --- | --- | --- | --- | --- |
| Plus Jahr | 49,00 € | 39,20 € | 39,20 € | 41,65 € |
| Plus Monat | 4,99 € | 3,99 € | 3,99 € | 4,24 € |
| Plus Gründer (ab 2. Jahr, Einladung) | 39,00 € | – | – | – |
| Pro Jahr (offen) | 89,00 € | 71,20 € | 71,20 € | 75,65 € |
| Pro Monat (offen) | 8,99 € | 7,19 € | 7,19 € | 7,64 € |
| Gründer-Vorverkauf (einmalig) | 29,00 € | – | – | – |

Untergrenze 39 €/Jahr (Gründer im ersten Jahr 29 €) ist im Code und in den Tests fest eingebaut.

## Ausprobieren mit Testschlüssel

1. Im Stripe-Testmodus einen geheimen Schlüssel `sk_test_…` holen und in `~/.find_stocks/stripe_secret_key`
   legen (oder `STRIPE_SECRET_KEY`). Live-Schlüssel werden abgelehnt.
2. `find-stocks bezahlung preise` zeigt Katalog und Untergrenze.
3. `find-stocks bezahlung einrichten` zeigt die Vorschau, `--ausfuehren` legt Produkte, Preise, Gutscheine an.
4. `find-stocks bezahlung creator lena LENA15 --satz 0.25` legt einen Creator-Code an.
5. `find-stocks bezahlung vorverkauf-link --erfolg-url https://…` legt den Gründer-Zahlungslink an.
6. Webhooks: `stripe listen --forward-to localhost:8765/api/billing/webhook` und das ausgegebene
   `whsec_…` als `STRIPE_WEBHOOK_SECRET` setzen. Ohne Geheimnis gibt es den Endpunkt nicht.
7. `find-stocks bezahlung provision` rechnet Provisionen (Vorschau), `--speichern` merkt sie als ausgezahlt
   und bucht Empfehlungs-Guthaben.

Die Kaufseite in der App (Code-Feld, Studenten-Nachweis, Kündigungsseite) kommt mit dem Mehrbenutzer-Umbau;
bis dahin gibt `GET /api/billing/angebot?intervall=monat&code=LENA15` die Preisvorschau.
