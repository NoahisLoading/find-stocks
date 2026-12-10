"""Runde 27 (Insider-Käufe, SEC Form 4) und Runde 28 (Superinvestoren nachkaufen, SEC 13F).
Vorab-Karten in docs/experimente.md.

Laden (braucht Netz und die SEC-Kontaktadresse in ~/.find_stocks/sec_user_agent, also auf dem Mac):
    python -m find_stocks.runde27 laden-insider --ordner DATEN
    python -m find_stocks.runde27 laden-13f --ordner DATEN
Rechnen (auf einer DB-Kopie mit Kursen und S&P-500-Historie):
    python -m find_stocks.runde27 rechnen --db KOPIE.db --ordner DATEN [--aus ERGEBNIS] [--laeufe 200]
"""
from __future__ import annotations

import argparse
import io
import json
import math
import re
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from . import edgar, fees, research, runde4, survivorship
from .backtest import TradeResult

INSIDER_PAGE = "https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets"
F13_PAGE = "https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets"
SEC = "https://www.sec.gov"
POSITION_EUR = 530.0
HALTE_TAGE = 126              # rund 6 Monate
HALTE_TAGE_LANG = 252         # rund 12 Monate
PERIODS = [("2012-01-01", None), ("2012-01-01", "2019-01-01"), ("2019-01-01", None)]
MARKTE = ["us", "us_mid", "us_small"]

# Superinvestoren (Runde 28): Namensmuster der meldenden Firma im 13F. Auswahl = bekannte, konzentrierte
# Value-Investoren wie auf Dataroma. Achtung: Die Liste ist heute bekannt, weil diese Leute gut waren (Verzerrung
# zugunsten der Regel).
MANAGER = {
    "Berkshire Hathaway": r"^BERKSHIRE HATHAWAY INC",
    "Pershing Square": r"^PERSHING SQUARE CAPITAL",
    "Baupost": r"^BAUPOST GROUP",
    "Appaloosa": r"^APPALOOSA",
    "Greenlight": r"^GREENLIGHT CAPITAL",
    "Akre": r"^AKRE CAPITAL",
    "Himalaya": r"^HIMALAYA CAPITAL",
    "Third Point": r"^THIRD POINT LLC",
    "ValueAct": r"^VALUEACT",
    "Duquesne": r"^DUQUESNE FAMILY OFFICE",
    "Lone Pine": r"^LONE PINE CAPITAL",
    "Viking Global": r"^VIKING GLOBAL INVESTORS",
    "Fairholme": r"^FAIRHOLME CAPITAL",
    "Southeastern": r"^SOUTHEASTERN ASSET MANAGEMENT",
    "Tweedy Browne": r"^TWEEDY,? BROWNE",
    "Pabrai (Dalal Street)": r"^DALAL STREET",
    "Gardner Russo": r"^GARDNER RUSSO",
    "Tiger Global": r"^TIGER GLOBAL MANAGEMENT",
}


# ------------------------------------------------------------------ Laden (Mac)

def _ua() -> str:
    ua = edgar._local_ua()
    if not ua:
        raise SystemExit("SEC-Kontakt fehlt: ~/.find_stocks/sec_user_agent anlegen")
    return ua


def _links(page: str, pattern: str, ua: str) -> list[str]:
    html = edgar._get(page, ua).decode("utf-8", "ignore")
    found = sorted(set(re.findall(pattern, html)))
    return [u if u.startswith("http") else SEC + u for u in found]


def _read_tsv(z: zipfile.ZipFile, name: str, cols: list[str] | None = None) -> pd.DataFrame:
    member = next((n for n in z.namelist() if n.upper().endswith(name.upper())), None)
    if member is None:
        return pd.DataFrame()
    with z.open(member) as fh:
        df = pd.read_csv(fh, sep="\t", dtype=str, quoting=3, on_bad_lines="skip", low_memory=False)
    df.columns = [c.strip().upper() for c in df.columns]
    return df[[c for c in (cols or df.columns) if c in df.columns]]


