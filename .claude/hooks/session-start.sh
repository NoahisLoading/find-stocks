#!/bin/bash
# SessionStart (nur Cloud): installiert Graphify in fester Version und baut die
# Wissenskarte (graphify-out/, in .gitignore) im Hintergrund. Blockiert den Start
# nicht und scheitert still.
[ "${CLAUDE_CODE_REMOTE:-}" = "true" ] || exit 0
VERSION="0.9.131"
export GRAPHIFY_NO_TIPS=1
if [ -n "${CLAUDE_ENV_FILE:-}" ]; then
  echo 'export GRAPHIFY_NO_TIPS=1' >> "$CLAUDE_ENV_FILE" 2>/dev/null
  echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$CLAUDE_ENV_FILE" 2>/dev/null
fi
(
  cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0
  venv="$HOME/.cache/graphify-venv"
  if [ "$("$venv/bin/graphify" --version 2>/dev/null | grep -o "$VERSION")" != "$VERSION" ]; then
    python3 -m venv "$venv" && "$venv/bin/pip" install -q "graphifyy==$VERSION" || exit 0
  fi
  mkdir -p "$HOME/.local/bin" && ln -sf "$venv/bin/graphify" "$HOME/.local/bin/graphify"
  "$venv/bin/graphify" update . >"$HOME/.cache/graphify-update.log" 2>&1
) >/dev/null 2>&1 </dev/null &
disown 2>/dev/null
exit 0
