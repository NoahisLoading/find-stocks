"""Runde 34: Alpha gegen einen Index-ETF mit Dividenden, t-Wert für überlappende Trades, Trennung von „robust“."""
import math
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from find_stocks import autopilot, backtest, data, markets, runde7, runde9, runde34, scanner, vergleichsindex
from find_stocks.backtest import TradeResult

TAGE = pd.bdate_range("2015-01-01", periods=600)


def reihe(rendite_pa: float, tage=TAGE, start=100.0) -> pd.DataFrame:
    c = start * (1 + rendite_pa) ** (np.arange(len(tage)) / 252)
    return pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1e6}, index=tage)


def trade(i: int, j: int, brutto: float, kosten: float = 0.5, **kw) -> TradeResult:
    return TradeResult("X", "momentum_trend", "long", "mittel", TAGE[i - 1], j - i, brutto, brutto - kosten, "Zeitstop",
                       kosten, kw.pop("bench", 0.0), 50.0, kw.pop("markt", "eu"), 0.1, TAGE[i], TAGE[j], 100.0, "mittel", **kw)


# ---------------------------------------------------------------- Vergleichsreihe

def test_jeder_markt_hat_eine_vergleichsreihe_mit_dividenden():
    assert all(m.etf for m in markets.MARKETS.values())
    # Yahoo-Indizes mit ^ sind Kursindizes, einzige Ausnahme ist der DAX (Performance-Index)
    assert [m.key for m in markets.MARKETS.values() if m.etf.startswith("^")] == ["de"]
    assert len(markets.etf_tickers()) == len(set(markets.etf_tickers())) == 14


def test_aktie_die_nur_die_dividende_mitnimmt_hat_kein_alpha():
    """Aktie = Index samt 3 % Dividende. Gegen den Kursindex sah das wie Können aus, gegen den ETF nicht."""
    kurs, mit = reihe(0.05), reihe(0.0815)
    brutto = (mit["Close"].iat[350] / mit["Close"].iat[250] - 1) * 100
    bench = backtest.bench_return(kurs["Close"], kurs["Open"], TAGE[250], TAGE[350])
    t = trade(250, 350, brutto, kosten=0.0, bench=bench)
    vergleichsindex.ergaenzen([t], {"eu": mit})
    assert t.net_pct - t.bench_pct > 1.0
    assert t.net_pct - t.bench_div_pct == pytest.approx(0.0, abs=1e-9)


def test_ohne_vergleichsreihe_keine_daten_statt_null():
    spaet = reihe(0.05, TAGE[300:])
    faelle = {"kein Markt": trade(250, 350, 5.0, markt="us"), "Reihe beginnt später": trade(250, 350, 5.0),
              "Reihe beginnt am Kauftag": trade(300, 350, 5.0)}
    vergleichsindex.ergaenzen(list(faelle.values()), {"eu": spaet})
    assert all(math.isnan(t.bench_div_pct) for t in faelle.values()), faelle
    ende = trade(100, 350, 5.0)
    vergleichsindex.ergaenzen([ende], {"eu": reihe(0.05, TAGE[:300])})   # Reihe endet vor dem Verkauf
    assert math.isnan(ende.bench_div_pct)
    assert math.isnan(vergleichsindex.rendite(None, TAGE[1], TAGE[2]))


def test_verkauf_zur_eroeffnung_misst_auch_den_index_bis_zur_eroeffnung():
    r = reihe(0.0)
    r.loc[TAGE[350], "Close"] = 110.0
    auf, zu = trade(250, 350, 5.0, exit_at_open=True), trade(250, 350, 5.0)
    vergleichsindex.ergaenzen([auf, zu], {"eu": r})
    assert auf.bench_div_pct == pytest.approx(0.0)
    assert zu.bench_div_pct == pytest.approx(10.0)


def test_short_gegen_index_dreht_das_vorzeichen():
    assert vergleichsindex.rendite(reihe(0.10), TAGE[10], TAGE[262], "short") == pytest.approx(-10.0)


