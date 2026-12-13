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
