"""Gleichzeitige Anfragen bauen den Scan-Kontext nur einmal (Lasttest Phase I)."""
import threading
import time

from find_stocks import db, scanner


def test_parallel_requests_build_context_once(home, monkeypatch):
    db.connect(home / "test.db").close()
    scanner.invalidate_context()
    built = []

    def slow_build(conn, markets, secs, stamp):
        built.append(1)
        time.sleep(0.3)
        return object()

    monkeypatch.setattr(scanner, "_build_context", slow_build)
    got = []

    def request():
        c = db.connect(home / "test.db")
        got.append(scanner.build_context(c, ["de"]))
        c.close()

    threads = [threading.Thread(target=request) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(built) == 1
    assert len(got) == 6 and len({id(x) for x in got}) == 1
    assert not scanner._CTX_BUILDING
    scanner.invalidate_context()
