"""Konsolen-Befehle von find-stocks."""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime

from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress
from rich.table import Table

from . import DISCLAIMER, backtest, config, data, db, fees, limits, macro, portfolio, scanner, sectors, tax, tradejournal, universe
from . import vergleichsindex
from . import markets as mkts
from .exits import calibrate_k, initial_levels, atr_col
from .indicators import features
from .risk import CLASS_ORDER
from . import sql

console = Console()
HORIZONS = ["kurz", "swing", "mittel"]


def _eur(v: float | None) -> str:
    return "–" if v is None or v != v else f"{v:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


def _num(v: float | None, nd: int = 2) -> str:
    return "–" if v is None else f"{v:,.{nd}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _pct(v: float | None) -> str:
    if v is None or v != v:  # None oder NaN
        return "–"
    return f"{v:+.1f} %".replace(".", ",")


def _disclaimer() -> None:
    console.print(f"[dim]{DISCLAIMER}[/dim]")


# ---------------- Profile ----------------

def cmd_profil(args, conn) -> None:
    if args.aktion == "neu":
        p = portfolio.create_profile(conn, args.name, args.kapital, args.broker, args.tarif, args.risiko,
                                     not args.kein_short, args.horizont, args.max_risiko,
                                     args.kirchensteuer / 100 if args.kirchensteuer else 0.0, args.freibetrag)
        console.print(f"[green]Profil '{p['name']}' angelegt[/green] mit {_eur(p['capital'])} Startkapital.")
        _show_profile(conn, p)
    elif args.aktion == "liste":
        t = Table(title="Profile")
        for col in ("Name", "Startkapital", "Cash", "Broker / Tarif", "Risiko/Trade", "Short", "Horizont", "max. Risiko"):
            t.add_column(col)
        for p in portfolio.list_profiles(conn):
            fm = fees.model(p["broker"], p["tariff"])
            t.add_row(p["name"], _eur(p["capital"]), _eur(p["cash"]), fm.name,
                      "auto" if p["risk"] == "auto" else f"{p['risk']} %", "ja" if p["allow_short"] else "nein",
                      p["horizon"], p["max_risk_class"])
        console.print(t)
    elif args.aktion == "zeige":
        _show_profile(conn, portfolio.get_profile(conn, args.name))
    elif args.aktion == "aendern":
        changes = {"broker": args.broker, "tariff": args.tarif, "risk": args.risiko, "horizon": args.horizont,
                   "max_risk_class": args.max_risiko, "allowance": args.freibetrag,
                   "church_tax": args.kirchensteuer / 100 if args.kirchensteuer is not None else None,
                   "allow_short": (0 if args.kein_short else 1) if args.kein_short or args.short else None,
                   "market_light": None if args.marktampel is None else int(args.marktampel == "an")}
        p = portfolio.update_profile(conn, args.name, **changes)
        if args.verwaltet is not None:
            from . import autopilot
            p = autopilot.enable(conn, args.name, args.verwaltet == "an")
        _show_profile(conn, p)
    elif args.aktion == "loeschen":
        res = portfolio.delete_profile(conn, args.name)
        console.print(f"Profil '{args.name}' gelöscht. Sicherungskopie: {res['backup']}")


def _show_profile(conn, p: dict) -> None:
    fm = fees.model(p["broker"], p["tariff"])
    s = config.settings()
    lines = [
        f"Startkapital: {_eur(p['capital'])}   Cash: {_eur(p['cash'])}",
        f"Broker: {fm.name}  (Order: {_eur(fm.order_fee(500))} bei 500 €, Abo {_eur(fm.monthly_fee)}/Monat, "
        f"Trailing-Stop beim Broker: {'ja' if fm.trailing_stop else 'nein, Tool meldet Nachziehen'})",
        f"Risiko pro Trade: {'auto (nach Risikoklasse)' if p['risk'] == 'auto' else p['risk'] + ' %'}   "
        f"max. Risikoklasse: {p['max_risk_class']}   Short: {'ja (über Knock-outs)' if p['allow_short'] else 'nein'}"
        f"   Index-Ampel: {'an' if p.get('market_light') else 'aus'}",
        f"Horizont: {p['horizon']}   Freibetrag hier: {_eur(p['allowance'])}   "
        f"Kirchensteuer: {p['church_tax'] * 100:.0f} %",
        f"Sinnvolle Mindest-Position (Gebühren ≤ {s['max_fee_pct_of_position']} %): "
        f"{_eur(fm.min_position(s['max_fee_pct_of_position']))}",
    ]
    if p["capital"] < s.get("small_account_below", 1000):
        lines.append(f"[yellow]Kleines Konto: Kauf + Verkauf kosten {_eur(fm.round_trip(p['capital']))} "
                     f"= {fm.round_trip(p['capital']) / p['capital'] * 100:.1f} % des Kapitals. "
                     + ("" if limits.small_depot(p["capital"], fm) else "Meist nur 1 Position gleichzeitig sinnvoll, ")
                     + "Horizont swing/mittel bevorzugen.[/yellow]")
    console.print(Panel("\n".join(lines), title=f"Profil {p['name']}"))


def cmd_tarife(args, conn) -> None:
    t = Table(title="Broker und Tarife")
    for col in ("--broker", "--tarif", "Name", "Order 100 €", "Order 500 €", "Abo/Monat", "Trailing-Stop"):
        t.add_column(col)
    for b, tk, name in fees.list_tariffs():
        fm = fees.model(b, tk)
        t.add_row(b, tk, name, _eur(fm.order_fee(100)), _eur(fm.order_fee(500)), _eur(fm.monthly_fee),
                  "ja" if fm.trailing_stop else "nein")
    console.print(t)


# ---------------- Daten ----------------

def cmd_daten(args, conn) -> None:
    all_m = args.markt or mkts.all_keys()          # Indexlisten und Screener: alle Märkte
    markets = args.markt or mkts.signal_keys()     # volle Historie: Märkte des Signal-Scans
    if args.aktion in ("universum", "update"):
        n = universe.refresh(conn, all_m, log=console.print)
        sectors.normalize_universe(conn)
        console.print(f"Universum: {n} Aktien ({', '.join(all_m)}).")
        if args.aus_datei:
            import json
            from pathlib import Path
            try:
                new, filled = universe.fill_from_export(
                    conn, json.loads(Path(args.aus_datei).read_text(encoding="utf-8")), all_m)
                console.print(f"Aus dem Datenstand ergänzt: {new} fehlende Aktien, {filled} fehlende Sektoren.")
            except (OSError, ValueError) as exc:   # Kurse trotzdem laden, nur ohne die Ergänzung
                console.print(f"[yellow]Datenstand nicht lesbar: {args.aus_datei} ({exc})[/yellow]")
    if args.aktion == "info":
        secs = universe.load(conn, all_m, screener=True)
        console.print(f"Lade Sektor, Land, Qualität, Value und Short-Daten für {len(secs)} Aktien "
                      "(dauert einige Minuten, wird 30 Tage zwischengespeichert) …")
        with Progress(console=console) as prog:
            task = prog.add_task("Fundamentaldaten", total=len(secs))
            n = sectors.update(conn, [x["ticker"] for x in secs], log=console.print,
                               progress=lambda k: prog.advance(task, k))
        console.print(f"[green]{n} Aktien aktualisiert.[/green]")
        return
    if args.aktion == "ausgeschiedene":
        from . import survivorship
        survivorship.fetch_sp500(conn, log=console.print)
        tickers = survivorship.removed_tickers(conn)
        for tk in tickers:   # nicht scannen, nur für den Backtest (wie aus dem Index ausgeschiedene Werte)
            sql.insert_ignore(conn, "securities", (tk, tk, "us", "USD", "", "ausgeschieden", date.today().isoformat()),
                             ("ticker", "name", "market", "currency", "sector", "indices", "updated"))
        conn.commit()
        console.print(f"Lade 20 Jahre Kurse für {len(tickers)} seit 2006 ausgeschiedene S&P-500-Firmen. Yahoo hat für "
                      "übernommene und pleitegegangene Firmen meist keine Kurse mehr, das ist normal.")
        with Progress(console=console) as prog:
            task = prog.add_task("Ausgeschiedene", total=len(tickers))
            n = data.backfill(conn, tickers, years=20, log=lambda *_: None, progress=lambda k: prog.advance(task, k))
        console.print(f"[green]{n} von {len(tickers)} mit Kursen.[/green] Danach: find-stocks backtest --profil … "
                      "--zeitpunktgenau")
        return
    if args.aktion == "historie":
        secs = universe.load(conn, markets)
        s = config.settings()
        tickers = list(dict.fromkeys([x["ticker"] for x in secs] + list(mkts.benchmarks().values())
                                     + mkts.etf_tickers() + mkts.fx_tickers() + macro.all_tickers()))
        jahre = args.jahre if args.jahre != 6 else 20
        console.print(f"Lade {jahre} Jahre Historie für {len(tickers)} Werte (einmalig, dauert eine Weile) …")
        with Progress(console=console) as prog:
            task = prog.add_task("Historie", total=len(tickers))
            n = data.backfill(conn, tickers, years=jahre, log=console.print, progress=lambda k: prog.advance(task, k))
        console.print(f"[green]{n} Werte verlängert.[/green] Danach neu testen: find-stocks backtest --profil …")
        return
    if args.aktion == "update":
        secs = universe.load(conn, markets)
        s = config.settings()
        tickers = ([x["ticker"] for x in secs] + list(mkts.benchmarks().values()) + mkts.etf_tickers()
                   + mkts.fx_tickers() + macro.all_tickers())
        held = [r["ticker"] for r in conn.execute("SELECT DISTINCT ticker FROM positions WHERE open=1")]
        tickers = list(dict.fromkeys(tickers + held))
        with Progress(console=console) as prog:
            task = prog.add_task("Kurse laden", total=len(tickers))
            stored = data.update(conn, tickers, years=args.jahre, log=console.print,
                                 progress=lambda n: prog.advance(task, n))
        extra = [x["ticker"] for x in universe.load(conn, all_m, screener=True) if x["ticker"] not in set(tickers)]
        if extra:   # nur Screener und Suche: zwei Jahre Historie reichen
            with Progress(console=console) as prog:
                task = prog.add_task("Kurse laden (Screener)", total=len(extra))
                stored.update(data.update(conn, extra, years=2, log=console.print,
                                          progress=lambda n: prog.advance(task, n)))
            tickers = tickers + extra
        console.print(f"[green]{len(stored)} von {len(tickers)} Werten aktualisiert.[/green]")
        missing = len(tickers) - len(stored)
        if missing:
            console.print(f"[yellow]{missing} Werte ohne neue Daten (Wochenende/Feiertag, delisted oder Yahoo-Limit).[/yellow]")
        if not sectors.load(conn):
            console.print("Tipp: [bold]find-stocks daten info[/bold] lädt Sektor, Land, Qualität, Value und Days-to-Cover "
                          "(einmalig einige Minuten).")


