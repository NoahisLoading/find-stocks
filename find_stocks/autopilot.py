"""Verwaltetes Papier-Profil („Claude“): kauft und verkauft im Tageslauf streng nach den Regeln der App.

Kein echtes Geld, keine Orders beim Broker. Gebucht wird nur im eigenen Profil, damit man sieht, was die
getesteten Regeln ohne Bauchgefühl gebracht hätten (Wochenbericht: gegen den Welt-ETF).

Ablauf je Tageslauf (Profil mit autopilot=1):
1. Offene Aufträge vom Vortag ausführen, mit den Regeln aus dem Backtest (scanner.evaluate_one):
   Kauf zur nächsten Eröffnung, aber nicht hinterherkaufen (Eröffnung über dem Höchstkurs des Signals =
   nicht ausgeführt). Verkauf zur nächsten Eröffnung.
2. Positionen prüfen (scanner.check, wie im Depot): Stop gerissen = sofort zum Stop-Kurs verkauft (beim Broker
   läge eine Stop-Order). Ein nachgezogener Stop gilt erst ab der nächsten Kerze (bis 24. 12. 2026 verkaufte ein
   zweiter Lauf ohne neue Kerze rückwirkend; gebuchte Verkäufe bleiben stehen). Andere Verkaufsgründe (Halteband,
   Zeitstop) = Auftrag für die nächste Eröffnung.
3. Nach dem Scan: Kaufaufträge für die Signale, die die App als passend markiert (sizing_ok), nur Long, ohne
   News-Veto und ohne Warnhinweis (Ausnahme: Etiketten aus Runde 34, siehe eligible). Größe und Stop genau wie in der App. Vorher lädt
   vet_candidates für genau diese Kandidaten News (Veto) und den Termin der Quartalszahlen (halbe Größe, Sperre).

0. Kern und Screener (Depot › Kern und Screener, docs/kern-optimierung.md): Der Großteil liegt im Welt-ETF, der
   Screener-Teil (Cash plus Aktien) höchstens bei der eigenen Obergrenze (Standard 10 %). Liegt er darüber, geht
   zuerst das Cash in einer Order in den Kern. Liegt er danach noch mehr als 5 Punkte drüber (Notbremse), wird die
   Aktie mit dem größten Gewinn verkauft und das Geld beim nächsten Lauf in den Kern gelegt. Kaufsignale nur,
   soweit sie unter die Grenze passen.

Jede Buchung bekommt im Trade-Journal Grund, Gefühl „ruhig“, „nach Plan: ja“ und eine Notiz mit der Regel.
"""
from __future__ import annotations

import sqlite3
import traceback
from datetime import date, datetime, timedelta

import pandas as pd

from . import data, portfolio, rules