def _date(s: pd.Series) -> pd.Series:
    out = pd.to_datetime(s, format="%d-%b-%Y", errors="coerce")
    rest = out.isna()
    if rest.any():
        out[rest] = pd.to_datetime(s[rest], errors="coerce")
    return out


def laden_insider(ordner: Path, log=print) -> Path:
    """Alle Quartals-Dateien der SEC (Form 3/4/5 ab 2006), daraus nur Käufe am Markt (Code P) von Organen."""
    ua = _ua()
    ordner.mkdir(parents=True, exist_ok=True)
    links = _links(INSIDER_PAGE, r'(?:https://www\.sec\.gov)?/files/structureddata/data/insider-transactions-data-sets/'
                                 r'[^"\']+?\.zip', ua)
    if not links:
        links = [f"{SEC}/files/structureddata/data/insider-transactions-data-sets/{y}q{q}_form345.zip"
                 for y in range(2006, 2027) for q in range(1, 5)]
    log(f"Insider: {len(links)} Dateien")
    parts = []
    for i, url in enumerate(links):
        try:
            raw = edgar._get(url, ua)
        except Exception as e:  # noqa: BLE001
            log(f"  fehlt {url.rsplit('/', 1)[-1]}: {e}")
            continue
        z = zipfile.ZipFile(io.BytesIO(raw))
        sub = _read_tsv(z, "SUBMISSION.tsv", ["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE", "ISSUERCIK",
                                              "ISSUERNAME", "ISSUERTRADINGSYMBOL"])
        own = _read_tsv(z, "REPORTINGOWNER.tsv", ["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNER_RELATIONSHIP",
                                                  "RPTOWNER_TITLE"])
        tr = _read_tsv(z, "NONDERIV_TRANS.tsv", ["ACCESSION_NUMBER", "TRANS_DATE", "TRANS_CODE", "TRANS_SHARES",
                                                 "TRANS_PRICEPERSHARE", "TRANS_ACQUIRED_DISP_CD"])
        if tr.empty or sub.empty:
            continue
        tr = tr[(tr["TRANS_CODE"] == "P") & (tr.get("TRANS_ACQUIRED_DISP_CD", "A") == "A")]
        own = own.drop_duplicates("ACCESSION_NUMBER")   # bei Gemeinschaftsmeldungen der erste Meldende
        df = tr.merge(sub, on="ACCESSION_NUMBER").merge(own, on="ACCESSION_NUMBER", how="left")
        df = df[df["DOCUMENT_TYPE"].fillna("").str.startswith("4")]
        parts.append(df)
        log(f"  {i + 1}/{len(links)} {url.rsplit('/', 1)[-1]}: {len(df)} Käufe")
        time.sleep(0.3)
    out = pd.concat(parts, ignore_index=True)
    out["FILING_DATE"] = _date(out["FILING_DATE"])
    out["TRANS_DATE"] = _date(out["TRANS_DATE"])
    for c in ("TRANS_SHARES", "TRANS_PRICEPERSHARE"):
        out[c] = pd.to_numeric(out[c], errors="coerce")
    path = ordner / "insider_kaeufe.csv.gz"
    out.to_csv(path, index=False)
    log(f"gespeichert: {path} ({len(out):,} Zeilen)")
    return path


