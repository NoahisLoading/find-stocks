"""Wochenbericht: jedes Profil (Testprofile und echtes Depot) gegen den Welt-ETF über denselben Zeitraum.

Für jedes Profil:
- Start = Tag, an dem das Profil angelegt wurde, Startwert = Startkapital des Profils.
- Wert heute = Cash + offene Positionen zum letzten Schlusskurs (wie die Depot-Übersicht der App).
- Welt-ETF: dasselbe Startkapital am Starttag (Schlusskurs) in den Vergleichs-ETF (`vergleich.etf`), mit Spread.
- Beste und schlechteste Position im Zeitraum: Ergebnis in Euro seit Start (Positionen, die schon vor dem Start im
  Depot lagen, ab dem Schlusskurs am Starttag; im Zeitraum verkaufte zählen mit).
- Woche: Veränderung gegenüber dem gespeicherten Stand von vor 7 Tagen (Tabelle weekly_history, jeder Tageslauf
  speichert einen Stand).

Einzahlungen (Tabelle deposits, z. B. vom PDF-Import) zählen nicht als Gewinn: im ETF-Vergleich werden sie erst
ab ihrem Datum angelegt, in der Woche von der Veränderung abgezogen. Grenze: Entnahmen und von Hand angepasstes
Startkapital ohne Eintrag in deposits werden nicht erkannt.
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from . import data, portfolio, vergleich

SCHEMA = """
CREATE TABLE IF NOT EXISTS weekly_history (
    date TEXT NOT NULL, profile TEXT NOT NULL, value REAL NOT NULL, etf_value REAL,
    PRIMARY KEY (date, profile)
);
"""


def _fx(conn: sqlite3.Connection, currency: str, on: pd.Timestamp | None, fallback: float) -> float:
    try:
        return data.fx_rate(conn, currency or "EUR", on)
    except RuntimeError:
        return fallback


def _close_asof(df: pd.DataFrame, day: pd.Timestamp) -> float | None:
    if df.empty:
        return None
    c = df["Close"].dropna()
    c = c[c.index <= day]
    return float(c.iloc[-1]) if len(c) else None


def _position_result(conn: sqlite3.Connection, pos: dict, start: pd.Timestamp) -> dict | None:
    """Ergebnis einer Position im Zeitraum ab `start` in Euro (vor Steuer, nach Gebühren). None, wenn sie im
    Zeitraum gar nicht im Depot war."""
    trs = [dict(r) for r in conn.execute("SELECT * FROM trades WHERE position_id=? ORDER BY date, id", (pos["id"],))]
    _split_adjust(conn, pos, trs)
    buys = [t for t in trs if t["action"] == "kauf"]
    sells = [t for t in trs if t["action"] == "verkauf"]
    if not buys:   # sehr alte Einträge ohne Kauf-Trade: aus der Position selbst
        buys = [{"shares": pos["shares"], "price": pos["entry_price"], "fee": pos["entry_fee"], "date": pos["entry_date"]}]
    bought = sum(t["shares"] for t in buys)
    sold_before = sum(t["shares"] for t in sells if pd.Timestamp(t["date"]) < start)
    held = bought - sold_before
    if held <= 1e-9:
        return None
    sign = 1 if pos["side"] == "long" else -1
    cur = pos.get("currency") or "EUR"
    fx_in = float(pos.get("fx_entry") or 1.0)
    entry_day = pd.Timestamp(buys[0]["date"])
    df = data.load_prices(conn, pos["ticker"], (min(start, entry_day) - timedelta(days=10)).date().isoformat())
    if entry_day >= start:
        ref = sum(t["shares"] * t["price"] for t in buys) / bought * fx_in
        fees_paid = sum(t["fee"] or 0 for t in buys)
    else:
        px = _close_asof(df, start)
        if px is None:
            px = float(pos["entry_price"])
        ref = px * _fx(conn, cur, start, fx_in)
        fees_paid = 0.0
    pnl = -fees_paid
    for t in sells:
        if pd.Timestamp(t["date"]) < start:
            continue
        out = t["price"] * _fx(conn, cur, pd.Timestamp(t["date"]), fx_in)
        pnl += sign * t["shares"] * (out - ref) - (t["fee"] or 0)
    left = held - sum(t["shares"] for t in sells if pd.Timestamp(t["date"]) >= start)
    if left > 1e-9:
        last = float(df["Close"].dropna().iloc[-1]) if not df.empty else float(pos["entry_price"])
        pnl += sign * left * (last * _fx(conn, cur, None, fx_in) - ref)
    base = held * ref
    name = conn.execute("SELECT name FROM securities WHERE ticker=?", (pos["ticker"],)).fetchone()
    return {"ticker": pos["ticker"], "name": (name["name"] if name and name["name"] else pos["ticker"]),
            "open": left > 1e-9, "pnl": pnl, "pct": pnl / base * 100 if base else None}


def _split_adjust(conn: sqlite3.Connection, pos: dict, trs: list[dict]) -> None:
    """Trades vor einem Split auf die Stückzahl danach umrechnen (die Position selbst ist schon umgestellt).
    Sonst rechnet der Bericht mit alter Stückzahl und altem Preis gegen den Kurs nach dem Split."""
    try:
        splits = conn.execute("SELECT day, value FROM corp_actions WHERE position_id=? AND kind='split'",
                              (pos["id"],)).fetchall()
    except sqlite3.OperationalError:   # Tabelle gibt es erst nach dem ersten Tageslauf
        return
    for day, ratio in splits:
        if not ratio or ratio <= 0:
            continue
        for t in trs:
            if t["date"] < day and t["action"] in ("kauf", "verkauf"):
                t["shares"] = t["shares"] * ratio
                t["price"] = t["price"] / ratio


def deposits(conn: sqlite3.Connection, profile: str) -> list[tuple[str, float]]:
    """Einzahlungen nach Anlage des Profils: (Datum, Betrag in Euro)."""
    return [(r["date"], float(r["amount"])) for r in
            conn.execute("SELECT date, amount FROM deposits WHERE profile=? ORDER BY date", (profile,))]


def _equity(conn: sqlite3.Connection, prof: dict) -> float:
    """Cash plus offene Positionen, gleiche Rechnung wie die Depot-Übersicht der App."""
    equity = float(prof["cash"])
    for p in portfolio.open_positions(conn, prof["name"]):
        if p["side"] != "long":
            equity += p["shares"] * p["entry_price"] * p["fx_entry"]
            continue
        df = data.load_prices(conn, p["ticker"], (date.today() - timedelta(days=30)).isoformat())
        px = float(df["Close"].dropna().iloc[-1]) if not df.empty else p["entry_price"]
        equity += p["shares"] * px * _fx(conn, p["currency"], None, p["fx_entry"])
    return equity


def build(conn: sqlite3.Connection, today: pd.Timestamp | None = None) -> dict:
    conn.executescript(SCHEMA)
    cfg = vergleich.settings()
    etf, segs = vergleich.etf_series(conn)
    etf_day = etf.index[-1] if not etf.empty else None
    today = today or pd.Timestamp(date.today())
    rows = []
    for prof in portfolio.list_profiles(conn):
        start = pd.Timestamp(str(prof["created"])[:10])
        capital = float(prof["capital"])     # enthält spätere Einzahlungen
        value = _equity(conn, prof)
        deps = [(d, a) for d, a in deposits(conn, prof["name"]) if pd.Timestamp(d) >= start]
        r = vergleich.ret_between(etf, start, etf_day) if etf_day is not None and etf_day >= start else None
        etf_value = None
        if r is not None:
            # Startkapital ab Start im ETF, jede Einzahlung erst ab ihrem Tag (mit Spread und Ordergebühr)
            flows = [(start, capital - sum(a for _, a in deps))] + [(pd.Timestamp(d), a) for d, a in deps]
            etf_value = 0.0
            for d, a in flows:
                rr = vergleich.ret_between(etf, d, etf_day) if d <= etf_day else 0.0
                etf_value += a * (1 + (rr or 0.0)) * (1 - cfg["spread_pct"] / 100) - cfg["kauf_gebuehr"]
        positions = []
        for pos in conn.execute("SELECT * FROM positions WHERE profile=? ORDER BY entry_date, id", (prof["name"],)):
            pos = dict(pos)
            if not pos["open"]:
                last_sell = conn.execute("SELECT MAX(date) AS d FROM trades WHERE position_id=? AND action='verkauf'",
                                         (pos["id"],)).fetchone()["d"]
                if not last_sell or pd.Timestamp(last_sell) < start:
                    continue
            res = _position_result(conn, pos, start)
            if res:
                positions.append(res)
        ranked = sorted(positions, key=lambda x: x["pnl"])
        rows.append({
            "profile": prof["name"], "start": str(start.date()), "days": int((today - start).days),
            "capital": capital, "value": value, "cash": float(prof["cash"]),
            "pnl": value - capital, "pct": (value / capital - 1) * 100 if capital else None,
            "etf_value": etf_value, "etf_pct": r * 100 if r is not None else None,
            "diff": value - etf_value if etf_value is not None else None,
            "positions": sum(1 for p in positions if p["open"]),
            "best": ranked[-1] if ranked else None,
            "worst": ranked[0] if len(ranked) > 1 else None,
        })
    rep = {"date": str(today.date()), "price_date": str(etf_day.date()) if etf_day is not None else None,
           "etf": cfg["etf"], "etf_name": vergleich.label(segs),
           "generated": datetime.now().astimezone().isoformat(timespec="seconds"), "profiles": rows}
    _add_week(conn, rep)
    rep["gewinnwachstum"] = _gewinnwachstum(conn)
    return rep


def _gewinnwachstum(conn: sqlite3.Connection) -> dict | None:
    """Beobachtung Gewinnwachstum (Vorwärtstest), so wie der Tageslauf sie zuletzt gespeichert hat, ohne die
    Trade-Listen."""
    from . import gewinnwachstum
    try:
        g = gewinnwachstum.gespeichert(conn)
    except sqlite3.Error:
        return None
    if not g:
        return None
    g = dict(g)
    g["varianten"] = {k: {kk: vv for kk, vv in v.items() if kk != "trades"} for k, v in g["varianten"].items()}
    return g


def _add_week(conn: sqlite3.Connection, rep: dict) -> None:
    """Veränderung zum Stand von vor (mindestens) 7 Tagen, falls gespeichert."""
    cutoff = (pd.Timestamp(rep["date"]) - timedelta(days=7)).date().isoformat()
    for r in rep["profiles"]:
        old = conn.execute("SELECT * FROM weekly_history WHERE profile=? AND date<=? ORDER BY date DESC LIMIT 1",
                           (r["profile"], cutoff)).fetchone()
        if not old:
            r["week"] = None
            continue
        # Einzahlungen seit dem alten Stand sind kein Gewinn: abziehen, als Basis mitzählen
        dep = float(conn.execute("SELECT COALESCE(SUM(amount), 0) FROM deposits WHERE profile=? AND date>? AND date<=?",
                                 (r["profile"], old["date"], rep["date"])).fetchone()[0])
        pnl = r["value"] - old["value"] - dep
        base = old["value"] + dep
        w = {"since": old["date"], "pnl": pnl, "pct": pnl / base * 100 if base else None, "deposits": dep}
        if old["etf_value"] and r["etf_value"]:
            w["etf_pct"] = ((r["etf_value"] - dep) / old["etf_value"] - 1) * 100
        r["week"] = w


def record(conn: sqlite3.Connection, rep: dict) -> None:
    """Stand des Tages speichern (einer pro Tag und Profil), Grundlage für die Wochenveränderung."""
    conn.executescript(SCHEMA)
    for r in rep["profiles"]:
        conn.execute("INSERT OR REPLACE INTO weekly_history VALUES (?,?,?,?)",
                     (rep["date"], r["profile"], r["value"], r["etf_value"]))
    conn.commit()


# ------------------------------------------------------------------ Text

def _eur(v: float | None, sign: bool = False) -> str:
    if v is None or not np.isfinite(v):
        return "–"
    s = f"{v:+,.2f}" if sign else f"{v:,.2f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def _pct(v: float | None) -> str:
    if v is None or not np.isfinite(v):
        return "–"
    return f"{v:+.1f} %".replace(".", ",")


def _pos(p: dict | None) -> str:
    if not p:
        return "–"
    return f"{p['ticker']} {_eur(p['pnl'], True)} ({_pct(p['pct'])})"


def _de_date(iso: str | None) -> str:
    return datetime.strptime(iso, "%Y-%m-%d").strftime("%d.%m.%Y") if iso else "–"


def markdown(rep: dict) -> str:
    """Bericht als Markdown-Tabelle (für die Datei im Datenordner und den Chat)."""
    lines = [f"# Wochenbericht {_de_date(rep['date'])}", "",
             f"Vergleich: {rep['etf_name']} ({rep['etf']}), Kurse bis {_de_date(rep['price_date'])}. "
             "Alles vor Steuer, nach Gebühren.", "",
             "| Depot | Start | Wert | Ergebnis | Welt-ETF | gegen ETF | Woche | Beste Position | Schlechteste Position |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in rep["profiles"]:
        week = "erste Woche" if not r.get("week") else _pct(r["week"]["pct"])
        etf = f"{_eur(r['etf_value'])} ({_pct(r['etf_pct'])})" if r["etf_value"] is not None else "–"
        lines.append(f"| {r['profile']} | {_de_date(r['start'])}, {_eur(r['capital'])} | {_eur(r['value'])} | "
                     f"{_eur(r['pnl'], True)} ({_pct(r['pct'])}) | {etf} | **{_eur(r['diff'], True)}** | {week} | "
                     f"{_pos(r['best'])} | {_pos(r['worst'])} |")
    lines += ["", _summary(rep), "",
              "Über wenige Wochen entscheidet vor allem der Zufall. Aussagekräftig wird der Vergleich nach 12 bis 18 "
              "Monaten. Einzahlungen aus dem PDF-Import zählen nicht als Gewinn, Entnahmen werden nicht erfasst."]
    if rep.get("gewinnwachstum"):
        from . import gewinnwachstum
        lines += ["", gewinnwachstum.markdown(rep["gewinnwachstum"])]
    return "\n".join(lines)


def _summary(rep: dict) -> str:
    ahead = [r["profile"] for r in rep["profiles"] if (r["diff"] or 0) > 0]
    behind = [r["profile"] for r in rep["profiles"] if r["diff"] is not None and r["diff"] <= 0]
    if not ahead and not behind:
        return "Kein ETF-Kurs geladen, Vergleich nicht möglich."
    parts = []
    if ahead:
        parts.append(f"Vor dem ETF: {', '.join(ahead)}.")
    if behind:
        parts.append(f"Hinter dem ETF: {', '.join(behind)}.")
    return " ".join(parts)


def write_file(rep: dict, folder=None):
    """Bericht als Datei <home>/berichte/wochenbericht-JJJJ-KWnn.md (eine Datei je Woche, wird überschrieben)."""
    from . import config
    folder = folder or config.home_dir() / "berichte"
    folder.mkdir(parents=True, exist_ok=True)
    y, w, _ = date.fromisoformat(rep["date"]).isocalendar()
    path = folder / f"wochenbericht-{y}-KW{w:02d}.md"
    path.write_text(markdown(rep) + "\n", encoding="utf-8")
    return path
