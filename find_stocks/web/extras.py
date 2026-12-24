"""Zusatzansichten der App: Depot-Risiko, Watchlist mit Alarmen, Termin-Kalender, Vergleich gegen Index/Sektor."""
from __future__ import annotations

import dataclasses
import sqlite3
from collections import Counter
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .. import config, data, dividends, limits, news, portfolio, regeln, rules, scanner, sectors, universe
from .. import markets as markets_mod
from .. import sql

WATCH_SCHEMA = """
CREATE TABLE IF NOT EXISTS watchlist (
    profile TEXT NOT NULL, ticker TEXT NOT NULL, added TEXT NOT NULL,
    above REAL, below REAL, note TEXT,
    last_signal TEXT, last_alert TEXT, added_price REAL,
    PRIMARY KEY (profile, ticker)
);
"""


def context(conn: sqlite3.Connection):
    """Querschnitts-Kontext (Ränge, Marktlage, Limits); der Scanner speichert ihn zwischen, solange sich die Kurse
    nicht ändern. Positionen, Scan und Risiko teilen sich so denselben Aufbau."""
    return scanner.build_context(conn, markets_mod.signal_keys())


def invalidate() -> None:
    scanner.invalidate_context()


def _sector(fund: dict, sec: dict) -> str:
    return sectors.normalize((fund.get(sec["ticker"]) or {}).get("sector") or sec.get("sector")) or "?"


_COMMODITY = ("gold", "silber", "silver", "platin", "platinum", "palladium", "öl", "oil", "rohstoff", "commodit", "etc")


def asset_class(ticker: str, name: str | None, instrument: str, side: str) -> str:
    """Anlageklasse für die Verteilung: Aktien, ETFs, Rohstoffe (ETC/ETP) oder Short."""
    if side != "long":
        return "Short"
    if rules.is_fund(ticker, name, instrument):
        n = (name or "").lower()
        return "Rohstoffe (ETC/ETP)" if instrument in ("etc", "etp") or any(w in n for w in _COMMODITY) else "ETFs"
    return "Aktien"


def country_of(fund: dict, sec: dict, klass: str) -> str:
    """Land des Firmensitzes (Yahoo), sonst das Land des Markts. Fonds streuen über viele Länder."""
    if klass in ("ETFs", "Rohstoffe (ETC/ETP)"):
        return "Fonds (breit gestreut)" if klass == "ETFs" else "Rohstoffe"
    from .market import COUNTRY

    c = (fund.get(sec["ticker"]) or {}).get("country") or ""
    if c:
        return COUNTRY.get(c, c)
    m = markets_mod.MARKETS.get(sec.get("market"))
    return m.country if m else "unbekannt"


def _shares(rows: list[dict], key: str) -> list[dict]:
    out: dict[str, float] = {}
    for r in rows:
        out[r[key]] = out.get(r[key], 0.0) + r["weight_pct"]
    return [{"label": k, "pct": v} for k, v in sorted(out.items(), key=lambda x: -x[1])]


def fundamentals_db(conn: sqlite3.Connection) -> dict:
    return sectors.load(conn)


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(WATCH_SCHEMA)
    # Kurs bei Aufnahme (für „seit Aufnahme“); ältere Datenbanken haben die Spalte noch nicht
    if "added_price" not in {r[1] for r in conn.execute("PRAGMA table_info(watchlist)")}:
        conn.execute("ALTER TABLE watchlist ADD COLUMN added_price REAL")
        conn.commit()


def _closes(conn: sqlite3.Connection, ticker: str, days: int) -> pd.Series:
    df = data.load_prices(conn, ticker, (date.today() - timedelta(days=int(days * 1.5) + 10)).isoformat())
    return df["Close"].iloc[-days:] if not df.empty else pd.Series(dtype=float)