def laden_13f(ordner: Path, log=print) -> Path:
    """13F-Quartalsdateien der SEC (ab 2013), daraus nur die Bestände der Superinvestoren."""
    ua = _ua()
    ordner.mkdir(parents=True, exist_ok=True)
    links = _links(F13_PAGE, r'(?:https://www\.sec\.gov)?/files/structureddata/data/form-13f-data-sets/[^"\']+?\.zip', ua)
    log(f"13F: {len(links)} Dateien")
    pat = re.compile("|".join(f"(?:{p})" for p in MANAGER.values()))
    parts = []
    for i, url in enumerate(links):
        try:
            raw = edgar._get(url, ua)
        except Exception as e:  # noqa: BLE001
            log(f"  fehlt {url.rsplit('/', 1)[-1]}: {e}")
            continue
        z = zipfile.ZipFile(io.BytesIO(raw))
        sub = _read_tsv(z, "SUBMISSION.tsv", ["ACCESSION_NUMBER", "FILING_DATE", "SUBMISSIONTYPE", "CIK",
                                              "PERIODOFREPORT"])
        cov = _read_tsv(z, "COVERPAGE.tsv", ["ACCESSION_NUMBER", "FILINGMANAGER_NAME", "ISAMENDMENT"])
        m = cov[cov["FILINGMANAGER_NAME"].fillna("").str.upper().str.contains(pat)]
        sub = sub[sub["ACCESSION_NUMBER"].isin(m["ACCESSION_NUMBER"]) & (sub["SUBMISSIONTYPE"] == "13F-HR")]
        if sub.empty:
            log(f"  {i + 1}/{len(links)} {url.rsplit('/', 1)[-1]}: 0")
            continue
        info = _read_tsv(z, "INFOTABLE.tsv", ["ACCESSION_NUMBER", "NAMEOFISSUER", "TITLEOFCLASS", "CUSIP", "VALUE",
                                              "SSHPRNAMT", "SSHPRNAMTTYPE", "PUTCALL"])
        info = info[info["ACCESSION_NUMBER"].isin(sub["ACCESSION_NUMBER"])]
        df = info.merge(sub, on="ACCESSION_NUMBER").merge(m, on="ACCESSION_NUMBER")
        parts.append(df)
        log(f"  {i + 1}/{len(links)} {url.rsplit('/', 1)[-1]}: {sub['ACCESSION_NUMBER'].nunique()} Meldungen")
        time.sleep(0.3)
    out = pd.concat(parts, ignore_index=True)
    out["FILING_DATE"] = _date(out["FILING_DATE"])
    out["PERIODOFREPORT"] = _date(out["PERIODOFREPORT"])
    for c in ("VALUE", "SSHPRNAMT"):
        out[c] = pd.to_numeric(out[c], errors="coerce")
    path = ordner / "superinvestoren_13f.csv.gz"
    out.to_csv(path, index=False)
    # Namen aller bei der SEC gemeldeten Firmen -> CIK -> heutiger Ticker (für die Zuordnung der 13F-Namen)
    tick = json.loads(edgar._get(edgar.TICKERS_URL, ua))
    pd.DataFrame([{"ticker": str(v["ticker"]).upper().replace(".", "-"), "cik": int(v["cik_str"]),
                   "title": v["title"]} for v in tick.values()]).to_csv(ordner / "sec_tickers.csv.gz", index=False)
    log(f"gespeichert: {path} ({len(out):,} Zeilen)")
    return path


# ------------------------------------------------------------------ Signale

def _organ(rel: pd.Series) -> pd.Series:
    r = rel.fillna("").str.lower()
    return r.str.contains("director") | r.str.contains("officer")


def _ceo_cfo(title: pd.Series) -> pd.Series:
    t = title.fillna("").str.upper()
    return t.str.contains(r"\bCEO\b|CHIEF EXECUTIVE|\bCFO\b|CHIEF FINANCIAL|PRESIDENT", regex=True)


