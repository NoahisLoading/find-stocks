"""Messung der laufenden Vorwärtstests: Aktiensplit, offene Trades im Depot, Papier-Profil am Stop der eigenen Kerze.

Geprüft wird nur, dass richtig gerechnet wird. Die Regeln der Tests (Einstieg, Ausstieg, Kriterien) sind unverändert."""
import numpy as np
import pandas as pd
import pytest

from find_stocks import autopilot, data, depotsim, fees, portfolio, scanner, trendfolge
from find_stocks.backtest import TradeResult
from tests.conftest import make_prices
from tests.test_autopilot import _bars, prof  # noqa: F401  (Fixture)

START = "2024-06-03"     # vor dem ersten möglichen Signal (260 Kurstage Vorlauf)
ENDE = "2026-12-11"


def _aktie(conn, tk, df, markt="us", waehrung="USD"):
    conn.execute("INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) "
                 "VALUES (?,?,?,?,?,?,?)", (tk, tk, markt, waehrung, "", "sp500", ENDE))
    data.store_prices(conn, tk, df)
    conn.commit()


def _split(conn, tk, faktor):
    """Yahoo rechnet die ganze Kursreihe rückwirkend um, data.update lädt sie neu."""
    conn.execute("UPDATE prices SET open=open/?, high=high/?, low=low/?, close=close/?, volume=volume*? WHERE ticker=?",
                 (*[float(faktor)] * 5, tk))
    conn.commit()


def _offener(conn):
    rows = [r for r in trendfolge._rows(conn) if r["status"] == "offen"]
    assert rows, "Testdaten ohne offenen Trade"
    return rows[0]


@pytest.fixture
def tf(conn):
    data.store_prices(conn, "SPY", make_prices(n=900, drift=0.0005, seed=4, end=ENDE))
    _aktie(conn, "AAA", make_prices(n=900, drift=0.002, vol=0.01, seed=3, end=ENDE))
    return conn


def _lauf(conn):
    return trendfolge.update(conn, start=START, log=lambda *_: None)


# --- Trendfolge ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("faktor", [10, 1.5, 0.1])
def test_trendfolge_ergebnis_uebersteht_einen_split(tf, faktor):
    _lauf(tf)
    vorher = _offener(tf)
    _split(tf, "AAA", faktor)
    info = _lauf(tf)
    nachher = _offener(tf)
    assert nachher["signal_date"] == vorher["signal_date"] and nachher["entry_px"] == vorher["entry_px"]
    assert nachher["gross_pct"] == pytest.approx(vorher["gross_pct"], abs=0.01)
    assert nachher["net_pct"] == pytest.approx(vorher["net_pct"], abs=0.3)      # Spread-Stufe kann wechseln
    assert info["kursbasis_geaendert"] == ["AAA"]


def test_trendfolge_korrigierte_eroeffnung_bleibt_eingefroren(tf):
    """Ändert Yahoo nur die Eröffnung des Kauftags ein wenig, zählt weiter der zuerst notierte Kaufkurs."""
    _lauf(tf)
    r = _offener(tf)
    tf.execute("UPDATE prices SET open=open*1.01 WHERE ticker='AAA' AND date=?", (r["entry_date"],))
    tf.commit()
    info = _lauf(tf)
    assert _offener(tf)["gross_pct"] == pytest.approx(r["gross_pct"], abs=1e-6) and info["kursbasis_geaendert"] == []


def test_trendfolge_trade_laeuft_weiter_wenn_das_signal_nach_dem_split_fehlt(conn):
    """Nach dem Split liegt die Aktie unter dem Mindestkurs von 2: Das alte Signal entsteht beim Nachspielen nicht mehr.
    Der gekaufte Trade läuft trotzdem nach der Regel weiter, statt mit altem Ergebnis offen zu bleiben."""
    data.store_prices(conn, "SPY", make_prices(n=900, drift=0.0005, seed=4, end=ENDE))
    df = make_prices(n=900, drift=0.002, vol=0.01, seed=3, start=2.5, volume=80_000_000, end=ENDE)
    _aktie(conn, "AAA", df.iloc[:-15])
    _lauf(conn)
    r = _offener(conn)
    letzter = df["Close"].iloc[-16]
    data.store_prices(conn, "AAA", pd.concat([df.iloc[:-15], df.iloc[-15:].assign(
        **{c: letzter * 1.10 for c in ("Open", "High", "Low", "Close")})]))
    _split(conn, "AAA", 50)
    _lauf(conn)
    n = _offener(conn)
    assert (n["signal_date"], n["entry_px"]) == (r["signal_date"], r["entry_px"])
    assert n["gross_pct"] == pytest.approx(((1 + r["gross_pct"] / 100) * 1.10 - 1) * 100, abs=0.01)
    assert n["days"] == r["days"] + 15
    # Kurssturz: Der Nachzieh-Stop beendet ihn zur nächsten Eröffnung
    conn.execute("UPDATE prices SET open=open/2, high=high/2, low=low/2, close=close/2 WHERE ticker='AAA' AND date>=?",
                 (str(df.index[-3].date()),))
    conn.commit()
    _lauf(conn)
    (z,) = [x for x in trendfolge._rows(conn) if x["signal_date"] == r["signal_date"]]
    assert z["status"] == "beendet" and z["exit_date"] == str(df.index[-2].date())
    assert z["gross_pct"] == pytest.approx(((1 + r["gross_pct"] / 100) * 0.55 - 1) * 100, abs=0.01)


