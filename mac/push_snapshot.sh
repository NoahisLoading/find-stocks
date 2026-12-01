#!/bin/bash
# Lädt den Datenstand (~/.find_stocks/snapshot/snapshot.json) in den Branch find-stocks-snapshot des
# privaten Repos. Von dort wird die Ansicht im Claude-Chat aktualisiert. Läuft per launchd nach dem Tageslauf.
set -euo pipefail
HOME_DIR="${FIND_STOCKS_HOME:-$HOME/.find_stocks}"
SRC="$HOME_DIR/snapshot/snapshot.json"
WORK="$HOME_DIR/snapshot-repo"
BRANCH="find-stocks-snapshot"
REPO_DIR="${REPO_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
[ -f "$SRC" ] || { echo "kein Datenstand: $SRC"; exit 0; }
URL="$(git -C "$REPO_DIR" remote get-url origin)"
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