def insider_events(df: pd.DataFrame, variante: str, gap_tage: int = 182) -> pd.DataFrame:
    """Signale (ticker, datum = Meldetag) je Variante. Höchstens ein Signal je Aktie in `gap_tage`."""
    d = df.copy()
    d["ticker"] = d["ISSUERTRADINGSYMBOL"].fillna("").str.upper().str.strip().str.replace(".", "-", regex=False)
    d = d[d["ticker"].str.fullmatch(r"[A-Z\-]{1,6}") & _organ(d["RPTOWNER_RELATIONSHIP"])]
    d["wert"] = d["TRANS_SHARES"] * d["TRANS_PRICEPERSHARE"]
    d = d[d["FILING_DATE"].notna() & d["wert"].notna()]
    if variante == "I3_chef":
        d = d[_ceo_cfo(d["RPTOWNER_TITLE"])]
    g = d.groupby(["ticker", "FILING_DATE"]).agg(wert=("wert", "sum"), personen=("RPTOWNERCIK", "nunique")).reset_index()
    if variante in ("I1_kauf", "I3_chef"):
        mind = 25_000 if variante == "I1_kauf" else 100_000
        ev = g[g["wert"] >= mind][["ticker", "FILING_DATE"]]
    elif variante == "I2_gruppe":
        rows = []
        for tk, gg in d[d["wert"] >= 10_000].groupby("ticker"):
            gg = gg.sort_values("FILING_DATE")
            dates = gg["FILING_DATE"].to_numpy()
            owners = gg["RPTOWNERCIK"].to_numpy()
            for i in range(len(gg)):
                win = (dates >= dates[i] - np.timedelta64(30, "D")) & (dates <= dates[i])
                if len(set(owners[win])) >= 3:
                    rows.append({"ticker": tk, "FILING_DATE": pd.Timestamp(dates[i])})
        ev = pd.DataFrame(rows, columns=["ticker", "FILING_DATE"])
    else:
        raise ValueError(variante)
    ev = ev.sort_values(["ticker", "FILING_DATE"])
    keep, last = [], {}
    for tk, dt in zip(ev["ticker"], ev["FILING_DATE"]):
        if tk in last and (dt - last[tk]).days < gap_tage:
            continue
        last[tk] = dt
        keep.append((tk, dt))
    return pd.DataFrame(keep, columns=["ticker", "datum"])


def holdings_by_quarter(h: pd.DataFrame, names: dict[str, str]) -> pd.DataFrame:
    """13F-Bestände je Manager und Quartal: Ticker, Gewicht, Meldetag. Nur Aktien (ohne Optionen), Namen über
    edgar.norm_name zugeordnet."""
    d = h[h["PUTCALL"].isna() | (h["PUTCALL"].fillna("") == "")].copy()
    d = d[d["SSHPRNAMTTYPE"].fillna("SH") == "SH"]
    for mgr, pat in MANAGER.items():
        d.loc[d["FILINGMANAGER_NAME"].fillna("").str.upper().str.contains(pat), "manager"] = mgr
    d = d[d["manager"].notna()]
    d["ticker"] = d["NAMEOFISSUER"].map(lambda n: names.get(edgar.norm_name(n)))
    # pro Manager und Quartal nur die erste Original-Meldung
    first = d.groupby(["manager", "PERIODOFREPORT"])["FILING_DATE"].transform("min")
    d = d[d["FILING_DATE"] == first]
    tot = d.groupby(["manager", "PERIODOFREPORT"])["VALUE"].transform("sum")
    d["gewicht"] = d["VALUE"] / tot
    d = d[d["ticker"].notna()]
    return (d.groupby(["manager", "PERIODOFREPORT", "FILING_DATE", "ticker"])["gewicht"].sum().reset_index()
            .sort_values(["manager", "PERIODOFREPORT"]))