# ---------------- Scan ----------------

def _cand_table(cands, title: str) -> Table:
    t = Table(title=title, show_lines=False)
    for col, kw in [("#", {"justify": "right"}), ("Aktie", {}), ("Richtung", {}), ("Horizont", {}),
                    ("Sektor / Land", {}), ("Kurs", {"justify": "right"}), ("Stop", {"justify": "right"}),
                    ("Ziel", {"justify": "right"}), ("Risiko", {}), ("Stück / Wert", {"justify": "right"}),
                    ("Kosten", {"justify": "right"}), ("CRV", {"justify": "right"}),
                    ("Backtest", {}), ("Score", {"justify": "right"})]:
        t.add_column(col, **kw)
    for i, c in enumerate(cands, 1):
        cur = mkts.SYMBOL.get(c.currency, c.currency or "€")
        side = "[green]Long[/green]" if c.side == "long" else "[red]Short[/red] (Turbo Put)"
        if c.sizing_ok:
            size = f"{_num(c.shares, 3)} / {_eur(c.position_eur)}"
            if c.sizing_note:
                size += f"\n[dim]{c.sizing_note}[/dim]"
        else:
            size = f"[yellow]{c.sizing_note}[/yellow]"
        st = c.stats
        if st:
            mark = "[green]robust[/green]" if backtest.robust(st) else ("[yellow]unsicher[/yellow]" if st["avg_net_pct"] > 0 else "[red]negativ[/red]")
            bt = f"{mark} Ø {_pct(st['avg_net_pct'])}\n[dim]{st['win_rate']:.0f} % Treffer, n={st['trades']}[/dim]"
        else:
            bt = "[dim]noch kein Backtest[/dim]"
        target = c.tp1 or c.tp2
        t.add_row(str(i), f"{c.ticker}\n[dim]{c.name[:22]}[/dim]", side + f"\n[dim]{c.evidence}[/dim]",
                  config.horizon(c.horizon)["label"], f"{c.sector or '?'}\n[dim]{c.country}[/dim]",
                  f"{_num(c.price)} {cur}", f"{_num(c.stop)} {cur}",
                  f"{_num(target)} {cur}" if target else "Trailing", c.risk_class, size,
                  f"{_eur(c.costs_eur)}\n[dim]{_num(c.costs_pct)} %[/dim]", _num(c.crv_net, 1), bt, _num(c.score, 0))
    return t


_FACTOR_NAMES = {"momentum": "Residual-Momentum", "high52": "52W-Hoch", "lowvol": "niedrige Vola",
                 "quality": "Qualität", "value": "Value", "sector": "Sektor-Trend"}


def _cand_details(c) -> None:
    lines = [f"[bold]{c.setup_text}[/bold] ({c.evidence}) – " + "; ".join(c.reasons)]
    if c.factors:
        parts = [f"{_FACTOR_NAMES.get(k, k)} {v:+.1f}" for k, v in c.factors.items()]
        lines.append("Faktoren (z-Wert, sektorneutral): " + ", ".join(parts))
    if c.sector_note:
        lines.append(f"Sektor: {c.sector_note}")
    if c.entry_note:
        lines.append(f"Einstieg: {c.entry_note}")
    t = c.tech or {}
    if t.get("rsi14") is not None:
        lines.append(f"Technik: RSI14 {t['rsi14']:.0f}, MACD {'positiv' if (t.get('macd_hist') or 0) > 0 else 'negativ'}, "
                     f"Abstand MA200 {t.get('dist_ma200', 0):+.1f} %, unter 52W-Hoch {t.get('below_high_pct', 0):.1f} %")
    if c.expected_note:
        lines.append(f"Erwartung: {c.expected_note}")
    if c.instrument == "knockout":
        lines.append(f"Umsetzung: Turbo Put / Mini Short auf {c.ticker}, Knock-out-Barriere mindestens {_num(c.ko_barrier)} "
                     f"(über Stop + Puffer). Eigenen Stop auf das Zertifikat setzen, nicht auf den Knock-out verlassen.")
    hz = config.horizon(c.horizon)
    stop_txt = (f"Stop {_num(c.stop)} als Stop-Order beim Broker; Chandelier-Trailing "
                f"{'ab +' + _num(hz.get('trail_from_r'), 0) + ' R ' if hz.get('trail_from_r') else ''}"
                f"täglich mit 'check' nachziehen" if hz.get("trailing") else f"Stop {_num(c.stop)} als Stop-Order")
    lines.append(stop_txt + ". Ziele nur als Alarm (kein OCO bei TR/Scalable).")
    if c.earnings:
        lines.append(f"[yellow]Quartalszahlen am {c.earnings} innerhalb des Horizonts (Kurslücken-Risiko)[/yellow]")
    for w in c.warnings:
        lines.append(f"[yellow]{w}[/yellow]")
    if c.news:
        lines.append(f"News: {c.news}")
    console.print(Panel("\n".join(lines), title=f"{c.ticker} – {c.side} – {hz['label']}", expand=False))


def _market_header(info: dict) -> None:
    for m, st in info.get("states", {}).items():
        if m not in info["regime"]:
            continue
        label = "[green]Bulle[/green]" if st.bull else "[red]Bär[/red]"
        console.print(f"Marktlage {m.upper()}: {label} – {st.text}")
    mac = info.get("macro")
    if mac is not None:
        console.print(f"Zinsen/Kredit: {mac.text()}")
        for n in mac.notes:
            console.print(f"  [yellow]{n}[/yellow]")
    lim = info.get("limits")
    if lim is not None:
        console.print(f"[dim]{lim.summary()}[/dim]")


def _sector_table(info: dict) -> None:
    tbl = info.get("sector_table")
    if tbl is None or tbl.empty:
        return
    betas = info.get("rate_betas", {})
    t = Table(title="Sektoren je Markt, stärkste zuerst (gleichgewichtet)")
    for col in ("Markt", "Sektor", "Aktien", "12-1 Mom.", "3 Mon.", "Rang", "MA200", "Zinsbeta"):
        t.add_column(col)
    order = {m: i for i, m in enumerate(mkts.all_keys())}
    for (m, sec), r in sorted(tbl.iterrows(), key=lambda x: (order.get(x[0][0], 99), -(x[1]["rank"] if x[1]["rank"] == x[1]["rank"] else 0))):
        b = betas.get(f"{m}|{sec}")
        t.add_row(m.upper(), sec, str(int(r["members"])), _pct(r["mom_12_1"] * 100), _pct(r["mom_3m"] * 100),
                  f"{r['rank']:.0%}", "über" if r["above_ma200"] else "unter", _num(b, 1) if b is not None else "–")
    console.print(t)
    console.print("[dim]Zinsbeta = % Sektorbewegung je +1 Prozentpunkt US-10J-Rendite (2 Jahre, wöchentlich). "
                  "Branchenmomentum allein ist nach Kosten nicht robust; es dient als Rückenwind-Faktor (10 %).[/dim]")


def cmd_scan(args, conn) -> None:
    prof = portfolio.get_profile(conn, args.profil)
    cands, info = scanner.scan(conn, args.profil, markets=args.markt, side=args.seite, horizon=args.horizont,
                               max_risk=args.risiko_max, top=args.top, with_news=args.news, use_llm=args.ki,
                               check_insider=args.insider, allow_short_in_bull=args.short_im_bullenmarkt,
                               show_all=args.alle, log=console.print)
    _market_header(info)
    if info.get("data_warning"):
        console.print(f"[yellow]{info['data_warning']}[/yellow]")
    if not info["scanned"]:
        console.print("[yellow]Keine Kursdaten. Zuerst: find-stocks daten update[/yellow]")
        return
    if args.sektoren:
        _sector_table(info)
    console.print(f"{info['scanned']} Aktien geprüft. Profil {prof['name']}: Cash {_eur(prof['cash'])}.")
    if not info["backtest_available"]:
        console.print("[yellow]Noch kein Backtest für diesen Broker/Tarif: Trefferquoten fehlen. "
                      "Tipp: find-stocks backtest --profil " + prof["name"] + "[/yellow]")
    if not cands:
        console.print("Heute keine passenden Signale.")
        _disclaimer()
        return
    console.print(_cand_table(cands, "Kandidaten"))
    for c in cands[: args.details]:
        _cand_details(c)
    dropped = []
    for key, text in (("dropped_backtest", "wegen negativem Backtest"), ("dropped_risk", "über der Risikoklasse"),
                      ("dropped_takeover", "mit Übernahme-Muster"), ("dropped_earnings", "Kurz-Trade vor Quartalszahlen"),
                      ("dropped_data", "wegen Datenproblem (veraltet, Lücken, eingefroren)")):
        if info.get(key):
            dropped.append(f"{info[key]} {text}")
    if dropped:
        console.print("[dim]Ausgeblendet: " + ", ".join(dropped) + " (--alle zeigt alles)[/dim]")
    _disclaimer()