def _beta(stock: pd.Series, bench: pd.Series) -> float | None:
    r = pd.concat([stock.pct_change(), bench.pct_change()], axis=1).dropna().iloc[-252:]
    if len(r) < 60 or r.iloc[:, 1].var() <= 0:
        return None
    return float(np.cov(r.iloc[:, 0], r.iloc[:, 1])[0, 1] / r.iloc[:, 1].var())


# ------------------------------------------------------------------ Depot-Risiko

UNBEKANNT = "unbekannt"


def _klumpen_lights(aktien: list[dict], lctx) -> list[dict]:
    """Größter Sektor, größtes Land und größte Fremdwährung der Trading-Aktien (Long) als „n von m“. Der Sektor läuft
    gegen dasselbe Limit wie beim Kauf. Land und Währung wie auf der Seite „Prüfung“: Klumpen heißt mehr als die
    Hälfte und mindestens zwei. Aktien ohne Angabe gelten nie als gestreut, sie stehen als Hinweis daneben."""
    out, n = [], len(aktien)
    for key, label in (("sector", "Größter Sektor"), ("country", "Größtes Land"), ("currency", "Größte Fremdwährung")):
        werte = [r[key].upper() if key == "currency" else r[key] for r in aktien]   # GBp (Pence) zählt als GBP
        leer = werte.count(UNBEKANNT)
        name, k = next(iter(Counter(w for w in werte if w not in (UNBEKANNT, "EUR")).most_common(1)), ("", 0))
        if key == "sector":
            limit = lctx.sector_limits.get(name, lctx.sector_base)
            color, hint = "green" if k <= limit else "red", f"beim Kauf höchstens {limit}"
        else:
            color, hint = "orange" if k >= 2 and k * 2 > n else "green", "Klumpen ab mehr als der Hälfte der Aktien"
        if leer:
            color, hint = "orange" if color == "green" else color, f"{hint} · {leer} ohne Angabe"
        value = f"{name}: {k} von {n}" if k else "keine Daten" if leer else "keine" if n else "–"
        out.append({"label": label, "value": value, "color": color, "hint": hint})
    return out