def test_bereinigen_wirft_kaputte_tage_weg_und_fuellt_nichts_auf():
    kurs, etf = reihe(0.05), reihe(0.08)
    etf.iloc[200:202] /= 10            # NIFTYBEES 19./20. 12. 2019: Split zwei Tage zu früh verbucht
    etf.iloc[50, etf.columns.get_loc("Close")] = 0.0
    out, info = vergleichsindex.bereinigen(etf, kurs)
    assert info == {"verworfen": 3, "ab": TAGE[0].date().isoformat()}
    assert not {TAGE[50], TAGE[200], TAGE[201]} & set(out.index)
    assert len(out) == len(etf) - 3
    # ein Trade über die Lücke rechnet mit den echten Kursen davor und danach
    assert vergleichsindex.rendite(out, TAGE[190], TAGE[210]) == pytest.approx((1.08 ** (20 / 252) - 1) * 100)


def test_dauerhafter_sprung_schneidet_die_zeit_davor_ab():
    kurs, etf = reihe(0.05), reihe(0.08)
    etf.iloc[:300] *= 4                # 0050.TW Anfang 2014: ältere Kurse in anderer Stückelung
    out, info = vergleichsindex.bereinigen(etf, kurs)
    assert TAGE[299] < out.index[0] <= TAGE[310]
    assert info["verworfen"] == len(etf) - len(out) and info["ab"] == out.index[0].date().isoformat()


def test_dividenden_und_andere_zusammensetzung_sind_kein_datenfehler():
    rng = np.random.default_rng(1)
    kurs = reihe(0.05)
    etf = kurs * np.exp(np.cumsum(rng.normal(0.0002, 0.006, len(TAGE))))[:, None]
    out, info = vergleichsindex.bereinigen(etf, kurs)
    assert info["verworfen"] == 0 and len(out) == len(etf)


def test_kaputte_eroeffnung_zaehlt_nicht():
    etf = reihe(0.0)
    etf.iloc[250, etf.columns.get_loc("Open")] = 1.0
    out, _ = vergleichsindex.bereinigen(etf)
    assert math.isnan(out["Open"].iat[250])
    assert vergleichsindex.rendite(out, TAGE[250], TAGE[300]) == pytest.approx(0.0)


def test_reihe_aus_der_datenbank(conn):
    kurs, etf = reihe(0.05), reihe(0.08)
    data.store_prices(conn, "^STOXX", kurs)
    leer, info = vergleichsindex.reihe(conn, "eu")
    assert leer.empty and info["ab"] is None
    data.store_prices(conn, "EXSA.DE", etf)
    alle = vergleichsindex.reihen(conn, ["eu", "ch_nord", "gibtsnicht"])
    assert set(alle) == {"eu", "ch_nord"} and len(alle["eu"]) == len(etf)


def test_kleine_ausschuettung_laedt_die_vergleichsreihe_ganz_neu(conn, monkeypatch):
    """0,4 % Ausschüttung liegen unter der 2-%-Schwelle der Aktien; bei der Vergleichsreihe fehlten sie sonst für immer."""
    heute = pd.Timestamp.today().normalize()
    tage = pd.bdate_range(end=heute, periods=300)
    alt = reihe(0.0, tage[:-1])
    neu = reihe(0.0, tage)
    neu.iloc[:-1] *= 0.996
    abrufe = []

    def download(tks, start, **_):
        abrufe.append((tuple(tks), start))
        return {t: neu[neu.index >= start] for t in tks}

    monkeypatch.setattr(data, "download", download)
    monkeypatch.setattr(data.time, "sleep", lambda *_: None)
    for tk in ("EXSA.DE", "SAP.DE"):
        data.store_prices(conn, tk, alt)
    data.update(conn, ["EXSA.DE", "SAP.DE"], log=lambda *_: None)
    assert data.load_prices(conn, "EXSA.DE")["Close"].iat[0] == pytest.approx(99.6)
    assert data.load_prices(conn, "SAP.DE")["Close"].iat[0] == pytest.approx(100.0)   # Aktien unverändert
    assert [t for t, _ in abrufe] == [("EXSA.DE", "SAP.DE"), ("EXSA.DE",)]