def cmd_pruefe(args, conn) -> None:
    tickers = [t.upper() for t in args.ticker]
    missing = [t for t in tickers if data.last_date(conn, t) is None]
    if missing:
        console.print(f"Lade Kurse für {', '.join(missing)} …")
        data.update(conn, missing, log=console.print)
    cands, info = scanner.scan(conn, args.profil, side="beide", tickers=tickers, top=50, with_news=args.news,
                               show_all=True, allow_short_in_bull=True, log=console.print)
    for t in tickers:
        hits = [c for c in cands if c.ticker == t]
        if not hits:
            console.print(f"[bold]{t}[/bold]: aktuell kein Long- oder Short-Setup (kein Kauf- oder Short-Signal).")
            continue
        console.print(_cand_table(hits, t))
        for c in hits:
            _cand_details(c)
    _disclaimer()


# ---------------- Depot ----------------

def _levels_for(conn, ticker: str, side: str, horizon: str) -> tuple[float, float, float | None, float | None, float]:
    df = data.load_prices(conn, ticker)
    f = features(df)
    k, _ = calibrate_k(df, f, horizon, side)
    lv = initial_levels(float(df["Close"].iloc[-1]), float(f[atr_col(horizon)].iloc[-1]), k, side, horizon)
    return lv.entry, lv.stop, lv.tp1, lv.tp2, k


def _day(datum: str | None):
    """--datum als Zeitpunkt für den Wechselkurs (ohne Datum: heute, also der neueste Kurs)."""
    import pandas as pd
    return pd.Timestamp(datum) if datum else None


def cmd_kauf(args, conn) -> None:
    t = args.ticker.upper()
    sec = universe.ensure_security(conn, t)
    if data.last_date(conn, t) is None:
        data.update(conn, [t], log=console.print)
    side = "short" if args.short else "long"
    _entry, stop, tp1, tp2, k = _levels_for(conn, t, side, args.horizont)
    if args.stop:
        stop = args.stop
        portfolio.check_stop(side, args.preis, stop)
    fx = data.fx_rate(conn, sec["currency"], _day(args.datum))   # Wechselkurs vom Buchungstag
    from .web import extras   # gleiche Limit-Prüfung wie in der App
    try:
        chk = extras.buy_check(conn, args.profil, t, side, args.stueck, args.preis, stop, fx)
    except Exception as exc:  # noqa: BLE001  Prüfung ausgefallen: wie ein hartes Limit behandeln
        chk = {"block": [f"Limits konnten nicht geprüft werden ({exc})."], "warn": []}
    for w in chk["warn"]:
        console.print(f"[yellow]Hinweis: {w}[/yellow]")
    if chk["block"]:
        for w in chk["block"]:
            console.print(f"[red]Limit: {w}[/red]")
        if not args.trotzdem:
            console.print("[red]Nicht eingetragen.[/red] Ist der Kauf beim Broker schon ausgeführt, mit --trotzdem eintragen.")
            raise SystemExit(1)
    pos = portfolio.buy(conn, args.profil, t, args.stueck, args.preis, side=side,
                        instrument="knockout" if args.short else "aktie", horizon=args.horizont,
                        setup=args.setup or "manuell", stop=stop, tp1=tp1, tp2=tp2, k=k,
                        currency=sec["currency"], fx=fx, on=args.datum, journal=_journal_args(args),
                        confirmed_warnings=chk["warn"] + (chk["block"] if args.trotzdem else []))
    console.print(f"[green]Gekauft:[/green] {_num(pos['shares'], 3)} × {t} zu {_num(pos['entry_price'])} "
                  f"({sec['currency']}), Gebühr {_eur(pos['entry_fee'])}. Stop {_num(stop)}, Ziel 1 {_num(tp1)}.")
    console.print("Setze die Stop-Order jetzt auch beim Broker.")


def cmd_verkauf(args, conn) -> None:
    t = args.ticker.upper()
    sec = universe.ensure_security(conn, t)
    stueck = args.stueck
    if stueck is None:   # ohne --stueck: alle offenen Kauflose des Tickers (FIFO), nicht nur das älteste
        stueck = sum(p["shares"] for p in portfolio.open_positions(conn, args.profil) if p["ticker"] == t) or None
    res = portfolio.sell(conn, args.profil, t, args.preis, data.fx_rate(conn, sec["currency"], _day(args.datum)), stueck,
                         reason=args.grund, on=args.datum, journal=_journal_args(args))
    console.print(Panel(
        f"Verkauft {_num(res['shares'], 3)} × {t} zu {_num(args.preis)}"
        + (f" (über {res['lots']} Kauflose, FIFO)" if res.get("lots", 1) > 1 else "") + "\n"
        f"Brutto: {_eur(res['gross'])}   Gebühren: {_eur(res['fee'])}   vor Steuer: {_eur(res['net_before_tax'])}\n"
        f"Steuer: {_eur(res['tax'])} ({res['tax_note']})\n[bold]Netto: {_eur(res['net'])}[/bold]",
        title="Verkauf"))


def _journal_args(args) -> dict:
    """Journal-Angaben aus dem Terminal: --grund, --gefuehl, --notiz, --plan ja|nein."""
    grund = getattr(args, "grund", None)
    if grund == "manuell":
        grund = None
    j = {"grund": grund, "gefuehl": getattr(args, "gefuehl", None), "notiz": getattr(args, "notiz", None),
         "plan": getattr(args, "plan", None)}
    return {k: v for k, v in j.items() if v is not None}


def cmd_tagebuch(args, conn) -> None:
    if args.trade:
        e = tradejournal.update_note(conn, args.profil, args.trade, _journal_args(args))
        console.print(f"[green]Notiz gespeichert[/green] zu {e['ticker']} ({e['action']} am {e['date']}).")
        return
    pl = tradejournal.payload(conn, args.profil)
    s = pl["summary"]
    if not s.get("n"):
        console.print("Noch keine abgeschlossenen Trades. Die Auswertung startet mit dem ersten Verkauf.")
    else:
        console.print(Panel(
            f"{s['n']} abgeschlossene Trades · Trefferquote {_num(s['win_rate'], 0)} % · Ø {_num(s['avg_pct'])} % je Trade\n"
            f"Summe nach Gebühren vor Steuer: {_eur(s['sum_eur'])} · Gewinnfaktor {_num(s['profit_factor'])}\n"
            f"Ø Gewinner {_num(s['avg_win_pct'])} % · Ø Verlierer {_num(s['avg_loss_pct'])} % · Ø Haltedauer {_num(s['avg_days'], 0)} Tage",
            title=f"Trade-Journal – {args.profil}"))
        for g in pl["groups"]:
            t = Table(title=g["label"])
            for col in ("", "Trades", "Treffer", "Ø %", "Summe"):
                t.add_column(col)
            for r in g["rows"]:
                t.add_row(r["name"], str(r["n"]), f"{_num(r['win_rate'], 0)} %", _num(r["avg_pct"]), _eur(r["sum_eur"]))
            console.print(t)
        for line in pl["insights"]:
            console.print(f"• {line}")
        if s["n"] < 10:
            console.print(f"[dim]Erst {s['n']} Trades: Unterschiede sind noch weitgehend Zufall.[/dim]")
    if pl["missing"]:
        console.print(f"[yellow]{pl['missing']} Trades ohne Notiz.[/yellow] Nachtragen: find-stocks tagebuch --profil "
                      f"{args.profil} --trade ID --grund … --gefuehl … --notiz …")
    t = Table(title="Letzte Einträge")
    for col in ("ID", "Datum", "Aktie", "Aktion", "Grund", "Gefühl", "Plan", "Notiz / Abweichung"):
        t.add_column(col)
    for e in pl["entries"][: args.anzahl]:
        t.add_row(str(e["id"]), e["date"], e["ticker"], e["action"], e["grund"] or "", e["gefuehl"] or "",
                  {1: "ja", 0: "nein"}.get(e["plan"], ""), "; ".join(filter(None, [e["notiz"], *e["flags"]])))
    console.print(t)


