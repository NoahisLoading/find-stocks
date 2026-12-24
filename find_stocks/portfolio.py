"""Profile mit Startkapital, offene Positionen, Käufe und Verkäufe (inkl. Gebühren und Steuer)."""
from __future__ import annotations

import math
import sqlite3
from contextlib import nullcontext
from datetime import date, datetime

from . import config, fees, rules, sql, tax, tradejournal
from .risk import CLASS_ORDER


class ProfileError(ValueError):
    pass


def create_profile(conn: sqlite3.Connection, name: str, capital: float, broker: str, tariff: str,
                   risk: str = "auto", allow_short: bool = True, horizon: str = "auto",
                   max_risk_class: str = "sehr hoch", church_tax: float = 0.0, allowance: float = 1000.0) -> dict:
    fees.model(broker, tariff)  # prüft Broker/Tarif
    if not isinstance(name, str) or not name.strip():
        raise ProfileError("Profilname darf nicht leer sein")
    if isinstance(capital, bool):
        raise ProfileError("Startkapital muss eine Zahl sein")
    try:
        capital = float(capital)
    except (TypeError, ValueError):
        raise ProfileError("Startkapital muss eine Zahl sein") from None
    if not math.isfinite(capital) or capital <= 0:
        raise ProfileError("Startkapital muss eine endliche Zahl größer als 0 sein")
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


# Ausstieg je Profil: Start in R (NULL = aus) und Abstand in ATR (NULL = automatisch), siehe db._ADDED_COLUMNS
_R_FELDER = ("trail_from_r", "tp1_r", "tp_trail_r")
_K_FELDER = ("trail_k", "tp_trail_k")
AB_KAUF = "kauf"     # trail_from_r: Trailing-Stop vom ersten Tag an (gespeichert als 0)


def update_profile(conn: sqlite3.Connection, name: str, **changes) -> dict:
    get_profile(conn, name)
    allowed = {"broker", "tariff", "risk", "allow_short", "horizon", "max_risk_class", "church_tax", "allowance",
               "market_light", "sell_target_r", "autopilot", *_R_FELDER, *_K_FELDER}
    for key, value in changes.items():
        if value is None:
            continue
        if key in _R_FELDER + _K_FELDER and value in ("", 0, 0.0, "0", "aus", "auto", False):
            conn.execute(f"UPDATE profiles SET {key}=NULL WHERE name=?", (name,))   # aus bzw. Abstand automatisch
            continue
        if key not in allowed:
            raise ProfileError(f"Feld {key} kann nicht geändert werden")
        value = check_field(key, value)
        conn.execute(f"UPDATE profiles SET {key}=? WHERE name=?", (value, name))
    p = get_profile(conn, name)
    fees.model(p["broker"], p["tariff"])
    conn.commit()
    return p


PROFILE_HORIZONS = ("auto", "kurz", "swing", "mittel")


def check_field(key: str, value):
    """Prüft einen Profilwert wie beim Anlegen, damit App und Terminal nichts Ungültiges speichern."""
    if key == "risk":
        if str(value) == "auto":
            return "auto"
        try:
            r = float(str(value).replace(",", "."))
        except ValueError:
            raise ProfileError("Risiko pro Trade muss eine Zahl oder 'auto' sein") from None
        if not math.isfinite(r) or not 0 < r <= 10:
            raise ProfileError("Risiko pro Trade muss zwischen 0 und 10 % liegen oder 'auto' sein")
        return str(r)
    if key == "max_risk_class" and value not in CLASS_ORDER:
        raise ProfileError(f"Risikoklasse muss eine von {', '.join(CLASS_ORDER)} sein")
    if key == "horizon" and value not in PROFILE_HORIZONS:
        raise ProfileError(f"Horizont muss einer von {', '.join(PROFILE_HORIZONS)} sein")
    if key == "church_tax" and round(float(value), 4) not in (0, 0.08, 0.09):
        raise ProfileError("Kirchensteuer: 0, 0.08 oder 0.09")
    if key in ("allow_short", "market_light", "autopilot"):
        return int(bool(value))
    if key == "trail_from_r" and value == AB_KAUF:
        return 0.0
    if key in _K_FELDER:
        try:
            k = float(str(value).replace(",", "."))
        except ValueError:
            raise ProfileError(f"{key}: keine Zahl (Vielfaches der ATR, z. B. 2)") from None
        if not math.isfinite(k) or not 1 <= k <= 10:
            raise ProfileError("Abstand muss zwischen 1 und 10 ATR liegen")
        return k
    if key in _R_FELDER:
        try:
            r = float(str(value).replace(",", "."))
        except ValueError:
            raise ProfileError(f"{key}: keine Zahl (Vielfaches von R, z. B. 2)") from None
        if not math.isfinite(r) or not 0 < r <= 20:
            raise ProfileError(f"{key} muss zwischen 0 und 20 R liegen (0 = aus)")
        return r
    return value


