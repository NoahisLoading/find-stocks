"""Trendfolge am 52-Wochen-Hoch (TF10 aus Runde 9) als reine Beobachtung im Live-Betrieb.

In Runde 9 verdiente TF10 je Trade in allen 11 Märkten mehr als der eigene Index, schlug im Depot mit 3 Plätzen
den Welt-ETF nach Steuern aber nicht verlässlich. Deshalb wird sie **nicht** Kaufsignal, sondern läuft ab `START`
jeden Tag über alle Aktien des Signal-Scans mit (Vorab-Karte: docs/experimente.md, „Runde 9b“):

1. Die Regel (runde9.trend_trades, k = 10) wird auf den aktuellen Kursen nachgespielt. Jeder Trade mit Signal ab
   `START` steht in `tf_trades`; Signaltag, Kauftag und Kaufkurs bleiben nach dem ersten Eintrag eingefroren,
   Ausstieg und Ergebnis werden fortgeschrieben, bis der Nachzieh-Stop greift. Nach einem Split zählt die Rendite
   innerhalb der umgerechneten Kursreihe.
2. Die Treffer des Tages (neues 52-Wochen-Schlusshoch, würden morgen gekauft) landen in `tf_hits`.
3. `auswertung` vergleicht mit dem Welt-ETF: je Trade in Euro (gleicher Zeitraum im ETF), je Markt, und als kleines
   Depot nach Kosten und Steuern (depotsim, 1.600 €, 3 Plätze, Auswahl wie im Backtest zufällig, Median). Offene
   Trades zählen in beiden Rechnungen mit dem letzten Kurs.

Nichts davon ändert Scan oder Signale der App.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import date, datetime

import numpy as np
import pandas as pd

from . import config, data, depotsim, fees, markets, runde9, universe
from .backtest import TradeResult
from .gewinnwachstum import (KURSE_VERALTET_TAGE, aktuell_mitglied, ehemalige_aus_protokoll, ist_mitglied,
                             kurse_ehemaliger_auffrischen, mitglieder_stand)
from . import sql

VERSION = "TF10-9b"
START = "2026-12-08"          # erster Signaltag der Beobachtung
CHECK = "2027-12-07"          # erste Auswertung (vorab festgelegt; Trades laufen im Schnitt rund 230 Handelstage)
CHECK_2 = "2028-12-05"        # zweite Auswertung
K = runde9.VARIANTS["TF10"]
MIN_TRADES = 30               # beendete Trades, ab denen die Auswertung zählt
POSITION_EUR = 530.0
DEPOT_KAPITAL = 1600.0
DEPOT_PLAETZE = 3
DEPOT_LAEUFE = 50
HIST_TAGE = 700               # Kurse für 52-Wochen-Hoch und MA200 (laufende Trades ab START kommen dazu)

REGEL = ("Kauf, wenn der Schlusskurs ein neues 52-Wochen-Schlusshoch macht und über der 200-Tage-Linie liegt "
         "(50-Tage-Linie über der 200-Tage-Linie), zur Eröffnung am nächsten Tag. Verkauf, wenn der Schlusskurs "
         "unter höchsten Schluss seit Kauf minus 10 × ATR22 fällt (rund 20 % unter dem Hoch). Alle Märkte, kein "
         "Ranking, kein Zeitstop")

SCHEMA = """
CREATE TABLE IF NOT EXISTS tf_trades (
    ticker TEXT NOT NULL, signal_date TEXT NOT NULL, entry_date TEXT, entry_px REAL, market TEXT, status TEXT,
    exit_date TEXT, days INTEGER, gross_pct REAL, net_pct REAL, cost_pct REAL, spread_pct REAL, bench_pct REAL,
    logged TEXT, updated TEXT,
    PRIMARY KEY (ticker, signal_date)
);
CREATE TABLE IF NOT EXISTS tf_hits (date TEXT NOT NULL, ticker TEXT NOT NULL, market TEXT, PRIMARY KEY (date, ticker));
CREATE TABLE IF NOT EXISTS tf_state (key TEXT PRIMARY KEY, value TEXT);
"""


def _schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def _state_get(conn: sqlite3.Connection, key: str):
    _schema(conn)
    r = conn.execute("SELECT value FROM tf_state WHERE key=?", (key,)).fetchone()
    return json.loads(r[0]) if r else None


def _state_set(conn: sqlite3.Connection, key: str, value) -> None:
    _schema(conn)
    sql.upsert(conn, "tf_state", (key, json.dumps(value, default=str)))
    conn.commit()


def _num(x, d: int = 2):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, d) if math.isfinite(x) else None


def _load(conn: sqlite3.Connection, start: str):
    """Kurse aller Signal-Werte ab rund 2,7 Jahren vor `start` (bzw. vor heute), Märkte, Vergleichsindizes."""
    cut = min(pd.Timestamp(start), pd.Timestamp.today()) - pd.Timedelta(days=int(HIST_TAGE * 1.45))
    dfs, mk = {}, {}
    for sec in universe.load(conn):
        df = data.load_prices(conn, sec["ticker"])
        if df.empty or not isinstance(df.index, pd.DatetimeIndex):
            continue
        df = df[df.index >= cut]
        if len(df) > 300:
            dfs[sec["ticker"]] = df
            mk[sec["ticker"]] = sec["market"]
    jetzt = {sec["ticker"] for sec in universe.load(conn)}
    # Ausgeschiedene Werte (mit protokolliertem Trade oder früher als Mitglied gesehen): Kurse weiter laden, damit
    # ihr Trade nach der Regel (Nachzieh-Stop) endet und nicht mit altem Ergebnis offen bleibt.
    alt = _state_get(conn, "mitglieder")
    ehemalige = ehemalige_aus_protokoll(conn, "tf_trades", jetzt)
    frueher = {tk for tk in (alt or {}).get("ticker", {}) if tk not in jetzt}
    for tk in sorted(set(ehemalige) | frueher):
        if tk in dfs:
            continue
        df = data.load_prices(conn, tk)
        if df.empty or not isinstance(df.index, pd.DatetimeIndex):
            continue
        df = df[df.index >= cut]
        if len(df) > 300:
            row = conn.execute("SELECT market FROM securities WHERE ticker=?", (tk,)).fetchone()
            dfs[tk], mk[tk] = df, (row[0] if row and row[0] else markets.market_of_suffix(tk))
    bench = {m: data.load_prices(conn, markets.benchmark(m)) for m in set(mk.values()) if m in markets.MARKETS}
    tage = [df.index[-1] for tk, df in dfs.items() if tk in jetzt]
    tag = str(max(tage).date()) if tage else str(date.today())
    stand = mitglieder_stand(alt, jetzt, tag, ehemalige)
    return dfs, mk, bench, stand


def update(conn: sqlite3.Connection, start: str = START, log=print, now: datetime | None = None) -> dict:
    """Spielt die Regel ab `start` nach, schreibt das Protokoll fort und speichert die Treffer des Tages."""
    _schema(conn)
    stamp = (now or datetime.now()).isoformat(timespec="seconds")
    dfs, mk, bench, stand = _load(conn, start)
    fm = fees.model("tr", "bestpreis")
    # Neue Indexmitglieder erst ab dem Tag der Aufnahme: keine rückwirkenden Trades mit bekanntem Ergebnis.
    # Ausgeschiedene: keine neuen Käufe, laufende Trades folgen weiter dem Nachzieh-Stop.
    res = [r for r in runde9.trend_trades(dfs, mk, bench, fm, POSITION_EUR, K)
           if pd.Timestamp(r.entry_date) >= pd.Timestamp(start) and ist_mitglied(stand, r.ticker, r.entry_date)]
    res += _ohne_signal(conn, res, dfs, mk, bench, fm)
    letzter = pd.Timestamp(stand["tag"])
    # Enden die Kurse eines Ausgeschiedenen (z. B. Übernahme), endet sein Trade mit dem letzten Kurs
    veraltet = {tk for tk, df in dfs.items() if not aktuell_mitglied(stand, tk)
                and df.index[-1] < letzter - pd.Timedelta(days=KURSE_VERALTET_TAGE)}
    n_new = 0
    open_now, neue_basis = set(), set()
    for r in res:
        sig = str(pd.Timestamp(r.entry_date).date())
        status = "offen" if r.reason == "offen" and r.ticker not in veraltet else "beendet"
        if status == "offen":
            open_now.add(r.ticker)
        cur = sql.insert_ignore(conn, "tf_trades", (r.ticker, sig, str(pd.Timestamp(r.entry_day).date()),
                                              float(r.entry_px), r.market, stamp),
                               ("ticker", "signal_date", "entry_date", "entry_px", "market", "logged"))
        n_new += cur.rowcount
        # Ergebnis vom eingefrorenen Kaufkurs aus fortschreiben (falls Yahoo die Eröffnung nachträglich ändert). Nach
        # einem Split stehen heutige Kurse auf neuer Basis: Dann zählt das Verhältnis innerhalb der neuen Reihe.
        row = conn.execute("SELECT entry_px FROM tf_trades WHERE ticker=? AND signal_date=?", (r.ticker, sig)).fetchone()
        px0 = float(row[0]) if row and row[0] else float(r.entry_px)
        if depotsim.neue_kursbasis(px0, r.entry_px):
            neue_basis.add(r.ticker)
            gross = r.gross_pct
        else:
            exit_px = r.entry_px * (1 + r.gross_pct / 100)
            gross = (exit_px / px0 - 1) * 100 if px0 > 0 else r.gross_pct
        conn.execute("UPDATE tf_trades SET status=?, exit_date=?, days=?, gross_pct=?, net_pct=?, cost_pct=?, "
                     "spread_pct=?, bench_pct=?, updated=? WHERE ticker=? AND signal_date=?",
                     (status, str(pd.Timestamp(r.exit_day).date()) if status == "beendet" else None, int(r.days),
                      gross, gross - r.cost_pct, r.cost_pct, r.spread_pct, r.bench_pct, stamp, r.ticker, sig))
    # Treffer des letzten Kurstags: neues Hoch heute, Aktie nicht schon in einem laufenden Trade der Regel
    s = config.settings()
    min_px, min_turn = float(s.get("min_price", 2.0)), float(s.get("min_avg_turnover_eur", 0))
    from .indicators import features
    last_day, hits = None, []
    for tk, df in dfs.items():
        if not aktuell_mitglied(stand, tk):
            continue
        f = features(df)
        if not len(f) or tk in open_now:
            continue
        last = f.iloc[-1]
        turn = (last["turnover20"] or 0) * markets.approx_eur(markets.currency_of(tk))
        if runde9.entry_flags(f)[-1] and last["close"] >= min_px and turn >= min_turn:
            hits.append((tk, mk[tk], f.index[-1]))
        last_day = max(last_day, f.index[-1]) if last_day is not None else f.index[-1]
    day = str(last_day.date()) if last_day is not None else str(date.today())
    hits = [(tk, m) for tk, m, d in hits if str(d.date()) == day]
    conn.execute("DELETE FROM tf_hits WHERE date=?", (day,))
    conn.executemany("INSERT INTO tf_hits VALUES (?,?,?)", [(day, tk, m) for tk, m in hits])
    conn.commit()
    info = {"lauf": stamp, "start": start, "kurse_bis": day, "neue_trades": n_new, "treffer": len(hits),
            "aktien": len(dfs), "kursbasis_geaendert": sorted(neue_basis)}
    _state_set(conn, "mitglieder", stand)
    _state_set(conn, "letzter_lauf", info)
    log(f"Trendfolge: {n_new} neue Trades, {len(hits)} Treffer am {day}")
    return info


def _ohne_signal(conn: sqlite3.Connection, res: list[TradeResult], dfs: dict, mk: dict, bench: dict,
                 fm: fees.FeeModel) -> list[TradeResult]:
    """Offene Trades im Protokoll, deren Signal beim Nachspielen nicht mehr entsteht (z. B. nach einem Split unter dem
    Mindestkurs, Kurskorrektur). Gekauft ist gekauft: ab dem notierten Signaltag nach derselben Regel fortschreiben."""
    from .indicators import features
    da = {(r.ticker, str(pd.Timestamp(r.entry_date).date())) for r in res}
    out = []
    for tk, sig in conn.execute("SELECT ticker, signal_date FROM tf_trades WHERE status='offen'").fetchall():
        if (tk, sig) in da or tk not in dfs:
            continue
        f = features(dfs[tk])
        if pd.Timestamp(sig) not in f.index[:-1]:
            continue
        r = runde9.trade_ab(tk, dfs[tk], f, f.index.get_loc(pd.Timestamp(sig)), mk[tk], bench.get(mk[tk]), fm,
                            POSITION_EUR, K)
        if r is not None:
            out.append(r)
    return out


# ------------------------------------------------------------------ Auswertung

def _rows(conn: sqlite3.Connection) -> list[dict]:
    _schema(conn)
    cur = conn.execute("SELECT * FROM tf_trades ORDER BY signal_date, ticker")
    names = [c[0] for c in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _to_result(r: dict, heute: pd.Timestamp) -> TradeResult:
    """`heute`: letzter Kurstag. Offene Trades zählen im Depot mit ihrem Stand von heute, sonst fehlten zur Auswertung
    vor allem die Gewinner (Trades laufen im Schnitt rund 230 Handelstage, Verlierer enden früher)."""
    return TradeResult(r["ticker"], runde9.SETUP, "long", "mittel", pd.Timestamp(r["signal_date"]), int(r["days"] or 0),
                       float(r["gross_pct"] or 0), float(r["net_pct"] or 0), r["status"], float(r["cost_pct"] or 0),
                       float(r["bench_pct"] or 0), 0.0, r["market"] or "us", float(r["spread_pct"] or 0),
                       pd.Timestamp(r["entry_date"]), pd.Timestamp(r["exit_date"]) if r["exit_date"] else heute,
                       float(r["entry_px"]), "mittel")


def _t(x: list[float]) -> float | None:
    if len(x) < 3:
        return None
    sd = float(np.std(x, ddof=1))
    return float(np.mean(x) / (sd / math.sqrt(len(x)))) if sd > 0 else None


def _eur_return(r: dict, g: float, fxb: dict, d0, d1) -> float:
    cur = markets.currency_of(r["ticker"])
    s = fxb.get(cur)
    if cur in ("EUR", "") or s is None or s.empty:
        return g
    f0, f1 = s.asof(d0), s.asof(d1)
    return (1 + g) * f0 / f1 - 1 if np.isfinite(f0) and np.isfinite(f1) and f1 > 0 else g


def _per_trade(rows: list[dict], etf: pd.Series, fxb: dict, today: pd.Timestamp) -> tuple[dict, list[dict], dict]:
    from . import vergleich
    out = []
    for r in rows:
        d0 = pd.Timestamp(r["entry_date"])
        d1 = pd.Timestamp(r["exit_date"]) if r["exit_date"] else today
        g = _eur_return(r, float(r["net_pct"] or 0) / 100, fxb, d0, d1)
        e = vergleich.ret_between(etf, d0 - pd.Timedelta(days=1), d1)
        out.append({"ticker": r["ticker"], "markt": r["market"], "signal": r["signal_date"], "kauf": r["entry_date"],
                    "verkauf": r["exit_date"], "status": r["status"], "netto_eur_pct": _num(g * 100),
                    "etf_pct": _num(e * 100) if e is not None else None,
                    "vorsprung_pct": _num((g - e) * 100) if e is not None else None})
    ex = [x["vorsprung_pct"] for x in out if x["vorsprung_pct"] is not None]
    closed = [x for x in out if x["status"] == "beendet"]
    summ = {"trades": len(out), "beendet": len(closed), "offen": len(out) - len(closed),
            "avg_netto_pct": _num(np.mean([x["netto_eur_pct"] for x in out])) if out else None,
            "avg_etf_pct": _num(np.mean([x["etf_pct"] for x in out if x["etf_pct"] is not None])) if ex else None,
            "avg_vorsprung_pct": _num(np.mean(ex)) if ex else None, "t_vorsprung": _num(_t(ex), 1),
            "vor_etf_pct": _num(np.mean([x > 0 for x in ex]) * 100, 0) if ex else None}
    per_m: dict = {}
    for m in sorted({x["markt"] for x in out}):
        v = [x["vorsprung_pct"] for x in out if x["markt"] == m and x["vorsprung_pct"] is not None]
        per_m[m] = {"trades": sum(1 for x in out if x["markt"] == m), "avg_vorsprung_pct": _num(np.mean(v)) if v else None}
    return summ, out, per_m


def _depot(conn: sqlite3.Connection, results: list[TradeResult], etf: pd.Series) -> dict | None:
    if not results:
        return None
    closes = depotsim.kurse_zum_kaufkurs(results, {tk: data.load_prices(conn, tk) for tk in {r.ticker for r in results}})
    fxb = data.fx_book(conn)
    cfg = depotsim.DepotConfig(capital=DEPOT_KAPITAL, slots=DEPOT_PLAETZE)
    fm = fees.model("tr", "bestpreis")
    real = depotsim.simulate(results, closes, fxb, fm, cfg, etf)
    if not real.get("trades"):
        return None
    sp = depotsim.spread_runs(results, closes, fxb, fm, cfg, etf, DEPOT_LAEUFE)
    k = cfg.capital
    med = (sp or {}).get("cagr_median")
    years = max((pd.Timestamp(real["end"]) - pd.Timestamp(real["start"])).days / 365.25, 1e-9)   # real["years"] ist gerundet
    return {"start": real["start"], "ende": real["end"],
            "rendite_pct": _num(((1 + med / 100) ** years - 1) * 100) if med is not None else None,
            "etf_rendite_pct": _num((real["etf_final_after_tax"] / k - 1) * 100) if real.get("etf_final_after_tax") else None}


def urteil(rep: dict, today: date) -> dict:
    """Vorab festgelegtes Kriterium (docs/experimente.md, Runde 9b)."""
    tr = rep.get("je_trade") or {}
    n = tr.get("beendet", 0)
    if today < date.fromisoformat(CHECK) or n < MIN_TRADES:
        bis = []
        if today < date.fromisoformat(CHECK):
            bis.append(f"erste Auswertung am {_de(CHECK)}")
        if n < MIN_TRADES:
            bis.append(f"{n} von {MIN_TRADES} beendeten Trades")
        return {"stufe": "zu früh", "text": "Noch zu früh für ein Urteil (" + ", ".join(bis) + "). Zwischenstände über "
                "wenige Wochen sind vor allem Zufall."}
    dep = rep.get("depot") or {}
    rendite, etf_rendite = dep.get("rendite_pct"), dep.get("etf_rendite_pct")
    checks = {
        "Depot nach Steuern über dem ETF": rendite is not None and etf_rendite is not None and rendite > etf_rendite,
        "je Trade im Schnitt vor dem ETF": (tr.get("avg_vorsprung_pct") or -1) > 0,
        "Vorsprung je Trade mit t ≥ 2": (tr.get("t_vorsprung") or 0) >= 2,
    }
    ok = all(checks.values())
    return {"stufe": "hält" if ok else "hält nicht", "checks": checks,
            "text": ("Der Vorsprung hält im Vorwärtstest. Für eine Übernahme als Kaufsignal trotzdem die zweite "
                     "Auswertung abwarten." if ok else "Der Vorsprung hält im Vorwärtstest nicht: "
                     + ", ".join(k for k, v in checks.items() if not v) + " nicht erfüllt.")}


def _de(iso: str | None) -> str:
    if not iso:
        return "–"
    d = date.fromisoformat(iso[:10])
    return f"{d.day}. {d.month}. {d.year}"


def auswertung(conn: sqlite3.Connection, today: date | None = None) -> dict:
    from . import vergleich
    today = today or date.today()
    etf, segs = vergleich.etf_series(conn)
    last_px = data.last_price_date(conn)
    ref = pd.Timestamp(last_px) if last_px else pd.Timestamp(today)
    stand = _state_get(conn, "letzter_lauf") or {}
    rows = _rows(conn)
    summ, trades, per_m = _per_trade(rows, etf, data.fx_book(conn), ref)
    rep: dict = {"version": VERSION, "start": stand.get("start") or START, "pruefung": CHECK, "pruefung_2": CHECK_2, "regel": REGEL,
                 "etf": vergleich.label(segs), "stand": stand or None, "je_trade": summ, "je_markt": per_m,
                 "depot": _depot(conn, [_to_result(r, ref) for r in rows], etf), "trades": trades[-40:],
                 "treffer": treffer(conn)}
    rep["offen"] = [t for t in trades if t["status"] == "offen"]
    rep["urteil"] = urteil(rep, today)
    return rep


def treffer(conn: sqlite3.Connection) -> dict:
    _schema(conn)
    r = conn.execute("SELECT MAX(date) FROM tf_hits").fetchone()
    if not r or not r[0]:
        return {"datum": None, "liste": []}
    rows = [{"ticker": t, "markt": m} for t, m in conn.execute("SELECT ticker, market FROM tf_hits WHERE date=? "
                                                                   "ORDER BY market, ticker", (r[0],))]
    return {"datum": r[0], "liste": rows}


def tageslauf(conn: sqlite3.Connection, log=print) -> dict:
    _schema(conn)
    kurse_ehemaliger_auffrischen(conn, "tf_trades", log)
    update(conn, log=log)
    rep = auswertung(conn)
    _state_set(conn, "auswertung", rep)
    return rep


def gespeichert(conn: sqlite3.Connection) -> dict | None:
    return _state_get(conn, "auswertung")


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.trendfolge",
                                 description="Trendfolge TF10 (Runde 9) als Beobachtung: nachspielen und auswerten")
    ap.add_argument("aktion", choices=["lauf", "auswertung"], nargs="?", default="auswertung")
    ap.add_argument("--db")
    ap.add_argument("--start", default=START, help="nur zum Ausprobieren: anderer Starttag (eigene Datenbank nehmen)")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    if a.aktion == "lauf":
        update(conn, start=a.start)
    rep = auswertung(conn)
    _state_set(conn, "auswertung", rep)
    print(json.dumps({k: v for k, v in rep.items() if k != "trades"}, indent=1, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
