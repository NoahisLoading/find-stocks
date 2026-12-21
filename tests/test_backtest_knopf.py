"""Backtest per Knopf: eigener Prozess, Fortschritt im Jobstatus, Endpunkt /api/run/backtest."""
import json
import sys
import threading

import pytest

from find_stocks import backtest, backtest_lauf, db, portfolio
from find_stocks.web import server
from tests.test_integration import seed_universe
from tests.test_web import _get, _post_raw


@pytest.fixture
def fresh_state(monkeypatch):
    st = server.State()
    monkeypatch.setattr(server, "STATE", st)
    return st


def _fake(lines: list[dict], tail: str = "") -> list[str]:
    """Kommando, das statt des echten Backtests feste JSON-Zeilen ausgibt (danach ggf. tail als Python)."""
    out = "".join(f"print({json.dumps(json.dumps(x, ensure_ascii=False))}, flush=True)\n" for x in lines)
    return [sys.executable, "-c", out + tail]


def _run(st, cmd) -> dict:
    assert st.start_job("backtest", "Backtest vorbereiten")
    steps = []
    orig = st.set_job
    st.set_job = lambda **kw: (steps.append(dict(kw)), orig(**kw))
    server.backtest_job("P", cmd)
    return {"job": dict(st.job), "steps": steps}


def test_job_reports_progress_and_result(fresh_state):
    st = fresh_state
    st.scans["P"] = {"cands": []}
    out = _run(st, _fake([{"schritt": "Kursdaten laden"}, {"schritt": "Backtest", "fertig": 0, "gesamt": 40},
                          {"schritt": "Backtest", "fertig": 20, "gesamt": 40}, "keine Zeile als Objekt",
                          {"schritt": "Depot-Simulation nach Steuern (200 Läufe)"},
                          {"ende": True, "aktien": 40, "setups": 6, "robust": 2, "gespeichert": True}],
                         tail="print('kein json')\n"))
    progress = [s["progress"] for s in out["steps"] if s.get("progress")]
    assert progress == [{"done": 0, "total": 40}, {"done": 20, "total": 40}]
    assert any(s.get("step") == "Backtest: 20 von 40 Aktien" for s in out["steps"])
    job = out["job"]
    assert not job["running"] and job["mode"] == "backtest" and not job["error"] and job["progress"] is None
    assert job["step"] == "Backtest fertig: 6 Setups über 40 Aktien, davon 2 robust"
    assert "P" not in st.scans   # neue Trefferquoten: Scan wird neu gerechnet


def test_job_reports_out_of_memory(fresh_state):
    out = _run(fresh_state, _fake([{"schritt": "Backtest", "fertig": 3, "gesamt": 40}],
                                  tail="import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n"))
    assert out["job"]["error"] == server.BACKTEST_OOM and not out["job"]["running"]


def test_job_reports_error_and_hint(fresh_state):
    out = _run(fresh_state, _fake([{"fehler": "Profil X nicht gefunden"}], tail="raise SystemExit(1)\n"))
    assert out["job"]["error"] == "Profil X nicht gefunden"
    out = _run(fresh_state, _fake([], tail="import sys\nsys.stderr.write('Traceback\\nKaputt: weg\\n')\nraise SystemExit(2)\n"))
    assert out["job"]["error"] == "Backtest mit Fehler beendet (Code 2): Kaputt: weg"
    out = _run(fresh_state, _fake([{"ende": True, "hinweis": "Keine Kursdaten. Zuerst den Tageslauf starten."}]))
    assert not out["job"]["error"] and out["job"]["warning"].startswith("Keine Kursdaten")


def test_endpoint_starts_one_run(home, fresh_state, monkeypatch):
    conn = db.connect()
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    started, release = threading.Event(), threading.Event()
    calls = []

    def fake_job(profile):
        calls.append(profile)
        started.set()
        release.wait(5)
        fresh_state.set_job(running=False, step="Backtest fertig")
    monkeypatch.setattr(server, "backtest_job", fake_job)
    from http.server import ThreadingHTTPServer
    with ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            port = httpd.server_address[1]
            assert _post_raw(port, "/api/run/backtest", {"profil": "P"}) == (200, {"ok": True})
            assert started.wait(5)
            job = _get(port, "/api/job")
            assert job["running"] and job["mode"] == "backtest"
            assert _post_raw(port, "/api/run/backtest", {"profil": "P"})[0] == 409
            assert _post_raw(port, "/api/run/prices", {"profil": "P"})[0] in (400, 409)   # kein zweiter Lauf
            release.set()
            assert calls == ["P"]
        finally:
            release.set()
            httpd.shutdown()
            conn.close()


def test_endpoint_refused_on_server(home, fresh_state, monkeypatch):
    conn = db.connect()
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    monkeypatch.setattr(server, "multi_mode", lambda: True)
    monkeypatch.setattr(server, "backtest_job", lambda *_: pytest.fail("darf nicht starten"))
    from http.server import ThreadingHTTPServer
    with ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            code, body = _post_raw(httpd.server_address[1], "/api/run/backtest", {"profil": "P"})
            assert code == 403 and "Server" in body["error"]
            assert not fresh_state.job["running"]
        finally:
            httpd.shutdown()
            conn.close()


