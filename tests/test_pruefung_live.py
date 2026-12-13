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


# --- 2. Makro-Ampel: Monatsentscheid wie in Runde 11 ------------------------------------------------

def _ampel_db(tmp_path, end="2026-01-15", ticker="SPY", crash_from="2026-01-02"):
    import numpy as np
    import pandas as pd
    conn = db.connect(tmp_path / "t.db")
    conn.execute("CREATE TABLE IF NOT EXISTS app_state (key TEXT PRIMARY KEY, value TEXT)")
    days = pd.bdate_range("2025-01-01", end)
    up = days < pd.Timestamp(crash_from)
    px = np.where(up, np.linspace(100, 120, len(days)), 0.0)
    n_down = int((~up).sum())
    px[~up] = np.linspace(110, 80, n_down) if n_down else []
    conn.executemany(f"INSERT INTO prices (ticker,date,open,high,low,close,volume) VALUES ('{ticker}',?,?,?,?,?,0)",
                     [(d.strftime("%Y-%m-%d"), v, v, v, v) for d, v in zip(days, px)])
    months = pd.date_range("2024-01-01", "2026-01-01", freq="MS")
    vals = [4.0] * (len(months) - 3) + [4.3, 4.5, 4.6]      # Arbeitslosigkeit steigt
    conn.executemany("INSERT INTO prices (ticker,date,close,volume) VALUES ('FRED:UNRATE',?,?,0)",
                     [(m.strftime("%Y-%m-%d"), v) for m, v in zip(months, vals)])
    conn.commit()
    return conn


def test_makro_ampel_haelt_monatsentscheid(tmp_path):
    from datetime import date
    from find_stocks import makro_ampel
    conn = _ampel_db(tmp_path)
    s = makro_ampel.state(conn, today=date(2026, 1, 15))
    assert s["decided_on"] == "2025-12-31"
    assert not s["risk_off"]                       # Ende Dezember lag der Index noch über der 200-Tage-Linie
    assert s["today"]["risk_off"]                  # Tageswert nur zur Info
    assert s["next_check"] == "2026-01-30"
    assert s["index_ticker"] == "SPY"


def test_makro_ampel_entscheidet_am_monatsende_oder_danach(tmp_path):
    from datetime import date
    from find_stocks import makro_ampel
    conn = _ampel_db(tmp_path, end="2026-01-30")
    s = makro_ampel.state(conn, today=date(2026, 1, 30))
    assert s["decided_on"] == "2026-01-30" and s["risk_off"]
    assert s["next_check"] == "2026-02-27"
    conn.execute("DELETE FROM prices WHERE ticker='SPY' AND date='2026-01-30'")   # Lauf am Monatsende fehlt
    s = makro_ampel.state(conn, today=date(2026, 1, 30))
    assert s["decided_on"] == "2025-12-31"
    s = makro_ampel.state(conn, today=date(2026, 2, 2))   # erster Lauf danach entscheidet mit dem letzten Januar-Kurs
    assert s["decided_on"] == "2026-01-29" and s["risk_off"]


def test_makro_ampel_gespeicherter_entscheid_gilt(tmp_path):
    from datetime import date
    from find_stocks import makro_ampel
    conn = _ampel_db(tmp_path)
    s = makro_ampel.state(conn, today=date(2026, 1, 15))
    makro_ampel.remember(conn, {**s, "risk_off": True})   # z. B. damals mit anderem Datenstand entschieden
    assert makro_ampel.state(conn, today=date(2026, 1, 20))["risk_off"]


def test_makro_ampel_nimmt_gspc_wenn_vorhanden(tmp_path):
    from datetime import date
    from find_stocks import makro_ampel
    conn = _ampel_db(tmp_path, ticker="^GSPC")
    assert makro_ampel.pick_index(conn) == "^GSPC"
    assert makro_ampel.state(conn, today=date(2026, 1, 15))["index_ticker"] == "^GSPC"
