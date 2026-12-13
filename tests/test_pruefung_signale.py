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
