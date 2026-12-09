from datetime import date

from find_stocks import analystendepot as ad


def _rep(rendite=20.0, etf=10.0, vorsprung=2.0, alpha=1.0, dd=-15.0, etf_dd=-10.0, n=40):
    return {"je_trade": {"trades": n, "avg_vorsprung_pct": vorsprung},
            "depot": {"rendite_pct": rendite, "etf_rendite_pct": etf, "rueckgang_pct": dd, "etf_rueckgang_pct": etf_dd},
            "alpha_markt": {"avg_pct": alpha}}


def test_too_early_before_check_or_few_trades():
    assert ad.urteil(_rep(), date(2027, 6, 1))["stufe"] == "zu früh"
    assert ad.urteil(_rep(n=10), date(2027, 12, 8))["stufe"] == "zu früh"


def test_holds_only_if_all_four_points():
    assert ad.urteil(_rep(), date(2027, 12, 8))["stufe"] == "hält"
    assert ad.urteil(_rep(rendite=5.0), date(2027, 12, 8))["stufe"] == "hält nicht"
    assert ad.urteil(_rep(alpha=-0.5), date(2027, 12, 8))["stufe"] == "hält nicht"
    assert ad.urteil(_rep(dd=-25.0), date(2027, 12, 8))["stufe"] == "hält nicht"


def test_empty_db_report(tmp_path):
    import sqlite3
    conn = sqlite3.connect(tmp_path / "x.db")
    ad._schema(conn)
    assert ad.gespeichert(conn) is None
    assert ad._rows(conn) == []
