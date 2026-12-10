#!/bin/bash
# Lädt den Datenstand (~/.find_stocks/snapshot/snapshot.json) in den Branch find-stocks-snapshot des
# privaten Repos NoahisLoading/stock-scanner (anderes Ziel über SNAPSHOT_REMOTE, muss privat sein). Von dort wird die Ansicht im Claude-Chat aktualisiert. Läuft per launchd nach dem Tageslauf.
set -euo pipefail
HOME_DIR="${FIND_STOCKS_HOME:-$HOME/.find_stocks}"
SRC="$HOME_DIR/snapshot/snapshot.json"
WORK="$HOME_DIR/snapshot-repo"
BRANCH="find-stocks-snapshot"
[ -f "$SRC" ] || { echo "kein Datenstand: $SRC"; exit 0; }
# Nur in ein PRIVATES Repo: der Datenstand enthält Depotwert, Cash, Positionen und Watchlist.
URL="${SNAPSHOT_REMOTE:-https://github.com/NoahisLoading/stock-scanner.git}"
SLUG="$(echo "$URL" | sed -E 's#^(https://github.com/|git@github.com:)##; s#\.git$##')"
CODE="$(curl -s -o /dev/null -w '%{http_code}' "https://api.github.com/repos/$SLUG")"
# Nur 404 (ohne Anmeldung unsichtbar) gilt als privat. 200 = öffentlich; 403/5xx/kein Netz = unklar, also abbrechen.
if [ "$CODE" != "404" ]; then
  echo "ABBRUCH: Sichtbarkeit von $SLUG nicht sicher privat (GitHub antwortete $CODE). Datenstand wird nur in ein privates Repo geladen."; exit 1
fi
if [ ! -d "$WORK/.git" ]; then
  rm -rf "$WORK"
  if git ls-remote --exit-code --heads "$URL" "$BRANCH" >/dev/null 2>&1; then
    git clone --quiet --single-branch --branch "$BRANCH" --depth 1 "$URL" "$WORK"
  else
    git init --quiet "$WORK"
    git -C "$WORK" checkout --quiet -b "$BRANCH"
    git -C "$WORK" remote add origin "$URL"
    printf '# find-stocks Datenstand\n\nNur Daten für die Ansicht im Chat. Wird automatisch überschrieben.\n' > "$WORK/README.md"
  fi
fi
cd "$WORK"
git pull --quiet --rebase origin "$BRANCH" 2>/dev/null || true
cp "$SRC" snapshot.json
git add -A
if git diff --cached --quiet; then echo "unverändert"; exit 0; fi
git -c user.name="find-stocks" -c user.email="find-stocks@localhost" commit --quiet -m "Datenstand $(date '+%Y-%m-%d %H:%M')"
for i in 1 2 3 4; do git push --quiet origin "$BRANCH" && break || sleep $((i * 5)); done
echo "hochgeladen: $(date '+%Y-%m-%d %H:%M')"
