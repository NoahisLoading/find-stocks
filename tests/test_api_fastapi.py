"""FastAPI-Brücke (Mehrbenutzer-Umbau, Phase C): liefert für jeden Endpunkt dasselbe wie der alte Server."""
import json

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from find_stocks.api import app as api_app  # noqa: E402
from tests.test_api_contract import GET_CASES, api, case_url, offline, request  # noqa: E402,F401

VOLATILE = {"time", "generated", "stand", "now", "build", "fetched", "started", "finished"}


def _norm(obj):
    if isinstance(obj, dict):
        return {k: _norm(v) for k, v in obj.items() if k not in VOLATILE}
    if isinstance(obj, list):
        return [_norm(v) for v in obj]
    return obj


@pytest.fixture
def client(api):  # noqa: F811  api: alter Server mit Markt, Profil und Position (test_api_contract)
    return api, TestClient(api_app.create_app(), base_url="http://127.0.0.1")


def test_bridge_answers_like_the_old_server(client):
    port, c = client
    diffs = {}
    for path, query in GET_CASES:
        url = case_url(path, query)
        old_status, old = request(port, "GET", url)
        r = c.get(url)
        new = r.json() if r.content else None
        if r.status_code != old_status or _norm(new) != _norm(old):
            diffs[path] = (old_status, r.status_code)
    assert not diffs, diffs


def test_post_and_static_files_pass_through(client):
    _port, c = client
    r = c.post("/api/watch/add", json={"profil": "P", "ticker": "T25.DE"})
    assert r.status_code == 200 and r.json()["ok"]
    assert "T25.DE" in json.dumps(c.get("/api/watchlist?profil=P").json())
    page = c.get("/")
    assert page.status_code == 200 and b"find-stocks" in page.content
    assert page.headers["content-type"].startswith("text/html")
    assert c.post("/api/watch/add", content=b"x", headers={"Content-Type": "text/plain"}).status_code == 403


def test_without_login_api_is_closed_in_multi_user_mode(client, monkeypatch):
    _port, c = client
    monkeypatch.setenv("FIND_STOCKS_MODE", "multi")
    assert c.get("/api/positions?profil=P").status_code == 401
