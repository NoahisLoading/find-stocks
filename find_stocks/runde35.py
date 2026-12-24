"""Runde 35: Besser streuen bei ähnlicher Rendite (Vorab-Karte in docs/experimente.md).

Teil A: 3, 5 oder 10 Plätze, jeweils ohne Sektor-Grenze, mit der Grenze der App (limits.py) oder mit höchstens einer
Position je Sektor. Teil B: Käufe staffeln und an schwachen Markttagen nicht kaufen, dazu die Starttag-Probe. Die Trades
sind überall dieselben (Standardregel), nur die Auswahl bei freiem Platz ist anders.

    python -m find_stocks.runde35 --db KOPIE.db [--zeitpunktgenau] [--teil A|B] [--laeufe 200] [--aus ORDNER]
"""
from __future__ import annotations

import math
import multiprocessing as mp
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import config, data, depotsim, fees, research, vergleich
from .research import Variant

SLOTS = (3, 5, 10)
GRENZEN = ("frei", "app", "max1")
BASIS = "P3_frei"
BASIS_B = "P5_max1"
UNBEKANNT = ("", "?", "Unbekannt", None)


# ------------------------------------------------------------------ Sektor-Grenzen

@dataclass
class Lage:
    """Stand je Handelstag für die Sektor-Grenze der App: Marktstufe und starke/schwache Sektoren (limits.context)."""
    tage: pd.DatetimeIndex
    nervoes: np.ndarray            # schlechteste Marktstufe ist nicht „Bulle, ruhig“
    baer: np.ndarray
    stark: dict[str, np.ndarray]
    schwach: dict[str, np.ndarray]


def lage(panel, bench: dict[str, pd.DataFrame]) -> Lage:
    """Wie factors.market_state und limits.context, aber für jeden Tag. Ohne Marktbreite und Zins-Vorsicht."""
    tage = panel.comp_rank.index
    baer = np.zeros(len(tage), dtype=bool)
    nerv = np.zeros(len(tage), dtype=bool)
    for b in bench.values():
        if b is None or len(b) < 200:
            continue
        c = b["Close"].dropna()
        v = c.pct_change().rolling(20).std() * math.sqrt(252)
        unruhig = (v > 1.25 * v.rolling(252, min_periods=60).median()) | (v > 0.25)
        rebound = (c / c.shift(504) - 1 < 0) & (c / c.shift(21) - 1 > 0)
        bear = c < c.rolling(200).mean()
        baer |= bear.reindex(tage, method="ffill").fillna(False).to_numpy(dtype=bool)
        nerv |= (unruhig | rebound | bear).reindex(tage, method="ffill").fillna(False).to_numpy(dtype=bool)
    rang, ueber = {}, {}
    mom = {k: s.shift(21) / s.shift(252) - 1 for k, s in panel.sector_index.items()}
    for m in {k.split("|", 1)[0] for k in mom}:
        r = pd.DataFrame({k: s for k, s in mom.items() if k.startswith(m + "|")}).rank(axis=1, pct=True)
        rang.update({k: r[k] for k in r.columns})
    for k, s in panel.sector_index.items():
        ma = s.rolling(200).mean()
        ueber[k] = (s > ma).astype(float).where(ma.notna())
    stark, schwach = {}, {}
    for sec in {k.split("|", 1)[1] for k in mom}:
        ks = [k for k in mom if k.split("|", 1)[1] == sec]
        r = pd.DataFrame({k: rang[k] for k in ks}).reindex(tage).mean(axis=1).fillna(0.5)
        u = pd.DataFrame({k: ueber[k] for k in ks}).reindex(tage)
        hat, alle, eine = u.notna().any(axis=1), u.min(axis=1) == 1, u.max(axis=1) == 1
        stark[sec] = ((r >= 2 / 3) & hat & alle).to_numpy(dtype=bool)
        schwach[sec] = ((r <= 1 / 3) | (hat & ~eine)).to_numpy(dtype=bool)
    return Lage(tage, nerv, baer, stark, schwach)


def app_grenze(lg: Lage, sec: str, tag, slots: int) -> int:
    """Erlaubte Positionen im Sektor am Kauftag, aus dem Stand vom Vortag (Formel aus limits.context)."""
    lim = config.settings()["limits"]
    n = 1 if slots <= 3 else int(lim["sector_base"])
    i = int(lg.tage.searchsorted(pd.Timestamp(tag))) - 1
    if i < 0 or sec not in lg.stark:
        return max(1, min(n, math.ceil(slots / 2)))
    stark, schwach, nerv = bool(lg.stark[sec][i]), bool(lg.schwach[sec][i]), bool(lg.nervoes[i])
    if stark and not nerv:
        n += lim["sector_strong_bonus"]
    if schwach or bool(lg.baer[i]) or (nerv and not stark):
        n -= lim["sector_weak_malus"]
    return max(1, min(n, math.ceil(slots / 2)))