def _tf_zeile(conn, tk, kauf, px, status, ende, brutto):
    conn.execute("INSERT INTO tf_trades (ticker, signal_date, entry_date, entry_px, market, status, exit_date, days, "
                 "gross_pct, net_pct, cost_pct, spread_pct, bench_pct) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (tk, kauf, kauf, px, "de", status, ende, 10, brutto, brutto - 0.5, 0.5, 0.1, 0.0))
    conn.commit()


def test_trendfolge_depot_rechnet_offene_trades_zum_letzten_kurs(conn):
    """Zur Auswertung laufen vor allem die Gewinner noch. Ohne sie sähe das Depot nur die ausgestoppten Trades."""
    trendfolge._schema(conn)
    tage = pd.bdate_range("2026-01-05", "2026-06-30")
    for tk, ziel in (("VER.DE", 80.0), ("GEW.DE", 180.0)):
        k = np.linspace(100, ziel, len(tage))
        _aktie(conn, tk, pd.DataFrame({"Open": k, "High": k, "Low": k, "Close": k, "Volume": 1e6}, index=tage), "de", "EUR")
    _tf_zeile(conn, "VER.DE", "2026-01-05", 100.0, "beendet", "2026-03-02", -10.0)
    _tf_zeile(conn, "GEW.DE", "2026-01-05", 100.0, "offen", None, 80.0)
    etf = pd.Series(100.0, index=tage)
    rows = trendfolge._rows(conn)
    ref = pd.Timestamp("2026-06-30")
    dep = trendfolge._depot(conn, [trendfolge._to_result(r, ref) for r in rows], etf)
    assert dep["ende"] == "2026-06-30"
    # je 5 Stück zu 100 €: −50 € und +400 €, dazu 4 × 1 € Gebühr und Spread, Gewinn unter dem Freibetrag
    assert dep["rendite_pct"] == pytest.approx((350 - 4) / 1600 * 100, abs=0.2)


# --- Depotwert auf der Kursbasis des Kaufs (alle drei Vorwärtstests) -------------------------------------------------

def _trade(tk, kauf, ende, px, brutto):
    return TradeResult(tk, "x", "long", "mittel", pd.Timestamp(kauf), 100, brutto, brutto - 0.5, "Ende", 0.5, 0.0, 0.0,
                       "de", 0.0, pd.Timestamp(kauf), pd.Timestamp(ende), px, "mittel")


def _flach(tage, kurs):
    return pd.DataFrame({"Open": kurs, "High": kurs, "Low": kurs, "Close": kurs, "Volume": 1e6}, index=tage)


def test_split_erzeugt_keinen_rueckgang_im_depot():
    """Kauf zu 100, danach 10:1-Split: Die gespeicherte Reihe steht bei 10. Der Rückgang im Depot ist ein Kriterium des
    Analysten-Depots und darf nicht aus dem Split kommen."""
    tage = pd.bdate_range("2026-01-05", "2026-06-30")
    preise = {"A.DE": _flach(tage, 10.0), "B.DE": _flach(tage, 100.0)}
    res = [_trade("B.DE", "2026-01-12", "2026-03-02", 100.0, 0.0), _trade("A.DE", "2026-03-03", "2026-06-15", 100.0, 0.0)]
    cfg = depotsim.DepotConfig(capital=1600.0, slots=1)
    fm = fees.model("tr", "bestpreis")
    falsch = depotsim.simulate(res, {tk: df["Close"] for tk, df in preise.items()}, pd.Series(dtype=float), fm, cfg)
    assert falsch["max_drawdown_pct"] < -80                                     # so war es
    closes = depotsim.kurse_zum_kaufkurs(res, preise)
    richtig = depotsim.simulate(res, closes, pd.Series(dtype=float), fm, cfg)
    assert richtig["max_drawdown_pct"] == pytest.approx(0, abs=0.5)
    assert richtig["final_after_tax"] == pytest.approx(falsch["final_after_tax"])


def test_kurse_zum_kaufkurs_je_trade_und_ohne_split_unveraendert():
    tage = pd.bdate_range("2026-01-05", "2026-06-30")
    preise = {"A.DE": _flach(tage, 10.0), "B.DE": _flach(tage, 50.0)}
    res = [_trade("A.DE", "2026-01-12", "2026-02-10", 100.0, 0.0),       # vor dem Split gekauft
           _trade("A.DE", "2026-04-13", "2026-05-12", 10.0, 0.0),        # danach
           _trade("B.DE", "2026-01-12", "2026-05-12", 50.5, 0.0)]        # Eröffnung um 1 % korrigiert: kein Split
    c = depotsim.kurse_zum_kaufkurs(res, preise)
    assert c["A.DE"].asof(pd.Timestamp("2026-01-09")) == pytest.approx(100)     # Bewertung am Vortag des Kaufs
    assert c["A.DE"].asof(pd.Timestamp("2026-02-10")) == pytest.approx(100)
    assert c["A.DE"].asof(pd.Timestamp("2026-04-30")) == pytest.approx(10)
    pd.testing.assert_series_equal(c["B.DE"], preise["B.DE"]["Close"])


@pytest.mark.parametrize("modul", ["trendfolge", "gewinnwachstum", "analystendepot"])
def test_alle_vorwaertstests_bewerten_zum_kaufkurs(modul, conn, monkeypatch):
    import importlib
    m = importlib.import_module(f"find_stocks.{modul}")
    tage = pd.bdate_range("2026-01-05", "2026-06-30")
    _aktie(conn, "A.DE", _flach(tage, 10.0), "de", "EUR")
    gesehen = []
    echt = depotsim.simulate
    monkeypatch.setattr(depotsim, "simulate", lambda res, closes, *a, **k: gesehen.append(closes) or echt(res, closes, *a, **k))
    res = [_trade("A.DE", "2026-01-12", "2026-06-15", 100.0, 0.0)]
    etf = pd.Series(100.0, index=tage)
    assert m._depot(conn, res, etf) if modul == "trendfolge" else m._depot(conn, res, etf, pd.Series(dtype=float))
    assert gesehen and all(c["A.DE"].asof(pd.Timestamp("2026-03-31")) == pytest.approx(100) for c in gesehen)


# --- Papier-Profil -----------------------------------------------------------------------------------------------

KERZEN = [("2026-12-01", 100, 101, 99, 100), ("2026-12-02", 100, 104, 95, 103)]


@pytest.fixture
def papier(conn, prof, monkeypatch):  # noqa: F811
    """Position mit Stop 90. Am 2. 12. ist das Tief 95; danach zieht die App den Stop auf 98 nach."""
    _bars(conn, "AAA.DE", KERZEN)
    pos = portfolio.buy(conn, prof, "AAA.DE", 5, 100.0, stop=90, on="2026-12-01", horizon="mittel")
    aktionen = []

    def check(c, name, **_k):
        from find_stocks import exits
        out = []
        for p in portfolio.open_positions(c, name):
            df = data.load_prices(c, p["ticker"])
            f = pd.DataFrame({"ma50": np.nan, "atr14": 1.0, "atr22": 1.0}, index=df.index)
            acts = [*exits.check_position(p, df, f, {}), *aktionen]
            out.append(scanner.PositionCheck(p, 0.0, 0.0, 0.0, acts, []))
        return out

    monkeypatch.setattr(scanner, "check", check)
    assert autopilot.check_exits(conn, prof) == []
    portfolio.update_stop(conn, pos["id"], 98.0)
    return conn, prof, aktionen


def test_papier_profil_verkauft_nicht_am_stop_der_eigenen_kerze(papier):
    """Zweiter Lauf ohne neue Kerze (Wochenende, Feiertag, Lauf von Hand): Das Tief 95 lag vor dem Stop 98."""
    conn, name, _ = papier
    assert autopilot.check_exits(conn, name) == []
    assert len(portfolio.open_positions(conn, name)) == 1


def test_papier_profil_verkauft_am_nachgezogenen_stop_der_naechsten_kerze(papier):
    conn, name, _ = papier
    _bars(conn, "AAA.DE", [("2026-12-03", 102, 103, 97, 99)])
    (v,) = autopilot.check_exits(conn, name)
    assert v["action"] == "verkauf" and v["price"] == pytest.approx(98.0)
    assert not portfolio.open_positions(conn, name)


def test_papier_profil_andere_regeln_loesen_weiter_aus(papier):
    from find_stocks.exits import ExitCheck
    conn, name, aktionen = papier
    aktionen.append(ExitCheck("verkaufen", "Zeitstop: 90 Handelstage gehalten", price=103.0))
    (v,) = autopilot.check_exits(conn, name)
    assert v == {"ticker": "AAA.DE", "action": "verkauf_geplant", "reason": "Zeitstop: 90 Handelstage gehalten"}