GRUND_KAUF = "Signal der App"
GRUND_KERN = "Langfristig (Kern, Sparplan)"
CORE_DEFAULT = "VWCE.DE"   # Welt-ETF, mit dem auch der Wochenbericht vergleicht (TER 0,14 %)
MIN_CORE_ORDER = 50.0      # kleinere Beträge bleiben als Cash liegen (1 € Gebühr wären über 2 %)
HARD_BRAKE = 5.0           # Punkte über der Grenze: dann auch Aktien verkaufen (Runde 18)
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
-- Letzter Kursbalken, gegen den der Stop einer Position geprüft wurde (Stop über alle Kerzen seit dieser Prüfung)
CREATE TABLE IF NOT EXISTS autopilot_checked (
    profile TEXT NOT NULL,
    position_id INTEGER NOT NULL,
    bar_date TEXT NOT NULL,
    PRIMARY KEY (profile, position_id)
);
"""


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def enabled(prof: dict) -> bool:
    return bool(prof.get("autopilot"))


def enable(conn: sqlite3.Connection, name: str, on: bool = True) -> dict:
    """Verwaltung an/aus. Beim Einschalten gelten die getesteten Grundeinstellungen: keine Shorts
    (Runde 11: Verlust je Trade), Marktampel aus, kein festes Verkaufsziel und kein Trailing (Runde 4 und 8:
    schlechter)."""
    if on:
        return portfolio.update_profile(conn, name, autopilot=1, allow_short=0, market_light=0, sell_target_r=0,
                                        trail_from_r=0, tp_trail_r=0)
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
    """(Journal-Grund, Regelstand) zu einem Verkaufsgrund aus exits/scanner."""
    t = (text or "").lower()
    if t.startswith("stop"):
        return "Stop erreicht", "stop"
    if "zeitstop" in t:
        return "Zeit abgelaufen", "verkaufen"
    if "ziel" in t:
        return "Ziel erreicht", "verkaufen"
    return "Eigene Regel ausgelöst", "verkaufen"


def _journal(grund: str, notiz: str) -> dict:
    return {"grund": grund, "gefuehl": "ruhig", "plan": 1, "notiz": "Claude-Verwaltung (Papier): " + notiz}


def fill_orders(conn: sqlite3.Connection, name: str, today: date | None = None, log=print) -> list[dict]:
    """Schritt 1: offene Aufträge mit dem ersten Kursbalken nach der Entscheidung ausführen."""
    from .web import extras
    ensure(conn)
    today = today or date.today()
    done = []
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM autopilot_orders WHERE profile=? AND status='offen' ORDER BY CASE action WHEN 'verkauf' THEN 0 WHEN 'kern' THEN 1 ELSE 2 END, id", (name,))]
    # erst verkaufen (macht Cash und Plätze frei), dann Kern, dann Aktien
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
            if o["action"] == "kern":
                amount = min(float(o["shares"]), float(portfolio.get_profile(conn, name)["cash"]) - 1.0)
                if amount < MIN_CORE_ORDER:
                    _close(conn, o["id"], "verfallen", "zu wenig Cash", day)
                    continue
                shares = round(amount / (opn * fx), 4)
                portfolio.buy(conn, name, o["ticker"], shares, opn, side="long", instrument="etf", horizon="mittel",
                              setup="kern", stop=None, currency=universe_currency(conn, o["ticker"]), fx=fx, on=day,
                              commit=False, journal=_journal(GRUND_KERN, f"{o['reason']}. {_de(amount)} € in den Welt-ETF, "
                                                                         f"zur Eröffnung am {day} zu {_de(opn)}."))
                _close(conn, o["id"], "ausgefuehrt", f"{_de(amount)} € zu {_de(opn)}", day)
                done.append({"ticker": o["ticker"], "action": "kern", "price": opn, "amount": amount})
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
            _set_checked(conn, name, pos["id"], day)   # Kauftag: Stop wird gleich hier geprüft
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


def _checked(conn, name: str, position_id: int) -> str | None:
    r = conn.execute("SELECT bar_date FROM autopilot_checked WHERE profile=? AND position_id=?",
                     (name, position_id)).fetchone()
    return r["bar_date"] if r else None


def _set_checked(conn, name: str, position_id: int, day: str) -> None:
    from . import sql
    sql.upsert(conn, "autopilot_checked", (name, position_id, day), ("profile", "position_id", "bar_date"))


def stop_scan(df: pd.DataFrame, stop: float, side: str = "long") -> tuple[str, float] | None:
    """Erste Kerze in df, die den Stop erreicht, mit Ausführung wie im Backtest (backtest.simulate): zum Stop,
    bei einer Kurslücke darüber hinaus zur Eröffnung."""
    for ts, bar in df.iterrows():
        if side == "long" and float(bar["Low"]) <= stop:
            return ts.strftime("%Y-%m-%d"), min(stop, float(bar["Open"]))
        if side == "short" and float(bar["High"]) >= stop:
            return ts.strftime("%Y-%m-%d"), max(stop, float(bar["Open"]))
    return None


def check_stops(conn: sqlite3.Connection, name: str) -> list[dict]:
    """Stop gegen alle Kerzen seit der letzten Prüfung (fiel ein Tageslauf aus oder kamen mehrere Kurstage auf
    einmal, wurde früher nur die letzte Kerze geprüft). Ohne gespeicherte Prüfung: nur die letzte Kerze, denn der
    heutige Stop kann nachgezogen sein und galt für ältere Kerzen noch nicht."""
    ensure(conn)
    out = []
    for p in portfolio.open_positions(conn, name):
        if p.get("stop") is None:
            continue
        df = data.load_prices(conn, p["ticker"], p["entry_date"])
        df = df[df.index >= pd.Timestamp(p["entry_date"])]
        if df.empty:
            continue
        last_ck = _checked(conn, name, p["id"])
        bars = df[df.index > pd.Timestamp(last_ck)] if last_ck else df.iloc[-1:]
        hit = stop_scan(bars, float(p["stop"]), p["side"])
        if hit:
            day, fill = hit
            fx = data.fx_rate(conn, p["currency"])
            why = f"Stop bei {_de(p['stop'])} am {day} erreicht" + (
                f" (Kurslücke: Eröffnung {_de(fill)})" if abs(fill - float(p["stop"])) > 1e-9 else "")
            _stop_out(conn, name, p, fill, fx, day, why)
            out.append({"ticker": p["ticker"], "action": "verkauf", "price": fill, "reason": why})
        _set_checked(conn, name, p["id"], df.index[-1].strftime("%Y-%m-%d"))
    conn.commit()
    return out


def check_exits(conn: sqlite3.Connection, name: str, log=print) -> list[dict]:
    """Schritt 2: Stop gerissen = sofort verkaufen; andere Verkaufsgründe = Auftrag zur nächsten Eröffnung.
    Läuft vor dem normalen Positions-Check des Tageslaufs, damit der Stop nicht vorher nachgezogen wird."""
    from . import scanner
    ensure(conn)
    out = check_stops(conn, name)
    pending = {r[0] for r in conn.execute(
        "SELECT position_id FROM autopilot_orders WHERE profile=? AND status='offen' AND action='verkauf'", (name,))}
    for c in scanner.check(conn, name, apply_stops=False):
        p = c.position
        # Den Stop prüft nur check_stops, Kerze für Kerze. Hier käme er ein zweites Mal gegen die letzte Kerze, auch wenn
        # er erst nach ihr nachgezogen wurde (Lauf ohne neue Kerze: Wochenende, Feiertag, von Hand).
        sell = next((a for a in c.actions if a.action in ("verkaufen", "teilverkauf")
                     and not a.reason.lower().startswith("stop")), None)
        if not sell or p["id"] in pending or p.get("stop") is None:
            continue
        df = data.load_prices(conn, p["ticker"], p["entry_date"])
        if df.empty:
            continue
        day = df.index[-1].strftime("%Y-%m-%d")
        shares = p["shares"] / 2 if sell.action == "teilverkauf" else p["shares"]
        conn.execute("INSERT INTO autopilot_orders (profile, ticker, action, created, bar_date, shares, position_id, "
                     "reason) VALUES (?,?,?,?,?,?,?,?)",
                     (name, p["ticker"], "verkauf", datetime.now().isoformat(timespec="seconds"), day, shares,
                      p["id"], sell.reason))
        out.append({"ticker": p["ticker"], "action": "verkauf_geplant", "reason": sell.reason})
    conn.commit()
    return out


def eligible(c: dict) -> bool:
    """Nur Signale, die die App selbst als kaufbar markiert, Long, ohne News-Veto und ohne Warnhinweis.

    Ausnahme: der Hinweis aus Runde 34 (`market_hint`). Welche Märkte das Papier-Profil kauft, bleibt auf dem Stand
    vom 13. 12. 2026 (markets.auswahl), damit sein laufender Test nicht mitten im Lauf andere Aktien bekommt."""
    warnings = [w for w in c.get("warnings") or [] if w != c.get("market_hint")]
    return bool(c.get("sizing_ok")) and c.get("side") == "long" and not c.get("news_veto") \
        and not warnings and (c.get("shares") or 0) > 0 and c.get("entry_max") and c.get("stop")


NET_TIMEOUT = 60.0   # Sekunden für News und Termine aller Kandidaten zusammen


def _news_raw(ticker: str) -> list:
    import yfinance as yf
    return yf.Ticker(ticker).news or []


def _calendar_raw(ticker: str):
    import yfinance as yf
    return yf.Ticker(ticker).calendar


def _fetch_all(fn, tickers: list[str], timeout: float) -> tuple[dict, set]:
    """Netzabrufe parallel mit gemeinsamem Zeitlimit. Nur das Laden läuft im Thread; gespeichert wird danach mit
    der Verbindung des Tageslaufs (SQLite-Verbindungen gehören einem Thread)."""
    import concurrent.futures as cf
    import time
    out, failed = {}, set()
    if not tickers:
        return out, failed
    ex = cf.ThreadPoolExecutor(max_workers=min(4, len(tickers)))
    futs = {tk: ex.submit(fn, tk) for tk in tickers}
    end = time.monotonic() + timeout
    for tk, fu in futs.items():
        try:
            out[tk] = fu.result(timeout=max(0.0, end - time.monotonic()))
        except Exception:  # noqa: BLE001  (Zeitlimit oder Netzfehler)
            failed.add(tk)
    ex.shutdown(wait=False, cancel_futures=True)
    return out, failed


def _store_news(conn, ticker: str, raw: list) -> list[dict]:
    """Wie news.fetch_news, nur mit schon geladenen Rohdaten."""
    from datetime import timezone
    from . import news, sql
    items = [x for x in (news._parse_yf_item(i) for i in raw) if x]
    seen = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for it in items:
        ev, d, st = news.classify(it["title"])
        sql.insert_ignore(
            conn, "news", (ticker, it["uid"], it["published"], seen, it["source"], it["title"], it["url"], ev, d, st),
            ("ticker", "uid", "published", "seen", "source", "title", "url", "event", "direction", "strength"))
    conn.commit()
    return news.recent(conn, ticker)


def _store_earnings(conn, ticker: str, cal) -> None:
    """Wie news.fetch_earnings_date, nur mit schon geladenem Kalender."""
    from . import sql
    dates = []
    if isinstance(cal, dict):
        dates = cal.get("Earnings Date") or []
    elif isinstance(cal, pd.DataFrame) and "Earnings Date" in cal.index:
        dates = list(cal.loc["Earnings Date"].values)
    future = sorted(d for d in (pd.Timestamp(x).date() for x in dates if x is not None) if d >= date.today())
    if future:
        sql.upsert(conn, "events", (ticker, "earnings", future[0].isoformat(), ""))
        sql.upsert(conn, "app_state", (f"earn:{ticker}", date.today().isoformat()))
    conn.commit()


def vet_candidates(conn: sqlite3.Connection, name: str, cands: list[dict], timeout: float = NET_TIMEOUT,
                   log=print) -> list[dict]:
    """Vor dem Anlegen der Kaufaufträge: News (Veto) und Termin der Quartalszahlen nur für die Kandidaten laden,
    für die Aufträge entstehen würden. Der Tageslauf lädt News sonst nicht für Signale und Termine erst nach dem
    Scan; am ersten Signaltag fehlten dann Veto, halbe Größe und Sperre (scanner.build_candidate / scan).
    Fehler oder Zeitlimit beim News-Laden = kein Veto, aber Hinweis in der Notiz des Auftrags."""
    from . import config, news
    ensure(conn)
    held = {p["ticker"] for p in portfolio.open_positions(conn, name)}
    pending = {r[0] for r in conn.execute(
        "SELECT ticker FROM autopilot_orders WHERE profile=? AND status='offen'", (name,))}
    todo = list(dict.fromkeys(c["ticker"] for c in cands if eligible(c) and c["ticker"] not in held | pending))
    if not todo:
        return cands
    raw_news, news_failed = _fetch_all(_news_raw, todo, timeout)
    raw_cal, cal_failed = _fetch_all(_calendar_raw, todo, timeout)
    s = config.settings()
    out = []
    for c in cands:
        tk = c["ticker"]
        if tk not in todo:
            out.append(c)
            continue
        c = {**c, "reasons": list(c.get("reasons") or [])}
        hints = []
        if tk in news_failed:
            hints.append("News nicht geladen (Fehler oder Zeitlimit): kein News-Veto geprüft")
        else:
            try:
                veto, text = news.assess(_store_news(conn, tk, raw_news.get(tk) or []), c.get("side") or "long")
                c["news"] = text
                if veto:
                    c["news_veto"] = True
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                hints.append("News nicht ausgewertet: kein News-Veto geprüft")
        if tk in cal_failed:
            hints.append("Termin der Quartalszahlen nicht geladen")
        else:
            try:
                _store_earnings(conn, tk, raw_cal.get(tk))
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                hints.append("Termin der Quartalszahlen nicht ausgewertet")
        hz = c.get("horizon") or "mittel"
        earnings = news.earnings_within(conn, tk, config.horizon(hz)["max_days"])
        near = news.earnings_within(conn, tk, int(s.get("earnings_half_days", 10))) if earnings else None
        c["earnings"] = earnings
        if hz == "kurz" and news.earnings_within(conn, tk, 7):
            c["sizing_ok"], c["sizing_note"] = False, "Quartalszahlen in den nächsten 7 Tagen (Kurz-Horizont: kein Einstieg)"
        elif near and hz != "kurz" and not any("halbe Größe" in r and "Quartalszahlen" in r for r in c["reasons"]):
            half = int((c.get("shares") or 0) // 2)
            ratio = half / c["shares"] if c.get("shares") else 0
            c["shares"] = half
            for key in ("position_eur", "risk_eur"):
                if c.get(key) is not None:
                    c[key] = round(float(c[key]) * ratio, 2)
            c["reasons"].append(f"Quartalszahlen am {near} (bald): halbe Größe")
            c["sizing_note"] = "; ".join(x for x in (c.get("sizing_note"), "Quartalszahlen bald: halbe Größe") if x)
            if half <= 0:
                c["sizing_ok"] = False
        if hints:
            c["autopilot_hint"] = "; ".join(hints)
        out.append(c)
    return out


def queue_buys(conn: sqlite3.Connection, name: str, cands: list[dict], log=print) -> list[dict]:
    """Schritt 3: Kaufaufträge für die nächste Eröffnung. Reihenfolge und Größe wie im Scan."""
    ensure(conn)
    held = {p["ticker"] for p in portfolio.open_positions(conn, name)}
    pending = {r[0] for r in conn.execute(
        "SELECT ticker FROM autopilot_orders WHERE profile=? AND status='offen'", (name,))}
    out = []
    budget = screener_budget(conn, name)
    for c in cands:
        if not eligible(c) or c["ticker"] in held | pending:
            continue
        need = float(c.get("position_eur") or 0) + 1.0
        if budget is not None and need > budget:
            continue   # passt nicht mehr unter die Screener-Grenze
        if budget is not None:
            budget -= need
        note = (f"Signal {c.get('setup_text') or c['setup']} vom {c.get('bar_date')}, Höchstkurs "
                f"{_de(c['entry_max'])}, Größe nach App-Regel ({_de(c.get('position_eur') or 0, 0)} €"
                + (f", {c['sizing_note']}" if c.get("sizing_note") else "") + ")."
                + (f" Hinweis: {c['autopilot_hint']}." if c.get("autopilot_hint") else ""))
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


# ------------------------------------------------------------------ Kern und Screener

def _state(conn: sqlite3.Connection, name: str) -> tuple[dict, dict, float]:
    from .web import kernplan, stock
    prof = portfolio.get_profile(conn, name)
    now = kernplan.current_state(conn, prof, stock.plans_payload(conn, name))
    cap = float(kernplan.load_settings(conn, name)["max_pct"])
    return prof, now, cap


def _pending_sum(conn, name: str, action: str) -> float:
    if action == "kern":
        q = "SELECT COALESCE(SUM(shares),0) FROM autopilot_orders WHERE profile=? AND status='offen' AND action='kern'"
    else:
        q = ("SELECT COALESCE(SUM(shares*entry_max),0) FROM autopilot_orders WHERE profile=? AND status='offen' "
             "AND action='kauf'")
    return float(conn.execute(q, (name,)).fetchone()[0] or 0)


def screener_budget(conn: sqlite3.Connection, name: str) -> float | None:
    """Wie viel Euro an Aktien noch unter die Screener-Grenze passen (Kern-Aufträge schon abgezogen).
    Offene Kaufaufträge zählen mit Höchstkurs × Stück."""
    try:
        prof, now, cap = _state(conn, name)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return None
    stocks = now["screener"] - float(prof["cash"])
    return now["total"] * cap / 100 - stocks - _pending_buys_eur(conn, name)


def _pending_buys_eur(conn, name: str) -> float:
    tot = 0.0
    for r in conn.execute("SELECT ticker, shares, entry_max FROM autopilot_orders WHERE profile=? AND status='offen' "
                          "AND action='kauf'", (name,)):
        try:
            tot += float(r[1]) * float(r[2]) * data.fx_rate(conn, universe_currency(conn, r[0]))
        except Exception:  # noqa: BLE001
            continue
    return tot


def core_ticker(conn: sqlite3.Connection, name: str) -> str:
    for p in portfolio.open_positions(conn, name):
        if rules.is_fund(p["instrument"]) and p["side"] == "long" and p.get("stop") is None:
            return p["ticker"]
    return CORE_DEFAULT


def rebalance(conn: sqlite3.Connection, name: str, log=print) -> list[dict]:
    """Schritt 0: Screener-Teil auf die eigene Grenze bringen. Erst Cash in den Kern (keine Steuer),
    bei mehr als 5 Punkten darüber auch die Aktie mit dem größten Gewinn verkaufen."""
    ensure(conn)
    prof, now, cap = _state(conn, name)
    if not now["total"] or now["screener_pct"] is None:
        return []
    out = []
    target = now["total"] * cap / 100
    cash = float(prof["cash"]) - _pending_sum(conn, name, "kern") - _pending_buys_eur(conn, name)
    stocks = now["screener"] - float(prof["cash"])
    keep = max(0.0, target - stocks)                 # so viel Cash darf im Screener bleiben
    move = cash - keep
    if move >= MIN_CORE_ORDER:
        tk = core_ticker(conn, name)
        df = data.load_prices(conn, tk)
        if not df.empty:
            day = df.index[-1].strftime("%Y-%m-%d")
            reason = (f"Screener bei {_de(now['screener_pct'], 1)} %, Grenze {_de(cap, 0)} %: Cash in den Kern")
            conn.execute("INSERT INTO autopilot_orders (profile, ticker, action, created, bar_date, shares, reason) "
                         "VALUES (?,?,?,?,?,?,?)", (name, tk, "kern", datetime.now().isoformat(timespec="seconds"),
                                                     day, round(move, 2), reason))
            out.append({"ticker": tk, "action": "kern_geplant", "reason": reason})
    # Notbremse: auch ohne Cash noch mehr als 5 Punkte über der Grenze
    pct_stocks = stocks / now["total"] * 100
    pending_sell = {r[0] for r in conn.execute(
        "SELECT position_id FROM autopilot_orders WHERE profile=? AND status='offen' AND action='verkauf'", (name,))}
    if pct_stocks > cap + HARD_BRAKE and not pending_sell:
        best, gain = None, None
        for p in portfolio.open_positions(conn, name):
            if p["instrument"] != "aktie" or p["side"] != "long":
                continue
            df = data.load_prices(conn, p["ticker"])
            if df.empty:
                continue
            g = float(df["Close"].iloc[-1]) / float(p["entry_price"]) - 1
            if gain is None or g > gain:
                best, gain, day = p, g, df.index[-1].strftime("%Y-%m-%d")
        if best:
            reason = (f"Screener-Aktien bei {_de(pct_stocks, 1)} %, mehr als {HARD_BRAKE:.0f} Punkte über der Grenze "
                      f"von {_de(cap, 0)} %: umschichten in den Kern (größter Gewinn zuerst)")
            conn.execute("INSERT INTO autopilot_orders (profile, ticker, action, created, bar_date, shares, "
                         "position_id, reason) VALUES (?,?,?,?,?,?,?,?)",
                         (name, best["ticker"], "verkauf", datetime.now().isoformat(timespec="seconds"), day,
                          best["shares"], best["id"], reason))
            out.append({"ticker": best["ticker"], "action": "verkauf_geplant", "reason": reason})
    conn.commit()
    return out
