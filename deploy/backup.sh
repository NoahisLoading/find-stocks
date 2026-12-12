#!/bin/bash
# Nächtliche Sicherung: pg_dump (komprimiert), mit age verschlüsselt, 30 Tage aufbewahrt, Kopie bei einem
# anderen Anbieter (rclone, falls FS_BACKUP_REMOTE gesetzt). Cron: 30 3 * * * /opt/find-stocks/deploy/backup.sh
# Wiederherstellen: restore.sh. Vor dem Start einmal komplett auf frischem Server üben (Plan, Phase G).
set -euo pipefail
cd "$(dirname "$0")"
set -a; . ./.env; set +a
: "${FS_BACKUP_AGE_RECIPIENT:?öffentlicher age-Schlüssel fehlt}"
mkdir -p backups
out="backups/find_stocks-$(date +%Y%m%d-%H%M).dump.age"
docker compose -f docker-compose.prod.yml exec -T db pg_dump -U postgres -Fc find_stocks \
  | age -r "$FS_BACKUP_AGE_RECIPIENT" > "$out.tmp"
mv "$out.tmp" "$out"
find backups -name 'find_stocks-*.dump.age' -mtime +30 -delete
if [[ -n "${FS_BACKUP_REMOTE:-}" ]]; then
  rclone copy backups "$FS_BACKUP_REMOTE" --max-age 2d
  rclone delete "$FS_BACKUP_REMOTE" --min-age 31d
fi
echo "Sicherung: $out ($(du -h "$out" | cut -f1))"
