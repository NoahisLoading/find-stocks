# find-stocks

## Werkzeuge in Cloud-Sessions

- **Graphify** (graphifyy 0.9.131): Ein SessionStart-Hook (`.claude/hooks/session-start.sh`) installiert es und baut im Hintergrund die Wissenskarte nach `graphify-out/` (nicht im Git). Sie ist ein paar Sekunden nach Sessionstart fertig. Vor dem breiten Durchsuchen des Codes zuerst `graphify-out/GRAPH_REPORT.md` lesen oder `graphify explain "Name"` / `graphify path "A" "B"` nutzen. Nach größeren Änderungen `graphify update .`.
- **Superpowers** (obra/superpowers v7.1.0): Projekt-Plugin aus `.claude/settings.json`, Telemetrie aus (`SUPERPOWERS_DISABLE_TELEMETRY=1`). Beim ersten Start fragt Claude Code ggf. nach Vertrauen für das Plugin.
- Läuft der Hook still ins Leere (kein Netz o. Ä.), geht alles ohne diese Werkzeuge normal weiter. Log: `~/.cache/graphify-update.log`.
