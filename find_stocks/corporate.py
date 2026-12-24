"""Kapitalmaßnahmen für offene Positionen: Aktiensplits anpassen, Dividenden gutschreiben, Datensicherung.

Splits: Die Kursdaten von Yahoo sind split-bereinigt. Ohne Anpassung stünden Einstieg, Stop und Ziele einer offenen
Position nach einem Split im alten Maßstab, und die App würde einen falschen Stop-Bruch melden.

Dividenden (Long-Aktien und ausschüttende ETFs): Gutschrift am Ex-Tag (der Broker zahlt meist einige Tage später).
Ist der Zahltag bekannt, steht die Buchung auf dem Zahltag und die Steuer zählt in dessen Jahr (Zufluss, § 11 EStG).
Steuer wie im Dividenden-Kalender (dividends.net_dividend): Quellensteuer je Sitzland, angerechnet auf die deutsche
Abgeltungssteuer; Rest über Freibetrag und allgemeinen Verlusttopf wie beim Broker. Schätzung, keine Steuerberatung.
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from . import config, data, db, dividends, portfolio, tax
from . import sql

# Auf dem Server (Postgres) ist die Tabelle kundengetrennt (mandanten.EXTRA_USER_TABLES): Spalte user_id mit dem
# Kunden der Sitzung als Standard, Row-Level-Security; der Bestand bekommt den Kunden seiner Position.
SCHEMA = """
CREATE TABLE IF NOT EXISTS corp_actions (
    position_id INTEGER NOT NULL, kind TEXT NOT NULL, day TEXT NOT NULL, value REAL, amount_eur REAL, tax_eur REAL,
    created TEXT NOT NULL, PRIMARY KEY (position_id, kind, day)
);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(SCHEMA)


def _yf_actions(ticker: str) -> tuple[pd.Series, pd.Series]:
    import yfinance as yf

    t = yf.Ticker(ticker)
    sp, dv = t.splits, t.dividends
    norm = lambda s: s.set_axis(pd.to_datetime(s.index).tz_localize(None).normalize()) if len(s) else s  # noqa: E731
    return norm(sp if sp is not None else pd.Series(dtype=float)), norm(dv if dv is not None else pd.Series(dtype=float))


def apply_split(conn: sqlite3.Connection, pos: dict, day: str, ratio: float) -> bool:
    """Position an einen Split anpassen (ratio 10 = aus 1 Aktie werden 10). Gibt True zurück, wenn neu angewandt."""
    ensure_schema(conn)
    if ratio <= 0 or ratio == 1:
        return False
    with db.transaction(conn):   # Merker und Anpassung gemeinsam oder gar nicht
        cur = sql.insert_ignore(conn, "corp_actions", (pos["id"], "split", day, ratio, datetime.now().isoformat(timespec="seconds")),
                               ("position_id", "kind", "day", "value", "created"))
        if not cur.rowcount:
            return False
        conn.execute("UPDATE positions SET shares=shares*?, entry_price=entry_price/?, stop=stop/?, initial_stop=initial_stop/?, "
                     "tp1=tp1/?, tp2=tp2/?, highest=highest/?, lowest=lowest/? WHERE id=?",
                     (ratio, ratio, ratio, ratio, ratio, ratio, ratio, ratio, pos["id"]))
    return True


def splits(conn: sqlite3.Connection) -> dict[int, list[tuple[str, float]]]:
    """Übernommene Splits je Position: {position_id: [(Tag, Verhältnis), ...]}."""
    if "corp_actions" not in sql.tables(conn):   # Tabelle gibt es erst nach dem ersten Tageslauf
        return {}
    out: dict[int, list[tuple[str, float]]] = {}
    for r in conn.execute("SELECT position_id, day, value FROM corp_actions WHERE kind='split'"):
        if r["value"] and r["value"] > 0:
            out.setdefault(r["position_id"], []).append((str(r["day"])[:10], float(r["value"])))
    return out


