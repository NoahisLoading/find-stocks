"""Verwaltetes Papier-Profil („Claude“): kauft und verkauft im Tageslauf streng nach den Regeln der App.

Kein echtes Geld, keine Orders beim Broker. Gebucht wird nur im eigenen Profil, damit man sieht, was die
getesteten Regeln ohne Bauchgefühl gebracht hätten (Wochenbericht: gegen den Welt-ETF).

Ablauf je Tageslauf (Profil mit autopilot=1):
1. Offene Aufträge vom Vortag ausführen, mit den Regeln aus dem Backtest (scanner.evaluate_one):
   Kauf zur nächsten Eröffnung, aber nicht hinterherkaufen (Eröffnung über dem Höchstkurs des Signals =
   nicht ausgeführt). Verkauf zur nächsten Eröffnung.
2. Positionen prüfen (scanner.check, wie im Depot): Stop gerissen = sofort zum Stop-Kurs verkauft (beim Broker
   läge eine Stop-Order). Andere Verkaufsgründe (Halteband, Zeitstop) = Auftrag für die nächste Eröffnung.
3. Nach dem Scan: Kaufaufträge für die Signale, die die App als passend markiert (sizing_ok), nur Long, ohne
   News-Veto und ohne Warnhinweis (z. B. „Markt nicht belegt“). Größe und Stop genau wie in der App.

Jede Buchung bekommt im Trade-Journal Grund, Gefühl „ruhig“, „nach Plan: ja“ und eine Notiz mit der Regel.
"""
from __future__ import annotations

import sqlite3
import traceback
from datetime import date, datetime, timedelta

import pandas as pd

from . import data, portfolio

GRUND_KAUF = "Signal der App"
EXPIRE_DAYS = 7   # Auftrag ohne neuen Kursbalken nach so vielen Tagen verwerfen (z. B. Kursdaten fehlen)

SCHEMA = """
CREATE TABLE IF NOT EXISTS autopilot_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile TEXT NOT NULL,
    ticker TEXT NOT NULL,
    action TEXT NOT NULL,          -- kauf / verkauf
    created TEXT NOT NULL,
    bar_date TEXT NOT NULL,        -- Kursbalken, auf dem die Entscheidung beruht
    shares REAL,
    entry_max REAL,
    stop REAL,
    k REAL,
    horizon TEXT,
    setup TEXT,
    position_id INTEGER,
    reason TEXT,
    note TEXT,
    status TEXT NOT NULL DEFAULT 'offen',   -- offen / ausgefuehrt / nicht_ausgefuehrt / verfallen
    done_date TEXT,
    result TEXT
);
"""


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def enabled(prof: dict) -> bool:
    return bool(prof.get("autopilot"))


def enable(conn: sqlite3.Connection, name: str, on: bool = True) -> dict:
    """Verwaltung an/aus. Beim Einschalten gelten die getesteten Grundeinstellungen: keine Shorts
    (Runde 11: Verlust je Trade), Marktampel aus und kein festes Verkaufsziel (Runde 4 und 8: schlechter)."""
    if on:
        return portfolio.update_profile(conn, name, autopilot=1, allow_short=0, market_light=0, sell_target_r=0)
    return portfolio.update_profile(conn, name, autopilot=0)


def _de(v: float, d: int = 2) -> str:
    return f"{v:,.{d}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def _bars_after(conn: sqlite3.Connection, ticker: str, bar_date: str) -> pd.DataFrame:
    df = data.load_prices(conn, ticker, bar_date)
    return df[df.index > pd.Timestamp(bar_date)] if not df.empty else df


def _close(conn, order_id: int, status: str, result: str, day: str | None = None) -> None:
    conn.execute("UPDATE autopilot_orders SET status=?, result=?, done_date=? WHERE id=?",
                 (status, result, day or date.today().isoformat(), order_id))


def _sell_reason(text: str) -> tuple[str, str]:
    """(Journal-Grund, Empfehlung der App) zu einem Verkaufsgrund aus exits/scanner."""
    t = (text or "").lower()
    if t.startswith("stop"):
        return "Stop erreicht", "stop"
    if "zeitstop" in t:
        return "Zeit abgelaufen", "verkaufen"
    if "ziel" in t:
        return "Ziel erreicht", "verkaufen"
    return "Empfehlung der App", "verkaufen"


def _journal(grund: str, notiz: str) -> dict:
    return {"grund": grund, "gefuehl": "ruhig", "plan": 1, "notiz": "Claude-Verwaltung (Papier): " + notiz}


