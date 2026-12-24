"""Yahoo-Antworten für Tests: gleiche Form wie die echten (Dezember 2026), Zahlen erfunden, ohne Netz."""
from datetime import datetime, timedelta, timezone


def epoche(iso: str) -> int:
    return int(datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp())


def _w(v):
    return {} if v is None else {"raw": v, "fmt": str(v)}


def quote_summary(ticker, *, waehrung="USD", bericht="USD", quartale=None, trend=None, folgejahr=None, **modul):
    """quartale: [(Quartalsende, gemeldet am (ISO mit Uhrzeit), Ist, Schätzung)], trend: Felder der Zeile 0y,
    folgejahr: (Jahresende, Schätzung heute, vor 90 Tagen) der Zeile +1y."""
    if quartale is None:
        quartale = [("2026-06-30", "2026-07-22T20:05", 1.0, 1.0), ("2026-09-30", "2026-10-21T20:05", 2.2, 2.0)]
    t = {"heute": 4.4, "vor_30": 4.2, "vor_90": 4.0, "ende": "2026-12-31", "hoch": 5, "runter": 1, **(trend or {})}
    res = {
        "price": {"symbol": ticker, "currency": waehrung},
        "financialData": {"financialCurrency": bericht, "maxAge": 86400},
        "earnings": {"earningsChart": {"quarterly": [
            {"date": "x", "actual": ist, "estimate": est, "surprisePct": "1.0", "periodEndDate": epoche(ende),
             **({"reportedDate": epoche(gemeldet)} if gemeldet else {})} for ende, gemeldet, ist, est in quartale]}},
        "earningsTrend": {"trend": [
            {"period": "0q", "endDate": "2026-12-31", "epsTrend": {"current": _w(9.9), "90daysAgo": _w(1.1)}},
            {"period": "0y", "endDate": t["ende"],
             "epsTrend": {"current": _w(t["heute"]), "30daysAgo": _w(t["vor_30"]), "90daysAgo": _w(t["vor_90"]),
                          "epsTrendCurrency": bericht},
             "epsRevisions": {"upLast30days": _w(t["hoch"]), "downLast30days": _w(t["runter"])}},
            *([{"period": "+1y", "endDate": folgejahr[0], "epsTrend": {"current": _w(folgejahr[1]), "90daysAgo": _w(folgejahr[2])}}]
              if folgejahr else [])]},
        **modul,
    }
    return {"quoteSummary": {"result": [res], "error": None}}


def zeitreihe(ticker, werte=(("2025-06-30", 1.0e9), ("2026-09-30", 2.5e9)), waehrung="USD"):
    return {"timeseries": {"result": [{
        "meta": {"symbol": [ticker], "type": ["trailingFreeCashFlow"]}, "timestamp": [],
        "trailingFreeCashFlow": [None] + [{"asOfDate": d, "periodType": "TTM", "currencyCode": waehrung,
                                           "reportedValue": _w(v)} for d, v in werte]}], "error": None}}


class Quelle:
    """Ersatz für `ertragsdaten.yahoo`. antworten: (ticker, teil) -> JSON oder Exception; sonst Standardantwort."""

    def __init__(self, antworten=None):
        self.antworten = dict(antworten or {})
        self.rufe = []

    def __call__(self, ticker, teil):
        self.rufe.append((ticker, teil))
        a = self.antworten.get((ticker, teil))
        if isinstance(a, Exception):
            raise a
        if a is not None:
            return a
        return quote_summary(ticker) if teil == "schaetzungen" else zeitreihe(ticker)


class HttpFehler(Exception):
    """Wie requests/curl_cffi: der Status steht in exc.response.status_code."""

    def __init__(self, code):
        super().__init__(f"HTTP Error {code}")
        self.response = type("R", (), {"status_code": code})()


class YFRateLimitError(Exception):
    pass


JETZT = datetime(2026, 12, 23, 18, 0, tzinfo=timezone.utc)
SPAETER = JETZT + timedelta(minutes=31)