def sektor_regel(art: str, slots: int, sc: dict, lg: Lage | None = None):
    """allow_fn für depotsim: darf die Aktie neben den gehaltenen gekauft werden? Ohne Sektor-Angabe immer ja."""
    if art == "frei":
        return None

    def ok(r, held, d):
        s = sc.get(r.ticker)
        if s in UNBEKANNT:
            return True
        n = sum(sc.get(h) == s for h in held)
        return n < (1 if art == "max1" else app_grenze(lg, s, d, slots))
    return ok


class Staffel:
    """Höchstens ein neuer Kauf je `abstand` Handelstage. Ein Objekt je Lauf, weil es sich den letzten Kauf merkt:
    depotsim meldet Käufe nicht zurück, ein neuer Name unter den gehaltenen heißt Kauf am Tag der letzten Frage."""

    def __init__(self, innen=None, abstand: int = 5):
        self.innen, self.abstand = innen, abstand
        self.tag, self.kauf, self.held = None, None, set()

    def __call__(self, r, held, d):
        if set(held) - self.held:
            self.kauf = self.tag
        self.held, self.tag = set(held), d
        if self.kauf is not None and np.busday_count(self.kauf.date(), pd.Timestamp(d).date()) < self.abstand:
            return False
        return self.innen is None or self.innen(r, held, d)


# ------------------------------------------------------------------ Läufe

_G: dict = {}   # vor dem Fork gefüllt, damit die Kursreihen nicht je Auftrag kopiert werden


def _regel(name: str, slots: int):
    art = name.split("_", 1)[1]
    if art in GRENZEN:
        return sektor_regel(art, slots, _G["sc"], _G["lage"])
    innen = sektor_regel("max1", slots, _G["sc"])
    return Staffel(innen) if art == "staffel" else innen


def _lauf(trades, cfg_kw: dict, name: str, seed) -> dict:
    cfg = depotsim.DepotConfig(allow_fn=_regel(name, cfg_kw["slots"]), **cfg_kw)
    return depotsim.simulate(trades, _G["closes"], _G["fx"], _G["fm"], cfg, None, np.random.default_rng(seed))


def _auftrag(a: dict) -> list[dict]:
    tr = _G["trades"]["E2" if a["name"].endswith("schwacher_tag") else "basis"]
    t0, t1 = a["kw"]["start"], a["kw"]["end"]
    tr = [r for r in tr if t0 <= r.entry_day <= t1]
    out = []
    for s in a["seeds"]:
        r = _lauf(tr, a["kw"], a["name"], s)
        if r.get("trades"):
            out.append({"cagr": r["cagr_after_tax"], "dd": r["max_drawdown_pct"], "trades": r["trades"],
                        "gebuehren": r["fees_total"], "steuer": r["tax_total"], "endwert": r["final_after_tax"]})
        else:   # im Fenster kein Kauf möglich: Geld bleibt liegen
            kap = a["kw"]["capital"]
            out.append({"cagr": 0.0, "dd": 0.0, "trades": 0, "gebuehren": 0.0, "steuer": 0.0, "endwert": kap})
    return out


def _alle(auftraege: list[dict], kerne: int) -> list[list[dict]]:
    if kerne <= 1:
        return [_auftrag(a) for a in auftraege]
    with mp.get_context("fork").Pool(kerne) as pool:
        return pool.map(_auftrag, auftraege, chunksize=1)


def _zeile(rs: list[dict]) -> dict:
    c = np.array([r["cagr"] for r in rs])
    dd = np.array([r["dd"] for r in rs], dtype=float)
    boot = np.random.default_rng(1).choice(c, (500, len(c)))
    return {"median": float(np.median(c)), "p10": float(np.percentile(c, 10)), "p90": float(np.percentile(c, 90)),
            "se": float(np.median(boot, axis=1).std()), "rueckgang": float(np.nanmedian(dd)),
            "rueckgang_p10": float(np.nanpercentile(dd, 10)), "trades": float(np.median([r["trades"] for r in rs])),
            "gebuehren": float(np.median([r["gebuehren"] for r in rs]))}