def cmd_import(args, conn) -> None:
    """TR-Abrechnungen und CSV-Transaktionsexporte einlesen."""
    from pathlib import Path

    from . import trimport

    files = []
    for f in args.dateien:
        p = Path(f).expanduser()
        for x in (sorted(p.iterdir()) if p.is_dir() else [p]):
            if x.is_file() and x.suffix.lower() in (".pdf", ".csv"):
                files.append((x.name, x.read_bytes()))
    if not files:
        raise ValueError("Keine PDF- oder CSV-Dateien gefunden")
    pv = trimport.preview(conn, args.profil, files)
    t = Table(title=f"TR-Abrechnungen – {args.profil}")
    for col in ("", "Datei", "Art", "Datum", "Aktie", "Stück", "Betrag", "Hinweis"):
        t.add_column(col)
    for it in pv["items"]:
        mark = "[green]✓[/green]" if it.get("on") else "–"
        t.add_row(mark, it.get("file") or "", it.get("label") or it.get("status", ""), it.get("date") or "",
                  it.get("ticker") or it.get("isin") or "", _num(it.get("shares"), 4) if it.get("shares") else "",
                  _eur(it.get("net")) if it.get("net") is not None else "",
                  "; ".join([it.get("skip") or "", *it.get("errors", []), *it.get("notes", [])]).strip("; "))
    console.print(t)
    if not args.buchen:
        console.print(f"{pv['bookable']} von {pv['count']} buchbar. Buchen mit: find-stocks import {' '.join(args.dateien)} "
                      f"--profil {args.profil} --buchen")
        return
    res = trimport.book(conn, args.profil, pv["items"])
    console.print(f"[green]{len(res['booked'])} gebucht[/green], Cash jetzt {_eur(res['cash'])}.")
    for f in res["failed"]:
        console.print(f"[yellow]{f['file']}:[/yellow] {f['error']}")
    if res["booked"]:
        console.print("Grund und Gefühl nachtragen: find-stocks tagebuch --profil " + args.profil)


def cmd_check(args, conn) -> None:
    checks = scanner.check(conn, args.profil, with_news=args.news)
    if not checks:
        console.print("Keine offenen Positionen.")
        return
    t = Table(title=f"Offene Positionen – {args.profil}")
    for col in ("Aktie", "Richtung", "Stück", "Einstieg", "Aktuell", "G/V", "Stop", "Regelstand"):
        t.add_column(col)
    for c in checks:
        p = c.position
        main = next((a for a in c.actions if a.action in ("verkaufen", "teilverkauf")), None)
        if main:
            rec = f"[red]{'TEILZIEL ERREICHT' if main.action == 'teilverkauf' else 'REGEL AUSGELÖST'}[/red]: {main.reason}"
            if c.preview:
                rec += f"\nnetto nach Gebühren/Steuer: {_eur(c.preview['net'])}"
        else:
            rec = f"[yellow]nicht geprüft: {c.issue}[/yellow]" if c.issue else "[green]keine Regel ausgelöst[/green]"
        for a in c.actions:
            if a.action == "stop_nachziehen":
                rec += f"\n[yellow]{a.reason}[/yellow] (beim Broker anpassen)"
        for w in c.warnings:
            rec += f"\n[yellow]{w}[/yellow]"
        stop = conn.execute("SELECT stop FROM positions WHERE id=?", (p["id"],)).fetchone()["stop"]
        t.add_row(p["ticker"], p["side"], _num(p["shares"], 3), _num(p["entry_price"]), _num(c.price),
                  _pct(c.pnl_pct), _num(stop), rec)
    console.print(t)
    _disclaimer()


def cmd_depot(args, conn) -> None:
    p = portfolio.get_profile(conn, args.profil)
    _show_profile(conn, p)
    pos = portfolio.open_positions(conn, p["name"])
    invested = 0.0
    if pos:
        t = Table(title="Positionen")
        for col in ("Aktie", "Richtung", "Stück", "Einstieg", "Wert jetzt", "G/V", "Stop", "Horizont"):
            t.add_column(col)
        for x in pos:
            df = data.load_prices(conn, x["ticker"])
            sec = universe.ensure_security(conn, x["ticker"])
            px = float(df["Close"].iloc[-1]) if not df.empty else x["entry_price"]
            fx = data.fx_rate(conn, sec["currency"])
            value = x["shares"] * px * fx
            invested += value if x["side"] == "long" else x["shares"] * x["entry_price"] * x["fx_entry"]
            sign = 1 if x["side"] == "long" else -1
            pnl = sign * x["shares"] * (px * fx - x["entry_price"] * x["fx_entry"])
            t.add_row(x["ticker"], x["side"], _num(x["shares"], 3), _num(x["entry_price"]), _eur(value),
                      _eur(pnl), _num(x["stop"]), x["horizon"])
        console.print(t)
    console.print(f"Depotwert ca. {_eur(p['cash'] + invested)} (Start {_eur(p['capital'])}, "
                  f"{_pct(((p['cash'] + invested) / p['capital'] - 1) * 100)})")
    if pos:
        funda = sectors.load(conn)
        by: dict[str, dict[str, float]] = {"Sektor": {}, "Land": {}, "Währung": {}}
        total = 0.0
        for x in pos:
            sec = universe.ensure_security(conn, x["ticker"])
            fd = funda.get(x["ticker"]) or {}
            v = x["shares"] * x["entry_price"] * x["fx_entry"]
            total += v
            sector = sectors.normalize(fd.get("sector") or sec.get("sector"))
            # ohne Sektor/Land meist ETF/ETP (z. B. MSCI World an Xetra): nicht als "Deutschland" zählen
            land = fd.get("country") or (None if not sector else "Germany" if x["ticker"].endswith(".DE")
                                         else "United States" if sec["market"] == "us" else "Europa")
            keys = {"Sektor": sector or "ETF/ohne Sektor",
                    "Land": land or "ETF/ohne Land",
                    "Währung": sec["currency"]}
            for dim, key in keys.items():
                by[dim][key] = by[dim].get(key, 0.0) + v
        for dim, vals in by.items():
            parts = ", ".join(f"{k} {v / total:.0%}" for k, v in sorted(vals.items(), key=lambda kv: -kv[1]))
            console.print(f"[dim]Aufteilung nach {dim} (Einstandswert): {parts}[/dim]")
    _show_tax(conn, p, date.today().year)


def _show_tax(conn, p: dict, year: int) -> None:
    s = tax.summary(conn, p, year)
    console.print(Panel(
        f"Steuersatz: {s['rate'] * 100:.3f} %   gezahlte Steuer {year}: {_eur(s['tax_paid'])}\n"
        f"Freibetrag genutzt: {_eur(s['allowance_used'])}, übrig: {_eur(s['allowance_left'])}\n"
        f"Aktien-Verlusttopf: {_eur(s['stock_loss_pot'])}   allgemeiner Verlusttopf: {_eur(s['general_loss_pot'])}\n"
        "[dim]Schätzung, keine Steuerberatung. Verlustbescheinigung für andere Broker bis 15.12. beantragen.[/dim]",
        title=f"Steuer {year}"))


def cmd_steuer(args, conn) -> None:
    _show_tax(conn, portfolio.get_profile(conn, args.profil), args.jahr or date.today().year)


def cmd_vorabpauschale(args, conn) -> None:
    """Vorabpauschale prüfen (--trocken) oder nachholen. Bucht je Position und Jahr höchstens einmal."""
    from . import vorabpauschale
    names = [args.profil] if args.profil else [p["name"] for p in portfolio.list_profiles(conn)]
    for name in names:
        r = vorabpauschale.run(conn, name, year=args.jahr, dry=args.trocken, force=True)
        t = Table(title=f"Vorabpauschale {r['year']} – {name} (fällig {r['due']})")
        for col in ("ETF", "Anteile 31.12.", "davon zählend", "Kurs 1.1.", "Kurs Ende", "Ausschüttung", "je Anteil",
                    "Vorabpauschale", "Hinweis"):
            t.add_column(col)
        for x in r["rows"]:
            t.add_row(x["ticker"], _num(x["shares"], 3), _num(x["counted"], 3), _num(x["p0"]), _num(x["p1"]),
                      _num(x["dist"]), _num(x["per_unit"], 4), _eur(x["vap"]), x["missing"] or "")
        console.print(t)
        if r["rows"]:
            console.print(f"Basiszins {r['year']}: {_num(r['rows'][0]['basiszins_pct'])} %")
        for b in r["booked"]:
            console.print(f"Gebucht {b['date']}: {b['ticker']} {_eur(b['vap'])}, steuerpflichtig {_eur(b['taxable'])}, "
                          f"Steuer {_eur(b['tax'])}" + (f" ({b['note']})" if b["note"] else ""))
        if r["status"] != "ok":
            console.print(f"[dim]{r['status']}[/dim]")
        elif not r["booked"]:
            console.print("[dim]Nichts neu gebucht (schon gebucht oder keine ETF-Position am Jahresende).[/dim]")
        if r["hint"]:
            console.print(f"[yellow]{r['hint']}[/yellow]")


def cmd_trades(args, conn) -> None:
    t = Table(title=f"Trades – {args.profil}")
    for col in ("Datum", "Aktie", "Aktion", "Stück", "Kurs", "Gebühr", "Steuer", "Netto", "Grund"):
        t.add_column(col)
    for r in portfolio.trades(conn, args.profil, args.anzahl):
        t.add_row(r["date"], r["ticker"], r["action"], _num(r["shares"], 3), _num(r["price"]), _eur(r["fee"]),
                  _eur(r["tax"]), _eur(r["net_pnl"]), r["reason"] or "")
    console.print(t)


# ---------------- Backtest & Journal ----------------

