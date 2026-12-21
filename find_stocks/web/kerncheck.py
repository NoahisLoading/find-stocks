"""Kern-Check: belegte Stellschrauben für den ETF-Kern als Rechnung, ohne Kauf- oder Verkaufsempfehlung.

Rechtlicher Umbau: kein bestimmter Fonds als Alternative, kein Verkaufsbetrag als Aufgabe, nur Zahlen und Testergebnisse.

Jeder Punkt rechnet mit den Daten des Profils und nennt, was er im Backtest bringt (docs/kern-optimierung.md,
Welt-ETF in Euro 2004–2026). Status: "ok" (passt), "tipp" (lohnt sich), "achtung" (kostet sicher Geld).

1. Kauf über Sparplan statt Einzelorder (Ordergebühr bei kleinen Beträgen)
2. Laufende Kosten (TER) des Kerns gegen den günstigsten Welt-ETF der Liste
3. Sparplan-Rhythmus und Ausführungstag, Saveback-Mindestrate bei Trade Republic
4. Freistellungsauftrag eingetragen?
5. Vorabpauschale im Januar: Schätzung und ob der Freibetrag sie deckt (gebucht wird sie in vorabpauschale.py)
6. Freibetrag im Dezember nutzen: ETF-Gewinne bis zum Freibetrag verkaufen und sofort zurückkaufen
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import pandas as pd

from .. import fees, portfolio, tax, vergleich
from . import stock

MU = 0.07              # Annahme für die Kostenrechnung (Welt-ETF vor Kosten, langfristig)
SPREAD = 0.001         # halber Spread je Order bei großen ETFs (Kauf + Verkauf zusammen ≈ 0,2 %)
SAVEBACK_MIN = 50.0    # Trade Republic: Saveback nur mit Sparplan ab 50 € im Monat
FALLBACK_TER = 0.20


def _de(v: float, d: int = 0) -> str:
    return f"{v:,.{d}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def _fv(start: float, monthly: float, years: int, ter: float) -> float:
    v = start
    g = (1 + MU - ter / 100) ** (1 / 12)
    for _ in range(years * 12):
        v = (v + monthly) * g
    return v


def _close(conn, ticker: str) -> pd.Series:
    from .kernplan import _close_eur
    return _close_eur(conn, ticker)


def core_lots(conn: sqlite3.Connection, profile: str, today: date) -> dict[str, list[tuple[date, float, float]]]:
    """ETF-Bestand des Kerns je Ticker als (Kaufdatum, Stück, Einsatz in €): Sparpläne plus ETF-Käufe im Profil."""
    from .. import corporate
    lots: dict[str, list] = {}
    known_splits = corporate.splits(conn)
    stock.ensure_schema(conn)
    for r in conn.execute("SELECT * FROM savings_plans WHERE profile=? AND active=1", (profile,)):
        close = _close(conn, r["ticker"])
        if close.empty:
            continue
        for d in stock.plan_dates(pd.Timestamp(r["start"]).date(), r["rhythm"], r["day"], today):
            px = close.asof(pd.Timestamp(d))
            if px == px and px > 0:
                lots.setdefault(r["ticker"], []).append((d, r["amount"] / px, float(r["amount"])))
    for p in portfolio.open_positions(conn, profile):
        if p["instrument"] not in ("etf", "fonds") or p["side"] != "long":
            continue
        # Kaufdaten aus den Buchungen, damit Sparplan-Importe (viele kleine Käufe) richtig zählen
        buys = corporate.split_adjust(conn, [dict(t) for t in conn.execute(
            "SELECT date, shares, price FROM trades WHERE position_id=? AND action='kauf' ORDER BY date", (p["id"],))],
            p["id"], known_splits)
        bought = sum(t["shares"] for t in buys)
        scale = p["shares"] / bought if bought > 0 else 0.0   # Teilverkäufe anteilig abziehen
        fx = float(p.get("fx_entry") or 1.0)
        if not buys:
            buys = [{"date": p["entry_date"], "shares": p["shares"], "price": p["entry_price"]}]
            scale = 1.0
        for t in buys:
            lots.setdefault(p["ticker"], []).append(
                (pd.Timestamp(t["date"]).date(), t["shares"] * scale, t["shares"] * scale * t["price"] * fx))
    return lots


def vorabpauschale(conn: sqlite3.Connection, profile: str, today: date | None = None) -> dict:
    """Schätzung der Vorabpauschale für das laufende Jahr (fällig am ersten Werktag des Folgejahres).

    Je Anteil: min(Preis 1.1. × Basiszins × 0,7; Wertzuwachs im Jahr), für unterjährig gekaufte Anteile je vollem
    Monat vor dem Kauf ein Zwölftel weniger. Thesaurierende Aktien-ETFs angenommen (keine Ausschüttung).
    Steuerpflichtig: 70 % (Teilfreistellung). Kurs zum Jahresende = letzter gespeicherter Kurs."""
    today = today or date.today()
    year = today.year
    bz = vergleich.basiszins(year) / 100
    jan1 = pd.Timestamp(year, 1, 1)
    rows, total = [], 0.0
    for ticker, lots in core_lots(conn, profile, today).items():
        close = _close(conn, ticker)
        if close.empty:
            continue
        before = close[close.index < jan1]
        if before.empty:
            continue
        p0, p1 = float(before.iloc[-1]), float(close.iloc[-1])
        per_unit = max(0.0, min(p0 * bz * 0.7, p1 - p0))
        units = 0.0
        for d, sh, _ in lots:
            if d.year < year:
                units += sh
            elif d.year == year:
                units += sh * (13 - d.month) / 12
        v = per_unit * units
        total += v
        rows.append({"ticker": ticker, "vap": round(v, 2)})
    taxable = total * (1 - tax.FUND_EXEMPTION["etf"])
    return {"year": year, "basiszins_pct": bz * 100, "vap": round(total, 2), "taxable": round(taxable, 2), "rows": rows}


def etf_gain(conn: sqlite3.Connection, profile: str, today: date) -> tuple[float, float]:
    """Buchgewinn und Wert des ETF-Kerns (vor Steuer, ohne Verkaufsgebühr)."""
    gain = value = 0.0
    for ticker, lots in core_lots(conn, profile, today).items():
        close = _close(conn, ticker)
        if close.empty:
            continue
        px = float(close.iloc[-1])
        for _, sh, cost in lots:
            value += sh * px
            gain += sh * px - cost
    return gain, value


def checks(conn: sqlite3.Connection, prof: dict, plans: dict, now: dict, cfg: dict, today: date | None = None) -> list[dict]:
    today = today or date.today()
    profile = prof["name"]
    out: list[dict] = []
    fm = fees.model(prof["broker"], prof["tariff"])
    is_tr = prof["broker"] == "tr"
    monthly_core = float(plans["monthly"])

    # 1. Einzelkäufe von ETFs mit Gebühr
    since = (today - timedelta(days=365)).isoformat()
    r = conn.execute("SELECT COUNT(*) n, COALESCE(SUM(fee),0) fee, COALESCE(SUM(shares*price),0) amount FROM trades "
                     "WHERE profile=? AND instrument IN ('etf','fonds') AND action='kauf' AND fee>0 AND date>=?",
                     (profile, since)).fetchone()
    if r["n"] and r["amount"] > 0:
        pct = r["fee"] / r["amount"] * 100
        out.append({"key": "sparplan", "status": "achtung" if pct >= 1 else "tipp", "title": "Sparplan statt Einzelkauf",
                    "text": f"In den letzten 12 Monaten {r['n']} {'ETF-Kauf' if r['n'] == 1 else 'ETF-Käufe'} mit {_de(r['fee'], 2)} € Gebühr, das sind "
                            f"{_de(pct, 1)} % vom Kaufbetrag. Ein Sparplan kauft ohne Ordergebühr. Bei 50 € im Monat "
                            "kostet 1 € je Order 2 % jeder Rate, über 30 Jahre rund 1.100 € Endvermögen."})
    elif monthly_core > 0:
        out.append({"key": "sparplan", "status": "ok", "title": "Sparplan statt Einzelkauf",
                    "text": "Die ETF-Basis wächst über den Sparplan, ohne Ordergebühr. So bleibt es am günstigsten."})

    # 2. Laufende Kosten (TER)
    etfs = {e["ticker"]: e for e in stock.etf_list()}
    welt = [e for e in etfs.values() if e.get("welt")]
    weights: dict[str, float] = {}
    for p in plans["plans"]:
        weights[p["ticker"]] = weights.get(p["ticker"], 0.0) + max(float(p["value"] or 0), 0.0) + float(p["per_month"]) * 12
    for p in portfolio.open_positions(conn, profile):
        if p["instrument"] in ("etf", "fonds") and p["side"] == "long":
            weights[p["ticker"]] = weights.get(p["ticker"], 0.0) + p["shares"] * p["entry_price"] * float(p["fx_entry"] or 1)
    known = {t: w for t, w in weights.items() if t in etfs}
    if known and welt:
        tw = sum(known.values()) or 1.0
        ter = sum(float(etfs[t]["ter"]) * w for t, w in known.items()) / tw
        best = min(welt, key=lambda e: float(e["ter"]))   # nur als Marktwert, der Fonds wird nicht genannt
        diff = ter - float(best["ter"])
        core_val = float(now["core"])
        per_year = core_val * ter / 100
        gain20 = _fv(core_val, monthly_core, 20, float(best["ter"])) - _fv(core_val, monthly_core, 20, ter)
        names = ", ".join(etfs[t]["name"] for t in known)
        if diff >= 0.05 and gain20 >= 50:
            out.append({"key": "ter", "status": "tipp", "title": "Laufende Kosten",
                        "text": f"{names}: {_de(ter, 2)} % im Jahr (heute rund {_de(per_year, 2)} €). Breite Welt-ETFs gibt es "
                                f"ab etwa {_de(float(best['ter']), 2)} %. Der Unterschied macht mit deiner Rate in 20 Jahren rund "
                                f"{_de(gain20)} € aus (bei {MU * 100:.0f} % Rendite). Ein Verkauf des Bestands kostet Steuer und "
                                "Gebühr. Mehr als die TER zählt die Tracking-Differenz (justETF)."})
        else:
            out.append({"key": "ter", "status": "ok", "title": "Laufende Kosten",
                        "text": f"{names}: {_de(ter, 2)} % im Jahr, rund {_de(per_year, 2)} € bei deinem Bestand. "
                                "Günstigere Welt-ETFs lägen nur knapp darunter."})

    # 3. Rhythmus, Ausführungstag, Saveback
    for p in plans["plans"]:
        if p["rhythm"] == "vierteljaehrlich":
            out.append({"key": "rhythmus", "status": "tipp", "title": "Sparplan-Rhythmus",
                        "text": f"{p['name']} läuft vierteljährlich. Im Test (2004–2026) lag monatlich auf 10 Jahre im Mittel "
                                "1 % vorn, weil das Geld früher investiert ist. Bei TR kostet die monatliche Ausführung nichts."})
        elif p["rhythm"] == "monatlich" and p["day"] > 5:
            out.append({"key": "rhythmus", "status": "tipp", "title": "Ausführungstag",
                        "text": f"{p['name']} läuft am {p['day']}. Im Test lag „am 2.“ auf 10 Jahre im Mittel 0,5 % vor "
                                "„am 16.“, wenn das Geld zum Monatsanfang da ist (es wartet nicht ungenutzt)."})
    if plans["plans"] and not any(x["key"] == "rhythmus" for x in out):
        out.append({"key": "rhythmus", "status": "ok", "title": "Sparplan-Rhythmus",
                    "text": "Monatlich kurz nach Geldeingang lag im Test vorn. Gegen „monatlich am 2.“ lagen über 10 Jahre "
                            "zweimal im Monat 0,26 % und wöchentlich 0,50 % zurück, einmal im Jahr 2 bis 5 %."})
    if is_tr and plans["plans"] and monthly_core < SAVEBACK_MIN:
        out.append({"key": "saveback", "status": "tipp", "title": "Saveback",
                    "text": f"Deine Sparpläne summieren {_de(monthly_core)} € im Monat. Saveback (1 % der Kartenzahlungen, "
                            f"höchstens 15 € im Monat) gibt es bei Trade Republic nur mit einem Sparplan ab {_de(SAVEBACK_MIN)} €."})

    # 4. Freistellungsauftrag
    allowance = float(prof["allowance"] or 0)
    if allowance <= 0:
        out.append({"key": "fsa", "status": "achtung", "title": "Freistellungsauftrag",
                    "text": "Für dieses Profil ist kein Freibetrag eingetragen. Ohne Freistellungsauftrag beim Broker zieht er "
                            "auf jeden Gewinn und die Vorabpauschale sofort Steuer ab. Der Freibetrag von 1.000 € (Paare 2.000 €) "
                            "lässt sich auf mehrere Banken aufteilen; die App rechnet je Depot mit dem hier eingetragenen Betrag."})

    # 5. Vorabpauschale
    st = tax.summary(conn, prof, today.year)
    room = tax.tax_free_room(st, allowance)
    vap = vorabpauschale(conn, profile, today)
    if vap["vap"] >= 0.01:
        covered = vap["taxable"] <= allowance
        t = max(0.0, vap["taxable"] - allowance) * st["rate"]
        out.append({"key": "vorabpauschale", "status": "ok" if covered else "tipp",
                    "title": f"Vorabpauschale Anfang {today.year + 1}",
                    "text": f"Geschätzt {_de(vap['vap'], 2)} € für {today.year} (Basiszins {_de(vap['basiszins_pct'], 2)} %), "
                            f"davon {_de(vap['taxable'], 2)} € steuerpflichtig. "
                            + ("Das deckt der Freibetrag des neuen Jahres, es fällt keine Steuer an." if covered else
                               f"Rund {_de(t, 2)} € Steuer. Der Broker zieht sie Anfang Januar vom Verrechnungskonto ein, "
                               "reicht das Guthaben nicht, belastet er das Konto trotzdem.")
                            + " Die App bucht sie am ersten Werktag des neuen Jahres wie der Broker (Depot › Steuer) und "
                              "zieht sie beim Verkauf vom Gewinn ab, in der Vorschau und in der Buchung."})

    # 6. Freibetrag nutzen: Gewinne mitnehmen und sofort zurückkaufen
    gain, value = etf_gain(conn, profile, today)
    harvest = min(gain, room["etf"])
    if gain > 0 and harvest >= 20 and value > 0:
        sell = min(value, harvest / (gain / value))
        cost = 2 * fm.order_fee(sell) + 2 * sell * SPREAD
        saved = harvest * (1 - tax.FUND_EXEMPTION["etf"]) * st["rate"]
        december = today.month == 12
        if saved >= 3 * cost:
            out.append({"key": "freibetrag", "status": "tipp" if december else "ok", "title": "Freibetrag nutzen",
                        "text": f"In der ETF-Basis stecken {_de(gain)} € Buchgewinn, steuerfrei realisierbar sind dieses Jahr noch "
                                f"{_de(room['etf'])} €. Das entspricht heute rund {_de(sell)} € Verkaufswert. Ein Verkauf mit "
                                f"sofortigem Rückkauf in dieser Höhe hätte später etwa {_de(saved)} € Steuer gespart, bei rund "
                                f"{_de(cost, 2)} € Kosten (Gebühr und Spread). Der Freibetrag verfällt am 31.12. Im Test 2004–2025 "
                                "brachte das jährlich gemacht +0,3 % (500 €/Monat) bis +5,5 % (50 €/Monat) mehr Endvermögen "
                                "(50 €/Monat über 22 Jahre: +2.300 €)."
                                + ("" if december else " Was vom Freibetrag übrig bleibt, steht erst im Dezember fest.")})
    elif gain > 0 and room["etf"] < 20 and allowance > 0:
        out.append({"key": "freibetrag", "status": "ok", "title": "Freibetrag nutzen",
                    "text": "Der Freibetrag ist dieses Jahr schon ausgeschöpft."})
    return out


def rebalance_hint(conn: sqlite3.Connection, prof: dict, now: dict, max_pct: float, today: date | None = None) -> str:
    """Regel für die Screener-Grenze (Backtest: Dezember im Freibetrag hält die Grenze ohne Steuer unterwegs)."""
    today = today or date.today()
    st = tax.summary(conn, prof, today.year)
    room = tax.tax_free_room(st, float(prof["allowance"] or 0))
    excess = now["screener"] - now["total"] * max_pct / 100
    hard = now["screener_pct"] is not None and now["screener_pct"] > max_pct + 5
    cash = max(0.0, float(prof.get("cash") or 0))
    # Nur Rechnung zur selbst gesetzten Grenze; was der Nutzer daraus macht, entscheidet er (rechtlicher Umbau)
    txt = (f"Der Anteil der Einzelaktien liegt bei {_de(now['screener_pct'], 1)} % und damit über deiner Grenze von {_de(max_pct)} %. "
           f"Über der Grenze: rund {_de(excess)} €. Cash im Profil: {_de(cash)} € (ein Umschichten von Cash kostet keine "
           "Steuer). ")
    if cash >= excess:
        return txt
    txt += f"Steuerfrei realisierbarer Aktiengewinn dieses Jahr: noch {_de(room['aktie'])} €. "
    if hard:
        txt += "Mehr als 5 Punkte über der Grenze: Im Test (Runde 18) griff ab hier die Notbremse mit Aktienverkäufen."
    else:
        txt += ("Im Test (Runde 18) hielt eine Umschichtung im Dezember bis zum Freibetrag die Grenze ohne Steuer; "
                "Aktienverkäufe erst ab 5 Punkten über der Grenze.")
    return txt
