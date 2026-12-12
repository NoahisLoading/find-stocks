# Server-Betrieb (Bezahl-App)

Stand 12. 12. 2026. Gehört zu `docs/mehrbenutzer-umbau.md`, Phase G. **Nichts davon ist bestellt oder gebucht.**
Die Dateien liegen in `deploy/`. Auf Noahs Mac ändert sich nichts (`docker-compose.yml`, Einzelbenutzer, SQLite).

## Aufbau

| Dienst | Was | Grenze |
| --- | --- | --- |
| `db` | Postgres 17, `shared_buffers` 512 MB | 2 GB |
| `migrate` | läuft bei jedem Start einmal als Besitzer-Rolle: Tabellen, Zeilen-Sperre, Rechte | – |
| `web` | uvicorn mit 2 Prozessen, `find_stocks.api.app:app`, Mehrbenutzer-Modus | 1 GB |
| `worker` | `find-stocks server worker`: Tageslauf, News, Stop-Wächter je Kunde | 4 GB |
| `caddy` | HTTPS mit automatischem Zertifikat, HSTS, Upload bis 12 MB | 128 MB |

## Rollen in der Datenbank

- `postgres` (Superuser): nur für Sicherung und Notfälle.
- `find_stocks_owner`: besitzt Schema und Tabellen, nur `migrate` nutzt ihn.
- `find_stocks_app`: `web` und `worker`. Kein Superuser, kein BYPASSRLS. `web` antwortet mit 503 und `worker`
  startet nicht, wenn sie doch als Rolle laufen, die die Zeilen-Sperre umgeht (`betrieb.check_app_role`).
- `deploy/postgres-rollen.sh` legt beide Rollen beim ersten Start an.

## Erster Start

1. `cp deploy/.env.example deploy/.env`, Domain und drei Passwörter eintragen (`openssl rand -base64 32`).
2. `docker compose -f deploy/docker-compose.prod.yml up -d --build`
3. Prüfen: `https://<domain>/anmelden.html` lädt, Anmelde-Link kommt an (ohne SMTP-Werte nur in `/data/outbox.log`
   im web-Container).

## Sicherung

- `deploy/backup.sh` per Cron (3:30): `pg_dump`, mit `age` verschlüsselt (privater Schlüssel nur offline), 30 Tage
  lokal, Kopie per `rclone` bei einem anderen Anbieter.
- `deploy/restore.sh <datei> <schlüssel>` spielt zurück. **Vor dem Start einmal auf frischem Server üben und die Zeit
  messen** (Ziel unter 2 Stunden).
- WAL-G (Wiederherstellung auf die Minute) kommt erst, wenn die tägliche Sicherung nicht mehr reicht.

## Lokal geprobt (12. 12. 2026)

Frische Datenbank, `postgres-rollen.sh`, `find-stocks server migrate` als Besitzer (14 Kunden-Tabellen geschützt),
dann uvicorn mit 2 Prozessen als App-Rolle: Anmelde-Link, Depot anlegen, Daten herunterladen, Konto löschen im
Browser durchgespielt. `worker` startet als App-Rolle und verweigert den Start als Superuser.
Nicht geprobt: Docker-Bau und Caddy (kein Docker-Dienst in der Testumgebung), `backup.sh`/`restore.sh` mit `age`.

## Offen

Mail-Anbieter, Domain, Server-Bestellung (Noahs Freigabe), Uptime-Prüfung, Sentry,
Alarm wenn der Tageslauf bis 6:00 nicht fertig ist, Kursquelle für den Server.

Web-Push (`find_stocks/webpush.py`): VAPID-Schlüssel in `FIND_STOCKS_VAPID_KEY_FILE` (auf dem Server in das
Volume `appdata` legen und mitsichern, sonst müssen sich alle Geräte neu anmelden), Absender
`FIND_STOCKS_VAPID_SUBJECT=mailto:…`.

## Lasttest (12. 12. 2026)

`werkzeuge/lasttest.py` legt in einer leeren Postgres-Datenbank (Server-Rollen, Migration wie oben) Kunden mit
angemeldeter Sitzung, einem Depot und zwei Positionen an und lässt sie dann gleichzeitig Übersicht, Positionen,
Steuer, Dividenden und Rendite abrufen, mit 1 bis 3 Sekunden Pause zwischen den Klicks:

    FIND_STOCKS_DATABASE_URL=… python werkzeuge/lasttest.py vorbereiten --kunden 300
    python werkzeuge/lasttest.py laufen --url http://127.0.0.1:8000 --dauer 60 [--gleichzeitig 150]

