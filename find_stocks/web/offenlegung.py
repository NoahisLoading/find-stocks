"""Offenlegung zu den Signalen: Ersteller, Methode, Stand und eigene Bestände (Interessenkonflikte).

Die Signale sind für alle gleich und damit keine Anlageberatung, aber womöglich Anlageempfehlungen im Sinne von
Art. 20 MAR. Dazu gehören Angaben, wer sie erstellt, wie sie entstehen, von wann sie sind und ob der Ersteller
die Aktie selbst hält. Welche Profile als Bestand des Erstellers zählen, steht in settings.yaml (offenlegung).
"""
from __future__ import annotations

import sqlite3

from .. import config

METHODE = ("Jedes Signal ist das Ergebnis fester, offengelegter Regeln (Composite-Rang aus Momentum 35 %, "
           "Qualität 25 %, Nähe zum 52-Wochen-Hoch 15 %, niedriger Schwankung 15 %, Value 10 % und Sektor-Trend 10 %; "
           "Kurs über der 200-Tage-Linie; Stop als Vielfaches der ATR). Qualität und Value sind im Backtest nicht "
           "getestet, weil die Fundamentaldaten nicht zeitpunktgenau vorliegen. Die Signalregeln wurden an Kursdaten "
           "ab 12/2006 getestet, die Bewertung gegen den Welt-ETF ab 2012 (nur der ETF-Kern ab 2004), überwiegend "
           "mit heutigen Indexlisten, das macht das Ergebnis zu gut. Ergebnisse und Grenzen stehen unter "
           "Aktien-Ideen › Regeltests. Die Liste ist für alle Nutzer gleich und berücksichtigt weder Depot noch Vermögen. "
           "Sie ist keine persönliche Empfehlung. Vergangene Ergebnisse sagen nichts Sicheres über die Zukunft.")


def _cfg() -> dict:
    return config.settings().get("offenlegung") or {}


def ersteller() -> str:
    return str(_cfg().get("ersteller") or "Betreiber dieser App")


def _profile() -> list[str]:
    return [str(n).strip() for n in (_cfg().get("profile") or []) if str(n).strip()]


def _multi() -> bool:
    import os
    return os.environ.get("FIND_STOCKS_MODE", "single") != "single"


def _konto(conn: sqlite3.Connection) -> str | None:
    """Server: Konto des Erstellers (offenlegung.konto, Kunden-Nummer oder E-Mail). Ohne Angabe keine Bestände."""
    k = str(_cfg().get("konto") or "").strip()
    if not k or "@" not in k:
        return k or None
    r = conn.execute("SELECT id FROM users WHERE email=?", (k.lower(),)).fetchone()
    return r[0] if r else None


def eingerichtet() -> bool:
    return bool(_profile()) and (not _multi() or bool(str(_cfg().get("konto") or "").strip()))


def _held(conn: sqlite3.Connection, names: list[str]) -> set[str]:
    # verwaltete Papier-Profile (autopilot) sind kein Bestand des Erstellers
    sql = ("SELECT DISTINCT p.ticker FROM positions p JOIN profiles f ON f.name = p.profile "
           f"WHERE p.open=1 AND COALESCE(f.autopilot, 0)=0 AND p.profile IN ({','.join('?' * len(names))})")
    return {r[0] for r in conn.execute(sql, names)}


def eigenbestand(conn: sqlite3.Connection) -> set[str]:
    """Tickers, die der Ersteller in einem seiner ausdrücklich eingetragenen Profile (offenlegung.profile) offen hält.
    Leere Liste = keine Angabe. Auf dem Server nie aus den Profilen des anfragenden Kunden, sondern nur aus dem
    Konto des Erstellers (offenlegung.konto)."""
    names = _profile()
    if not names:
        return set()
    if not _multi():
        return _held(conn, names)
    if not str(_cfg().get("konto") or "").strip():
        return set()
    from .. import db
    konto = _konto(conn)
    if not konto:
        return set()
    token = db.CURRENT_USER.set(konto)
    try:
        c = db.connect()
        try:
            return _held(c, names)
        finally:
            c.close()
    finally:
        db.CURRENT_USER.reset(token)


def payload(conn: sqlite3.Connection, scan_time: str | None) -> dict:
    text = ("Hält der Ersteller eine Aktie aus der Liste selbst, steht das beim Signal." if eingerichtet() else
            "Eigene Bestände des Erstellers: nicht eingerichtet. Beim Signal steht deshalb kein Hinweis dazu.")
    return {"ersteller": ersteller(), "methode": METHODE, "stand": scan_time, "konflikte_text": text}