def set_capital(conn: sqlite3.Connection, name: str, capital: float) -> dict:
    """Startkapital korrigieren. Cash ändert sich um denselben Betrag; spätere Ein- und Auszahlungen bleiben."""
    p = get_profile(conn, name)
    if isinstance(capital, bool):
        raise ProfileError("Startkapital muss eine Zahl sein")
    try:
        capital = float(capital)
    except (TypeError, ValueError):
        raise ProfileError("Startkapital muss eine Zahl sein") from None
    if not math.isfinite(capital) or capital <= 0:
        raise ProfileError("Startkapital muss eine endliche Zahl größer als 0 sein")
    delta = capital - float(p["capital"])
    if float(p["cash"]) + delta < -1e-6:
        rest = f"{float(p['cash']) + delta:.2f}".replace(".", ",")
        raise ProfileError(f"Startkapital zu klein: Cash würde negativ ({rest} €). "
                           "Erst Positionen verkaufen oder eine Auszahlung buchen.")
    conn.execute("UPDATE profiles SET capital=?, cash=cash+? WHERE name=?", (capital, delta, name))
    conn.commit()
    return get_profile(conn, name)


def get_profile(conn: sqlite3.Connection, name: str) -> dict:
    row = conn.execute("SELECT * FROM profiles WHERE name=?", (name,)).fetchone()
    if not row:
        raise ProfileError(f"Profil '{name}' nicht gefunden. Anlegen mit: find-stocks profil neu")
    return dict(row)


def list_profiles(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM profiles ORDER BY name")]


def _profile_tables(conn: sqlite3.Connection) -> list[str]:
    """Alle Tabellen mit einer Spalte 'profile' (Positionen, Trades, Watchlist, Sparpläne, Hinweise, ...)."""
    names = [t for t in sql.tables(conn) if t != "profiles"]
    return [t for t in names if any(c[1] == "profile" for c in conn.execute(f'PRAGMA table_info("{t}")'))]


def profile_usage(conn: sqlite3.Connection, name: str) -> dict:
    """Was beim Löschen mit wegfällt: offene Positionen, Trades, Watchlist, Sparpläne und alle Zeilen."""
    get_profile(conn, name)
    counts = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}" WHERE profile=?', (name,)).fetchone()[0]
              for t in _profile_tables(conn)}
    open_pos = len(open_positions(conn, name))
    return {"name": name, "open_positions": open_pos, "trades": counts.get("trades", 0),
            "watchlist": counts.get("watchlist", 0), "savings_plans": counts.get("savings_plans", 0),
            "rows": sum(counts.values()), "tables": {t: n for t, n in counts.items() if n}}


def _profile_extras(conn: sqlite3.Connection, name: str) -> dict:
    """Zeilen ohne Spalte 'profile', die trotzdem am Profil hängen: Einstellungen je Profil in user_state
    (Schlüssel '<art>:<profil>', z. B. cash_zinsen, ical_token, rebalancing_last), Kalender-Links des Profils
    und Kapitalmaßnahmen (Splits, Dividenden) seiner Positionen."""
    from . import db
    have = set(sql.tables(conn))
    out: dict = {}
    if "user_state" in have:
        out["user_state"] = [{"key": k, "value": v} for k, v in conn.execute("SELECT key, value FROM user_state")
                             if ":" in k and k.split(":", 1)[1] == name]
    if "ical_links" in have:
        out["ical_links"] = [dict(r) for r in conn.execute(
            "SELECT * FROM ical_links WHERE owner=? AND depot=?", (db.current_user(), name))]
    if "corp_actions" in have:
        out["corp_actions"] = [dict(r) for r in conn.execute(
            "SELECT * FROM corp_actions WHERE position_id IN (SELECT id FROM positions WHERE profile=?)", (name,))]
    return out


