"""Grenzfälle, an denen Geld hängt: Stop genau berührt, Kurslücken, Pence/Fremdwährung, alter Datenstand, Zahltag,
Gesamtrisiko und Kelly-Deckel. Alle Kurse sind erfunden, kein Netz."""
from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from find_stocks import corporate, data, fees, limits, portfolio, push, risk, scanner, sectors, sql, tax
from find_stocks.exits import check_position
from find_stocks.indicators import features
from find_stocks.web import market, server
from tests.conftest import make_prices

START = "2026-01-05"      # Montag


def _kerzen(rows, start=START):
    df = pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=pd.bdate_range(start, periods=len(rows)))
    return df.assign(Volume=1e6).astype(float)


def _pos(**kw):
    return {"side": "long", "horizon": "swing", "entry_date": START, "entry_price": 100.0, "stop": 95.0,
            "initial_stop": 95.0, "tp1": None, "tp2": None, "k": 2.5, "highest": 100.0, "lowest": 100.0,
            "tp1_done": 0, **kw}


def _check(pos, rows):
    hist = make_prices(260, drift=0.0, vol=0.004, seed=4, end=pd.Timestamp("2026-01-02"))
    df = pd.concat([hist, _kerzen(rows)])
    return check_position(pos, df, features(df))


# --- Stop -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("tief,aktion", [(95.01, "halten"), (95.0, "verkaufen"), (94.99, "verkaufen")])
def test_stop_genau_beruehrt_loest_aus(home, tief, aktion):
    """Eine Stop-Order löst beim Berühren aus, nicht erst darunter."""
    res = _check(_pos(horizon="mittel"), [[100, 101, 99, 100], [97, 98, tief, 97]])
    assert [r.action for r in res] == [aktion]
    if aktion == "verkaufen":
        assert res[0].price == 95.0


def test_short_stop_genau_beruehrt_und_kursluecke(home):
    pos = _pos(side="short", stop=105.0, initial_stop=105.0, horizon="mittel")
    assert [r.action for r in _check(pos, [[100, 101, 99, 100], [103, 104.99, 102, 103]])] == ["halten"]
    assert _check(pos, [[100, 101, 99, 100], [103, 105.0, 102, 103]])[0].price == 105.0
    # Eröffnung über dem Stop: Rückkauf zur (schlechteren) Eröffnung, nicht zum Stop
    luecke = _check(pos, [[100, 101, 99, 100], [111, 112, 110, 111]])
    assert luecke[0].action == "verkaufen" and luecke[0].price == 111.0


def test_stop_geht_vor_ziel_am_selben_tag(home):
    """Berührt eine Tageskerze Stop und Ziel, ist die Reihenfolge unbekannt: vorsichtig rechnen, Stop zählt."""
    res = _check(_pos(tp2=110.0), [[100, 101, 99, 100], [100, 112, 94, 100]])
    assert len(res) == 1 and res[0].reason.startswith("Stop")


@pytest.mark.parametrize("seite,stop,rows", [
    ("long", 95.0, [[100 + i, 101 + i, 99.5 + i, 100.5 + i] for i in range(8)]),
    ("short", 105.0, [[100 - i, 100.5 - i, 99 - i, 99.5 - i] for i in range(8)])])
def test_nachziehen_nur_in_gewinnrichtung(home, seite, stop, rows):
    res = [r for r in _check(_pos(side=seite, stop=stop, initial_stop=stop), rows) if r.action == "stop_nachziehen"]
    assert len(res) == 1
    assert res[0].new_stop > stop if seite == "long" else res[0].new_stop < stop
    # ein schon engerer Stop bleibt stehen
    eng = 106.0 if seite == "long" else 94.0
    enger = _check(_pos(side=seite, stop=eng, initial_stop=stop), rows)
    assert not [r for r in enger if r.action == "stop_nachziehen"]