def guru_events(q: pd.DataFrame, variante: str) -> pd.DataFrame:
    """S1: neue Position mit mindestens 1 % Gewicht. S2: Aktie, die neu bei mindestens 3 Managern gleichzeitig liegt.
    S3: die 3 größten Positionen je Manager und Meldung (bis zur nächsten Meldung halten)."""
    rows = []
    if variante in ("S1_neu", "S3_top3"):
        for mgr, g in q.groupby("manager"):
            periods = sorted(g["PERIODOFREPORT"].unique())
            prev: set = set()
            for i, p in enumerate(periods):
                cur = g[g["PERIODOFREPORT"] == p]
                fd = cur["FILING_DATE"].iloc[0]
                nxt = g[g["PERIODOFREPORT"] == periods[i + 1]]["FILING_DATE"].iloc[0] if i + 1 < len(periods) else None
                if variante == "S1_neu" and i > 0:
                    for tk, w in zip(cur["ticker"], cur["gewicht"]):
                        if tk not in prev and w >= 0.01:
                            rows.append({"ticker": tk, "datum": fd, "manager": mgr, "bis": None})
                if variante == "S3_top3":
                    for tk in cur.nlargest(3, "gewicht")["ticker"]:
                        rows.append({"ticker": tk, "datum": fd, "manager": mgr, "bis": nxt})
                prev = set(cur["ticker"])
    elif variante == "S2_mehrere":
        # Wer hält die Aktie zu jedem Meldetag (letzte bekannte Meldung je Manager)?
        dates = sorted(q["FILING_DATE"].unique())
        latest: dict[str, set] = {}
        last_count: dict[str, int] = {}
        for dt in dates:
            for mgr, g in q[q["FILING_DATE"] == dt].groupby("manager"):
                latest[mgr] = set(g["ticker"])
            cnt: dict[str, int] = {}
            for s in latest.values():
                for tk in s:
                    cnt[tk] = cnt.get(tk, 0) + 1
            for tk, n in cnt.items():
                if n >= 3 and last_count.get(tk, 0) < 3:
                    rows.append({"ticker": tk, "datum": pd.Timestamp(dt), "manager": "mehrere", "bis": None})
            last_count = cnt
    else:
        raise ValueError(variante)
    return pd.DataFrame(rows, columns=["ticker", "datum", "manager", "bis"])


# ------------------------------------------------------------------ Trades und Auswertung

def trades_from_events(ev: pd.DataFrame, dfs: dict, mk: dict, bench: pd.DataFrame, fm: fees.FeeModel,
                       halte: int, members: dict | None = None, setup: str = "insider") -> list[TradeResult]:
    """Kauf zur Eröffnung am ersten Handelstag nach dem Meldetag, Verkauf zum Schluss nach `halte` Handelstagen
    (oder am Tag `bis`, falls gesetzt). Mit `members`: nur wenn am Meldetag im S&P 500."""
    out = []
    bclose = bench["Close"] if bench is not None and len(bench) else None
    for row in ev.itertuples():
        df = dfs.get(row.ticker)
        if df is None or len(df) < 30:
            continue
        idx = df.index
        e = idx.searchsorted(pd.Timestamp(row.datum), side="right")
        if e >= len(idx) - 1:
            continue
        if members is not None:
            m = members.get(row.ticker)
            if m is None or not bool(m.asof(idx[e])):
                continue
        bis = getattr(row, "bis", None)
        if bis is not None and pd.notna(bis):
            x = min(idx.searchsorted(pd.Timestamp(bis), side="right"), len(idx) - 1)
        else:
            x = min(e + halte, len(idx) - 1)
        if x <= e:
            continue
        o = float(df["Open"].iloc[e])
        c = float(df["Close"].iloc[x])
        if not (np.isfinite(o) and o > 0 and np.isfinite(c)):
            continue
        gross = (c / o - 1) * 100
        cost = fm.round_trip(POSITION_EUR) / POSITION_EUR * 100
        b = 0.0
        if bclose is not None:
            b0, b1 = bclose.asof(idx[e]), bclose.asof(idx[x])
            b = (b1 / b0 - 1) * 100 if np.isfinite(b0) and np.isfinite(b1) and b0 > 0 else 0.0
        out.append(TradeResult(row.ticker, setup, "long", "mittel", idx[e], int(x - e), gross, gross - cost - 0.2,
                               "zeit", cost, b, float("nan"), mk.get(row.ticker, "us"), 0.2, idx[e], idx[x], o,
                               "mittel"))
    return out


