"""Kurz vor Signal: Aktien, denen für die Standardregel (Mittel) genau eine Bedingung fehlt.

Die Standardregel kauft, wenn der Composite-Rang im obersten Zehntel liegt UND der Kurs über der 200-Tage-Linie
schließt (signals.detect_row, momentum_trend). Diese Liste zeigt die Aktien, bei denen eine der beiden Bedingungen
knapp fehlt, mit dem Abstand dazu. Sie ist nur eine Beobachtung und kein Kaufsignal: Wird die Bedingung erfüllt,
meldet der normale Tageslauf das Signal samt Push (Ruheregeln unverändert). Es gibt keinen eigenen Push für diese
Liste, und ein früherer Einstieg ist nicht belegt (Runde 19: Vorlauf bis zum Signal ist Zukunftswissen).
"""
from __future__ import annotations

import sqlite3

import numpy as np

from .. import config, data, portfolio, scanner, tr_universe
from .. import markets as markets_mod

MAX_MA200_GAP = 0.10   # Kurs höchstens 10 % unter der 200-Tage-Linie
MAX_RANK_GAP = 0.05    # Rang höchstens 5 Prozentpunkte unter der Einstiegsschwelle
TOP = 20


def _de(v: float, d: int = 1) -> str:
    return f"{v:,.{d}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def candidates(conn: sqlite3.Connection, ctx: scanner.Context, profile: str | None = None,
               signal_tickers: set[str] | None = None, top: int = TOP) -> list[dict]:
    s = config.settings()
    need = float(s.get("entry_rank", 0.90))
    min_px, min_turn = float(s.get("min_price", 2.0)), float(s.get("min_avg_turnover_eur", 0))
    prof = portfolio.get_profile(conn, profile) if profile else None
    tr_filter = tr_universe.active(prof["broker"]) if prof else False
    held = {p["ticker"] for p in portfolio.open_positions(conn, profile)} if profile else set()
    skip = held | (signal_tickers or set())
    markets = set(markets_mod.signal_keys())
    fx_cache: dict[str, float] = {}
    out = []
    for tk, (sec, df, f) in ctx.loaded.items():
        if tk in skip or sec["market"] not in markets or f.empty:
            continue
        last = f.iloc[-1]
        close, ma200 = float(last["close"]), float(last["ma200"])
        rank = ctx.panel.last(tk).get("comp")
        if rank is None or not np.isfinite(rank) or not np.isfinite(ma200) or ma200 <= 0:
            continue
        above, rank_ok = close > ma200, rank >= need
        if above == rank_ok:   # beide erfüllt (Signal oder Limit) oder beide verfehlt
            continue
        if not above and close < ma200 * (1 - MAX_MA200_GAP):
            continue
        if not rank_ok and rank < need - MAX_RANK_GAP:
            continue
        if close < min_px:
            continue
        cur = sec["currency"]
        if cur not in fx_cache:
            fx_cache[cur] = data.fx_rate(conn, cur)
        turnover = float(last["turnover20"]) if np.isfinite(last.get("turnover20", np.nan)) else 0.0
        if turnover * fx_cache[cur] < min_turn:
            continue
        if tr_filter and tr_universe.tradable(tk) is not True:
            continue
        if ctx.data_issue(sec["market"], df):
            continue
        if not above:
            rise = ma200 / close - 1
            item = {"missing": "ma200", "label": "Kurs über 200-Tage-Linie",
                    "gap": rise, "gap_text": f"noch +{_de(rise * 100)} % bis {_de(ma200, 2)}",
                    "trigger_price": round(ma200, 4), "order": rise / MAX_MA200_GAP}
        else:
            gap = need - rank
            item = {"missing": "rang", "label": "Composite-Rang im obersten Zehntel",
                    "gap": gap, "gap_text": f"Rang {_de(rank * 100)} %, nötig {need * 100:.0f} %",
                    "trigger_price": None, "order": gap / MAX_RANK_GAP}
        out.append({"ticker": tk, "name": sec.get("name") or tk, "currency": cur, "market": sec["market"],
                    "price": close, "ma200": ma200, "comp_rank": rank,
                    "price_date": f.index[-1].strftime("%Y-%m-%d"), **item})
    out.sort(key=lambda x: x["order"])
    for x in out:
        x.pop("order")
    return out[:top]


def payload(conn: sqlite3.Connection, profile: str | None, scan: dict | None) -> dict:
    keys = markets_mod.signal_keys()
    # Nur den Querschnitt des letzten Scans nutzen. Einen eigenen aufzubauen kostet einige GB; läuft gleichzeitig
    # der Startscan, beendet Docker den Container wegen Speichermangel (10. 12. 2026).
    ctx = scanner.last_context(conn, keys)
    if ctx is None:
        return {"items": [], "pending": True, "entry_rank": float(config.settings().get("entry_rank", 0.90)),
                "max_ma200_gap": MAX_MA200_GAP, "max_rank_gap": MAX_RANK_GAP}
    sig = {c.get("ticker") for c in (scan or {}).get("cands", [])}
    items = candidates(conn, ctx, profile, sig)
    return {"items": items, "entry_rank": float(config.settings().get("entry_rank", 0.90)),
            "max_ma200_gap": MAX_MA200_GAP, "max_rank_gap": MAX_RANK_GAP}