def test_short_nachziehen_ab_einem_r_gewinn(home):
    """Kurz-Horizont: Nachziehen erst ab +1 R. Beim Short zählt dafür das tiefste Tief, nicht das höchste Hoch."""
    pos = _pos(side="short", horizon="kurz", stop=105.0, initial_stop=105.0, k=2.0)
    knapp = [[100, 100.5, 99, 100], [97, 98, 95.5, 96]]          # +0,9 R
    genug = [[100, 100.5, 99, 100], [97, 98, 94.5, 96]]          # +1,1 R
    assert not [r for r in _check(pos, knapp) if r.action == "stop_nachziehen"]
    assert [r.new_stop < 105 for r in _check(pos, genug) if r.action == "stop_nachziehen"] == [True]


def test_ziel1_meldet_teilverkauf_einmal(home):
    rows = [[100, 101, 99, 100], [104, 106, 103, 105]]
    treffer = [r for r in _check(_pos(horizon="mittel", tp1=106.0), rows) if r.action == "teilverkauf"]
    assert len(treffer) == 1 and treffer[0].price == 106.0
    assert not [r for r in _check(_pos(horizon="mittel", tp1=106.0, tp1_done=1), rows) if r.action == "teilverkauf"]


def test_zeitstop_nach_hoechster_haltedauer(home):
    """Kurz: 15 Handelstage. Nach 14 noch nicht, nach 15 ja. +1 R erreicht, damit nicht der Stillstand auslöst."""
    pos = _pos(horizon="kurz", stop=90.0, initial_stop=95.0)
    lauf = [[100, 101, 99, 100]] + [[104, 106, 103.5, 105]] * 15
    assert not [r for r in _check(pos, lauf[:15]) if "Handelstage gehalten" in r.reason]
    assert [r for r in _check(pos, lauf) if "15 Handelstage gehalten" in r.reason and r.action == "verkaufen"]


@pytest.mark.parametrize("tief,treffer", [(90.01, 0), (90.0, 1), (89.0, 1)])
def test_stop_waechter_genau_beruehrt(tief, treffer):
    p = {"ticker": "AAA.DE", "side": "long", "stop": 90.0, "tp1": None, "tp1_done": 0, "currency": "EUR",
         "entry_price": 100.0}
    q = {"AAA.DE": {"low": tief, "high": 95.0, "last": 94.0}}
    assert len([h for h in push.check_levels([p], q) if h[0] == "stop_hit"]) == treffer
    short = {**p, "side": "short", "stop": 110.0}
    q = {"AAA.DE": {"low": 100.0, "high": 200.0 - tief, "last": 105.0}}     # gespiegelt: 109,99 / 110 / 111
    assert len([h for h in push.check_levels([short], q) if h[0] == "stop_hit"]) == treffer


def test_stop_waechter_nimmt_nur_kurse_von_heute(monkeypatch):
    """Am Feiertag liefert Yahoo den letzten Handelstag: dessen Tief darf heute keinen Stop-Alarm auslösen."""
    import yfinance as yf

    def raw(tage: dict):
        teile = {}
        for tk, tag in tage.items():
            idx = pd.DatetimeIndex([pd.Timestamp(tag) + pd.Timedelta(hours=h) for h in (10, 11)])
            teile[tk] = pd.DataFrame({"Open": 100.0, "High": [101.0, 103.0], "Low": [98.0, 99.0],
                                      "Close": [100.0, 102.0], "Volume": 1.0}, index=idx)
        return pd.concat(teile, axis=1)
    heute, gestern = date.today(), date.today() - timedelta(days=1)
    monkeypatch.setattr(yf, "download", lambda *a, **k: raw({"NEU.DE": heute}))
    assert push.intraday(["NEU.DE"])["NEU.DE"] | {"time": ""} == {"low": 98.0, "high": 103.0, "last": 102.0, "time": ""}
    monkeypatch.setattr(yf, "download", lambda *a, **k: raw({"ALT.DE": gestern}))
    assert push.intraday(["ALT.DE"]) == {}


# --- Einheiten und Währungen ----------------------------------------------------------------------------------

def _fx(conn, ticker, wert, tage=None):
    idx = tage if tage is not None else pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=400)
    data.store_prices(conn, ticker, pd.DataFrame({"Open": wert, "High": wert, "Low": wert, "Close": wert,
                                                  "Volume": 0.0}, index=idx))


