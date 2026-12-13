"""Lasttest für den Server (Mehrbenutzer-Umbau, Phase I): viele angemeldete Kunden rufen gleichzeitig ab.

Ziel aus dem Plan: 300 gleichzeitige Kunden, 95 % der Antworten unter 500 ms.

1) Test-Datenbank füllen (als Besitzer-Rolle, NIE gegen die echte Datenbank):
     FIND_STOCKS_DATABASE_URL="…owner…" python werkzeuge/lasttest.py vorbereiten --testdatenbank --kunden 300
   Ohne --testdatenbank (oder FIND_STOCKS_LASTTEST=1) schreibt das Werkzeug nichts.
   legt einen synthetischen Markt, 300 Konten mit je einem Depot und zwei Positionen an und schreibt die
   Sitzungs-Cookies nach lasttest-sitzungen.json.
2) App starten (als App-Rolle, FIND_STOCKS_MODE=multi, FIND_STOCKS_COOKIE_SECURE=0), dann:
     python werkzeuge/lasttest.py laufen --url http://127.0.0.1:8000 --dauer 60
   Jeder Kunde ruft im Wechsel Übersicht, Depot, Steuer, Dividenden, Rendite ab und wartet dazwischen 1–3 s
   (wie ein Mensch). Ausgabe: Antwortzeiten (Median, 95 %, 99 %) je Endpunkt, Fehler, Anfragen je Sekunde.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import sys
import time
from pathlib import Path

PFADE = ["/api/overview", "/api/positions", "/api/tax", "/api/dividends", "/api/rendite"]
SITZUNGEN = Path("lasttest-sitzungen.json")


def vorbereiten(kunden: int) -> None:
    import numpy as np
    import pandas as pd

    from find_stocks import data, db, konten, mandanten, portfolio
    conn = db.connect()
    if not db.database_url():
        sys.exit("Nur gegen eine Postgres-Test-Datenbank (FIND_STOCKS_DATABASE_URL).")
    konten.ensure(conn)
    days = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=700)
    rng = np.random.default_rng(7)
    tickers = []
    for i in range(40):
        tk = f"L{i:02d}.DE"
        tickers.append(tk)
        conn.execute("INSERT INTO securities VALUES (?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                     (tk, f"Last {i}", "de", "EUR", "Tech", "dax", "2026-01-01"))
        close = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.015, len(days))))
        df = pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close,
                           "Volume": 1e6}, index=days)
        data.store_prices(conn, tk, df)
    for tk in ("^GDAXI", "SPY"):
        close = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.009, len(days))))
        data.store_prices(conn, tk, pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close,
                                                  "Volume": 1e6}, index=days))
    conn.commit()
    out = []
    for n in range(kunden):
        uid, _ = konten.get_or_create_user(conn, f"last{n:04d}@example.invalid")
        sid, csrf = konten.create_session(conn, uid, "lasttest")
        with mandanten.as_customer(conn, uid):
            if not portfolio.list_profiles(conn):
                portfolio.create_profile(conn, "Depot", 10_000, "tr", "bestpreis")
                for tk in random.Random(n).sample(tickers, 2):
                    portfolio.buy(conn, "Depot", tk, 5, 100.0, stop=80.0)
                conn.commit()
        out.append({"sid": sid, "csrf": csrf})
    SITZUNGEN.write_text(json.dumps(out))
    print(f"{kunden} Kunden angelegt, Sitzungen in {SITZUNGEN}")


async def _kunde(client, url, sid, ende, zeiten, fehler):
    import httpx
    rnd = random.Random(sid)
    await asyncio.sleep(rnd.uniform(0, 3))   # nicht alle in derselben Millisekunde
    while time.monotonic() < ende:
        pfad = rnd.choice(PFADE)
        t0 = time.perf_counter()
        try:
            r = await client.get(f"{url}{pfad}?profil=Depot", cookies={"sid": sid}, timeout=30)
            dt = (time.perf_counter() - t0) * 1000
            zeiten.setdefault(pfad, []).append(dt)
            if r.status_code != 200:
                fehler.append(f"{pfad} {r.status_code}")
        except httpx.HTTPError as exc:
            fehler.append(f"{pfad} {type(exc).__name__}")
        await asyncio.sleep(rnd.uniform(1, 3))


async def laufen(url: str, dauer: int, gleichzeitig: int | None = None) -> int:
    import httpx
    sitzungen = json.loads(SITZUNGEN.read_text())[:gleichzeitig]   # None = alle vorbereiteten Kunden
    zeiten: dict[str, list[float]] = {}
    fehler: list[str] = []
    ende = time.monotonic() + dauer
    limits = httpx.Limits(max_connections=len(sitzungen), max_keepalive_connections=len(sitzungen))
    async with httpx.AsyncClient(limits=limits) as client:
        await asyncio.gather(*(_kunde(client, url, s["sid"], ende, zeiten, fehler) for s in sitzungen))
    alle = sorted(t for v in zeiten.values() for t in v)

    def q(v, p):
        v = sorted(v)
        return v[min(len(v) - 1, int(len(v) * p))]
    print(f"{len(sitzungen)} Kunden, {dauer} s, {len(alle)} Anfragen ({len(alle) / dauer:.0f}/s), {len(fehler)} Fehler")
    for pfad, v in sorted(zeiten.items()):
        print(f"  {pfad:18} n={len(v):5}  Median {statistics.median(v):6.0f} ms  95 % {q(v, .95):6.0f} ms  99 % {q(v, .99):6.0f} ms")
    p95 = q(alle, .95)
    print(f"Gesamt: Median {statistics.median(alle):.0f} ms, 95 % {p95:.0f} ms -> Ziel < 500 ms "
          f"{'erreicht' if p95 < 500 else 'NICHT erreicht'}")
    if fehler:
        print("Fehler (erste 5):", fehler[:5])
    return 0 if p95 < 500 and not fehler else 1


def freigegeben(flag: bool) -> bool:
    import os
    return bool(flag) or os.environ.get("FIND_STOCKS_LASTTEST") == "1"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("vorbereiten")
    v.add_argument("--kunden", type=int, default=300)
    v.add_argument("--testdatenbank", action="store_true",
                   help="ausdrücklich bestätigen, dass FIND_STOCKS_DATABASE_URL eine Test-Datenbank ist")
    lauf = sub.add_parser("laufen")
    lauf.add_argument("--url", default="http://127.0.0.1:8000")
    lauf.add_argument("--dauer", type=int, default=60)
    lauf.add_argument("--gleichzeitig", type=int, help="nur so viele Kunden gleichzeitig klicken lassen")
    a = ap.parse_args()
    if a.cmd == "vorbereiten":
        if not freigegeben(a.testdatenbank):
            print("Schreibt Konten und Kurse in die Datenbank. Nur gegen eine Test-Datenbank: mit --testdatenbank "
                  "oder FIND_STOCKS_LASTTEST=1 starten.", file=sys.stderr)
            return 2
        vorbereiten(a.kunden)
        return 0
    return asyncio.run(laufen(a.url.rstrip("/"), a.dauer, a.gleichzeitig))


if __name__ == "__main__":
    sys.exit(main())