def fill_orders(conn: sqlite3.Connection, name: str, today: date | None = None, log=print) -> list[dict]:
    """Schritt 1: offene Aufträge mit dem ersten Kursbalken nach der Entscheidung ausführen."""
    from .web import extras
    ensure(conn)
    today = today or date.today()
    done = []
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM autopilot_orders WHERE profile=? AND status='offen' ORDER BY action DESC, id", (name,))]
    # action DESC: erst verkaufen (macht Cash und Plätze frei), dann kaufen
    for o in rows:
        try:
            bars = _bars_after(conn, o["ticker"], o["bar_date"])
            if bars.empty:
                if o["created"][:10] < (today - timedelta(days=EXPIRE_DAYS)).isoformat():
                    _close(conn, o["id"], "verfallen", "keine neuen Kurse")
                continue
            bar = bars.iloc[0]
            day = bars.index[0].strftime("%Y-%m-%d")
            opn = float(bar["Open"])
            fx = data.fx_rate(conn, universe_currency(conn, o["ticker"]))
            if o["action"] == "verkauf":
                held = [p for p in portfolio.open_positions(conn, name) if p["id"] == o["position_id"]]
                if not held:
                    _close(conn, o["id"], "verfallen", "Position schon geschlossen", day)
                    continue
                grund, empf = _sell_reason(o["reason"])
                shares = min(o["shares"] or held[0]["shares"], held[0]["shares"])
                res = portfolio.sell(conn, name, o["ticker"], opn, fx, shares, reason=grund, on=day,
                                     journal=_journal(grund, f"{o['reason']}. Verkauft zur Eröffnung am {day} "
                                                             f"zu {_de(opn)}."),
                                     empfehlung=empf, position_id=o["position_id"], commit=False)
                _close(conn, o["id"], "ausgefuehrt", f"verkauft zu {_de(opn)}, netto {_de(res['net'])} €", day)
                done.append({"ticker": o["ticker"], "action": "verkauf", "price": opn, "net": res["net"]})
                continue
            # Kauf
            if opn > float(o["entry_max"]):
                _close(conn, o["id"], "nicht_ausgefuehrt",
                       f"Eröffnung {_de(opn)} über Höchstkurs {_de(o['entry_max'])}: nicht hinterhergekauft", day)
                done.append({"ticker": o["ticker"], "action": "kauf_verworfen", "price": opn})
                continue
            if opn <= float(o["stop"]):
                _close(conn, o["id"], "nicht_ausgefuehrt", f"Eröffnung {_de(opn)} schon unter dem Stop", day)
                continue
            chk = extras.buy_check(conn, name, o["ticker"], "long", o["shares"], opn, o["stop"], fx)
            if chk["block"] or chk["warn"]:
                _close(conn, o["id"], "nicht_ausgefuehrt", "Limit: " + " ".join(chk["block"] + chk["warn"]), day)
                done.append({"ticker": o["ticker"], "action": "kauf_verworfen", "price": opn})
                continue
            pos = portfolio.buy(
                conn, name, o["ticker"], o["shares"], opn, side="long", instrument="aktie", horizon=o["horizon"],
                setup=o["setup"], stop=o["stop"], k=o["k"], currency=universe_currency(conn, o["ticker"]), fx=fx,
                on=day, entry_max=o["entry_max"], commit=False,
                journal=_journal(GRUND_KAUF, f"{o['note']} Gekauft zur Eröffnung am {day} zu {_de(opn)}, "
                                             f"Stop {_de(o['stop'])}."))
            _close(conn, o["id"], "ausgefuehrt", f"gekauft zu {_de(opn)}", day)
            done.append({"ticker": o["ticker"], "action": "kauf", "price": opn})
            # Stop schon am Kauftag unterschritten? Dann wie im Backtest gleich zum Stop raus.
            if float(bar["Low"]) <= float(o["stop"]):
                _stop_out(conn, name, pos, float(o["stop"]), fx, day, f"Stop bei {_de(o['stop'])} am Kauftag erreicht")
                done.append({"ticker": o["ticker"], "action": "verkauf", "price": float(o["stop"])})
        except Exception as exc:  # noqa: BLE001  (ein kaputter Auftrag soll die anderen nicht aufhalten)
            traceback.print_exc()
            _close(conn, o["id"], "verfallen", f"Fehler: {exc}")
    conn.commit()
    return done


def universe_currency(conn: sqlite3.Connection, ticker: str) -> str:
    from . import universe
    return universe.ensure_security(conn, ticker)["currency"]