def risk_payload(conn: sqlite3.Connection, profile: str) -> dict:
    """Verteilung, Stresstests und Klumpen-Ampel (angelehnt an Bloomberg PORT)."""
    s = config.settings()
    prof = portfolio.get_profile(conn, profile)
    pos = portfolio.open_positions(conn, profile)
    bench = {m: _closes(conn, t, 300) for m, t in markets_mod.benchmarks().items()}
    fund = fundamentals_db(conn)
    rows, rets = [], {}
    for p in pos:
        sec = universe.ensure_security(conn, p["ticker"])
        cl = _closes(conn, p["ticker"], 300)
        px = float(cl.iloc[-1]) if len(cl) else p["entry_price"]
        fx = data.fx_rate(conn, p["currency"])
        value = p["shares"] * px * fx if p["side"] == "long" else p["shares"] * p["entry_price"] * p["fx_entry"]
        sign = 1 if p["side"] == "long" else -1
        stop_loss = max(0.0, sign * (px - p["stop"]) * p["shares"] * fx) if p.get("stop") else None
        beta = _beta(cl, bench.get(sec["market"], pd.Series(dtype=float))) if len(cl) else None
        if beta is None:
            beta = (fund.get(p["ticker"]) or {}).get("beta") or 1.0
        klass = asset_class(p["ticker"], sec.get("name"), p.get("instrument") or "aktie", p["side"])
        rows.append({"ticker": p["ticker"], "name": sec.get("name") or p["ticker"], "market": sec["market"],
                     "asset_class": klass, "country": country_of(fund, sec, klass),
                     "sector": _sector(fund, sec).replace("?", "ETF/ETP" if rules.is_fund(
                         p["ticker"], sec.get("name"), p.get("instrument") or "aktie") else UNBEKANNT),
                     "currency": p["currency"], "side": p["side"], "value_eur": value, "beta": round(float(beta), 2),
                     "stop_loss_eur": stop_loss, "sign": sign})
        if len(cl) > 60:
            rets[p["ticker"]] = cl.pct_change().iloc[-120:]
    invested = sum(r["value_eur"] for r in rows)
    equity = prof["cash"] + invested
    for r in rows:
        r["weight_pct"] = r["value_eur"] / equity * 100 if equity else 0.0
    usd = sum(r["value_eur"] for r in rows if r["currency"] == "USD" and r["side"] == "long")
    foreign = sum(r["value_eur"] for r in rows if r["currency"] not in ("EUR", "") and r["side"] == "long")

    def shock(m):  # Marktbewegung m (z. B. −0,10) über Beta auf jede Position
        return sum(r["sign"] * r["beta"] * m * r["value_eur"] for r in rows)

    stress = [
        {"label": "Markt −10 %", "eur": shock(-0.10)},
        {"label": "Markt −20 % (wie 2022)", "eur": shock(-0.20)},
        {"label": "Markt −34 % (wie März 2020)", "eur": shock(-0.34)},
        {"label": "Alle Stops ausgelöst", "eur": -sum(r["stop_loss_eur"] or 0 for r in rows)},
        {"label": "Dollar −10 % gegen Euro", "eur": -0.10 * usd},
    ]
    if foreign > usd + 0.5:   # auch Yen, Pfund, HK-Dollar usw. im Depot
        stress.append({"label": "Alle Fremdwährungen −10 % gegen Euro", "eur": -0.10 * foreign})
    for x in stress:
        x["pct"] = x["eur"] / equity * 100 if equity else 0.0

    # Klumpen-Ampel gegen die dynamischen Limits
    ctx = context(conn)
    dsplit = scanner.depot_split(conn, prof, pos)
    tpos = dsplit.trading
    lctx = limits.context(prof, dsplit.trading_equity(prof["cash"]), ctx.states, ctx.macro, ctx.panel.sector_table,
                          ctx.rate_betas, typ_stop_pct=limits.typical_stop_pct([(p["entry_price"], p["stop"]) for p in tpos]))
    max_corr = None
    if len(rets) >= 2:
        c = pd.DataFrame(rets).corr().to_numpy(copy=True)
        np.fill_diagonal(c, np.nan)
        max_corr = float(np.nanmax(c))
    open_risk = sum(r["stop_loss_eur"] or 0 for r in rows)
    biggest = max((r["weight_pct"] for r in rows), default=0.0)
    by_sector: dict[str, float] = {}
    for r in rows:
        by_sector[r["sector"]] = by_sector.get(r["sector"], 0) + r["weight_pct"]

    def light(ok, warn):
        return "green" if ok else ("orange" if warn else "red")

    max_w = 100 / max(1, lctx.max_positions) * 1.5
    lights = [
        {"label": "Größte Position", "value": f"{biggest:.0f} %",
         "color": light(biggest <= max_w, biggest <= max_w * 1.5), "hint": f"Richtwert bis {max_w:.0f} %"},
        {"label": "Einzelaktien", "value": f"{len(tpos)} von max. {lctx.max_positions}",
         "color": light(len(tpos) <= lctx.max_positions, False),
         "hint": f"bei {lctx.plan.get('equity', equity):,.0f}".replace(",", ".") + f" € Depot, {limits.LEVEL_TEXT[lctx.level]}"},
        *_klumpen_lights([r for p, r in zip(pos, rows) if p in tpos and r["asset_class"] == "Aktien"], lctx),
        {"label": "Höchste Korrelation", "value": f"{max_corr:.2f}".replace(".", ",") if max_corr is not None else "–",
         "color": light(max_corr is None or max_corr <= lctx.max_corr, max_corr is not None and max_corr <= lctx.max_corr + .1),
         "hint": f"Limit {lctx.max_corr:.2f}".replace(".", ",")},
        {"label": "Offenes Risiko", "value": f"{open_risk / equity * 100:.1f} % von {lctx.open_risk_cap_pct:.1f} %".replace(".", ",") if equity else "–",
         "color": light(open_risk <= lctx.open_risk_cap_eur, open_risk <= lctx.open_risk_cap_eur * 1.2), "hint": "Verlust, wenn alle Stops greifen"},
    ]
    return {"equity": equity, "cash": prof["cash"], "cash_pct": prof["cash"] / equity * 100 if equity else 100.0,
            "positions": [{k: v for k, v in r.items() if k != "sign"} for r in rows],
            "sectors": [{"sector": k, "pct": v} for k, v in sorted(by_sector.items(), key=lambda x: -x[1])],
            "countries": _shares(rows, "country"), "asset_classes": _shares(rows, "asset_class"),
            "usd_pct": usd / equity * 100 if equity else 0.0,
            "fx_pct": foreign / equity * 100 if equity else 0.0, "stress": stress, "lights": lights,
            "limits": lctx.summary(), "limits_detail": dataclasses.asdict(lctx), "plan": lctx.plan,
            "depot": {"core_eur": dsplit.core_eur, "dust_eur": dsplit.dust_eur,
                      "core_hint": rules.core_hint(dsplit.core_eur, equity)}}


