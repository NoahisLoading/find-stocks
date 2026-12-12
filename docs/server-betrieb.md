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

## Image in GitHub Actions

`.github/workflows/image.yml` baut bei Änderungen am Code das Mac-Image und das Server-Image, startet `db`,
`migrate` und `web` wie auf dem Server und prüft: Anmeldeseite lädt, API ohne Login gibt 401, `web` läuft als
App-Rolle ohne Superuser/BYPASSRLS, Kunden-Tabellen sind geschützt. Hochladen nach ghcr.io nur von Hand
(Actions → Image → Run workflow → push). Der Server holt das Image dann mit `docker compose pull`.
