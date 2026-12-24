"""Gewinnwachstum als reine Beobachtung im Live-Betrieb (Vorwärtstest von F3 aus Runde 6).

In Runde 6 lag die Variante F3_gewinnwachstum (Gewinnveränderung über 12 Monate je Bilanzsumme, Gewicht 0,15 im
Composite) als einzige in beiden Zeithälften vor dem Welt-ETF und der Basis, je Trade aber nur mit t ≈ 1 statt der
verlangten t > 2. Deshalb wird sie **nicht** Kaufsignal, sondern läuft ab `START` jeden Tag mit:

1. Die Backtest-Regel (`research.run_variant`, momentum_trend long, Mittel-Horizont) wird für **Basis** und **F3**
   ab `START` auf den aktuellen Kursen nachgespielt, mit den SEC-Zahlen so, wie sie am jeweiligen Tag bekannt waren.
   Jeder Trade wird in `gw_trades` protokolliert: Signaltag, Kauftag und Kaufkurs bleiben nach dem ersten Eintrag
   eingefroren, Ausstieg und Ergebnis werden täglich fortgeschrieben, bis der Trade beendet ist.
2. Die Treffer des Tages (Aktien, die morgen gekauft würden) landen in `gw_hits`, getrennt nach „nur F3“,
   „nur Basis“ und „beide“.
3. `auswertung` vergleicht beide mit dem Welt-ETF: je Trade (in Euro, gleicher Zeitraum im ETF), gepaart F3 gegen
   Basis je Einstiegsmonat und als kleines Depot nach Kosten und Steuern (depotsim, 1.600 €, 3 Plätze).
   Die Prüfung ist vorab festgelegt (docs/experimente.md, „Runde 6b“): erste Auswertung am `CHECK`, vorher steht
   immer „zu früh“.

Nichts davon ändert Scan, Signale oder Composite der App.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
from datetime import date, datetime

import numpy as np
import pandas as pd

from . import config, edgar, factors, fees, research
from .backtest import TradeResult
from .research import Variant
from . import sql

VERSION = "F3-6b"
START = "2026-12-07"          # erster Signaltag der Beobachtung
CHECK = "2027-06-07"          # erste Auswertung (vorab festgelegt)
CHECK_2 = "2027-12-06"        # zweite Auswertung nach 12 Monaten
GEWICHT = 0.15                # wie F3 in Runde 6
MIN_TRADES = 30               # beendete F3-Trades, ab denen die Auswertung zählt
POSITION_EUR = 530.0          # wie Runde 6
DEPOT_KAPITAL = 1600.0
DEPOT_PLAETZE = 3
HIST_JAHRE = 6                # Kurshistorie vor START (Residual-Momentum braucht 36 Monate, 12-1 ein Jahr)
SEC_MAX_ALTER_TAGE = 6        # SEC-Zahlen höchstens wöchentlich neu laden

REGEL = ("Momentum-Screener (momentum_trend, Mittel-Horizont) mit Gewinnwachstum im Composite: Veränderung des "
         "12-Monats-Gewinns je Bilanzsumme, sektorneutral, Gewicht 0,15, nur US-Aktien, SEC-Zahlen ab dem Tag nach "
         "ihrer Veröffentlichung")

SCHEMA = """
CREATE TABLE IF NOT EXISTS gw_trades (
    variante TEXT NOT NULL, ticker TEXT NOT NULL, signal_date TEXT NOT NULL,
    entry_date TEXT, entry_px REAL, market TEXT, score REAL, status TEXT,
    exit_date TEXT, days INTEGER, gross_pct REAL, net_pct REAL, reason TEXT, cost_pct REAL, spread_pct REAL,
    bench_pct REAL, logged TEXT, updated TEXT, verworfen TEXT,
    PRIMARY KEY (variante, ticker, signal_date)
);
CREATE TABLE IF NOT EXISTS gw_hits (
    date TEXT NOT NULL, ticker TEXT NOT NULL, f3 INTEGER, basis INTEGER, rang_f3 REAL, rang_basis REAL,
    wachstum REAL, wachstum_z REAL, gemeldet TEXT,
    PRIMARY KEY (date, ticker)
);
CREATE TABLE IF NOT EXISTS gw_state (key TEXT PRIMARY KEY, value TEXT);
"""

VARIANTEN = {
    "basis": Variant("basis", "-", "aktuelle Regel ohne Bilanzdaten"),
    "F3": Variant("F3_gewinnwachstum", "F", "Gewinnveränderung 12 Monate je Bilanzsumme, Gewicht 0,15",
                  extra_weights={"growth": GEWICHT}),
}


def _schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def _state_get(conn: sqlite3.Connection, key: str):
    _schema(conn)
    r = conn.execute("SELECT value FROM gw_state WHERE key=?", (key,)).fetchone()
    return json.loads(r[0]) if r else None


def _state_set(conn: sqlite3.Connection, key: str, value) -> None:
    sql.upsert(conn, "gw_state", (key, json.dumps(value, ensure_ascii=False)))
    conn.commit()


# ------------------------------------------------------------------ Indexmitgliedschaft im Vorwärtstest

FRUEH = "1900-01-01"          # Mitglied schon vor dem ersten Lauf mit Mitgliedschafts-Stand
KURSE_VERALTET_TAGE = 7       # Kurse eines ausgeschiedenen Werts enden so viele Kalendertage vor dem letzten Kurstag


def mitglieder_stand(alt: dict | None, jetzt: set[str], tag: str, ehemalige: dict[str, str] | None = None) -> dict:
    """Mitgliedschaft je Ticker als Zeiträume [[seit, bis oder None], ...] (Kalendertage als Text).

    Die Indexlisten sind nur als heutiger Stand gespeichert. Damit der Vorwärtstest weder Trades ausgeschiedener
    Werte verliert noch für neue Mitglieder rückwirkend Trades mit bekanntem Ergebnis erzeugt, merkt sich jeder Lauf,
    wer wann dazukam und wer ging. Beim ersten Lauf gelten alle heutigen Mitglieder als schon immer dabei, ebenso
    Werte mit protokolliertem Trade (`ehemalige`: Ticker -> letzter Tag, an dem der Lauf sie noch sah)."""
    ehemalige = ehemalige or {}
    if not alt or "ticker" not in alt:
        t = {tk: [[FRUEH, None]] for tk in sorted(jetzt)}
        for tk, bis in ehemalige.items():
            if tk not in t:
                t[tk] = [[FRUEH, bis]]
        return {"tag": tag, "ticker": t}
    t = {tk: [list(iv) for iv in ivs] for tk, ivs in alt["ticker"].items()}
    vorher = alt.get("tag") or tag
    for tk, ivs in t.items():
        if tk not in jetzt and ivs and ivs[-1][1] is None:
            ivs[-1][1] = vorher                     # ausgeschieden: zuletzt beim vorigen Lauf gesehen
    for tk in jetzt:
        ivs = t.get(tk)
        if not ivs:
            t[tk] = [[tag, None]]                   # neu im Index: erst ab heute
        elif ivs[-1][1] is not None:
            ivs.append([tag, None])                 # wieder aufgenommen
    for tk, bis in ehemalige.items():
        if tk not in t:
            t[tk] = [[FRUEH, bis]]
    return {"tag": max(tag, vorher), "ticker": t}


def ist_mitglied(stand: dict, ticker: str, tag) -> bool:
    d = str(pd.Timestamp(tag).date())
    return any(a <= d and (b is None or d <= b) for a, b in stand["ticker"].get(ticker, []))


def aktuell_mitglied(stand: dict, ticker: str) -> bool:
    ivs = stand["ticker"].get(ticker) or []
    return bool(ivs) and ivs[-1][1] is None


def mitglieder_reihen(stand: dict, idx: pd.DatetimeIndex, tickers) -> dict[str, pd.Series]:
    """Mitgliedschaft je Handelstag (für research.run_variant und runde15.score_depot)."""
    tage = pd.Series(idx.strftime("%Y-%m-%d"), index=idx)
    out = {}
    for tk in tickers:
        m = pd.Series(False, index=idx)
        for a, b in stand["ticker"].get(tk, []):
            m |= (tage >= a) & (tage <= (b or "9999-12-31"))
        out[tk] = m
    return out


def kurse_ehemaliger_auffrischen(conn: sqlite3.Connection, tabelle: str, log=print) -> None:
    """Der Kurs-Update des Tageslaufs lädt nur heutige Indexwerte. Ausgeschiedene Werte mit offenem Trade hier
    nachladen, damit ihr Trade nach der Regel endet (sonst endet er mit dem letzten gespeicherten Kurs)."""
    from . import data
    tks = [r[0] for r in conn.execute(
        f"SELECT DISTINCT t.ticker FROM {tabelle} t LEFT JOIN securities s ON s.ticker = t.ticker "
        "WHERE t.status != 'beendet' AND COALESCE(s.indices, '') IN ('', 'ausgeschieden')").fetchall()]
    if not tks:
        return
    try:
        data.update(conn, tks, log=lambda *_: None)
    except Exception as exc:  # noqa: BLE001  (Kursanbieter nicht erreichbar: mit gespeicherten Kursen weiter)
        log(f"Kurse ausgeschiedener Werte nicht geladen: {exc}")


def ehemalige_aus_protokoll(conn: sqlite3.Connection, tabelle: str, jetzt: set[str]) -> dict[str, str]:
    """Ticker mit protokolliertem Trade, die nicht mehr im Index sind -> letzter Lauf, der den Trade fortschrieb."""
    out = {}
    for tk, upd in conn.execute(f"SELECT ticker, MAX(updated) FROM {tabelle} GROUP BY ticker").fetchall():
        if tk not in jetzt:
            out[tk] = str(upd or FRUEH)[:10]
    return out


# ------------------------------------------------------------------ SEC-Zahlen aktuell halten

def sec_user_agent() -> str | None:
    """Kontakt für die SEC: Umgebungsvariable oder Datei `sec_user_agent` im Datenverzeichnis (im Docker-Container
    /data, auf dem Mac ~/.find_stocks). Nur lokal, nie im Repo."""
    ua = os.environ.get("SEC_USER_AGENT", "").strip()
    if ua:
        return ua
    try:
        txt = (config.home_dir() / "sec_user_agent").read_text(encoding="utf-8").strip()
        if txt:
            return txt
    except OSError:
        pass
    return edgar._local_ua()


def sec_stand(conn: sqlite3.Connection) -> str | None:
    """Tag des letzten SEC-Abrufs (None, wenn nie geladen)."""
    try:
        r = conn.execute("SELECT MAX(fetched) FROM sec_ciks").fetchone()
        return r[0] if r and r[0] else None
    except sqlite3.Error:
        return None


def refresh_sec(conn: sqlite3.Connection, log=print, force: bool = False, today: date | None = None) -> str:
    """Lädt die SEC-Zahlen der heutigen US-Aktien neu, wenn der letzte Abruf älter als eine Woche ist."""
    today = today or date.today()
    last = sec_stand(conn)
    if not force and last and (today - date.fromisoformat(last[:10])).days < SEC_MAX_ALTER_TAGE:
        return f"SEC-Zahlen vom {_de(last)}, aktuell genug"
    ua = sec_user_agent()
    if not ua:
        return ("SEC-Zahlen nicht aktualisiert: keine Kontaktadresse (Datei sec_user_agent im Datenverzeichnis "
                "oder SEC_USER_AGENT)")
    us = [r[0] for r in conn.execute("SELECT ticker FROM securities WHERE market='us'")]
    st = edgar.fetch(conn, ua, only=us, log=log)
    return f"SEC-Zahlen neu geladen: {st['tickers']} Ticker, {st['facts']} Zahlen"


# ------------------------------------------------------------------ Tageslauf

def _ehemalige_laden(conn: sqlite3.Connection, tickers, markt: str, dfs: dict, mk: dict, sc: dict) -> None:
    """Kurse ausgeschiedener Werte dazuladen (aus der Datenbank), damit ihre Trades nach der Regel enden und die
    Ränge vergangener Tage mit der damaligen Mitgliederliste gerechnet werden."""
    from . import data, sectors
    funda = sectors.load(conn)
    for tk in sorted(tickers):
        if tk in dfs:
            continue
        df = data.load_prices(conn, tk)
        if len(df) > 300:
            dfs[tk], mk[tk] = df, markt
            sc[tk] = sectors.normalize((funda.get(tk) or {}).get("sector") or "")


def _prepare(conn: sqlite3.Connection, start: str, log=print):
    from . import universe
    dfs, mk, sc, bench, shares = research.load(conn, ["us"])
    jetzt = {x["ticker"] for x in universe.load(conn, ["us"])} | set(dfs)
    alt = _state_get(conn, "mitglieder")
    ehemalige = ehemalige_aus_protokoll(conn, "gw_trades", jetzt)
    frueher = {tk for tk in (alt or {}).get("ticker", {}) if tk not in jetzt}
    _ehemalige_laden(conn, set(ehemalige) | frueher, "us", dfs, mk, sc)
    cut = pd.Timestamp(start) - pd.DateOffset(years=HIST_JAHRE)
    dfs = {tk: df[df.index >= cut] for tk, df in dfs.items()}
    dfs = {tk: df for tk, df in dfs.items() if len(df) > 300}
    bench = {m: b[b.index >= cut] for m, b in bench.items()}
    prep = research.prepare(dfs, mk, sc, bench, shares)
    idx = prep.panel.comp_rank.index
    cols = list(prep.panel.comp_rank.columns)
    facts = edgar.load_facts(conn)
    facts = facts[facts["ticker"].isin(cols)]
    metrics = edgar.pit_metrics(facts) if not facts.empty else pd.DataFrame(columns=["ticker", "known", "end",
                                                                                     *edgar.METRICS])
    frames = edgar.daily_frames(metrics, idx, cols)
    growth = frames["ni_growth"]
    prep.extra_z["growth"] = factors.zscore(growth.reindex(index=idx, columns=cols), sc, mk)
    log(f"Gewinnwachstum: {len(cols)} US-Aktien, {metrics['ticker'].nunique() if len(metrics) else 0} mit SEC-Zahlen")
    stand = mitglieder_stand(alt, jetzt, str(idx[-1].date()), ehemalige)
    return prep, dfs, growth, metrics, stand


def _is_open(r: TradeResult, last_day: pd.Timestamp, max_days: int) -> bool:
    return (r.exit_day is not None and pd.Timestamp(r.exit_day) >= last_day and r.reason == "Zeitstop"
            and r.days < max_days)


def _today_hits(prep, growth: pd.DataFrame, metrics: pd.DataFrame, open_by_var: dict[str, set],
                mitglieder: set | None = None) -> list[dict]:
    """Aktien, deren Einstiegsbedingung am letzten Tag erfüllt ist (würden am nächsten Handelstag gekauft)."""
    s = config.settings()
    entry_rank = float(s.get("entry_rank", 0.90))
    min_px, min_turn = float(s.get("min_price", 2.0)), float(s.get("min_avg_turnover_eur", 0))
    comps = {k: prep.comp(v.extra_weights) for k, v in VARIANTEN.items()}
    day = prep.panel.comp_rank.index[-1]
    gz = prep.extra_z["growth"]
    filed = {}
    if len(metrics):
        last = metrics.sort_values("known").groupby("ticker").tail(1)
        filed = {r.ticker: str(pd.Timestamp(r.known).date()) for r in last.itertuples()}
    out = []
    for tk, f in prep.feats.items():
        if f.index[-1] != day or (mitglieder is not None and tk not in mitglieder):
            continue
        last = f.iloc[-1]
        close, ma200 = float(last["close"]), float(last["ma200"])
        if not (np.isfinite(ma200) and close > ma200 and close >= min_px):
            continue
        if not (float(last["turnover20"]) * 0.9 >= min_turn) or not np.isfinite(last[["ma50", "atr14"]]).all():
            continue
        flags = {}
        for k, comp in comps.items():
            cr = comp.at[day, tk] if tk in comp.columns else np.nan
            flags[k] = bool(np.isfinite(cr) and cr >= entry_rank and tk not in open_by_var.get(k, set()))
        if not any(flags.values()):
            continue
        g = growth.at[day, tk] if tk in growth.columns else np.nan
        z = gz.at[day, tk] if tk in gz.columns else np.nan
        out.append({"ticker": tk, "f3": flags["F3"], "basis": flags["basis"],
                    "rang_f3": _num(comps["F3"].at[day, tk]), "rang_basis": _num(comps["basis"].at[day, tk]),
                    "wachstum": _num(g), "wachstum_z": _num(z), "gemeldet": filed.get(tk)})
    return sorted(out, key=lambda h: -(h["rang_f3"] or 0))


def _num(x, d: int = 4):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, d) if math.isfinite(x) else None


def protokoll(conn: sqlite3.Connection, key: str, res: list[TradeResult], last_by_ticker: dict[str, pd.Timestamp],
              max_days: int, stamp: str) -> tuple[set, set, int]:
    """Schreibt die nachgespielten Trades einer Variante ins Protokoll. Signaltag, Kauftag und Kaufkurs bleiben
    nach dem ersten Eintrag, beendete Trades bleiben ganz, wie sie sind. Offene Trades, die die Regel mit den
    heutigen Daten nicht mehr ergibt (Kurskorrektur, Daten nachgeladen), bleiben stehen, zählen aber nicht mehr
    (Spalte verworfen). Gibt (gesehene Trades, Ticker mit offenem Trade, neue Einträge) zurück."""
    _schema(conn)
    seen, opened, n_new = set(), set(), 0
    for r in res:
        sig = str(pd.Timestamp(r.entry_date).date())
        seen.add((r.ticker, sig))
        last_tk = last_by_ticker.get(r.ticker, pd.Timestamp(r.exit_day) if r.exit_day is not None else None)
        status = "offen" if last_tk is not None and _is_open(r, last_tk, max_days) else "beendet"
        if status == "offen":
            opened.add(r.ticker)
        row = conn.execute("SELECT status FROM gw_trades WHERE variante=? AND ticker=? AND signal_date=?",
                           (key, r.ticker, sig)).fetchone()
        vals = (status, str(pd.Timestamp(r.exit_day).date()) if r.exit_day is not None else None, int(r.days),
                float(r.gross_pct), float(r.net_pct), r.reason, float(r.cost_pct), float(r.spread_pct),
                float(r.bench_pct), stamp)
        if row is None:
            conn.execute("INSERT INTO gw_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (key, r.ticker, sig, str(pd.Timestamp(r.entry_day).date()), float(r.entry_px), r.market,
                          float(r.score), *vals[:9], stamp, stamp, None))
            n_new += 1
        elif row[0] != "beendet":
            conn.execute("UPDATE gw_trades SET status=?, exit_date=?, days=?, gross_pct=?, net_pct=?, reason=?, "
                         "cost_pct=?, spread_pct=?, bench_pct=?, updated=?, verworfen=NULL "
                         "WHERE variante=? AND ticker=? AND signal_date=?", (*vals, key, r.ticker, sig))
    for tk, sig in conn.execute("SELECT ticker, signal_date FROM gw_trades WHERE variante=? AND verworfen IS NULL "
                                "AND status != 'beendet'", (key,)).fetchall():
        if (tk, sig) not in seen:
            conn.execute("UPDATE gw_trades SET verworfen=? WHERE variante=? AND ticker=? AND signal_date=?",
                         (stamp[:10], key, tk, sig))
    conn.commit()
    return seen, opened, n_new


def update(conn: sqlite3.Connection, start: str = START, log=print, now: datetime | None = None) -> dict:
    """Spielt Basis und F3 ab `start` nach, schreibt das Protokoll fort und speichert die Treffer des Tages."""
    _schema(conn)
    now = now or datetime.now()
    stamp = now.isoformat(timespec="seconds")
    prep, dfs, growth, metrics, stand = _prepare(conn, start, log)
    fm = fees.model("tr", "bestpreis")
    max_days = int(config.horizon("mittel")["max_days"])
    last_day = prep.panel.comp_rank.index[-1]
    seen: dict[str, set] = {}
    open_by_var: dict[str, set] = {}
    n_new = 0
    last_by_ticker = {tk: df.index[-1] for tk, df in dfs.items()}
    # Neue Indexmitglieder erst ab dem Tag der Aufnahme (keine rückwirkenden Trades mit bekanntem Ergebnis);
    # Ausgeschiedene behalten ihre Trades, die nach der Regel (Stop, Halteband, Zeitstop) weiterlaufen.
    members = mitglieder_reihen(stand, prep.panel.comp_rank.index, prep.feats)
    # Enden die Kurse eines Ausgeschiedenen (z. B. Übernahme), endet sein Trade mit dem letzten Kurs, statt mit
    # altem Ergebnis offen zu bleiben.
    veraltet = {tk for tk, d in last_by_ticker.items()
                if d < last_day - pd.Timedelta(days=KURSE_VERALTET_TAGE) and not aktuell_mitglied(stand, tk)}
    for tk in veraltet:
        last_by_ticker[tk] = last_day
    for key, v in VARIANTEN.items():
        res = research.run_variant(prep, v, fm, POSITION_EUR, start=start, members=members)
        for r in res:
            if r.ticker in veraltet and r.reason == "Zeitstop" and r.days < max_days:
                r.reason = "Kursdaten enden"
        seen[key], open_by_var[key], n = protokoll(conn, key, res, last_by_ticker, max_days, stamp)
        n_new += n
    hits = _today_hits(prep, growth, metrics, open_by_var,
                       {tk for tk in prep.feats if aktuell_mitglied(stand, tk)})
    day = str(last_day.date())
    conn.execute("DELETE FROM gw_hits WHERE date=?", (day,))
    conn.executemany("INSERT INTO gw_hits VALUES (?,?,?,?,?,?,?,?,?)",
                     [(day, h["ticker"], int(h["f3"]), int(h["basis"]), h["rang_f3"], h["rang_basis"], h["wachstum"],
                       h["wachstum_z"], h["gemeldet"]) for h in hits])
    conn.commit()
    info = {"lauf": stamp, "start": start, "kurse_bis": day, "neue_trades": n_new, "treffer": len(hits),
            "sec_stand": sec_stand(conn), "aktien": len(prep.feats),
            "mit_sec": int(metrics["ticker"].nunique()) if len(metrics) else 0}
    _state_set(conn, "mitglieder", stand)
    _state_set(conn, "letzter_lauf", info)
    log(f"Gewinnwachstum: {n_new} neue Trades, {len(hits)} Treffer am {day}")
    return info


def tageslauf(conn: sqlite3.Connection, log=print) -> dict:
    """Für den Tageslauf der App: SEC-Zahlen bei Bedarf auffrischen, nachspielen, Auswertung speichern."""
    note = None
    try:
        note = refresh_sec(conn, log)
    except Exception as exc:  # noqa: BLE001  (SEC nicht erreichbar: mit den vorhandenen Zahlen weiterrechnen)
        note = f"SEC-Zahlen nicht aktualisiert: {exc}"
    log(note)
    _state_set(conn, "sec_hinweis", note)
    kurse_ehemaliger_auffrischen(conn, "gw_trades", log)
    update(conn, log=log)
    rep = auswertung(conn)
    _state_set(conn, "auswertung", rep)
    return rep


# ------------------------------------------------------------------ Auswertung

def _rows(conn: sqlite3.Connection, key: str) -> list[dict]:
    _schema(conn)
    cur = conn.execute("SELECT * FROM gw_trades WHERE variante=? AND verworfen IS NULL ORDER BY signal_date, ticker",
                       (key,))
    names = [c[0] for c in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _to_result(r: dict) -> TradeResult:
    return TradeResult(r["ticker"], "momentum_trend", "long", "mittel", pd.Timestamp(r["signal_date"]), int(r["days"]),
                       float(r["gross_pct"]), float(r["net_pct"]), r["reason"], float(r["cost_pct"] or 0),
                       float(r["bench_pct"] or 0), float(r["score"] or 0), r["market"] or "us",
                       float(r["spread_pct"] or 0), pd.Timestamp(r["entry_date"]),
                       pd.Timestamp(r["exit_date"]) if r["exit_date"] else None, float(r["entry_px"]), "mittel")


def _t(x: list[float]) -> float | None:
    if len(x) < 3:
        return None
    sd = float(np.std(x, ddof=1))
    return float(np.mean(x) / (sd / math.sqrt(len(x)))) if sd > 0 else None


def _per_trade(rows: list[dict], etf: pd.Series, fx: pd.Series, today: pd.Timestamp) -> tuple[dict, list[dict]]:
    from . import vergleich
    out = []
    for r in rows:
        d0 = pd.Timestamp(r["entry_date"])
        d1 = pd.Timestamp(r["exit_date"]) if r["exit_date"] else today
        g = float(r["net_pct"]) / 100
        if (r["market"] or "us") != "de" and not fx.empty:
            f0, f1 = fx.asof(d0), fx.asof(d1)
            if np.isfinite(f0) and np.isfinite(f1) and f1 > 0:
                g = (1 + g) * f0 / f1 - 1          # Dollar-Rendite in Euro
        e = vergleich.ret_between(etf, d0 - pd.Timedelta(days=1), d1)
        out.append({"ticker": r["ticker"], "signal": r["signal_date"], "kauf": r["entry_date"],
                    "verkauf": r["exit_date"] if r["status"] == "beendet" else None, "status": r["status"],
                    "grund": r["reason"] if r["status"] == "beendet" else None,
                    "netto_eur_pct": _num(g * 100, 2), "etf_pct": _num(e * 100, 2) if e is not None else None,
                    "vorsprung_pct": _num((g - e) * 100, 2) if e is not None else None})
    ex = [x["vorsprung_pct"] for x in out if x["vorsprung_pct"] is not None]
    closed = [x for x in out if x["status"] == "beendet"]
    summ = {"trades": len(out), "beendet": len(closed), "offen": len(out) - len(closed),
            "avg_netto_pct": _num(np.mean([x["netto_eur_pct"] for x in out]), 2) if out else None,
            "avg_etf_pct": _num(np.mean([x["etf_pct"] for x in out if x["etf_pct"] is not None]), 2) if ex else None,
            "avg_vorsprung_pct": _num(np.mean(ex), 2) if ex else None, "t_vorsprung": _num(_t(ex), 1),
            "vor_etf_pct": _num(np.mean([x > 0 for x in ex]) * 100, 0) if ex else None}
    return summ, out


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
            "wert_nach_steuer": _num(sim["final_after_tax"], 2),
            "rendite_pct": _num((sim["final_after_tax"] / k - 1) * 100, 2),
            "etf_wert_nach_steuer": _num(sim.get("etf_final_after_tax"), 2),
            "etf_rendite_pct": _num((sim["etf_final_after_tax"] / k - 1) * 100, 2)
            if sim.get("etf_final_after_tax") else None,
            "steuer": _num(sim.get("tax_total"), 2), "gebuehren": _num(sim.get("fees_total"), 2)}


def urteil(rep: dict, today: date) -> dict:
    """Vorab festgelegtes Kriterium (docs/experimente.md, Runde 6b)."""
    f3, b = rep["varianten"].get("F3") or {}, rep["varianten"].get("basis") or {}
    n = (f3.get("je_trade") or {}).get("beendet", 0)
    if today < date.fromisoformat(CHECK) or n < MIN_TRADES:
        bis = []
        if today < date.fromisoformat(CHECK):
            bis.append(f"erste Auswertung am {_de(CHECK)}")
        if n < MIN_TRADES:
            bis.append(f"{n} von {MIN_TRADES} beendeten Trades")
        return {"stufe": "zu früh", "text": "Noch zu früh für ein Urteil (" + ", ".join(bis) + "). Zwischenstände über "
                "wenige Wochen sind vor allem Zufall."}
    df3, db = f3.get("depot") or {}, b.get("depot") or {}
    tr = f3.get("je_trade") or {}
    f3_rendite, etf_rendite, basis_rendite = df3.get("rendite_pct"), df3.get("etf_rendite_pct"), db.get("rendite_pct")
    checks = {
        "Depot F3 nach Steuern über dem ETF": f3_rendite is not None and etf_rendite is not None and f3_rendite > etf_rendite,
        "Depot F3 über der Basis": f3_rendite is not None and basis_rendite is not None and f3_rendite > basis_rendite,
        "je Trade im Schnitt vor dem ETF": (tr.get("avg_vorsprung_pct") or -1) > 0,
        "gepaart je Monat vor der Basis": (rep.get("gepaart") or {}).get("diff_pct") is not None
        and rep["gepaart"]["diff_pct"] > 0,
    }
    ok = all(checks.values())
    return {"stufe": "hält" if ok else "hält nicht", "checks": checks,
            "text": ("Der Vorsprung hält im Vorwärtstest: alle vier Punkte erfüllt. Für eine Übernahme in den Scan "
                     "trotzdem die zweite Auswertung nach 12 Monaten abwarten." if ok else
                     "Der Vorsprung hält im Vorwärtstest nicht: " +
                     ", ".join(k for k, v in checks.items() if not v) + " nicht erfüllt.")}


def _de(iso: str | None) -> str:
    if not iso:
        return "–"
    d = date.fromisoformat(iso[:10])
    return f"{d.day}. {d.month}. {d.year}"


def auswertung(conn: sqlite3.Connection, today: date | None = None) -> dict:
    from . import data, vergleich
    today = today or date.today()
    etf, segs = vergleich.etf_series(conn)
    fx = data.fx_series(conn)
    last_px = data.last_price_date(conn)
    ref = pd.Timestamp(last_px) if last_px else pd.Timestamp(today)
    stand = _state_get(conn, "letzter_lauf") or {}
    rep: dict = {"version": VERSION, "start": stand.get("start") or START, "pruefung": CHECK, "pruefung_2": CHECK_2, "regel": REGEL, "etf": vergleich.label(segs),
                 "varianten": {}, "stand": stand or None,
                 "sec_hinweis": _state_get(conn, "sec_hinweis")}
    results, alle = {}, {}
    for key in VARIANTEN:
        rows = _rows(conn, key)
        res = [_to_result(r) for r in rows]
        results[key] = res
        summ, trades = _per_trade(rows, etf, fx, ref)
        alle[key] = trades
        rep["varianten"][key] = {"je_trade": summ, "depot": _depot(conn, res, etf, fx), "trades": trades[-40:]}
    pd_ = research.paired_diff(results["basis"], results["F3"])
    rep["gepaart"] = {"monate": pd_["months"], "diff_pct": _num(pd_["diff_pct"], 2), "t": _num(pd_["t_diff"], 1)}
    both = {(r.ticker, str(pd.Timestamp(r.entry_date).date())) for r in results["basis"]}
    rep["nur_f3"] = sum((r.ticker, str(pd.Timestamp(r.entry_date).date())) not in both for r in results["F3"])
    rep["treffer"] = treffer(conn)
    rep["im_modell"] = [{"ticker": t["ticker"], "kauf": t["kauf"], "netto_eur_pct": t["netto_eur_pct"],
                         "etf_pct": t["etf_pct"]} for t in alle["F3"] if t["status"] == "offen"]
    rep["urteil"] = urteil(rep, today)
    if stand and not stand.get("mit_sec"):
        rep["sec_hinweis"] = ((rep.get("sec_hinweis") or "") + ". Keine SEC-Zahlen in der Datenbank: Gewinnwachstum "
                              "rechnet dann wie die Basis").lstrip(". ")
    return rep


def treffer(conn: sqlite3.Connection) -> dict:
    """Treffer des letzten Laufs."""
    _schema(conn)
    r = conn.execute("SELECT MAX(date) FROM gw_hits").fetchone()
    if not r or not r[0]:
        return {"datum": None, "liste": []}
    cur = conn.execute("SELECT * FROM gw_hits WHERE date=? ORDER BY rang_f3 DESC", (r[0],))
    names = [c[0] for c in cur.description]
    rows = [dict(zip(names, x)) for x in cur.fetchall()]
    for h in rows:
        h["f3"], h["basis"] = bool(h["f3"]), bool(h["basis"])
        h["art"] = "beide" if h["f3"] and h["basis"] else "nur Gewinnwachstum" if h["f3"] else "nur Basis"
    return {"datum": r[0], "liste": rows}


def gespeichert(conn: sqlite3.Connection) -> dict | None:
    """Letzte Auswertung aus dem Tageslauf (schnell, für Wochenbericht und App)."""
    return _state_get(conn, "auswertung")


# ------------------------------------------------------------------ Text

def _pct(v, sign=True) -> str:
    if v is None:
        return "–"
    return (f"{v:+.1f} %" if sign else f"{v:.1f} %").replace(".", ",")


def markdown(rep: dict | None) -> str:
    if not rep:
        return ""
    f3, b = rep["varianten"].get("F3") or {}, rep["varianten"].get("basis") or {}
    t3, tb = f3.get("je_trade") or {}, b.get("je_trade") or {}
    lines = [f"## Beobachtung Gewinnwachstum (seit {_de(rep['start'])}, kein Kaufsignal)", "",
             f"**{rep['urteil']['stufe']}:** {rep['urteil']['text']}", ""]
    if t3.get("trades") or tb.get("trades"):
        lines += ["| | Gewinnwachstum | Basis |", "|---|---|---|",
                  f"| Trades (beendet) | {t3.get('trades', 0)} ({t3.get('beendet', 0)}) | {tb.get('trades', 0)} "
                  f"({tb.get('beendet', 0)}) |",
                  f"| Ø je Trade in Euro | {_pct(t3.get('avg_netto_pct'))} | {_pct(tb.get('avg_netto_pct'))} |",
                  f"| Ø ETF im selben Zeitraum | {_pct(t3.get('avg_etf_pct'))} | {_pct(tb.get('avg_etf_pct'))} |",
                  f"| Ø Vorsprung vor dem ETF | {_pct(t3.get('avg_vorsprung_pct'))} | "
                  f"{_pct(tb.get('avg_vorsprung_pct'))} |"]
        d3, db = f3.get("depot") or {}, b.get("depot") or {}
        if d3 or db:
            lines.append(f"| Depot 1.600 € nach Steuern | {_pct(d3.get('rendite_pct'))} | {_pct(db.get('rendite_pct'))} |")
            lines.append(f"| Welt-ETF nach Steuern | {_pct(d3.get('etf_rendite_pct'))} | {_pct(db.get('etf_rendite_pct'))} |")
        lines.append("")
    else:
        lines += ["Noch keine Trades seit dem Start.", ""]
    h = rep.get("treffer") or {}
    only = [x["ticker"] for x in h.get("liste", []) if x["art"] == "nur Gewinnwachstum"]
    if h.get("datum"):
        lines.append(f"Neue Treffer am {_de(h['datum'])}: {len(h['liste'])}, davon nur durch Gewinnwachstum: "
                     f"{', '.join(only) if only else 'keiner'}.")
    if rep.get("im_modell"):
        lines.append(f"Offene Trades der Regel: {len(rep['im_modell'])}.")
    if rep.get("sec_hinweis"):
        lines.append(f"{rep['sec_hinweis']}.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.gewinnwachstum",
                                 description="Gewinnwachstum (F3, Runde 6) als Beobachtung: nachspielen und auswerten")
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
