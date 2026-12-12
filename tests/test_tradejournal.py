"""Trade-Journal: Notizen bei Kauf/Verkauf, erkannte Regelabweichungen und Auswertung."""
from find_stocks import portfolio, tradejournal


def _trip(conn, ticker, buy, sell, *, kauf=None, verkauf=None, on="2026-01-05", off="2026-01-20", stop=None,
          empfehlung=None, **kw):
    portfolio.buy(conn, "P", ticker, 10, buy, stop=stop if stop is not None else buy * 0.9, on=on,
                  journal=kauf, **kw)
    return portfolio.sell(conn, "P", ticker, sell, on=off, journal=verkauf, empfehlung=empfehlung)


def test_buy_sell_store_journal_and_flags(conn):
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    pos = portfolio.buy(conn, "P", "SAP.DE", 10, 105.0, stop=95.0, setup="breakout", entry_max=102.0,
                        confirmed_warnings=["Hohe Korrelation mit ABC"],
                        journal={"grund": "Signal der App", "gefuehl": "aufgeregt / FOMO", "notiz": "Ausbruch", "plan": "ja"})
    e = tradejournal.entry(conn, pos["trade_id"])
    assert e["grund"] == "Signal der App" and e["gefuehl"] == "aufgeregt / FOMO" and e["plan"] == 1
    assert any("Kauf trotz Hinweis" in f for f in e["flags"])
    assert any("Höchstkurs" in f for f in e["flags"])
    # Verkauf unter dem Stop, obwohl die App "halten" sagte, aus Angst
    res = portfolio.sell(conn, "P", "SAP.DE", 90.0, empfehlung="halten",
                         journal={"grund": "Angst / Nervosität", "gefuehl": "ängstlich"})
    s = tradejournal.entry(conn, res["trade_id"])
    assert s["empfehlung"] == "halten"
    assert any("Stop nicht rechtzeitig" in f for f in s["flags"])
    assert any("Regeln ausgelöst" in f for f in s["flags"])
    # Notiz später ergänzen: nur die Notiz ändert sich
    tradejournal.update_note(conn, "P", res["trade_id"], {"notiz": "Panik, nächstes Mal Stop-Order setzen"})
    s = tradejournal.entry(conn, res["trade_id"])
    assert s["notiz"].startswith("Panik") and s["grund"] == "Angst / Nervosität" and s["flags"]


def test_sell_reason_from_list_becomes_journal_grund(conn):
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    res = _trip(conn, "SAP.DE", 100, 112)
    assert tradejournal.entry(conn, res["trade_id"])["grund"] is None
    portfolio.buy(conn, "P", "SAP.DE", 1, 100, stop=90)
    res = portfolio.sell(conn, "P", "SAP.DE", 80, reason="Stop erreicht", empfehlung="verkaufen")
    e = tradejournal.entry(conn, res["trade_id"])
    assert e["grund"] == "Stop erreicht"
    assert all("halten" not in f for f in e["flags"])


def test_evaluation_groups_and_insights(conn):
    portfolio.create_profile(conn, "P", 100_000, "tr", "bestpreis")
    good = {"grund": "Signal der App", "gefuehl": "ruhig", "plan": "ja"}
    bad = {"grund": "Bauchgefühl", "gefuehl": "aufgeregt / FOMO", "plan": "nein"}
    for i, (b, s) in enumerate([(100, 110), (100, 108), (100, 97), (100, 112)]):
        _trip(conn, f"G{i}.DE", b, s, kauf=good, setup="momentum_trend",
              verkauf={"grund": "Ziel erreicht" if s > b else "Stop erreicht"})
    for i, (b, s) in enumerate([(100, 92), (100, 95), (100, 103)]):
        _trip(conn, f"B{i}.DE", b, s, kauf=bad, off="2026-03-20",
              verkauf={"grund": "Angst / Nervosität"})
    # offene Position zählt nicht
    portfolio.buy(conn, "P", "OPEN.DE", 1, 100, stop=90, journal=good)

    pl = tradejournal.payload(conn, "P")
    s = pl["summary"]
    assert s["n"] == 7 and s["wins"] == 4
    groups = {g["key"]: {r["name"]: r for r in g["rows"]} for g in pl["groups"]}
    assert groups["kauf_grund"]["Signal der App"]["n"] == 4
    assert groups["kauf_grund"]["Bauchgefühl"]["avg_pct"] < 0 < groups["kauf_grund"]["Signal der App"]["avg_pct"]
    assert groups["signal"]["Momentum-Trend"]["n"] == 4 and groups["signal"]["ohne Signal"]["n"] == 3
    assert groups["regel"]["mit Abweichung"]["n"] == 3 and groups["regel"]["ohne Abweichung"]["n"] == 4
    text = " ".join(pl["insights"])
    assert "Ohne Regel-Abweichung" in text and "Bauchgefühl" in text
    # Verlierer (Bauchgefühl-Trades, länger gehalten) vs. Gewinner: Haltedauer-Muster erkannt
    assert s["avg_days_loss"] > s["avg_days_win"]
    assert pl["missing"] == 0
    assert len(pl["entries"]) == 15