def _t_monat(alpha: pd.Series, dates: pd.Series) -> float:
    mon = alpha.groupby(pd.to_datetime(dates).dt.to_period("M")).mean()
    if len(mon) < 3 or mon.std(ddof=1) == 0:
        return float("nan")
    return float(mon.mean() / (mon.std(ddof=1) / math.sqrt(len(mon))))


def je_trade(res: list[TradeResult]) -> list[dict]:
    if not res:
        return []
    d = pd.DataFrame({"datum": [r.entry_date for r in res], "netto": [r.net_pct for r in res],
                      "alpha": [r.net_pct - r.bench_pct for r in res]})
    rows = []
    for a, b in PERIODS:
        s = d[(d["datum"] >= a) & ((d["datum"] < b) if b else True)]
        label = f"{a[:4]}–{int(b[:4]) - 1 if b else 2026}"
        rows.append({"zeitraum": label, "trades": len(s), "netto_pct": s["netto"].mean() if len(s) else None,
                     "alpha_pct": s["alpha"].mean() if len(s) else None,
                     "median_alpha": s["alpha"].median() if len(s) else None,
                     "t_monat": _t_monat(s["alpha"], s["datum"]) if len(s) > 10 else None,
                     "treffer_pct": float((s["alpha"] > 0).mean() * 100) if len(s) else None})
    return rows


def urteil(pt: pd.DataFrame, dep: pd.DataFrame) -> tuple[list[bool], str]:
    p = pt.set_index("zeitraum")
    d = dep.set_index("zeitraum") if len(dep) else pd.DataFrame()
    ges, h1, h2 = "2012–2026", "2012–2018", "2019–2026"
    k1 = bool(p.loc[ges, "t_monat"] is not None and p.loc[ges, "t_monat"] >= 2)
    k2 = all((p.loc[h, "alpha_pct"] or -1) > 0 for h in (h1, h2))
    k3 = bool(len(d) and ges in d.index and pd.notna(d.loc[ges].get("median")) and d.loc[ges, "median"] > d.loc[ges, "etf"])
    k = [k1, k2, k3]
    return k, "besteht" if all(k) else "nicht bestanden"


