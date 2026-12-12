# Mehrbenutzer-Umbau: Umsetzungsplan

Stand: 11. 12. 2026 · Teil 5 des [Bezahl-App-Plans](https://claude.ai/artifact/7F8iJsGgiVLbXroy5Y4LJX) (Abschnitte „Technischer Umbau“ und „Servergröße“)

> **Status: nur Plan.** Gebaut wird erst, wenn Noah den Bezahl-App-Plan freigibt **und** mindestens 60 Vorverkäufe da sind.
> Bis dahin: kein Umbau am Code, keine Server-Bestellung, keine Verträge.

## Kurzfassung

- Ziel: Aus der Ein-Personen-App auf Noahs Mac wird ein Dienst für viele Kunden auf einem Server in Deutschland, ohne dass Noahs eigene App kaputtgeht.
- Bausteine: netcup RS 1000, FastAPI statt `http.server`, Postgres mit Zeilen-Sperre (Row-Level-Security), Login per Anmelde-Link und Passkey, ein getrennter Nachtlauf-Prozess.
- Aufwand: **6 bis 8 Wochen** für diesen Teil (Claude baut, Noah prüft). Der Bezahl-App-Plan rechnet mit Woche 4–8, also 4 Wochen. Das ist zu knapp, siehe [Prüfung des Plans](#prüfung-des-bezahl-app-plans).
- Wichtigste Entscheidung: **Ein Code für beide Welten.** Das SQL wird so umgeschrieben, dass es auf SQLite (Noahs Mac) und Postgres (Server) gleich läuft. Kein zweiter Zweig, der auseinanderläuft.

## Ausgangslage (aus dem Code, Stand `main` 6d87e29)

| Bereich | Heute | Folge für den Umbau |
|---|---|---|
| Web-Server | `web/server.py`, 1.490 Zeilen, `ThreadingHTTPServer`, rund 70 API-Pfade in `if`-Ketten | Pfade einzeln in FastAPI-Router umziehen, Antworten bleiben gleich |
| Hintergrund | Planer (22:45), News-Schleife und Stop-Wächter als Threads im Web-Prozess | Gehören in einen eigenen Worker-Prozess |
| Zwischenspeicher | `_MEMO` und `STATE.scans` je Prozess, je Profil vorgerechnet (`warm_up`) | Bei vielen Kunden nicht mehr je Profil vorrechnen, nur gemeinsame Ergebnisse |
| Datenbank | eine SQLite-Datei, 45 Tabellen (ohne Forschungsrunden), kein WAL | 12 Tabellen sind kundenbezogen, 33 gemeinsam |
| SQL | 297 `conn.execute`-Aufrufe in 34 Dateien, 29× `INSERT OR REPLACE`, 12× `INSERT OR IGNORE`, 7× `PRAGMA` | auf gemeinsames SQL umstellen (siehe Phase B) |
| Dateien | `~/.find_stocks/` mit Schlüsseln, Snapshots, Backups, `isin.json` | Schlüssel in Umgebungsvariablen, Kundendateien gar nicht mehr |
| Schutz | Host-Prüfung, nur JSON-POST, kein Login | ersetzt durch Login, Sitzung, CSRF-Token |
| Oberfläche | `app.js` 3.295 Zeilen, 123× `innerHTML` | bleibt; Prüfung der `innerHTML`-Stellen macht der Sicherheits-Teil |
| Tests | 52 Testdateien, 395 Tests, keine GitHub-Actions | CI mit SQLite **und** Postgres wird Pflicht, weil Claude selbst mergen darf |
| Push | ntfy, ein Thema für alle | je Kunde Web-Push (PWA auf dem Home-Bildschirm, ab iOS 16.4) |

**Kundenbezogene Tabellen (bekommen `user_id`):** `profiles`, `positions`, `trades`, `tax_state`, `deposits`, `tr_imports`, `kern_plan`, `savings_plans`, `weekly_history`, `watchlist`, `alerts`, `autopilot_orders`. Dazu die Push-Einstellungen, die heute global in `app_state` liegen.

**Gemeinsame Tabellen (ohne `user_id`, für Kunden nur lesbar):** Kurse, Wertpapiere, Fundamentaldaten, News, Ereignisse, Backtest-Ergebnisse, Indexänderungen, Signal-Journal, Dividenden, Einordnung, SEC-Daten, Beobachtungen (Gewinnwachstum, Trendfolge, Faktor-Rotation, Analystendepot) usw.

Der Bezahl-App-Plan sagt „jede Tabelle bekommt eine Kunden-Nummer“. Das stimmt nur für diese 12; die übrigen 33 bleiben für alle gleich, und genau das macht den Nachtlauf billig.

## Zielbild

```
                Internet (HTTPS)
                      |
              Caddy (TLS, Header, Limits)          netcup RS 1000, Nürnberg
                      |                            4 Kerne, 8 GB, 128 GB
       +--------------+---------------+
       |                              |
   web  (FastAPI, uvicorn,       worker (Nachtlauf, News,
   2 Prozesse, Rolle app_user)    Stop-Wächter, Push;
       |                          Rolle app_worker)
       +--------------+---------------+
                      |
               Postgres 17 (nur intern)
                      |
     WAL-Archiv alle 5 Minuten, verschlüsselt  --> Speicher bei anderem Anbieter
```

- Vier Container in `docker-compose.prod.yml`: `caddy`, `web`, `worker`, `db`. Alle mit Speichergrenze, ohne Root, Neustart bei Fehlern.
- `web` rechnet nichts Schweres. Es liest fertige Ergebnisse des Nachtlaufs und rechnet je Kunde nur Leichtes (Ordergröße, Gebühren, Steuer, ETF-Spiegel).
- `worker` macht alles, was heute als Thread im Server läuft. Nur er schreibt gemeinsame Tabellen.
- Noahs Mac bleibt bei SQLite und `docker compose up` wie heute. Er ist dort Kunde Nr. 1.

## Entscheidungen

| Frage | Entscheidung | Warum | Verworfen |
|---|---|---|---|
| Datenbank | Postgres 17 mit Row-Level-Security | Trennung der Kunden wird von der Datenbank erzwungen, nicht nur vom Code; skaliert später auf mehrere App-Server (Stufe 3) | Eine SQLite-Datei je Kunde: einfacher, aber bindet an einen Server und macht Auswertungen und Stripe-Abgleich mühsam |
| SQL für Mac und Server | gemeinsames SQL (`INSERT … ON CONFLICT … DO UPDATE`, `RETURNING`), dünne Verbindungs-Hülle übersetzt `?` | SQLite kann diese Form seit 3.24/3.35; ein Code, zwei Datenbanken, Tests laufen gegen beide | SQLAlchemy-ORM: großer Umbau ohne Nutzen; zweiter Zweig nur für den Server: läuft auseinander |
| Web-Gerüst | FastAPI, Endpunkte als normale `def` (Thread-Pool), uvicorn mit 2 Prozessen | Login, Abhängigkeiten, Prüfung der Eingaben eingebaut; bestehende Funktionen sind synchron und bleiben es | Django: zu viel auf einmal; async-Umbau: kein Gewinn bei fertig gerechneten Daten |
| Login | Anmelde-Link per E-Mail **und** Passkey (Face ID), kein Passwort | nichts zu stehlen, nichts zu vergessen | Apple-Login (braucht Apple-Entwicklerkonto 99 $/Jahr, bringt neben Passkey wenig); Passwörter |
| Sitzung | serverseitige Sitzung in Postgres, Cookie `__Host-sid`, `HttpOnly`, `Secure`, `SameSite=Lax`, 30 Tage gleitend | sofort sperrbar („überall abmelden“), keine Token im Browser-Speicher | JWT: lässt sich nicht zurückziehen |
| HTTPS davor | **Caddy direkt auf dem Server** (Let's Encrypt), Cloudflare nur als DNS | Bei Cloudflare als Proxy liest eine US-Firma jedes Depot im Klartext mit. Das passt nicht zu „deine Daten bleiben in Deutschland“. netcup filtert DDoS ohnehin | Cloudflare-Proxy (Bezahl-App-Plan): erst wenn Angriffe es nötig machen |
| Sicherung | Postgres-WAL alle 5 Minuten plus nächtliche Vollsicherung mit WAL-G, verschlüsselt, zu einem **anderen Anbieter** in Deutschland (z. B. Hetzner Storage Box oder Object Storage) | fällt netcup aus oder wird das Konto gesperrt, sind die Daten trotzdem da; höchstens 5 Minuten Verlust wie im Plan | Snapshots beim selben Anbieter |
| Verschlüsselung | Sicherungen verschlüsselt (Schlüssel nicht auf dem Server), HTTPS, Postgres nicht von außen erreichbar. Keine Verschlüsselung einzelner Spalten | Spalten-Verschlüsselung (Plan: „Depotdaten verschlüsselt“) verhindert Rechnen und Sortieren in der Datenbank und schützt nicht, wenn der Server übernommen ist. Besser: heikle Daten gar nicht speichern (kein Name, keine Depotnummer, PDFs nach dem Import löschen) | Festplatten-Verschlüsselung (LUKS) auf dem Mietserver: braucht bei jedem Neustart die Eingabe eines Schlüssels, schützt nur gegen gestohlene Platten |
| Push | Web-Push mit VAPID je Gerät | funktioniert auf dem iPhone, wenn die App auf dem Home-Bildschirm liegt; kein Fremd-Dienst | ntfy je Kunde: Kunden müssten eine zweite App installieren |
| E-Mail | Versand-Dienst mit Sitz in der EU, eigene Absender-Domain mit SPF/DKIM/DMARC | Anmelde-Links dürfen nicht im Spam landen | eigener Mailserver |
| Fehler-Meldungen | Sentry (EU-Region) ohne persönliche Daten, Uptime-Prüfung mit Alarm aufs Handy | Plan „Betrieb“ | – |

Die konkreten Anbieter für E-Mail, Sicherungsspeicher und Überwachung werden erst bei der Umsetzung gewählt; Preise vorher neu prüfen.

## Datenmodell

```sql
CREATE TABLE users (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email       citext UNIQUE NOT NULL,
  created     timestamptz NOT NULL DEFAULT now(),
  plan        text NOT NULL DEFAULT 'free',        -- free / plus / pro, setzt der Bezahl-Teil
  plan_until  timestamptz,
  deleted     timestamptz                          -- Löschantrag; endgültig nach 30 Tagen
);
CREATE TABLE passkeys  (id bytea PRIMARY KEY, user_id uuid REFERENCES users, public_key bytea NOT NULL,
                        sign_count bigint NOT NULL, name text, created timestamptz, last_used timestamptz);
CREATE TABLE login_links (token_hash bytea PRIMARY KEY, user_id uuid, expires timestamptz, used timestamptz);
CREATE TABLE sessions  (id_hash bytea PRIMARY KEY, user_id uuid REFERENCES users, created timestamptz,
                        last_seen timestamptz, user_agent text);
CREATE TABLE push_subscriptions (id bigserial PRIMARY KEY, user_id uuid REFERENCES users, endpoint text UNIQUE,
                        p256dh text, auth text, created timestamptz);
```

**Umgesetzt (12. 12. 2026, `find_stocks/mandanten.py`), einfacher als zuerst geplant:** Die Kunden-Spalte gibt es nur auf dem Server. Der App-Code bleibt bei `WHERE profile=?`; die Trennung macht Postgres.

- Jede Tabelle mit Spalte `profile` (dazu `profiles`) bekommt `user_id TEXT NOT NULL`, Standardwert ist die Kunden-Nummer der Sitzung (`app.user_id`). Ist keine gesetzt, scheitert jedes Einfügen an NOT NULL.
- Der Primärschlüssel bekommt `user_id` vorn (`profiles`: `(user_id, name)`), Tabellen mit eigener `id` behalten ihren. Zwei Kunden dürfen beide ein Profil „Haupt“ haben. Die Verbindungs-Hülle ergänzt `user_id` in `ON CONFLICT (…)`.
- Auf Noahs Mac (SQLite) ändert sich nichts. Statt `profile_id` bleibt der Profilname als Verbindung; ein Umbenennen von Profilen gibt es bisher nicht.
- Später angelegte Tabellen schützt `mandanten.protect()` (macht z. B. `regeln.ensure`). `test_mandanten.py` prüft, dass jede Kunden-Tabelle geschützt ist.

### Row-Level-Security

```sql
ALTER TABLE positions ENABLE ROW LEVEL SECURITY;
ALTER TABLE positions FORCE ROW LEVEL SECURITY;
CREATE POLICY eigene_zeilen ON positions
  USING      (user_id = NULLIF(current_setting('app.user_id', true), ''))
  WITH CHECK (user_id = NULLIF(current_setting('app.user_id', true), ''));
```

- Drei Datenbank-Rollen: `app_owner` (nur Migrationen), `app_user` (Web, an RLS gebunden, darf gemeinsame Tabellen nur lesen), `app_worker` (Nachtlauf, setzt je Kunde dessen Nummer). Superuser umgehen RLS immer, daher läuft die App nie als Superuser.
- Jede Web-Anfrage setzt als Erstes die Kunden-Nummer (`PgConnection.set_user`). Ohne Nummer sieht eine Sitzung nichts.
- Bewusst **keine** zweite Sperre im Code: Statt jede der rund 300 Abfragen umzuschreiben, prüft der Pflicht-Test jeden Endpunkt.
- Erledigt (PR 99): Push-Einstellungen und iCal-Schlüssel liegen je Kunde in `user_state`, app_state hält nur Gemeinsames.
- Pflicht-Test: Kunde A legt Profil, Position, Trade, Watchlist, Import an; Kunde B ruft **jeden** Endpunkt auf und bekommt nichts davon zu sehen und kann nichts davon ändern. Der Test zählt die Endpunkte automatisch aus dem Router, damit ein neuer Endpunkt nicht vergessen wird.

## Phasen

Jede Phase endet mit grünen Tests (SQLite und Postgres) und einem eigenen PR. Noahs App auf dem Mac muss nach jeder Phase normal laufen; das prüft ein Neubau auf dem Mac nach dem Merge.

### Phase 0 · Vor der Freigabe (jetzt erlaubt, ohne Umbau)

- Diesen Plan prüfen lassen.
- Nichts bestellen, nichts umbauen.
- Optional, nur Messung: beim nächsten Tageslauf auf dem Mac den Spitzen-Speicher messen (`docker stats` oder `/usr/bin/time -l`). Ohne die Zahl ist „4 bis 8 GB im Nachtlauf“ aus dem Bezahl-App-Plan eine Schätzung, und davon hängt ab, ob ein RS 1000 mit 8 GB für App, Datenbank und Nachtlauf reicht.

### Phase A · Aufräumen und Absichern (4–5 Tage)

1. GitHub Actions: Tests gegen SQLite und gegen einen Postgres-Dienst bei jedem PR. Das ist die Grundlage dafür, dass Claude selbst mergen darf.
2. Antwort-Schnappschüsse: Für jeden GET-Endpunkt mit einer festen Test-Datenbank die JSON-Antwort speichern. Später muss FastAPI genau dasselbe liefern.
3. Endpunkt-Logik aus `Handler.do_GET`/`do_POST` in reine Funktionen `f(conn, ctx, params) -> dict` ziehen. `ctx` trägt `user_id` und Profil. `server.py` ruft nur noch diese Funktionen auf.
4. Forschungs-Code klar trennen: `runde*.py` und Experimente kommen nicht ins Server-Image (`.dockerignore`, eigenes Extra `[forschung]`). Sie nutzen weiter SQLite auf dem Mac.

### Phase B · Gemeinsames SQL und Postgres (6–8 Tage)

1. Verbindungs-Hülle `db.connect()` gibt je nach `DATABASE_URL` SQLite oder Postgres (psycopg 3) zurück. Gleiche Schnittstelle: `execute`, `fetchone`, Zeilen als Dict.
2. Alle 41 `INSERT OR …` auf `ON CONFLICT` umschreiben, `PRAGMA table_info` durch eine kleine Spaltenabfrage ersetzen, `AUTOINCREMENT` durch `GENERATED … AS IDENTITY` (Postgres) bzw. bleibt (SQLite).
3. Schema-Migrationen mit nummerierten SQL-Dateien (`migrations/0001_start.sql` …) und einer Tabelle `schema_version`. Ersetzt `_ADDED_COLUMNS` und die verstreuten `CREATE TABLE IF NOT EXISTS`.
4. Datumsfelder: im Code bleiben ISO-Texte; in Postgres als `date`/`timestamptz`, die Hülle wandelt um. Beträge als `numeric(14,4)` statt `REAL`, damit Steuer-Rechnungen nicht durch Rundung abweichen.
5. Übernahme-Skript SQLite → Postgres. Erster echter Test: Noahs Datenbank vom Mac (Kopie) übernehmen und alle Ansichten vergleichen.

### Phase C · FastAPI (5–7 Tage)

1. `find_stocks/api/` mit Routern je Bereich (Depot, Markt, Signale, Steuer, Import, Konto). Endpunkte und JSON-Formen wie heute, damit `app.js` fast unverändert bleibt.
2. Eingaben mit Pydantic prüfen (heute `json.loads` und `b["…"]`).
3. Statische Dateien, gzip und `no-store` wie heute. `BUILD`-Kennung für das Neuladen bleibt.
4. Die Antwort-Schnappschüsse aus Phase A müssen gleich sein.
5. `find-stocks web` startet auf dem Mac weiter mit einem Befehl, jetzt über uvicorn.

### Phase D · Login und Konto (4–5 Tage)

1. Anmelde-Link: 32 Byte Zufall, nur der Hash gespeichert, 15 Minuten gültig, einmal benutzbar. Begrenzung: 5 Links je Adresse und Stunde, 20 je IP.
2. Passkey: nach dem ersten Login anbieten, Bibliothek `webauthn` (py_webauthn). Mehrere Geräte je Konto.
3. Mail „neues Gerät angemeldet“, Seite „Geräte und Sitzungen“ mit „überall abmelden“.
4. CSRF: Cookie `SameSite=Lax` plus Token im Header bei jedem POST (ersetzt die Host-Prüfung von heute).
5. Einzelbenutzer-Modus für den Mac: `FIND_STOCKS_MODE=single` meldet automatisch Kunde Nr. 1 an, wenn die Anfrage von localhost oder Tailscale kommt. So braucht Noah zu Hause keinen Login.

**Umgesetzt (12. 12. 2026):** `find_stocks/konten.py` (Tabellen users, login_links, sessions, passkeys,
auth_challenges; Spalte `account_id`, weil `user_id` für die Kunden-Trennung reserviert ist), `find_stocks/api/auth.py`
(Endpunkte unter `/auth/`), `find_stocks/mail.py` (ohne SMTP-Einstellung nur `outbox.log`, es geht nichts raus),
Seite `anmelden.html`. Der Link in der Mail öffnet eine Seite mit Knopf, erst der Knopf löst ein (Link-Vorschauen
von Mail-Programmen verbrauchen den Code sonst). Im Mehrbenutzer-Modus antwortet `/api/` nur mit Postgres (503 auf
SQLite), jeder POST braucht `X-CSRF-Token`. Tests: `tests/test_auth.py`, darin der Trennungs-Test über alle
GET-Endpunkte mit zwei Kunden und gleich benanntem Profil (nur Postgres, App-Rolle ohne Superuser).
Konto-Bereich in Einstellungen (nur mit Login): Geräte, Passkey anlegen/entfernen, abmelden, überall abmelden.
Offen: Mail-Dienst wählen, Domain für Passkeys.

**Einstellungen je Kunde (12. 12. 2026):** `find_stocks/kundenstand.py`. Push-Einstellungen, Umschicht-Hinweis
und Kalender-Geheimnis liegen in `user_state` (Server: kundengetrennt), app_state behält nur Gemeinsames (Tageslauf,
Makro-Ampel, Datenstand). Kalender-Abo ohne Login über `ical_links` (Hash → Kunde, Depot). Alte Schlüssel ziehen beim
ersten Start von selbst um.

### Phase E · Kunden trennen (3–4 Tage)

1. `user_id`/`profile_id` in die 12 Tabellen, Migration, alle Abfragen anpassen.
2. RLS, Rollen, `SET LOCAL` je Anfrage wie oben.
3. Zwischenspeicher (`_MEMO`, `STATE.scans`) nach gemeinsam und je Kunde trennen; je Kunde nur kurz und begrenzt behalten.
4. Der Pflicht-Test „A sieht nie B“.
5. Schranken je Tarif an einer Stelle (`require_plan("plus")`), damit der Bezahl-Teil nur noch `users.plan` setzen muss.

### Phase F · Worker und Nachtlauf (3–4 Tage)

1. Planer, News-Schleife und Stop-Wächter aus `server.py` in `find_stocks/worker.py`, eigener Container.
2. Nachtlauf rechnet **einmal für alle**: Kurse, Kennzahlen, Signale, Backtest-Werte. Was heute je Profil gerechnet wird (Ordergröße, Gebühren, Steuer), rechnet `web` beim Abruf.
3. Nur ein Nachtlauf gleichzeitig (Postgres-Advisory-Lock), Ergebnis mit Stand-Zeitpunkt; Kunden sehen bis zum Ende den alten Stand, nie einen halben.
4. Alarm, wenn der Nachtlauf bis 6:00 nicht fertig ist.
5. Stop-Wächter und Hinweise je Kunde: eine Abfrage über alle offenen Positionen, dann Web-Push je Kunde. Ruhezeiten und Häufigkeit wie heute.
6. Kursquelle hinter einer Schnittstelle (`PriceSource`): Yahoo für Noahs Mac, der Anbieter aus dem Daten-Teil (Twelve Data) für den Server. Die Auswahl des Anbieters macht der Daten-Teil.

**Teil 1 umgesetzt (12. 12. 2026):** Tageslauf, Stop-Wächter und Live-News laufen je Kunde
(`mandanten.customers`, `mandanten.as_customer`). Kurse, Kennzahlen, Makro und News-Abruf einmal für alle; Marktmeldungen,
Profil-Teil (`server._customer_day`), Wochen-Push und Push-Bündel je Kunde. Fehler bei einem Kunden brechen den Lauf
der anderen nicht ab. Auf dem Mac ([None]) alles wie bisher. Noch offen: eigener Worker-Container, Advisory-Lock,
Alarm bis 6:00, Web-Push statt ntfy, `PriceSource`.

### Phase G · Server und Betrieb (3–4 Tage, erst nach Freigabe bestellen)

1. netcup RS 1000 bestellen (12 Monate, 25 € brutto laut Bezahl-App-Plan, vorher Preis prüfen), Debian stabil.
2. Härtung (Details im Sicherheits-Teil): SSH nur mit Schlüssel, kein Root-Login, Firewall nur 22/80/443, automatische Sicherheitsupdates, Docker ohne Root-Container.
3. `docker-compose.prod.yml` mit Speichergrenzen: `db` 2 GB (`shared_buffers` 512 MB), `web` 1 GB, `worker` 4 GB, `caddy` 128 MB, dazu 4 GB Swap. Reicht die Messung aus Phase 0 dafür nicht, gleich RS 2000 nehmen.
4. Auslieferung: GitHub Actions baut das Image, Server holt es per `docker compose pull` (kein Bauen auf dem Server). Rückweg: vorheriges Image-Tag.
5. Sicherung mit WAL-G, Wiederherstellung **vor dem Start einmal komplett auf einem frischen Server üben** und die Zeit messen (Ziel aus dem Plan: unter 2 Stunden).
6. Uptime-Prüfung, Sentry, Statusseite, Support-Adresse.

### Phase H · Datenschutz-Funktionen (2 Tage)

1. „Meine Daten herunterladen“ (Art. 15/20 DSGVO): alle eigenen Zeilen als JSON und CSV.
2. „Konto löschen“ (Art. 17): sofort gesperrt, nach 30 Tagen endgültig gelöscht; Sicherungen laufen nach ihrer Aufbewahrungszeit (30 Tage) aus, das steht in der Datenschutzerklärung.
3. TR-Import: PDF nur im Speicher lesen, in einem eigenen Prozess mit Zeitlimit und 5-MB-Grenze, danach verwerfen. Gespeichert werden nur Datum, ISIN, Stück, Betrag.
4. Protokolle ohne E-Mail-Adressen und ohne Beträge.

**Punkte 1 und 2 umgesetzt (12. 12. 2026):** `find_stocks/datenschutz.py`, `/auth/export` (ZIP mit daten.json und CSV je
Tabelle, ohne Geheimnisse wie Sitzungs-Hashes, Kalender-Adresse, Push-Thema), `/auth/delete` (E-Mail als Bestätigung,
sofort gesperrt, Mail, Wiederanmeldung in 30 Tagen hebt auf), `datenschutz.purge` im Tageslauf. Export und Löschen
filtern auf dem Server ausdrücklich nach `user_id`, nicht nur über die Zeilen-Sperre.

### Phase I · Probe (2–3 Tage)

1. Lasttest: 300 gleichzeitige Kunden rufen Depot, Signale und Steuer ab, während der Nachtlauf läuft. Ziel: 95 % der Antworten unter 500 ms. Stand 12. 12. 2026: mit synthetischen Daten erreicht (3 Web-Prozesse, 95 % in 231 ms), Details und was noch fehlt in `docs/server-betrieb.md`.
2. Sicherheits-Review durch Claude und OWASP-ZAP-Scan (Sicherheits-Teil).
3. Danach geschlossene Testphase mit 20 bis 50 Leuten von der Warteliste (Bezahl-App-Plan, Woche 9–12).

**Summe: 32 bis 42 Arbeitstage, also 6 bis 8 Wochen.**

## Was nur auf Noahs Mac bleibt

Forschungsrunden (`runde*.py`), Experimente, KI-Screener mit eigenem API-Schlüssel, Knock-outs, Claude-Profil (Autopilot), Mac-App. Auf dem Server sind sie per Schalter aus; die Ergebnisse der Runden bleiben als Lese-Seiten. Welche Ansichten Kunden überhaupt sehen dürfen (Signale, Halten/Verkaufen, Anlagemodelle), entscheidet der Rechts-Teil; jede Ansicht bekommt dafür einen eigenen Schalter.

## Schnittstellen zu den anderen Teilen

| Teil | Was dieser Plan liefert | Was er braucht |
|---|---|---|
| Daten | Schnittstelle `PriceSource`, Nachtlauf lädt einmal für alle | Anbieter, Lizenz, Abruf-Grenzen, Liste der Börsenplätze |
| Rechtlicher App-Umbau | Schalter je Ansicht | Liste, was für Kunden aus- oder umgebaut wird |
| Sicherheit | Login, Sitzungen, RLS, Rollen, CSRF | `innerHTML`-Prüfung, CSP, Server-Härtung, Pentest, Notfallplan |
| Bezahlung | `users.plan`, `plan_until`, `require_plan()` | Stripe-Webhook mit geprüfter Signatur, der diese Felder setzt |
| Konkurrenz-Funktionen | Grundlage mit Mehrbenutzer-Tabellen | neue Funktionen bauen erst nach Phase E darauf |

## Prüfung des Bezahl-App-Plans

Was in Teil 5 nicht ganz stimmt oder fehlt:

1. **Zeit zu knapp.** Woche 4–8 (4 Wochen) für Server, FastAPI, Postgres, Login, getrennte Daten **und** die rechtlichen Umbauten. Dieser Plan kommt ohne die rechtlichen Umbauten auf 6 bis 8 Wochen. Die Testphase rückt damit um 2 bis 4 Wochen nach hinten.
2. **Cloudflare als Proxy** widerspricht dem eigenen Verkaufsargument „Daten in Deutschland“: Cloudflare entschlüsselt jede Anfrage. Empfehlung: Caddy direkt, Cloudflare höchstens als DNS.
3. **„Depotdaten verschlüsselt“** in der Datenbank bringt wenig und kostet viel. Besser: wenig speichern, Sicherungen verschlüsseln, Datenbank nicht öffentlich.
4. **Login uneinheitlich:** Tabelle „Technischer Umbau“ sagt „später Apple-Login“, Abschnitt Cybersecurity sagt „Passkey“. Passkey reicht; Apple-Login kostet ein Entwicklerkonto und bringt wenig dazu.
5. **Speicher:** RS 1000 (8 GB) für App, Datenbank und einen Nachtlauf mit 4–8 GB ist knapp. Vor der Bestellung messen (Phase 0); notfalls RS 2000 ab Tag 1 (ca. 22 € mehr im Monat).
6. **Sicherung „außerhalb des Servers“** sollte bei einem anderen Anbieter liegen, nicht bei netcup selbst.
7. **Keine automatischen Tests auf GitHub.** Weil Claude PRs selbst mergen darf, sollten die Tests vor dem Umbau in GitHub Actions laufen (Phase A).
8. **Push** ist im Plan nicht erwähnt: ntfy passt nur für eine Person; für Kunden braucht es Web-Push.

## Offene Fragen an Noah (erst bei der Freigabe nötig)

- Soll Noah selbst nach dem Start die Server-Version nutzen oder weiter den Mac? (Empfehlung: Mac bleibt Forschungs-Rechner, Depot auf dem Server.)
- Domain-Name der App (für Anmelde-Mails und Passkeys, später schwer zu ändern).
