"""Aktualisierungs-Anzeige oben in der Leiste: läuft / abgeschlossen / fehlgeschlagen."""
from pathlib import Path

from find_stocks.web import server

STATIC = Path(server.__file__).parent / "static"


def test_anzeige_im_kopf_und_abfrage_beim_start():
    html, js = (STATIC / "index.html").read_text(), (STATIC / "app.js").read_text()
    assert 'id="sync"' in html and 'aria-live="polite"' in html
    assert "async function syncCheck()" in js
    assert 'api("/api/job")' in js.split("async function syncCheck()")[1].split("\n}\n")[0]
    assert "syncCheck();\n})();" in js   # startet mit der App
    for text in ("läuft", "abgeschlossen", "fehlgeschlagen"):
        assert text in js.split("function syncDraw(j)")[1].split("\n}\n")[0]


def test_job_view_liefert_was_die_anzeige_braucht():
    with server.STATE.lock:
        saved = dict(server.STATE.job)
    try:
        server.STATE.set_job(running=False, mode="daily", step="fertig", started="2026-12-21T15:40:00",
                             finished="2026-12-21T15:52:10", error=None, warning=None, owner=None)
        j = server.job_view()
        assert {"running", "mode", "step", "started", "finished", "error"} <= set(j)
    finally:
        with server.STATE.lock:
            server.STATE.job.clear()
            server.STATE.job.update(saved)