def test_backtest_lauf_runs_standard_backtest_and_saves(home, monkeypatch, capsys):
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    conn.close()
    monkeypatch.setattr("find_stocks.markets.signal_keys", lambda: ["de"])
    assert backtest_lauf.main(["--profil", "P"]) == 0
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines() if x.strip()]
    assert lines[0] == {"schritt": "Kursdaten laden"}
    prog = [x for x in lines if "gesamt" in x]
    assert prog[0]["fertig"] == 0 and prog[-1]["fertig"] == prog[-1]["gesamt"] == 30
    end = lines[-1]
    assert end["ende"] and end["aktien"] == 30 and end["gespeichert"]
    conn = db.connect()
    try:
        assert len(backtest.load_stats(conn, "tr:bestpreis")) == end["setups"] > 0
    finally:
        conn.close()


def test_backtest_lauf_unknown_profile(home, capsys):
    db.connect().close()
    assert backtest_lauf.main(["--profil", "Gibt es nicht"]) == 1
    assert "fehler" in json.loads(capsys.readouterr().out.splitlines()[-1])


# ---------------- Trefferquoten aus einem Datenstand übernehmen (Morgenbericht in der Cloud) ----------------

def _row(setup, horizon, broker="tr:bestpreis", computed="2026-12-18T22:00:00", **kw):
    r = {"setup": setup, "side": "long", "horizon": horizon, "broker": broker, "trades": 150, "win_rate": 55.0,
         "avg_net_pct": 1.5, "t_stat": 3.4, "dsr": 0.97, "n_min": 50, "pos_years": "8/10", "oos_avg_net_pct": 0.8,
         "oos_trades": 40, "computed": computed, "robust": True, "setup_text": "Text", "horizon_label": "Swing"}
    return {**r, **kw}


def test_stats_from_export_reads_snapshot_public_and_list():
    snap = {"version": 1, "profiles": {
        "A": {"backtest": [_row("pullback", "swing"), _row("pullback", "kurz", broker="scalable:free")]},
        "B": {"backtest": [_row("pullback", "swing", computed="2026-12-20T22:00:00", avg_net_pct=2.0),
                           _row("momentum_trend", "mittel", avg_net_pct=None)]},   # unvollständig: weglassen
        "C": {"backtest": None}}}
    rows = backtest.stats_from_export(snap, "tr:bestpreis")
    assert len(rows) == 1 and rows[0]["avg_net_pct"] == 2.0   # jüngster Lauf gewinnt
    assert backtest.stats_from_export({"profiles": {"Signale": {"backtest": [_row("x", "kurz")]}}}, "tr:bestpreis")
    assert len(backtest.stats_from_export([_row("x", "kurz"), _row("y", "kurz")], "tr:bestpreis")) == 2
    assert backtest.stats_from_export("kaputt", "tr:bestpreis") == []
    assert backtest.stats_from_export(snap, "trade:republic") == []


def test_cli_imports_stats_for_profile_tariff(home, tmp_path, capsys):
    from find_stocks import cli
    conn = db.connect()
    portfolio.create_profile(conn, "Bericht", 10_000, "tr", "bestpreis")
    backtest.import_stats(conn, [_row("alt", "kurz")], "tr:bestpreis")
    conn.close()
    f = tmp_path / "snapshot.json"
    f.write_text(json.dumps({"profiles": {"Haupt": {"backtest": [_row("pullback", "swing"),
                                                                   _row("momentum_trend", "mittel", t_stat=1.2)]}}}))
    assert cli.main(["backtest", "--profil", "Bericht", "--aus-datei", str(f)]) == 0
    assert "2 Trefferquoten für tr:bestpreis übernommen (gerechnet am 2026-12-18), davon 1 robust" in \
        " ".join(capsys.readouterr().out.split())
    conn = db.connect()
    try:
        stats = backtest.load_stats(conn, "tr:bestpreis")
        assert set(stats) == {("pullback", "swing"), ("momentum_trend", "mittel")}   # alte Zeilen ersetzt
        assert stats[("pullback", "swing")]["computed"] == "2026-12-18T22:00:00"
        assert backtest.setup_usable(stats, "pullback", "swing") is True
    finally:
        conn.close()


def test_cli_import_keeps_stats_when_file_has_none(home, tmp_path, capsys):
    from find_stocks import cli
    conn = db.connect()
    portfolio.create_profile(conn, "Bericht", 10_000, "tr", "bestpreis")
    backtest.import_stats(conn, [_row("alt", "kurz")], "tr:bestpreis")
    conn.close()
    f = tmp_path / "snapshot.json"
    f.write_text(json.dumps({"profiles": {"Haupt": {"backtest": [_row("pullback", "swing", broker="scalable:free")]}}}))
    assert cli.main(["backtest", "--profil", "Bericht", "--aus-datei", str(f)]) == 1
    assert cli.main(["backtest", "--profil", "Bericht", "--aus-datei", str(tmp_path / "fehlt.json")]) == 1
    out = " ".join(capsys.readouterr().out.split())
    assert "keine Trefferquoten für tr:bestpreis" in out and "nicht lesbar" in out
    conn = db.connect()
    try:
        assert set(backtest.load_stats(conn, "tr:bestpreis")) == {("alt", "kurz")}
    finally:
        conn.close()
