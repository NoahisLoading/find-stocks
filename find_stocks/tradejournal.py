"""Trade-Journal: Grund, Gefühl und Notiz zu jedem Kauf und Verkauf, dazu die Auswertung.

Die Notizen hängen an der Zeile in `trades` (Spalten j_*). Beim Eintragen prüft das Journal außerdem
selbst, ob ein Trade von den eigenen Regeln abweicht (Kauf trotz Limit-Hinweis, über dem Höchstkurs des
Signals, Verkauf unter dem Stop, Verkauf, ohne dass eine eigene Regel ausgelöst war). Dazu kommt die eigene Angabe
"nach Plan: ja/nein".

Ausgewertet werden abgeschlossene Positionen (Kauf plus alle Verkäufe derselben Position), Ergebnis in
Prozent vom Einsatz nach Gebühren und vor Steuer: die Steuer hängt vom Freibetrag ab und sagt nichts
darüber, ob die Entscheidung gut war.
"""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import date

KAUF_GRUENDE = ["Signal der App", "Eigene Analyse", "News / Ereignis", "Tipp / Empfehlung", "Bauchgefühl",
                "Langfristig (Kern, Sparplan)"]
VERKAUF_GRUENDE = ["Stop erreicht", "Ziel erreicht", "Eigene Regel ausgelöst", "Zeit abgelaufen", "Gewinn sichern",
                   "Angst / Nervosität", "News / Ereignis", "These hat sich geändert", "Geld gebraucht", "Sonstiges"]
GEFUEHLE = ["ruhig", "zuversichtlich", "unsicher", "aufgeregt / FOMO", "ängstlich", "ungeduldig", "frustriert"]

SETUP_LABEL = {
    "momentum_trend": "Momentum-Trend", "pullback": "Rücksetzer", "breakout": "Ausbruch 52W-Hoch",
    "insider_cluster": "Insider-Käufe", "momentum_down": "Momentum short", "dtc_short": "Days-to-Cover short",
    "rebound_fail": "Gescheiterte Erholung", "breakdown": "Bruch 20-Tage-Tief", "manuell": "ohne Signal",
}
OHNE = "ohne Angabe"
# Ältere Einträge: Grund hieß früher anders (die App meldet heute nur, dass eine eigene Regel ausgelöst ist)
GRUND_ALIAS = {"Empfehlung der App": "Eigene Regel ausgelöst"}
FLAG_ALIAS = {"Verkauft, obwohl die App „halten“ sagte": "Verkauft, ohne dass eine deiner Regeln ausgelöst war"}


def alias(grund: str | None) -> str | None:
    return GRUND_ALIAS.get(grund, grund)
MIN_N = 3   # erst ab so vielen Trades je Gruppe eine Erkenntnis formulieren

FIELDS = ("grund", "gefuehl", "notiz", "plan")


def _clean(j: dict | None) -> dict:
    """Eingaben aus Formular oder Terminal vereinheitlichen; leere Felder bleiben None."""
    j = j or {}
    out = {}
    for k in ("grund", "gefuehl", "notiz"):
        v = j.get(k)
        out[k] = str(v).strip()[:1000] if v not in (None, "") and str(v).strip() else None
    p = j.get("plan")
    if isinstance(p, str):
        p = {"ja": 1, "1": 1, "true": 1, "nein": 0, "0": 0, "false": 0}.get(p.strip().lower())
    out["plan"] = None if p is None else (1 if p else 0)
    return out


def save(conn: sqlite3.Connection, trade_id: int, journal: dict | None = None, *, empfehlung: str | None = None,
         flags: list[str] | None = None, commit: bool = True) -> None:
    """Journal-Felder an einen Trade hängen. `flags` (automatisch erkannte Abweichungen) nur beim Eintragen setzen."""
    j = _clean(journal)
    sets, vals = ["j_grund=?", "j_gefuehl=?", "j_notiz=?", "j_plan=?"], [j["grund"], j["gefuehl"], j["notiz"], j["plan"]]
    if empfehlung is not None:
        sets.append("j_empfehlung=?")
        vals.append(empfehlung)
    if flags is not None:
        sets.append("j_abweichung=?")
        vals.append(json.dumps(flags, ensure_ascii=False) if flags else None)
    conn.execute(f"UPDATE trades SET {', '.join(sets)} WHERE id=?", (*vals, trade_id))
    if commit:
        conn.commit()


