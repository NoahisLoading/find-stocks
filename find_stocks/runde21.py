"""Runde 21: Beeinflussen Unternehmensmeldungen die Kaufsignale sinnvoll? (Vorab-Karte in docs/experimente.md)

Anlass: Micron am 9. 12. 2026. Gute Nachricht (Rückkauf), Kurs +10 %, Rang 97 %, aber noch 7 % unter der
200-Tage-Linie, also kein Signal. Noah möchte, dass News die Signale beeinflussen.

Datenquelle: Yahoo liefert nur die News der letzten Tage. Zeitpunktgenau und kostenlos gibt es nur die
SEC-Pflichtmeldungen 8-K (data.sec.gov/submissions), mit Meldedatum und Ereignis-Nummern ("Items"), nur US.
Die Items sagen, WAS gemeldet wurde, nicht ob es gut oder schlecht ist. Die Richtung kommt daher aus der Kursreaktion
gegen den Markt (Schluss vor der Meldung bis Schluss des ersten Handelstags nach dem Meldetag).

Ereignisse (fest vor dem Lauf):
  gut       Item 2.02 (Quartalszahlen) mit Kursreaktion ≥ +2 % gegen den Markt
  schlecht  Item 2.02 mit Kursreaktion ≤ −2 %, oder ein hartes Ereignis:
  hart      1.03 Insolvenz, 2.06 Wertberichtigung, 3.01 Börsen-Warnbrief/Delisting, 4.01 Prüferwechsel,
            4.02 Bilanz nicht mehr verlässlich (Korrektur)
Bekannt ab dem Schluss des ersten Handelstags NACH dem Meldetag (Meldungen kommen oft nach Börsenschluss).

Varianten (alle sonst wie die Standardregel momentum_trend, Mittel-Horizont):
  basis             heute
  L1_lockern_gut    nach guter Meldung reicht 10 Handelstage lang Kurs > 0,90 × 200-Tage-Linie (Rang bleibt ≥ 90 %)
  R1_news_rang      Meldungs-Saldo (gut − schlecht, 63 Handelstage) mit Gewicht 0,15 im Composite-Rang
  V1_veto_schlecht  kein Einstieg 21 Handelstage nach schlechter Meldung
  V2_veto_hart      kein Einstieg 63 Handelstage nach hartem Ereignis

Kriterium wie immer: Depot nach Kosten und Steuern über dem Welt-ETF und über der Basis, in ≥ 60 % der Läufe,
in beiden Hälften über dem ETF, und je Trade gegen die Basis t > 2. Zeitpunktgenau (S&P-500-Mitglieder am Tag).

    python -m find_stocks.runde21 laden --db KOPIE.db          # 8-K-Meldungen von der SEC (nur auf dem Mac)
    python -m find_stocks.runde21 test --db KOPIE.db --zeitpunktgenau --csv ORDNER
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import urllib.error

import numpy as np
import pandas as pd

from . import edgar, factors, fees, research, runde4
from .research import Variant

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
FILES_URL = "https://data.sec.gov/submissions/{name}"
HARD_ITEMS = ("1.03", "2.06", "3.01", "4.01", "4.02")
REACTION = 0.02
RELAX_DAYS, VETO_DAYS, HARD_DAYS, SCORE_DAYS = 10, 21, 63, 63

SCHEMA = """
CREATE TABLE IF NOT EXISTS sec_8k (ticker TEXT, cik INTEGER, accession TEXT, filed TEXT, accepted TEXT,
                                   form TEXT, items TEXT, PRIMARY KEY (ticker, accession));
