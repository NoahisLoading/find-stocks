"""Tests zu den Live-Regeln, angeglichen an das Getestete (Gesamtprüfung 12/2026)."""
from __future__ import annotations

from find_stocks import config, db, portfolio, scanner
from find_stocks.web import einstieg
from tests.test_integration import seed_universe


# --- 1. Kauf-Limit = Signal-Schluss + 0,5 ATR (backtest.simulate max_gap_atr) ---------------------

def test_limit_ist_getestete_grenze():
    ent = config.settings()["entry"]
    assert float(ent["limit_atr"]) == float(ent["max_gap_atr"]) == 0.5


def test_signal_limit_gleich_grenze_und_text(home):
    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    cands, _ = scanner.scan(conn, "P", top=25, log=lambda *_: None)
    longs = [c for c in cands if c.side == "long" and c.entry_limit]
    assert longs
    for c in longs:
        assert abs(c.entry_limit - c.entry_max) < 1e-6
        assert "0,5 ATR über dem Signal-Schluss" in c.entry_note
        assert "Kauf zur Eröffnung" in c.entry_note
    conn.close()


def test_einstieg_urteil_ohne_zwischenstufe():
    lim = mx = 102.0
    assert einstieg.judge_signal(101.0, lim, mx, 90.0)[0] == "gut"
    assert "0,5 ATR" in einstieg.judge_signal(101.0, lim, mx, 90.0)[2]
    assert einstieg.judge_signal(102.5, lim, mx, 90.0)[0] == "zu_teuer"
