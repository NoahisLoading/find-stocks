# find-stocks: Hinweise für Coding-Agenten

Gilt für Antigravity, Claude Code, Codex und andere Agenten. Ausführliche Doku: `README.md` und `docs/`.

## Worum es geht
Screener für Aktien aus 15 Märkten mit Long-/Short-Signalen, Trade-Plan (Stop, Ziele, Trailing ATR Stop), Depotverwaltung, Steuer, Backtest und Push-Hinweisen. Python-Paket `find_stocks/`, Web-App (FastAPI, Seiten in `find_stocks/web/`, Frontend in `find_stocks/web/static/`), Mac-App als WKWebView-Hülle (`mac/`), Docker-Betrieb (`run.sh`, `docker-compose.yml`). Mehrbenutzer-Umbau mit Postgres: `docs/mehrbenutzer-umbau.md`. Experimente und Vorwärtstests: `docs/experimente.md`.

## Befehle
```bash
source .venv/bin/activate                 # Python 3.12 empfohlen
pip install -e ".[dev,server]"
python -m pytest -q -p no:cacheprovider   # alle Tests, rufen keine echten Kursdaten ab
FIND_STOCKS_HOME=$(mktemp -d) python -m pytest -q   # sicherer: eigener leerer Datenordner
find-stocks web                           # App auf http://localhost:8765
bash run.sh                               # Docker-Image bauen, Container find_stocks starten
docker compose up -d --build              # Container nach Codeänderung neu bauen
bash mac/build.sh --install               # Mac-App neu bauen
```
CI (`.github/workflows/tests.yml`) führt dieselben pytest-Tests aus, zusätzlich gegen Postgres.

## Daten
- Laufzeitdaten liegen in `~/.find_stocks/` (`FIND_STOCKS_HOME`): SQLite `find_stocks.db`, Backups, Berichte, `tr_stocks.json`, `isin.json`. Der Docker-Container nutzt denselben Ordner per Bind-Mount unter `/data`.
- **Nie** `~/.find_stocks/` oder `.env` lesen, kopieren, committen oder in Regeldateien, Logs oder Antworten wiedergeben. Dort liegen API-Schlüssel, Push-Themen und Schlüsseldateien.
- Bei laufendem Docker die Datenbank **nicht vom Mac-Host aus beschreiben** (der Container meldet sonst „database disk image is malformed“). Schreibende Jobs per `docker exec find_stocks python -c ...` oder auf einer Kopie (`sqlite3 .backup`) laufen lassen.
- Schwere Endpoints (z. B. `/api/kurz-vor-signal`) erst abfragen, wenn nach einem Rebuild der Startscan fertig ist (CPU < 10 %), sonst OOM-Kill. Voller Backtest im Container läuft in den Speicher: auf dem Host mit DB-Kopie rechnen.
- Python-Umgebung: die `.venv` im Repo benutzen, nicht das System-`python3` (3.9, defektes yfinance).

## Konventionen
- Oberfläche, Texte, Kommentare, Commit-Messages und PR-Beschreibungen auf **Deutsch**.
- **Keine Emojis** in Code, UI, Doku oder Commits.
- Gestaltung: neutrales **Graphit** als Grundton; Grün und Rot ausschließlich für Gewinn und Verlust (siehe `find_stocks/web/static/app.css`).
- Ansichten: Eine Sache heißt überall gleich (ETF-Basis, Einzelaktien, Index-Ampel, Konjunktur-Ampel, Buchungen, Regeltests). Name zuerst, Kürzel klein darunter. Warnungen sind orange, alles andere neutral. Pfeil nur dort, wo ein Tipp weiterführt. Jede Angabe hat genau eine Heimat, andere Seiten verlinken dorthin. Bausteine dafür stehen oben in `app.js` (`kopf`, `nameCell`, `fact`, `cols`, `schalter`).
- Beträge in Euro, Gebühren (Trade Republic, Scalable) und Steuern immer mitrechnen. Backtests und Renditen **nach Kosten und Steuern** angeben, nie brutto als Ergebnis ausgeben.
- Neue Signalregeln nur über den Vorwärtstest nach `docs/experimente.md`: Karte mit Regelversion, Kriterien und Auswertungstermin vorab einchecken, Versuchszähler führen, ein positives Zwischenergebnis allein schaltet nichts als Kaufsignal frei. Durchgefallene Versuche trotzdem dokumentieren.
- Keine Anlage- oder Steuerberatung in der UI behaupten; Hinweise zu Risiko (Short nur über Knock-outs) beibehalten.
- Kleine, gezielte Änderungen; Tests ergänzen oder anpassen. Vor dem PR die ganze Testsuite lokal laufen lassen.

## Arbeitsablauf
- Immer auf einem eigenen Branch arbeiten (`claude/...` oder `agent/...`), nie direkt auf `main`. Änderung per Pull Request nach `main`; gemergt wird erst, wenn die Tests grün sind.
- Nach einem Merge: Repo auf `main` ziehen, bei Codeänderungen Docker neu bauen (`docker compose up -d --build`) und, falls nötig, die Mac-App neu bauen.
- Der Checkout ist geteilt: vor dem Arbeiten `git status` und aktuellen Branch prüfen, fremde uncommittete Änderungen nicht überschreiben.