def cmd_backtest(args, conn) -> dict:
    """Backtest rechnen. args.melde (optional, aus der App über backtest_lauf.py) bekommt Schritt und Fortschritt
    statt der Fortschrittsleiste im Terminal. Gibt eine kurze Zusammenfassung zurück."""
    melde = getattr(args, "melde", None) or (lambda **kw: None)
    prof = portfolio.get_profile(conn, args.profil)
    if getattr(args, "aus_datei", None):
        return _backtest_import(conn, prof, args.aus_datei)
    melde(schritt="Kursdaten laden")
    fm = fees.model(prof["broker"], prof["tariff"])
    args.markt = args.markt or mkts.signal_keys()
    secs = universe.load(conn, args.markt)
    if args.max_aktien:
        secs = secs[: args.max_aktien]
    s = config.settings()
    dfs, mk, sc = {}, {}, {}
    funda = sectors.load(conn)
    for sec in secs:
        df = data.load_prices(conn, sec["ticker"])
        if len(df) > 300:
            dfs[sec["ticker"]] = df
            mk[sec["ticker"]] = sec["market"]
            sc[sec["ticker"]] = sectors.normalize((funda.get(sec["ticker"]) or {}).get("sector") or sec.get("sector"))
    if not dfs:
        console.print("[yellow]Keine Kursdaten. Zuerst: find-stocks daten update[/yellow]")
        return {"hinweis": "Keine Kursdaten. Zuerst den Tageslauf starten."}
    bench = {m: data.load_prices(conn, mkts.benchmark(m)) for m in args.markt}
    ms = {k: data.load_prices(conn, t)["Close"] for k, t in macro.TICKERS.items()
          if not data.load_prices(conn, t).empty}
    if args.mittel_variante == "chandelier":
        # A/B-Test der Forschungs-Variante: Chandelier 22-Tage-Hoch − 3×ATR(22) und 8 Wochen unter Einstieg -> raus
        s["horizons"]["mittel"].update(trailing=True, k_default=3.0, underwater_days=40)
        args.nicht_speichern = True
    explicit_no_save = args.nicht_speichern
    ab_test = bool(args.k or args.makro or args.timing or args.ohne_einstiegsregel or args.mittel_variante == "chandelier")
    if ab_test or args.marktampel or args.zeitpunktgenau:
        args.nicht_speichern = True   # Trefferquoten für den Scan nur aus dem Standardlauf
    members = None
    if args.zeitpunktgenau:
        from . import survivorship
        members, extra, note = survivorship.prepare(conn, dfs, mk, sc)
        console.print(note)
    pos_eur = args.positionsgroesse or max(fm.min_position(s["max_fee_pct_of_position"]), prof["capital"] * 0.2)
    console.print(f"Backtest über {len(dfs)} Aktien, Positionsgröße {_eur(pos_eur)}, Kosten: {fm.name} + Spread"
                  f"{', Zinsfilter (Kreditstress) an' if args.makro else ''}{f', k fest {args.k}' if args.k else ''}"
                  f"{f', Timing-Filter {args.timing}' if args.timing else ''}"
                  f"{', ohne Einstiegsregel' if args.ohne_einstiegsregel else ''}.")
    run_kw = {"start": args.start, "sectors": sc, "macro_series": ms, "macro_filter": args.makro, "k_override": args.k,
              "timing": args.timing, "entry_rule": not args.ohne_einstiegsregel, "market_light": args.marktampel,
              "members": members}
    if getattr(args, "melde", None):
        done = [0]

        def advance(n: int) -> None:
            done[0] += n
            melde(schritt="Backtest", fertig=done[0], gesamt=len(dfs))
        melde(schritt="Backtest", fertig=0, gesamt=len(dfs))
        res = backtest.run(dfs, mk, bench, fm, pos_eur, progress=advance, **run_kw)
    else:
        with Progress(console=console) as prog:
            task = prog.add_task("Backtest", total=len(dfs))
            res = backtest.run(dfs, mk, bench, fm, pos_eur, progress=lambda n: prog.advance(task, n), **run_kw)
    melde(schritt="Trefferquoten auswerten")
    # Vergleich mit Dividenden (Runde 34): eigene Reihe je Markt, ohne sie steht beim Alpha „keine Daten“
    vergleichsindex.ergaenzen(res, vergleichsindex.reihen(conn, args.markt))
    table = backtest.stats(res)
    if table.empty:
        console.print("Keine Trades im Zeitraum.")
        return {"hinweis": "Keine Trades im Zeitraum."}
    if not args.nicht_speichern:
        backtest.save_stats(conn, table, f"{prof['broker']}:{prof['tariff']}")
    t = Table(title="Backtest nach Gebühren und Spread")
    for col in ("Setup", "Seite", "Horizont", "Trades", "Treffer", "Ø brutto", "Ø netto", "t", "t naiv", "DSR",
                "Alpha (t)", "Kosten ×2", "Jahre +", "Ø Tage", "letzte 30 %", "Urteil", "mehr als Index"):
        t.add_column(col)
    for r in table.to_dict("records"):
        ok = backtest.robust(r)
        color = "green" if ok else ("yellow" if r["avg_net_pct"] > 0 else "red")
        verdict = "[green]robust[/green]" if ok else ("[yellow]unsicher[/yellow]" if r["avg_net_pct"] > 0 else "[red]verliert[/red]")
        gi = backtest.gegen_index(r)
        alpha = "[dim]keine Daten[/dim]" if gi == "keine Daten" else f"{_pct(r['alpha_div_pct'])} ({_num(r['t_alpha'])})"
        t.add_row(r["setup"], r["side"], r["horizon"], str(r["trades"]), f"{r['win_rate']:.0f} %",
                  _pct(r["avg_gross_pct"]), f"[{color}]{_pct(r['avg_net_pct'])}[/{color}]", _num(r["t_stat"]),
                  _num(r.get("t_stat_naiv")), _num(r["dsr"]), alpha, _pct(r["net_2x_pct"]), r["pos_years"],
                  _num(r["avg_days"], 0), f"{_pct(r['oos_avg_net_pct'])} (n={r['oos_trades']})", verdict, gi)
    console.print(t)
    console.print("[dim]robust = netto > 0, t ≥ 3 (t mit Monats-Clustern: Trades je Einstiegsmonat gemittelt, "
                  "gleichzeitig laufende Trades zählen nicht als unabhängig; t naiv = alter Wert je Trade), "
                  "Deflated Sharpe (DSR, n = Monate) > 0,95, genug Trades, Mehrheit der Jahre positiv "
                  "und letzte 30 % positiv. Die Regeln wurden auf Daten bis 2026 gewählt, die letzten 30 % sind "
                  "daher keine unabhängige Kontrolle. Alpha = Rendite nach Kosten minus Index-ETF mit Dividenden im selben Zeitraum, "
                  "t nach Newey-West (überlappende Haltedauern); mehr als Index = Alpha > 0 bei t ≥ 2. „Robust“ allein "
                  "heißt nur: nach Kosten verlässlich im Plus. "
                  "Kosten ×2 = netto bei doppelten Kosten. Veröffentlichte Effekte verlieren danach im Schnitt rund die "
                  "Hälfte (McLean/Pontiff). Indexlisten enthalten nur heutige Mitglieder "
                  "(Survivorship-Bias): Long-Ergebnisse eher zu gut.[/dim]")
    if args.nicht_speichern:
        console.print("[dim]Trefferquoten nicht gespeichert (A/B-Vergleich).[/dim]")
    melde(schritt=f"Depot-Simulation nach Steuern ({args.laeufe} Läufe)")
    _depot_backtest(conn, args, prof, fm, dfs, res, table, save=not ab_test and not explicit_no_save)
    rows = table.to_dict("records")
    return {"aktien": len(dfs), "setups": len(rows), "robust": sum(1 for r in rows if backtest.robust(r)),
            "gespeichert": not args.nicht_speichern}


def _backtest_import(conn, prof, path: str) -> dict:
    """Trefferquoten aus einem Datenstand übernehmen statt rechnen (z. B. für den Morgenbericht in der Cloud,
    der nur 2 Jahre Kurse hat). Quelle: snapshot.json oder public.json eines Rechners mit vollem Backtest."""
    import json
    from pathlib import Path
    key = f"{prof['broker']}:{prof['tariff']}"
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Datenstand nicht lesbar: {path} ({exc})") from exc
    rows = backtest.stats_from_export(doc, key)
    if not rows:
        raise ValueError(f"Im Datenstand stehen keine Trefferquoten für {key}. Dort zuerst den Backtest rechnen "
                         "(App: Aktien-Ideen › Regeltests oder find-stocks backtest).")
    n = backtest.import_stats(conn, rows, key)
    robust = sum(1 for r in rows if backtest.robust(r))
    computed = max(str(r.get("computed") or "") for r in rows)[:10] or "?"
    console.print(f"{n} Trefferquoten für {key} übernommen (gerechnet am {computed}), davon {robust} robust. "
                  "Der Scan nutzt sie ab jetzt für Horizontwahl und Ausblenden negativer Setups.")
    return {"uebernommen": n, "robust": robust, "gerechnet": computed}


