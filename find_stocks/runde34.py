"""Runde 34: Etiketten je Markt gegen einen Index mit Dividenden (Vorab-Karte in docs/experimente.md).

Rechnet die Standardregel je Markt wie Runde 9 und 12 und misst das Alpha je Trade doppelt: wie bisher (meist Kursindex
ohne Dividenden, t mit Monats-Clustern) und neu (Index-ETF mit Dividenden, t nach Newey-West). Der Depot-Teil der Skala
vergleicht mit dem Welt-ETF, enthält Dividenden und wird nicht neu gerechnet.

    python -m find_stocks.runde34 --db KOPIE.db --markt us eu     # KOPIE.db aus python -m find_stocks.runde7 laden
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from . import backtest, fees, markets, runde7, runde9, vergleichsindex

PERIODEN = [("2012-01-01", None), ("2012-01-01", "2019-01-01"), ("2019-01-01", None)]
GEPRUEFT = ("us", "us_mid", "eu", "ch_nord", "au", "ca", "cn", "asien", "in", "tw")
ZWEITE_REIHE = {"cn": "asien"}   # China zusätzlich gegen den Hang-Seng-ETF, weil FXI einem anderen Index folgt


def alpha_haelt(pt: pd.DataFrame) -> bool:
    """Vorab-Urteil: ≥ 100 Trades, ≥ 90 % mit Vergleichsreihe, Alpha in beiden Hälften > 0, t (Newey-West) ≥ 2."""
    ganz, *haelften = (r for r in pt.to_dict("records"))
    werte = [r["alpha_div_pct"] for r in haelften]
    return bool(ganz["trades"] >= runde9.MIN_TRADES
                and ganz["mit_vergleich"] >= backtest.INDEX_MIN_ANTEIL * ganz["trades"]
                and all(w is not None and w > 0 for w in werte)
                and ganz["t_alpha_nw"] is not None and ganz["t_alpha_nw"] >= 2)


def markt(conn, key: str, fm: fees.FeeModel, position_eur: float = 530.0, log=print) -> tuple[pd.DataFrame, dict]:
    """Tabelle je Zeitraum (mit Spalte `vergleich`) und Urteil für einen Markt."""
    dfs, res = runde7.run_market(conn, [key], fm, position_eur, log)
    tabellen, haelt = [], []
    for quelle in (key, *([ZWEITE_REIHE[key]] if key in ZWEITE_REIHE else [])):
        reihe, info = vergleichsindex.reihe(conn, quelle)
        vergleichsindex.ergaenzen(res, {key: reihe})
        pt = pd.DataFrame(runde7.per_trade(key, res, PERIODEN))
        haelt.append(alpha_haelt(pt))
        pt.insert(1, "vergleich", info["ticker"])
        tabellen.append(pt)
        log(f"  {key} gegen {info['ticker']}: ab {info['ab']}, {info['verworfen']} Tage verworfen, "
            f"Alpha hält: {haelt[-1]}")
    alt = markets.evidence("momentum_trend", key)
    neu = alt if all(haelt) else "nicht belegt"   # keine Hochstufung in dieser Runde
    return pd.concat(tabellen, ignore_index=True), {"markt": key, "aktien": len(dfs), "bisher": alt, "neu": neu}


def main(argv: list[str] | None = None) -> None:
    import argparse

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde34")
    ap.add_argument("--db", required=True)
    ap.add_argument("--markt", nargs="+", choices=GEPRUEFT, default=list(GEPRUEFT))
    ap.add_argument("--aus", default="runde34-ergebnis", help="Ordner für die CSV-Dateien")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db))
    aus = Path(a.aus)
    aus.mkdir(parents=True, exist_ok=True)
    for key in a.markt:
        pt, urteil = markt(conn, key, fees.model("tr", "bestpreis"))
        pt.to_csv(aus / f"trades_{key}.csv", index=False)
        pd.DataFrame([urteil]).to_csv(aus / f"urteil_{key}.csv", index=False)
        with pd.option_context("display.width", 250, "display.max_columns", 30):
            print(pt.to_string(index=False))
        print(f"{key}: {urteil['bisher']} -> {urteil['neu']}\n", flush=True)


if __name__ == "__main__":
    main()