def test_fees_counted_before_tax(conn):
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    _trip(conn, "X.DE", 100, 100)   # gleicher Kurs: Verlust nur durch Gebühren
    t = tradejournal.round_trips(conn, "P")[0]
    assert t["pnl"] < 0 and not t["win"]
    assert t["kauf_grund"] == tradejournal.OHNE


def test_web_buy_sell_with_journal_and_note(home):
    import threading
    from http.server import ThreadingHTTPServer

    from find_stocks import db
    from find_stocks.web import server
    from tests.test_integration import seed_universe
    from tests.test_web import _get, _post

    conn = db.connect()
    seed_universe(conn)
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        px = conn.execute("SELECT close FROM prices WHERE ticker='T05.DE' ORDER BY date DESC LIMIT 1").fetchone()[0]
        pos = _post(port, "/api/buy", {"profil": "P", "ticker": "T05.DE", "shares": 1, "price": px, "stop": px * 0.9,
                                       "horizon": "swing", "setup": "pullback", "confirm": True,
                                       "journal": {"grund": "Signal der App", "gefuehl": "ruhig", "notiz": "These", "plan": "ja"}})
        ps = _get(port, "/api/positions?profil=P")
        assert ps[0]["journal"]["notiz"] == "These"
        res = _post(port, "/api/sell", {"profil": "P", "ticker": "T05.DE", "price": px * 1.1, "empfehlung": "halten",
                                        "journal": {"grund": "Gewinn sichern", "gefuehl": "ungeduldig", "notiz": "", "plan": "nein"}})
        tj = _get(port, "/api/tradejournal?profil=P")
        assert tj["summary"]["n"] == 1 and tj["summary"]["wins"] == 1
        sell = next(e for e in tj["entries"] if e["id"] == res["trade_id"])
        assert sell["plan"] == 0 and any("Regeln ausgelöst" in f for f in sell["flags"])
        e = _post(port, "/api/tradejournal/note", {"profil": "P", "trade_id": pos["trade_id"], "grund": "Eigene Analyse",
                                                   "gefuehl": "ruhig", "notiz": "geändert", "plan": "ja"})
        assert e["grund"] == "Eigene Analyse" and e["notiz"] == "geändert"
    finally:
        httpd.shutdown()
        conn.close()


def test_app_lists_match_server():
    from pathlib import Path
    js = (Path(tradejournal.__file__).parent / "web" / "static" / "app.js").read_text()
    for x in tradejournal.KAUF_GRUENDE + tradejournal.VERKAUF_GRUENDE + tradejournal.GEFUEHLE:
        assert f'"{x}"' in js, x


def test_cli_tagebuch(conn, capsys):
    from find_stocks import cli
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    res = _trip(conn, "SAP.DE", 100, 110, kauf={"grund": "Eigene Analyse"})
    args = cli.build_parser().parse_args(["tagebuch", "--profil", "P", "--trade", str(res["trade_id"]),
                                          "--notiz", "Ziel erreicht, sauber"])
    cli.cmd_tagebuch(args, conn)
    assert tradejournal.entry(conn, res["trade_id"])["notiz"] == "Ziel erreicht, sauber"
    args = cli.build_parser().parse_args(["tagebuch", "--profil", "P"])
    cli.cmd_tagebuch(args, conn)
    assert "Trade-Journal" in capsys.readouterr().out
