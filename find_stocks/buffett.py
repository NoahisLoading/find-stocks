"""Buffett-Check: Faustregeln für Firmen mit dauerhaftem Wettbewerbsvorteil, aus den SEC-Zahlen je Aktie.

Herkunft: Mary Buffett und David Clark, "Warren Buffett and the Interpretation of Financial Statements" (2008), als
Tabelle verbreitet von Brian Feroldi. Die Regeln stammen nicht von Buffett selbst. Die Idee: Firmen mit dauerhaftem
Vorteil haben hohe Margen, wenig Schulden und brauchen wenig Investitionen.

Weggelassen: Steuerquote (sagt heute kaum etwas). Schwach, aber zur Vollständigkeit drin: keine Vorzugsaktien,
Rückkäufe, bereinigte Verschuldung (bei Firmen mit vielen Rückkäufen verzerrt, weil das Eigenkapital klein wird).
Banken, Versicherer, Versorger und Immobilienfirmen werden nicht geprüft, ihre Bilanzen passen nicht zu den Schwellen.

Nur US-Aktien (SEC EDGAR). Jede Zahl gilt erst ab dem Tag nach ihrer Veröffentlichung (zeitpunktgenau, wie Runde 6
und 15). Runde 23 (docs/experimente.md): keine Variante besteht, der Check ist deshalb nur eine Einordnung,
**kein Kaufsignal**.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from . import edgar

VERSION = 1
NOT_CHECKED = ("Finanzen", "Versorger", "Immobilien")
MIN_VOLL, MIN_KERN = 9, 4


@dataclass(frozen=True)
class Criterion:
    key: str
    name: str
    rule: str
    kern: bool
    note: str


CRITERIA: list[Criterion] = [
    Criterion("gm", "Bruttomarge", "über 40 %", True, "hohe Preissetzungsmacht"),
    Criterion("sga", "Vertriebs- und Verwaltungskosten je Bruttogewinn", "unter 30 %", False,
              "schlanke Kostenstruktur"),
    Criterion("rnd", "Forschungskosten je Bruttogewinn", "unter 30 %", False,
              "Vorteil hängt nicht an teurer Forschung (ohne Angabe = 0)"),
    Criterion("dep", "Abschreibungen je Bruttogewinn", "unter 10 %", False, "wenig Sachanlagen nötig"),
    Criterion("int", "Zinsaufwand je operatives Ergebnis", "unter 15 %", False, "geringe Zinslast"),
    Criterion("nm", "Nettomarge", "über 20 %", True, "viel bleibt als Gewinn übrig"),
    Criterion("gewinn", "Gewinn positiv und über Vorjahr", "ja", True,
              "statt Gewinn je Aktie, weil Aktiensplits den Vergleich verzerren"),
    Criterion("cash", "Kasse größer als Finanzschulden", "ja", True, "kann Krisen aus eigener Kraft überstehen"),
    Criterion("de", "Verbindlichkeiten je Eigenkapital (plus eigene Aktien)", "unter 0,8", False,
              "schwach: bei vielen Rückkäufen verzerrt"),
    Criterion("pref", "Keine Vorzugsaktien", "ja", False, "schwach: heute selten"),
    Criterion("re", "Gewinnrücklagen über Vorjahr", "ja", False, "Gewinne werden einbehalten und wachsen"),
    Criterion("rueck", "Netto-Aktienrückkäufe (12 Monate)", "ja", False, "schwach: Rückkauf allein ist kein Qualitätsbeweis"),
    Criterion("capex", "Investitionen je Gewinn", "unter 25 %", True, "Gewinn wird nicht für Erhalt verbraucht"),
]
KEYS = [c.key for c in CRITERIA]
KERN = [c.key for c in CRITERIA if c.kern]


def _ratio(a, b):
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(b > 0, a / b, np.nan)


def _flag(cond, measurable) -> np.ndarray:
    """1 = erfüllt, 0 = nicht erfüllt, NaN = nicht messbar."""
    return np.where(measurable, np.where(cond, 1.0, 0.0), np.nan)


def firm_events(df: pd.DataFrame) -> pd.DataFrame:
    """Alle Kriterien einer Firma je Veröffentlichungsdatum (Spalte known), nur mit Zahlen, die bis dahin bekannt
    waren. Werte (v_*) und Erfüllung (k_*)."""
    from . import runde15
    flows = ("ni", "rev", "gp", "cogs", "sga", "rnd", "dep", "interest", "opinc", "capex", "buyback", "issue")
    insts = ("assets", "liab", "equity", "cash", "ltdebt", "stdebt", "retained", "treasury", "pref")
    ttm = {it: edgar.ttm_series(edgar._pool(df, it)) for it in flows}
    inst = {it: edgar.instant_series(edgar._pool(df, it)) for it in insts}
    dates = set()
    for t in [*ttm.values(), *inst.values()]:
        dates |= set(pd.to_datetime(t["filed"]))
    if not dates:
        return pd.DataFrame()
    idx = pd.DatetimeIndex(sorted(dates))
    at = idx.to_numpy(dtype="datetime64[ns]")
    cur, ends = {}, {}
    for it, t in ttm.items():
        cur[it], ends[it] = runde15._known_asof(t, "ttm", at)
    for it, t in inst.items():
        cur[it], ends[it] = runde15._known_asof(t, "val", at)
    ni_prev = runde15._lag_value(ttm["ni"], "ttm", at, ends["ni"])
    re_prev = runde15._lag_value(inst["retained"], "val", at, ends["retained"])
    # nur Posten zum selben Stichtag wie der Gewinn mischen (sonst Kennzahlen aus verschiedenen Quartalen)
    e0 = ends["ni"]

    def same(it):
        e = ends[it]
        ok = ~np.isnat(e) & ~np.isnat(e0)
        gap = np.where(ok, np.abs((e - e0) / np.timedelta64(1, "D")), np.inf)
        return np.where(gap <= 100, cur[it], np.nan)

    ni = cur["ni"]
    rev = same("rev")
    gp = same("gp")
    gp = np.where(np.isfinite(gp), gp, rev - same("cogs"))
    has_is = np.isfinite(rev) & np.isfinite(gp) & (gp > 0)
    sga, rnd, dep = same("sga"), same("rnd"), same("dep")
    interest, opinc, capex = same("interest"), same("opinc"), same("capex")
    buyback, issue = same("buyback"), same("issue")
    cash = cur["cash"]
    debt_known = np.isfinite(cur["ltdebt"]) | np.isfinite(cur["stdebt"])
    debt = np.nan_to_num(cur["ltdebt"]) + np.nan_to_num(cur["stdebt"])
    liab = np.where(np.isfinite(cur["liab"]), cur["liab"], cur["assets"] - cur["equity"])
    eq_adj = cur["equity"] + np.nan_to_num(np.abs(cur["treasury"]))
    rnd_eff = np.where(np.isfinite(rnd), rnd, np.where(has_is, 0.0, np.nan))
    int_eff = np.where(np.isfinite(interest), interest, np.where(~debt_known | (debt <= 0), 0.0, np.nan))
    v = {
        "gm": _ratio(gp, np.where(rev > 0, rev, np.nan)),
        "sga": _ratio(sga, gp),
        "rnd": _ratio(rnd_eff, gp),
        "dep": _ratio(dep, gp),
        "int": np.where(opinc > 0, _ratio(int_eff, opinc), np.where(np.isfinite(opinc), np.inf, np.nan)),
        "nm": _ratio(ni, np.where(rev > 0, rev, np.nan)),
        "gewinn": np.where(np.isfinite(ni_prev) & np.isfinite(ni), ni - ni_prev, np.nan),
        "cash": np.where(np.isfinite(cash), cash - debt, np.nan),
        "de": np.where(eq_adj > 0, _ratio(liab, eq_adj), np.where(np.isfinite(eq_adj), np.inf, np.nan)),
        "pref": np.where(np.isfinite(cur["pref"]), cur["pref"], 0.0),
        "re": np.where(np.isfinite(re_prev) & np.isfinite(cur["retained"]), cur["retained"] - re_prev, np.nan),
        "rueck": np.where(np.isfinite(buyback) | np.isfinite(issue), np.nan_to_num(buyback) - np.nan_to_num(issue),
                          np.where(np.isfinite(ni), 0.0, np.nan)),
        "capex": np.where(ni > 0, _ratio(np.abs(capex), ni), np.where(np.isfinite(ni) & np.isfinite(capex), np.inf,
                                                                        np.nan)),
    }
    fin = {k: np.isfinite(x) | np.isinf(x) for k, x in v.items()}
    k = {
        "gm": _flag(v["gm"] > 0.40, fin["gm"]),
        "sga": _flag(v["sga"] < 0.30, fin["sga"]),
        "rnd": _flag(v["rnd"] < 0.30, fin["rnd"]),
        "dep": _flag(v["dep"] < 0.10, fin["dep"]),
        "int": _flag(v["int"] < 0.15, fin["int"]),
        "nm": _flag(v["nm"] > 0.20, fin["nm"]),
        "gewinn": _flag((ni > 0) & (v["gewinn"] > 0), fin["gewinn"]),
        "cash": _flag(v["cash"] > 0, fin["cash"]),
        "de": _flag(v["de"] < 0.8, fin["de"]),
        "pref": _flag(v["pref"] <= 0, has_is),
        "re": _flag(v["re"] > 0, fin["re"]),
        "rueck": _flag(v["rueck"] > 0, fin["rueck"]),
        "capex": _flag(v["capex"] < 0.25, fin["capex"]),
    }
    out = pd.DataFrame({"known": idx, "end": e0})
    for key in KEYS:
        out["v_" + key] = np.where(np.isinf(v[key]), np.nan, v[key])
        out["k_" + key] = k[key]
    out = out.join(scores(out))
    return out


def scores(ev: pd.DataFrame) -> pd.DataFrame:
    """Anteil erfüllter Kriterien (voll: alle 13, mindestens 9 messbar; Kern: 5, mindestens 4 messbar)."""
    full = ev[["k_" + k for k in KEYS]]
    core = ev[["k_" + k for k in KERN]]
    return pd.DataFrame({
        "voll": full.mean(axis=1).where(full.notna().sum(axis=1) >= MIN_VOLL),
        "kern": core.mean(axis=1).where(core.notna().sum(axis=1) >= MIN_KERN),
        "n_voll": full.notna().sum(axis=1), "p_voll": full.sum(axis=1),
        "n_kern": core.notna().sum(axis=1), "p_kern": core.sum(axis=1),
    }, index=ev.index)


def all_events(facts: pd.DataFrame, tickers, log=print) -> dict[str, pd.DataFrame]:
    out = {}
    sub = facts[facts["ticker"].isin(set(tickers))]
    for i, (tk, g) in enumerate(sub.groupby("ticker"), 1):
        try:
            ev = firm_events(g)
        except Exception as e:  # noqa: BLE001  einzelne kaputte Firma überspringen
            log(f"  {tk}: {e}")
            continue
        if not ev.empty:
            out[tk] = ev
        if i % 100 == 0:
            log(f"  Buffett-Check {i} Firmen")
    return out


def daily(events: dict[str, pd.DataFrame], idx: pd.DatetimeIndex, cols: list[str], sectors: dict[str, str],
          fields=("voll", "kern")) -> dict[str, pd.DataFrame]:
    """Tägliche Tabellen (Datum × Aktie), gültig ab dem Tag nach der Veröffentlichung, höchstens 15 Monate nach dem
    Stichtag. Nicht geprüfte Sektoren bleiben leer."""
    from . import runde15
    d = runde15.daily(events, idx, cols, list(fields))
    skip = [tk for tk in cols if sectors.get(tk) in NOT_CHECKED]
    for k in d:
        d[k][skip] = np.nan
    return d


# ---------------------------------------------------------------- Live: Karte im Steckbrief

SCHEMA = """
CREATE TABLE IF NOT EXISTS buffett (ticker TEXT PRIMARY KEY, known TEXT, endd TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS buffett_meta (key TEXT PRIMARY KEY, value TEXT);
"""


def _clean(x):
    if x is None:
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None


def latest(ev: pd.DataFrame, today: date | None = None) -> dict | None:
    from . import runde15
    if ev is None or ev.empty:
        return None
    last = ev.sort_values("known").iloc[-1]
    end = pd.Timestamp(last["end"]) if pd.notna(last["end"]) else None
    if end is None or (pd.Timestamp(today or date.today()) - end).days > runde15.MAX_AGE:
        return None
    return {
        "known": str(pd.Timestamp(last["known"]).date()), "end": str(end.date()),
        "werte": {k: _clean(last["v_" + k]) for k in KEYS},
        "erfuellt": {k: _clean(last["k_" + k]) for k in KEYS},
        "punkte": int(last["p_voll"]), "messbar": int(last["n_voll"]),
        "kern_punkte": int(last["p_kern"]), "kern_messbar": int(last["n_kern"]),
    }


def refresh(conn: sqlite3.Connection, log=print, force: bool = False) -> int:
    """Im Tageslauf: neu rechnen, wenn neue SEC-Zahlen da sind (US-Aktien)."""
    conn.executescript(SCHEMA)
    try:
        newest = conn.execute("SELECT MAX(filed) FROM sec_facts").fetchone()[0]
    except sqlite3.Error:
        return 0
    have = conn.execute("SELECT value FROM buffett_meta WHERE key='sec_stand'").fetchone()
    if not newest or (not force and have and have[0] == f"{newest}|{VERSION}"):
        return 0
    facts = edgar.load_facts(conn)
    if facts.empty or "sga" not in set(facts["item"].unique()):
        return 0          # SEC-Zahlen noch ohne die Buffett-Posten (kommen mit dem nächsten wöchentlichen Abruf)
    rows = []
    for tk, ev in all_events(facts, facts["ticker"].unique(), log=lambda *_: None).items():
        st = latest(ev)
        if st:
            rows.append((tk, st["known"], st["end"], json.dumps(st)))
    conn.execute("DELETE FROM buffett")
    conn.executemany("INSERT INTO buffett VALUES (?,?,?,?)", rows)
    conn.execute("INSERT OR REPLACE INTO buffett_meta VALUES ('sec_stand', ?)", (f"{newest}|{VERSION}",))
    conn.commit()
    log(f"Buffett-Check: {len(rows)} US-Aktien")
    return len(rows)


def _sector(conn: sqlite3.Connection, ticker: str) -> str | None:
    """Sektor wie in der Analysten-Einordnung: Yahoo-Sektor, sonst der aus der Indexliste."""
    from . import sectors as sectors_mod
    raw = None
    try:
        r = conn.execute("SELECT sector FROM fundamentals WHERE ticker=?", (ticker,)).fetchone()
        raw = r[0] if r and r[0] else None
    except sqlite3.Error:
        pass
    if not raw:
        try:
            r = conn.execute("SELECT sector FROM securities WHERE ticker=?", (ticker,)).fetchone()
            raw = r[0] if r and r[0] else None
        except sqlite3.Error:
            pass
    return sectors_mod.normalize(raw) if raw else None


VERDICT_NOTE = ("Nicht belegt, kein Kaufsignal: Im Test (Runde 23, US-Aktien 2012–2026, zeitpunktgenau) brachte der "
                "Check als Filter oder Rangliste keine gesicherte Mehrrendite, und Aktien mit wenigen erfüllten Regeln "
                "liefen nicht schlechter.")


def payload(conn: sqlite3.Connection, ticker: str) -> dict:
    conn.executescript(SCHEMA)
    crit = [{"key": c.key, "name": c.name, "regel": c.rule, "kern": c.kern, "hinweis": c.note} for c in CRITERIA]
    base = {"ticker": ticker, "kriterien": crit, "hinweis": VERDICT_NOTE,
            "quelle": "Mary Buffett und David Clark (2008), nicht von Warren Buffett selbst"}
    sec = _sector(conn, ticker)
    if sec in NOT_CHECKED:
        return {**base, "status": "nicht_geprueft",
                "grund": f"{sec}: Bilanzen von Banken, Versicherern, Versorgern und Immobilienfirmen passen nicht "
                         "zu diesen Schwellen."}
    r = conn.execute("SELECT data FROM buffett WHERE ticker=?", (ticker,)).fetchone()
    if not r:
        return {**base, "status": "keine_daten",
                "grund": "Nur für US-Aktien mit SEC-Meldungen (EDGAR) aus den letzten 15 Monaten."}
    st = json.loads(r[0])
    st["zeilen"] = [{"key": c.key, "name": c.name, "regel": c.rule, "kern": c.kern, "hinweis": c.note,
                     "erfuellt": st["erfuellt"].get(c.key), "wert": fmt(c.key, st["werte"].get(c.key))}
                    for c in CRITERIA]
    return {**base, "status": "ok", **st}


def _money(v: float) -> str:
    a = abs(v)
    s = f"{a / 1e9:.1f}".replace(".", ",") + " Mrd. $" if a >= 1e9 else f"{a / 1e6:.0f} Mio. $"
    return ("+" if v > 0 else "−" if v < 0 else "") + s


def fmt(key: str, v) -> str:
    if v is None:
        return "–"
    if key in ("gm", "sga", "rnd", "dep", "int", "nm", "capex"):
        return f"{v * 100:.0f} %".replace(".", ",")
    if key == "de":
        return f"{v:.2f}".replace(".", ",")
    if key == "pref":
        return "keine" if v <= 0 else _money(v).lstrip("+")
    labels = {"gewinn": "zum Vorjahr", "cash": "Kasse minus Schulden", "re": "zum Vorjahr", "rueck": "netto"}
    return f"{_money(v)} {labels.get(key, '')}".strip()
