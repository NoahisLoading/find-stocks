"""Tests zu den Funden der Gesamtprüfung (Signale, Live-Regeln, Backtest)."""
from __future__ import annotations

from find_stocks import news


# --- 1. News-Stichwörter an Wortgrenzen ---------------------------------------------------

def test_news_issued_ist_keine_klage():
    assert news.classify("Nvidia issued record revenue forecast")[0] != "klage_ermittlung"
    assert news.classify("Nvidia issued record revenue forecast")[0] == "zahlen_gut"


def test_news_teilwort_kein_treffer():
    assert news.classify("Company probed by regulators")[0] == "klage_ermittlung"
    assert news.classify("Investor sued the company")[0] == "klage_ermittlung"
    assert news.classify("Microprobes maker reports quarter")[0] == "sonstiges"
    assert news.classify("Bank defaults on bond payment")[0] == "insolvenz"


def test_news_mehrwortig_und_umlaute():
    assert news.classify("SAP hebt Prognose an")[0] == "prognose_hoch"
    assert news.classify("Firma XY: Übernahme durch Konkurrent")[0] == "uebernahme"
    assert news.classify("Übernahmeangebot für XY")[0] == "uebernahme"
    assert news.classify("XY kündigt Kapitalerhöhung an")[0] == "kapitalerhoehung"
    assert news.classify("Analysts see stock outperforming")[0] == "analyst_up"
    assert news.classify("Company raises guidance for 2027")[0] == "prognose_hoch"
    assert news.classify("Company to acquire rival")[0] == "uebernahme"
    assert news.classify("Company plans to acquireXY")[0] == "sonstiges"


# --- 2. Halteband-Urteil am Prüftag stabil -----------------------------------------------

def _panel_daten(n=900, k=12, seed=1):
    import numpy as np
    import pandas as pd
    from find_stocks.indicators import features
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2021-01-01", periods=n)
    feats, mk, sec, fund = {}, {}, {}, {}
    for i in range(k):
        r = rng.normal(0.0004, 0.02, len(idx))
        c = 100 * np.exp(np.cumsum(r))
        df = pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e6}, index=idx)
        t = f"T{i}"
        feats[t] = features(df)
        mk[t] = "us"
        sec[t] = "Tech"
        fund[t] = {"roa": rng.normal(0.08, 0.05), "gross_margin": rng.uniform(.2, .7),
                   "price_to_book": rng.uniform(1, 8), "forward_pe": rng.uniform(8, 40)}
    return idx, feats, mk, sec, fund


def test_halteband_rang_am_prueftag_kippt_nicht_am_folgetag():
    import pandas as pd
    from find_stocks import factors
    from find_stocks.scanner import band_check
    idx, feats, mk, sec, fund = _panel_daten()
    full = factors.build(feats, mk, sec, {}, fund, with_residual=False)
    prev = factors.build({t: f.iloc[:-1] for t, f in feats.items()}, mk, sec, {}, fund, with_residual=False)
    ohne = factors.build(feats, mk, sec, {}, None, with_residual=False)
    hz = {"rank_exit": 0.6, "rank_check_days": 21}
    df = pd.DataFrame({"Close": 1.0}, index=idx)
    pos = {"ticker": "T0", "entry_date": str(idx[len(idx) - 2 - 63].date())}  # Prüftag = vorletzter Tag
    for t in feats:
        pos["ticker"] = t
        d1, r1, _ = band_check(prev, pos, df.iloc[:-1], hz)
        d2, r2, _ = band_check(full, pos, df, hz)
        assert d1 == d2 == idx[-2]
        assert abs(r1 - r2) < 1e-12
        # wie im Backtest: ohne Qualität/Value
        assert abs(r2 - float(ohne.comp_rank.loc[idx[-2], t])) < 1e-12
    # Kaufsignal-Rang (letzte Zeile) enthält weiter Qualität/Value
    assert not full.comp_rank.iloc[-1].equals(full.comp_rank_band.iloc[-1])


# --- 3. Feiertag an einer Börse am letzten Panel-Tag ---------------------------------------

