#!/bin/bash
set -euo pipefail

# find-stocks als Docker-Container starten (wie der bisherige Aktien Screener).
#   bash run.sh        -> Image bauen bzw. aktualisieren, starten, Browser öffnen
#   bash run.sh --app  -> von der Mac-App aufgerufen: vorhandenes Image starten, nichts öffnen

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"
URL="http://127.0.0.1:8765"

APP_MODE=0
if [[ "${1:-}" == "--app" && $# -eq 1 ]]; then
    APP_MODE=1
elif [[ $# -ne 0 ]]; then
    echo "Verwendung: bash run.sh [--app]" >&2
    exit 2
fi

if ! command -v docker >/dev/null 2>&1; then
    echo "Fehler: Docker Desktop ist nicht installiert."
    exit 1
fi
if ! docker info >/dev/null 2>&1; then
    echo "Fehler: Docker Desktop läuft nicht. Bitte Docker Desktop zuerst öffnen."
    exit 1
fi

echo "find-stocks wird über Docker gestartet …"
if [[ "$APP_MODE" == 1 ]] && docker image inspect find-stocks:latest >/dev/null 2>&1; then
    docker compose up -d --no-build
else
    docker compose up -d --build
fi

echo "Warte auf die Anwendung …"
for attempt in $(seq 1 120); do
    if curl -fsS "$URL/" >/dev/null 2>&1; then
        echo "find-stocks läuft in Docker: $URL"
        docker compose ps
        if [[ "$APP_MODE" == 0 ]]; then
            open "$URL"
        fi
        exit 0
    fi
    sleep 1
done

echo "Fehler: Docker wurde gestartet, aber find-stocks antwortet noch nicht."
docker compose ps
docker compose logs --tail 80
exit 1
