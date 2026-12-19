#!/bin/bash
# SessionStart (nur Cloud): Graphify (feste Version) mit /graphify-Skill und Karte,
# dazu Superpowers als Projekt-Plugin. Läuft asynchron, scheitert still, Exit immer 0.
[ "${CLAUDE_CODE_REMOTE:-}" = "true" ] || exit 0
echo '{"async": true, "asyncTimeout": 300000}'
VERSION="0.9.131"
export GRAPHIFY_NO_TIPS=1
mkdir -p "$HOME/.cache" "$HOME/.local/bin" 2>/dev/null
log="$HOME/.cache/session-start.log"
{
  echo "== $(date -u +%FT%TZ)"
  if [ -n "${CLAUDE_ENV_FILE:-}" ]; then
    echo 'export GRAPHIFY_NO_TIPS=1' >> "$CLAUDE_ENV_FILE"
    echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$CLAUDE_ENV_FILE"
  fi
  cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0
  venv="$HOME/.cache/graphify-venv"
  if ! "$venv/bin/graphify" --version 2>/dev/null | grep -q "$VERSION"; then
    python3 -m venv "$venv" && "$venv/bin/pip" install -q "graphifyy==$VERSION"
  fi
  if [ -x "$venv/bin/graphify" ]; then
    ln -sf "$venv/bin/graphify" "$HOME/.local/bin/graphify"
    "$venv/bin/graphify" install --platform claude
    "$venv/bin/graphify" update .
  fi
  # Superpowers: Marketplace und Plugin explizit holen (Projekt-Einträge allein reichen im Cloud-Start nicht)
  if command -v claude >/dev/null 2>&1; then
    claude plugin marketplace add obra/superpowers@v7.1.0
    claude plugin install superpowers@superpowers-dev --scope project
  fi
} >>"$log" 2>&1
exit 0
