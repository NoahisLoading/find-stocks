"""Runde 21: 8-K-Meldungen als News-Ersatz, zeitpunktgenau eingeordnet."""
import numpy as np
import pandas as pd

from find_stocks import runde21


def test_classify_richtung_nur_aus_kursreaktion():
    assert runde21.classify("2.02,9.01", 0.05) == (1, 0, 0)
    assert runde21.classify("2.02,9.01", -0.03) == (0, 1, 0)
    assert runde21.classify("2.02", 0.01) == (0, 0, 0)
    assert runde21.classify("8.01", 0.20) == (0, 0, 0)        # Richtung nur bei Quartalszahlen
    assert runde21.classify("4.02,9.01", 0.10) == (0, 1, 1)   # Bilanzkorrektur immer schlecht


def test_parse_submissions_nur_8k():
    js = {"filings": {"recent": {"accessionNumber": ["a", "b"], "filingDate": ["2020-01-02", "2020-02-03"],
                                 "acceptanceDateTime": ["x", "y"], "form": ["8-K", "10-Q"], "items": ["2.02", ""]},
                      "files": [{"name": "CIK1-submissions-001.json"}]}}
    rows, files = runde21.parse_submissions(js)
    assert [r["accession"] for r in rows] == ["a"] and files == ["CIK1-submissions-001.json"]


def test_ereignis_erst_am_schluss_nach_dem_meldetag():
    idx = pd.bdate_range("2021-01-04", periods=10)
    c = np.full(10, 100.0)
    c[3:] = 110.0                       # Sprung am Tag nach der Meldung (Meldung Tag 2 nach Börsenschluss)
    data = {"X": pd.DataFrame({"Close": c}, index=idx)}
    m = pd.DataFrame({"ticker": ["X"], "filed": [idx[2].strftime("%Y-%m-%d")], "form": ["8-K"], "items": ["2.02"]})
    ev = runde21.events(m, data, None, idx)
    assert ev["gut"]["X"].tolist() == [0, 0, 0, 1, 0, 0, 0, 0, 0, 0]
    fl = runde21.flags(ev)
    assert fl["gut10"]["X"].iloc[2] == 0 and fl["gut10"]["X"].iloc[3] == 1 and fl["gut10"]["X"].iloc[9] == 1


def test_lockern_und_veto_im_backtest(home):
    from find_stocks import db, fees, research
    from tests.test_integration import seed_universe
    conn = db.connect()
    seed_universe(conn)
    dfs, mk, sc, bench, shares = research.load(conn, None)
    prep = research.prepare(dfs, mk, sc, bench, shares)
    idx = prep.panel.comp_rank.index
    cols = prep.panel.comp_rank.columns
    fm = fees.model("tr", "bestpreis")
    base = research.run_variant(prep, research.Variant("basis", "-", "-"), fm, 1000.0)
    assert base
    prep.extra_z["immer"] = pd.DataFrame(1.0, index=idx, columns=cols)
    veto = research.run_variant(prep, research.Variant("v", "-", "-", veto_on="immer"), fm, 1000.0)
    assert veto == []
    relax = research.run_variant(prep, research.Variant("l", "-", "-", relax_on="immer", relax_ma200=0.5), fm, 1000.0)
    assert len(relax) >= len(base) or {r.ticker for r in relax} != {r.ticker for r in base}
    conn.close()
