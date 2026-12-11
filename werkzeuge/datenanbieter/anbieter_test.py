#!/usr/bin/env python3
"""Test der Kursdaten-Anbieter Twelve Data und Eulerpool auf dem eigenen Universum von find-stocks.

Eigenständiges Skript, ändert nichts an der App und schreibt nicht in die Datenbank (nur lesend geöffnet).
Braucht nur die Python-Standardbibliothek.

Schlüssel (kostenlose Konten reichen für den ersten Lauf):
    ~/.find_stocks/twelvedata_api_key   oder Umgebungsvariable TWELVEDATA_API_KEY
    ~/.find_stocks/eulerpool_api_key    oder Umgebungsvariable EULERPOOL_API_KEY
Ohne Twelve-Data-Schlüssel wird nur die Symbol-Abdeckung mit dem Demo-Schlüssel geprüft.

Aufruf:
    python3 anbieter_test.py                 # alles, Stichprobe 40 Werte je Markt für den Kursvergleich
    python3 anbieter_test.py --stichprobe 0  # Kursvergleich für alle Werte (Eulerpool: ca. 1 Anfrage je Wert)
    python3 anbieter_test.py --nur eulerpool

Ergebnis: Ordner ergebnis/ neben dem Skript (oder --aus), je Anbieter eine CSV je Wert und eine Zusammenfassung.

Was gemessen wird, je Markt (Börsen-Endung wie bei Yahoo):
  Abdeckung   Anteil der Werte, die der Anbieter kennt (Twelve Data: Symbolliste je Börse, Eulerpool: Kursabruf)
  Kurse       Schlusskurse der letzten ~250 Handelstage gegen die Yahoo-Kurse in find_stocks.db:
              gemeinsame Tage, Median-Abweichung in %, Anteil Tage > 1 % daneben, fehlende Tage,
              Verdacht auf falsche Währung/Börse (Kursverhältnis dauerhaft weit weg von 1),
              Verdacht auf Split-Fehler (Verhältnis springt im Zeitraum).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import sqlite3
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HOME = Path(os.environ.get("FIND_STOCKS_HOME", Path.home() / ".find_stocks"))

# Yahoo-Endung -> ISO-MIC der Börse (Twelve Data nimmt mic_code)
SUFFIX_MIC = {
    "": "US", ".DE": "XETR", ".F": "XFRA", ".PA": "XPAR", ".AS": "XAMS", ".BR": "XBRU", ".LS": "XLIS",
    ".MI": "XMIL", ".MC": "XMAD", ".HE": "XHEL", ".ST": "XSTO", ".CO": "XCSE", ".OL": "XOSL",
    ".L": "XLON", ".SW": "XSWX", ".VI": "XWBO", ".IR": "XDUB", ".T": "XJPX", ".AX": "XASX", ".TO": "XTSE",
    ".HK": "XHKG", ".SI": "XSES", ".NS": "XNSE", ".KS": "XKRX", ".TW": "XTAI",
}
US_MICS = ("XNYS", "XNAS", "XNGS", "XNMS", "XNCM", "ARCX", "BATS", "XASE")


def suffix(ticker: str) -> str:
    return "." + ticker.rsplit(".", 1)[1] if "." in ticker and not ticker.startswith("^") else ""


def base_symbol(ticker: str) -> str:
    s = ticker.rsplit(".", 1)[0] if suffix(ticker) else ticker
    if ticker.endswith(".HK"):
        s = s.lstrip("0") or "0"
    return s.replace("-", ".")  # Yahoo BRK-B -> BRK.B


def norm(sym: str) -> str:
    """Kürzel vergleichbar machen: Punkt/Bindestrich/Schrägstrich weg, führende Nullen weg (HK 0005 = 5)."""
    return re.sub(r"[.\-/ ]", "", sym.upper()).lstrip("0") or "0"


def read_key(name: str, env: str) -> str | None:
    if os.environ.get(env):
        return os.environ[env].strip()
    f = HOME / name
    return f.read_text().strip() if f.exists() else None


def get_json(url: str, headers: dict | None = None, tries: int = 3):
    for i in range(tries):
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "anbieter-test/1",
                                                   **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.status, json.loads(r.read().decode() or "null")
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:300]
            if e.code == 429 and i < tries - 1:
                time.sleep(20 * (i + 1))
                continue
            return e.code, {"error": body}
        except (urllib.error.URLError, TimeoutError) as e:
            if i == tries - 1:
                return 0, {"error": str(e)}
            time.sleep(3)
    return 0, {"error": "keine Antwort"}


# ------------------------------------------------------------------ Universum und Vergleichskurse

def load_universe(conn) -> list[dict]:
    rows = conn.execute("SELECT ticker, name, market, currency, indices FROM securities ORDER BY ticker").fetchall()
    isins = {}
    f = HOME / "tr_stocks.json"
    if f.exists():
        isins = {t: v.get("isin") for t, v in json.loads(f.read_text()).get("tickers", {}).items() if v.get("isin")}
    out = []
    for t, name, market, cur, idx in rows:
        if t.startswith("^") or "=" in t:
            continue
        out.append({"ticker": t, "name": name or "", "market": market or "", "currency": cur or "",
                    "indices": idx or "", "isin": isins.get(t, ""), "suffix": suffix(t)})
    return out


def yahoo_closes(conn, ticker: str, since: str) -> dict[str, float]:
    return {d: c for d, c in conn.execute(
        "SELECT date, close FROM prices WHERE ticker=? AND date>=? AND close IS NOT NULL", (ticker, since))}


def compare(ref: dict[str, float], other: dict[str, float]) -> dict:
    """Schlusskurse vergleichen. Abweichung relativ zu Yahoo."""
    common = sorted(set(ref) & set(other))
    res = {"tage_yahoo": len(ref), "tage_anbieter": len(other), "gemeinsam": len(common),
           "fehlt_beim_anbieter": len(set(ref) - set(other)), "median_abw_pct": "", "anteil_ueber_1pct": "",
           "verhaeltnis_median": "", "verdacht": ""}
    if len(common) < 5:
        res["verdacht"] = "zu wenig gemeinsame Tage"
        return res
    ratios = [other[d] / ref[d] for d in common if ref[d] > 0 and other[d] > 0]
    if not ratios:
        return res
    devs = [abs(r - 1) * 100 for r in ratios]
    med_ratio = statistics.median(ratios)
    res["median_abw_pct"] = round(statistics.median(devs), 3)
    res["anteil_ueber_1pct"] = round(sum(d > 1 for d in devs) / len(devs), 3)
    res["verhaeltnis_median"] = round(med_ratio, 4)
    notes = []
    if abs(med_ratio - 1) > 0.05:
        notes.append("andere Währung/Börse oder Einheit (Pence?)")
    first, last = statistics.median(ratios[:20]), statistics.median(ratios[-20:])
    if first > 0 and abs(last / first - 1) > 0.3:
        notes.append("Verhältnis springt (Split/Bereinigung?)")
    res["verdacht"] = "; ".join(notes)
    return res


# ------------------------------------------------------------------ Twelve Data

TD = "https://api.twelvedata.com"


def td_symbol_lists(key: str, mics: set[str], log) -> dict[str, set[str]]:
    """Symbolliste je Börse (Referenzdaten, kosten keine oder kaum Credits)."""
    out = {}
    for mic in sorted(mics):
        targets = US_MICS if mic == "US" else (mic,)
        syms: set[str] = set()
        for m in targets:
            st, js = get_json(f"{TD}/stocks?mic_code={m}&apikey={urllib.parse.quote(key)}")
            data = js.get("data") if isinstance(js, dict) else None
            if data is None:
                log(f"  Twelve Data /stocks {m}: HTTP {st} {str(js)[:160]}")
                continue
            syms |= {norm(d.get("symbol", "")) for d in data}
            time.sleep(1)
        out[mic] = syms
        if not syms:
            log(f"  Achtung: {mic} liefert keine Symbole, Börsenkürzel prüfen")
        log(f"  Twelve Data Symbolliste {mic}: {len(syms)} Werte")
    return out


def td_closes(key: str, ticker: str, mic: str, days: int) -> tuple[dict[str, float], str]:
    sym = base_symbol(ticker)
    q = {"symbol": sym, "interval": "1day", "outputsize": str(days), "apikey": key, "order": "asc"}
    if mic != "US":
        q["mic_code"] = mic
    st, js = get_json(f"{TD}/time_series?" + urllib.parse.urlencode(q))
    if not isinstance(js, dict) or js.get("status") == "error" or "values" not in js:
        msg = js.get("message", "") if isinstance(js, dict) else ""
        return {}, f"HTTP {st}: {msg or str(js)[:160]}"
    return {v["datetime"][:10]: float(v["close"]) for v in js["values"] if v.get("close")}, \
        js.get("meta", {}).get("currency", "")


# ------------------------------------------------------------------ Eulerpool

EP = "https://api.eulerpool.com/api/1"


def ep_get(key: str, path: str):
    st, js = get_json(f"{EP}{path}", headers={"Authorization": f"Bearer {key}"})
    if st == 401:  # manche Konten nehmen den Schlüssel nur als Parameter
        sep = "&" if "?" in path else "?"
        st, js = get_json(f"{EP}{path}{sep}token={urllib.parse.quote(key)}")
    return st, js


def ep_closes(key: str, ident: str) -> tuple[dict[str, float], str]:
    st, js = ep_get(key, f"/equity/candles/{urllib.parse.quote(ident)}?range=1y")
    if st != 200 or not isinstance(js, list):
        return {}, f"HTTP {st}: {str(js)[:160]}"
    out = {}
    for c in js:
        ts, close = c.get("timestamp"), c.get("close")
        if ts and close:
            out[datetime.fromtimestamp(ts / 1000, tz=timezone.utc).date().isoformat()] = float(close)
    return out, ""


# ------------------------------------------------------------------ Ablauf

def summarize(rows: list[dict], provider: str) -> list[dict]:
    by = defaultdict(list)
    for r in rows:
        by[r["suffix"] or "US"].append(r)
    out = []
    for suf, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        bekannt = [r for r in rs if r.get("bekannt") == "ja"]
        gepr = [r for r in rs if r.get("median_abw_pct") not in ("", None)]
        out.append({
            "anbieter": provider, "markt": suf, "werte": len(rs),
            "abdeckung_pct": round(100 * len(bekannt) / len(rs), 1) if rs else 0,
            "kurse_geprueft": len(gepr),
            "median_abw_pct": round(statistics.median([r["median_abw_pct"] for r in gepr]), 3) if gepr else "",
            "werte_mit_verdacht": sum(1 for r in gepr if r.get("verdacht")),
            "fehlende_tage_median": statistics.median([r["fehlt_beim_anbieter"] for r in gepr]) if gepr else "",
        })
    return out


def write_csv(path: Path, rows: list[dict]):
    if not rows:
        return
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys, delimiter=";")
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nur", choices=["twelvedata", "eulerpool"])
    ap.add_argument("--stichprobe", type=int, default=40, help="Werte je Markt für den Kursvergleich, 0 = alle")
    ap.add_argument("--tage", type=int, default=250)
    ap.add_argument("--aus", default=str(Path(__file__).parent / "ergebnis"))
    ap.add_argument("--db", default=str(HOME / "find_stocks.db"))
    a = ap.parse_args()
    out = Path(a.aus)
    out.mkdir(parents=True, exist_ok=True)
    logf = (out / "protokoll.txt").open("w", encoding="utf-8")

    def log(msg):
        print(msg)
        logf.write(msg + "\n")
        logf.flush()

    conn = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    uni = load_universe(conn)
    since = (date.today() - timedelta(days=int(a.tage * 1.5))).isoformat()
    log(f"Universum: {len(uni)} Werte, {sum(1 for u in uni if u['isin'])} mit ISIN aus der TR-Liste. Vergleich ab {since}.")
    random.seed(7)
    by_suf = defaultdict(list)
    for u in uni:
        by_suf[u["suffix"]].append(u)
    sample = set()
    for suf, us in by_suf.items():
        pick = us if a.stichprobe == 0 else random.sample(us, min(a.stichprobe, len(us)))
        sample |= {u["ticker"] for u in pick}
    summary = []

    # Twelve Data
    if a.nur in (None, "twelvedata"):
        key = read_key("twelvedata_api_key", "TWELVEDATA_API_KEY")
        log(f"\nTwelve Data ({'eigener Schlüssel' if key else 'Demo-Schlüssel, nur Abdeckung'})")
        lists = td_symbol_lists(key or "demo", {SUFFIX_MIC.get(s, "?") for s in by_suf} - {"?"}, log)
        rows, last = [], 0.0
        for u in uni:
            mic = SUFFIX_MIC.get(u["suffix"], "?")
            r = {**u, "mic": mic, "bekannt": "ja" if norm(base_symbol(u["ticker"])) in lists.get(mic, set()) else "nein"}
            if key and u["ticker"] in sample and r["bekannt"] == "ja":
                time.sleep(max(0.0, 8.0 - (time.time() - last)))  # Basic: 8 Anfragen/Minute
                last = time.time()
                closes, info = td_closes(key, u["ticker"], mic, a.tage)
                r["anbieter_waehrung_oder_fehler"] = info
                r.update(compare(yahoo_closes(conn, u["ticker"], since), closes))
            rows.append(r)
        write_csv(out / "twelvedata_je_wert.csv", rows)
        summary += summarize(rows, "Twelve Data")
        log("  fertig")

    # Eulerpool
    if a.nur in (None, "eulerpool"):
        key = read_key("eulerpool_api_key", "EULERPOOL_API_KEY")
        if not key:
            log("\nEulerpool: kein Schlüssel (~/.find_stocks/eulerpool_api_key), übersprungen")
        else:
            log("\nEulerpool")
            rows = []
            for i, u in enumerate(uni):
                r = {**u}
                if u["ticker"] in sample:
                    ident = u["isin"] or base_symbol(u["ticker"])
                    closes, err = ep_closes(key, ident)
                    r["abfrage_mit"] = "ISIN" if u["isin"] else "Kürzel"
                    r["bekannt"] = "ja" if closes else "nein"
                    r["fehler"] = err
                    if closes:
                        r.update(compare(yahoo_closes(conn, u["ticker"], since), closes))
                    time.sleep(0.4)
                    if i % 100 == 0:
                        log(f"  {i}/{len(uni)}")
                    rows.append(r)
            write_csv(out / "eulerpool_je_wert.csv", rows)
            summary += summarize(rows, "Eulerpool (Stichprobe)")
            log("  fertig")

    write_csv(out / "zusammenfassung.csv", summary)
    log("\nZusammenfassung je Markt:")
    for s in summary:
        log("  " + " | ".join(f"{k}={v}" for k, v in s.items()))
    log(f"\nDateien in {out}")


if __name__ == "__main__":
    sys.exit(main())
