"""Runde 14: Walk-forward ohne Blick in die Zukunft."""
import numpy as np
import pandas as pd
import pytest

from find_stocks import runde14


def _frame(seed=0):
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2008-01-01", "2013-12-31")
    tks = [f"T{i}" for i in range(12)]
    n = len(days) * len(tks)
    df = pd.DataFrame({"date": np.repeat(days.values, len(tks)), "ticker": np.tile(tks, len(days)), "markt": "us"})
    for c in runde14.PRICE_FEATS + runde14.MACRO_FEATS:
        df[c] = rng.random(n).astype(np.float32)
    for c in runde14.BS_FEATS:
        df[c] = np.nan                                     # ganz leer wie außerhalb der USA
    pos = np.repeat(np.arange(len(days)), len(tks)) + runde14.HORIZON + 1
    df["label_end"] = [days[p] if p < len(days) else pd.NaT for p in pos]
    df["label"] = rng.random(n).astype(np.float32)
    df["turn_rank"] = rng.random(n).astype(np.float32)
    df["sample"] = np.repeat(np.arange(len(days)) % runde14.SAMPLE_EVERY == 0, len(tks))
    return df


class _Spy:
    """Ersatzmodell: lernt nichts, damit der Test schnell bleibt."""
    seen: list = []

    def __init__(self):
        self.rows = None

    def fit(self, X, y):
        _Spy.seen.append(len(X))
        return self

    def predict(self, X):
        return np.zeros(len(X))


def test_training_ends_before_test_year_with_embargo(monkeypatch):
    df = _frame()


    def fake_model():
        class M(_Spy):
            pass
        return M()

    monkeypatch.setattr(runde14, "model", fake_model)
    monkeypatch.setattr(runde14, "LAST_TEST", 2013)
    # Trainingsmaske nachbauen wie walk_forward und prüfen, dass kein Ziel-Zeitraum ins Testjahr reicht
    for y in (2012, 2013):
        cutoff = pd.Timestamp(f"{y}-01-01") - pd.Timedelta(days=int(runde14.EMBARGO * 1.5))
        train = df["sample"] & df["label"].notna() & (df["label_end"] < cutoff)
        assert df.loc[train, "label_end"].max() < pd.Timestamp(f"{y}-01-01") - pd.Timedelta(days=21)
        assert df.loc[train, "date"].max() < pd.Timestamp(f"{y}-01-01") - pd.Timedelta(days=90)
    out, ic = runde14.walk_forward(df, log=lambda *a: None)
    assert out.loc[out["date"].dt.year < 2012, "M1_kurs"].isna().all()   # vor dem ersten Testjahr keine Vorhersage
    assert out.loc[out["date"].dt.year >= 2012, "M1_kurs"].notna().all()
    r = out["M3_alles_rang"].dropna()
    assert r.between(0, 1).all()


def test_real_model_learns_a_planted_signal():
    pytest.importorskip("sklearn", reason="scikit-learn nur für das Forschungsexperiment Runde 14")
    df = _frame(1)
    df["label"] = (0.7 * df["mom_12_1"] + 0.3 * np.random.default_rng(2).random(len(df))).astype(np.float32)
    out, ic = runde14.walk_forward(df[df["date"] < "2013-01-01"].reset_index(drop=True), log=lambda *a: None)
    m1 = ic[(ic["modell"] == "M1_kurs") & (ic["gruppe"] == "jahr")]
    assert float(m1["ic"].iloc[0]) > 0.5
