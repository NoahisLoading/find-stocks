"""Vertrag der Web-API: jeder GET-Endpunkt antwortet mit JSON, ohne Netz.

Grundlage für den Mehrbenutzer-Umbau (docs/mehrbenutzer-umbau.md, Phase A2):
- GET_CASES listet jeden Endpunkt mit Beispiel-Parametern. Ein neuer Endpunkt in server.py, der hier fehlt,
  lässt test_every_get_endpoint_is_listed scheitern. Später prüft der Trennungs-Test „Kunde A sieht nie B“
  dieselbe Liste, und der Umstieg auf FastAPI vergleicht beide Server Antwort für Antwort.
- Alle Verbindungen außer zu 127.0.0.1 werden gesperrt, damit kein Test von Yahoo, SEC oder RSS abhängt.
"""
from __future__ import annotations

import http.client
import json
import re
import socket
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from find_stocks import db, portfolio
from find_stocks.web import server
from tests.test_integration import seed_universe

PROFILE = "P"
TICKER = "T25.DE"   # starke Aktie aus seed_universe, wird im Fixture gekauft

# (Pfad, Query) je GET-Endpunkt. {t} = TICKER, {p} = PROFILE.
GET_CASES: list[tuple[str, str]] = [
    ("/api/overview", "profil={p}"),
    ("/api/scan", "profil={p}"),
    ("/api/positions", "profil={p}"),
    ("/api/regeln", "profil={p}"),
    ("/api/autopilot", "profil={p}"),
    ("/api/chart", "ticker={t}"),
    ("/api/szenario", "profil={p}&ticker={t}&monate=3&betrag=1000&stop=8"),
    ("/api/backtest", "profil={p}"),
    ("/api/risk", "profil={p}"),
    ("/api/watchlist", "profil={p}"),
    ("/api/calendar", "profil={p}"),
    ("/api/ki/status", ""),
    ("/api/buffett", "ticker={t}"),
    ("/api/einordnung", "ticker={t}"),
    ("/api/einstieg", "profil={p}&ticker={t}"),
    ("/api/kurz-vor-signal", "profil={p}"),
    ("/api/kandidaten-pruefung", "profil={p}"),
    ("/api/kandidaten-pruefung/protokoll", ""),
    ("/api/ampel", "ticker={t}"),
    ("/api/stock", "ticker={t}"),
    ("/api/financials", "ticker={t}"),
    ("/api/news", "profil={p}&refresh=0"),
    ("/api/version", "profil={p}"),
    ("/api/plans", "profil={p}"),
    ("/api/kernplan", "profil={p}"),
    ("/api/etfs", ""),
    ("/api/compare", "ticker={t}"),
    ("/api/dividends", "profil={p}"),
    ("/api/rendite", "profil={p}"),
    ("/api/vermoegen", "profil={p}"),
    ("/api/depot-tag", "profil={p}"),
    ("/api/tax", "profil={p}"),
    ("/api/sellpreview", "profil={p}&ticker={t}&price=100"),
    ("/api/tradejournal", "profil={p}"),
    ("/api/trimport", "profil={p}"),
    ("/api/trades", "profil={p}"),
    ("/api/vergleich", "profil={p}"),
    ("/api/job", ""),
    ("/api/push", ""),
    ("/api/profile/usage", "profil={p}"),
    ("/api/tariffs", ""),
    ("/api/billing/angebot", "intervall=monat"),
    ("/api/gewinnwachstum", ""),
    ("/api/faktorrotation", ""),
    ("/api/hebeltrend", ""),
    ("/api/trendfolge", ""),
    ("/api/analystendepot", ""),
    ("/api/rechner/kaufen-mieten", "kaufpreis=400000&eigenkapital=100000&zins=3.6&tilgung=2&miete=1300&bindung_jahre=10"),
    ("/api/rechner/vermietung", "kaufpreis=300000&eigenkapital=80000&zins=3.6&tilgung=2&kaltmiete=1100"),
    ("/api/rechner/kredit", "modus=sondertilgung&darlehen=300000&zins=3.6&tilgung=2&sonder_pa=5000"),
    ("/api/rechner/ziel", "modus=rate&ziel=100000&jahre=15"),
    ("/api/rechner/budget", "netto=2800&wohnen=900&lebensmittel=350&sparrate=300&darlehen=100000&zins=4"),
    ("/api/rechner/vorsorge", "modus=luecke&alter=30&wunsch_netto=2500&gesetzliche_rente=1500"),
    ("/api/rechner/vorsorge", "modus=vergleich&aufwand=300&jahre=30"),
    ("/api/rechner/absicherung", "modus=notgroschen&fixkosten=1800"),
    ("/api/rechner/absicherung", "modus=ausfall&netto=2800&fixkosten=1800&leistung=900"),
    ("/api/rechner/absicherung", "modus=todesfall&bedarf=2500&jahre=10"),
    # zwischengespeicherte Ansichten (_route_get)
    ("/api/journal", "profil={p}"),
    ("/api/heatmap", "profil={p}"),
    ("/api/screener", "profil={p}"),
    ("/api/search", "profil={p}"),
    ("/api/etfrotation", ""),
    ("/api/peers", "ticker={t}"),
]

