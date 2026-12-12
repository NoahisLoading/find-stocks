"""Eigene Regeln je Profil (rechtlicher Umbau): die App prüft nur, was der Nutzer selbst eingeschaltet hat."""
import pandas as pd
import pytest

from find_stocks import portfolio, regeln
from find_stocks.exits import check_position
from find_stocks.indicators import features
from tests.conftest import make_prices
from tests.test_exits_signals import _frame, _pos


def _rising():
    hist = make_prices(260, drift=0.001, seed=5, end=pd.Timestamp("2026-01-02"))
    rows = [[100 + i, 101 + i, 99.5 + i, 100.5 + i] for i in range(8)]
    return pd.concat([hist, _frame(rows)])


def test_bestehende_profile_bekommen_vorlage_neue_starten_leer(conn):
    portfolio.create_profile(conn, "Alt", 10_000, "tr", "bestpreis")
    regeln.ensure(conn)                       # erstes Anlegen der Tabelle: bestehendes Profil behält alles
    assert regeln.load(conn, "Alt") == regeln.TEMPLATE
    portfolio.create_profile(conn, "Neu", 1_000, "tr", "bestpreis")
    assert regeln.load(conn, "Neu") == regeln.EMPTY
    assert not any(regeln.load(conn, "Neu")[k] for k, _t, _x in regeln.RULES)


def test_speichern_und_grenze_pruefen(conn):
    portfolio.create_profile(conn, "P", 1_000, "tr", "bestpreis")
    saved = regeln.save(conn, "P", {"halteband": True, "halteband_grenze": "55", "ziel": "ja"})
    assert saved["halteband"] is True and saved["ziel"] is True and saved["halteband_grenze"] == 55
    assert saved["zeitstop"] is False
    assert regeln.load(conn, "P") == saved
    regeln.save(conn, "P", {"halteband": False})   # zweites Speichern überschreibt (ON CONFLICT)
    assert regeln.load(conn, "P")["halteband"] is False
    with pytest.raises(ValueError):
        regeln.save(conn, "P", {"halteband_grenze": "150"})


def test_ohne_regeln_wie_vorlage_mit_leeren_regeln_nur_stop(home):
    df = _rising()
    pos = _pos(entry_date="2026-01-05", tp1=None, tp2=None)
    assert any(r.action == "stop_nachziehen" for r in check_position(pos, df, features(df)))
    leer = check_position(pos, df, features(df), dict(regeln.EMPTY))
    assert [r.action for r in leer] == ["halten"] and leer[0].reason == "keine Regel ausgelöst"
    nur_trail = check_position(pos, df, features(df), {**regeln.EMPTY, "nachziehen": True})
    assert any(r.action == "stop_nachziehen" for r in nur_trail)


def test_stop_gilt_auch_ohne_regeln(home):
    hist = make_prices(260, drift=0.001, seed=4, end=pd.Timestamp("2026-01-02"))
    df = pd.concat([hist, _frame([[100, 101, 99, 100], [96, 96.5, 90, 91]])])
    res = check_position(_pos(entry_date="2026-01-05"), df, features(df), dict(regeln.EMPTY))
    assert res[0].action == "verkaufen" and "Stop" in res[0].reason


def test_ziel_nur_mit_eigener_regel(home):
    hist = make_prices(260, drift=0.001, seed=4, end=pd.Timestamp("2026-01-02"))
    df = pd.concat([hist, _frame([[100, 101, 99, 100], [100, 118, 99.5, 117]])])
    pos = _pos(entry_date="2026-01-05")
    assert check_position(pos, df, features(df))[0].reason.startswith("Ziel")
    assert not any("Ziel" in r.reason for r in check_position(pos, df, features(df), dict(regeln.EMPTY)))
