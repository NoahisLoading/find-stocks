"""Runde 11: Makro-Ampel, Umschalt-Simulation, Sektor-Ausstieg."""
from pathlib import Path

import numpy as np
import pandas as pd

from find_stocks import db, makro_ampel, runde11
from find_stocks.backtest import TradeResult


def test_switch_sim_cash_vs_invested():
    idx = pd.bdate_range("2000-01-03", periods=520)
    px = pd.Series(np.linspace(100, 200, len(idx)), index=idx)
    rate = pd.Series(0.0, index=idx)
    never = pd.Series(False, index=idx)
    always = pd.Series(True, index=idx)
    hold = runde11.switch_sim(px, never, rate, 1, idx[0], idx[-1])
    cash = runde11.switch_sim(px, always, rate, 1, idx[0], idx[-1])
    assert hold["wechsel_pa"] == 0 and hold["dd"] == 0
    assert hold["cagr"] > 20                      # Verdopplung in 2 Jahren, nach Steuer
    assert abs(cash["cagr"]) < 1e-9 and cash["aus_pct"] == 100


def test_switch_sim_sells_and_taxes_gain():
    idx = pd.bdate_range("2000-01-03", periods=60)
    px = pd.Series(np.linspace(100, 150, len(idx)), index=idx)
    off = pd.Series(idx >= idx[30], index=idx)    # ab Tag 30 Risiko aus
    r = runde11.switch_sim(px, off, pd.Series(0.0, index=idx), 1, idx[0], idx[-1])
    hold = runde11.switch_sim(px, pd.Series(False, index=idx), pd.Series(0.0, index=idx), 1, idx[0], idx[-1])
    assert r["wechsel_pa"] > 0 and r["cagr"] < hold["cagr"]


def test_cut_on_flag_exits_day_after_sector_turns():
    idx = pd.bdate_range("2021-01-04", periods=20)
    close = pd.Series(np.arange(100, 120, dtype=float), index=idx)
    flag = pd.Series(1.0, index=idx)
    flag.iloc[5] = 0.0
    t = TradeResult("X", "momentum_trend", "long", "mittel", idx[0], 15, 10.0, 9.0, "Zeitstop", 1.0,
                    entry_day=idx[1], exit_day=idx[16], entry_px=101.0)
    out = runde11.cut_on_flag([t], {"X": flag}, {"X": close})[0]
    assert out.exit_day == idx[6]
    assert abs(out.gross_pct - (106 / 101 - 1) * 100) < 1e-9
    assert out.reason == "sektor_unter_ma200"


def test_makro_ampel_needs_both_conditions(tmp_path: Path):
    conn = db.connect(tmp_path / "t.db")
    days = pd.bdate_range("2025-01-01", periods=260)
    spy = np.r_[np.linspace(100, 120, 230), np.linspace(120, 90, 30)]   # zuletzt unter MA200
    conn.executemany("INSERT INTO prices (ticker,date,open,high,low,close,volume) VALUES ('SPY',?,?,?,?,?,0)",
                     [(d.strftime("%Y-%m-%d"), v, v, v, v) for d, v in zip(days, spy)])
    months = pd.date_range("2024-01-01", periods=24, freq="MS")

    def put_unrate(vals):
        conn.execute("DELETE FROM prices WHERE ticker='FRED:UNRATE'")
        conn.executemany("INSERT INTO prices (ticker,date,close,volume) VALUES ('FRED:UNRATE',?,?,0)",
                         [(m.strftime("%Y-%m-%d"), v) for m, v in zip(months, vals)])
        conn.commit()

    put_unrate([4.0] * 23 + [3.9])                 # Arbeitsmarkt stabil
    s = makro_ampel.state(conn)
    assert s["available"] and s["index_below"] and not s["risk_off"]
    put_unrate([4.0] * 23 + [4.5])                 # Arbeitslosigkeit steigt
    s = makro_ampel.state(conn)
    assert s["unrate_rising"] and s["risk_off"]


def test_write_labels_keeps_short_labels(tmp_path: Path):
    import yaml

    from find_stocks import runde9
    p = tmp_path / "ev.yaml"
    p.write_text(yaml.safe_dump({"momentum_trend": {"us": "alt"}, "momentum_down": {"us": "nicht belegt"}}))
    verdict = pd.DataFrame([{"regel": "standard", "markt": "us", "stufe": "schwach"}])
    runde9.write_labels(verdict, p, "2026-12-08")
    t = yaml.safe_load(p.read_text())
    assert t["momentum_trend"] == {"us": "schwach"}
    assert t["momentum_down"] == {"us": "nicht belegt"}