def test_feiertag_letzte_zeile_behaelt_alle_bausteine():
    import numpy as np
    import pandas as pd
    from find_stocks import factors
    from find_stocks.indicators import features
    rng = np.random.default_rng(2)
    idx = pd.bdate_range("2021-01-01", periods=900)
    feats, mk, sec = {}, {}, {}
    for m in ("us", "jp"):
        for i in range(10):
            c = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.02, len(idx))))
            df = pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e6}, index=idx)
            if m == "jp":
                df = df.iloc[:-1]  # Feiertag in Tokio am letzten Tag
            t = f"{m}{i}"
            feats[t] = features(df)
            mk[t] = m
            sec[t] = "Tech" if i % 2 else "Bank"
    p = factors.build(feats, mk, sec, {}, None, with_residual=False)
    jp = [t for t in feats if t.startswith("jp")]
    for k, z in p.z.items():
        vor = int(z.reindex(columns=jp).iloc[-2].notna().sum())
        assert int(z.reindex(columns=jp).iloc[-1].notna().sum()) == vor, k
    assert p.comp_rank[jp].iloc[-1].notna().sum() == 10
    # Kurswerte unverändert weitergeführt: 52W- und LowVol-Baustein wie am Vortag
    assert np.allclose(p.z["high52"][jp].iloc[-1], p.z["high52"][jp].iloc[-2])


# --- 4. Laufende Tageskerze nicht als Schlusskurs speichern ---------------------------------

def _kerzen(tage):
    import pandas as pd
    idx = pd.DatetimeIndex(pd.to_datetime(tage))
    return pd.DataFrame({"Open": 1.0, "High": 1.0, "Low": 1.0, "Close": 1.0, "Volume": 1.0}, index=idx)


def _utc(s):
    from datetime import datetime, timezone
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def test_laufende_kerze_je_boerse():
    from find_stocks import data
    df = _kerzen(["2026-12-11", "2026-12-14"])
    # US: 10 Uhr New York -> laufend; 16:30 New York -> Schluss steht
    assert len(data.drop_running_candle("AAPL", df, _utc("2026-12-14T15:00"))) == 1
    assert len(data.drop_running_candle("AAPL", df, _utc("2026-12-14T21:30"))) == 2
    # Kanada wie New York
    assert len(data.drop_running_candle("RY.TO", df, _utc("2026-12-14T18:00"))) == 1
    # Xetra: 17 Uhr Berlin laufend, 18 Uhr fertig
    assert len(data.drop_running_candle("SAP.DE", df, _utc("2026-12-14T16:00"))) == 1
    assert len(data.drop_running_candle("SAP.DE", df, _utc("2026-12-14T17:00"))) == 2
    # Tokio: 14 Uhr Ortszeit laufend, 16 Uhr fertig
    assert len(data.drop_running_candle("7203.T", df, _utc("2026-12-14T05:00"))) == 1
    assert len(data.drop_running_candle("7203.T", df, _utc("2026-12-14T07:00"))) == 2
    # Index nach Heimatbörse, Devisen erst nach Tagesende London
    assert len(data.drop_running_candle("^GDAXI", df, _utc("2026-12-14T17:00"))) == 2
    assert len(data.drop_running_candle("^GSPC", df, _utc("2026-12-14T17:00"))) == 1
    assert len(data.drop_running_candle("EURUSD=X", df, _utc("2026-12-14T22:00"))) == 1
    assert len(data.drop_running_candle("EURUSD=X", df, _utc("2026-12-15T01:00"))) == 2
    # eigene Reihen (FRED:/EZB:) bleiben unangetastet
    assert len(data.drop_running_candle("FRED:DGS10", df, _utc("2026-12-14T10:00"))) == 2


def test_laufende_kerze_sommerzeit_new_york():
    from find_stocks import data
    df = _kerzen(["2026-07-13", "2026-07-14"])
    # Sommer: 16:00 EDT = 20:00 UTC; mit Puffer erst 20:20 UTC fertig
    assert len(data.drop_running_candle("AAPL", df, _utc("2026-07-14T20:10"))) == 1
    assert len(data.drop_running_candle("AAPL", df, _utc("2026-07-14T20:30"))) == 2


