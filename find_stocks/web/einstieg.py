"""Einstiegs-Check: Ist der Kurs gerade ein guter Einstieg nach der eigenen Regel, oder nicht?

Nur was belegt ist: die Standardregel (Composite-Rang im obersten Zehntel, Kurs über MA200, Mindestpreis und
-umsatz) und die Ausführungsregel aus dem Backtest (Kauf zur Eröffnung nur, wenn der Kurs höchstens 0,5 ATR über
dem Signal-Schluss liegt; darüber gab es im Backtest keinen Trade). Kein zweiter Kauf derselben Aktie (Runde 20:
Nachkaufen schadet). Alles andere (Ampel, Analysten, News) bleibt Erklärung, nicht Teil des Urteils.
"""
from __future__ import annotations

import sqlite3

import numpy as np

from .. import config, portfolio, scanner, universe
from .. import markets as markets_mod

GOOD, LIMIT, EXPENSIVE, NONE, HELD, INVALID = "gut", "limit", "zu_teuer", "kein_signal", "im_depot", "hinfaellig"
COLOR = {GOOD: "green", LIMIT: "green", EXPENSIVE: "orange", NONE: "grey", HELD: "grey", INVALID: "red"}


def _de(v: float, d: int = 2) -> str:
    return f"{v:,.{d}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def judge_signal(price: float, limit: float, max_px: float, stop: float, side: str = "long") -> tuple[str, str, str]:
    """(Status, Überschrift, Text) für einen Kurs gegen Limit, Grenze und Stop eines Signals."""
    s = 1 if side == "long" else -1
    if s * (price - stop) <= 0:
        return (INVALID, "Signal hinfällig",
                (f"Der Kurs {_de(price)} liegt schon am Stop {_de(stop)}. Die Regel des Signals gilt nicht mehr."))
    gap = f"{float(config.settings().get('entry', {}).get('max_gap_atr', 0.5)):g}".replace(".", ",")
    if s * (price - limit) <= 0:
        return (GOOD, "Kurs im Rahmen der Regel",
                (f"Kurs {_de(price)} liegt nicht über dem Limit {_de(limit)}"
                 + (f" (Signal-Schluss + {gap} ATR)" if abs(limit - max_px) < 1e-9 else "")
                 + ". Im Backtest wurde bei einer Eröffnung bis zu diesem Kurs gekauft."))
    if s * (price - max_px) <= 0:
        return (LIMIT, "Einstieg noch im Rahmen",
                (f"Kurs {_de(price)} liegt zwischen Limit {_de(limit)} und Grenze {_de(max_px)}. Im Backtest wurde hier "
                f"noch gekauft, darüber nicht."))
    return (EXPENSIVE, "Kurs über der Grenze der Regel",
            (f"Kurs {_de(price)} liegt über der Grenze {_de(max_px)} (Signal-Schluss + {gap} ATR). Im Backtest gab es "
            f"bei einer Eröffnung darüber keinen Kauf. Morgen nach dem Tageslauf neu prüfen."))


def rule_checks(close: float, ma200: float | None, rank: float | None, turnover_eur: float | None) -> list[dict]:
    s = config.settings()
    need = float(s.get("entry_rank", 0.90))
    min_px, min_turn = float(s.get("min_price", 2.0)), float(s.get("min_avg_turnover_eur", 0))
    out = [{"label": "Composite-Rang im obersten Zehntel", "ok": rank is not None and rank >= need,
            "value": f"{rank * 100:.0f} % (nötig {need * 100:.0f} %)" if rank is not None else "kein Rang"},
           {"label": "Kurs über 200-Tage-Linie", "ok": ma200 is not None and close > ma200,
            "value": f"{(close / ma200 - 1) * 100:+.1f} %".replace(".", ",") if ma200 else "zu wenig Kurse"},
           {"label": "Mindestpreis", "ok": close >= min_px, "value": _de(close)}]
    if min_turn:
        out.append({"label": "Genug Handelsumsatz", "ok": turnover_eur is not None and turnover_eur >= min_turn,
                    "value": f"{_de(turnover_eur / 1e6, 1)} Mio. € am Tag" if turnover_eur else "?"})
    return out


def payload(conn: sqlite3.Connection, profile: str, ticker: str, scan: dict | None, quote: dict | None) -> dict:
    sec = universe.ensure_security(conn, ticker)
    tk = sec["ticker"]
    base = {"ticker": tk, "currency": sec["currency"]}
    held = [p for p in portfolio.open_positions(conn, profile) if p["ticker"] == tk] if profile else []
    if held:
        return {**base, "status": HELD, "color": COLOR[HELD], "title": "Schon im Depot",
                "text": "Die Regel kennt keinen zweiten Kauf: Nachkaufen und Aufstocken waren im Test schlechter als einmal "
                        "kaufen (Runde 20). Den Stand deiner Regeln zeigt die Position im Depot.", "checks": []}
    sig = next((c for c in (scan or {}).get("cands", []) if c.get("ticker") == tk and c.get("side") == "long"), None)
    live = quote.get("last") if quote else None
    if sig and sig.get("entry_limit") and sig.get("entry_max"):
        px = float(live) if live is not None else float(sig["price"])
        st, title, text = judge_signal(px, float(sig["entry_limit"]), float(sig["entry_max"]), float(sig["stop"]))
        return {**base, "status": st, "color": COLOR[st], "title": title, "text": text, "price": px,
                "price_time": quote.get("time") if quote else None, "live": live is not None,
                "limit": sig["entry_limit"], "max": sig["entry_max"], "stop": sig["stop"],
                "signal": sig.get("setup_text"), "market_evidence": sig.get("market_evidence"), "checks": []}
    # Kein Signal heute: zeigen, welche Bedingung der Regel fehlt
    ctx = scanner.last_context(conn, markets_mod.signal_keys()) or scanner.build_context(conn, markets_mod.signal_keys())
    got = ctx.loaded.get(tk) if ctx else None
    if not got:
        return {**base, "status": NONE, "color": COLOR[NONE], "title": "Kein Kaufsignal",
                "text": "Die Aktie ist nicht im Scan-Universum oder der Tageslauf fehlt noch. Ohne Signal kein Einstieg "
                        "nach der Regel.", "checks": []}
    _sec, _df, f = got
    last = f.iloc[-1]
    close = float(last["close"])
    ma200 = float(last["ma200"]) if np.isfinite(last["ma200"]) else None
    rank = ctx.panel.last(tk).get("comp")
    turn = float(last["turnover20"]) * markets_mod.approx_eur(markets_mod.currency_of(tk)) \
        if "turnover20" in f and np.isfinite(last["turnover20"]) else None
    checks = rule_checks(close, ma200, rank, turn)
    missing = [c["label"] for c in checks if not c["ok"]]
    if missing:
        text = "Nach der Regel jetzt kein Einstieg. Es fehlt: " + "; ".join(missing) + "."
    else:
        text = ("Die Regel ist erfüllt, aber die Aktie steht nicht in deiner Signalliste. Meist liegt das an "
                "Depot-, Sektor- oder Risikolimits oder einer Sperre (Übernahme-Muster, Datenproblem). "
                "Die Kaufprüfung beim Eintragen nennt den genauen Grund.")
    return {**base, "status": NONE, "color": COLOR[NONE], "title": "Kein Kaufsignal", "text": text,
            "price": close, "price_date": f.index[-1].strftime("%Y-%m-%d"), "checks": checks, "rule_ok": not missing}