def split_adjust(conn: sqlite3.Connection, trs: list[dict], position_id: int | None = None,
                 known: dict | None = None) -> list[dict]:
    """Kauf- und Verkaufs-Trades vor einem Split auf den Maßstab danach umrechnen (wird geändert und zurückgegeben).

    Die Position selbst stellt apply_split schon um, die Trades bleiben im alten Maßstab (Stückzahl, Preis je Stück).
    Kurse sind split-bereinigt; ohne Umrechnung zählen Depotwert und Ergebnis alte Stückzahl × neuen Kurs.
    Stückzahl × Preis (Betrag) bleibt gleich. `position_id`, wenn die Trades keine Spalte position_id haben."""
    known = splits(conn) if known is None else known
    if not known:
        return trs
    for t in trs:
        pid = position_id if position_id is not None else t.get("position_id")
        for day, ratio in known.get(pid, ()):
            if str(t["date"])[:10] < day and t.get("action", "kauf") in ("kauf", "verkauf"):
                t["shares"] = t["shares"] * ratio
                t["price"] = t["price"] / ratio
    return trs


def credit_dividend(conn: sqlite3.Connection, pos: dict, day: str, per_share: float,
                    pay_day: str | None = None) -> dict | None:
    """Dividende gutschreiben (einmal je Position und Ex-Tag). per_share in Handelswährung.
    `pay_day`: Zahltag, wenn bekannt; Buchungstag und Steuerjahr richten sich dann nach ihm (Zufluss)."""
    ensure_schema(conn)
    if pos["side"] != "long" or pos["instrument"] not in ("aktie", "etf", "fonds") or per_share <= 0:
        return None
    if conn.execute("SELECT 1 FROM corp_actions WHERE position_id=? AND kind='dividende' AND day=?",
                    (pos["id"], day)).fetchone():
        return None
    # Schon aus der Broker-Abrechnung eingelesen (trimport): Zahltag liegt bis zu 45 Tage nach dem Ex-Tag
    if conn.execute("SELECT 1 FROM corp_actions WHERE position_id=? AND kind='dividende_tr' AND day BETWEEN ? AND ?",
                    (pos["id"], day, sql.shift_day(day, 45))).fetchone():
        return None
    prof = portfolio.get_profile(conn, pos["profile"])
    fx = data.fx_rate(conn, pos["currency"], pd.Timestamp(day))
    gross = pos["shares"] * per_share * fx
    booked = pay_day if pay_day and pay_day >= day else day
    year = int(booked[:4])
    with db.transaction(conn):   # Steuerstand, Cash, Merker und Buchung gemeinsam oder gar nicht
        st = tax._state(conn, prof["name"], year, prof["allowance"])
        # gleiche Rechnung wie im Dividenden-Kalender (Quellensteuer je Land, Anrechnung, Teilfreistellung bei ETFs)
        r = dividends.net_dividend(st, gross, pos["ticker"], pos["instrument"], prof["allowance"],
                                   prof.get("church_tax", 0.0), conn=conn)
        tax._save(conn, st)
        qst, de_tax, net = r["withholding"], r["tax"], r["net"]
        conn.execute("UPDATE profiles SET cash=cash+? WHERE name=?", (net, prof["name"]))
        conn.execute("INSERT INTO corp_actions (position_id, kind, day, value, amount_eur, tax_eur, created) "
                     "VALUES (?,?,?,?,?,?,?)",
                     (pos["id"], "dividende", day, per_share, net, qst + de_tax, datetime.now().isoformat(timespec="seconds")))
        conn.execute("INSERT INTO trades (profile, position_id, ticker, side, instrument, action, shares, price, fee, date, "
                     "gross_pnl, tax, net_pnl, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (prof["name"], pos["id"], pos["ticker"], "long", pos["instrument"], "dividende", pos["shares"], per_share, 0.0, booked,
                      round(gross, 2), round(qst + de_tax, 2), round(net, 2), "Dividende"))
    return {"gross": round(gross, 2), "withholding": round(qst, 2), "tax": round(de_tax, 2), "net": round(net, 2)}