def rechnen(conn, ordner: Path, aus: Path | None, runs: int = 200, log=print, nur: str | None = None) -> dict:
    from . import data
    fm = fees.model("tr", "bestpreis")
    dfs, mk, sc, bench, shares = research.load(conn, MARKTE, scan_only=False)
    log(f"Kurse: {len(dfs)} US-Aktien (S&P 500/400/600 heute)")
    spy = data.load_prices(conn, "SPY")
    # Zeitpunktgenau: S&P 500 mit Mitgliedszeiten und ausgeschiedenen Firmen
    dfs_pit, mk_pit, sc_pit = dict(dfs), dict(mk), dict(sc)
    for tk in [t for t in dfs_pit if mk_pit.get(t) != "us"]:
        dfs_pit.pop(tk), mk_pit.pop(tk), sc_pit.pop(tk, None)
    members, _, text = survivorship.prepare(conn, dfs_pit, mk_pit, sc_pit)
    log(text)
    out: dict = {"je_trade": [], "depot": [], "urteil": []}
    jobs = []
    if nur in (None, "insider"):
        ins = pd.read_csv(ordner / "insider_kaeufe.csv.gz", parse_dates=["FILING_DATE", "TRANS_DATE"], low_memory=False)
        for v in ("I1_kauf", "I2_gruppe", "I3_chef"):
            jobs.append(("Runde 27", v, insider_events(ins, v), HALTE_TAGE))
    if nur in (None, "13f"):
        h = pd.read_csv(ordner / "superinvestoren_13f.csv.gz", parse_dates=["FILING_DATE", "PERIODOFREPORT"],
                        low_memory=False)
        sec_t = pd.read_csv(ordner / "sec_tickers.csv.gz")
        names = {}
        for tk, title in zip(sec_t["ticker"], sec_t["title"]):
            names.setdefault(edgar.norm_name(title), tk)
        for tk, nm in edgar.us_tickers(conn).items():
            names.setdefault(edgar.norm_name(nm), tk)
        q = holdings_by_quarter(h, names)
        cover = q["gewicht"].sum() / max(q.groupby(["manager", "PERIODOFREPORT"]).ngroups, 1)
        log(f"13F: {q['manager'].nunique()} Manager, {q.groupby(['manager', 'PERIODOFREPORT']).ngroups} Meldungen, "
            f"im Schnitt {cover * 100:.0f} % des Depotwerts einem Ticker zugeordnet")
        out["zuordnung_13f"] = [{"manager": m, "meldungen": int(g["PERIODOFREPORT"].nunique()),
                                 "anteil_zugeordnet": float(g.groupby("PERIODOFREPORT")["gewicht"].sum().mean() * 100)}
                                for m, g in q.groupby("manager")]
        for v in ("S1_neu", "S2_mehrere", "S3_top3"):
            jobs.append(("Runde 28", v, guru_events(q, v), HALTE_TAGE_LANG))
    for runde, v, ev, halte in jobs:
        ev = ev[ev["datum"] >= "2011-06-01"]
        for uni, (d_, m_, mem) in {"heute": (dfs, mk, None), "sp500_pit": (dfs_pit, mk_pit, members)}.items():
            res = trades_from_events(ev, d_, m_, spy, fm, halte, mem, setup=v)
            for row in je_trade(res):
                out["je_trade"].append({"runde": runde, "variante": v, "universum": uni, **row})
            log(f"{runde} {v} {uni}: {len(ev)} Signale, {len(res)} Trades")
            if res:
                dep = runde4.depot(conn, d_, {v: res}, fm, PERIODS, 3, 1600.0, runs, lambda *x: None)
                dep.insert(0, "universum", uni)
                dep.insert(0, "runde", runde)
                out["depot"].extend(dep.to_dict("records"))
                if uni == "sp500_pit":
                    pt = pd.DataFrame([r for r in out["je_trade"] if r["variante"] == v and r["universum"] == uni])
                    k, u = urteil(pt, dep.rename(columns={"variante": "v"}))
                    out["urteil"].append({"runde": runde, "variante": v,
                                          "kriterien": "".join("✓" if x else "✗" for x in k), "urteil": u})
    if aus:
        aus.mkdir(parents=True, exist_ok=True)
        for k, v in out.items():
            pd.DataFrame(v).to_csv(aus / f"runde27-{k}.csv", index=False)
    return out


def main(argv: list[str] | None = None) -> None:
    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde27")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("laden-insider", "laden-13f"):
        p = sub.add_parser(c)
        p.add_argument("--ordner", required=True)
    r = sub.add_parser("rechnen")
    r.add_argument("--db", required=True)
    r.add_argument("--ordner", required=True)
    r.add_argument("--aus")
    r.add_argument("--laeufe", type=int, default=200)
    r.add_argument("--nur", choices=["insider", "13f"])
    a = ap.parse_args(argv)
    if a.cmd == "laden-insider":
        laden_insider(Path(a.ordner))
    elif a.cmd == "laden-13f":
        laden_13f(Path(a.ordner))
    else:
        conn = db.connect(Path(a.db))
        res = rechnen(conn, Path(a.ordner), Path(a.aus) if a.aus else None, a.laeufe, nur=a.nur)
        pd.set_option("display.width", 250)
        pd.set_option("display.max_columns", 30)
        for k in ("je_trade", "depot", "urteil", "zuordnung_13f"):
            if res.get(k):
                print(f"\n== {k}")
                print(pd.DataFrame(res[k]).round(2).to_string(index=False))


if __name__ == "__main__":
    main()
