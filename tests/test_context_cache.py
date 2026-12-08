"""Kontext-Cache: neue Kurse einer Aktie rechnen nur diese Aktie neu, nicht das ganze Universum."""
from find_stocks import data, scanner
from tests.conftest import make_prices
from tests.test_integration import seed_universe


def test_new_prices_reload_only_changed_tickers(conn, monkeypatch):
    seed_universe(conn, n=12)
    scanner.invalidate_context()
    calls = []
    real = scanner._load
    monkeypatch.setattr(scanner, "_load", lambda c, t: calls.append(t) or real(c, t))
    scanner.build_context(conn, ["de"])
    first = len(calls)
    assert first >= 12
    calls.clear()
    scanner.build_context(conn, ["de"])          # nichts geändert: Kontext aus dem Cache
    assert calls == []
    df = make_prices(700, drift=0.002, vol=0.012, seed=123)
    data.store_prices(conn, "T03.DE", df.tail(3))   # drei korrigierte Kurse für eine Aktie
    conn.commit()
    scanner.build_context(conn, ["de"])
    assert calls == ["T03.DE"]
    scanner.invalidate_context()
    calls.clear()
    scanner.build_context(conn, ["de"])
    assert len(calls) == first