SERVER_PY = Path(server.__file__)


def _get_paths_in_server() -> set[str]:
    """Alle Pfade, die do_GET und _route_get beantworten (aus dem Quelltext gelesen)."""
    src = SERVER_PY.read_text(encoding="utf-8")
    get_part = src[src.index("def _route_get"):src.index("def _memo_store")] + \
        src[src.index("    def do_GET"):src.index("    def do_POST")]
    paths = set(re.findall(r'"(/api/[a-z0-9/_-]+)"', get_part))
    memo = re.search(r"_MEMO_PATHS\s*=\s*(.+)", src)
    if memo:
        paths |= set(re.findall(r'"(/api/[a-z0-9/_-]+)"', memo.group(1)))
    return paths


def test_every_get_endpoint_is_listed():
    listed = {p for p, _ in GET_CASES}
    missing = _get_paths_in_server() - listed
    assert not missing, f"In GET_CASES nachtragen: {sorted(missing)}"


@pytest.fixture
def offline(monkeypatch):
    """Nur Verbindungen zu 127.0.0.1 erlauben; alles andere schlägt sofort fehl wie ohne Netz."""
    real_connect = socket.socket.connect

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise OSError(f"Test ohne Netz: Verbindung zu {host} gesperrt")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)
    monkeypatch.setattr(socket, "getaddrinfo", _local_getaddrinfo(socket.getaddrinfo))
    for var in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
        monkeypatch.delenv(var, raising=False)   # sonst ginge der Abruf über einen lokalen Proxy hinaus
    # yfinance lädt über curl_cffi (C-Bibliothek) an Pythons socket vorbei, daher direkt sperren.
    import yfinance as yf

    def no_net(*_a, **_k):
        raise OSError("Test ohne Netz: yfinance gesperrt")

    for name in ("download", "Ticker", "Search"):
        monkeypatch.setattr(yf, name, no_net)


def _local_getaddrinfo(real):
    def fake(host, *args, **kwargs):
        if host in ("127.0.0.1", "localhost", "::1", None):
            return real(host, *args, **kwargs)
        raise socket.gaierror(f"Test ohne Netz: {host}")
    return fake


@pytest.fixture
def api(home, offline, monkeypatch):
    """Server auf freiem Port mit synthetischem Markt, einem Profil und einer offenen Position."""
    monkeypatch.setattr(server, "STATE", server.State())
    server.memo_clear()
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, PROFILE, 10_000, "tr", "bestpreis")
    portfolio.buy(conn, PROFILE, TICKER, 3, 100.0, stop=90.0)
    conn.commit()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield httpd.server_address[1]
    finally:
        httpd.shutdown()
        httpd.server_close()
        conn.close()


def request(port: int, method: str, path: str, body: dict | None = None) -> tuple[int, object]:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    headers = {"Host": f"127.0.0.1:{port}"}
    payload = None
    if body is not None:
        payload = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    c.request(method, path, body=payload, headers=headers)
    r = c.getresponse()
    raw = r.read()
    c.close()
    return r.status, json.loads(raw) if raw else None


def case_url(path: str, query: str) -> str:
    q = query.format(t=TICKER, p=PROFILE)
    return f"{path}?{q}" if q else path


def test_every_get_endpoint_answers_json_offline(api):
    failed = {}
    for path, query in GET_CASES:
        status, body = request(api, "GET", case_url(path, query))
        if status != 200:
            failed[path] = (status, body)
    assert not failed, json.dumps(failed, ensure_ascii=False, indent=1, default=str)[:4000]


def test_unknown_endpoint_is_404(api):
    status, body = request(api, "GET", "/api/gibt-es-nicht")
    assert status == 404 and body["error"]


def test_financials_without_source_says_so(api):
    status, body = request(api, "GET", case_url("/api/financials", "ticker={t}"))
    assert status == 200 and body["dates"] == [] and "nicht erreichbar" in body["unavailable"]
