"""Profile mit Startkapital, offene Positionen, Käufe und Verkäufe (inkl. Gebühren und Steuer)."""
from __future__ import annotations

import math
import sqlite3
from contextlib import nullcontext
from datetime import date, datetime

from . import config, fees, tax, tradejournal
from .risk import CLASS_ORDER


class ProfileError(ValueError):
    pass


def create_profile(conn: sqlite3.Connection, name: str, capital: float, broker: str, tariff: str,
                   risk: str = "auto", allow_short: bool = True, horizon: str = "auto",
                   max_risk_class: str = "sehr hoch", church_tax: float = 0.0, allowance: float = 1000.0) -> dict:
    fees.model(broker, tariff)  # prüft Broker/Tarif
    if capital <= 0:
        raise ProfileError("Startkapital muss größer als 0 sein")
    if risk != "auto":
        r = float(risk)
        if not 0 < r <= 10:
            raise ProfileError("Risiko pro Trade muss zwischen 0 und 10 % liegen oder 'auto' sein")
        risk = str(r)
    if max_risk_class not in CLASS_ORDER:
        raise ProfileError(f"Risikoklasse muss eine von {', '.join(CLASS_ORDER)} sein")
    if church_tax not in (0, 0.08, 0.09):
        raise ProfileError("Kirchensteuer: 0, 0.08 oder 0.09")
    if conn.execute("SELECT 1 FROM profiles WHERE name=?", (name,)).fetchone():
        raise ProfileError(f"Profil '{name}' existiert schon")
    conn.execute(
        "INSERT INTO profiles (name, capital, cash, broker, tariff, risk, allow_short, horizon, max_risk_class, "
        "church_tax, allowance, created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (name, capital, capital, broker, tariff, risk, int(allow_short), horizon, max_risk_class,
         church_tax, allowance, datetime.now().isoformat(timespec="seconds")),
    )
    conn.commit()
    return get_profile(conn, name)


def update_profile(conn: sqlite3.Connection, name: str, **changes) -> dict:
    get_profile(conn, name)
    allowed = {"broker", "tariff", "risk", "allow_short", "horizon", "max_risk_class", "church_tax", "allowance",
               "market_light"}
    for key, value in changes.items():
        if value is None:
            continue
        if key not in allowed:
            raise ProfileError(f"Feld {key} kann nicht geändert werden")
        conn.execute(f"UPDATE profiles SET {key}=? WHERE name=?", (value, name))
    p = get_profile(conn, name)
    fees.model(p["broker"], p["tariff"])
    conn.commit()
    return p


def get_profile(conn: sqlite3.Connection, name: str) -> dict:
    row = conn.execute("SELECT * FROM profiles WHERE name=?", (name,)).fetchone()
    if not row:
        raise ProfileError(f"Profil '{name}' nicht gefunden. Anlegen mit: find-stocks profil neu")
    return dict(row)