# ------------------------------------------------------------------ Watchlist

def watch_add(conn: sqlite3.Connection, profile: str, ticker: str, above=None, below=None, note=None) -> dict:
    ensure_schema(conn)
    portfolio.get_profile(conn, profile)
    above, below = _f(above), _f(below)
    sec = universe.ensure_security(conn, ticker.upper())
    if data.load_prices(conn, sec["ticker"]).empty:
        data.update(conn, [sec["ticker"]], log=lambda *_: None)
        if data.load_prices(conn, sec["ticker"]).empty:
            raise ValueError(f"Keine Kurse für {sec['ticker']} gefunden. Ticker wie bei Yahoo schreiben, z. B. RHM.DE oder NVDA.")
    # Kurs bei Aufnahme: letzter Schlusskurs. Ändert man später nur den Alarm, bleiben Datum und Kurs der Aufnahme.
    last = data.load_prices(conn, sec["ticker"], (date.today() - timedelta(days=14)).isoformat())
    px0 = float(last["Close"].iloc[-1]) if not last.empty else None
    conn.execute("INSERT INTO watchlist (profile, ticker, added, above, below, note, added_price) VALUES (?,?,?,?,?,?,?) "
                 "ON CONFLICT(profile, ticker) DO UPDATE SET above=excluded.above, below=excluded.below, "
                 "note=COALESCE(excluded.note, watchlist.note), last_alert=NULL, "
                 "added_price=COALESCE(watchlist.added_price, excluded.added_price)",
                 (profile, sec["ticker"], date.today().isoformat(), above, below, note, px0))
    conn.commit()
    return {"ok": True, "ticker": sec["ticker"]}


def watch_remove(conn: sqlite3.Connection, profile: str, ticker: str) -> dict:
    ensure_schema(conn)
    conn.execute("DELETE FROM watchlist WHERE profile=? AND ticker=?", (profile, ticker))
    conn.commit()
    return {"ok": True}


def _f(v):
    if v in (None, ""):
        return None
    return portfolio.parse_amount(v, "Alarm")


def _added_price(conn: sqlite3.Connection, w: dict, df: pd.DataFrame) -> float | None:
    """Kurs bei Aufnahme: gespeicherter Wert, sonst (ältere Einträge) Schlusskurs am Aufnahmetag oder davor."""
    if w.get("added_price"):
        return float(w["added_price"])
    try:
        day = pd.Timestamp(w["added"])
    except (TypeError, ValueError):
        return None
    if df.empty or df.index[0] > day:
        df = data.load_prices(conn, w["ticker"], (day - timedelta(days=14)).date().isoformat())
    before = df.loc[:day, "Close"] if not df.empty else df
    return float(before.iloc[-1]) if len(before) else None