def _depot_backtest(conn, args, prof, fm, dfs, res, table, save: bool = True) -> None:
    """Depot-Simulation nach Kosten und Steuern gegen den Welt-ETF (depotsim.py)."""
    import json

    import pandas as pd

    from . import depotsim, vergleich
    if getattr(args, "regelwahl_gesamt", False):
        save = False   # alte Regelwahl nur als Vergleich, nicht als App-Ergebnis speichern
    cap = args.kapital or prof["capital"]
    # Zeitfenster für Depot und ETF: Beginn des Backtests (--start oder erster möglicher Kauftag über alle Setups)
    # bis zum letzten Kurstag, nicht erster/letzter Trade der gewählten Setups
    entries = [pd.Timestamp(r.entry_day) for r in res if r.entry_day is not None]
    w_start = pd.Timestamp(args.start) if args.start else (min(entries) if entries else None)
    w_end = max(df.index[-1] for df in dfs.values()) if dfs else None
    cfg = depotsim.DepotConfig(capital=cap, slots=args.plaetze, allowance=prof["allowance"],
                               church_tax=prof.get("church_tax") or 0.0, start=w_start, end=w_end)
    etf, segs = vergleich.etf_series(conn)
    closes = {tk: df["Close"] for tk, df in dfs.items()}
    out = depotsim.run_all(res, closes, data.fx_book(conn), fm, cfg, etf, depotsim.stats_from_table(table),
                           runs=args.laeufe, walk_forward=not getattr(args, "regelwahl_gesamt", False))
    if not out.get("trades"):
        console.print("[yellow]Depot-Simulation: keine Trades.[/yellow]")
        return
    out["etf_segments"] = segs
    out["etf_name"] = vergleich.label(segs)
    out["marktampel"] = bool(args.marktampel)
    out["zeitpunktgenau"] = bool(args.zeitpunktgenau)
    t = Table(title=f"Depot-Simulation: {_eur(cap)}, {cfg.slots} Plätze, nach Gebühren, Spread, Euro-Kurs und Steuern "
                    f"({out['start']} bis {out['end']})")
    for col in ("Jahr", "Screener", "Rendite", out["etf_name"], "Rendite ETF", "Trades", "Steuer",
                "Gebühren"):
        t.add_column(col)
    for r in out["yearly"]:
        t.add_row(str(r["year"]), _eur(r.get("value")), _pct(r.get("ret_pct")), _eur(r.get("etf_value")),
                  _pct(r.get("etf_ret_pct")), str(r["trades"]), _eur(r["tax"]), _eur(r["fees"]))
    console.print(t)
    console.print(
        f"Ende nach Steuern: Screener [bold]{_eur(out['final_after_tax'])}[/bold] ({_pct(out['cagr_after_tax'])} im Jahr), "
        f"ETF [bold]{_eur(out.get('etf_final_after_tax'))}[/bold] ({_pct(out.get('etf_cagr_after_tax'))} im Jahr). "
        f"Größter Rückgang: Screener {_pct(out['max_drawdown_pct'])}, ETF {_pct(out.get('etf_max_drawdown_pct'))}.")
    console.print(f"Ohne Steuern wären es {_eur(out['ohne_steuer_final'])} ({_pct(out['ohne_steuer_cagr'])} im Jahr), ohne "
                  f"Steuern, Gebühren, Spread und mit Bruchstücken {_eur(out['ideal_final'])} ({_pct(out['ideal_cagr'])}). "
                  f"Steuern gesamt {_eur(out['tax_total'])}, Gebühren {_eur(out['fees_total'])}, Spread {_eur(out['spread_total'])}.")
    sp = out.get("streuung")
    if sp:
        console.print(f"Über {sp['runs']} Läufe mit zufälliger Auswahl unter den Signalen eines Tages: Screener nach Steuern "
                      f"Median [bold]{_pct(sp['cagr_median'])}[/bold] im Jahr (10 % der Läufe unter {_pct(sp['cagr_p10'])}, "
                      f"10 % über {_pct(sp['cagr_p90'])}), größter Rückgang im Median {_pct(sp['dd_median'])}. "
                      f"Besser als der ETF in {_num(sp.get('beat_etf_pct'), 0)} % der Läufe.")
    sk = out["skipped"]
    console.print(f"[dim]Genommen: {out['trades']} Trades ({', '.join(out['setups'])}). Ausgelassen: {sk['kein_platz']} ohne "
                  f"freien Platz, {sk['zu_teuer']} zu teuer für ganze Stücke, {sk['zu_klein']} Position unter der "
                  f"Mindestgröße. ETF-Reihe: {' → '.join(x['ticker'] + ' ab ' + x['from'] for x in segs)}. "
                  f"Regelwahl: {out.get('regelwahl')}. ETF mit jährlich genutztem Freibetrag; Rückgang und Jahreswerte "
                  f"beider Seiten nach Verkauf und Steuer.[/dim]")
    if save:
        variant = ("marktampel" if args.marktampel else "standard") + ("_zeitpunktgenau" if args.zeitpunktgenau else "")
        sql.upsert(conn, "backtest_depot",
                  (f"{prof['broker']}:{prof['tariff']}", variant, datetime.now().isoformat(timespec="seconds"),
                   json.dumps(out, default=_json_default)))
        conn.commit()
        console.print(f"[dim]Depot-Simulation gespeichert (Variante {variant}), die App zeigt sie unter Aktien-Ideen › Regeltests.[/dim]")


def _json_default(o):
    import numpy as np
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    return str(o)


def cmd_vergleich(args, conn) -> None:
    """Vorwärtstest gegen den Welt-ETF: jeder echte Screener-Trade gegen denselben Betrag im ETF."""
    from . import vergleich
    res = vergleich.depot_vs_etf(conn, args.profil)
    name = res["etf_name"]
    if not res["etf_available"]:
        console.print(f"[yellow]Keine Kurse für {res['etf']}. Bitte 'find-stocks daten update' ausführen.[/yellow]")
    if not res["trades"]:
        console.print("Noch keine Screener-Trades in diesem Profil.")
    else:
        t = Table(title=f"Jeder Trade gegen {name} (gleicher Betrag, gleicher Zeitraum, vor Steuer)")
        for col in ("Aktie", "Kauf", "Verkauf", "Tage", "Einsatz", "Ergebnis", "%", "ETF", "ETF %", "Differenz"):
            t.add_column(col)
        for r in res["trades"]:
            col = "green" if (r["diff"] or 0) > 0 else "red"
            t.add_row(r["ticker"], r["entry_date"], r["exit_date"] or "offen", str(r["days"]), _eur(r["invested"]),
                      _eur(r["pnl"]), _pct(r["pnl_pct"]), _eur(r["etf_pnl"]), _pct(r["etf_pct"]),
                      f"[{col}]{_eur(r['diff'])}[/{col}]")
        console.print(t)
        tot = res["total"]
        console.print(f"Gesamt: Screener {_eur(tot['pnl'])} ({_pct(tot['pnl_pct'])}), ETF {_eur(tot['etf_pnl'])} "
                      f"({_pct(tot['etf_pct'])}), Differenz [bold]{_eur(tot['diff'])}[/bold]. "
                      f"{_num(tot['beat_rate'], 0)} % der Trades vor dem ETF. Steuer bisher {_eur(tot['tax'])}.")
        console.print(f"[bold]{res['verdict']['text']}[/bold]")
    w = res.get("whole")
    if w:
        console.print(f"Ganzes Profil seit {w['start']} (mit Cash): {_eur(w['equity'])} ({_pct(w['pct'])}) gegen "
                      f"{_eur(w['etf_value'])} ({_pct(w['etf_pct'])}), wenn das Startkapital am ersten Tag in den ETF gegangen wäre.")


def cmd_wochenbericht(args, conn) -> None:
    """Alle Profile gegen den Welt-ETF über denselben Zeitraum (läuft auch im Tageslauf mit)."""
    from . import wochenbericht
    rep = wochenbericht.build(conn)
    wochenbericht.record(conn, rep)
    path = wochenbericht.write_file(rep)
    console.print(wochenbericht.markdown(rep), markup=False, highlight=False)
    console.print(f"[dim]Gespeichert: {path}[/dim]")


def cmd_experiment(args, conn) -> None:
    """Vorab festgelegte Experimente A (Sparplan), B (Momentum-Qualität), E (Halteband), siehe docs/experimente.md."""
    import pandas as pd

    from . import research
    fm = fees.model(args.broker, args.tarif)
    table, _ = research.run_all(conn, args.markt, fm, args.positionsgroesse, args.lockbox, args.plaetze,
                                args.varianten, start=args.start, max_n=args.max_aktien, log=console.print,
                                round_=args.runde)
    if not args.lockbox_zeigen:
        table = table[table["part"] == "dev"]
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_colwidth", 90):
        console.print(table.to_string(index=False))
    if args.csv:
        table.to_csv(args.csv, index=False)
        console.print(f"gespeichert: {args.csv}")
    console.print("[dim]diff_vs_basis = gepaarte Differenz je Einstiegsmonat (Variante − Basis, % je Trade); "
                  "port_pa = grobe Jahresrendite mit so vielen Plätzen (Summe der Trades / Plätze, ohne Zinseszins). "
                  "Lock-box nur einmal ansehen (--lockbox-zeigen).[/dim]")


def cmd_journal(args, conn) -> None:
    prof = portfolio.get_profile(conn, args.profil) if args.profil else None
    fm = fees.model(prof["broker"], prof["tariff"]) if prof else None
    df = scanner.evaluate_journal(conn, fm)
    done = df[df["net_pct"].notna()] if "net_pct" in df else df.iloc[0:0]
    unfilled = int((df["exit_reason"] == "Eröffnung zu weit weg, Limit nicht ausgeführt").sum()) if "exit_reason" in df else 0
    overlaps = int((done["overlap"].fillna(0) == 1).sum()) if len(done) else 0
    console.print(f"{len(df)} Signale gespeichert, {len(done)} ausgewertet, {unfilled} nicht ausgeführt "
                  f"(Kurslücke), {overlaps} überlappend (zählen nicht).")
    if done.empty:
        return
    key = f"{prof['broker']}:{prof['tariff']}" if prof else None
    if key is None:
        profs = portfolio.list_profiles(conn)
        key = f"{profs[0]['broker']}:{profs[0]['tariff']}" if profs else None
    stats_map = backtest.load_stats(conn, key) if key else {}
    summ = scanner.journal_summary(df, stats_map)
    t = Table(title="Live-Ergebnis der Signale nach Kosten (gleiche Regeln wie der Backtest)")
    for col in ("Setup", "Seite", "Horizont", "Signale", "Treffer", "Ø netto", "Ø brutto", "Backtest Ø netto"):
        t.add_column(col)
    for _, r in summ.iterrows():
        bt = _pct(r["bt_avg_net_pct"])
        t.add_row(r["setup"], r["side"], r["horizon"], str(int(r["n"])), f"{r['win_rate']:.0f} %",
                  _pct(r["avg_net_pct"]), _pct(r["avg_gross_pct"]), bt)
    console.print(t)
    console.print("[dim]Kosten: Gebühren des Profils, Spread und bei Short Knock-out-Kosten für die beim Signal geplante "
                  f"Größe (alte Einträge ohne Größe: {scanner.JOURNAL_FALLBACK_POSITION_EUR:.0f} €). Im Mittel-Horizont "
                  "gilt das Halteband wie im Backtest (Rang am Prüftag, ohne Qualität/Value). Unter etwa 30 "
                  "Signalen je Zeile ist das Ergebnis vor allem Zufall.[/dim]")