def update_note(conn: sqlite3.Connection, profile: str, trade_id: int, journal: dict) -> dict:
    """Notiz später ergänzen oder ändern. Automatisch erkannte Abweichungen bleiben stehen."""
    row = conn.execute("SELECT * FROM trades WHERE id=? AND profile=?", (trade_id, profile)).fetchone()
    if not row:
        raise ValueError(f"Trade {trade_id} gibt es im Profil {profile} nicht")
    # Nicht mitgeschickte Felder behalten (Terminal: nur --notiz ändert nur die Notiz)
    merged = {k: (journal[k] if k in journal else row[f"j_{k}"]) for k in FIELDS}
    save(conn, trade_id, merged)
    return entry(conn, trade_id)


# ---------------- Regelabweichungen beim Eintragen ----------------

def buy_flags(*, side: str, price: float, stop: float | None, entry_max: float | None = None,
              confirmed_warnings: list[str] | None = None, instrument: str = "aktie",
              horizon: str = "") -> list[str]:
    """Abweichungen beim Kauf. Preise in derselben Währung wie `price`."""
    out = []
    for w in confirmed_warnings or []:
        out.append(f"Kauf trotz Hinweis: {w}")
    if entry_max and price > 0:
        over = price > entry_max * 1.001 if side == "long" else price < entry_max * 0.999
        if over:
            out.append(f"{'Über' if side == 'long' else 'Unter'} dem Höchstkurs des Signals gekauft "
                       f"({price:.2f} statt höchstens {entry_max:.2f})".replace(".", ","))
    if stop is None and instrument == "aktie" and horizon not in ("lang", "kern"):
        out.append("Ohne Stop gekauft")
    return out


def sell_flags(pos: dict, price: float, empfehlung: str | None, grund: str | None) -> list[str]:
    """Abweichungen beim Verkauf. `price` in Handelswährung wie Stop und Einstieg der Position."""
    out = []
    stop, long = pos.get("stop"), pos.get("side", "long") == "long"
    if stop:
        below = price < stop * 0.99 if long else price > stop * 1.01
        if below:
            out.append(f"{'Unter' if long else 'Über'} dem Stop verkauft: Stop nicht rechtzeitig umgesetzt")
    if empfehlung == "halten" and grund not in ("Stop erreicht", "Ziel erreicht", "Zeit abgelaufen", "Geld gebraucht"):
        out.append("Verkauft, ohne dass eine deiner Regeln ausgelöst war")
    return out


# ---------------- Auswertung ----------------

def _flags(row) -> list[str]:
    try:
        flags = json.loads(row["j_abweichung"]) if row["j_abweichung"] else []
        return [FLAG_ALIAS.get(f, f) for f in flags]
    except (TypeError, ValueError):
        return []


def entry(conn: sqlite3.Connection, trade_id: int) -> dict:
    r = conn.execute("SELECT * FROM trades WHERE id=?", (trade_id,)).fetchone()
    return _entry(r)


def _entry(r) -> dict:
    return {"id": r["id"], "position_id": r["position_id"], "ticker": r["ticker"], "action": r["action"],
            "date": r["date"], "shares": r["shares"], "price": r["price"], "net_pnl": r["net_pnl"],
            "reason": r["reason"], "grund": alias(r["j_grund"]), "gefuehl": r["j_gefuehl"], "notiz": r["j_notiz"],
            "plan": r["j_plan"], "empfehlung": r["j_empfehlung"], "flags": _flags(r),
            "has_note": bool(r["j_grund"] or r["j_gefuehl"] or r["j_notiz"] or r["j_plan"] is not None)}


