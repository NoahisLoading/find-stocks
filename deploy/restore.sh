#!/bin/bash
# Sicherung zurückspielen: bash restore.sh <datei.dump.age> <age-Schlüsseldatei>
# Leert die Datenbank find_stocks und spielt die Sicherung ein. web und worker vorher anhalten.
set -euo pipefail
cd "$(dirname "$0")"
[[ $# -eq 2 ]] || { echo "Verwendung: bash restore.sh <datei.dump.age> <age-Schlüsseldatei>" >&2; exit 2; }
docker compose -f docker-compose.prod.yml stop web worker
age -d -i "$2" "$1" | docker compose -f docker-compose.prod.yml exec -T db \
  pg_restore -U postgres -d find_stocks --clean --if-exists --no-owner --role=find_stocks_owner
docker compose -f docker-compose.prod.yml run --rm migrate
docker compose -f docker-compose.prod.yml start web worker
echo "Wiederhergestellt aus $1"