# ---------------- Web-App ----------------

def cmd_web(args, conn) -> None:
    from .web import server

    conn.close()
    port = args.port or config.settings().get("web", {}).get("port", 8765)
    host = "0.0.0.0" if args.lan else "127.0.0.1"
    if args.lan:
        import socket

        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            s.close()
            console.print(f"Im WLAN (z. B. iPhone): http://{ip}:{port}  -> Safari: Teilen > Zum Home-Bildschirm")
        except OSError:
            pass
    if not args.ohne_auto:
        console.print(f"Tageslauf werktags um {config.settings().get('web', {}).get('auto_time', '22:20')} Uhr, "
                      "solange dieses Fenster offen ist.")
    if not args.kein_browser and not args.lan:
        import threading
        import webbrowser

        threading.Timer(1.0, lambda: webbrowser.open(f"http://localhost:{port}")).start()
    server.serve(host, port, auto=not args.ohne_auto, log=console.print)


# ---------------- Parser ----------------

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="find-stocks", description="Aktien-Screener für Long- und Short-Signale. " + DISCLAIMER)
    sub = ap.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("profil", help="Profile mit Startkapital verwalten")
    prs = pr.add_subparsers(dest="aktion", required=True)
    neu = prs.add_parser("neu", help="Profil anlegen")
    neu.add_argument("name")
    neu.add_argument("--kapital", type=float, required=True, help="Startkapital in Euro, z. B. 1000")
    for p in (neu, prs.add_parser("aendern", help="Profil ändern")):
        if p is not neu:
            p.add_argument("name")
        p.add_argument("--broker", choices=["tr", "scalable"], default="tr" if p is neu else None)
        p.add_argument("--tarif", default="bestpreis" if p is neu else None,
                       help="tr: bestpreis|direktpreis, scalable: free|prime|free_xetra")
        p.add_argument("--risiko", default="auto" if p is neu else None, help="Risiko pro Trade in %% (z. B. 1) oder auto")
        p.add_argument("--horizont", choices=["auto"] + HORIZONS, default="auto" if p is neu else None)
        p.add_argument("--max-risiko", choices=CLASS_ORDER, default="sehr hoch" if p is neu else None)
        p.add_argument("--kein-short", action="store_true", help="keine Short-Signale")
        if p is not neu:
            p.add_argument("--short", action="store_true", help="Short-Signale wieder erlauben")
            p.add_argument("--marktampel", choices=["an", "aus"],
                           help="an = keine neuen Käufe, solange der Index unter seiner 200-Tage-Linie liegt")
            p.add_argument("--verwaltet", choices=["an", "aus"],
                           help="an = Papier-Profil, das der Tageslauf streng nach den Regeln selbst kauft und verkauft")
        p.add_argument("--kirchensteuer", type=float, choices=[0, 8, 9], default=0 if p is neu else None)
        p.add_argument("--freibetrag", type=float, default=1000.0 if p is neu else None,
                       help="Freistellungsauftrag bei diesem Broker in Euro")
    prs.add_parser("liste", help="alle Profile")
    for name in ("zeige", "loeschen"):
        x = prs.add_parser(name)
        x.add_argument("name")

    sub.add_parser("tarife", help="Broker und Tarife anzeigen")

    d = sub.add_parser("daten", help="Kurse und Indexlisten laden")
    d.add_argument("aktion", choices=["update", "universum", "info", "historie", "ausgeschiedene"],
                   help="update = Kurse, universum = Indexlisten, info = Fundamentaldaten/Sektoren/Länder, "
                        "historie = 20 Jahre Kurse für Backtests nachladen, ausgeschiedene = S&P-500-Änderungen und "
                        "Kurse ausgeschiedener Firmen (für backtest --zeitpunktgenau)")
    d.add_argument("--markt", nargs="+", choices=mkts.all_keys(), default=None,
                   help="Märkte (Standard: Signal-Scan laut settings.yaml)")
    d.add_argument("--jahre", type=int, default=6, help="Historie beim ersten Laden")
    d.add_argument("--aus-datei", metavar="DATEI",
                   help="bei update/universum: fehlende Aktien und Sektoren aus snapshot.json oder public.json ergänzen")

    sc = sub.add_parser("scan", help="Kauf- und Short-Kandidaten finden")
    sc.add_argument("--profil", required=True)
    sc.add_argument("--seite", choices=["long", "short", "beide"], default="beide")
    sc.add_argument("--horizont", choices=HORIZONS)
    sc.add_argument("--risiko-max", choices=CLASS_ORDER, help="nur bis zu dieser Risikoklasse")
    sc.add_argument("--markt", nargs="+", choices=mkts.all_keys(), default=None,
                   help="Märkte (Standard: Signal-Scan laut settings.yaml)")
    sc.add_argument("--top", type=int, default=15)
    sc.add_argument("--details", type=int, default=5, help="für die ersten N Details anzeigen")
    sc.add_argument("--news", action="store_true", help="News und Earnings-Termine laden (Veto bei Gegen-News)")
    sc.add_argument("--ki", action="store_true", help="News mit Claude bewerten (ANTHROPIC_API_KEY nötig)")
    sc.add_argument("--insider", action="store_true", help="US-Insiderkäufe prüfen (SEC_USER_AGENT nötig)")
    sc.add_argument("--short-im-bullenmarkt", action="store_true", help="Short auch bei steigendem Markt (strenger)")
    sc.add_argument("--alle", action="store_true", help="auch ausgeblendete Signale zeigen")
    sc.add_argument("--sektoren", action="store_true", help="Sektor-Übersicht je Markt mit Trend und Zinsbeta")

    pf = sub.add_parser("pruefe", help="einzelne Aktien prüfen")
    pf.add_argument("ticker", nargs="+", help="Yahoo-Ticker, z. B. SAP.DE NVDA")
    pf.add_argument("--profil", required=True)
    pf.add_argument("--news", action="store_true")

    k = sub.add_parser("kauf", help="Kauf eintragen")
    k.add_argument("ticker")
    k.add_argument("stueck", type=float)
    k.add_argument("--preis", type=float, required=True, help="Kurs in Handelswährung (US: USD)")
    k.add_argument("--profil", required=True)
    k.add_argument("--horizont", choices=HORIZONS, default="swing")
    k.add_argument("--stop", type=float, help="eigener Stop (sonst berechnet)")
    k.add_argument("--short", action="store_true", help="Short über Knock-out (Kurs/Stück bezogen auf die Aktie)")
    k.add_argument("--setup")
    k.add_argument("--datum")
    k.add_argument("--trotzdem", "--bereits-ausgefuehrt", dest="trotzdem", action="store_true",
                   help="auch eintragen, wenn der Kauf eigene Limits reißt (nur für Käufe, die beim Broker schon ausgeführt sind)")
    k.add_argument("--grund", help="Kaufgrund fürs Journal, z. B. " + ", ".join(f"„{g}“" for g in tradejournal.KAUF_GRUENDE[:3]))
    k.add_argument("--gefuehl", help="Gefühl dabei, z. B. " + ", ".join(tradejournal.GEFUEHLE[:4]))
    k.add_argument("--notiz", help="freie Notiz fürs Trade-Journal")
    k.add_argument("--plan", choices=["ja", "nein"], help="nach deinen Regeln?")

    v = sub.add_parser("verkauf", help="Verkauf eintragen")
    v.add_argument("ticker")
    v.add_argument("--preis", type=float, required=True)
    v.add_argument("--stueck", type=float, help="nur einen Teil verkaufen")
    v.add_argument("--profil", required=True)
    v.add_argument("--grund", default="manuell", help="z. B. " + ", ".join(f"„{g}“" for g in tradejournal.VERKAUF_GRUENDE[:4]))
    v.add_argument("--datum")
    v.add_argument("--gefuehl", help="Gefühl dabei, z. B. " + ", ".join(tradejournal.GEFUEHLE[:4]))
    v.add_argument("--notiz", help="freie Notiz fürs Trade-Journal")
    v.add_argument("--plan", choices=["ja", "nein"], help="nach deinen Regeln?")

    tb = sub.add_parser("tagebuch", help="Trade-Journal: Auswertung nach Grund, Signal, Gefühl und Regeln; Notizen nachtragen")
    tb.add_argument("--profil", required=True)
    tb.add_argument("--trade", type=int, help="Notiz zu diesem Trade (ID) speichern")
    tb.add_argument("--grund")
    tb.add_argument("--gefuehl", help="Gefühl dabei, z. B. " + ", ".join(tradejournal.GEFUEHLE[:4]))
    tb.add_argument("--notiz", help="freie Notiz fürs Trade-Journal")
    tb.add_argument("--plan", choices=["ja", "nein"], help="nach deinen Regeln?")
    tb.add_argument("--anzahl", type=int, default=20)

    im = sub.add_parser("import", help="Trade Republic importieren (PDF-Abrechnungen und CSV-Transaktionsexporte)")
    im.add_argument("dateien", nargs="+", help="PDF- oder CSV-Dateien oder Ordner")
    im.add_argument("--profil", required=True)
    im.add_argument("--buchen", action="store_true", help="ohne: nur Vorschau")

    c = sub.add_parser("check", help="offene Positionen gegen die eigenen Ausstiegsregeln prüfen")
    c.add_argument("--profil", required=True)
    c.add_argument("--news", action="store_true")

    dp = sub.add_parser("depot", help="Depotübersicht mit Steuer")
    dp.add_argument("--profil", required=True)

    st = sub.add_parser("steuer", help="Steuerstand (Freibetrag, Verlusttöpfe)")
    st.add_argument("--profil", required=True)
    st.add_argument("--jahr", type=int)

    vp = sub.add_parser("vorabpauschale", help="Vorabpauschale der ETFs prüfen oder nachholen (bucht je Jahr einmal)")
    vp.add_argument("--profil", help="ohne: alle Profile")
    vp.add_argument("--jahr", type=int, help="Jahr der Vorabpauschale (Standard: Vorjahr)")
    vp.add_argument("--trocken", action="store_true", help="nur rechnen, nichts buchen")

    tr = sub.add_parser("trades", help="Trade-Historie")
    tr.add_argument("--profil", required=True)
    tr.add_argument("--anzahl", type=int, default=30)

    bt = sub.add_parser("backtest", help="Setups historisch testen (nach Gebühren)")
    bt.add_argument("--profil", required=True)
    bt.add_argument("--markt", nargs="+", choices=mkts.all_keys(), default=None,
                   help="Märkte (Standard: Signal-Scan laut settings.yaml)")
    bt.add_argument("--start", help="ab Datum, z. B. 2021-01-01")
    bt.add_argument("--max-aktien", type=int)
    bt.add_argument("--positionsgroesse", type=float)
    bt.add_argument("--makro", action="store_true", help="A/B-Test: keine neuen Longs bei Kreditstress")
    bt.add_argument("--timing", choices=["macd", "rsi", "beide"],
                    help="A/B-Test: RSI/MACD als Zusatzfilter beim Einstieg (wird nicht gespeichert)")
    bt.add_argument("--ohne-einstiegsregel", action="store_true",
                    help="A/B-Test: auch kaufen, wenn die Eröffnung mehr als 0,5 ATR über dem Signalkurs liegt")
    bt.add_argument("--k", type=float, help="Robustheitstest: fester ATR-Multiplikator für alle Horizonte")
    bt.add_argument("--mittel-variante", choices=["standard", "chandelier"], default="standard",
                    help="A/B-Test der Exits im Mittel-Horizont (chandelier wird nicht gespeichert)")
    bt.add_argument("--nicht-speichern", action="store_true", help="Ergebnis nicht als Scan-Grundlage speichern")
    bt.add_argument("--marktampel", action="store_true",
                    help="keine neuen Käufe, solange der Index unter seiner 200-Tage-Linie liegt (A/B-Vergleich)")
    bt.add_argument("--zeitpunktgenau", action="store_true",
                    help="US nur an Tagen im S&P 500 kaufen, ausgeschiedene Firmen einbeziehen (vorher: daten ausgeschiedene)")
    bt.add_argument("--kapital", type=float, help="Startkapital der Depot-Simulation (Standard: Profil)")
    bt.add_argument("--plaetze", type=int, default=3, help="gleichzeitige Positionen in der Depot-Simulation")
    bt.add_argument("--regelwahl-gesamt", action="store_true",
                    help="alte Rechnung: Horizont und Setups im Depot-Backtest mit der Statistik des ganzen Zeitraums "
                         "wählen (Vorausschau); Standard ist walk-forward, je Jahr nur vorher geschlossene Trades")
    bt.add_argument("--laeufe", type=int, default=200, help="Läufe mit zufälliger Signalauswahl für die Streuung")
    bt.add_argument("--aus-datei", metavar="DATEI",
                    help="nicht rechnen, sondern Trefferquoten aus einem Datenstand (snapshot.json oder public.json) "
                         "für den Tarif des Profils übernehmen, z. B. für den Morgenbericht in der Cloud")

    vg = sub.add_parser("vergleich", help="echte Screener-Trades gegen den Welt-ETF (Vorwärtstest)")
    vg.add_argument("--profil", required=True)

    sub.add_parser("wochenbericht", help="alle Profile gegen den Welt-ETF über denselben Zeitraum (Tabelle)")

    ex = sub.add_parser("experiment", help="Vorab festgelegte Experimente A/B/E gegen die heutige Mittel-Regel")
    ex.add_argument("--markt", nargs="+", choices=mkts.all_keys(), default=None,
                   help="Märkte (Standard: Signal-Scan laut settings.yaml)")
    ex.add_argument("--broker", default="tr")
    ex.add_argument("--tarif", default="bestpreis")
    ex.add_argument("--positionsgroesse", type=float, default=200.0)
    ex.add_argument("--plaetze", type=int, default=4, help="gleichzeitige Positionen für die Jahresrendite")
    ex.add_argument("--start", help="ab Datum")
    ex.add_argument("--lockbox", default="2019-01-01", help="ab diesem Datum Lock-box (nur einmal ansehen)")
    ex.add_argument("--lockbox-zeigen", action="store_true")
    ex.add_argument("--varianten", nargs="+", help="nur diese Varianten (Basis läuft immer)")
    ex.add_argument("--max-aktien", type=int)
    ex.add_argument("--csv", help="Ergebnis zusätzlich als CSV speichern")
    ex.add_argument("--runde", type=int, default=1, choices=[1, 2], help="1 = A/B/C/E/S, 2 = eigene Ideen N1–N7")

    jr = sub.add_parser("journal", help="Live-Ergebnis gespeicherter Signale nach Kosten, neben dem Backtest")
    jr.add_argument("--profil", help="Gebühren und Backtest dieses Profils (sonst wie beim Signal gespeichert)")

    w = sub.add_parser("web", help="App im Browser starten (mit täglichem Automatiklauf)")
    w.add_argument("--port", type=int)
    w.add_argument("--lan", action="store_true", help="auch im WLAN erreichbar machen (iPhone)")
    w.add_argument("--ohne-auto", action="store_true", help="kein täglicher Automatiklauf")
    w.add_argument("--kein-browser", action="store_true", help="Browser nicht automatisch öffnen")
    sub.add_parser("snapshot", help="Datenstand für die Ansicht im Chat schreiben (snapshot/snapshot.json)")
    sv = sub.add_parser("server", help="Server-Betrieb mit Postgres (Mehrbenutzer): migrate, worker")
    svs = sv.add_subparsers(dest="aktion", required=True)
    mg = svs.add_parser("migrate", help="als Datenbank-Besitzer: Tabellen anlegen, Kunden trennen, App-Rolle berechtigen")
    mg.add_argument("--app-rolle", default="find_stocks_app")
    svs.add_parser("worker", help="Tageslauf, News und Stop-Wächter ohne Web-Oberfläche (je Kunde)")
    from .billing import befehle as bezahlung
    bezahlung.parser(sub)
    return ap


