from find_stocks import scanner


def _chk(tk, role="trade", side="long"):
    return scanner.PositionCheck({"ticker": tk, "side": side}, 1.0, 1.0, 0.0, [], [], None, role)


def test_cluster_warning_same_sector(monkeypatch):
    sec = {"CSX": "Industrials", "IEX": "Industrials", "NDSN": "Industrials", "AAPL": "Technology"}
    monkeypatch.setattr(scanner.sectors, "load", lambda conn: {t: {"sector": s} for t, s in sec.items()})
    monkeypatch.setattr(scanner.universe, "ensure_security", lambda conn, t: {"ticker": t})
    checks = [_chk("CSX"), _chk("IEX"), _chk("NDSN"), _chk("AAPL"), _chk("XX", role="restposten")]
    scanner.add_cluster_warnings(None, checks)
    for c in checks[:3]:
        assert len(c.warnings) == 1 and c.warnings[0].startswith(scanner.CLUSTER_PREFIX)
        assert "3 Positionen in Industrie" in c.warnings[0]
    assert checks[3].warnings == [] and checks[4].warnings == []
