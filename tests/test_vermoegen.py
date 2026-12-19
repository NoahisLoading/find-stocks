from datetime import date

import pandas as pd
import pytest

from find_stocks import db, portfolio, vermoegen as v


def test_berechne_net_worth_and_monthly_history():
    depot = pd.Series([1000, 1100, 1300], index=pd.to_datetime(["2026-10-15", "2026-11-20", "2026-12-10"]))
    posten = [{"id": 1, "name": "Tagesgeld", "art": "cash"}, {"id": 2, "name": "Kredit", "art": "schuld"}]
    staende = {1: [("2026-10-01", 500.0), ("2026-12-01", 800.0)], 2: [("2026-10-01", 2000.0)]}
    r = v.berechne(posten, staende, depot, date(2026, 12, 19))
    assert r["vermoegen"] == 2100 and r["schulden"] == 2000 and r["netto"] == 100
    assert [p["netto"] for p in r["verlauf"]] == [-500, -400, 100]
    assert {a["name"] for a in r["anteile"]} == {"Depot", "Cash und Tagesgeld"}
    assert sum(a["anteil_pct"] for a in r["anteile"]) == pytest.approx(100, abs=0.2)


def test_berechne_empty():
    r = v.berechne([], {}, pd.Series(dtype=float), date(2026, 12, 19))
    assert r["netto"] == 0 and r["verlauf"] == [] and r["anteile"] == []


def test_crud_and_profile_isolation(home):
    conn = db.connect()
    portfolio.create_profile(conn, "A", 1000, "tr", "bestpreis")
    portfolio.create_profile(conn, "B", 1000, "tr", "bestpreis")
    p = v.add_posten(conn, "A", "Wohnung", "immobilie", 300000, "2026-01-01")
    v.set_stand(conn, "A", p["id"], 310000, "2026-06-01")
    v.add_posten(conn, "A", "Darlehen", "schuld", 200000, "2026-01-01")
    out = v.payload(conn, "A", date(2026, 12, 19))
    assert out["arten"]["immobilie"] == 310000 and out["netto"] == 110000 + out["depot"]
    assert [x["name"] for x in out["posten"]] == ["Wohnung", "Darlehen"] or len(out["posten"]) == 2
    assert v.payload(conn, "B", date(2026, 12, 19))["posten"] == []
    with pytest.raises(portfolio.ProfileError):
        v.set_stand(conn, "B", p["id"], 1, None)          # fremder Posten
    v.remove_posten(conn, "A", p["id"])
    assert len(v.payload(conn, "A", date(2026, 12, 19))["posten"]) == 1


@pytest.mark.parametrize("name,art,betrag,datum", [("", "cash", 1, None), ("x", "gold", 1, None),
                                                   ("x", "cash", -5, None), ("x", "cash", "abc", None),
                                                   ("x", "cash", 1, "2999-01-01"), ("x", "cash", 1, "kein Datum")])
def test_validation(home, name, art, betrag, datum):
    conn = db.connect()
    portfolio.create_profile(conn, "A", 1000, "tr", "bestpreis")
    with pytest.raises(portfolio.ProfileError):
        v.add_posten(conn, "A", name, art, betrag, datum)