def list_profiles(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM profiles ORDER BY name")]


def delete_profile(conn: sqlite3.Connection, name: str) -> None:
    get_profile(conn, name)
    for table in ("positions", "trades"):
        conn.execute(f"DELETE FROM {table} WHERE profile=?", (name,))
    conn.execute("DELETE FROM tax_state WHERE profile=?", (name,))
    conn.execute("DELETE FROM profiles WHERE name=?", (name,))
    conn.commit()


def open_positions(conn: sqlite3.Connection, profile: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM positions WHERE profile=? AND open=1 ORDER BY entry_date", (profile,))]


def purchase_value(shares: float, price: float, fx: float) -> float:
    for label, amount in (("Stückzahl", shares), ("Kaufpreis", price), ("Wechselkurs", fx)):
        if not math.isfinite(amount) or amount <= 0:
            raise ProfileError(f"{label} muss eine endliche Zahl größer als 0 sein")
    value = shares * price * fx
    if not math.isfinite(value) or value <= 0:
        raise ProfileError("Kaufwert muss eine endliche Zahl größer als 0 sein")
    return value


def buy(conn: sqlite3.Connection, profile: str, ticker: str, shares: float, price: float, *,
        side: str = "long", instrument: str = "aktie", horizon: str = "swing", setup: str = "",
        stop: float | None = None, tp1: float | None = None, tp2: float | None = None, k: float | None = None,
        currency: str = "EUR", fx: float = 1.0, on: str | None = None, journal: dict | None = None,
        entry_max: float | None = None, confirmed_warnings: list[str] | None = None,
        fee: float | None = None, commit: bool = True) -> dict:
    """Eröffnet eine Position. `price` in Handelswährung, `fx` = EUR je Einheit Handelswährung.
    `fee`: tatsächliche Gebühr (z. B. aus der Broker-Abrechnung) statt der aus dem Tarif berechneten.

    `journal`: Grund, Gefühl, Notiz, nach Plan (siehe tradejournal). `entry_max` (Höchstkurs des Signals) und
    `confirmed_warnings` (bestätigte Limit-Hinweise) dienen nur dazu, Regelabweichungen zu erkennen."""
    value_eur = purchase_value(shares, price, fx)
    p = get_profile(conn, profile)
    fm = fees.model(p["broker"], p["tariff"])
    if instrument == "aktie" and ticker in {e["ticker"] for e in config.settings().get("savings", {}).get("etfs", [])}:
        instrument = "etf"   # Aktien-ETF: steuerlich ein Fonds (Teilfreistellung, allgemeiner Verlusttopf)
    fee = fm.order_fee(value_eur) if fee is None else float(fee)
    cost = value_eur + fee
    if not math.isfinite(cost) or not math.isfinite(fee) or fee < 0:
        raise ProfileError("Kaufkosten müssen endlich sein und die Gebühr darf nicht negativ sein")
    on = on or date.today().isoformat()
    with conn if commit else nullcontext():
        debit = conn.execute("UPDATE profiles SET cash=cash-? WHERE name=? AND cash+1e-6>=?",
                             (cost, profile, cost))
        if debit.rowcount != 1:
            cash = get_profile(conn, profile)["cash"]
            de = lambda v, d=2: f"{v:,.{d}f}".replace(",", " ").replace(".", ",").replace(" ", ".")  # noqa: E731
            sym = "$" if currency == "USD" else currency if currency != "EUR" else "€"
            raise ProfileError(f"Nicht genug Cash: {de(shares, 3).rstrip('0').rstrip(',')} × {de(price)} {sym} = "
                               f"{de(cost)} € inkl. Gebühr, frei {de(cash)} €")
        cur = conn.execute(
            "INSERT INTO positions (profile, ticker, side, instrument, shares, entry_price, entry_fee, entry_date, "
            "horizon, setup, stop, initial_stop, tp1, tp2, k, highest, lowest, currency, fx_entry) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (profile, ticker, side, instrument, shares, price, fee, on, horizon, setup, stop, stop, tp1, tp2, k,
             price, price, currency, fx),
        )
        tr = conn.execute("INSERT INTO trades (profile, position_id, ticker, side, instrument, action, shares, price, fee, date, reason) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (profile, cur.lastrowid, ticker, side, instrument, "kauf", shares, price, fee, on, setup))
        tradejournal.save(conn, tr.lastrowid, journal, commit=False, flags=tradejournal.buy_flags(
            side=side, price=price, stop=stop, entry_max=entry_max, confirmed_warnings=confirmed_warnings,
            instrument=instrument, horizon=horizon))
    return {**dict(conn.execute("SELECT * FROM positions WHERE id=?", (cur.lastrowid,)).fetchone()), "trade_id": tr.lastrowid}


def find_position(conn: sqlite3.Connection, profile: str, ticker: str, *, securities_only: bool = False) -> dict:
    eligible = " AND side='long' AND instrument IN ('aktie','etf')" if securities_only else ""
    row = conn.execute("SELECT * FROM positions WHERE profile=? AND ticker=? AND open=1" + eligible + " ORDER BY id LIMIT 1",
                       (profile, ticker)).fetchone()
    if not row:
        raise ProfileError(f"Keine offene Position {ticker} im Profil {profile}")
    return dict(row)


def preview_sell(conn: sqlite3.Connection, pos: dict, price: float, fx: float = 1.0,
                 shares: float | None = None, fee: float | None = None) -> dict:
    """Ergebnis eines Verkaufs berechnen, ohne zu buchen. `fee`: tatsächliche Gebühr statt Tarif."""
    p = get_profile(conn, pos["profile"])
    fm = fees.model(p["broker"], p["tariff"])
    shares = pos["shares"] if shares is None else min(shares, pos["shares"])
    frac = shares / pos["shares"]
    entry_eur = pos["entry_price"] * pos["fx_entry"]
    exit_eur = price * fx
    value = shares * exit_eur
    fee = fm.order_fee(value) if fee is None else float(fee)
    sign = 1 if pos["side"] == "long" else -1
    gross = sign * shares * (exit_eur - entry_eur)
    net_before_tax = gross - fee - pos["entry_fee"] * frac
    is_stock = pos["instrument"] == "aktie"
    year = date.today().year
    t = tax.estimate(conn, p, year, tax.taxable_part(net_before_tax, pos["instrument"]), is_stock)
    # Cash-Rückfluss: Long = Verkaufserlös; Short (über Zertifikat, vereinfacht) = Einsatz + Ergebnis
    cash_back = (value if pos["side"] == "long" else shares * entry_eur + gross) - fee
    return {"shares": shares, "fee": round(fee, 2), "gross": round(gross, 2),
            "net_before_tax": round(net_before_tax, 2), "tax": t.tax,
            "tax_note": (f"{tax.FUND_EXEMPTION[pos['instrument']] * 100:.0f} % Teilfreistellung; " + t.note
                         if pos["instrument"] in tax.FUND_EXEMPTION and net_before_tax else t.note),
            "value": round(value, 2), "cost": round(shares * entry_eur + pos["entry_fee"] * frac, 2),
            "net": round(net_before_tax - t.tax, 2), "cash_back": round(cash_back, 2), "is_stock": is_stock,
            "pct": round(net_before_tax / (shares * entry_eur) * 100, 2) if entry_eur else None}


def sell(conn: sqlite3.Connection, profile: str, ticker: str, price: float, fx: float = 1.0,
         shares: float | None = None, reason: str = "manuell", on: str | None = None,
         journal: dict | None = None, empfehlung: str | None = None, fee: float | None = None,
         actual_tax: float | None = None, *, commit: bool = True, securities_only: bool = False) -> dict:
    """Verkauf buchen. `empfehlung`: was die App in dem Moment riet (halten, stop, verkaufen, teilverkauf).

    `fee` und `actual_tax`: tatsächliche Gebühr und einbehaltene Steuer laut Broker-Abrechnung (negativ = Erstattung).
    Verlusttöpfe und Freibetrag rechnet die App weiter selbst; die gezahlte Steuer im Jahresstand wird auf den
    Betrag der Abrechnung korrigiert."""
    pos = find_position(conn, profile, ticker, securities_only=securities_only)
    pv = preview_sell(conn, pos, price, fx, shares, fee=fee)
    p = get_profile(conn, profile)
    on = on or date.today().isoformat()
    t = tax.realize(conn, p, int(on[:4]), tax.taxable_part(pv["net_before_tax"], pos["instrument"]), pv["is_stock"],
                    commit=False)
    if actual_tax is not None:
        conn.execute("UPDATE tax_state SET tax_paid=tax_paid+? WHERE profile=? AND year=?",
                     (round(actual_tax, 2) - t.tax, profile, int(on[:4])))
        t = tax.TaxResult(round(actual_tax, 2), t.taxable, t.allowance_used, "laut Abrechnung des Brokers")
    remaining = pos["shares"] - pv["shares"]
    if remaining <= 1e-9:
        conn.execute("UPDATE positions SET open=0, shares=0 WHERE id=?", (pos["id"],))
    else:
        frac_left = remaining / pos["shares"]
        conn.execute("UPDATE positions SET shares=?, entry_fee=?, tp1_done=1 WHERE id=?",
                     (remaining, pos["entry_fee"] * frac_left, pos["id"]))
    conn.execute("UPDATE profiles SET cash=cash+? WHERE name=?", (pv["cash_back"] - t.tax, profile))
    tr = conn.execute("INSERT INTO trades (profile, position_id, ticker, side, instrument, action, shares, price, fee, date, "
                      "gross_pnl, tax, net_pnl, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (profile, pos["id"], ticker, pos["side"], pos["instrument"], "verkauf", pv["shares"], price,
                       pv["fee"], on, pv["gross"], t.tax, pv["net_before_tax"] - t.tax, reason))
    j = dict(journal or {})
    if not j.get("grund") and reason in tradejournal.VERKAUF_GRUENDE:
        j["grund"] = reason
    tradejournal.save(conn, tr.lastrowid, j, empfehlung=empfehlung, commit=False,
                      flags=tradejournal.sell_flags(pos, price, empfehlung, j.get("grund")))
    if commit:
        conn.commit()
    return {**pv, "tax": t.tax, "tax_note": t.note, "net": round(pv["net_before_tax"] - t.tax, 2), "trade_id": tr.lastrowid}


def update_stop(conn: sqlite3.Connection, position_id: int, stop: float, highest: float | None = None,
                lowest: float | None = None) -> None:
    conn.execute("UPDATE positions SET stop=?, highest=COALESCE(?, highest), lowest=COALESCE(?, lowest) WHERE id=?",
                 (stop, highest, lowest, position_id))
    conn.commit()


def trades(conn: sqlite3.Connection, profile: str, limit: int = 50) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM trades WHERE profile=? ORDER BY id DESC LIMIT ?", (profile, limit))]
