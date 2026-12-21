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


def test_zwischenlauf_sofort_nach_boersenschluss_und_pause_vor_tageslauf(home):
    """Europa-Schlusskurse ab 17:50 Uhr gleich laden, nicht erst beim nächsten Stundentakt; ab 22:00 kein
    Zwischenlauf mehr, damit der Tageslauf um 22:20 pünktlich startet."""
    from datetime import datetime
    from find_stocks import db
    db.connect().close()
    runs = []

    def fake():
        runs.append(fake.now)
        conn = server._conn()
        server._kv_set(conn, "last_early", fake.now.isoformat(timespec="seconds"))
        conn.close()
        server.STATE.set_job(running=False)

    try:
        for hh, mm in ((17, 30), (17, 45), (17, 52), (18, 10)):
            fake.now = datetime(2026, 12, 21, hh, mm)
            server._early_tick(fake.now, fake)
        assert [(t.hour, t.minute) for t in runs] == [(17, 30), (17, 52)]   # 17:50 Xetra/London
        runs.clear()
        for hh, mm in ((21, 30), (22, 5), (22, 59)):
            fake.now = datetime(2026, 12, 21, hh, mm)
            server._early_tick(fake.now, fake)
        assert [(t.hour, t.minute) for t in runs] == [(21, 30)]
    finally:
        server.STATE.set_job(error=None, running=False)


def test_schlusszeiten_beruecksichtigen_zeitzone_und_wochenende():
    from datetime import datetime
    assert server.close_due_between(datetime(2026, 12, 21, 22, 0), datetime(2026, 12, 21, 22, 21))   # New York
    assert not server.close_due_between(datetime(2026, 12, 19, 10, 0), datetime(2026, 12, 19, 23, 0))   # Samstag
