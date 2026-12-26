"""Zwischenspeicher bei vielen Profilen (23.12.2026: 16 Profile verdrängten sich gegenseitig, die App stand)."""
import threading
import time
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from find_stocks import db, factors, scanner
from find_stocks.web import server


@pytest.fixture(autouse=True)
def leer():
    server.memo_clear()
    scanner.invalidate_context()
    yield
    server.memo_clear()
    scanner.invalidate_context()


def test_memo_behaelt_alle_profile():
    keys = [(None, "/api/screener", (("profil", f"p{i}"),), None, 1) for i in range(16)]
    for k in keys:
        server._memo_store(k, b"x")
    assert all(server._memo_get(k) == b"x" for k in keys)


def test_memo_begrenzt_je_profil():
    keys = [(None, "/api/screener", (("profil", "p"),), None, stand) for stand in range(9)]
    for k in keys:
        server._memo_store(k, b"x")
    assert sum(server._memo_get(k) is not None for k in keys) == 4


def test_gleiche_ansicht_rechnet_nur_einmal_gleichzeitig(monkeypatch):
    calls = []

    def langsam(*_a):
        calls.append(1)
        time.sleep(0.2)
        return b"fertig"

    monkeypatch.setattr(server, "_route_get", langsam)
    monkeypatch.setattr(server, "_memo_key", lambda conn, path, q: (None, path, tuple(sorted(q.items())), None, 1))
    got = []
    ts = [threading.Thread(target=lambda: got.append(server._memo_body(None, "/api/screener", {"profil": "p"}, "p")))
          for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert got == [b"fertig"] * 6 and len(calls) == 1


def _kontexte(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "t.db")
    built = []
    monkeypatch.setattr(scanner.universe, "load", lambda c, markets=None, **k: [{"ticker": t} for t in markets])
    monkeypatch.setattr(scanner, "_build_context",
                        lambda c, markets, secs, stamp: built.append(tuple(markets)) or SimpleNamespace(m=markets))
    return conn, built


def test_kontext_je_profil_verdraengt_den_vollen_nicht(monkeypatch, tmp_path):
    conn, built = _kontexte(monkeypatch, tmp_path)
    for _ in range(2):
        scanner.build_context(conn, ["voll"])
        for i in range(16):
            scanner.build_context(conn, [f"profil{i}"])
    assert len(built) == 17
    conn.close()


def test_verdraengt_wird_was_am_laengsten_ungenutzt_ist(monkeypatch, tmp_path):
    conn, built = _kontexte(monkeypatch, tmp_path)
    monkeypatch.setattr(scanner, "_CTX_MAX", 2)
    for m in ("voll", "a", "voll", "b", "voll"):
        scanner.build_context(conn, [m])
        time.sleep(0.01)
    assert built == [("voll",), ("a",), ("b",)]
    conn.close()


def test_abgelaufener_kontext_antwortet_sofort_und_erneuert_sich(monkeypatch, tmp_path):
    conn, built = _kontexte(monkeypatch, tmp_path)
    alt = scanner.build_context(conn, ["us"])
    monkeypatch.setattr(scanner, "_CTX_TTL", 0)
    assert scanner.build_context(conn, ["us"]) is alt
    for _ in range(100):
        if len(built) == 2 and not scanner._CTX_BUILDING:
            break
        time.sleep(0.02)
    assert len(built) == 2 and not scanner._CTX_BUILDING
    conn.close()


def test_residual_momentum_aus_dem_speicher_ist_gleich():
    rng = np.random.default_rng(1)
    idx = pd.date_range("2022-01-31", periods=48, freq="ME")
    y = pd.Series(rng.normal(size=48), index=idx)
    X = pd.DataFrame({"mkt": rng.normal(size=48), "sec": rng.normal(size=48)}, index=idx)
    factors._RESID_CACHE.clear()
    a = factors.residual_momentum(y, X)
    b = factors.residual_momentum(y, X)
    assert a.notna().sum() == 25
    pd.testing.assert_series_equal(a, b)
    y2 = y.copy()
    y2.iloc[-2] += 1
    assert factors.residual_momentum(y2, X).iloc[-1] != a.iloc[-1]


def test_kontexte_bleiben_unter_der_speichergrenze(monkeypatch):
    """Viele Profile mit eigenen Extra-Werten: Die Ranglisten zusammen bleiben unter _CTX_BYTES. Der Kontext ohne
    Extra-Werte (Scan, Risiko) und der gerade gebaute bleiben erhalten."""
    from types import SimpleNamespace
    df = pd.DataFrame(np.zeros((100, 10)))                 # 8.000 Bytes
    ctx = SimpleNamespace(panel=SimpleNamespace(comp_rank=df, z={"a": df}, sector_of={}, comp_rank_band=None))
    cache = {k: (0.0, ctx) for k in ("basis", "p1", "p2", "p3", "neu")}
    monkeypatch.setattr(scanner, "_CTX_CACHE", cache)
    monkeypatch.setattr(scanner, "_CTX_USED", {"basis": 1, "p1": 2, "p2": 3, "p3": 4, "neu": 0})
    monkeypatch.setattr(scanner, "_CTX_BASIS", {"basis"})
    monkeypatch.setattr(scanner, "_CTX_BYTES", 50_000)     # Platz für drei zu je 16.000 Bytes
    scanner._verdraengen("neu")
    assert set(cache) == {"basis", "p3", "neu"}
    monkeypatch.setattr(scanner, "_CTX_BYTES", 1)          # auch bei zu kleiner Grenze bleibt der neue
    scanner._verdraengen("neu")
    assert set(cache) == {"neu"}