"""


def variants() -> list[Variant]:
    return [
        Variant("basis", "-", "aktuelle Regel"),
        Variant("L1_lockern_gut", "N", "nach guter Meldung 10 Tage Kurs > 0,9 × MA200 erlaubt",
                relax_on="gut10", relax_ma200=0.10),
        Variant("R1_news_rang", "N", "Meldungs-Saldo mit Gewicht 0,15 im Composite", extra_weights={"saldo": 0.15}),
        Variant("V1_veto_schlecht", "N", "kein Einstieg 21 Tage nach schlechter Meldung", veto_on="schlecht21"),
        Variant("V2_veto_hart", "N", "kein Einstieg 63 Tage nach hartem Ereignis", veto_on="hart63"),
    ]


# ---------------------------------------------------------------- Laden

def _rows(block: dict) -> list[dict]:
    keys = ("accessionNumber", "filingDate", "acceptanceDateTime", "form", "items")
    cols = [block.get(k) or [] for k in keys]
    n = min(len(c) for c in cols) if cols else 0
    out = []
    for j in range(n):
        form = str(cols[3][j])
        if form not in ("8-K", "8-K/A"):
            continue
        out.append({"accession": cols[0][j], "filed": cols[1][j], "accepted": cols[2][j], "form": form,
                    "items": str(cols[4][j] or "")})
    return out


def parse_submissions(js: dict) -> tuple[list[dict], list[str]]:
    """8-K-Zeilen aus dem 'recent'-Block und die Namen der älteren Teil-Dateien."""
    f = js.get("filings") or {}
    return _rows(f.get("recent") or {}), [x["name"] for x in f.get("files") or [] if x.get("name")]


def fetch(conn: sqlite3.Connection, ua: str | None = None, only: list[str] | None = None, pause: float = 0.12,
          log=print) -> dict:
    ua = ua or os.environ.get("SEC_USER_AGENT") or edgar._local_ua() or edgar.DEFAULT_UA
    conn.executescript(edgar.SCHEMA + SCHEMA)
    tickers = only or sorted(edgar.us_tickers(conn))
    known = {r[0]: int(r[1]) for r in conn.execute("SELECT ticker, cik FROM sec_ciks WHERE cik IS NOT NULL")}
    tmap = None
    st = {"tickers": len(tickers), "ohne_cik": 0, "meldungen": 0}
    cache: dict[int, list[dict]] = {}
    for i, tk in enumerate(tickers, 1):
        cik = known.get(tk)
        if cik is None:
            if tmap is None:
                tmap = edgar.ticker_map(ua)
            cik = tmap.get(tk.upper())
        if cik is None:
            st["ohne_cik"] += 1
            continue
        if cik not in cache:
            rows: list[dict] = []
            try:
                time.sleep(pause)
                rows, files = parse_submissions(json.loads(edgar._get(SUBMISSIONS_URL.format(cik=cik), ua)))
                for name in files:
                    time.sleep(pause)
                    rows += _rows(json.loads(edgar._get(FILES_URL.format(name=name), ua)))
            except urllib.error.HTTPError:
                pass
            cache[cik] = rows
        rows = cache[cik]
        conn.execute("DELETE FROM sec_8k WHERE ticker=?", (tk,))
        conn.executemany("INSERT OR REPLACE INTO sec_8k VALUES (?,?,?,?,?,?,?)",
                         [(tk, cik, r["accession"], r["filed"], r["accepted"], r["form"], r["items"]) for r in rows])
        conn.commit()
        st["meldungen"] += len(rows)
        if i % 50 == 0:
            log(f"  {i}/{len(tickers)} Ticker, {st['meldungen']} 8-K-Meldungen")
    return st


def load_8k(conn: sqlite3.Connection) -> pd.DataFrame:
    try:
        return pd.read_sql("SELECT ticker, filed, form, items FROM sec_8k", conn)
    except Exception:  # noqa: BLE001  Tabelle fehlt
        return pd.DataFrame(columns=["ticker", "filed", "form", "items"])


# ---------------------------------------------------------------- Ereignisse

def classify(items: str, reaction: float | None) -> tuple[int, int, int]:
    """(gut, schlecht, hart) für eine Meldung. reaction = Kursreaktion gegen den Markt (Anteil) oder None."""
    its = {x.strip() for x in str(items or "").split(",") if x.strip()}
    hard = int(bool(its & set(HARD_ITEMS)))
    good = bad = 0
    if "2.02" in its and reaction is not None and np.isfinite(reaction):
        good = int(reaction >= REACTION)
        bad = int(reaction <= -REACTION)
    return good, int(bad or hard), hard


def events(m8k: pd.DataFrame, data: dict[str, pd.DataFrame], bench: pd.Series | None,
           idx: pd.DatetimeIndex) -> dict[str, pd.DataFrame]:
    """Tägliche Ereignis-Zähler (Datum × Aktie) am Tag, an dessen Schluss die Meldung bekannt ist."""
    good, bad, hard = ({} for _ in range(3))
    b = bench.reindex(idx, method="ffill") if bench is not None else None
    m8k = m8k[m8k["form"] == "8-K"]
    for tk, g in m8k.groupby("ticker"):
        if tk not in data:
            continue
        c = data[tk]["Close"].reindex(idx)
        valid = c.notna().to_numpy()
        cv = c.to_numpy(dtype=float)
        bv = b.to_numpy(dtype=float) if b is not None else None
        gs, bs, hs = (np.zeros(len(idx)) for _ in range(3))
        for filed, items in zip(pd.to_datetime(g["filed"], errors="coerce"), g["items"]):
            if pd.isna(filed):
                continue
            k0 = int(idx.searchsorted(filed, side="left"))     # erster Handelstag ≥ Meldetag
            k = int(idx.searchsorted(filed, side="right"))     # erster Handelstag > Meldetag: bekannt am Schluss
            if k >= len(idx) or k0 < 1 or not (valid[k] and valid[k0 - 1]):
                continue
            r = cv[k] / cv[k0 - 1] - 1
            if bv is not None and np.isfinite(bv[k]) and np.isfinite(bv[k0 - 1]) and bv[k0 - 1] > 0:
                r -= bv[k] / bv[k0 - 1] - 1
            gd, bd, hd = classify(items, r)
            gs[k] += gd
            bs[k] += bd
            hs[k] += hd
        good[tk], bad[tk], hard[tk] = gs, bs, hs
    mk = lambda d: pd.DataFrame(d, index=idx) if d else pd.DataFrame(index=idx)  # noqa: E731
    return {"gut": mk(good), "schlecht": mk(bad), "hart": mk(hard)}


def flags(ev: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Merker für die Varianten: Ereignis in den letzten n Handelstagen (inklusive heute)."""
    roll = lambda df, n: df.rolling(n, min_periods=1).sum()  # noqa: E731
    return {"gut10": (roll(ev["gut"], RELAX_DAYS) > 0).astype(float),
            "schlecht21": (roll(ev["schlecht"], VETO_DAYS) > 0).astype(float),
            "hart63": (roll(ev["hart"], HARD_DAYS) > 0).astype(float),
            "saldo_roh": roll(ev["gut"], SCORE_DAYS) - roll(ev["schlecht"], SCORE_DAYS)}


