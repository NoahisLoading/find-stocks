"""Runde 17: Analysten-Scoring aus Runde 15 auf US-Mittelwerte (S&P 400) und -Nebenwerte (S&P 600).

Vorab-Karte in docs/experimente.md. Gleiche Bausteine, gleicher Score, gleiche Varianten und gleiches Kriterium wie
Runde 15, nur ein anderes Universum: Faktoren wirken laut Forschung bei kleineren Werten eher (weniger Analysten,
langsamere Verarbeitung von Nachrichten).

Zeitpunktgenau: Die Indexzugehörigkeit kommt aus alten Versionen der Wikipedia-Listen (je Quartal die erste
Version, Datei daten/runde17/index_historie.json.gz). S&P 400 ab 2011, S&P 600 erst ab Februar 2019 (vorher gibt es
keine Liste; bis Anfang 2021 stand dort die S&P-1000-Liste, die 600 ergibt sich als 1000 ohne 400). Eine Aktie gilt
ab einer Version als Mitglied bis zur nächsten Version, in der sie fehlt. Ausgeschiedene Firmen werden mit Kursen
von Yahoo und SEC-Zahlen nachgeladen, soweit es sie noch gibt.

Ablauf auf dem Mac (SEC und Yahoo sind nur dort erreichbar), immer auf einer Kopie der Datenbank:
    python -m find_stocks.runde17 laden --db KOPIE.db     # Kurse ausgeschiedener Firmen + SEC-Zahlen
    python -m find_stocks.runde17 test  --db KOPIE.db --csv ORDNER
"""
from __future__ import annotations

import gzip
import json
from datetime import date
from pathlib import Path

import pandas as pd

from . import research, runde15, sectors, survivorship

HIST = Path(__file__).resolve().parent.parent / "daten" / "runde17" / "index_historie.json.gz"
EXPECTED = {"sp400": 400, "sp600": 600, "sp1000": 1000}
MARKET_OF = {"sp400": "us_mid", "sp600": "us_small"}
# Testzeiträume (vorab): S&P 400 wie Runde 15, S&P 600 erst ab der ersten Liste
WINDOWS = {"us_mid": (2012, 2019), "us_small": (2020, 2023)}


def load_history(path: Path = HIST) -> dict[str, dict[str, list[dict]]]:
    """{"sp400": {datum: [{"ticker", "name", "cik", "sector"}]}, "sp600": ..., "sp1000": ...} ohne unvollständige
    Versionen (weniger als 95 % der erwarteten Zahl)."""
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        raw = json.load(fh)
    inf = raw.get("info", {})
    out: dict[str, dict[str, list[dict]]] = {}
    for idx in EXPECTED:
        keep = {}
        for d, tickers in raw.get(idx, {}).items():
            if len(tickers) < 0.95 * EXPECTED[idx]:
                continue
            seen = {}
            for t in tickers:
                tk = survivorship.norm(t)
                if tk and tk not in seen:
                    seen[tk] = {**inf.get(t, {}), "ticker": tk}
            keep[d] = list(seen.values())
        out[idx] = dict(sorted(keep.items()))
    return out


def _sets(snaps: dict[str, list[dict]]) -> list[tuple[pd.Timestamp, set[str]]]:
    return [(pd.Timestamp(d), {r["ticker"] for r in rows}) for d, rows in sorted(snaps.items())]


def snapshot_sets(hist: dict) -> dict[str, list[tuple[pd.Timestamp, set[str]]]]:
    """Mitglieder je Version für S&P 400 und S&P 600 (600 aus 1000 minus 400, solange es nur die 1000 gibt)."""
    s400 = _sets(hist.get("sp400", {}))
    s600 = _sets(hist.get("sp600", {}))
    for d, members in _sets(hist.get("sp1000", {})):
        prev = [m for dd, m in s400 if dd <= d]
        if prev:
            s600.append((d, members - prev[-1]))
    s600.sort(key=lambda x: x[0])
    return {"us_mid": s400, "us_small": s600}