def depot(namen: list[str], perioden: dict, kapital: float, laeufe: int, kerne: int, etf) -> pd.DataFrame:
    """Je Variante und Zeitraum `laeufe` Depots mit zufälliger Auswahl unter den Signalen eines Tages."""
    jobs, meta = [], []
    teile = max(1, laeufe // 25)
    for label, (a, b) in perioden.items():
        for name in namen:
            kw = {"capital": kapital, "slots": int(name.split("_")[0][1:]), "start": a, "end": b}
            for seeds in np.array_split(np.arange(laeufe), teile):
                jobs.append({"name": name, "kw": kw, "seeds": [int(s) for s in seeds]})
                meta.append((label, name))
    erg: dict = {}
    for m, rs in zip(meta, _alle(jobs, kerne)):
        erg.setdefault(m, []).extend(rs)
    rows = []
    for (label, name), rs in erg.items():
        a, b = perioden[label]
        jahre = max((b - a).days / 365.25, 1e-9)
        e = vergleich.etf_buy_hold(etf, kapital, a, b, 1000.0, 0.0, with_tax=True, with_costs=True,
                                   harvest_allowance=True)
        e_pa = (e["final_after_tax"] / kapital) ** (1 / jahre) * 100 - 100
        rows.append({"zeitraum": label, "variante": name, "kapital": kapital, **_zeile(rs), "etf": e_pa,
                     "etf_rueckgang": depotsim._max_dd(e["monthly_net"]),
                     "schlaegt_etf_pct": float(np.mean([r["cagr"] > e_pa for r in rs]) * 100)})
    return pd.DataFrame(rows)


def starttage(namen: list[str], kapital: float, laeufe: int, kerne: int, von=2012, bis=2025, monate=12):
    """Neues Depot an jedem Monatsanfang, Ergebnis nach `monate` Monaten (nach Verkauf und Steuer)."""
    starts = pd.date_range(f"{von}-01-01", f"{bis}-12-01", freq="MS")
    jobs, meta = [], []
    for name in namen:
        for s in starts:
            kw = {"capital": kapital, "slots": int(name.split("_")[0][1:]), "start": s,
                  "end": s + pd.DateOffset(months=monate) - pd.Timedelta(days=1)}
            jobs.append({"name": name, "kw": kw, "seeds": list(range(laeufe))})
            meta.append(name)
    werte: dict = {}
    for name, rs in zip(meta, _alle(jobs, kerne)):
        werte.setdefault(name, []).extend(r["endwert"] / kapital * 100 - 100 for r in rs)
    return pd.DataFrame([{"variante": n, "monate": monate, "starttage": len(starts), "median": float(np.median(w)),
                          "p10": float(np.percentile(w, 10)), "p05": float(np.percentile(w, 5)),
                          "p90": float(np.percentile(w, 90)), "verlust_pct": float(np.mean(np.array(w) < 0) * 100)}
                         for n, w in werte.items()])


# ------------------------------------------------------------------ Urteil

def urteil_a(dep: pd.DataFrame, voll: str, haelften: list[str], basis: str = BASIS) -> pd.DataFrame:
    d = dep.set_index(["variante", "zeitraum"])
    out = []
    for n in [x for x in dep["variante"].unique() if x != basis]:
        dr = {z: d.loc[(n, z), "median"] - d.loc[(basis, z), "median"] for z in [voll] + haelften}
        dd = {z: d.loc[(n, z), "rueckgang"] - d.loc[(basis, z), "rueckgang"] for z in [voll] + haelften}
        rendite = dr[voll] >= -0.5 and all(dr[h] >= -2.0 for h in haelften)
        risiko = dd[voll] >= 5.0 and all(dd[h] >= 0.0 for h in haelften)
        out.append({"variante": n, "d_rendite": dr[voll], **{f"d_rendite {h}": dr[h] for h in haelften},
                    "d_rueckgang": dd[voll], **{f"d_rueckgang {h}": dd[h] for h in haelften},
                    "d_p10": d.loc[(n, voll), "p10"] - d.loc[(basis, voll), "p10"],
                    "rendite_ok": bool(rendite), "rueckgang_ok": bool(risiko), "bestanden": bool(rendite and risiko)})
    return pd.DataFrame(out)


def urteil_b(dep: pd.DataFrame, st: pd.DataFrame, voll: str, basis: str = BASIS_B) -> pd.DataFrame:
    d, s = dep[dep["zeitraum"] == voll].set_index("variante"), st.set_index("variante")
    out = []
    for n in [x for x in s.index if x != basis]:
        dr, dq = d.loc[n, "median"] - d.loc[basis, "median"], s.loc[n, "p10"] - s.loc[basis, "p10"]
        out.append({"variante": n, "d_rendite": dr, "d_start_p10": dq, "bestanden": bool(dr >= -0.5 and dq >= 2.0)})
    return pd.DataFrame(out)


# ------------------------------------------------------------------ Lauf

def vorbereiten(conn, markets, fm, position_eur: float, zeitpunktgenau: bool, mit_b: bool = True, log=print):
    dfs, mk, sc, bench, shares = research.load(conn, markets)
    members = None
    if zeitpunktgenau:
        from . import survivorship
        members, _, note = survivorship.prepare(conn, dfs, mk, sc)
        log(note)
    prep = research.prepare(dfs, mk, sc, bench, shares, members=members)
    trades = {"basis": research.run_variant(prep, Variant("basis", "-", "Standardregel"), fm, position_eur,
                                            members=members)}
    if mit_b:
        for mf in prep.market.values():
            mf["kein_schwacher_tag"] = ~(mf["close"].pct_change() <= -0.01)
        trades["E2"] = research.run_variant(prep, Variant("E2", "B", "kein Kauf nach schwachem Markttag",
                                                          market_filter="kein_schwacher_tag"), fm, position_eur,
                                            members=members)
    ohne = sum(sc.get(r.ticker) in UNBEKANNT for r in trades["basis"])
    log(f"Runde 35: {len(dfs)} Aktien, Trades " + ", ".join(f"{k} {len(v)}" for k, v in trades.items())
        + f", davon ohne Sektor-Angabe {ohne}")
    _G.update(trades=trades, closes={tk: df["Close"] for tk, df in dfs.items()}, sc=sc, fm=fm,
              fx=data.fx_book(conn), lage=lage(prep.panel, bench))
    return max(df.index[-1] for df in dfs.values())


def main(argv: list[str] | None = None) -> None:
    import argparse
    from pathlib import Path

    from . import db
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde35")
    ap.add_argument("--db")
    ap.add_argument("--markt", nargs="+", default=["us", "de"])
    ap.add_argument("--zeitpunktgenau", action="store_true")
    ap.add_argument("--teil", nargs="+", choices=["A", "B"], default=["A", "B"])
    ap.add_argument("--kapital", nargs="+", type=float, default=[5000.0, 1600.0, 1000.0])
    ap.add_argument("--laeufe", type=int, default=200)
    ap.add_argument("--start-laeufe", type=int, default=20)
    ap.add_argument("--kerne", type=int, default=mp.cpu_count())
    ap.add_argument("--aus", help="Ordner für CSVs")
    a = ap.parse_args(argv)
    conn = db.connect(Path(a.db) if a.db else None)
    fm = fees.model("tr", "bestpreis")
    ende = vorbereiten(conn, a.markt, fm, 530.0, a.zeitpunktgenau, "B" in a.teil)
    etf, _ = vergleich.etf_series(conn)
    ts = pd.Timestamp
    perioden = {"2012–2026": (ts("2012-01-01"), ende), "2012–2018": (ts("2012-01-01"), ts("2018-12-31")),
                "2019–2026": (ts("2019-01-01"), ende)}
    voll, *haelften = perioden
    out = {}
    if "A" in a.teil:
        namen = [f"P{s}_{g}" for s in SLOTS for g in GRENZEN]
        out["depot"] = pd.concat([depot(namen, perioden if k == a.kapital[0] else {voll: perioden[voll]}, k, a.laeufe,
                                        a.kerne, etf) for k in a.kapital], ignore_index=True)
        out["urteil_a"] = urteil_a(out["depot"][out["depot"]["kapital"] == a.kapital[0]], voll, haelften)
    if "B" in a.teil:
        namen = [BASIS_B, "P5_staffel", "P5_schwacher_tag"]
        out["depot_b"] = depot(namen, {voll: perioden[voll]}, a.kapital[0], a.laeufe, a.kerne, etf)
        out["starttage"] = starttage(namen, a.kapital[0], a.start_laeufe, a.kerne)
        out["urteil_b"] = urteil_b(out["depot_b"], out["starttage"], voll)
    with pd.option_context("display.width", 260, "display.max_columns", 40, "display.max_rows", 200,
                           "display.float_format", lambda v: f"{v:.1f}"):
        for k, df in out.items():
            print(f"\n{k}:\n{df.to_string(index=False)}")
    if a.aus:
        d = Path(a.aus)
        d.mkdir(parents=True, exist_ok=True)
        tag = "-".join(a.markt) + ("-pit" if a.zeitpunktgenau else "-heute")
        for k, df in out.items():
            df.to_csv(d / f"{tag}-{k}.csv", index=False)


if __name__ == "__main__":
    main()
