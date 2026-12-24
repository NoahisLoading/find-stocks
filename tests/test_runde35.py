import numpy as np
import pandas as pd

from find_stocks import depotsim, fees, runde35
from find_stocks.backtest import TradeResult

IDX = pd.bdate_range("2020-01-01", periods=60)


def _trade(tk, i, j, gross=5.0):
    return TradeResult(tk, "momentum_trend", "long", "mittel", IDX[i - 1], j - i, gross, gross, "halteband", 0.0, 0.0,
                       90.0, "de", 0.1, IDX[i], IDX[j], 10.0, "mittel")


def _lage(stark=(), schwach=(), nervoes=False, baer=False):
    n = len(IDX)
    voll = lambda w: np.full(n, w)  # noqa: E731
    secs = ("Industrie", "Technik")
    return runde35.Lage(IDX, voll(nervoes), voll(baer), {s: voll(s in stark) for s in secs},
                        {s: voll(s in schwach) for s in secs})


def test_app_grenze_folgt_limits_context():
    d = IDX[30]
    assert runde35.app_grenze(_lage(), "Industrie", d, 3) == 1
    assert runde35.app_grenze(_lage(stark=["Industrie"]), "Industrie", d, 3) == 2      # Zuschlag: 2 von 3 Plätzen
    assert runde35.app_grenze(_lage(stark=["Industrie"], nervoes=True), "Industrie", d, 3) == 1
    assert runde35.app_grenze(_lage(stark=["Industrie"]), "Industrie", d, 5) == 3
    assert runde35.app_grenze(_lage(), "Industrie", d, 10) == 2
    assert runde35.app_grenze(_lage(schwach=["Industrie"]), "Industrie", d, 10) == 1
    assert runde35.app_grenze(_lage(baer=True), "Industrie", d, 10) == 1


def test_sektor_regel_max1():
    sc = {"A": "Industrie", "B": "Industrie", "C": "Technik", "D": ""}
    ok = runde35.sektor_regel("max1", 3, sc)
    assert not ok(_trade("B", 1, 5), ["A"], IDX[1])
    assert ok(_trade("C", 1, 5), ["A"], IDX[1])
    assert ok(_trade("D", 1, 5), ["A", "D"], IDX[1])    # ohne Sektor-Angabe keine Sperre
    assert runde35.sektor_regel("frei", 3, sc) is None


def test_staffel_kauft_hoechstens_einmal_je_woche():
    trades = [_trade(tk, i, 50) for i, tk in ((1, "A"), (1, "B"), (3, "C"), (6, "D"), (7, "E"), (11, "F"))]
    closes = {t.ticker: pd.Series(10.0, index=IDX) for t in trades}
    gekauft = []

    def merken(r, held, d):
        gekauft.append((r.ticker, IDX.get_loc(d)))
        return True
    cfg = depotsim.DepotConfig(capital=10_000, slots=5, allow_fn=runde35.Staffel(merken))
    out = depotsim.simulate(trades, closes, pd.Series(dtype=float), fees.model("tr", "bestpreis"), cfg, None)
    tage = [i for _, i in gekauft]
    assert out["trades"] == 3 and tage == [1, 6, 11]


def test_urteil_a_kriterium():
    def z(v, zeit, m, r):
        return {"variante": v, "zeitraum": zeit, "median": m, "rueckgang": r, "p10": m - 3}
    dep = pd.DataFrame([z("P3_frei", "g", 10, -40), z("P3_frei", "h1", 10, -20), z("P3_frei", "h2", 10, -30),
                        z("P5_max1", "g", 9.8, -33), z("P5_max1", "h1", 9, -19), z("P5_max1", "h2", 9, -28),
                        z("P10_max1", "g", 9.0, -30), z("P10_max1", "h1", 9, -19), z("P10_max1", "h2", 9, -28)])
    u = runde35.urteil_a(dep, "g", ["h1", "h2"]).set_index("variante")
    assert u.loc["P5_max1", "bestanden"] and not u.loc["P10_max1", "bestanden"]
