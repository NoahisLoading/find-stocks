"""Der abends nachgezogene Stop wird gegen das Tief desselben Tages geprüft (scanner.py check, exits.py).

Der Stop gilt erst ab der nächsten Kerze: Das Tief lag schon hinter uns, als er gesetzt wurde. Trotzdem zeigt die App
nach dem Tageslauf „Verkaufen: Stop erreicht“, und ein zweiter Lauf (Knopf, Feiertag) schickt es aufs Handy."""
import pandas as pd

from find_stocks import data, portfolio, regeln, scanner


def _markt(conn):
    """300 ruhige Tage (Kurs 100, Spanne 2), dann ein starker Tag: Tief 97, Hoch 104, Schluss 103,50."""
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=300)
    df = pd.DataFrame({"Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.0, "Volume": 1e6}, index=idx)
    df.iloc[-1] = [100.0, 104.0, 97.0, 103.5, 1e6]
    conn.execute("INSERT INTO securities (ticker, name, market, currency) VALUES ('AAA.DE','A','de','EUR')")
    data.store_prices(conn, "AAA.DE", df)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    regeln.save(conn, "P", {**regeln.EMPTY, "nachziehen": True})
    portfolio.buy(conn, "P", "AAA.DE", 10, 100.0, horizon="swing", stop=95.0, k=2.5,
                  on=idx[-10].strftime("%Y-%m-%d"), currency="EUR")


def test_nachgezogener_stop_gilt_erst_ab_der_naechsten_kerze(conn):
    _markt(conn)
    (erst,) = scanner.check(conn, "P", apply_stops=True)       # Tageslauf: Stop 95 hielt (Tief 97)
    assert [a.action for a in erst.actions] == ["stop_nachziehen"]
    neu = portfolio.open_positions(conn, "P")[0]["stop"]
    assert 97 < neu < 103.5                                     # über dem Tief, klar unter dem Schluss
    (dann,) = scanner.check(conn, "P")                          # App-Ansicht danach, gleiche Kurse
    assert "verkaufen" not in [a.action for a in dann.actions], dann.actions


def test_papier_profil_zeigt_am_wochenende_kein_verkaufen(conn):
    """Dasselbe im Papier-Profil. Seine Buchungen prüft autopilot.check_stops Kerze für Kerze, sie bleiben, wie sie sind."""
    from find_stocks import autopilot
    _markt(conn)
    autopilot.enable(conn, "P")
    assert autopilot.check_exits(conn, "P") == []               # Tageslauf: erst prüfen ...
    scanner.check(conn, "P", apply_stops=True)                  # ... dann nachziehen
    (pos,) = portfolio.open_positions(conn, "P")
    assert 97 < pos["stop"] < 103.5
    (dann,) = scanner.check(conn, "P")                          # App-Ansicht am Wochenende, gleiche Kurse
    assert "verkaufen" not in [a.action for a in dann.actions], dann.actions
    assert autopilot.check_exits(conn, "P") == []               # zweiter Lauf ohne neue Kerze: weiter keine Buchung
    letzter = data.load_prices(conn, "AAA.DE").index[-1]
    tag = (letzter + pd.offsets.BDay()).strftime("%Y-%m-%d")
    conn.execute("INSERT INTO prices VALUES ('AAA.DE',?,?,?,?,?,?)", (tag, 103.0, 103.5, pos["stop"] - 0.5, 103.0, 1e6))
    conn.commit()
    (v,) = autopilot.check_exits(conn, "P")                     # nächste Kerze: normaler Stop
    assert v["action"] == "verkauf" and abs(v["price"] - pos["stop"]) < 1e-9
