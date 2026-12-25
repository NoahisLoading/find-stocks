"""Sharpe Ratio im Depot-Backtest: von der Rechnung über die gespeicherte Variante bis in die Tabelle der App."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from find_stocks import depotsim, fees, sql, vergleich
from find_stocks.backtest import TradeResult
from find_stocks.cli import _json_default
from find_stocks.web import server

APP = (Path(server.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")


def _karte(backtests: dict) -> str:
    """HTML der Karte "Depot-Backtest nach Steuern", gerechnet mit dem echten Code der App."""
    zeilen = [z for name in ("esc", "nf", "num", "eur", "pct", "vz", "nameCell") for z in APP.splitlines()
              if z.startswith(f"const {name} = ")]
    kopf = APP[APP.index("const kopf = "):APP.index("// Name zuerst, Kürzel und Zusatz")]
    sim = APP[APP.index("function vergleichSim("):APP.index("async function toggleMarketLight(")]
    src = "\n".join(["const CHEV = '';", *zeilen, kopf, sim, f"console.log(vergleichSim({json.dumps({'backtest': backtests})}))"])
    return subprocess.run(["node", "-e", src], text=True, capture_output=True, check=True, timeout=30).stdout


def _spalte(html: str, titel: str) -> str:
    """Zelle unter der Spaltenüberschrift, damit Kopf und Werte nicht gegeneinander verrutschen."""
    kopf = re.findall(r"<th[^>]*>(.*?)</th>", html)
    zellen = re.findall(r"<td[^>]*>(.*?)</td>", html, re.S)
    assert len(kopf) == len(zellen)
    return re.sub(r"<[^>]+>", " ", zellen[kopf.index(titel)]).strip()


BASIS = {"start": "2012-01-02", "end": "2026-12-04", "capital": 1600, "cagr_after_tax": 13.0, "etf_cagr_after_tax": 11.7,
         "max_drawdown_pct": -33.0, "etf_max_drawdown_pct": -19.0, "tax_total": 900.0, "ohne_steuer_final": 1.0,
         "ideal_final": 1.0, "etf_name": "Welt-ETF"}


@pytest.mark.skipif(not shutil.which("node"), reason="node fehlt")
def test_sharpe_steht_neben_dem_rueckgang_mit_etf_wert():
    streuung = {"runs": 200, "cagr_median": 13.3, "cagr_p10": 8.0, "cagr_p90": 18.0, "beat_etf_pct": 60.0,
                "dd_median": -31.0, "sharpe_median": 0.714}
    html = _karte({"standard": {**BASIS, "sharpe": 0.9, "etf_sharpe": 1.004, "streuung": streuung}})
    kopf = re.findall(r"<th[^>]*>(.*?)</th>", html)
    assert kopf.index("Sharpe Ratio") == kopf.index("Größter Rückgang") + 1
    assert re.sub(r"\s+", " ", _spalte(html, "Sharpe Ratio")) == "0,71 ETF 1,00"   # Mitte der Läufe wie beim Rückgang
    assert re.sub(r"\s+", " ", _spalte(html, "Größter Rückgang")) == "−31 % ETF −19 %"
    # Am Handy fallen die Spalten weg, beide Werte stehen dann unter dem Namen
    schmal = re.search(r'<small class="ns nur-schmal">(.*?)</small>', html).group(1).replace("&nbsp;", " ")
    assert schmal == "Rückgang −31 % (ETF −19 %)<br>Sharpe Ratio 0,71 (ETF 1,00)"


@pytest.mark.skipif(not shutil.which("node"), reason="node fehlt")
def test_sharpe_ohne_laeufe_und_bei_alten_ergebnissen():
    einzeln = _karte({"standard": {**BASIS, "sharpe": 0.9, "etf_sharpe": 1.0, "streuung": None}})
    assert _spalte(einzeln, "Sharpe Ratio").startswith("0,90")
    alt = _karte({"standard": BASIS})   # vor dem 13. 12. 2026 gespeichert, ohne Sharpe
    assert re.sub(r"\s+", " ", _spalte(alt, "Sharpe Ratio")) == "– ETF –"
    assert "NaN" not in alt and "undefined" not in alt


def test_gespeicherter_backtest_liefert_beide_sharpe_werte(conn):
    idx = pd.bdate_range("2015-01-02", "2019-12-31")
    rng = np.random.default_rng(3)
    px = pd.Series(100 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, len(idx)))), index=idx)
    trades = [TradeResult("X.DE", "s", "long", "mittel", idx[i - 1], 63, (px.iat[i + 63] / px.iat[i] - 1) * 100, 0, "z", 0, 0,
                          1.0, "de", 0.0, idx[i], idx[i + 63], float(px.iat[i]), "mittel")
              for i in range(1, len(idx) - 64, 63)]
    cfg = depotsim.DepotConfig(capital=5000, slots=1, start=idx[0], end=idx[-1])
    out = depotsim.run_all(trades, {"X.DE": px}, pd.Series(dtype=float), fees.model("tr", "bestpreis"), cfg, px, runs=3)
    sql.upsert(conn, "backtest_depot", ("tr:bestpreis", "standard", "2026-12-25T09:00:00", json.dumps(out, default=_json_default)))
    b = vergleich.saved_depot_backtests(conn, "tr:bestpreis")["standard"]
    assert all(isinstance(x, float) for x in (b["sharpe"], b["etf_sharpe"], b["streuung"]["sharpe_median"]))