def watch_payload(conn: sqlite3.Connection, profile: str, scan: dict | None, *, cached_ranks: bool = False) -> list[dict]:
    ensure_schema(conn)
    from ..indicators import features

    sig_by = {}
    for c in (scan or {}).get("cands", []):
        sig_by.setdefault(c["ticker"], c)
    ranks = {}
    try:
        ctx = scanner.last_context(conn, markets_mod.signal_keys()) if cached_ranks else context(conn)
        if ctx is not None:
            for tk in [r["ticker"] for r in conn.execute("SELECT ticker FROM watchlist WHERE profile=?", (profile,))]:
                ranks[tk] = ctx.panel.last(tk).get("comp")
    except Exception:  # noqa: BLE001
        pass
    out = []
    for w in conn.execute("SELECT * FROM watchlist WHERE profile=? ORDER BY added DESC", (profile,)):
        w = dict(w)
        sec = universe.ensure_security(conn, w["ticker"])
        df = data.load_prices(conn, w["ticker"], (date.today() - timedelta(days=420)).isoformat())
        px = chg = rsi = last = None
        if len(df) > 2:
            px, last = float(df["Close"].iloc[-1]), df.index[-1].date()
            if not data.quote_is_stale(last, date.today()):   # sonst stünde eine alte Bewegung unter „Heute“
                chg = (px / float(df["Close"].iloc[-2]) - 1) * 100
            f = features(df)
            r = f["rsi14"].iloc[-1]
            rsi = float(r) if np.isfinite(r) else None
        c = sig_by.get(w["ticker"])
        px0 = _added_price(conn, w, df)
        out.append({**w, "name": sec.get("name") or w["ticker"], "currency": sec["currency"], "price": px,
                    "price_date": last.isoformat() if last else None,
                    "price_stale": bool(last and data.quote_is_stale(last, date.today())),
                    "change_pct": chg, "added_price": px0,
                    "since_pct": (px / px0 - 1) * 100 if px is not None and px0 else None, "rsi14": rsi, "comp_rank": ranks.get(w["ticker"]),
                    "signal": c["setup_text"] if c else None, "signal_setup": c["setup"] if c else None,
                    "earnings": news.next_earnings(conn, w["ticker"]),
                    "triggered": bool(px is not None and ((w["above"] and px >= w["above"]) or (w["below"] and px <= w["below"])))})
    return out


def watch_alerts(conn: sqlite3.Connection, profile: str, scan: dict | None, add_alert) -> int:
    """Tageslauf: Kursalarm, neues Signal, Quartalszahlen in 7 Tagen. Jeder Alarm nur einmal je Ereignis."""
    n = 0
    for w in watch_payload(conn, profile, scan):
        tk, key = w["ticker"], None
        if w["triggered"]:
            lvl = w["above"] if (w["above"] and w["price"] >= w["above"]) else w["below"]
            key = f"kurs:{lvl}"
            if w["last_alert"] != key:
                add_alert(conn, "kursalarm", f"{tk}: Kursalarm {str(round(lvl, 2)).replace('.', ',')} erreicht",
                          f"Kurs {str(round(w['price'], 2)).replace('.', ',')} {w['currency']}", "warn", profile, tk)
                conn.execute("UPDATE watchlist SET last_alert=? WHERE profile=? AND ticker=?", (key, profile, tk))
                n += 1
        if w["signal"] and w["last_signal"] != w["signal_setup"]:
            add_alert(conn, "watch", f"{tk}: Signal auf deiner Watchlist", w["signal"], "buy", profile, tk)
            conn.execute("UPDATE watchlist SET last_signal=? WHERE profile=? AND ticker=?", (w["signal_setup"], profile, tk))
            n += 1
        elif not w["signal"] and w["last_signal"]:
            conn.execute("UPDATE watchlist SET last_signal=NULL WHERE profile=? AND ticker=?", (profile, tk))
        if w["earnings"] and pd.Timestamp(w["earnings"]).date() <= date.today() + timedelta(days=7):
            key = f"zahlen:{w['earnings']}"
            if w["last_alert"] != key:
                add_alert(conn, "watch", f"{tk}: Quartalszahlen am {pd.Timestamp(w['earnings']):%d.%m.}",
                          "Watchlist-Wert", "info", profile, tk)
                conn.execute("UPDATE watchlist SET last_alert=? WHERE profile=? AND ticker=?", (key, profile, tk))
                n += 1
    conn.commit()
    return n


