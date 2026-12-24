"""Analysten-Score-Depot für US-Mittelwerte (B3 aus Runde 17) als reine Beobachtung im Live-Betrieb.

In Runde 17 lag das eigene Score-Depot im S&P 400 je Trade rund 3 Prozentpunkte vor der Basisregel (zeitpunktgenau
t 2,7), schlug den Welt-ETF im Depot nach Steuern aber nicht verlässlich. Nachjustieren auf denselben Daten wäre
Überanpassung, deshalb wird die Regel unverändert ab `START` vorwärts beobachtet (Vorab-Karte: docs/experimente.md,
„Runde 17b“). Sie ist **kein** Kaufsignal und ändert Scan und Signale der App nicht.

1. Jeden Tag wird der Analysten-Score aus Runde 15 (sieben Themen, sektorneutral, gleich gewichtet) für die heutigen
   S&P-400-Werte berechnet, mit den SEC-Zahlen so, wie sie am jeweiligen Tag bekannt waren.
2. Die Regel (runde15.score_depot) wird ab `START` nachgespielt: am Monatsende kaufen, was im obersten Zehntel des
   Scores steht, verkaufen am Monatsende, wenn es unter das oberste Fünftel fällt (Kauf und Verkauf zur Eröffnung am
   nächsten Handelstag). Wer aus dem S&P 400 fällt, wird am nächsten Monatsende verkauft.
3. Jeder Trade steht in `ad_trades`; Signaltag, Kauftag und Kaufkurs bleiben nach dem ersten Eintrag eingefroren.
4. `auswertung` vergleicht mit dem Welt-ETF (je Trade in Euro und als Depot nach Kosten und Steuern) und mit dem
   S&P 400 (Alpha je Trade) und zeigt den größten Rückgang.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime

import numpy as np
import pandas as pd

from . import edgar, fees, research, runde15
from .backtest import TradeResult
from .gewinnwachstum import _de, _num, _per_trade, _t, sec_user_agent
from . import sql

VERSION = "S400-17b"
MARKT = "us_mid"
START = "2026-12-09"          # erster Tag der Beobachtung (erste Käufe nach dem Monatsende Dezember 2026)
CHECK = "2027-12-07"          # erste Auswertung (vorab festgelegt)
CHECK_2 = "2028-12-05"        # zweite Auswertung
MIN_TRADES = 30               # Trades (offen zum heutigen Kurs bewertet), ab denen die Auswertung zählt
MAX_DD_ABSTAND = 10.0         # größter Rückgang höchstens so viele Prozentpunkte schlechter als der ETF
POSITION_EUR = 530.0
DEPOT_KAPITAL = 1600.0
DEPOT_PLAETZE = 3
HIST_JAHRE = 6                # Residual-Momentum braucht 36 Monate, SEC-Vergleiche ein Jahr
SEC_MAX_ALTER_TAGE = 6

REGEL = ("Analysten-Score aus Runde 15 (Bewertung, Qualität, Investitionen, Kapitalrückfluss, Gewinnüberraschung, "
         "Momentum, ruhiger Kurs; je Sektor verglichen, gleich gewichtet) für die S&P-400-Werte. Am Monatsende kaufen, "
         "was im obersten Zehntel steht; verkaufen am Monatsende, wenn es unter das oberste Fünftel fällt")

SCHEMA = """
CREATE TABLE IF NOT EXISTS ad_trades (
    ticker TEXT NOT NULL, signal_date TEXT NOT NULL, entry_date TEXT, entry_px REAL, market TEXT, score REAL,
    status TEXT, exit_date TEXT, days INTEGER, gross_pct REAL, net_pct REAL, reason TEXT, cost_pct REAL,
    spread_pct REAL, bench_pct REAL, logged TEXT, updated TEXT, verworfen TEXT,
    PRIMARY KEY (ticker, signal_date)
);
CREATE TABLE IF NOT EXISTS ad_state (key TEXT PRIMARY KEY, value TEXT);
"""


def _schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def _state_get(conn: sqlite3.Connection, key: str):
    _schema(conn)
    r = conn.execute("SELECT value FROM ad_state WHERE key=?", (key,)).fetchone()
    return json.loads(r[0]) if r else None


def _state_set(conn: sqlite3.Connection, key: str, value) -> None:
    _schema(conn)
    sql.upsert(conn, "ad_state", (key, json.dumps(value, ensure_ascii=False)))
    conn.commit()


# ------------------------------------------------------------------ SEC-Zahlen der Mittelwerte

def refresh_sec(conn: sqlite3.Connection, log=print, force: bool = False, today: date | None = None) -> str:
    """Lädt die SEC-Zahlen der S&P-400-Werte höchstens wöchentlich neu (eigener Stand, unabhängig vom
    Gewinnwachstum, das nur die großen US-Werte lädt)."""
    today = today or date.today()
    last = _state_get(conn, "sec_stand")
    if not force and last and (today - date.fromisoformat(last[:10])).days < SEC_MAX_ALTER_TAGE:
        return f"SEC-Zahlen vom {_de(last)}, aktuell genug"
    ua = sec_user_agent()
    if not ua:
        return ("SEC-Zahlen nicht aktualisiert: keine Kontaktadresse (Datei sec_user_agent im Datenverzeichnis "
                "oder SEC_USER_AGENT)")
    names = {r[0]: r[1] for r in conn.execute("SELECT ticker, name FROM securities WHERE market=?", (MARKT,))}
    st = edgar.fetch(conn, ua, only=sorted(names), log=log, hints={t: {"name": n or ""} for t, n in names.items()})
    _state_set(conn, "sec_stand", today.isoformat())
    return f"SEC-Zahlen der Mittelwerte neu geladen: {st['tickers']} Ticker, {st['facts']} Zahlen"


# ------------------------------------------------------------------ Tageslauf

def _bis_heute_fortschreiben(df: pd.DataFrame, kalender: pd.DatetimeIndex) -> pd.DataFrame:
    """Kurse eines ausgeschiedenen Werts, die vor dem letzten Kurstag enden (z. B. Übernahme), mit dem letzten Kurs
    fortschreiben (ohne Umsatz). So kann der Trade wie vorab festgelegt am nächsten Monatsende verkauft werden."""
    neu = kalender[kalender > df.index[-1]]
    if not len(neu):
        return df
    c = float(df["Close"].iloc[-1])
    ext = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 0.0}, index=neu)
    return pd.concat([df, ext[df.columns.intersection(ext.columns)]])


def _prepare(conn: sqlite3.Connection, start: str, log=print):
    from . import universe
    from .gewinnwachstum import _ehemalige_laden, ehemalige_aus_protokoll, mitglieder_reihen, mitglieder_stand
    _schema(conn)
    dfs, mk, sc, bench, shares = research.load(conn, [MARKT], scan_only=False)
    jetzt = {x["ticker"] for x in universe.load_markets(conn, [MARKT])} | set(dfs)
    # Ausgeschiedene Werte (mit protokolliertem Trade oder früher als Mitglied gesehen): Kurse weiter laden. Ihre
    # Mitgliedschaft endet mit dem Austritt, am nächsten Monatsende haben sie keinen Rang mehr und werden verkauft.
    alt = _state_get(conn, "mitglieder")
    ehemalige = ehemalige_aus_protokoll(conn, "ad_trades", jetzt)
    frueher = {tk for tk in (alt or {}).get("ticker", {}) if tk not in jetzt}
    vorher = set(dfs)
    _ehemalige_laden(conn, set(ehemalige) | frueher, MARKT, dfs, mk, sc)
    b = bench.get(MARKT)
    kalender = (b.index if b is not None and not b.empty
                else pd.DatetimeIndex(sorted(set().union(*[d.index for d in dfs.values()]))) if dfs
                else pd.DatetimeIndex([]))
    for tk in set(dfs) - vorher:
        dfs[tk] = _bis_heute_fortschreiben(dfs[tk], kalender)
    cut = pd.Timestamp(start) - pd.DateOffset(years=HIST_JAHRE)
    dfs = {tk: df[df.index >= cut] for tk, df in dfs.items()}
    dfs = {tk: df for tk, df in dfs.items() if len(df) > 300}
    bench = {m: b[b.index >= cut] for m, b in bench.items()}
    prep = research.prepare(dfs, mk, sc, bench, shares)
    facts = edgar.load_facts(conn)
    cols = list(prep.panel.comp_rank.columns)
    facts = facts[facts["ticker"].isin(cols)] if not facts.empty else facts
    if facts.empty:
        raise RuntimeError("Keine SEC-Zahlen für die Mittelwerte. Zuerst: python -m find_stocks.analystendepot sec")
    T, _ = runde15.build_themes(prep, facts, sc, mk, shares, log=lambda *_: None)
    idx = prep.panel.comp_rank.index
    # Neue Mitglieder erst ab dem Tag der Aufnahme (keine rückwirkenden Trades mit bekanntem Ergebnis)
    stand = mitglieder_stand(alt, jetzt, str(idx[-1].date()), ehemalige)
    members = mitglieder_reihen(stand, idx, cols)
    log(f"Analysten-Depot: {len(cols)} Mittelwerte, {facts['ticker'].nunique()} mit SEC-Zahlen")
    return prep, T, members, bench.get(MARKT), facts["ticker"].nunique(), stand


def protokoll(conn: sqlite3.Connection, res: list[TradeResult], stamp: str) -> tuple[int, int]:
    """Schreibt die nachgespielten Trades fort. Einstieg bleibt nach dem ersten Eintrag, beendete Trades bleiben, wie
    sie sind. Offene Trades, die die Regel mit den heutigen Daten nicht mehr ergibt, werden als verworfen markiert."""
    _schema(conn)
    seen, n_new, n_open = set(), 0, 0
    for r in res:
        sig = str(pd.Timestamp(r.entry_date).date())
        seen.add((r.ticker, sig))
        status = "offen" if r.reason == "Ende" else "beendet"
        n_open += status == "offen"
        row = conn.execute("SELECT status FROM ad_trades WHERE ticker=? AND signal_date=?", (r.ticker, sig)).fetchone()
        vals = (status, str(pd.Timestamp(r.exit_day).date()) if r.exit_day is not None else None, int(r.days),
                float(r.gross_pct), float(r.net_pct), r.reason, float(r.cost_pct), float(r.spread_pct),
                float(r.bench_pct), stamp)
        if row is None:
            conn.execute("INSERT INTO ad_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (r.ticker, sig, str(pd.Timestamp(r.entry_day).date()), float(r.entry_px), r.market,
                          float(r.score), *vals[:9], stamp, stamp, None))
            n_new += 1
        elif row[0] != "beendet":
            conn.execute("UPDATE ad_trades SET status=?, exit_date=?, days=?, gross_pct=?, net_pct=?, reason=?, "
                         "cost_pct=?, spread_pct=?, bench_pct=?, updated=?, verworfen=NULL "
                         "WHERE ticker=? AND signal_date=?", (*vals, r.ticker, sig))
    for tk, sig in conn.execute("SELECT ticker, signal_date FROM ad_trades WHERE verworfen IS NULL "
                                "AND status != 'beendet'").fetchall():
        if (tk, sig) not in seen:
            conn.execute("UPDATE ad_trades SET verworfen=? WHERE ticker=? AND signal_date=?", (stamp[:10], tk, sig))
    conn.commit()
    return n_new, n_open


def rangliste(T: dict[str, pd.DataFrame], members: dict[str, pd.Series], n: int = 15) -> dict:
    """Score am letzten abgeschlossenen Monatsende (danach richtet sich der nächste Kauf) und heute."""
    S = T["S"]
    me = runde15.month_ends(S.index)
    me = me[me < S.index[-1]]
    out = {}
    for lab, d in (("monatsende", me[-1] if len(me) else None), ("heute", S.index[-1])):
        if d is None:
            continue
        row = S.loc[d]
        row = row[[tk for tk in row.index if bool(members.get(tk, pd.Series([False])).iloc[-1])]].dropna()
        rk = row.rank(pct=True)
        top = rk[rk >= 0.90].sort_values(ascending=False)
        out[lab] = {"datum": str(pd.Timestamp(d).date()), "aktien": int(len(row)),
                    "oberstes_zehntel": [{"ticker": tk, "rang": _num(v * 100, 0),
                                          **{k: _num(T[k].at[d, tk], 2) for k in runde15.THEMES if tk in T[k].columns}}
                                         for tk, v in top.head(n).items()],
                    "anzahl_oberstes_zehntel": int(len(top))}
    return out


def update(conn: sqlite3.Connection, start: str = START, log=print, now: datetime | None = None) -> dict:
    _schema(conn)
    now = now or datetime.now()
    stamp = now.isoformat(timespec="seconds")
    prep, T, members, bench, n_sec, stand = _prepare(conn, start, log)
    fm = fees.model("tr", "bestpreis")
    res = runde15.score_depot(prep, T["S"], fm, POSITION_EUR, bench, start, members, market=MARKT)
    n_new, n_open = protokoll(conn, res, stamp)
    day = str(prep.panel.comp_rank.index[-1].date())
    info = {"lauf": stamp, "start": start, "kurse_bis": day, "neue_trades": n_new, "offen": n_open,
            "aktien": len(prep.feats), "mit_sec": int(n_sec), "rangliste": rangliste(T, members)}
    _state_set(conn, "mitglieder", stand)
    _state_set(conn, "letzter_lauf", info)
    log(f"Analysten-Depot: {n_new} neue Trades, {n_open} offen, Kurse bis {day}")
    return info


def tageslauf(conn: sqlite3.Connection, log=print) -> dict:
    try:
        note = refresh_sec(conn, log)
    except Exception as exc:  # noqa: BLE001  (SEC nicht erreichbar: mit den vorhandenen Zahlen weiterrechnen)
        note = f"SEC-Zahlen nicht aktualisiert: {exc}"
    log(note)
    _state_set(conn, "sec_hinweis", note)
    from .gewinnwachstum import kurse_ehemaliger_auffrischen
    kurse_ehemaliger_auffrischen(conn, "ad_trades", log)
    update(conn, log=log)
    rep = auswertung(conn)
    _state_set(conn, "auswertung", rep)
    return rep


# ------------------------------------------------------------------ Auswertung

def _rows(conn: sqlite3.Connection) -> list[dict]:
    _schema(conn)
    cur = conn.execute("SELECT * FROM ad_trades WHERE verworfen IS NULL ORDER BY signal_date, ticker")
    names = [c[0] for c in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _to_result(r: dict) -> TradeResult:
    return TradeResult(r["ticker"], "analyst", "long", "mittel", pd.Timestamp(r["signal_date"]), int(r["days"]),
                       float(r["gross_pct"]), float(r["net_pct"]), r["reason"], float(r["cost_pct"] or 0),
                       float(r["bench_pct"] or 0), float(r["score"] or 0), r["market"] or MARKT,
                       float(r["spread_pct"] or 0), pd.Timestamp(r["entry_date"]),
                       pd.Timestamp(r["exit_date"]) if r["exit_date"] else None, float(r["entry_px"]), "mittel")


def _depot(conn: sqlite3.Connection, results: list[TradeResult], etf: pd.Series, fx: pd.Series) -> dict | None:
    from . import data, depotsim
    if not results:
        return None
    closes = depotsim.kurse_zum_kaufkurs(results, {tk: data.load_prices(conn, tk) for tk in {r.ticker for r in results}})
    cfg = depotsim.DepotConfig(capital=DEPOT_KAPITAL, slots=DEPOT_PLAETZE)
    sim = depotsim.simulate(results, closes, fx, fees.model("tr", "bestpreis"), cfg, etf)
    if not sim.get("trades"):
        return None
    k = cfg.capital
    return {"start": sim["start"], "ende": sim["end"], "trades": sim["trades"],
            "rendite_pct": _num((sim["final_after_tax"] / k - 1) * 100, 2),
            "etf_rendite_pct": _num((sim["etf_final_after_tax"] / k - 1) * 100, 2)
            if sim.get("etf_final_after_tax") else None,
            "rueckgang_pct": _num(sim.get("max_drawdown_pct"), 1),
            "etf_rueckgang_pct": _num(sim.get("etf_max_drawdown_pct"), 1),
            "steuer": _num(sim.get("tax_total"), 2), "gebuehren": _num(sim.get("fees_total"), 2)}


def urteil(rep: dict, today: date) -> dict:
    """Vorab festgelegtes Kriterium (docs/experimente.md, Runde 17b)."""
    t, d = rep.get("je_trade") or {}, rep.get("depot") or {}
    n = t.get("trades", 0)
    if today < date.fromisoformat(CHECK) or n < MIN_TRADES:
        bis = []
        if today < date.fromisoformat(CHECK):
            bis.append(f"erste Auswertung am {_de(CHECK)}")
        if n < MIN_TRADES:
            bis.append(f"{n} von {MIN_TRADES} Trades")
        return {"stufe": "zu früh", "text": "Noch zu früh für ein Urteil (" + ", ".join(bis) + "). Zwischenstände über "
                "wenige Monate sind vor allem Zufall."}
    dd, edd = d.get("rueckgang_pct"), d.get("etf_rueckgang_pct")
    checks = {
        "Depot nach Steuern über dem Welt-ETF": d.get("rendite_pct") is not None and d.get("etf_rendite_pct")
        is not None and d["rendite_pct"] > d["etf_rendite_pct"],
        "je Trade im Schnitt vor dem Welt-ETF": (t.get("avg_vorsprung_pct") or -1) > 0,
        "je Trade im Schnitt vor dem S&P 400": (rep.get("alpha_markt") or {}).get("avg_pct") is not None
        and rep["alpha_markt"]["avg_pct"] > 0,
        f"Rückgang höchstens {MAX_DD_ABSTAND:.0f} Prozentpunkte schlechter als der ETF": dd is not None
        and edd is not None and dd >= edd - MAX_DD_ABSTAND,
    }
    ok = all(checks.values())
    return {"stufe": "hält" if ok else "hält nicht", "checks": checks,
            "text": ("Der Vorsprung hält im Vorwärtstest: alle vier Punkte erfüllt. Vor einer Übernahme in die App "
                     "trotzdem die zweite Auswertung abwarten; die Entscheidung trifft Noah." if ok else
                     "Der Vorsprung hält im Vorwärtstest nicht: " +
                     ", ".join(k for k, v in checks.items() if not v) + " nicht erfüllt.")}


def auswertung(conn: sqlite3.Connection, today: date | None = None) -> dict:
    from . import data, vergleich
    today = today or date.today()
    etf, segs = vergleich.etf_series(conn)
    fx = data.fx_series(conn)
    last_px = data.last_price_date(conn)
    ref = pd.Timestamp(last_px) if last_px else pd.Timestamp(today)
    stand = _state_get(conn, "letzter_lauf") or {}
    rows = _rows(conn)
    res = [_to_result(r) for r in rows]
    summ, trades = _per_trade(rows, etf, fx, ref)
    alpha = [float(r["net_pct"]) - float(r["bench_pct"] or 0) for r in rows]
    rep = {"version": VERSION, "start": stand.get("start") or START, "pruefung": CHECK, "pruefung_2": CHECK_2,
           "regel": REGEL, "etf": vergleich.label(segs), "stand": stand or None,
           "sec_hinweis": _state_get(conn, "sec_hinweis"), "je_trade": summ,
           "alpha_markt": {"avg_pct": _num(np.mean(alpha), 2) if alpha else None, "t": _num(_t(alpha), 1),
                           "index": "S&P 400"},
           "depot": _depot(conn, res, etf, fx), "trades": trades[-40:],
           "offen": [{"ticker": t["ticker"], "kauf": t["kauf"], "netto_eur_pct": t["netto_eur_pct"],
                      "etf_pct": t["etf_pct"]} for t in trades if t["status"] == "offen"],
           "rangliste": stand.get("rangliste")}
    rep["urteil"] = urteil(rep, today)
    return rep


def gespeichert(conn: sqlite3.Connection) -> dict | None:
    return _state_get(conn, "auswertung")


# ------------------------------------------------------------------ Text

def _pct(v) -> str:
    return "–" if v is None else f"{v:+.1f} %".replace(".", ",")


def markdown(rep: dict | None) -> str:
    if not rep:
        return ""
    t, d, a = rep.get("je_trade") or {}, rep.get("depot") or {}, rep.get("alpha_markt") or {}
    lines = [f"## Beobachtung Analysten-Score Mittelwerte (seit {_de(rep['start'])}, kein Kaufsignal)", "",
             f"**{rep['urteil']['stufe']}:** {rep['urteil']['text']}", ""]
    if t.get("trades"):
        lines += ["| | Wert |", "|---|---|",
                  f"| Trades (beendet / offen) | {t['trades']} ({t.get('beendet', 0)} / {t.get('offen', 0)}) |",
                  f"| Ø je Trade in Euro | {_pct(t.get('avg_netto_pct'))} |",
                  f"| Ø Vorsprung vor dem Welt-ETF | {_pct(t.get('avg_vorsprung_pct'))} |",
                  f"| Ø Vorsprung vor dem S&P 400 | {_pct(a.get('avg_pct'))} |",
                  f"| Depot 1.600 € nach Steuern (ETF) | {_pct(d.get('rendite_pct'))} ({_pct(d.get('etf_rendite_pct'))}) |",
                  f"| Größter Rückgang (ETF) | {_pct(d.get('rueckgang_pct'))} ({_pct(d.get('etf_rueckgang_pct'))}) |", ""]
    else:
        lines += ["Noch keine Trades. Die ersten Käufe kommen nach dem nächsten Monatsende.", ""]
    if rep.get("sec_hinweis"):
        lines.append(f"{rep['sec_hinweis']}.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.analystendepot",
                                 description="Analysten-Score-Depot S&P 400 (Runde 17b) als Beobachtung")
    ap.add_argument("aktion", choices=["lauf", "auswertung", "sec"], nargs="?", default="auswertung")
    ap.add_argument("--db")
    ap.add_argument("--start", default=START, help="nur zum Ausprobieren: anderer Starttag (eigene Datenbank nehmen)")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    if a.aktion == "sec":
        print(refresh_sec(conn, force=True))
        return
    if a.aktion == "lauf":
        if a.start != START:
            update(conn, start=a.start)
            rep = auswertung(conn)
            _state_set(conn, "auswertung", rep)
        else:
            rep = tageslauf(conn)
    else:
        rep = gespeichert(conn) or auswertung(conn)
    print(markdown(rep))


if __name__ == "__main__":
    main()
