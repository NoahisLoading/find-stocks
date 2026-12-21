"""Backtest aus der App neu rechnen (Knopf unter Aktien-Ideen › Auswertung).

Läuft als eigener Prozess: `python -m find_stocks.backtest_lauf --profil NAME`. Ein voller Backtest braucht viel
Speicher. Reicht er im Docker-Container nicht, beendet das System nur diesen Prozess, die App läuft weiter und
meldet den Abbruch. Gerechnet wird genau der Standardlauf von `find-stocks backtest --profil NAME`: Trefferquoten
und Depot-Simulation werden gespeichert und gelten danach für den Scan.

Ausgabe: je Schritt eine JSON-Zeile auf stdout (schritt, fertig, gesamt), am Ende `{"ende": true, ...}` oder
`{"fehler": "..."}`. Die Tabellen des Terminals gehen nach stderr.
"""
from __future__ import annotations

import argparse
import json
import sys

from rich.console import Console

from . import cli, db, portfolio


def _melde(**kw) -> None:
    print(json.dumps(kw, ensure_ascii=False), flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="find_stocks.backtest_lauf")
    ap.add_argument("--profil", required=True)
    a = ap.parse_args(argv)
    args = cli.build_parser().parse_args(["backtest", "--profil", a.profil])
    args.melde = _melde
    terminal, cli.console = cli.console, Console(file=sys.stderr, width=160)
    conn = db.connect()
    try:
        summary = cli.cmd_backtest(args, conn) or {}
    except (portfolio.ProfileError, ValueError) as exc:
        _melde(fehler=str(exc))
        return 1
    finally:
        conn.close()
        cli.console = terminal
    _melde(ende=True, **summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
