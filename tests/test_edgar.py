import numpy as np
import pandas as pd

from find_stocks import edgar


def _f(item, start, end, val, filed, concept=None):
    return {"ticker": "AAA", "item": item, "concept": concept or edgar.CONCEPTS[item][0], "start": start, "end": end,
            "val": val, "filed": filed}


def _facts():
    rows = [
        # Geschäftsjahr 2019 (Kalenderjahr), Gewinn 100, Umsatz 1000
        _f("ni", "2019-01-01", "2019-12-31", 100, "2020-02-20"),
        _f("rev", "2019-01-01", "2019-12-31", 1000, "2020-02-20"),
        _f("assets", None, "2019-12-31", 2000, "2020-02-20"),
        # Q1 2020 mit Vorjahresquartal
        _f("ni", "2020-01-01", "2020-03-31", 40, "2020-05-01"),
        _f("ni", "2019-01-01", "2019-03-31", 20, "2020-05-01"),
        _f("rev", "2020-01-01", "2020-03-31", 300, "2020-05-01"),
        _f("rev", "2019-01-01", "2019-03-31", 250, "2020-05-01"),
        _f("assets", None, "2020-03-31", 2100, "2020-05-01"),
        # H1 2020 (YTD 6 Monate) mit Vorjahr
        _f("ni", "2020-01-01", "2020-06-30", 90, "2020-08-01"),
        _f("ni", "2019-01-01", "2019-06-30", 50, "2020-08-01"),
        _f("assets", None, "2020-06-30", 2200, "2020-08-01"),
        # Geschäftsjahr 2018 für Wachstum, aber erst spät gemeldet -> darf vorher nicht zählen
        _f("ni", "2018-01-01", "2018-12-31", 80, "2020-02-20"),
    ]
    return pd.DataFrame(rows)


def test_ttm_from_ytd():
    t = edgar.ttm_series(edgar._pool(_facts(), "ni")).set_index("end")
    assert t.loc[pd.Timestamp("2018-12-31"), "ttm"] == 80     # Vorjahr aus derselben Meldung
    assert t.loc[pd.Timestamp("2019-12-31"), "ttm"] == 100
    assert t.loc[pd.Timestamp("2020-03-31"), "ttm"] == 100 + 40 - 20
    assert t.loc[pd.Timestamp("2020-06-30"), "ttm"] == 100 + 90 - 50
    assert t.loc[pd.Timestamp("2020-06-30"), "filed"] == pd.Timestamp("2020-08-01")


def test_first_publication_wins_over_restatement():
    df = _facts()
    df = pd.concat([df, pd.DataFrame([_f("ni", "2019-01-01", "2019-12-31", 70, "2021-02-20")])])
    p = edgar._pool(df, "ni")
    fy = p[(p["start"] == "2019-01-01") & (p["end"] == "2019-12-31")]
    assert len(fy) == 1 and fy["val"].iloc[0] == 100


def test_metrics_point_in_time_and_growth():
    m = edgar.pit_metrics(_facts()).set_index("known")
    assert np.isclose(m.loc[pd.Timestamp("2020-02-20"), "roa"], 100 / 2000)
    assert np.isclose(m.loc[pd.Timestamp("2020-02-20"), "ni_growth"], (100 - 80) / 2000)
    assert np.isclose(m.loc[pd.Timestamp("2020-08-01"), "roa"], 140 / 2200)
    idx = pd.bdate_range("2020-01-01", "2021-12-31")
    fr = edgar.daily_frames(m.reset_index(), idx, ["AAA", "BBB"])
    roa = fr["roa"]["AAA"]
    assert roa[:"2020-02-20"].isna().all()                       # erst am Tag nach der Meldung gültig
    assert np.isclose(roa[pd.Timestamp("2020-02-21")], 0.05)
    assert roa[pd.Timestamp("2021-12-31")] != roa[pd.Timestamp("2021-12-31")]   # nach 15 Monaten veraltet
    assert fr["roa"]["BBB"].isna().all()


def test_extract_keeps_only_needed_usd_items():
    facts = {"facts": {"us-gaap": {
        "NetIncomeLoss": {"units": {"USD": [{"start": "2019-01-01", "end": "2019-12-31", "val": 5, "form": "10-K",
                                             "filed": "2020-02-01"},
                                            {"start": "2019-01-01", "end": "2019-12-31", "val": 5, "form": "8-K",
                                             "filed": "2020-01-15"}]}},
        "Goodwill": {"units": {"USD": [{"end": "2019-12-31", "val": 1, "form": "10-K", "filed": "2020-02-01"}]}}}}}
    rows = edgar.extract(facts)
    assert len(rows) == 1 and rows[0]["item"] == "ni"


def test_norm_name_matches_variants():
    assert edgar.norm_name("Kraft Heinz Co") == edgar.norm_name("The Kraft Heinz Company")


def test_quality_z_needs_three_parts():
    from find_stocks import runde6
    idx = pd.bdate_range("2020-01-01", periods=3)
    cols = [f"S{i}" for i in range(8)]
    rng = np.random.default_rng(0)
    fr = {c: pd.DataFrame(rng.normal(size=(3, 8)), index=idx, columns=cols) for c in edgar.METRICS}
    for c in ("gpa", "ni_growth", "leverage"):
        fr[c]["S0"] = np.nan                                     # nur ROA und Cashflow-Qualität -> kein Wert
    z = runde6.quality_z(fr, {c: "IT" for c in cols}, {c: "us" for c in cols}, idx, cols)
    assert z["q_breit"]["S0"].isna().all() and z["q_breit"]["S1"].notna().all()
    assert set(z) == {"q_live", "gpa", "growth", "q_breit"}


def test_load_facts_filter_haelt_zeilen_und_reihenfolge(tmp_path):
    """Der Filter nach Aktien liefert genau die Zeilen des vollen Abrufs, in derselben Reihenfolge und mit gleichen
    Typen. Die Kennzahlen hängen bei gleichem Meldetag an der Reihenfolge."""
    import sqlite3
    conn = sqlite3.connect(tmp_path / "f.db")
    assert edgar.load_facts(conn).empty                      # Tabelle fehlt
    conn.executescript(edgar.SCHEMA)
    rows = [(tk, 1, it, "Assets", start, end, float(i), "10-K", "2024-02-01")
            for i, (tk, it, start, end) in enumerate(
                [("ZZZ", "assets", None, "2023-12-31"), ("AAA", "ni", "2023-01-01", "2023-12-31"),
                 ("BBB", "ni", "2023-01-01", "2023-12-31"), ("AAA", "assets", None, "2022-12-31"),
                 ("ZZZ", "assets", None, "2022-12-31")])]
    conn.executemany("INSERT INTO sec_facts VALUES (?,?,?,?,?,?,?,?,?)", rows)
    voll = pd.read_sql('SELECT ticker, item, concept, start, "end", val, filed FROM sec_facts', conn)
    pd.testing.assert_frame_equal(edgar.load_facts(conn), voll)
    teil = edgar.load_facts(conn, ["AAA", "ZZZ"])
    pd.testing.assert_frame_equal(teil, voll[voll["ticker"] != "BBB"].reset_index(drop=True))
    assert edgar.load_facts(conn, ["XXX"]).empty
