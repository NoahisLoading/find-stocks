"""Sektoren und Marktlage für alle Märkte des Signal-Scans, nicht nur USA und Deutschland."""
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from find_stocks import cli, data, db, factors, markets, portfolio, universe
from find_stocks.web import server


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FIND_STOCKS_HOME", str(tmp_path))
    return tmp_path


def _row(ticker, market, sector, indices, **kw):
    return {"ticker": ticker, "name": ticker + " AG", "market": market, "sector": sector, "indices": indices, **kw}


DOC = {"version": 2, "profiles": {"Haupt": {"positions": [{"ticker": "GEHEIM.T"}], "screener": [
    _row("7203.T", "jp", "Zyklischer Konsum", "nikkei225", own=True),
    _row("0001.HK", "asien", "Industrie", "hsi"),
    _row("SAP.DE", "de", "Finanzen", "dax,eurostoxx50"),
    _row("EUNL.DE", "de", "Finanzen", "manuell"),          # einzeln hinzugefügt: kein Universum
    _row("2330.TW", "tw", "Technologie", "tw50"),
    {"ticker": None, "market": "jp"}, "kaputt"]}}}


def _sec(conn, ticker, market, sector, indices):
    conn.execute("INSERT INTO securities (ticker, name, market, currency, sector, indices, updated) VALUES (?,?,?,?,?,?,?)",
                 (ticker, "Alt", market, markets.currency_of(ticker), sector, indices, "2026-01-01"))
    conn.commit()


def test_fill_from_export_adds_missing_stocks_and_sectors_only(home):
    conn = db.connect()
    _sec(conn, "0001.HK", "asien", "", "hsi")
    _sec(conn, "SAP.DE", "de", "Technologie", "dax")
    assert universe.fill_from_export(conn, DOC, ["jp", "asien", "de"]) == (1, 1)
    got = {r["ticker"]: dict(r) for r in conn.execute("SELECT * FROM securities")}
    assert set(got) == {"7203.T", "0001.HK", "SAP.DE"}      # tw nicht verlangt, EUNL.DE nur einzeln hinzugefügt
    assert got["7203.T"]["currency"] == "JPY" and got["7203.T"]["sector"] == "Zyklischer Konsum"
    assert got["0001.HK"]["sector"] == "Industrie" and got["0001.HK"]["name"] == "Alt"
    assert got["SAP.DE"]["sector"] == "Technologie"         # Vorhandenes bleibt
    assert [x["ticker"] for x in universe.load(conn, ["jp"])] == ["7203.T"]
    assert universe.fill_from_export(conn, "kaputt") == (0, 0)
    conn.close()


def test_cli_universum_fills_from_file_and_survives_bad_file(home, monkeypatch, capsys):
    monkeypatch.setattr(universe, "fetch_index", lambda index, log=print: [])
    f = home / "snapshot.json"
    f.write_text(json.dumps(DOC))
    assert cli.main(["daten", "universum", "--markt", "jp", "tw", "--aus-datei", str(f)]) in (0, None)
    assert "2 fehlende Aktien, 0 fehlende Sektoren" in " ".join(capsys.readouterr().out.split())
    assert cli.main(["daten", "universum", "--markt", "jp", "--aus-datei", str(home / "fehlt.json")]) in (0, None)
    assert "nicht lesbar" in " ".join(capsys.readouterr().out.split())


def test_overview_has_market_state_for_every_signal_market(home):
    conn = server._conn()
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=300)
    c = np.linspace(100, 150, len(idx))
    data.store_prices(conn, markets.benchmark("jp"), pd.DataFrame(
        {"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1.0}, index=idx))
    mk = server.overview(conn, "P")["markets"]
    conn.close()
    assert set(mk) == set(markets.signal_keys())
    assert mk["jp"]["bull"] and mk["jp"]["vol20"] is not None
    assert mk["uk"]["vol20"] is None    # ohne Indexkurse: die App zeigt "keine Daten" statt "Bulle"


def test_sector_table_ranks_within_each_market():
    idx = pd.bdate_range("2024-01-01", periods=300)
    feats, mk, sc = {}, {}, {}
    for m in ("us", "jp"):
        for s, g in (("Energie", .002), ("Finanzen", .0005)):
            for i in range(3):
                tk = f"{m}{s}{i}"
                close = pd.Series(100 * (1 + g) ** np.arange(300), index=idx)
                feats[tk] = pd.DataFrame({"close": close, "mom_12_1": 0.1, "mom_6_1": 0.1, "near_high": 1.0, "vol_ann": 0.2})
                mk[tk], sc[tk] = m, s
    t = factors.build(feats, mk, sc, {}, {}, with_residual=False).sector_table
    for m in ("us", "jp"):
        assert t.loc[(m, "Energie"), "rank"] == 1.0 and t.loc[(m, "Finanzen"), "rank"] == 0.5


def test_app_knows_every_market():
    js = (Path(server.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
    block = js[js.index("const MARKETS = ["):js.index("// 1 € in Fremdwährung")]
    assert re.findall(r'\["(\w+)", "', block) == markets.all_keys()