def _papier(conn, ticker, markt, waehrung):
    conn.execute("INSERT INTO securities (ticker, name, market, currency) VALUES (?,?,?,?)",
                 (ticker, ticker, markt, waehrung))
    conn.commit()


def test_londoner_aktie_in_pence_ist_kein_hundertfaches(conn):
    """1 £ = 1,25 €: 10 Aktien zu 2.000 Pence sind 250 €, nicht 25.000 €."""
    _fx(conn, "EURGBP=X", 0.8)
    assert data.fx_rate(conn, "GBP") == pytest.approx(1.25)
    assert data.fx_rate(conn, "GBp") == pytest.approx(0.0125)
    _papier(conn, "SHEL.L", "uk", "GBp")
    kurse = make_prices(300, vol=0.0001, start=2000, seed=1)
    data.store_prices(conn, "SHEL.L", kurse)
    portfolio.create_profile(conn, "P", 1000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "SHEL.L", 10, 2000.0, stop=1800.0, currency="GBp", fx=data.fx_rate(conn, "GBp"),
                  horizon="mittel", on=kurse.index[-5].strftime("%Y-%m-%d"))
    assert portfolio.get_profile(conn, "P")["cash"] == pytest.approx(1000 - 250 - 1)
    (c,) = scanner.check(conn, "P")
    assert c.price_eur == pytest.approx(kurse["Close"].iloc[-1] * 0.0125)
    assert abs(c.pnl_pct) < 5
    pv = portfolio.preview_sell(conn, c.position, 2200.0, data.fx_rate(conn, "GBp"))
    assert pv["value"] == pytest.approx(275.0) and pv["net_before_tax"] == pytest.approx(25 - 2)


def test_boersenwert_london_steht_in_pfund_nicht_in_pence(home):
    """Yahoo: Kurs in Pence, Börsenwert in Pfund. 200 Mrd. £ zu 1,25 € sind 250 Mrd. €, nicht 2,5."""
    conn = server._conn()
    _fx(conn, "EURGBP=X", 0.8)
    conn.execute("INSERT INTO securities (ticker, name, market, currency, indices) VALUES ('SHEL.L','Shell','uk','GBp','ftse100')")
    data.store_prices(conn, "SHEL.L", make_prices(300, vol=0.0001, start=2000, seed=1))
    sectors.ensure_table(conn)
    sql.upsert(conn, "fundamentals", ("SHEL.L", date.today().isoformat(), 200e9), ["ticker", "updated", "market_cap"])
    conn.commit()
    (r,) = market.screener_payload(conn, None, None)["rows"]
    conn.close()
    assert r["cap_eur"] == pytest.approx(250e9) and r["price_eur"] == pytest.approx(r["price"] * 0.0125)


def test_depotgewinn_rechnet_den_wechselkurs_mit(conn):
    """Kurs in Dollar unverändert, Dollar 10 % schwächer: Verlust in Euro, nicht 0 %."""
    _fx(conn, data.FX_TICKER, 1.25)
    _papier(conn, "USA1", "us", "USD")
    flach = _kerzen([[100, 101, 99, 100]] * 300, start=(pd.Timestamp.today() - pd.Timedelta(days=418)).date().isoformat())
    data.store_prices(conn, "USA1", flach)
    portfolio.create_profile(conn, "P", 5000, "tr", "bestpreis")
    portfolio.buy(conn, "P", "USA1", 10, 100.0, stop=80.0, currency="USD", fx=0.8 / 0.9, horizon="mittel",
                  on=flach.index[-5].strftime("%Y-%m-%d"))
    (c,) = scanner.check(conn, "P")
    assert c.pnl_pct == pytest.approx(-10.0, abs=0.01)
    # offenes Risiko bis zum Stop in Euro: 10 × 20 $ × 0,8 = 160 €
    offen = portfolio.open_positions(conn, "P")
    assert limits.open_risk_eur(offen, {"USA1": 0.8}) == pytest.approx(160.0)


# --- Datenstand -----------------------------------------------------------------------------------------------