Ergebnis auf 4 Kernen (Testumgebung, Lastgenerator und Postgres auf derselben Maschine), synthetische Kurse für
40 Aktien:

| Web-Prozesse | gleichzeitig klickende Kunden | Anfragen/s | Median | 95 % | Fehler |
|---|---|---|---|---|---|
| 2 (vor den Änderungen) | 300 | 4–7 | – | 28 s | 460 Zeitüberschreitungen |
| 2 | 150 | 68 | 83 ms | 372 ms | 0 |
| 2 | 300 | 82 | 1,2 s | 4,4 s | 0 |
| 3 | 150 | 72 | 55 ms | 102 ms | 0 |
| 3 | 300 | 143 | 85 ms | 231 ms | 0 |

Ziel aus dem Plan (95 % unter 500 ms) mit 3 Web-Prozessen erreicht. 2 Prozesse tragen rund 75 Anfragen/s; das
reicht, solange nicht mehr als etwa 150 Kunden gleichzeitig aktiv sind (300 Kunden, die alle im selben Moment
alle 2 Sekunden klicken, sind ein Grenzfall). `--workers` in `docker-compose.prod.yml` bleibt deshalb vorerst bei
2; hochsetzen, wenn das Monitoring es zeigt und der Speicher reicht.

Behoben, was der erste Lauf gezeigt hat:

- Scan-Kontext: viele gleichzeitige Anfragen bauten denselben Kontext parallel (je Sekunden CPU). Jetzt baut ein
  Thread, die anderen warten auf ihn (`scanner.build_context`).
- Schema-Prüfungen je Anfrage (rund 60 ms Katalog-Abfragen in `db.connect`, 20 ms in `web/server._conn`, 3 ms in
  `konten.ensure`) laufen auf Postgres nur noch einmal je Prozess.
- Marktdaten der Übersicht (Marktlage, Makro, Zinsen, Ampel) sind für alle Kunden gleich und werden je Kursstand
  einmal gerechnet (`_shared`, 10 Minuten).
- Verbindungs-Vorrat in `pg.py`: Jede Anfrage öffnete zwei neue Verbindungen (je rund 7 ms). Ruhende Verbindungen
  werden wiederverwendet, aber nur ohne offene Transaktion und nach `SET SESSION AUTHORIZATION DEFAULT` und
  `RESET ALL`, damit Kunden-Nummer und Rolle nie an die nächste Anfrage gehen (Test in `tests/test_mandanten.py`).
  Höchstens 10 ruhende Verbindungen je Prozess, abschaltbar mit `FIND_STOCKS_PG_POOL=0`.

Nicht geprüft, vor dem Start nachholen:

- Echte Kursdaten statt 40 synthetischer Aktien. Die Positionsprüfung (`scanner.check`) baut den Kontext für die
  Märkte der Positionen eines Kunden. Haben Kunden Aktien aus verschiedenen Märkten, entstehen verschiedene
  Kontexte (je Markt-Kombination einer, höchstens 4 im Speicher, mit 15 Märkten rund 2 GB). Das kann bei vielen
  Kunden ständig neu bauen und den Speicher von `web` (1 GB) sprengen. Lösung wahrscheinlich: auf dem Server einen
  gemeinsamen Kontext über alle Signal-Märkte nutzen; das ändert aber die Rangfolge gegenüber dem Mac und wird
  erst mit echten Daten entschieden.
- Lasttest während des Nachtlaufs (Plan Phase I) und auf der echten Server-Größe.

## Image in GitHub Actions

`.github/workflows/image.yml` baut bei Änderungen am Code das Mac-Image und das Server-Image, startet `db`,
`migrate` und `web` wie auf dem Server und prüft: Anmeldeseite lädt, API ohne Login gibt 401, `web` läuft als
App-Rolle ohne Superuser/BYPASSRLS, Kunden-Tabellen sind geschützt. Hochladen nach ghcr.io nur von Hand
(Actions → Image → Run workflow → push). Der Server holt das Image dann mit `docker compose pull`.
