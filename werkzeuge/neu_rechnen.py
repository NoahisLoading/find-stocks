"""Hilfsteil zu werkzeuge/neu_rechnen.sh (Methodik-Änderung 13. 12. 2026, docs/experimente.md).

    python werkzeuge/neu_rechnen.py sichern   --aus ORDNER/alt            # gespeicherte Zahlen vor dem Neurechnen
    python werkzeuge/neu_rechnen.py varianten --alt ORDNER/alt            # welche Depot-Varianten neu zu rechnen sind
    python werkzeuge/neu_rechnen.py vergleich --alt ORDNER/alt [--runde9 ORDNER/runde9]

Liest die Datenbank wie die App (FIND_STOCKS_HOME bzw. FIND_STOCKS_DATABASE_URL) und schreibt nichts in sie.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def _conn():
    from find_stocks import db
    return db.connect()


def sichern(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    conn = _conn()
    stats = [dict(r) for r in conn.execute("SELECT * FROM backtest_stats")]
    depot = []
    for r in conn.execute("SELECT * FROM backtest_depot"):
        try:
            res = json.loads(r["result"])
        except ValueError:
            continue
        depot.append({"broker": r["broker"], "variant": r["variant"], "computed": r["computed"],
                      **{k: res.get(k) for k in _DEPOT_KEYS}, "streuung": res.get("streuung")})
    (out / "backtest_stats.json").write_text(json.dumps(stats, default=str, ensure_ascii=False, indent=1))
    (out / "backtest_depot.json").write_text(json.dumps(depot, default=str, ensure_ascii=False, indent=1))
    from find_stocks import markets
    ev = markets._evidence_file()
    if ev.exists():
        shutil.copy(ev, out / "signal_evidence.yaml")
    print(f"gesichert: {len(stats)} Statistik-Zeilen, {len(depot)} Depot-Varianten -> {out}")


_DEPOT_KEYS = ("start", "end", "trades", "cagr_after_tax", "etf_cagr_after_tax", "max_drawdown_pct",
               "etf_max_drawdown_pct", "sharpe", "etf_sharpe", "regelwahl")


def varianten(alt: Path) -> None:
    """Druckt je gespeicherter Depot-Variante die Zusatz-Schalter für find-stocks backtest (eine Zeile je Variante)."""
    p = alt / "backtest_depot.json"
    names = {d["variant"] for d in json.loads(p.read_text())} if p.exists() else set()
    names.add("standard")
    for v in sorted(names):
        flags = []
        if "marktampel" in v:
            flags.append("--marktampel")
        if "zeitpunktgenau" in v:
            flags.append("--zeitpunktgenau")
        print(" ".join(flags) or "-")


def _f(x, d=1, pct=False):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return "–"
    return f"{x:.{d}f}" + (" %" if pct else "")


def _robust(r: dict | None) -> str:
    if not r:
        return "–"
    from find_stocks import backtest
    try:
        return "robust" if backtest.robust(r) else ("unsicher" if (r.get("avg_net_pct") or 0) > 0 else "verliert")
    except (KeyError, TypeError):
        return "?"


def _table(title: str, head: list[str], rows: list[list[str]]) -> None:
    print(f"\n{title}")
    w = [max(len(str(x)) for x in col) for col in zip(head, *rows)] if rows else [len(h) for h in head]
    print("  ".join(h.ljust(n) for h, n in zip(head, w)))
    print("  ".join("-" * n for n in w))
    for r in rows:
        print("  ".join(str(x).ljust(n) for x, n in zip(r, w)))


def vergleich(alt: Path, runde9: Path | None) -> None:
    conn = _conn()
    old = {(r["broker"], r["setup"], r["side"], r["horizon"]): r
           for r in json.loads((alt / "backtest_stats.json").read_text())} if (alt / "backtest_stats.json").exists() \
        else {}
    new = {(r["broker"], r["setup"], r["side"], r["horizon"]): dict(r)
           for r in conn.execute("SELECT * FROM backtest_stats")}
    rows = []
    for k in sorted(set(old) | set(new)):
        o, n = old.get(k), new.get(k)
        rows.append([k[0], k[1], k[2], k[3], _f((o or {}).get("trades"), 0), _f((n or {}).get("trades"), 0),
                     _f((o or {}).get("avg_net_pct"), 2), _f((n or {}).get("avg_net_pct"), 2),
                     _f((o or {}).get("t_stat"), 2), _f((n or {}).get("t_stat"), 2),
                     _f((o or {}).get("dsr"), 2), _f((n or {}).get("dsr"), 2), _robust(o), _robust(n)])
    _table("App-Statistik (backtest_stats): alt = t je Trade, Ausstieg zum Schluss; neu = t mit Monats-Clustern, "
           "Ausstieg zur nächsten Eröffnung",
           ["Broker", "Setup", "Seite", "Horizont", "n alt", "n neu", "Ø netto alt", "neu", "t alt", "t neu",
            "DSR alt", "neu", "Urteil alt", "neu"], rows)

    od = {(d["broker"], d["variant"]): d for d in json.loads((alt / "backtest_depot.json").read_text())} \
        if (alt / "backtest_depot.json").exists() else {}
    nd = {}
    for r in conn.execute("SELECT * FROM backtest_depot"):
        try:
            res = json.loads(r["result"])
        except ValueError:
            continue
        nd[(r["broker"], r["variant"])] = {"computed": r["computed"], **{k: res.get(k) for k in _DEPOT_KEYS},
                                           "streuung": res.get("streuung")}
    rows = []
    for k in sorted(set(od) | set(nd)):
        o, n = od.get(k) or {}, nd.get(k) or {}
        so, sn = o.get("streuung") or {}, n.get("streuung") or {}
        rows.append([k[0], k[1], f"{o.get('start', '–')}…{o.get('end', '–')}", f"{n.get('start', '–')}…{n.get('end', '–')}",
                     _f(o.get("cagr_after_tax"), 1, True), _f(n.get("cagr_after_tax"), 1, True),
                     _f(so.get("cagr_median"), 1, True), _f(sn.get("cagr_median"), 1, True),
                     _f(o.get("etf_cagr_after_tax"), 1, True), _f(n.get("etf_cagr_after_tax"), 1, True),
                     _f(so.get("beat_etf_pct"), 0, True), _f(sn.get("beat_etf_pct"), 0, True),
                     _f(o.get("sharpe"), 2), _f(n.get("sharpe"), 2), _f(o.get("etf_sharpe"), 2),
                     _f(n.get("etf_sharpe"), 2)])
    _table("Depot-Backtest nach Steuern (backtest_depot): neu = Zeitfenster ab Backtest-Beginn, ETF mit jährlich "
           "genutztem Freibetrag, Regelwahl walk-forward, Sharpe beider Seiten nach Steuer",
           ["Broker", "Variante", "Zeitraum alt", "Zeitraum neu", "CAGR alt", "neu", "Median alt", "neu",
            "ETF alt", "neu", "> ETF alt", "neu", "Sharpe alt", "neu", "ETF-Sharpe alt", "neu"], rows)

    if runde9 and (runde9 / "urteil.csv").exists():
        import pandas as pd
        import yaml
        ur = pd.read_csv(runde9 / "urteil.csv")
        old_ev = yaml.safe_load((alt / "signal_evidence.yaml").read_text()) if (alt / "signal_evidence.yaml").exists() \
            else {}
        tr = pd.read_csv(runde9 / "trades.csv") if (runde9 / "trades.csv").exists() else None
        rows = []
        for _, r in ur[ur["regel"] == "standard"].iterrows():
            m = r["markt"]
            t_new = t_naiv = "–"
            if tr is not None:
                sel = tr[(tr["regel"] == "standard") & (tr["markt"] == m)]
                if len(sel):
                    first = sel.iloc[0]   # erster Zeitraum = ganzer Zeitraum
                    t_new, t_naiv = _f(first.get("t_alpha")), _f(first.get("t_alpha_naiv"))
            rows.append([m, (old_ev.get("momentum_trend") or {}).get(m, "–") if m != "alle" else "–", r["stufe"],
                         t_naiv, t_new])
        _table("Markt-Etiketten der Standardregel (runde9): alt = signal_evidence.yaml vor dem Lauf",
               ["Markt", "Etikett alt", "neu", "t Alpha naiv", "t Alpha Cluster"], rows)
        print(f"\nÜbernehmen (schreibt find_stocks/config/signal_evidence.yaml, danach committen):\n"
              f"  python -m find_stocks.runde9 --urteile {runde9 / 'urteil.csv'}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python werkzeuge/neu_rechnen.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sichern")
    s.add_argument("--aus", required=True)
    v = sub.add_parser("varianten")
    v.add_argument("--alt", required=True)
    c = sub.add_parser("vergleich")
    c.add_argument("--alt", required=True)
    c.add_argument("--runde9")
    a = ap.parse_args(argv)
    if a.cmd == "sichern":
        sichern(Path(a.aus))
    elif a.cmd == "varianten":
        varianten(Path(a.alt))
    else:
        vergleich(Path(a.alt), Path(a.runde9) if a.runde9 else None)


if __name__ == "__main__":
    main()
