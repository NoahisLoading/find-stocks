"""Zinsen auf Cash: je Tag min(Cash, Grenze) × Satz / 365, Gutschrift am Ersten des Folgemonats, mit Steuer."""
import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from find_stocks import cashzinsen, portfolio, tax
from find_stocks.web import server

APP = Path(server.__file__).parent / "static" / "app.js"

# Führt das echte Formular aus app.js mit nachgebauten Feldern aus und gibt die gesendete Einstellung zurück
FORM_JS = r"""
const [src, z, steps] = JSON.parse(require("fs").readFileSync(0, "utf8"));
const els = {}, sent = [], toasts = [];
const $ = (s) => els[s] ??= { value: "", on: {}, addEventListener(t, f) { this.on[t] = f; } };
const ICON = {}, S = { profile: "P" }, num = String, openSheet = () => {}, closeSheet = () => {};
const toast = (t) => toasts.push(t), refreshOverview = async () => {}, renderDepot = () => {};
const api = async (u, o) => { sent.push(o.body); return o.body; };
eval(src + "; openCashInterest(z)");
(async () => {
  $("#ci-cap").value = z.cap ? String(z.cap) : "";
  for (const [id, v, ev] of steps) { $(id).value = v; $(id).on[ev]?.(); }
  await $("#ci-go").on.click();
  console.log(JSON.stringify({ sent: sent[0] ?? null, toast: toasts[0] }));
})();
"""


def _form(z: dict, *steps) -> dict:
    js = APP.read_text(encoding="utf-8")
    parse = js[js.index("const parseDe = "):js.index("/* ---------- Depot ---------- */")]
    form = js[js.index("function openCashInterest("):js.index("// Eine Zeile der Depot-Tabellen")]
    r = subprocess.run(["node", "-e", FORM_JS], input=json.dumps([parse + form, z, steps]), text=True,
                       capture_output=True, check=True, timeout=30)
    return json.loads(r.stdout)


RATE, CAP, ON = (lambda v: ("#ci-rate", v, "input")), (lambda v: ("#ci-cap", v, "input")), (lambda v: ("#ci-on", v, "change"))
AUS = {"on": False, "rate_pa": 0}


@pytest.mark.skipif(not shutil.which("node"), reason="node fehlt")
def test_formular_satz_schaltet_ein_und_grenze_mit_tausenderpunkt():
    assert _form(AUS, RATE("2,75"))["sent"] == {"profil": "P", "on": True, "rate_pa": 2.75, "cap": None}
    assert _form(AUS, ON("0"), RATE("2,75"))["sent"]["on"] is False   # selbst ausgeschaltet bleibt aus
    for text in ("50.000", "50000", "50.000 €", "50.000,00"):
        assert _form(AUS, RATE("2"), CAP(text))["sent"]["cap"] == 50_000


@pytest.mark.skipif(not shutil.which("node"), reason="node fehlt")
def test_formular_meldet_fehlende_werte():
    r = _form(AUS, ON("1"), RATE("0"))
    assert r["sent"] is None and "Zinssatz" in r["toast"]
    r = _form(AUS, RATE("2"), CAP("abc"))
    assert r["sent"] is None and "Obergrenze" in r["toast"]


def test_aus_bucht_nichts(conn):
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    assert cashzinsen.accrue(conn, "P", date(2026, 12, 20)) == []
    assert cashzinsen.get(conn, "P")["on"] is False


def test_monat_gutschrift_mit_grenze_und_freibetrag(conn):
    portfolio.create_profile(conn, "P", 60_000, "tr", "bestpreis")
    cashzinsen.configure(conn, "P", True, 2.0, 50_000, today=date(2026, 11, 30))
    cashzinsen.accrue(conn, "P", date(2026, 12, 15))
    assert cashzinsen.get(conn, "P")["accrued"] == pytest.approx(50_000 * 0.02 / 365 * 15, abs=0.01)
    booked = cashzinsen.accrue(conn, "P", date(2027, 1, 2))
    assert len(booked) == 1 and booked[0]["month"] == "2026-12" and booked[0]["date"] == "2027-01-01"
    assert booked[0]["gross"] == pytest.approx(50_000 * 0.02 / 365 * 31, abs=0.01)
    assert booked[0]["tax"] == 0                       # im Freibetrag 2027
    p = portfolio.get_profile(conn, "P")
    assert p["cash"] == pytest.approx(60_000 + booked[0]["net"])
    assert tax.summary(conn, p, 2027)["allowance_used"] == pytest.approx(booked[0]["gross"])
    assert cashzinsen.year_total(conn, "P", 2027)["n"] == 1
    assert cashzinsen.get(conn, "P")["accrued"] == pytest.approx(2 * 50_000 * 0.02 / 365, abs=0.01)   # 1. und 2. Januar


def test_steuer_mit_kirchensteuer_ohne_freibetrag(conn):
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis", church_tax=0.09, allowance=0)
    cashzinsen.configure(conn, "P", True, 3.65, None, today=date(2026, 5, 31))
    b = cashzinsen.accrue(conn, "P", date(2026, 7, 1))
    assert [x["month"] for x in b] == ["2026-06"]
    assert b[0]["gross"] == pytest.approx(30.0, abs=0.01)
    assert b[0]["tax"] == pytest.approx(30.0 * 0.279951, abs=0.01)


def test_grenzen(conn):
    portfolio.create_profile(conn, "P", 1_000, "tr", "bestpreis")
    with pytest.raises(ValueError):
        cashzinsen.configure(conn, "P", True, 12.0)
    with pytest.raises(ValueError):
        cashzinsen.configure(conn, "P", True, 2.0, -5)