def test_alte_kurse_im_depot_werden_gemeldet(conn):
    """Der Index läuft weiter, die Aktie steht seit zwei Wochen: Die Stop-Prüfung muss das dazusagen."""
    heute = pd.Timestamp.today().normalize()
    data.store_prices(conn, "^GDAXI", make_prices(400, vol=0.005, seed=9, end=heute))
    for tk, ende in (("NEU.DE", heute), ("ALT.DE", heute - pd.Timedelta(days=14))):
        _papier(conn, tk, "de", "EUR")
        data.store_prices(conn, tk, make_prices(400, vol=0.0001, seed=3, end=ende))
    portfolio.create_profile(conn, "P", 5000, "tr", "bestpreis")
    for tk in ("NEU.DE", "ALT.DE", "LEER.DE"):
        portfolio.buy(conn, "P", tk, 5, 100.0, stop=80.0, currency="EUR", horizon="mittel",
                      on=(heute - pd.Timedelta(days=30)).date().isoformat())
    checks = {c.position["ticker"]: c for c in scanner.check(conn, "P")}
    assert any("alten Kursen" in w for w in checks["ALT.DE"].warnings)
    assert not any("alten Kursen" in w for w in checks["NEU.DE"].warnings)
    # ganz ohne Kurse: keine erfundene Zahl und keine Entwarnung "halten"
    leer = checks["LEER.DE"]
    assert np.isnan(leer.price) and leer.actions == [] and "keine Kursdaten" in leer.warnings[0]


# --- Dividenden und Splits ------------------------------------------------------------------------------------

LEER = pd.Series(dtype=float)


def _depot(conn, ticker="DIV.DE", waehrung="EUR", fx=1.0, on="2026-10-01"):
    portfolio.create_profile(conn, "D", 5000, "tr", "bestpreis", allowance=0)
    _papier(conn, ticker, "de" if waehrung == "EUR" else "uk", waehrung)
    portfolio.buy(conn, "D", ticker, 10, 100.0, stop=80.0, currency=waehrung, fx=fx, horizon="mittel", on=on)


def _divs(tag, betrag):
    return pd.Series([betrag], index=[pd.Timestamp(tag)])


def test_dividende_ex_tag_muss_nach_dem_kauf_liegen(conn):
    _depot(conn)
    assert corporate.process(conn, "D", fetch=lambda t: (LEER, _divs("2026-10-01", 1.0)))["dividends"] == 0
    assert corporate.process(conn, "D", fetch=lambda t: (LEER, _divs("2026-10-02", 1.0)))["dividends"] == 1


def test_dividende_in_pence_wird_umgerechnet(conn):
    """25 Pence × 10 Stück × 0,0125 €/Pence = 3,125 € brutto. Großbritannien behält nichts ein, Freibetrag 0."""
    _fx(conn, "EURGBP=X", 0.8)
    _depot(conn, "SHEL.L", "GBp", fx=0.0125)
    vorher = portfolio.get_profile(conn, "D")["cash"]
    corporate.process(conn, "D", fetch=lambda t: (LEER, _divs("2026-10-02", 25.0)))
    netto = 3.125 * (1 - tax.combined_rate(0.0))
    assert portfolio.get_profile(conn, "D")["cash"] - vorher == pytest.approx(netto, abs=0.01)


def test_yahoo_ausfall_bei_einem_wert_haelt_die_anderen_nicht_auf(conn):
    _depot(conn, "AUS.DE")
    _papier(conn, "GUT.DE", "de", "EUR")
    portfolio.buy(conn, "D", "GUT.DE", 5, 100.0, stop=80.0, currency="EUR", horizon="mittel", on="2026-10-01")

    def fetch(ticker):
        if ticker == "AUS.DE":
            raise OSError("Yahoo nicht erreichbar")
        return LEER, _divs("2026-10-02", 1.0)
    assert corporate.process(conn, "D", fetch=fetch) == {"splits": 0, "dividends": 1}