def member_series(snaps: list[tuple[pd.Timestamp, set[str]]], index: pd.DatetimeIndex, tk: str) -> pd.Series:
    """Mitglied ab der Version, in der die Aktie steht, bis zur nächsten Version (vor der ersten Version: nein)."""
    m = pd.Series(False, index=index)
    for k, (d, members) in enumerate(snaps):
        if tk not in members:
            continue
        hi = snaps[k + 1][0] if k + 1 < len(snaps) else index[-1] + pd.Timedelta(days=1)
        m[(index >= d) & (index < hi)] = True
    return m


def info(hist: dict) -> dict[str, dict]:
    """Je Ticker die letzte bekannte Zeile (Name, CIK, Sektor) und der Index."""
    out: dict[str, dict] = {}
    for idx in ("sp1000", "sp400", "sp600"):
        for d, rows in sorted(hist.get(idx, {}).items()):
            for r in rows:
                prev = out.get(r["ticker"], {})
                out[r["ticker"]] = {"name": r.get("name") or prev.get("name", ""),
                                    "cik": r.get("cik") or prev.get("cik", ""),
                                    "sector": r.get("sector") or prev.get("sector", ""),
                                    "last": d, "idx": idx if idx != "sp1000" else prev.get("idx", "sp600")}
    return out


ACTIVE = ("us", "us_mid", "us_small")


def active(conn) -> dict[str, str]:
    """Heute aktive US-Werte (S&P 500, Nasdaq-100, S&P 400, S&P 600) -> Markt."""
    return {r[0]: r[1] for r in conn.execute(
        "SELECT ticker, market FROM securities WHERE market IN ('us','us_mid','us_small') "
        "AND IFNULL(indices,'') NOT IN ('', 'ausgeschieden')")}


def candidates(conn, hist: dict) -> dict[str, dict]:
    """Alle Ticker, die je in einer Version stehen, mit letzter Mitgliedschaft je Markt und ob sie heute noch in
    einem US-Index sind (gone=False) oder ausgeschieden (gone=True)."""
    now = active(conn)
    inf = info(hist)
    out: dict[str, dict] = {}
    for m, snaps in snapshot_sets(hist).items():
        for d, members in snaps:
            for tk in members:
                r = out.setdefault(tk, {**inf.get(tk, {}), "gone": tk not in now, "last": {}, "market": m})
                r["last"][m] = max(r["last"].get(m, d), d)
                if r["last"][m] >= max(r["last"].values()):
                    r["market"] = m
    return out


def removed(conn, hist: dict) -> dict[str, dict]:
    return {tk: r for tk, r in candidates(conn, hist).items() if r["gone"]}


# ---------------------------------------------------------------- laden (auf dem Mac)