# ------------------------------------------------------------------ Kalender

def refresh_dividends(conn: sqlite3.Connection, profile: str) -> int:
    """Dividenden-Daten der offenen Positionen auffrischen (yfinance, höchstens einmal pro Woche je Wert)."""
    return dividends.refresh(conn, dividends.held_tickers(conn, profile))


def refresh_earnings(conn: sqlite3.Connection, tickers: list[str], max_age_days: int = 7) -> None:
    """Earnings-Termine für Depot + Watchlist + Kandidaten auffrischen (yfinance, nur wenn alt/fehlend)."""
    for tk in dict.fromkeys(tickers):
        d = news.next_earnings(conn, tk)
        if d and pd.Timestamp(d).date() >= date.today():
            row = conn.execute("SELECT value FROM app_state WHERE key=?", (f"earn:{tk}",)).fetchone()
            if row and row[0] >= (date.today() - timedelta(days=max_age_days)).isoformat():
                continue
        news.fetch_earnings_date(conn, tk)
        sql.upsert(conn, "app_state", (f"earn:{tk}", date.today().isoformat()))
    conn.commit()


def calendar_payload(conn: sqlite3.Connection, profile: str, scan: dict | None, days: int = 45) -> list[dict]:
    ensure_schema(conn)
    own = {p["ticker"] for p in portfolio.open_positions(conn, profile)}
    watch = {r["ticker"] for r in conn.execute("SELECT ticker FROM watchlist WHERE profile=?", (profile,))}
    cands = {c["ticker"] for c in (scan or {}).get("cands", [])}
    if not cands:  # nach Neustart ohne Scan im Speicher: Signale des letzten Tageslaufs aus dem Journal
        last = conn.execute("SELECT MAX(date) AS d FROM signal_journal").fetchone()["d"]
        if last:
            cands = {r["ticker"] for r in conn.execute("SELECT ticker FROM signal_journal WHERE date=?", (last,))}
    tickers = own | watch | cands
    end = (date.today() + timedelta(days=days)).isoformat()
    out = []
    for r in conn.execute("SELECT ticker, MIN(date) AS d FROM events WHERE kind='earnings' AND date>=? AND date<=? "
                          "GROUP BY ticker", (date.today().isoformat(), end)):
        if r["ticker"] not in tickers:
            continue
        sec = universe.ensure_security(conn, r["ticker"])
        out.append({"date": r["d"], "ticker": r["ticker"], "name": sec.get("name") or r["ticker"],
                    "kind": "Quartalszahlen",
                    "group": "depot" if r["ticker"] in own else ("watch" if r["ticker"] in watch else "signal")})
    try:   # Dividenden der Depotwerte: am Ex-Tag eintragen (wer davor hält, bekommt sie), mit Zahltag und Netto
        for d in dividends.payload(conn, profile, days)["items"]:
            if d["ex_date"] < date.today().isoformat():
                continue   # Ex-Tag vorbei, nur noch Zahlung offen: steht in der Dividenden-Übersicht
            out.append({"date": d["ex_date"], "ticker": d["ticker"], "name": d["name"], "kind": "Dividende",
                        "group": "depot", "pay_date": d["pay_date"], "per_share": d["per_share"],
                        "currency": d["currency"], "gross": d["gross"], "net": d["net"], "status": d["status"]})
    except Exception:  # noqa: BLE001  (Dividenden sind Zusatzinfo, Kalender trotzdem zeigen)
        pass
    for ev in config.settings().get("macro", {}).get("events", []) or []:
        if date.today().isoformat() <= str(ev["date"]) <= end:
            out.append({"date": str(ev["date"]), "ticker": "", "name": ev["name"], "kind": "Termin", "group": "makro"})
    return sorted(out, key=lambda x: (x["date"], x["group"] != "depot"))


