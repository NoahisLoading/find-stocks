from datetime import date

import numpy as np
import pandas as pd

from find_stocks import buffett


def _facts(years, flows, insts, ticker="AAA"):
    rows = []
    for y in years:
        s, e, f = f"{y}-01-01", f"{y}-12-31", f"{y + 1}-02-15"
        for item, fn in flows.items():
            concept = buffett.edgar.concept_names(item)[0]
            rows.append(dict(ticker=ticker, cik=1, item=item, concept=concept, start=s, end=e, val=fn(y),
                             form="10-K", filed=f))
        for item, fn in insts.items():
            concept = buffett.edgar.concept_names(item)[0]
            rows.append(dict(ticker=ticker, cik=1, item=item, concept=concept, start=None, end=e, val=fn(y),
                             form="10-K", filed=f))
    return pd.DataFrame(rows)


def test_qualitaetsfirma_erfuellt_alles_und_gilt_erst_nach_meldung():
    years = [2015, 2016, 2017]
    k = lambda y: 1 + 0.1 * (y - 2015)  # noqa: E731
    flows = {"rev": lambda y: 1000 * k(y), "gp": lambda y: 600 * k(y), "ni": lambda y: 250 * k(y),
             "sga": lambda y: 120 * k(y), "rnd": lambda y: 50 * k(y), "dep": lambda y: 30 * k(y),
             "interest": lambda y: 5, "opinc": lambda y: 400 * k(y), "capex": lambda y: 40 * k(y),
             "buyback": lambda y: 100}
    insts = {"assets": lambda y: 2000, "liab": lambda y: 600, "equity": lambda y: 1400, "cash": lambda y: 500,
             "ltdebt": lambda y: 200, "retained": lambda y: 1000 + 100 * (y - 2015)}
    ev = buffett.firm_events(_facts(years, flows, insts))
    last = ev.iloc[-1]
    assert last["known"] == pd.Timestamp("2018-02-15")
    assert last["n_voll"] == 13 and last["p_voll"] == 13
    assert last["kern"] == 1.0
    first = ev.iloc[0]          # im ersten Jahr kein Vorjahr: Gewinn- und Rücklagen-Vergleich nicht messbar
    assert np.isnan(first["k_gewinn"]) and np.isnan(first["k_re"])


def test_schwache_firma_faellt_durch():
    years = [2015, 2016]
    flows = {"rev": lambda y: 1000, "gp": lambda y: 200, "ni": lambda y: 30 - 20 * (y - 2015),
             "sga": lambda y: 150, "dep": lambda y: 60, "interest": lambda y: 40, "opinc": lambda y: 50,
             "capex": lambda y: 80, "issue": lambda y: 50}
    insts = {"assets": lambda y: 2000, "liab": lambda y: 1500, "equity": lambda y: 500, "cash": lambda y: 50,
             "ltdebt": lambda y: 900, "retained": lambda y: 100 - 10 * (y - 2015), "pref": lambda y: 20}
    last = buffett.firm_events(_facts(years, flows, insts)).iloc[-1]
    assert last["p_voll"] <= 2
    assert last["kern"] == 0.0
    assert last["k_rnd"] == 1.0          # keine Forschungskosten gemeldet = 0
    assert last["k_pref"] == 0.0


def test_daily_laesst_banken_aus_und_wartet_auf_meldung():
    years = [2015, 2016]
    flows = {"rev": lambda y: 1000, "gp": lambda y: 600, "ni": lambda y: 250 + y - 2015, "capex": lambda y: 10}
    insts = {"cash": lambda y: 100}
    ev = {"AAA": buffett.firm_events(_facts(years, flows, insts, "AAA")),
          "BNK": buffett.firm_events(_facts(years, flows, insts, "BNK"))}
    idx = pd.bdate_range("2017-01-01", "2017-04-30")
    d = buffett.daily(ev, idx, ["AAA", "BNK"], {"AAA": "Technologie", "BNK": "Finanzen"},
                      fields=("kern", "n_kern"))
    assert d["kern"]["BNK"].isna().all()
    assert d["n_kern"]["AAA"].loc["2017-02-15"] == 4         # Meldung 2016 kommt am 15. 2., gilt ab dem Folgetag
    assert d["n_kern"]["AAA"].loc["2017-02-16"] == 5


def test_refresh_und_payload(tmp_path, monkeypatch):
    from find_stocks import db

    class Fest(date):      # Zahlen gelten 15 Monate: ohne festen Tag wäre der Test ab April 2027 rot
        @classmethod
        def today(cls):
            return cls(2026, 12, 1)

    monkeypatch.setattr(buffett, "date", Fest)
    conn = db.connect(tmp_path / "t.db")
    years = [2024, 2025]
    flows = {"rev": lambda y: 1000, "gp": lambda y: 600, "ni": lambda y: 250 + y - 2024, "sga": lambda y: 100,
             "dep": lambda y: 20, "opinc": lambda y: 400, "capex": lambda y: 30}
    insts = {"cash": lambda y: 100, "liab": lambda y: 300, "equity": lambda y: 900,
             "retained": lambda y: 500 + y}
    f = pd.concat([_facts(years, flows, insts, "AAA"), _facts(years, flows, insts, "BNK")])
    conn.executescript(buffett.edgar.SCHEMA)
    f.to_sql("sec_facts", conn, if_exists="append", index=False)
    conn.execute("INSERT INTO securities (ticker, name, market, sector) VALUES ('BNK','Bank','us','Financials')")
    conn.commit()
    assert buffett.refresh(conn, log=lambda *_: None) == 2
    p = buffett.payload(conn, "AAA")
    assert p["status"] == "ok" and p["messbar"] >= 9
    assert {z["key"] for z in p["zeilen"]} == set(buffett.KEYS)
    assert buffett.payload(conn, "BNK")["status"] == "nicht_geprueft"
    assert buffett.payload(conn, "XYZ")["status"] == "keine_daten"
    assert buffett.refresh(conn, log=lambda *_: None) == 0     # nichts Neues


def test_fmt():
    assert buffett.fmt("gm", 0.456) == "46 %"
    assert buffett.fmt("cash", -2.5e9) == "−2,5 Mrd. $ Kasse minus Schulden"
    assert buffett.fmt("pref", 0.0) == "keine"