def delete_profile(conn: sqlite3.Connection, name: str, backup: bool = True) -> dict:
    """Löscht das Profil und alles, was daran hängt. Vorher landet eine Kopie als JSON in
    <home>/geloeschte_profile/, damit ein Versehen nicht alles kostet. Alles oder nichts (eine Transaktion)."""
    import json

    from . import db
    prof = get_profile(conn, name)
    tables = _profile_tables(conn)
    extras = _profile_extras(conn, name)
    path = None
    if backup:
        dump = {"profile": prof, "deleted": datetime.now().isoformat(timespec="seconds"),
                "tables": {t: [dict(zip([d[0] for d in cur.description], r)) for r in cur.fetchall()]
                           for t in tables for cur in [conn.execute(f'SELECT * FROM "{t}" WHERE profile=?', (name,))]}}
        dump["tables"].update({t: rows for t, rows in extras.items()})
        folder = backup_folder()
        folder.mkdir(parents=True, exist_ok=True)
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name) or "profil"
        path = folder / f"{safe}-{datetime.now():%Y%m%d-%H%M%S}.json"
        path.write_text(json.dumps(dump, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    with db.transaction(conn):
        if "corp_actions" in extras:   # vor den Positionen, sonst sind die ids weg
            conn.execute("DELETE FROM corp_actions WHERE position_id IN (SELECT id FROM positions WHERE profile=?)",
                         (name,))
        for row in extras.get("user_state", []):
            conn.execute("DELETE FROM user_state WHERE key=?", (row["key"],))
        if "ical_links" in extras:
            conn.execute("DELETE FROM ical_links WHERE owner=? AND depot=?", (db.current_user(), name))
        for table in tables:
            conn.execute(f'DELETE FROM "{table}" WHERE profile=?', (name,))
        conn.execute("DELETE FROM profiles WHERE name=?", (name,))
    # Server: kein Pfad des Servers an den Browser, nur der Dateiname
    shown = (path.name if _multi() else str(path)) if path else None
    return {"ok": True, "name": name, "backup": shown}


def _multi() -> bool:
    import os
    return os.environ.get("FIND_STOCKS_MODE", "single") != "single"


def backup_folder(user: str | None = None):
    """Ordner der Sicherungen gelöschter Profile. Server: je Kunde ein Unterordner (Datenschutz: wird beim
    endgültigen Löschen des Kontos mit entfernt, datenschutz.purge)."""
    from . import db
    folder = config.home_dir() / "geloeschte_profile"
    if not _multi() and user is None:
        return folder
    uid = user or db.current_user()
    return folder / ("".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in uid) or "kunde")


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


def parse_amount(value, label: str) -> float:
    """Zahl aus einem Eingabefeld („1.234,5“, „0,5“ oder 0.5), sonst eine deutsche Meldung statt eines Python-Fehlers."""
    text = str("" if value is None else value).strip()
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        number = float(text)
    except ValueError:
        number = math.nan
    if not math.isfinite(number):
        raise ProfileError(f"{label}: bitte eine Zahl eintragen")
    return number


def check_stop(side: str, price: float, stop: float | None) -> None:
    """Der Stop beim Kauf begrenzt den Verlust: Long unter dem Kaufkurs, Short darüber."""
    if stop is None:
        return
    if not math.isfinite(stop) or stop <= 0:
        raise ProfileError("Stop muss eine Zahl größer als 0 sein")
    if side == "short" and stop <= price:
        raise ProfileError("Der Stop muss bei Short über dem Kaufkurs liegen")
    if side != "short" and stop >= price:
        raise ProfileError("Der Stop muss unter dem Kaufkurs liegen")


def _security_name(conn: sqlite3.Connection, ticker: str) -> str | None:
    if "securities" not in sql.tables(conn):
        return None
    row = conn.execute("SELECT name FROM securities WHERE ticker=?", (ticker,)).fetchone()
    return row["name"] if row else None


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
    instrument = rules.refine_instrument(conn, ticker, instrument)   # Sparplan-/Fondsname: etf, fonds oder etc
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
            "horizon, setup, stop, initial_stop, tp1, tp2, k, highest, lowest, currency, fx_entry, stop_since) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (profile, ticker, side, instrument, shares, price, fee, on, horizon, setup, stop, stop, tp1, tp2, k,
             price, price, currency, fx, max(on, date.today().isoformat())),
        )
        tr = conn.execute("INSERT INTO trades (profile, position_id, ticker, side, instrument, action, shares, price, fee, date, reason) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (profile, cur.lastrowid, ticker, side, instrument, "kauf", shares, price, fee, on, setup))
        tradejournal.save(conn, tr.lastrowid, journal, commit=False, flags=tradejournal.buy_flags(
            side=side, price=price, stop=stop, entry_max=entry_max, confirmed_warnings=confirmed_warnings,
            instrument=instrument, horizon=horizon))
    return {**dict(conn.execute("SELECT * FROM positions WHERE id=?", (cur.lastrowid,)).fetchone()), "trade_id": tr.lastrowid}


def find_position(conn: sqlite3.Connection, profile: str, ticker: str, position_id: int | None = None, *,
                  securities_only: bool = False) -> dict:
    """Offene Position eines Tickers: mit `position_id` genau dieses Kauflos, sonst das älteste (FIFO).
    `securities_only`: nur direkt gehaltene Long-Aktien/ETFs (TR-Import)."""
    eligible = " AND side='long' AND instrument IN ('aktie','etf','fonds','etc')" if securities_only else ""
    if position_id is not None:
        row = conn.execute("SELECT * FROM positions WHERE profile=? AND ticker=? AND open=1 AND id=?" + eligible,
                           (profile, ticker, int(position_id))).fetchone()
    else:
        row = conn.execute("SELECT * FROM positions WHERE profile=? AND ticker=? AND open=1" + eligible
                           + " ORDER BY entry_date, id LIMIT 1", (profile, ticker)).fetchone()
    if not row:
        raise ProfileError(f"Keine offene Position {ticker} im Profil {profile}")
    return dict(row)


def _check_shares(shares: float | None, available: float) -> None:
    """Stückzahl für einen Verkauf prüfen: größer 0 und nicht mehr als offen (statt still zu kürzen)."""
    if shares is None:
        return
    if not shares > 0:
        raise ProfileError("Stückzahl muss größer als 0 sein")
    if shares > available + 1e-9:
        de = f"{available:,.3f}".rstrip("0").rstrip(".").replace(",", " ").replace(".", ",").replace(" ", ".")
        raise ProfileError(f"Nur {de} Stück offen, mehr kann nicht verkauft werden")


def preview_sell(conn: sqlite3.Connection, pos: dict, price: float, fx: float = 1.0,
                 shares: float | None = None, fee: float | None = None, on: str | None = None) -> dict:
    """Ergebnis eines Verkaufs berechnen, ohne zu buchen. `fee`: tatsächliche Gebühr statt Tarif.
    `on`: Verkaufstag (ISO); die Steuer rechnet gegen den Jahresstand dieses Jahres (Standard: heute)."""
    p = get_profile(conn, pos["profile"])
    fm = fees.model(p["broker"], p["tariff"])
    _check_shares(shares, pos["shares"])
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
    year = int(on[:4]) if on else date.today().year
    # § 19 Abs. 1 Satz 3 InvStG: Gewinn mindert sich um die schon versteuerten Vorabpauschalen der verkauften Anteile
    from . import vorabpauschale
    vap = vorabpauschale.deduction(conn, pos, shares)
    t = tax.estimate(conn, p, year, tax.taxable_part(net_before_tax - vap, pos["instrument"]), is_stock)
    note = t.note
    if vap:
        note = f"{tax._de(vap)} € Vorabpauschale abgezogen; " + note
    # Cash-Rückfluss: Long = Verkaufserlös; Short (über Zertifikat, vereinfacht) = Einsatz + Ergebnis
    cash_back = (value if pos["side"] == "long" else shares * entry_eur + gross) - fee
    return {"shares": shares, "fee": round(fee, 2), "gross": round(gross, 2),
            "net_before_tax": round(net_before_tax, 2), "tax": t.tax, "vorabpauschale": vap,
            "tax_note": (f"{tax.FUND_EXEMPTION[pos['instrument']] * 100:.0f} % Teilfreistellung; " + note
                         if tax.FUND_EXEMPTION.get(pos["instrument"]) and net_before_tax else note),
            "value": round(value, 2), "cost": round(shares * entry_eur + pos["entry_fee"] * frac, 2),
            "net": round(net_before_tax - t.tax, 2), "cash_back": round(cash_back, 2), "is_stock": is_stock,
            "pct": round(net_before_tax / (shares * entry_eur) * 100, 2) if entry_eur else None}


def sell(conn: sqlite3.Connection, profile: str, ticker: str, price: float, fx: float = 1.0,
         shares: float | None = None, reason: str = "manuell", on: str | None = None,
         journal: dict | None = None, empfehlung: str | None = None, fee: float | None = None,
         actual_tax: float | None = None, position_id: int | None = None, *, commit: bool = True,
         securities_only: bool = False) -> dict:
    """Verkauf buchen. `empfehlung`: was die App in dem Moment riet (halten, stop, verkaufen, teilverkauf).

    `fee` und `actual_tax`: tatsächliche Gebühr und einbehaltene Steuer laut Broker-Abrechnung (negativ = Erstattung).
    Verlusttöpfe und Freibetrag rechnet die App weiter selbst; die gezahlte Steuer im Jahresstand wird auf den
    Betrag der Abrechnung korrigiert.

    `position_id`: genau dieses Kauflos verkaufen (Verkaufsdialog im Depot). Ohne sie gilt FIFO nach Kaufdatum (§ 20
    Abs. 4 Satz 7 EStG), nicht nach Eintragung (nachgetragene ältere Käufe): Ist die Stückzahl
    größer als das älteste Kauflos, wird über die folgenden Kauflose desselben Tickers weiterverkauft, mit einer
    Ordergebühr für den ganzen Verkauf. Mehr Stück als offen werden abgewiesen statt still gekürzt."""
    if not math.isfinite(price) or price < 0:
        raise ProfileError("Verkaufskurs darf nicht negativ sein")
    if position_id is not None:
        return _sell_lot(conn, profile, find_position(conn, profile, ticker, position_id,
                                                      securities_only=securities_only),
                         price, fx, shares, reason, on, journal, empfehlung, fee, actual_tax, commit)
    eligible = " AND side='long' AND instrument IN ('aktie','etf','fonds','etc')" if securities_only else ""
    lots = [dict(r) for r in conn.execute(
        "SELECT * FROM positions WHERE profile=? AND ticker=? AND open=1" + eligible + " ORDER BY entry_date, id",
        (profile, ticker))]
    if not lots:
        raise ProfileError(f"Keine offene Position {ticker} im Profil {profile}")
    _check_shares(shares, sum(p["shares"] for p in lots))
    if shares is None or shares <= lots[0]["shares"] + 1e-9:
        return _sell_lot(conn, profile, lots[0], price, fx, shares, reason, on, journal, empfehlung, fee, actual_tax,
                         commit)
    if fee is None:   # eine Order beim Broker, also eine Gebühr, anteilig auf die Kauflose verteilt
        p = get_profile(conn, profile)
        fee = fees.model(p["broker"], p["tariff"]).order_fee(shares * price * fx)
    parts, left = [], shares
    for pos in lots:
        if left <= 1e-9:
            break
        part = min(left, pos["shares"])
        share = part / shares
        parts.append(_sell_lot(conn, profile, pos, price, fx, part, reason, on, journal, empfehlung, fee * share,
                               None if actual_tax is None else actual_tax * share, False))
        left -= part
    if commit:   # alle Kauflose einer Order gemeinsam buchen
        conn.commit()
    out = {k: round(sum(r[k] for r in parts), 2)
           for k in ("fee", "gross", "net_before_tax", "tax", "value", "cost", "net", "cash_back", "vorabpauschale")}
    cost_ex_fee = sum(r["shares"] * pos["entry_price"] * pos["fx_entry"] for r, pos in zip(parts, lots))
    return {**out, "shares": sum(r["shares"] for r in parts), "is_stock": parts[0]["is_stock"],
            "tax_note": "; ".join(dict.fromkeys(r["tax_note"] for r in parts if r["tax_note"])),
            "pct": round(out["net_before_tax"] / cost_ex_fee * 100, 2) if cost_ex_fee else None,
            "trade_id": parts[-1]["trade_id"], "trade_ids": [r["trade_id"] for r in parts], "lots": len(parts)}


def _sell_lot(conn: sqlite3.Connection, profile: str, pos: dict, price: float, fx: float, shares: float | None,
              reason: str, on: str | None, journal: dict | None, empfehlung: str | None, fee: float | None,
              actual_tax: float | None, commit: bool = True) -> dict:
    """Ein einzelnes Kauflos verkaufen, als eine Buchung: Steuerstand, Position, Cash, Trade und Journal gemeinsam
    oder gar nicht. `commit=False`: der Aufrufer schreibt fest (sell mit mehreren Kauflosen)."""
    from . import db
    with db.transaction(conn, commit=commit):
        return _sell_lot_buchen(conn, profile, pos, price, fx, shares, reason, on, journal, empfehlung, fee,
                                actual_tax, False)


def _sell_lot_buchen(conn: sqlite3.Connection, profile: str, pos: dict, price: float, fx: float, shares: float | None,
              reason: str, on: str | None, journal: dict | None, empfehlung: str | None, fee: float | None,
              actual_tax: float | None, commit: bool = True) -> dict:
    """Ein einzelnes Kauflos (ganz oder teilweise) verkaufen und buchen."""
    ticker = pos["ticker"]
    on = on or date.today().isoformat()
    # `pos` wurde vor der Transaktion gelesen. Erste Anweisung ist deshalb ein Schreibzugriff: Er wartet auf einen
    # parallelen Verkauf (Doppelklick, zweites Gerät) und trifft danach nur, wenn der Bestand noch der gelesene ist.
    # Sonst würde dasselbe Kauflos zweimal gutgeschrieben.
    if conn.execute("UPDATE positions SET open=1 WHERE id=? AND open=1 AND ABS(shares-?)<1e-9",
                    (pos["id"], pos["shares"])).rowcount != 1:
        raise ProfileError(f"{ticker} wurde gerade schon verkauft oder geändert. Bitte die Ansicht neu laden.")
    pv = preview_sell(conn, pos, price, fx, shares, fee=fee, on=on)
    p = get_profile(conn, profile)
    t = tax.realize(conn, p, int(on[:4]), tax.taxable_part(pv["net_before_tax"] - pv["vorabpauschale"],
                                                          pos["instrument"]), pv["is_stock"], commit=False)
    if pv["vorabpauschale"]:
        from . import vorabpauschale
        vorabpauschale.consume(conn, pos, pv["shares"])
        t = tax.TaxResult(t.tax, t.taxable, t.allowance_used,
                          f"{tax._de(pv['vorabpauschale'])} € Vorabpauschale abgezogen; " + t.note)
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
    conn.execute("UPDATE positions SET stop_since=CASE WHEN stop=? THEN stop_since ELSE ? END, stop=?, "
                 "highest=COALESCE(?, highest), lowest=COALESCE(?, lowest) WHERE id=?",
                 (stop, date.today().isoformat(), stop, highest, lowest, position_id))
    conn.commit()


def trades(conn: sqlite3.Connection, profile: str, limit: int = 50) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM trades WHERE profile=? ORDER BY id DESC LIMIT ?", (profile, limit))]