# ------------------------------------------------------------------ Vergleich

def compare_payload(conn: sqlite3.Connection, ticker: str, days: int = 255) -> dict:
    """Aktie gegen ihren Index und ihren Sektor (gleichgewichtet aus dem Universum), normiert auf 100."""
    s = config.settings()
    sec = universe.ensure_security(conn, ticker)
    fund = fundamentals_db(conn)
    sector = _sector(fund, sec)
    stock = _closes(conn, ticker, days)
    if stock.empty:
        return {"ticker": ticker, "dates": []}
    idx = _closes(conn, markets_mod.benchmark(sec["market"]), days + 5).reindex(stock.index).ffill()
    peers = [x["ticker"] for x in universe.load(conn, [sec["market"]], screener=True)
             if x["ticker"] != ticker and _sector(fund, x) == sector]
    sect = None
    if sector != "?" and peers:
        rs = []
        for tk in peers[:80]:
            c = _closes(conn, tk, days + 5).reindex(stock.index).ffill()
            if c.notna().sum() > days * 0.8:
                rs.append(c.pct_change())
        if rs:
            sect = (1 + pd.concat(rs, axis=1).mean(axis=1).fillna(0)).cumprod()
    norm = lambda x: (x / x.dropna().iloc[0] * 100).round(2)  # noqa: E731
    out = {"ticker": ticker, "name": sec.get("name") or ticker, "dates": [d.strftime("%Y-%m-%d") for d in stock.index],
           "stock": norm(stock).tolist(), "index": norm(idx).tolist(),
           "index_name": (markets_mod.MARKETS[sec["market"]].benchmark_label if sec["market"] in markets_mod.MARKETS
                          else "S&P 500"),
           "sector": norm(sect).tolist() if sect is not None else None, "sector_name": sector, "peers": len(peers)}
    return out


# ------------------------------------------------------------------ Kauf-Prüfung