@pytest.mark.parametrize("verhaeltnis", [0.0, -2.0, 1.0])
def test_unsinniges_split_verhaeltnis_aendert_nichts(conn, verhaeltnis):
    _depot(conn)
    corporate.process(conn, "D", fetch=lambda t: (_divs("2026-10-20", verhaeltnis), LEER))
    (p,) = portfolio.open_positions(conn, "D")
    assert (p["shares"], p["entry_price"], p["stop"]) == (10, 100.0, 80.0)


def test_teilverkauf_traegt_nur_seinen_anteil_der_kaufgebuehr(conn):
    """10 Stück für 1 € Gebühr gekauft, in zwei Hälften verkauft: je 0,50 € Kaufgebühr, zusammen genau 1 €."""
    _depot(conn)
    (p,) = portfolio.open_positions(conn, "D")
    assert portfolio.preview_sell(conn, p, 110.0, 1.0, 5)["net_before_tax"] == pytest.approx(50 - 1 - 0.5)
    erst = portfolio.sell(conn, "D", "DIV.DE", 110.0, shares=5)
    dann = portfolio.sell(conn, "D", "DIV.DE", 110.0)
    assert erst["net_before_tax"] == pytest.approx(48.5) and dann["net_before_tax"] == pytest.approx(48.5)
    # Cash: 5000 - 1001 + 2 × (550 - 1) minus Steuer auf 97 € (Freibetrag 0)
    steuer = 97 * tax.combined_rate(0.0)
    assert portfolio.get_profile(conn, "D")["cash"] == pytest.approx(5000 - 1001 + 1098 - steuer, abs=0.02)


# --- Risiko-Grenzen ---------------------------------------------------------------------------------------------

def _kand(ticker, risiko=50.0, markt="us", seite="long"):
    return SimpleNamespace(ticker=ticker, sector=None, side=seite, market=markt, sizing_ok=True, sizing_note="",
                           risk_eur=risiko)


def test_gesamtrisiko_grenze_zaehlt_depot_und_neue_zusammen(home):
    ctx = limits.LimitContext("bull_calm", {"us": "bull_calm"}, 10, 100.0, 2.0, {}, {"us": 1.0}, 0.8)
    a, b, c = _kand("A", 40.0), _kand("B", 20.1), _kand("C", 20.0)
    limits.apply([a, b, c], [], ctx, {}, {}, {}, held_risk_eur=40.0)
    assert a.sizing_ok
    assert not b.sizing_ok and "Gesamtrisiko" in b.sizing_note      # 40 + 40 + 20,1 > 100
    assert c.sizing_ok                                              # genau 100 € ist erlaubt


def test_laenderlimit_nur_fuer_long(home):
    ctx = limits.LimitContext("bull_calm", {"us": "bull_calm"}, 4, 1e9, 99.0, {}, {"us": 0.5}, 0.8)
    kands = [_kand("A"), _kand("B"), _kand("C"), _kand("D", seite="short"), _kand("E", markt="de")]
    limits.apply(kands, [], ctx, {}, {}, {}, 0.0)
    assert [k.sizing_ok for k in kands] == [True, True, False, True, True]
    assert "Länderlimit US" in kands[2].sizing_note


def test_positionsgroesse_puffer_deckel_und_ungueltiger_stop(home):
    fm = fees.model("scalable", "free")
    groesse = lambda **kw: risk.size_position(100_000, 100_000, 100.0, kw.pop("stop", 90.0), "1", "A", fm, **kw)  # noqa: E731
    ohne = groesse()
    assert ohne.ok and ohne.risk_eur == pytest.approx(1000, rel=0.01) and ohne.shares == pytest.approx(100)
    # 2 % Puffer für Kurslücken: 12 € statt 10 € Risiko je Stück
    assert groesse(gap_buffer_pct=2.0).shares == pytest.approx(1000 / 12, abs=0.01)
    # ¼-Kelly deckelt das eingestellte Risiko, hebt es aber nie an
    assert groesse(max_risk_pct=0.25).shares == pytest.approx(25)
    assert groesse(max_risk_pct=5.0).shares == pytest.approx(100)
    gleich = groesse(stop=100.0)
    assert not gleich.ok and gleich.reason == "Stop ungültig"