# ---------------------------------------------------------------- t-Wert

def test_newey_west_von_hand():
    """Vier Monate, 0 Handelstage Haltedauer -> 1 Verzögerung, Gewicht 1/2."""
    d = pd.to_datetime(["2020-01-15", "2020-02-15", "2020-03-15", "2020-04-15"])
    v = [1.0, 2.0, 4.0, 5.0]
    u = np.array(v) - 3.0
    s = (u @ u + 2 * 0.5 * (u[1:] @ u[:-1])) * 4 / 3
    t, n = backtest.t_newey_west(v, d, 0)
    assert n == 4 and t == pytest.approx(3.0 / (math.sqrt(s) / 4))


def test_newey_west_ueberspringt_monate_ohne_einstieg():
    """Januar und März sind zwei Monate auseinander, mit einer Verzögerung also ohne gemeinsamen Beitrag."""
    d = pd.to_datetime(["2020-01-15", "2020-03-15", "2020-05-15"])
    t, n = backtest.t_newey_west([1.0, 2.0, 6.0], d, 0)
    assert n == 3 and t == pytest.approx(backtest.t_cluster([1.0, 2.0, 6.0], d)[0])


def test_newey_west_ist_bei_ueberlappung_strenger():
    """Gemeinsame Bewegung über sechs Monate: Der alte t-Wert schlägt viel zu oft an."""
    rng = np.random.default_rng(7)
    d = pd.date_range("2005-01-15", periods=180, freq="MS")
    alt = neu = 0
    for _ in range(400):
        f = np.convolve(rng.normal(size=186), np.ones(6), "valid")[:180]
        alt += abs(backtest.t_cluster(f, d)[0]) > 2
        neu += abs(backtest.t_newey_west(f, d, 100)[0]) > 2
    assert alt > 100 and neu < 60, (alt, neu)


def test_newey_west_ohne_genug_daten():
    d = pd.to_datetime(["2020-01-15", "2020-02-15"])
    assert math.isnan(backtest.t_newey_west([1.0, 2.0], d, 20)[0])
    d3 = pd.to_datetime(["2020-01-15", "2020-02-15", "2020-03-15"])
    assert math.isnan(backtest.t_newey_west([1.0, 1.0, 1.0], d3, 20)[0])
    assert math.isnan(backtest.t_newey_west([1.0, 2.0, 3.0], d3, float("nan"))[0])


# ---------------------------------------------------------------- Kennzahlen und Etikett

def viele(netto, bench_div, monate=60) -> list[TradeResult]:
    rng = np.random.default_rng(3)
    out = []
    for m, d in enumerate(pd.date_range("2014-01-10", periods=monate, freq="MS")):
        for k in range(4):
            x = netto + rng.normal(0, 1.0)
            out.append(TradeResult(f"T{k}", "momentum_trend", "long", "mittel", d, 20, x + 0.5, x, "Zeitstop", 0.5, 0.0,
                                   50.0, "eu", 0.1, d, d + pd.Timedelta(days=28), 100.0, "mittel", bench_div_pct=bench_div))
    return out


def test_robust_und_mehr_als_der_index_sind_zwei_urteile():
    """Steigender Markt: +3 % je Trade nach Kosten, der Index-ETF macht aber dasselbe."""
    r = backtest.stats(viele(3.0, 3.0)).to_dict("records")[0]
    assert backtest.robust(r) and backtest.gegen_index(r) == "nicht belegt"
    assert abs(r["alpha_div_pct"]) < 0.3 and r["alpha_trades"] == r["trades"]
    r = backtest.stats(viele(3.0, 1.0)).to_dict("records")[0]
    assert backtest.robust(r) and backtest.gegen_index(r) == "ja" and r["t_alpha"] > 2
    assert r["alpha_div_pct"] == pytest.approx(r["avg_net_pct"] - 1.0, abs=0.011)   # nach Kosten