def fetch(conn, log=print, sec: bool = True, prices: bool = True) -> dict:
    from . import data, edgar
    hist = load_history()
    cand = candidates(conn, hist)
    gone = {tk: r for tk, r in cand.items() if r["gone"]}
    log(f"Indexhistorie: {', '.join(f'{k} {len(v)} Versionen' for k, v in hist.items())}; "
        f"{len(cand)} Ticker je in S&P 400/600, davon {len(gone)} heute in keinem US-Index")
    for tk, r in gone.items():
        conn.execute("INSERT OR IGNORE INTO securities (ticker, name, market, currency, sector, indices, updated) "
                     "VALUES (?,?,?,?,?,?,?)", (tk, r.get("name") or tk, r["market"], "USD",
                                               sectors.normalize(r.get("sector")), "ausgeschieden",
                                               date.today().isoformat()))
    conn.commit()
    stats = {"kandidaten": len(cand), "ausgeschieden": len(gone)}
    have = {r[0] for r in conn.execute("SELECT DISTINCT ticker FROM prices")}
    if prices:
        todo = sorted(t for t in cand if t not in have)
        log(f"Lade 20 Jahre Kurse für {len(todo)} Ticker ohne Kurse (Yahoo hat viele ausgeschiedene nicht mehr) ...")
        stats["kurse_neu"] = data.backfill(conn, todo, years=20, log=lambda *_: None)
        have = {r[0] for r in conn.execute("SELECT DISTINCT ticker FROM prices")}
    if sec:
        names = {r[0]: r[1] for r in conn.execute("SELECT ticker, name FROM securities")}
        cur = [r[0] for r in conn.execute("SELECT ticker FROM securities WHERE market IN ('us_mid','us_small')")]
        only = sorted(t for t in set(cur) | set(cand) if t in have and not t.startswith("^"))
        hints = {tk: {"name": (cand.get(tk) or {}).get("name") or names.get(tk) or "",
                      "cik": (cand.get(tk) or {}).get("cik") or "", "removed": tk in gone} for tk in only}
        log(f"Lade SEC-Zahlen für {len(only)} Ticker ...")
        stats["sec"] = edgar.fetch(conn, only=only, hints=hints, log=log)
    return stats


# ---------------------------------------------------------------- test

def universe(conn, market: str, point_in_time: bool, hist: dict, log=print):
    """Kurse und Mitgliedszeiten eines Markts. Heute: nur heutige Mitglieder, ohne Mitgliedszeiten."""
    from . import data
    dfs, mk, sc, bench, shares = research.load(conn, [market], scan_only=False)
    if not point_in_time:
        return dfs, mk, sc, bench, shares, None, f"{market} heute: {len(dfs)} Aktien der heutigen Liste"
    snaps = snapshot_sets(hist)[market]
    cand = {tk: r for tk, r in candidates(conn, hist).items() if market in r["last"]}
    funda = sectors.load(conn)
    secs = {r[0]: r[1] for r in conn.execute("SELECT ticker, sector FROM securities")}
    reasons: dict[str, int] = {}
    used = {"lebt": 0, "ausgeschieden": 0}
    n_gone = sum(1 for r in cand.values() if r["gone"])
    for tk, r in cand.items():
        if tk in dfs:
            continue
        df = data.load_prices(conn, tk)
        why = None
        if r["gone"]:
            last_member = r["last"][market]
            nxt = [d for d, _ in snaps if d > last_member]
            out_on = (nxt[0] if nxt else last_member).strftime("%Y-%m-%d")
            why = survivorship.valid_history(df, out_on, False)
        if why is None and len(df) <= 300:
            why = "zu kurze Kursreihe"
        if why:
            reasons[why] = reasons.get(why, 0) + 1
            continue
        dfs[tk] = df
        mk[tk] = market
        sc[tk] = sectors.normalize((funda.get(tk) or {}).get("sector") or secs.get(tk) or r.get("sector") or "")
        used["ausgeschieden" if r["gone"] else "lebt"] += 1
    members = {}
    for tk in list(dfs):
        s = member_series(snaps, dfs[tk].index, tk)
        if s.any():
            members[tk] = s
        else:
            dfs.pop(tk), mk.pop(tk, None), sc.pop(tk, None)
    cover = {}
    for d, mem in snaps:
        if d.month <= 3 or d == snaps[0][0]:
            cover.setdefault(d.year, round(100 * len(mem & set(members)) / max(len(mem), 1)))
    why = ", ".join(f"{n} {k}" for k, n in sorted(reasons.items(), key=lambda x: -x[1]))
    text = (f"{market} zeitpunktgenau: {len(members)} Aktien mit Mitgliedszeiten aus {len(snaps)} Listen-Versionen "
            f"({snaps[0][0].date()} bis {snaps[-1][0].date()}); dazu {used['lebt']} heute in anderem US-Index und "
            f"{used['ausgeschieden']} von {n_gone} ausgeschiedenen mit brauchbaren Kursen (verworfen: {why or 'keine'}). "
            f"Anteil der Listenmitglieder mit Kursen am Jahresanfang (%): {cover}")
    return dfs, mk, sc, bench, shares, members, text