def test_download_verwirft_laufende_kerze(monkeypatch):
    import sys
    import types
    from datetime import datetime, timezone
    import pandas as pd
    from find_stocks import data

    heute = datetime.now(timezone.utc).astimezone(data.ZoneInfo("America/New_York")).date()
    tage = [pd.Timestamp(heute) - pd.Timedelta(days=1), pd.Timestamp(heute)]
    fake = types.SimpleNamespace(download=lambda *a, **k: _kerzen(tage))
    monkeypatch.setitem(sys.modules, "yfinance", fake)

    class Offen(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.combine(heute, datetime.min.time().replace(hour=12),
                                    tzinfo=data.ZoneInfo("America/New_York")).astimezone(tz)

    monkeypatch.setattr(data, "datetime", Offen)
    got = data.download(["AAPL"], "2026-01-01", log=lambda *_: None)
    assert list(got["AAPL"].index) == [tage[0]]


# --- 8. Stop-Wächter: Handelszeiten je Börse ------------------------------------------------

def test_stop_waechter_handelszeiten():
    from datetime import datetime
    from find_stocks import push
    tue = datetime(2026, 12, 8)          # deutsche Zeit (ohne Zeitzone)
    # Kanada handelt zu US-Zeiten, nicht zu Euro-Zeiten
    assert not push.market_open("RY.TO", tue.replace(hour=10))
    assert push.market_open("RY.TO", tue.replace(hour=16))
    # Tokio: deutsche Vormittagsstunden sind dort Nachmittag/Abend
    assert push.market_open("7203.T", tue.replace(hour=3))
    assert not push.market_open("7203.T", tue.replace(hour=12))
    # London bis 16:30 Ortszeit = 17:30 deutsche Zeit (+ Schlussauktion)
    assert push.market_open("SHEL.L", tue.replace(hour=17, minute=40))
    assert not push.market_open("SHEL.L", tue.replace(hour=18, minute=0))
    # US über Zeitzone New York: in der Woche, in der nur die USA schon Sommerzeit haben (9. 3. 2026),
    # beginnt der Handel um 14:30 deutscher Zeit
    assert push.market_open("AAPL", datetime(2026, 3, 10, 14, 45))
    assert not push.market_open("AAPL", datetime(2026, 3, 10, 21, 45))


# --- 5. Hebelprodukte erkennen ohne Fehlalarme ---------------------------------------------

def test_is_leveraged_positiv():
    from find_stocks import rules
    for tk, name in [("3GOL.MI", "WisdomTree Gold 3x Daily Leveraged"),
                     ("SOXL", "Direxion Daily Semiconductor Bull 3X Shares"),
                     ("SOXS", "Direxion Daily Semiconductor Bear 3X Shares"),
                     ("TQQQ", "ProShares UltraPro QQQ"),
                     ("SSO", "ProShares Ultra S&P500"),
                     ("SDS", "ProShares UltraShort S&P500"),
                     ("QQQ3.L", "Leverage Shares 3x Long QQQ ETP"),
                     ("NVDL", "GraniteShares 2x Long NVDA Daily ETF"),
                     ("DE000XX", "Turbo Long Open End auf DAX"),
                     ("DE000YY", "Knock-Out Call Tesla"),
                     ("DE000ZZ", "Faktor-Zertifikat 4x Long Siemens"),
                     ("LQQ.PA", "Amundi Nasdaq-100 Daily (2x) Leveraged UCITS ETF"),
                     ("3LUS", None)]:
        assert rules.is_leveraged(tk, name), (tk, name)


def test_is_leveraged_negativ():
    from find_stocks import rules
    for tk, name in [("8TRA.DE", "Traton SE"), ("3IN.L", "3i Infrastructure plc"), ("III.L", "3i Group plc"),
                     ("DJCO", "Daily Journal Corporation"), ("BCM.V", "Bear Creek Mining Corporation"),
                     ("UCTT", "Ultra Clean Holdings, Inc."), ("BULL", "Webull Corp"),
                     ("LEVI", "Levi Strauss & Co."), ("SHV", "iShares Short Treasury Bond ETF"),
                     ("IWMO.L", "iShares Edge MSCI World Momentum Factor UCITS ETF"),
                     ("BMBL", "Bumble Inc."), ("SHOP", "Shopify Inc.")]:
        assert not rules.is_leveraged(tk, name), (tk, name)


# --- 6. Ampel: Vergleichsindex für alle Märkte ---------------------------------------------

def test_ampel_vergleichsindex_ausserhalb_us_de(monkeypatch):
    import numpy as np
    import pandas as pd
    from find_stocks.web import ampel
    idx = pd.bdate_range(end="2026-12-11", periods=300)
    kurse = pd.DataFrame({"Open": 1.0, "High": 1.0, "Low": 1.0, "Close": np.linspace(100, 130, 300),
                          "Volume": 1e6}, index=idx)
    geladen = []

    def load(conn, tk, start=None, clean=True):
        geladen.append(tk)
        return kurse
    monkeypatch.setattr(ampel.universe, "ensure_security", lambda conn, tk: {"ticker": tk, "market": "jp"})
    monkeypatch.setattr(ampel.data, "load_prices", load)
    out = ampel.payload(None, "7203.T")
    assert out["benchmark"] == "^N225" and "^N225" in geladen


# --- 7. Heatmap-Renditen je Reihe auf eigenem Kalender ---------------------------------------

def test_heatmap_rendite_eigener_kalender():
    import sqlite3
    from datetime import date
    import pandas as pd
    from find_stocks.web import market
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE prices (ticker TEXT, date TEXT, close REAL)")
    tage = pd.bdate_range(end=pd.Timestamp(date.today()) - pd.Timedelta(days=1), periods=300)
    feiertag = tage[-2]                      # US-Börse zu, Devisen handeln
    us = [t for t in tage if t != feiertag]
    conn.executemany("INSERT INTO prices VALUES (?,?,?)",
                     [("AAA", t.strftime("%Y-%m-%d"), 100.0 + i) for i, t in enumerate(us)])
    conn.executemany("INSERT INTO prices VALUES (?,?,?)",
                     [("EURUSD=X", t.strftime("%Y-%m-%d"), 1.1) for t in tage])
    market._CACHE.update(t=0.0, key=None, val=None)
    out = market._returns(conn)
    n = len(us)
    assert abs(out.loc["AAA", "1T"] - ((99.0 + n) / (98.0 + n) - 1) * 100) < 1e-9
    assert abs(out.loc["AAA", "1J"] - ((99.0 + n) / (99.0 + n - 252) - 1) * 100) < 1e-9
    assert out.loc["AAA", "price"] == 99.0 + n


# --- 9. Backtest: Spread-Stufe nach Umsatz in Euro -----------------------------------------

def test_backtest_spread_nach_euro_umsatz(home):
    from find_stocks import backtest, fees, markets
    from find_stocks.indicators import features
    from tests.conftest import make_prices
    data_, mk = {}, {}
    for k in range(8):
        data_[f"{1000 + k}.T"] = make_prices(n=700, drift=0.001 * (k - 4) / 4, seed=k, volume=5_000_000)
        mk[f"{1000 + k}.T"] = "jp"
    bench = make_prices(n=700, drift=0.0005, seed=98)
    fm = fees.model("tr", "bestpreis")
    res = backtest.run(data_, mk, {"jp": bench}, fm, 500.0, horizons=["mittel"])
    assert res
    eur = markets.approx_eur("JPY")
    for r in res:
        turn = features(data_[r.ticker])["turnover20"].loc[r.entry_date]
        assert r.spread_pct == fees.spread_pct(turn * eur, "jp")
        assert r.spread_pct != fees.spread_pct(turn, "jp")


# --- 10. Runde 25: Steuer auf Vorabpauschale vom Endwert abziehen ---------------------------

def test_runde25_rotation_gleich_welt_sparplan():
    import numpy as np
    import pandas as pd
    from find_stocks import runde16 as r16, runde25 as r25
    idx = pd.date_range("1991-11-30", "2026-10-31", freq="ME")
    w = pd.Series(np.random.default_rng(2).normal(0.0075, 0.045, len(idx)), index=idx)
    r = pd.DataFrame({"w": w, "scv": w, "value": w, "mom": w, "quality": w})
    z = pd.DataFrame({"w": 1.0, "scv": 0.0, "value": 0.0, "mom": 0.0, "quality": 0.0}, index=idx)
    a = r16.sparplan({"w": w}, {"w": 1.0})
    b = r25.sparplan_rotation(r, z)
    assert abs(a["steuer"] - b["steuer"]) < 0.05      # Cent-Rundung der Steuer je Buchung
    assert abs(a["endwert"] - b["endwert"]) < 0.05
    assert abs(a["irr"] - b["irr"]) < 1e-6


# --- 11. Vorwärtstests: Indexaustritt und neue Mitglieder ------------------------------------

def test_mitglieder_stand_zeitraeume():
    from find_stocks import gewinnwachstum as gw
    st = gw.mitglieder_stand(None, {"A", "B"}, "2026-12-10", {"X": "2026-12-01"})
    assert st["ticker"]["A"] == [[gw.FRUEH, None]] and st["ticker"]["X"] == [[gw.FRUEH, "2026-12-01"]]
    st = gw.mitglieder_stand(st, {"A", "C"}, "2026-12-11")          # B geht, C kommt
    assert st["ticker"]["B"] == [[gw.FRUEH, "2026-12-10"]]
    assert st["ticker"]["C"] == [["2026-12-11", None]]
    st = gw.mitglieder_stand(st, {"A", "B", "C"}, "2026-12-14")     # B kommt wieder
    assert st["ticker"]["B"] == [[gw.FRUEH, "2026-12-10"], ["2026-12-14", None]]
    assert gw.ist_mitglied(st, "B", "2026-12-09") and not gw.ist_mitglied(st, "B", "2026-12-11")
    assert not gw.ist_mitglied(st, "C", "2026-12-10") and gw.ist_mitglied(st, "C", "2026-12-11")


def _us_db(conn, n=10, end="2026-12-11", markt="us", indices="sp500", bench="SPY"):
    from find_stocks import data
    from tests.conftest import make_prices
    for k in range(n):
        tk = f"U{k}"
        conn.execute("INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) "
                     "VALUES (?,?,?,?,?,?,?)", (tk, tk, markt, "USD", "Tech" if k % 2 else "Bank", indices, end))
        data.store_prices(conn, tk, make_prices(n=1300, drift=0.0015 * (k - 3) / 4, seed=k, volume=5_000_000,
                                                end=end))
    data.store_prices(conn, bench, make_prices(n=1300, drift=0.0005, seed=99, end=end))
    conn.commit()


def _ausscheiden(conn, tk):
    conn.execute("UPDATE securities SET indices='ausgeschieden' WHERE ticker=?", (tk,))
    conn.commit()


def test_gewinnwachstum_austritt_verwirft_offenen_trade_nicht(conn):
    from find_stocks import gewinnwachstum as gw
    _us_db(conn)
    gw.update(conn, start="2026-06-01", log=lambda *_: None)
    offen = conn.execute("SELECT variante, ticker, signal_date FROM gw_trades WHERE status='offen'").fetchall()
    assert offen
    var, tk, sig = offen[0]
    _ausscheiden(conn, tk)
    gw.update(conn, start="2026-06-01", log=lambda *_: None)
    row = conn.execute("SELECT status, verworfen FROM gw_trades WHERE variante=? AND ticker=? AND signal_date=?",
                       (var, tk, sig)).fetchone()
    assert row[1] is None                         # nicht verworfen, läuft nach der Regel weiter


def test_gewinnwachstum_neues_mitglied_ohne_rueckwirkende_trades(conn):
    from find_stocks import data, gewinnwachstum as gw
    from tests.conftest import make_prices
    _us_db(conn)
    gw.update(conn, start="2026-06-01", log=lambda *_: None)
    # neues Mitglied mit langer Kurshistorie und starkem Trend: hätte seit Juni Signale gehabt
    conn.execute("INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) "
                 "VALUES ('NEU','NEU','us','USD','Tech','sp500','2026-12-11')")
    data.store_prices(conn, "NEU", make_prices(n=1300, drift=0.004, seed=42, volume=5_000_000, end="2026-12-11"))
    conn.commit()
    gw.update(conn, start="2026-06-01", log=lambda *_: None)
    sigs = [r[0] for r in conn.execute("SELECT signal_date FROM gw_trades WHERE ticker='NEU'")]
    assert all(s >= "2026-12-11" for s in sigs)


def test_gewinnwachstum_ausgeschiedener_ohne_neue_kurse_endet(conn):
    from find_stocks import gewinnwachstum as gw
    _us_db(conn)
    gw.update(conn, start="2026-06-01", log=lambda *_: None)
    var, tk, sig = conn.execute("SELECT variante, ticker, signal_date FROM gw_trades WHERE status='offen'").fetchone()
    _ausscheiden(conn, tk)
    conn.execute("DELETE FROM prices WHERE ticker=? AND date > '2026-11-30'", (tk,))   # z. B. übernommen
    conn.commit()
    gw.update(conn, start="2026-06-01", log=lambda *_: None)
    row = conn.execute("SELECT status, reason, exit_date, verworfen FROM gw_trades WHERE variante=? AND ticker=? "
                       "AND signal_date=?", (var, tk, sig)).fetchone()
    assert tuple(row) == ("beendet", "Kursdaten enden", "2026-11-30", None)


def _ad_patch(monkeypatch):
    import pandas as pd
    from find_stocks import analystendepot as ad
    monkeypatch.setattr(ad.edgar, "load_facts", lambda conn, tickers=None: pd.DataFrame({"ticker": [f"U{k}" for k in range(10)]
                                                                           + ["NEU"]}))

    def themes(prep, facts, sc, mk, shares, log=None):
        S = prep.panel.mom_rank.copy()
        if "NEU" in S.columns:
            S["NEU"] = 2.0          # neues Mitglied immer ganz oben
        return {k: S for k in ["S", *ad.runde15.THEMES]}, None
    monkeypatch.setattr(ad.runde15, "build_themes", themes)
    return ad


def test_analystendepot_austritt_verwirft_offenen_trade_nicht(conn, monkeypatch):
    ad = _ad_patch(monkeypatch)
    _us_db(conn, markt="us_mid", indices="sp400", bench="^SP400")
    ad.update(conn, start="2026-06-01", log=lambda *_: None)
    offen = conn.execute("SELECT ticker, signal_date FROM ad_trades WHERE status='offen'").fetchall()
    assert offen
    tk, sig = offen[0]
    _ausscheiden(conn, tk)
    ad.update(conn, start="2026-06-01", log=lambda *_: None)
    row = conn.execute("SELECT status, verworfen FROM ad_trades WHERE ticker=? AND signal_date=?", (tk, sig)).fetchone()
    assert row[1] is None


def test_analystendepot_austritt_verkauf_am_naechsten_monatsende(conn, monkeypatch):
    import pandas as pd
    from find_stocks import gewinnwachstum as gw
    ad = _ad_patch(monkeypatch)
    _us_db(conn, markt="us_mid", indices="sp400", bench="^SP400")
    ad.update(conn, start="2026-06-01", log=lambda *_: None)
    tk, sig = conn.execute("SELECT ticker, signal_date FROM ad_trades WHERE status='offen'").fetchone()
    # Austritt Mitte November (Stand so, als hätte ein Lauf ihn am 13. 11. zuletzt gesehen)
    st = ad._state_get(conn, "mitglieder")
    st["ticker"][tk] = [[gw.FRUEH, "2026-11-13"]]
    ad._state_set(conn, "mitglieder", st)
    _ausscheiden(conn, tk)
    ad.update(conn, start="2026-06-01", log=lambda *_: None)
    row = conn.execute("SELECT status, exit_date, verworfen FROM ad_trades WHERE ticker=? AND signal_date=?",
                       (tk, sig)).fetchone()
    nov_ende = pd.bdate_range("2026-11-01", "2026-11-30")[-1]
    assert tuple(row) == ("beendet", str((nov_ende + pd.offsets.BDay(1)).date()), None)


def test_analystendepot_neues_mitglied_ohne_rueckwirkende_trades(conn, monkeypatch):
    from find_stocks import data
    from tests.conftest import make_prices
    ad = _ad_patch(monkeypatch)
    _us_db(conn, markt="us_mid", indices="sp400", bench="^SP400")
    ad.update(conn, start="2026-06-01", log=lambda *_: None)
    conn.execute("INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) "
                 "VALUES ('NEU','NEU','us_mid','USD','Tech','sp400','2026-12-11')")
    data.store_prices(conn, "NEU", make_prices(n=1300, drift=0.004, seed=42, volume=5_000_000, end="2026-12-11"))
    conn.commit()
    ad.update(conn, start="2026-06-01", log=lambda *_: None)
    assert [r[0] for r in conn.execute("SELECT signal_date FROM ad_trades WHERE ticker='NEU'")] == []


def _tf_db(conn):
    from find_stocks import data
    from tests.conftest import make_prices
    for k in range(4):
        tk = f"U{k}"
        conn.execute("INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) "
                     "VALUES (?,?,?,?,?,?,?)", (tk, tk, "us", "USD", "", "sp500", "2026-12-11"))
        data.store_prices(conn, tk, make_prices(n=900, drift=0.002, vol=0.01, seed=3 + k, end="2026-12-11"))
    data.store_prices(conn, "SPY", make_prices(n=900, drift=0.0005, seed=4, end="2026-12-11"))
    conn.commit()


def test_trendfolge_austritt_endet_nicht_mit_altem_ergebnis(conn):
    from find_stocks import trendfolge
    _tf_db(conn)
    trendfolge.update(conn, start="2025-06-01", log=lambda *_: None)
    tk, sig = conn.execute("SELECT ticker, signal_date FROM tf_trades WHERE status='offen'").fetchone()
    _ausscheiden(conn, tk)
    # Kurse laufen weiter (Tageslauf lädt sie nach): Trade folgt weiter dem Stop, wird nicht vergessen
    trendfolge.update(conn, start="2025-06-01", log=lambda *_: None)
    assert conn.execute("SELECT status FROM tf_trades WHERE ticker=? AND signal_date=?",
                        (tk, sig)).fetchone()[0] == "offen"
    # Kurse enden (z. B. Übernahme): Trade endet mit dem letzten Kurs statt offen mit altem Ergebnis
    conn.execute("DELETE FROM prices WHERE ticker=? AND date > '2026-11-20'", (tk,))
    conn.commit()
    trendfolge.update(conn, start="2025-06-01", log=lambda *_: None)
    row = conn.execute("SELECT status, exit_date FROM tf_trades WHERE ticker=? AND signal_date=?", (tk, sig)).fetchone()
    assert tuple(row) == ("beendet", "2026-11-20")


def test_trendfolge_neues_mitglied_ohne_rueckwirkende_trades(conn):
    from find_stocks import data, trendfolge
    from tests.conftest import make_prices
    _tf_db(conn)
    trendfolge.update(conn, start="2024-08-01", log=lambda *_: None)
    conn.execute("INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) "
                 "VALUES ('NEU','NEU','us','USD','','sp500','2026-12-11')")
    data.store_prices(conn, "NEU", make_prices(n=900, drift=0.0015, vol=0.02, seed=10, end="2026-12-11"))
    conn.commit()
    trendfolge.update(conn, start="2024-08-01", log=lambda *_: None)
    assert [r[0] for r in conn.execute("SELECT signal_date FROM tf_trades WHERE ticker='NEU' "
                                       "AND signal_date < '2026-12-11'")] == []


def test_news_deutsche_komposita_treffen():
    from find_stocks import news
    assert news.classify("Sammelklage gegen Bayer eingereicht")[0] == "klage_ermittlung"
    assert news.classify("Varta stellt Insolvenzantrag")[0] == "insolvenz"
    assert news.classify("Nvidia issued record revenue forecast")[0] != "klage_ermittlung"


def test_scanner_bevorzugt_signale_ohne_nicht_belegt(conn, monkeypatch):
    from find_stocks import portfolio, scanner
    from find_stocks.signals import Signal
    from tests.test_integration import seed_universe

    seed_universe(conn, 25)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    # T00.DE und T01.DE erhalten künstlich Signale: T00 nur 'insider_cluster' (nicht belegt, hoher Score),
    # T01 erhält 'momentum_trend' (schwach, kleinerer Score) UND 'insider_cluster' (nicht belegt, höherer Score).
    def fake_detect(tk, *_args, **_kwargs):
        if tk == "T01.DE":
            return [
                Signal(tk, "momentum_trend", "long", "mittel", 60.0, ["test"]),
                Signal(tk, "insider_cluster", "long", "swing", 95.0, ["insider"]),
            ]
        if tk == "T00.DE":
            return [Signal(tk, "insider_cluster", "long", "swing", 95.0, ["insider"])]
        return []

    monkeypatch.setattr(scanner, "detect_row", fake_detect)
    monkeypatch.setattr(scanner.news, "recent_insider_cluster", lambda *_a, **_k: None)
    monkeypatch.setattr(scanner.markets_mod, "evidence_table",
                        lambda: {"momentum_trend": {"de": "schwach"}})

    cands, _ = scanner.scan(conn, "P", markets=["de"], show_all=True, top=1)
    assert len(cands) == 1
    assert cands[0].ticker == "T01.DE"
    assert cands[0].setup == "momentum_trend"


def test_app_has_belegt_signal_filter():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "find_stocks" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert '["belegt", "Ohne „nicht belegt“"]' in js
    assert 'S.filter === "belegt"' in js
