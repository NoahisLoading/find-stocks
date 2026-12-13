#!/bin/bash
# Methodik-Änderung 13. 12. 2026 (docs/experimente.md): App-Statistik, Depot-Backtest und Markt-Etiketten mit der
# neuen Rechnung neu erzeugen und alt/neu gegenüberstellen. Nur auf dem Mac mit echter Datenbank sinnvoll.
#
#   bash werkzeuge/neu_rechnen.sh --profil NAME [--runde9-db KOPIE.db] [--laeufe 200] [--ohne-runde9]
#
# Datenquellen:
#   - App-Statistik und Depot-Backtest: die App-Datenbank (FIND_STOCKS_HOME, Standard ~/.find_stocks/find_stocks.db,
#     oder FIND_STOCKS_DATABASE_URL), Kurse der Signal-Märkte aus `find-stocks daten update`, Welt-ETF-Reihe
#     (vergleich.etf_series), Devisen (data.fx_book). Für die Variante "zeitpunktgenau" zusätzlich die
#     Indexlisten aus `find-stocks daten ausgeschiedene`.
#   - Markt-Etiketten (runde9): eine Kopie der Datenbank mit 20 Jahren Kursen aller Märkte
#     (`python -m find_stocks.runde7 laden --db KOPIE.db`, wie in Runde 9), angegeben mit --runde9-db.
#
# Laufzeit (geschätzt, nicht gemessen; Grundlage: synthetischer Lauf 40 Aktien x 12 Jahre = rund 20 s,
# Runde-9-Lauf vom 8. 12. 2026 in drei parallelen Teilen):
#   - find-stocks backtest je Variante (rund 700 Aktien, 20 Jahre, 200 Depot-Läufe): 10 bis 20 Minuten
#   - runde9 über 11+ Märkte (rund 2.800 Aktien, 200 Läufe je Zeitraum, drei Regeln parallel): 1 bis 3 Stunden;
#     mit --laeufe 50 etwa ein Viertel davon bei den Depot-Läufen
#
# Was geschrieben wird:
#   - Ergebnisordner: $FIND_STOCKS_HOME/neu-rechnen-DATUM (oder NEU_RECHNEN_AUS).
#   - Vor dem Lauf: Sicherung der Datenbank-Datei (nur SQLite) und der gespeicherten Zahlen nach ERGEBNIS/alt.
#   - find-stocks backtest speichert die neue App-Statistik und den Depot-Backtest in der App-Datenbank
#     (wie bisher bei jedem Backtest-Lauf).
#   - runde9 schreibt seine Tabellen nach ERGEBNIS/runde9, die Etiketten der App aber NICHT; der Befehl zum
#     Übernehmen steht am Ende der Ausgabe.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

PROFIL=""
R9DB=""
LAEUFE=200
OHNE_R9=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --profil) PROFIL="$2"; shift 2 ;;
        --runde9-db) R9DB="$2"; shift 2 ;;
        --laeufe) LAEUFE="$2"; shift 2 ;;
        --ohne-runde9) OHNE_R9=1; shift ;;
        *) echo "Unbekannt: $1" >&2; echo "Verwendung: bash werkzeuge/neu_rechnen.sh --profil NAME [--runde9-db KOPIE.db] [--laeufe 200] [--ohne-runde9]" >&2; exit 2 ;;
    esac
done
if [[ -z "$PROFIL" ]]; then
    echo "Bitte --profil NAME angeben." >&2
    exit 2
fi

PY="${PYTHON:-python3}"
export PYTHONPATH="$PROJECT_DIR${PYTHONPATH:+:$PYTHONPATH}"
STAMP="$(date +%Y%m%d-%H%M)"
HOME_DIR="${FIND_STOCKS_HOME:-$HOME/.find_stocks}"
OUT="${NEU_RECHNEN_AUS:-$HOME_DIR/neu-rechnen-$STAMP}"
mkdir -p "$OUT"
DB_FILE="$HOME_DIR/find_stocks.db"
START_ALL=$(date +%s)

echo "== 1. Sichern ($OUT/alt)"
if [[ -z "${FIND_STOCKS_DATABASE_URL:-}" && -f "$DB_FILE" ]]; then
    cp "$DB_FILE" "$OUT/find_stocks.db.vorher"
    echo "Datenbank-Kopie: $OUT/find_stocks.db.vorher"
fi
"$PY" werkzeuge/neu_rechnen.py sichern --aus "$OUT/alt"

echo "== 2. App-Statistik und Depot-Backtest (find-stocks backtest --profil $PROFIL)"
while read -r FLAGS; do
    [[ "$FLAGS" == "-" ]] && FLAGS=""
    T0=$(date +%s)
    echo "-- find-stocks backtest --profil $PROFIL $FLAGS --laeufe $LAEUFE"
    # shellcheck disable=SC2086
    "$PY" -m find_stocks.cli backtest --profil "$PROFIL" $FLAGS --laeufe "$LAEUFE" < /dev/null | tee "$OUT/backtest${FLAGS// /_}.txt"
    echo "   Dauer: $(( ($(date +%s) - T0) / 60 )) min"
done < <("$PY" werkzeuge/neu_rechnen.py varianten --alt "$OUT/alt")

R9_ARG=()
if [[ "$OHNE_R9" == 0 ]]; then
    echo "== 3. Markt-Etiketten (runde9, drei Regeln parallel)"
    DBARG=()
    [[ -n "$R9DB" ]] && DBARG=(--db "$R9DB")
    T0=$(date +%s)
    for R in standard TF10 TF6; do
        "$PY" -m find_stocks.runde9 ${DBARG[@]+"${DBARG[@]}"} --regel "$R" --laeufe "$LAEUFE" --aus "$OUT/runde9-$R" \
            < /dev/null > "$OUT/runde9-$R.log" 2>&1 &
    done
    wait
    "$PY" - "$OUT" <<'EOF'
import sys
from pathlib import Path
import pandas as pd
out = Path(sys.argv[1])
(out / "runde9").mkdir(exist_ok=True)
for name in ("urteil", "trades", "depot"):
    parts = [pd.read_csv(p) for p in sorted(out.glob(f"runde9-*/{name}.csv"))]
    if parts:
        pd.concat(parts, ignore_index=True).to_csv(out / "runde9" / f"{name}.csv", index=False)
EOF
    echo "   Dauer: $(( ($(date +%s) - T0) / 60 )) min, Protokolle: $OUT/runde9-*.log"
    R9_ARG=(--runde9 "$OUT/runde9")
fi

echo "== 4. Vergleich alt/neu"
"$PY" werkzeuge/neu_rechnen.py vergleich --alt "$OUT/alt" ${R9_ARG[@]+"${R9_ARG[@]}"} | tee "$OUT/vergleich.txt"
echo
echo "Gesamtdauer: $(( ($(date +%s) - START_ALL) / 60 )) min. Ergebnisse: $OUT"