# ---------------------------------------------------------------- Ablauf

def run_all(conn, fm, position_eur=530.0, first_test_year=2012, split_year=2019, slots=3, capital=1600.0,
            runs=200, point_in_time=False, max_n=None, log=print, end_year=2026) -> dict:
    from .runde15 import alpha_t
    dfs, mk, sc, bench, shares = research.load(conn, ["us"], max_n)
    members = None
    if point_in_time:
        from . import survivorship
        members, _, note = survivorship.prepare(conn, dfs, mk, sc)
        log(note)
    m8k = load_8k(conn)
    if m8k.empty:
        raise SystemExit("Keine 8-K-Daten: zuerst `python -m find_stocks.runde21 laden`.")
    m8k = m8k[m8k["ticker"].isin(dfs.keys())]
    prep = research.prepare(dfs, mk, sc, bench, shares)
    idx = prep.panel.comp_rank.index
    b = bench.get("us")
    ev = events(m8k, prep.data, b["Close"] if b is not None and not b.empty else None, idx)
    fl = flags(ev)
    cov = {y: int((m8k["filed"].str[:4] == str(y)).sum()) for y in range(2008, end_year + 1)}
    log(f"Runde 21 über {len(dfs)} US-Aktien, {m8k['ticker'].nunique()} mit 8-K. Meldungen je Jahr: {cov}")
    sums = {k: int(v.to_numpy().sum()) for k, v in ev.items()}
    log(f"Ereignisse gesamt: {sums}")
    for k in ("gut10", "schlecht21", "hart63"):
        prep.extra_z[k] = fl[k]
    prep.extra_z["saldo"] = factors.zscore(fl["saldo_roh"].reindex(columns=prep.panel.comp_rank.columns), sc, mk)
    results = {}
    for v in variants():
        log(f"  rechne {v.name}: {v.note}")
        results[v.name] = research.run_variant(prep, v, fm, position_eur, members=members)
    start = pd.Timestamp(f"{first_test_year}-01-01")
    sp = f"{split_year}-01-01"
    trade_table = runde4.per_trade(results, start)
    trade_table["alpha_t"] = [alpha_t(results[v], f"{first_test_year}-01-01").get("t") for v in trade_table["variante"]]
    trade_table["alpha 1. H"] = [alpha_t(results[v], f"{first_test_year}-01-01", sp).get("alpha")
                                 for v in trade_table["variante"]]
    trade_table["alpha 2. H"] = [alpha_t(results[v], sp).get("alpha") for v in trade_table["variante"]]
    halves = {}
    for a, bnd in ((f"{first_test_year}-01-01", sp), (sp, None)):
        sub = {k: [r for r in v if pd.Timestamp(r.entry_date) >= pd.Timestamp(a)
                   and (bnd is None or pd.Timestamp(r.entry_date) < pd.Timestamp(bnd))] for k, v in results.items()}
        halves[f"{a[:4]}–{int(bnd[:4]) - 1 if bnd else end_year}"] = runde4.per_trade(sub, pd.Timestamp(a))
    periods = [(f"{first_test_year}-01-01", None), (f"{first_test_year}-01-01", sp), (sp, None)]
    dep = runde4.depot(conn, dfs, results, fm, periods, slots, capital, runs, log)
    full = f"{first_test_year}–{end_year}"
    hl = [x for x in dep["zeitraum"].unique() if x != full]
    urteil = runde4.judge(dep, full, hl).merge(trade_table[["variante", "t_diff", "alpha_t"]], on="variante",
                                               how="left")
    urteil["je Trade t > 2"] = [(r["t_diff"] or 0) > 2 for _, r in urteil.iterrows()]
    urteil["bestanden"] = (urteil["über ETF und Basis"] & urteil["≥ 60 % der Läufe"] & urteil["beide Hälften"]
                           & urteil["je Trade t > 2"])
    return {"trades": trade_table, "haelften": halves, "depot": dep, "urteil": urteil, "ereignisse": sums,
            "abdeckung": cov, "results": results}


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde21")
    ap.add_argument("aktion", choices=["laden", "test"])
    ap.add_argument("--db")
    ap.add_argument("--nur", nargs="+")
    ap.add_argument("--broker", default="tr")
    ap.add_argument("--tarif", default="bestpreis")
    ap.add_argument("--positionsgroesse", type=float, default=530.0)
    ap.add_argument("--plaetze", type=int, default=3)
    ap.add_argument("--kapital", type=float, default=1600.0)
    ap.add_argument("--testjahre-ab", type=int, default=2012)
    ap.add_argument("--teilung", type=int, default=2019)
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--zeitpunktgenau", action="store_true")
    ap.add_argument("--max-aktien", type=int)
    ap.add_argument("--csv", help="Ordner für CSV-Ausgaben")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    if a.aktion == "laden":
        print(fetch(conn, only=a.nur))
        return
    fm = fees.model(a.broker, a.tarif)
    out = run_all(conn, fm, a.positionsgroesse, a.testjahre_ab, a.teilung, a.plaetze, a.kapital, a.laeufe,
                  a.zeitpunktgenau, a.max_aktien)
    with pd.option_context("display.width", 250, "display.max_columns", 40, "display.max_rows", 200):
        print("\nJe Trade ab Testbeginn:")
        print(out["trades"].to_string(index=False))
        for k, v in out["haelften"].items():
            print(f"\nJe Trade {k}:")
            print(v.to_string(index=False))
        print("\nDepot nach Kosten und Steuern, % pro Jahr:")
        print(out["depot"].to_string(index=False))
        print("\nUrteil (Vorab-Kriterium):")
        print(out["urteil"].to_string(index=False))
    if a.csv:
        p = Path(a.csv)
        p.mkdir(parents=True, exist_ok=True)
        for k in ("trades", "depot", "urteil"):
            out[k].to_csv(p / f"runde21-{k}.csv", index=False)


if __name__ == "__main__":
    main()