def cmd_snapshot(args, conn) -> None:
    from .web import server, snapshot

    scans = {p["name"]: server.run_scan(p["name"]) for p in portfolio.list_profiles(conn)}
    path = snapshot.write(conn, scans)
    console.print(f"Datenstand geschrieben: {path} ({path.stat().st_size // 1024} KB)")
    pub = snapshot.write_public(conn, scans)
    if pub:
        console.print(f"Ansicht zum Teilen (ohne Depot): {pub} ({pub.stat().st_size // 1024} KB)")


def cmd_server(args, conn) -> None:
    from . import betrieb
    if args.aktion == "migrate":
        tables = betrieb.migrate(conn, args.app_rolle)
        console.print(f"Datenbank bereit, {len(tables)} Kunden-Tabellen mit Zeilen-Sperre, Rechte für {args.app_rolle}.")
    else:
        conn.close()
        betrieb.worker(log=console.print)


def cmd_bezahlung(args, conn) -> None:
    from .billing import befehle
    from .billing.angebot import AngebotFehler
    from .billing.stripe_api import StripeFehler
    try:
        befehle.ausfuehren(args, conn)
    except (StripeFehler, AngebotFehler) as exc:
        raise ValueError(str(exc)) from exc


COMMANDS = {"profil": cmd_profil, "tarife": cmd_tarife, "daten": cmd_daten, "scan": cmd_scan, "pruefe": cmd_pruefe,
            "kauf": cmd_kauf, "verkauf": cmd_verkauf, "check": cmd_check, "depot": cmd_depot, "steuer": cmd_steuer,
            "vorabpauschale": cmd_vorabpauschale,
            "trades": cmd_trades, "backtest": cmd_backtest, "experiment": cmd_experiment, "journal": cmd_journal, "tagebuch": cmd_tagebuch, "import": cmd_import, "vergleich": cmd_vergleich, "wochenbericht": cmd_wochenbericht, "web": cmd_web,
            "snapshot": cmd_snapshot, "bezahlung": cmd_bezahlung, "server": cmd_server}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    conn = db.connect()
    try:
        COMMANDS[args.cmd](args, conn)
    except (portfolio.ProfileError, ValueError) as exc:
        console.print(f"[red]Fehler:[/red] {exc}")
        return 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