def round_trips(conn: sqlite3.Connection, profile: str) -> list[dict]:
    """Abgeschlossene Positionen mit Kauf-Notiz, Verkaufs-Notiz und Ergebnis nach Gebühren vor Steuer."""
    pos = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM positions WHERE profile=? AND open=0", (profile,))}
    by_pos: dict[int, list] = defaultdict(list)
    for r in conn.execute("SELECT * FROM trades WHERE profile=? AND position_id IS NOT NULL ORDER BY date, id",
                          (profile,)):
        if r["position_id"] in pos:
            by_pos[r["position_id"]].append(r)
    out = []
    for pid, rows in by_pos.items():
        p = pos[pid]
        buy = next((r for r in rows if r["action"] == "kauf"), None)
        sells = [r for r in rows if r["action"] == "verkauf"]
        if buy is None or not sells:
            continue
        invested = buy["shares"] * buy["price"] * (p.get("fx_entry") or 1.0)
        pnl = sum((s["net_pnl"] or 0) + (s["tax"] or 0) for s in sells)   # nach Gebühren, vor Steuer
        last = sells[-1]
        try:
            days = (date.fromisoformat(last["date"][:10]) - date.fromisoformat(p["entry_date"][:10])).days
        except ValueError:
            days = None
        flags = _flags(buy) + [f for s in sells for f in _flags(s)]
        plans = [x["j_plan"] for x in [buy, *sells] if x["j_plan"] is not None]
        sell_note = next((s for s in reversed(sells) if s["j_grund"] or s["j_gefuehl"]), last)
        out.append({
            "position_id": pid, "ticker": p["ticker"], "side": p["side"], "entry_date": p["entry_date"],
            "exit_date": last["date"], "days": days, "invested": round(invested, 2), "pnl": round(pnl, 2),
            "pct": round(pnl / invested * 100, 2) if invested else None, "win": pnl > 0,
            "setup": p.get("setup") or "manuell", "signal": SETUP_LABEL.get(p.get("setup") or "manuell", p.get("setup")),
            "kauf_grund": buy["j_grund"] or OHNE, "kauf_gefuehl": buy["j_gefuehl"] or OHNE,
            "verkauf_grund": alias(sell_note["j_grund"]) or OHNE, "verkauf_gefuehl": sell_note["j_gefuehl"] or OHNE,
            "flags": flags, "plan": (min(plans) if plans else None),
            "regel": "mit Abweichung" if flags or (plans and min(plans) == 0) else "ohne Abweichung",
            "kauf_notiz": buy["j_notiz"], "verkauf_notiz": sell_note["j_notiz"],
        })
    return sorted(out, key=lambda x: x["exit_date"], reverse=True)


def _stats(trips: list[dict]) -> dict:
    n = len(trips)
    if not n:
        return {"n": 0}
    wins = [t for t in trips if t["win"]]
    losses = [t for t in trips if not t["win"]]
    gw, gl = sum(t["pnl"] for t in wins), -sum(t["pnl"] for t in losses)
    avg = lambda xs, k: round(sum(x[k] for x in xs) / len(xs), 2) if xs else None  # noqa: E731
    days = [t for t in trips if t["days"] is not None]
    return {"n": n, "wins": len(wins), "win_rate": round(len(wins) / n * 100, 1),
            "avg_pct": avg(trips, "pct"), "sum_eur": round(sum(t["pnl"] for t in trips), 2),
            "avg_win_pct": avg(wins, "pct"), "avg_loss_pct": avg(losses, "pct"),
            "profit_factor": round(gw / gl, 2) if gl > 0 else None,
            "avg_days": round(sum(t["days"] for t in days) / len(days), 1) if days else None,
            "avg_days_win": avg([t for t in wins if t["days"] is not None], "days"),
            "avg_days_loss": avg([t for t in losses if t["days"] is not None], "days")}


GROUPS = [("kauf_grund", "Kaufgrund"), ("signal", "Signal"), ("kauf_gefuehl", "Gefühl beim Kauf"),
          ("verkauf_grund", "Verkaufsgrund"), ("verkauf_gefuehl", "Gefühl beim Verkauf"), ("regel", "Regeln")]


def _group(trips: list[dict], key: str) -> list[dict]:
    buckets: dict[str, list] = defaultdict(list)
    for t in trips:
        buckets[t[key]].append(t)
    rows = [{"name": k, **_stats(v)} for k, v in buckets.items()]
    return sorted(rows, key=lambda r: (r["name"] == OHNE, -r["n"], -(r["avg_pct"] or 0)))


def _de(v: float, d: int = 1, sign: bool = True) -> str:
    s = f"{v:+.{d}f}" if sign else f"{v:.{d}f}"
    return s.replace(".", ",").replace("-", "−")


