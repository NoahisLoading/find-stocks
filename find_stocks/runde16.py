"""Runde 16: Faktor-ETFs als Beimischung zum Welt-ETF (Vorab-Karte in docs/experimente.md).

Zwei Datenquellen:
- Ken French Data Library (lange Stellvertreter-Reihen ab 1990 bzw. 1963, Papier-Portfolios ohne Kosten),
- Yahoo (echte UCITS-Faktor-ETFs auf Xetra in Euro und US-ETFs mit langer Historie).

`laden` holt beides in einen Ordner (braucht Internet, also auf dem Mac), `rechnen` wertet aus.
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

from . import tax
from .vergleich import basiszins

FRENCH = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/{}_CSV.zip"
FRENCH_FILES = {
    "dev_ff3": "Developed_3_Factors",
    "dev_bm": "Developed_6_Portfolios_ME_BE-ME",
    "dev_op": "Developed_6_Portfolios_ME_OP",
    "dev_mom": "Developed_6_Portfolios_ME_Prior_12_2",
    "us_ff3": "F-F_Research_Data_Factors",
    "us_bm": "6_Portfolios_2x3",
    "us_var": "Portfolios_Formed_on_VAR",
}

# Echte ETFs: ISIN -> bevorzugter Yahoo-Ticker (wird beim Laden über die Yahoo-Suche geprüft).
UCITS = {
    "IE00BSPLC413": "ZPRV.DE",   # SPDR MSCI USA Small Cap Value Weighted
    "IE00BSPLC298": "ZPRX.DE",   # SPDR MSCI Europe Small Cap Value Weighted
    "IE0003R87OG3": "AVWS.DE",   # Avantis Global Small Cap Value (erst seit 2024, nur Info)
    "IE00BP3QZB59": "IS3S.DE",   # iShares Edge MSCI World Value Factor
    "IE00BP3QZ825": "IS3R.DE",   # iShares Edge MSCI World Momentum Factor
    "IE00BP3QZ601": "IS3Q.DE",   # iShares Edge MSCI World Quality Factor
    "IE00B8FHGS14": "IQQ0.DE",   # iShares MSCI World Minimum Volatility (Ticker per Suche)
    "IE00BZ0PKT83": "IBCZ.DE",   # iShares World Multifactor (Ticker per Suche)
    "IE00BL25JP72": "XDEM.DE",   # Xtrackers MSCI World Momentum (Info)
    "IE00BL25JM42": "XDEV.DE",   # Xtrackers MSCI World Value (Info)
    "IE00BL25JL35": "XDEQ.DE",   # Xtrackers MSCI World Quality (Info)
    "IE00BL25JN58": "XDEB.DE",   # Xtrackers MSCI World Minimum Volatility (Info)
    "IE00BK5BQT80": "VWCE.DE",   # Vanguard FTSE All-World (Welt wie in der App)
    "IE00B4L5Y983": "EUNL.DE",   # iShares Core MSCI World (Welt, davor)
}
US_ETFS = ["SPY", "IJS", "VBR", "IWN", "SPHQ", "USMV", "MTUM", "QUAL", "VLUE", "SPLV", "EURUSD=X"]

VARIANTEN = {
    # kürzel: (Name, Stellvertreter-Spalte, echte ETF-ISINs, TER Faktor %, Umsetzungsabschlag % p. a.)
    "F1_scv": ("Small-Cap-Value", "dev_scv", ["IE00BSPLC413", "IE00BSPLC298"], 0.30, 0.5),
    "F2_value": ("Value", "dev_value", ["IE00BP3QZB59"], 0.30, 0.3),
    "F3_momentum": ("Momentum", "dev_mom", ["IE00BP3QZ825"], 0.30, 0.8),
    "F4_quality": ("Qualität", "dev_quality", ["IE00BP3QZ601"], 0.30, 0.3),
    "F5_minvol": ("Min-Volatilität (USA)", "us_minvol", ["IE00B8FHGS14"], 0.30, 0.3),
    "F6_multi": ("Multi-Faktor", "dev_multi", ["IE00BZ0PKT83"], 0.50, 0.5),
}
TER_WELT = 0.20
ANTEIL = 0.20
RATE = 500.0
FREIBETRAG = 1000.0
HAELFTE = pd.Timestamp("2008-07-01")
US_INFO = {"IJS": "SCV", "VBR": "SCV", "IWN": "SCV", "SPHQ": "Qualität", "QUAL": "Qualität", "USMV": "Min-Vol",
           "SPLV": "Min-Vol", "MTUM": "Momentum", "VLUE": "Value"}


# ------------------------------------------------------------------ Ken French einlesen

def parse_french(text: str) -> pd.DataFrame:
    """Erster Block mit Monatszeilen (JJJJMM) = monatlich, wertgewichtet. Werte in Prozent -> Dezimal."""
    lines = text.splitlines()
    header, rows = None, []
    for i, ln in enumerate(lines):
        cells = [c.strip() for c in ln.split(",")]
        if re.fullmatch(r"\d{6}", cells[0] or ""):
            if header is None:
                header = [c.strip() for c in lines[i - 1].split(",")][1:]
            rows.append(cells)
        elif rows:
            break
    if not rows:
        raise ValueError("keine Monatsdaten gefunden")
    idx = pd.to_datetime([r[0] for r in rows], format="%Y%m") + pd.offsets.MonthEnd(0)
    data = [[float(x) if x not in ("", "-99.99", "-999") else np.nan for x in r[1:len(header) + 1]] for r in rows]
    return pd.DataFrame(data, index=idx, columns=header) / 100


def proxies(ordner: Path) -> pd.DataFrame:
    """Monatsrenditen (USD, vor Kosten) der Stellvertreter."""
    f = {k: parse_french((ordner / f"{v}.csv").read_text(errors="ignore")) for k, v in FRENCH_FILES.items()}
    dev = f["dev_ff3"]
    out = pd.DataFrame(index=dev.index)
    out["dev_welt"] = dev["Mkt-RF"] + dev["RF"]
    out["dev_scv"] = _col(f["dev_bm"], "SMALL HiBM")
    out["dev_value"] = _col(f["dev_bm"], "BIG HiBM")
    out["dev_quality"] = _col(f["dev_op"], "BIG HiOP")
    out["dev_mom"] = _col(f["dev_mom"], "BIG HiPRIOR")
    out["dev_multi"] = out[["dev_value", "dev_quality", "dev_mom"]].mean(axis=1, skipna=False)
    us = f["us_ff3"]
    usd = pd.DataFrame(index=us.index)
    usd["us_welt"] = us["Mkt-RF"] + us["RF"]
    usd["us_scv"] = _col(f["us_bm"], "SMALL HiBM")
    usd["us_minvol"] = _col(f["us_var"], "Lo 20")
    return out.join(usd, how="outer")


def _col(df: pd.DataFrame, name: str) -> pd.Series:
    for c in df.columns:
        if c.replace(" ", "").lower() == name.replace(" ", "").lower():
            return df[c]
    raise KeyError(f"{name} nicht in {list(df.columns)}")


# ------------------------------------------------------------------ Laden (Mac)

def laden(ordner: Path) -> None:
    import requests
    import yfinance as yf

    ordner.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0"
    for key, name in FRENCH_FILES.items():
        try:
            r = s.get(FRENCH.format(name), timeout=60)
            r.raise_for_status()
            z = zipfile.ZipFile(io.BytesIO(r.content))
            (ordner / f"{name}.csv").write_bytes(z.read(z.namelist()[0]))
            print("French ok", name)
        except Exception as e:   # noqa: BLE001
            print("French FEHLER", name, e)
    tickers: dict[str, str] = {}
    for isin, guess in UCITS.items():
        found = None
        try:
            r = s.get("https://query2.finance.yahoo.com/v1/finance/search", params={"q": isin}, timeout=30)
            quotes = [q.get("symbol") for q in r.json().get("quotes", []) if q.get("symbol")]
            de = [q for q in quotes if q.endswith(".DE")]
            found = de[0] if de else (quotes[0] if quotes else None)
        except Exception as e:   # noqa: BLE001
            print("Suche FEHLER", isin, e)
        if isin in ("IE00BK5BQT80", "IE00B4L5Y983"):
            found = guess
        tickers[isin] = found or guess
        print("ISIN", isin, "->", tickers[isin], "(Suche)" if found else "(Vorgabe)")
        time.sleep(0.5)
    (ordner / "tickers.json").write_text(json.dumps(tickers, indent=1))
    rows = []
    for tk in sorted(set(tickers.values()) | set(US_ETFS)):
        try:
            d = yf.download(tk, start="1993-01-01", auto_adjust=False, progress=False, actions=False)
            if isinstance(d.columns, pd.MultiIndex):
                d.columns = d.columns.get_level_values(0)
            d = d.reset_index().rename(columns={"Date": "date", "Close": "close", "Adj Close": "adjclose"})
            d["ticker"] = tk
            rows.append(d[["ticker", "date", "close", "adjclose"]].dropna(subset=["close"]))
            print("Yahoo ok", tk, len(d), d["date"].min() if len(d) else "-")
        except Exception as e:   # noqa: BLE001
            print("Yahoo FEHLER", tk, e)
        time.sleep(0.5)
    pd.concat(rows).to_csv(ordner / "etf_kurse.csv.gz", index=False)


# ------------------------------------------------------------------ Kennzahlen

def cagr(r: pd.Series) -> float:
    r = r.dropna()
    return float(((1 + r).prod()) ** (12 / max(len(r), 1)) - 1) * 100


def maxdd(r: pd.Series) -> float:
    w = (1 + r.dropna()).cumprod()
    return float((w / w.cummax() - 1).min() * 100)


def tstat(x: pd.Series) -> float:
    x = x.dropna()
    return float(x.mean() / (x.std(ddof=1) / math.sqrt(len(x)))) if len(x) > 2 and x.std() > 0 else float("nan")


def irr(flows: list[float]) -> float:
    """Monatlicher interner Zinsfuß (Bisektion), als % p. a."""
    def npv(rate):
        return sum(f / (1 + rate) ** i for i, f in enumerate(flows))
    lo, hi = -0.05, 0.05
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(mid) > 0:
            lo = mid
        else:
            hi = mid
    return ((1 + mid) ** 12 - 1) * 100


def mix_returns(rw: pd.Series, rf: pd.Series, anteil: float = ANTEIL) -> pd.Series:
    return (1 - anteil) * rw + anteil * rf


def sparplan(rets: dict[str, pd.Series], weights: dict[str, float], rate: float = RATE,
             rebalance: bool = False) -> dict:
    """Monatlicher Sparplan (Kauf zum Monatsanfang, kostenlos), je Fonds Vorabpauschale, am Ende alles verkaufen.
    Gibt Zinsfuß nach Steuern, Endwert nach Steuern und Steuer zurück."""
    df = pd.DataFrame(rets).dropna()
    val = {k: 0.0 for k in weights}
    cost = {k: 0.0 for k in weights}
    vap_taxed = {k: 0.0 for k in weights}
    start_year_val = {k: 0.0 for k in weights}
    paid_in_year = {k: 0.0 for k in weights}
    flows: list[float] = []
    tax_paid = 0.0
    state: dict = {}

    def st(y):
        if state.get("year") != y:
            pots = {k: state.get(k, 0.0) for k in ("stock_loss_pot", "general_loss_pot")}
            state.clear()
            state.update({"profile": "r16", "year": y, "allowance_used": 0.0, "tax_paid": 0.0,
                          "taxed_stock_base": 0.0, "taxed_other_base": 0.0, **pots})
        return state

    for i, (d, row) in enumerate(df.iterrows()):
        if i == 0 or d.year != df.index[i - 1].year:
            for k in weights:
                start_year_val[k], paid_in_year[k] = val[k], 0.0
        for k, w in weights.items():
            val[k] += rate * w
            cost[k] += rate * w
            paid_in_year[k] += rate * w
            val[k] *= 1 + row[k]
        flows.append(-rate)
        last = i == len(df) - 1
        if d.month == 12 and not last:
            z = basiszins(d.year)
            vaps = {}
            for k in weights:   # Vorabpauschale, vereinfacht ohne Zwölftelung der Käufe im Jahr
                gain = val[k] - start_year_val[k] - paid_in_year[k]
                vaps[k] = max(0.0, min(start_year_val[k] * z / 100 * 0.7, gain))
            if rebalance:   # Verkäufe im Dezember zählen zum laufenden Jahr
                total = sum(val.values())
                for k, w in weights.items():
                    diff = val[k] - total * w
                    if diff > 0:
                        g = diff * (1 - (cost[k] + vap_taxed[k]) / val[k])
                        res = tax.apply(st(d.year), tax.taxable_part(g, "etf"), False, FREIBETRAG)
                        tax_paid += res.tax
                        share = diff / val[k]
                        cost[k] *= 1 - share
                        vap_taxed[k] *= 1 - share
                        vaps[k] *= 1 - share
                    else:
                        cost[k] += -diff
                    val[k] = total * w
            for k, vap in vaps.items():   # fällig im Januar des Folgejahres
                if vap > 0:
                    res = tax.apply(st(d.year + 1), tax.taxable_part(vap, "etf"), False, FREIBETRAG)
                    tax_paid += res.tax
                    vap_taxed[k] += vap
    gross = sum(val.values())
    gain = sum(val[k] - cost[k] - vap_taxed[k] for k in weights)
    res = tax.apply(st(df.index[-1].year), tax.taxable_part(gain, "etf"), False, FREIBETRAG)
    tax_paid += res.tax
    net = gross - tax_paid
    flows.append(net)   # Verkauf am Ende des letzten Monats
    return {"irr": irr(flows), "endwert": net, "steuer": tax_paid, "eingezahlt": rate * len(df)}


# ------------------------------------------------------------------ Teil A: Stellvertreter

def proxy_netto(p: pd.DataFrame, var: str, start: str = "1990-07-01") -> tuple[pd.Series, pd.Series]:
    name, col, _, ter, abschlag = VARIANTEN[var]
    welt_col = "us_welt" if col.startswith("us_") else "dev_welt"
    d = p[[welt_col, col]].dropna()
    d = d[d.index >= pd.Timestamp(start)]
    rw = d[welt_col] - TER_WELT / 1200
    rf = d[col] - (ter + abschlag) / 1200
    return rw, rf


def bewerte_proxy(p: pd.DataFrame, var: str, anteil: float = ANTEIL) -> dict:
    rw, rf = proxy_netto(p, var)
    mix = mix_returns(rw, rf, anteil)
    h1, h2 = mix.index < HAELFTE, mix.index >= HAELFTE
    sp_w = sparplan({"w": rw, "f": rf}, {"w": 1.0})
    sp_m = sparplan({"w": rw, "f": rf}, {"w": 1 - anteil, "f": anteil})
    sp_r = sparplan({"w": rw, "f": rf}, {"w": 1 - anteil, "f": anteil}, rebalance=True)
    roll = []
    w_idx = (1 + rw).cumprod()
    m_idx = (1 + mix).cumprod()
    for i in range(120, len(mix)):
        roll.append(m_idx.iloc[i] / m_idx.iloc[i - 120] > w_idx.iloc[i] / w_idx.iloc[i - 120])
    return {
        "variante": var, "von": str(mix.index[0].date())[:7], "bis": str(mix.index[-1].date())[:7],
        "faktor_minus_welt_pa": (rf - rw).mean() * 1200, "t": tstat(rf - rw),
        "welt_cagr": cagr(rw), "mix_cagr": cagr(mix), "faktor_cagr": cagr(rf),
        "h1_vorsprung": cagr(mix[h1]) - cagr(rw[h1]), "h2_vorsprung": cagr(mix[h2]) - cagr(rw[h2]),
        "welt_dd": maxdd(rw), "mix_dd": maxdd(mix), "faktor_dd": maxdd(rf),
        "welt_sharpe": rw.mean() / rw.std() * math.sqrt(12), "mix_sharpe": mix.mean() / mix.std() * math.sqrt(12),
        "sparplan_welt": sp_w["irr"], "sparplan_mix": sp_m["irr"], "sparplan_mix_rebal": sp_r["irr"],
        "roll10_anteil": float(np.mean(roll)) * 100 if roll else float("nan"),
    }


def us_lang(p: pd.DataFrame) -> list[dict]:
    """Nur berichtet: US-Reihen ab 1963 (SCV, Min-Vol), ohne Abschläge außer TER."""
    out = []
    for col, name in (("us_scv", "SCV USA"), ("us_minvol", "Min-Vol USA")):
        d = p[["us_welt", col]].dropna()
        d = d[d.index >= "1963-07-01"]
        rw, rf = d["us_welt"] - TER_WELT / 1200, d[col] - 0.30 / 1200
        out.append({"reihe": name, "von": str(d.index[0].date())[:7], "faktor_minus_markt_pa": (rf - rw).mean() * 1200,
                    "t": tstat(rf - rw), "markt_cagr": cagr(rw), "faktor_cagr": cagr(rf),
                    "markt_dd": maxdd(rw), "faktor_dd": maxdd(rf)})
    return out


# ------------------------------------------------------------------ Teil B: echte ETFs

def lade_kurse(ordner: Path) -> tuple[dict[str, pd.Series], dict[str, str]]:
    df = pd.read_csv(ordner / "etf_kurse.csv.gz", parse_dates=["date"])
    df["date"] = pd.to_datetime(df["date"], utc=True).dt.tz_localize(None).dt.normalize()
    tickers = json.loads((ordner / "tickers.json").read_text())
    fx = df[df.ticker == "EURUSD=X"].set_index("date")["close"]
    fx = fx[(fx > 0.7) & (fx < 1.8)]
    out = {}
    for tk, g in df[df.ticker != "EURUSD=X"].groupby("ticker"):
        s = g.set_index("date")["adjclose"].where(g.set_index("date")["adjclose"] > 0, g.set_index("date")["close"])
        s = s.dropna().astype(float)
        s = s[~s.index.duplicated(keep="last")].sort_index()
        if not tk.endswith(".DE"):
            s = (s / fx.reindex(s.index, method="ffill")).dropna()
        out[tk] = _despike(s)
    return out, tickers


def _despike(s: pd.Series, jump: float = 0.10) -> pd.Series:
    prev, nxt = s.shift(1), s.shift(-1)
    bad = ((s / prev - 1).abs() > jump) & ((nxt / prev - 1).abs() < jump / 3)
    return s[~bad.fillna(False)]


def monatlich(s: pd.Series) -> pd.Series:
    m = s.resample("ME").last()
    return m.pct_change().iloc[1:]


def welt_echt(kurse: dict[str, pd.Series]) -> pd.Series:
    """VWCE, davor EUNL (Monatsrenditen verkettet)."""
    parts = [monatlich(kurse[t]) for t in ("VWCE.DE", "EUNL.DE") if t in kurse]
    out = parts[0]
    for p in parts[1:]:
        out = pd.concat([p[p.index < out.index[0]], out])
    return out


def bewerte_echt(kurse: dict[str, pd.Series], tickers: dict[str, str], var: str, anteil: float = ANTEIL) -> dict:
    name, col, isins, *_ = VARIANTEN[var]
    tks = [tickers.get(i) for i in isins]
    if any(t not in kurse for t in tks):
        return {"variante": var, "fehlt": [t for t in tks if t not in kurse]}
    rf = pd.concat([monatlich(kurse[t]) for t in tks], axis=1).dropna().mean(axis=1)   # mehrere = gleich gewichtet
    rw = welt_echt(kurse)
    d = pd.concat([rw.rename("w"), rf.rename("f")], axis=1).dropna()
    mix = mix_returns(d["w"], d["f"], anteil)
    sp_w = sparplan({"w": d["w"]}, {"w": 1.0})
    sp_m = sparplan({"w": d["w"], "f": d["f"]}, {"w": 1 - anteil, "f": anteil})
    return {"variante": var, "etf": "+".join(tks), "von": str(d.index[0].date())[:7], "bis": str(d.index[-1].date())[:7],
            "faktor_minus_welt_pa": (d["f"] - d["w"]).mean() * 1200, "t": tstat(d["f"] - d["w"]),
            "welt_cagr": cagr(d["w"]), "mix_cagr": cagr(mix), "faktor_cagr": cagr(d["f"]),
            "welt_dd": maxdd(d["w"]), "mix_dd": maxdd(mix),
            "sparplan_welt": sp_w["irr"], "sparplan_mix": sp_m["irr"]}


def treffer(p: pd.DataFrame, kurse: dict[str, pd.Series], tickers: dict[str, str], var: str) -> dict:
    """Wie gut trifft der Stellvertreter den echten ETF (Überrendite gegen Welt, gleiche Monate, USD vs EUR egal)."""
    _, col, isins, *_ = VARIANTEN[var]
    tks = [tickers.get(i) for i in isins]
    if any(t not in kurse for t in tks):
        return {}
    welt_col = "us_welt" if col.startswith("us_") else "dev_welt"
    ex_p = (p[col] - p[welt_col]).dropna()
    rf = pd.concat([monatlich(kurse[t]) for t in tks], axis=1).dropna().mean(axis=1)
    ex_e = (rf - welt_echt(kurse)).dropna()
    d = pd.concat([ex_p.rename("p"), ex_e.rename("e")], axis=1).dropna()
    if len(d) < 24:
        return {}
    return {"monate": len(d), "korrelation_ueberrendite": float(d["p"].corr(d["e"])),
            "abstand_pa": float((d["p"] - d["e"]).mean() * 1200)}


def us_etfs(kurse: dict[str, pd.Series]) -> list[dict]:
    out = []
    spy = monatlich(kurse["SPY"]) if "SPY" in kurse else None
    for tk, art in US_INFO.items():
        if tk not in kurse or spy is None:
            continue
        d = pd.concat([spy.rename("m"), monatlich(kurse[tk]).rename("f")], axis=1).dropna()
        out.append({"etf": tk, "art": art, "von": str(d.index[0].date())[:7], "faktor_minus_spy_pa":
                    (d["f"] - d["m"]).mean() * 1200, "t": tstat(d["f"] - d["m"]), "spy_cagr": cagr(d["m"]),
                    "etf_cagr": cagr(d["f"]), "spy_dd": maxdd(d["m"]), "etf_dd": maxdd(d["f"])})
    return out


def urteil(a: dict, b: dict) -> tuple[list[bool], str]:
    k = [a["t"] > 2, a["h1_vorsprung"] > 0 and a["h2_vorsprung"] > 0, a["sparplan_mix"] > a["sparplan_welt"],
         a["mix_dd"] >= a["welt_dd"] - 2,
         bool(b) and "sparplan_mix" in b and b["sparplan_mix"] >= b["sparplan_welt"] - 0.5]
    if all(k):
        return k, "besteht"
    if all(k[:4]):
        return k, "Kandidat (echte ETFs widersprechen)"
    return k, "nicht bestanden"


def rechnen(ordner: Path, csv: Path | None = None) -> dict:
    p = proxies(ordner)
    kurse, tickers = lade_kurse(ordner)
    res = {"proxy": [], "echt": [], "treffer": {}, "empfindlich": [], "us_lang": us_lang(p), "us_etfs": us_etfs(kurse)}
    for var in VARIANTEN:
        a = bewerte_proxy(p, var)
        b = bewerte_echt(kurse, tickers, var)
        k, u = urteil(a, b)
        a.update({"kriterien": "".join("✓" if x else "✗" for x in k), "urteil": u})
        res["proxy"].append(a)
        res["echt"].append(b)
        res["treffer"][var] = treffer(p, kurse, tickers, var)
        for anteil in (0.10, 0.30):
            e = bewerte_proxy(p, var, anteil)
            res["empfindlich"].append({"variante": var, "anteil": anteil, "mix_cagr": e["mix_cagr"],
                                       "welt_cagr": e["welt_cagr"], "mix_dd": e["mix_dd"],
                                       "sparplan_mix": e["sparplan_mix"], "sparplan_welt": e["sparplan_welt"]})
    if csv:
        csv.mkdir(parents=True, exist_ok=True)
        for key in ("proxy", "echt", "empfindlich", "us_lang", "us_etfs"):
            pd.DataFrame(res[key]).to_csv(csv / f"runde16-{key}.csv", index=False)
        pd.DataFrame(res["treffer"]).T.to_csv(csv / "runde16-treffer.csv")
    return res


def _print(res: dict) -> None:
    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 30)
    for key in ("proxy", "echt", "empfindlich", "us_lang", "us_etfs"):
        print(f"\n== {key}")
        print(pd.DataFrame(res[key]).round(2).to_string(index=False))
    print("\n== treffer")
    print(pd.DataFrame(res["treffer"]).T.round(2).to_string())


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m find_stocks.runde16")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("laden")
    a.add_argument("--ordner", required=True)
    b = sub.add_parser("rechnen")
    b.add_argument("--ordner", required=True)
    b.add_argument("--csv")
    args = ap.parse_args(argv)
    if args.cmd == "laden":
        laden(Path(args.ordner))
    else:
        _print(rechnen(Path(args.ordner), Path(args.csv) if args.csv else None))


if __name__ == "__main__":
    main()
