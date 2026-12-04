from find_stocks import fees, rules


def _pos(i, tk, stop=None, entry_date="2026-12-01"):
    return {"id": i, "ticker": tk, "stop": stop, "entry_date": entry_date, "instrument": "aktie", "side": "long"}


def test_roles(home):
    fm = fees.model("tr", "bestpreis")
    assert rules.dust_limit_eur(fm) == 10.0          # 1 € Gebühr / 10 %
    assert rules.classify(_pos(1, "3GOL.MI"), "WisdomTree Gold 3x Daily Leveraged", 1.12, fm).role == "restposten"
    lev = rules.classify(_pos(2, "3GOL.MI", entry_date="2026-01-01"), "WisdomTree Gold 3x Daily Leveraged", 300, fm)
    assert lev.role == "hebel" and any("Kein Stop" in n for n in lev.notes) and any("Verkauf prüfen" in n for n in lev.notes)
    assert rules.classify(_pos(3, "EUNL.DE"), "iShares Core MSCI World UCITS ETF", 589, fm).role == "kern"
    assert rules.classify(_pos(4, "CSX"), "CSX Corporation", 200, fm).role == "ohne_stop"
    assert rules.classify(_pos(5, "CSX", stop=46.0), "CSX Corporation", 200, fm).role == "trade"
    assert not rules.is_leveraged("BULL", "Webull Corp")
    assert not rules.is_leveraged("LEVI", "Levi Strauss & Co.")


def test_split_trading_equity(home):
    fm = fees.model("tr", "bestpreis")
    pos = [_pos(1, "EUNL.DE"), _pos(2, "3GOL.MI"), _pos(3, "CSX", stop=46.0)]
    names = {"EUNL.DE": "iShares Core MSCI World UCITS ETF", "3GOL.MI": "WisdomTree Gold 3x Daily Leveraged",
             "CSX": "CSX Corporation"}
    sp = rules.split(pos, {1: 589.0, 2: 1.12, 3: 200.0}, names, fm)
    assert [p["ticker"] for p in sp.trading] == ["CSX"]
    assert sp.core_eur == 589.0 and sp.dust_eur == 1.12
    assert sp.trading_equity(1071.0) == 1271.0
    assert rules.core_hint(589.0, 1661.0) is not None
    assert rules.core_hint(1400.0, 1661.0) is None