def buy_check(conn: sqlite3.Connection, profile: str, ticker: str, side: str, shares: float, price: float,
              stop: float | None, fx: float) -> dict[str, list[str]]:
    """Prüft einen geplanten Kauf gegen die eigenen Limits (Positionen, Sektor, Gesamtrisiko, Korrelation).

    Rückgabe {"block": [...], "warn": [...]}. "block" sind harte Limits (schon im Depot, Positions-, Sektor-,
    Gesamtrisiko-Limit, kein Stop): der Kauf wird nicht gebucht, auch nicht nach Rückfrage. Früher waren das nur
    Warnungen, ein zweiter Klick buchte trotzdem (so kamen 3 Industrie-Werte bei Sektorlimit 1 ins Depot).
    "warn" (Korrelation) braucht eine Bestätigung. Preise in Handelswährung, fx = EUR je Einheit.
    Gleiche Rechnung wie im Scanner: Risiko = Abstand Einstieg bis Stop × Stück.
    """
    prof = portfolio.get_profile(conn, profile)
    if not prof.get("autopilot") and not regeln.load(conn, profile).get("depotlimits"):
        # Ohne eigene Regel „Depot-Limits“ prüft die App keine Limits für dieses Depot (rechtlicher Umbau):
        # nur der Hinweis, dass die Aktie schon im Depot liegt, als Fakt mit Rückfrage.
        held = any(p["ticker"] == ticker for p in portfolio.open_positions(conn, profile))
        return {"block": [], "warn": [f"{ticker} liegt schon in diesem Depot."] if held else []}
    pos = portfolio.open_positions(conn, profile)
    fund = fundamentals_db(conn)
    sec = universe.ensure_security(conn, ticker)
    ctx = context(conn)
    all_pos = pos
    dsplit = scanner.depot_split(conn, prof, all_pos)
    pos = dsplit.trading          # Kern-ETFs und Restposten zählen nicht für Positions-, Sektor- und Risikolimits
    equity = dsplit.trading_equity(prof["cash"])
    lctx = limits.context(prof, equity, ctx.states, ctx.macro, ctx.panel.sector_table, ctx.rate_betas,
                          typ_stop_pct=limits.typical_stop_pct([(price, stop)] + [(p["entry_price"], p["stop"]) for p in pos]))
    de = lambda v, d=1: f"{v:,.{d}f}".replace(",", " ").replace(".", ",").replace(" ", ".")  # noqa: E731
    out: list[str] = []      # harte Limits
    warn: list[str] = []
    core_buy = not stop and rules.is_fund(ticker, sec.get("name")) and not rules.is_leveraged(ticker, sec.get("name"))
    if core_buy:
        # Breiter ETF ohne Stop = Kern-Kauf: keine Trading-Limits (Positionen, Sektor, Gesamtrisiko)
        return {"block": [], "warn": [] if any(p["ticker"] == ticker for p in all_pos) else
                ["Kern-Kauf ohne Stop: zählt nicht für die Trading-Limits. Für regelmäßige Käufe ist ein Sparplan "
                 "(bei TR ohne Gebühr) günstiger als Einzelkäufe."]}
    if any(p["ticker"] == ticker for p in all_pos):
        out.append(f"{ticker} ist schon im Depot. Ein zweiter Kauf erhöht das Risiko in derselben Aktie.")
    if len(pos) + 1 > lctx.max_positions:
        out.append(f"Depot voll: danach {len(pos) + 1} Positionen, erlaubt sind {lctx.max_positions} "
                   f"bei {de(equity, 0)} € Depot ({limits.LEVEL_TEXT[lctx.level]}).")
    my_sec = _sector(fund, sec)
    if my_sec != "?":
        same = [p["ticker"] for p in pos if _sector(fund, universe.ensure_security(conn, p["ticker"])) == my_sec]
        lim = lctx.sector_limits.get(my_sec, lctx.sector_base)
        if len(same) + 1 > lim:
            out.append(f"Sektorlimit {my_sec}: danach {len(same) + 1}, erlaubt {lim}"
                       + (f" (schon im Depot: {', '.join(same)})." if same else "."))
    fxmap = {p["ticker"]: data.fx_rate(conn, p["currency"]) for p in pos}
    held_risk = limits.open_risk_eur(pos, fxmap)
    sign = 1 if side == "long" else -1
    new_risk = max(0.0, sign * (price - stop)) * shares * fx if stop else 0.0
    if not stop:
        out.append("Kein Stop angegeben. Ohne Stop ist das Risiko nicht begrenzt."
                   + (" Hebelprodukte immer mit Stop." if rules.is_leveraged(ticker, sec.get("name")) else ""))
    risk_cap = lctx.risk_cap(len(pos) + 1)
    if held_risk + new_risk > risk_cap + 1e-6 and equity > 0:
        out.append(f"Gesamtrisiko bis zu den Stops: danach {de((held_risk + new_risk) / equity * 100)} % "
                   f"({de(held_risk + new_risk, 0)} €), erlaubt {de(risk_cap / equity * 100)} % ({de(risk_cap, 0)} €)"
                   + (f" bei {len(pos) + 1} Positionen." if risk_cap < lctx.open_risk_cap_eur - 1e-6 else "."))
    rets = {}
    for t in [ticker] + [p["ticker"] for p in pos]:
        cl = _closes(conn, t, 120)
        if len(cl) > 60:
            rets[t] = cl.pct_change()
    for p in pos:
        if p["ticker"] == ticker:
            continue
        rho = limits._corr(rets.get(ticker), rets.get(p["ticker"]))
        if rho is not None and rho > lctx.max_corr:
            warn.append(f"Läuft stark mit {p['ticker']} (Korrelation {de(rho, 2)}, Limit {de(lctx.max_corr, 2)}).")
    return {"block": out, "warn": warn}