def insights(trips: list[dict], groups: dict[str, list[dict]]) -> list[str]:
    """Kurze Sätze, was auffällt. Nur Gruppen mit mindestens MIN_N Trades, sonst ist es Zufall."""
    out = []
    if len(trips) < MIN_N:
        return out
    reg = {r["name"]: r for r in groups["regel"]}
    a, b = reg.get("ohne Abweichung"), reg.get("mit Abweichung")
    if a and b and a["n"] >= MIN_N and b["n"] >= MIN_N:
        out.append(f"Ohne Regel-Abweichung: Ø {_de(a['avg_pct'])} % je Trade ({a['win_rate']:.0f} % Treffer, n={a['n']}). "
                   f"Mit Abweichung: Ø {_de(b['avg_pct'])} % ({b['win_rate']:.0f} % Treffer, n={b['n']}).")
    elif b and b["n"] >= MIN_N and b["avg_pct"] is not None and b["avg_pct"] < 0:
        out.append(f"Trades mit Regel-Abweichung kosten dich bisher Ø {_de(b['avg_pct'])} % je Trade (n={b['n']}).")
    for key, label in (("kauf_grund", "Kaufgrund"), ("signal", "Signal"), ("kauf_gefuehl", "Gefühl beim Kauf"),
                       ("verkauf_grund", "Verkaufsgrund")):
        rows = [r for r in groups[key] if r["n"] >= MIN_N and r["name"] != OHNE and r["avg_pct"] is not None]
        if len(rows) < 2:
            continue
        best, worst = max(rows, key=lambda r: r["avg_pct"]), min(rows, key=lambda r: r["avg_pct"])
        if best["avg_pct"] - worst["avg_pct"] >= 1.0:
            out.append(f"{label}: am besten „{best['name']}“ mit Ø {_de(best['avg_pct'])} % (n={best['n']}), "
                       f"am schwächsten „{worst['name']}“ mit Ø {_de(worst['avg_pct'])} % (n={worst['n']}).")
    s = _stats(trips)
    if s.get("avg_days_win") is not None and s.get("avg_days_loss") is not None and s["wins"] >= MIN_N \
            and s["n"] - s["wins"] >= MIN_N and s["avg_days_loss"] > 1.5 * max(s["avg_days_win"], 1):
        out.append(f"Verlierer hältst du im Schnitt {s['avg_days_loss']:.0f} Tage, Gewinner nur {s['avg_days_win']:.0f}. "
                   "Das ist das typische Muster „Gewinne zu früh, Verluste zu spät“.")
    early = [t for t in trips if any("halten" in f or "Regeln ausgelöst" in f for f in t["flags"])]
    if len(early) >= MIN_N:
        out.append(f"{len(early)}× verkauft, ohne dass eine deiner Regeln ausgelöst war, Ø {_de(_stats(early)['avg_pct'])} % je Trade.")
    late = [t for t in trips if any("Stop nicht rechtzeitig" in f for f in t["flags"])]
    if late:
        out.append(f"{len(late)}× erst unter dem Stop verkauft. Der Stop gehört als Order zum Broker, "
                   "dann passiert das nicht.")
    return out


def payload(conn: sqlite3.Connection, profile: str, limit: int = 40) -> dict:
    trips = round_trips(conn, profile)
    groups = {k: _group(trips, k) for k, _ in GROUPS}
    rows = conn.execute("SELECT * FROM trades WHERE profile=? AND action IN ('kauf','verkauf') ORDER BY date DESC, id DESC",
                        (profile,)).fetchall()
    entries = [_entry(r) for r in rows]
    return {
        "choices": {"kauf": KAUF_GRUENDE, "verkauf": VERKAUF_GRUENDE, "gefuehl": GEFUEHLE},
        "summary": _stats(trips),
        "groups": [{"key": k, "label": lbl, "rows": groups[k]} for k, lbl in GROUPS],
        "insights": insights(trips, groups),
        "trips": trips[:limit],
        "entries": entries[:limit],
        "missing": sum(1 for e in entries if not e["has_note"]),
        "flagged": sum(1 for e in entries if e["flags"]),
        "min_n": MIN_N,
    }


def buy_note(conn: sqlite3.Connection, position_id: int) -> dict | None:
    """Journal des Kaufs einer offenen Position, um die eigene These wieder vor Augen zu haben."""
    r = conn.execute("SELECT * FROM trades WHERE position_id=? AND action='kauf' ORDER BY id LIMIT 1",
                     (position_id,)).fetchone()
    return _entry(r) if r else None