def _stop_out(conn, name: str, pos: dict, price: float, fx: float, day: str, why: str) -> dict:
    return portfolio.sell(conn, name, pos["ticker"], price, fx, None, reason="Stop erreicht", on=day,
                          journal=_journal("Stop erreicht", f"{why}. Verkauft zu {_de(price)}."),
                          empfehlung="stop", position_id=pos["id"], commit=False)


def check_exits(conn: sqlite3.Connection, name: str, log=print) -> list[dict]:
    """Schritt 2: Stop gerissen = sofort verkaufen; andere Verkaufsgründe = Auftrag zur nächsten Eröffnung.
    Läuft vor dem normalen Positions-Check des Tageslaufs, damit der Stop nicht vorher nachgezogen wird."""
    from . import scanner
    ensure(conn)
    out = []
    pending = {r[0] for r in conn.execute(
        "SELECT position_id FROM autopilot_orders WHERE profile=? AND status='offen' AND action='verkauf'", (name,))}
    for c in scanner.check(conn, name, apply_stops=False):
        p = c.position
        sell = next((a for a in c.actions if a.action in ("verkaufen", "teilverkauf")), None)
        if not sell or p["id"] in pending or p.get("stop") is None:
            continue
        df = data.load_prices(conn, p["ticker"], p["entry_date"])
        if df.empty:
            continue
        day = df.index[-1].strftime("%Y-%m-%d")
        fx = data.fx_rate(conn, p["currency"])
        if sell.reason.lower().startswith("stop"):
            _stop_out(conn, name, p, float(sell.price), fx, day, sell.reason)
            out.append({"ticker": p["ticker"], "action": "verkauf", "price": float(sell.price), "reason": sell.reason})
            continue
        shares = p["shares"] / 2 if sell.action == "teilverkauf" else p["shares"]
        conn.execute("INSERT INTO autopilot_orders (profile, ticker, action, created, bar_date, shares, position_id, "
                     "reason) VALUES (?,?,?,?,?,?,?,?)",
                     (name, p["ticker"], "verkauf", datetime.now().isoformat(timespec="seconds"), day, shares,
                      p["id"], sell.reason))
        out.append({"ticker": p["ticker"], "action": "verkauf_geplant", "reason": sell.reason})
    conn.commit()
    return out


def eligible(c: dict) -> bool:
    """Nur Signale, die die App selbst als kaufbar markiert, Long, ohne News-Veto und ohne Warnhinweis."""
    return bool(c.get("sizing_ok")) and c.get("side") == "long" and not c.get("news_veto") \
        and not c.get("warnings") and (c.get("shares") or 0) > 0 and c.get("entry_max") and c.get("stop")


def queue_buys(conn: sqlite3.Connection, name: str, cands: list[dict], log=print) -> list[dict]:
    """Schritt 3: Kaufaufträge für die nächste Eröffnung. Reihenfolge und Größe wie im Scan."""
    ensure(conn)
    held = {p["ticker"] for p in portfolio.open_positions(conn, name)}
    pending = {r[0] for r in conn.execute(
        "SELECT ticker FROM autopilot_orders WHERE profile=? AND status='offen'", (name,))}
    out = []
    for c in cands:
        if not eligible(c) or c["ticker"] in held | pending:
            continue
        note = (f"Signal {c.get('setup_text') or c['setup']} vom {c.get('bar_date')}, Höchstkurs "
                f"{_de(c['entry_max'])}, Größe nach App-Regel ({_de(c.get('position_eur') or 0, 0)} €"
                + (f", {c['sizing_note']}" if c.get("sizing_note") else "") + ").")
        conn.execute("INSERT INTO autopilot_orders (profile, ticker, action, created, bar_date, shares, entry_max, "
                     "stop, k, horizon, setup, reason, note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (name, c["ticker"], "kauf", datetime.now().isoformat(timespec="seconds"),
                      c.get("bar_date") or date.today().isoformat(), c["shares"], c["entry_max"], c["stop"],
                      c.get("k"), c.get("horizon") or "mittel", c.get("setup") or "", "Signal", note))
        pending.add(c["ticker"])
        out.append({"ticker": c["ticker"], "action": "kauf_geplant"})
    conn.commit()
    return out


def orders(conn: sqlite3.Connection, name: str, limit: int = 50) -> list[dict]:
    ensure(conn)
    return [dict(r) for r in conn.execute(
        "SELECT * FROM autopilot_orders WHERE profile=? ORDER BY id DESC LIMIT ?", (name, limit))]