def test_gegen_index_ohne_vergleichsreihe():
    r = backtest.stats(viele(3.0, float("nan"))).to_dict("records")[0]
    assert r["alpha_div_pct"] is None and backtest.gegen_index(r) == "keine Daten"
    gemischt = viele(3.0, 1.0)
    for t in gemischt[: len(gemischt) // 5]:
        t.bench_div_pct = float("nan")
    r = backtest.stats(gemischt).to_dict("records")[0]
    assert r["alpha_trades"] == 192 and backtest.gegen_index(r) == "keine Daten"   # nur 80 % belegt
    alt = {k: v for k, v in r.items() if k not in ("alpha_div_pct", "t_alpha", "alpha_trades")}
    assert backtest.gegen_index(alt) == "keine Daten"   # Zeilen aus der Zeit vor Runde 34


def test_vergleich_aendert_robust_und_bisheriges_alpha_nicht():
    ohne, mit = (backtest.stats(viele(3.0, b)).to_dict("records")[0] for b in (float("nan"), 9.0))
    neu = {"alpha_div_pct", "t_alpha", "alpha_trades"}
    assert {k: v for k, v in ohne.items() if k not in neu} == {k: v for k, v in mit.items() if k not in neu}


def test_kennzahlen_ueberstehen_speichern_und_export(conn):
    backtest.save_stats(conn, backtest.stats(viele(3.0, 1.0)), "tr:bestpreis")
    r = backtest.load_stats(conn, "tr:bestpreis")[("momentum_trend", "mittel")]
    assert backtest.gegen_index(r) == "ja"
    assert backtest.import_stats(conn, [r], "tr:bestpreis") == 1
    assert backtest.load_stats(conn, "tr:bestpreis")[("momentum_trend", "mittel")]["t_alpha"] == r["t_alpha"]


def test_etikett_mit_dividendenindex():
    voll, halb = "2012–2026", ["2012–2018", "2019–2026"]
    basis = {"markt": "x", "trades": 200, "alpha_pct": 2.0, "t_alpha": 3.0}
    pt = pd.DataFrame([{**basis, "zeitraum": z, "mit_vergleich": 200, "alpha_div_pct": a, "t_alpha_nw": 2.4}
                       for z, a in ((voll, 1.0), (halb[0], 0.5), (halb[1], 1.5))])
    dep = pd.DataFrame([{"markt": "x", "zeitraum": z, "median": 5.0, "etf": 9.0, "schlaegt_etf_pct": 10,
                         "rueckgang_median": -40, "etf_rueckgang": -20} for z in (voll, *halb)])
    neu = {"alpha": runde9.ALPHA_DIVIDENDEN}
    assert runde9.label("x", pt, dep, voll, halb, **neu)["stufe"] == "schwach"
    for spalte, zeile, wert in (("t_alpha_nw", 0, 1.9), ("alpha_div_pct", 1, -0.1), ("mit_vergleich", 0, 170),
                                ("alpha_div_pct", 2, None)):
        p = pt.copy()
        p.loc[zeile, spalte] = wert
        assert runde9.label("x", p, dep, voll, halb, **neu)["stufe"] == "nicht belegt", spalte
        assert runde9.label("x", p, dep, voll, halb)["stufe"] == "schwach"   # alte Rechnung bleibt nachrechenbar


def test_runde34_stuft_nur_herab(monkeypatch):
    def lauf(key, bench):
        monkeypatch.setattr(runde7, "run_market", lambda *a, **k: ({"T": None}, res))
        monkeypatch.setattr(vergleichsindex, "reihe", lambda c, m: (m, {"ticker": m, "ab": "2010", "verworfen": 0}))
        monkeypatch.setattr(vergleichsindex, "ergaenzen", lambda trades, v: [setattr(
            t, "bench_div_pct", bench[v[key]]) for t in trades])
        return runde34.markt(None, key, None, log=lambda *_: None)

    res = viele(3.0, 0.0, monate=130)
    monkeypatch.setattr(markets, "evidence", lambda s, m, t=None: {"tw": "belastbar", "kr": "nicht belegt"}.get(m, "schwach"))
    assert lauf("eu", {"eu": 1.0})[1]["neu"] == "schwach"
    assert lauf("eu", {"eu": 3.0})[1]["neu"] == "nicht belegt"
    assert lauf("tw", {"tw": 1.0})[1]["neu"] == "belastbar"
    assert lauf("kr", {"kr": 1.0})[1]["neu"] == "nicht belegt"           # keine Hochstufung
    pt, urteil = lauf("cn", {"cn": 1.0, "asien": 3.0})                   # die strengere Reihe zählt
    assert urteil["neu"] == "nicht belegt" and list(pt["vergleich"].unique()) == ["cn", "asien"]


# ---------------------------------------------------------------- Etikett ändert die Anzeige, nicht die Auswahl

def test_auswahl_bleibt_auf_dem_stand_vor_runde_34():
    """Reihenfolge und Papier-Profil: laufende Vorwärtstests bekommen durch neue Etiketten keine andere Auswahl."""
    neu = {k: markets.evidence("momentum_trend", k) for k in markets.all_keys()}
    alt = {k: markets.auswahl("momentum_trend", k) for k in markets.all_keys()}
    assert [k for k, v in neu.items() if v != "nicht belegt"] == ["au", "cn"]
    assert [k for k, v in alt.items() if v == "nicht belegt"] == ["de", "us_small", "uk", "jp", "kr"]
    assert markets.auswahl("momentum_down", "us") == "nicht belegt"   # ohne eingefrorenen Stand: das Etikett
    assert markets.auswahl("breakout", "us") == "ungetestet"
    assert markets.auswahl("x", "us", {"x": {"us": "schwach"}}) == "schwach"


def test_papier_profil_kauft_trotz_neuem_etikett_aber_nicht_trotz_anderer_warnung():
    hint = "USA: " + markets.EVIDENCE_TEXT["nicht belegt"]
    c = {"sizing_ok": True, "side": "long", "shares": 3, "entry_max": 11.0, "stop": 8.0, "warnings": [hint],
         "market_hint": hint}
    assert autopilot.eligible(c)
    assert not autopilot.eligible({**c, "warnings": [hint, "Datenproblem"]})
    assert not autopilot.eligible({**c, "market_hint": ""})          # Markt war auch vorher „nicht belegt“
    assert not autopilot.eligible({**c, "market_hint": "", "warnings": ["Datenproblem"]})
    assert autopilot.eligible({**c, "warnings": [], "market_hint": ""})


def test_reihenfolge_nach_eingefrorenem_stand():
    def kand(**kw):
        return SimpleNamespace(evidence="schwach", **{"market_auswahl": "", "market_evidence": "nicht belegt", **kw})
    assert scanner._has_evidence(kand(market_auswahl="schwach"))
    assert not scanner._has_evidence(kand(market_auswahl="nicht belegt", market_evidence="schwach"))
    assert not scanner._has_evidence(kand())


def test_app_trennt_robust_und_mehr_als_der_index():
    js = (Path(scanner.__file__).parent / "web" / "static" / "app.js").read_text(encoding="utf-8")
    karte = js[js.index("function backtestCard("):js.index("function forwardCard(")]
    assert "<th>Nach Kosten</th><th>Alpha</th><th>Mehr als der Index</th>" in karte
    assert "r.alpha_pct" not in js   # Alpha gegen den Kursindex steht nirgends mehr als Vorsprung
    for urteil in ("ja", '"nicht belegt"', '"keine Daten"'):
        assert re.search(rf"^  {urteil}: \{{ col: ", js[js.index("const GEGEN_INDEX"):], re.M), urteil