def _pay_day(conn: sqlite3.Connection, ticker: str, ex: pd.Timestamp) -> str | None:
    """Zahltag zu einem Ex-Tag aus dem Dividenden-Kalender (Yahoo), sonst None."""
    if "dividend_info" not in sql.tables(conn):
        return None
    info = dividends._load(conn, ticker)
    if not info or not info.get("ex_date") or not info.get("pay_date"):
        return None
    if abs((pd.Timestamp(info["ex_date"]) - ex).days) > 4:
        return None
    return str(info["pay_date"])[:10]


def process(conn: sqlite3.Connection, profile: str, add_alert=None, fetch=_yf_actions) -> dict:
    """Tageslauf: Splits und Dividenden aller offenen Positionen eines Profils seit Kauf verarbeiten."""
    ensure_schema(conn)
    out = {"splits": 0, "dividends": 0}
    for pos in portfolio.open_positions(conn, profile):
        try:
            splits, divs = fetch(pos["ticker"])
        except Exception:  # noqa: BLE001  (Yahoo nicht erreichbar: morgen erneut)
            continue
        entry = pd.Timestamp(pos["entry_date"])
        for d, r in splits.items():
            if d > entry and d <= pd.Timestamp.today() and apply_split(conn, pos, d.date().isoformat(), float(r)):
                out["splits"] += 1
                pos = dict(conn.execute("SELECT * FROM positions WHERE id=?", (pos["id"],)).fetchone())
                if add_alert:
                    add_alert(conn, "split", f"{pos['ticker']}: Aktiensplit {float(r):g}:1 übernommen",
                              f"Jetzt {pos['shares']:g} Stück".replace(".", ",") + ("." if pos["stop"] is None else
                              f", Stop {pos['stop']:.2f}".replace(".", ",") + ". Beim Broker prüfen, ob die Stop-Order "
                              "angepasst wurde."), "warn", profile, pos["ticker"])
        for d, v in divs.items():
            # Yahoo-Dividenden sind split-bereinigt; nach einem Split stimmt das mit den angepassten Stückzahlen überein
            if d > entry and d <= pd.Timestamp.today():
                r = credit_dividend(conn, pos, d.date().isoformat(), float(v), _pay_day(conn, pos["ticker"], d))
                if r:
                    out["dividends"] += 1
                    if add_alert:
                        add_alert(conn, "dividende", f"{pos['ticker']}: Dividende {r['net']:.2f} € netto".replace(".", ","),
                                  f"brutto {r['gross']:.2f} €, Quellensteuer {r['withholding']:.2f} €, Steuer {r['tax']:.2f} € "
                                  "(Schätzung, Gutschrift beim Broker einige Tage später)".replace(".", ","),
                                  "info", profile, pos["ticker"])
    return out


def backup(conn: sqlite3.Connection, keep: int = 14) -> Path | None:
    """Tägliche Kopie der Datenbank (SQLite-Online-Backup), die letzten `keep` bleiben."""
    from . import pg
    if pg.is_pg(conn):
        return None   # Postgres sichert der Server selbst (WAL-Archiv, docs/mehrbenutzer-umbau.md)
    folder = config.home_dir() / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"find_stocks-{date.today().isoformat()}.db"
    if not target.exists():
        dst = sqlite3.connect(target)
        with dst:
            conn.backup(dst)
        dst.close()
    olds = sorted(folder.glob("find_stocks-*.db"))
    for f in olds[:-keep]:
        f.unlink()
    return target


def dividends_received(conn: sqlite3.Connection, profile: str, year: int | None = None) -> float:
    ensure_schema(conn)
    q = "SELECT COALESCE(SUM(net_pnl),0) FROM trades WHERE profile=? AND action='dividende'"
    args: list = [profile]
    if year:
        q += " AND substr(date,1,4)=?"
        args.append(str(year))
    return float(conn.execute(q, args).fetchone()[0])