def run(conn, fm, market: str, point_in_time: bool, position_eur=530.0, slots=3, capital=1600.0, runs=200,
        depot_runs=True, log=print) -> dict:
    hist = load_history()
    dfs, mk, sc, bench, shares, members, text = universe(conn, market, point_in_time, hist, log)
    log(text)
    first, split = WINDOWS[market]
    out = runde15.evaluate(conn, fm, dfs, mk, sc, bench, shares, members, market, position_eur, first, split, slots,
                           capital, runs, depot_runs, log, label=f"Runde 17 {market}")
    out["text"] = text
    return out


def main(argv: list[str] | None = None) -> None:
    import argparse

    from . import db, fees
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde17")
    ap.add_argument("aktion", choices=["laden", "test", "info"])
    ap.add_argument("--db", required=True, help="Kopie der Datenbank (nie die echte)")
    ap.add_argument("--markt", nargs="+", default=["us_mid", "us_small"], choices=["us_mid", "us_small"])
    ap.add_argument("--nur", choices=["heute", "zeitpunktgenau"])
    ap.add_argument("--ohne-sec", action="store_true")
    ap.add_argument("--ohne-kurse", action="store_true")
    ap.add_argument("--nur-labor", action="store_true")
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--csv", help="Ordner für CSV-Ausgaben")
    a = ap.parse_args(argv)
    real = Path("~/.find_stocks/find_stocks.db").expanduser().resolve()
    if Path(a.db).expanduser().resolve() == real:
        raise SystemExit("Bitte eine Kopie der Datenbank nehmen, nicht die echte.")
    conn = db.connect(Path(a.db))
    if a.aktion == "info":
        hist = load_history()
        for m, snaps in snapshot_sets(hist).items():
            print(m, len(snaps), "Versionen", snaps[0][0].date(), "bis", snaps[-1][0].date(),
                  "Größen", [len(s) for _, s in snaps])
        c = candidates(conn, hist)
        print("Ticker je in den Listen:", len(c), "davon heute in keinem US-Index:", sum(r["gone"] for r in c.values()))
        return
    if a.aktion == "laden":
        print(fetch(conn, sec=not a.ohne_sec, prices=not a.ohne_kurse))
        return
    fm = fees.model("tr", "bestpreis")
    modes = [a.nur == "zeitpunktgenau"] if a.nur else [False, True]
    for market in a.markt:
        for pit in modes:
            tag = f"{market}-{'pit' if pit else 'heute'}"
            out = run(conn, fm, market, pit, runs=a.laeufe, depot_runs=not a.nur_labor)
            with pd.option_context("display.width", 250, "display.max_columns", 40, "display.max_rows", 200):
                print(f"\n===== {tag}: {out['text']}")
                print("Abdeckung:", out["abdeckung"])
                print(out["labor"].to_string(index=False))
                print(out["korrelation"].to_string())
                for k in ("trades", "depot", "urteil"):
                    if k in out:
                        print(f"\n{k}:")
                        print(out[k].to_string(index=False))
                for k, v in out.get("haelften", {}).items():
                    print(f"\nJe Trade {k}:")
                    print(v.to_string(index=False))
            if a.csv:
                p = Path(a.csv)
                p.mkdir(parents=True, exist_ok=True)
                for k in ("labor", "trades", "depot", "urteil"):
                    if k in out:
                        out[k].to_csv(p / f"{tag}-{k}.csv", index=False)
                out["korrelation"].to_csv(p / f"{tag}-korrelation.csv")
                (p / f"{tag}-text.txt").write_text(f"{out['text']}\nAbdeckung: {out['abdeckung']}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
