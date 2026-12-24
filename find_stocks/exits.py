"""Stop-Loss, Take-Profit, Trailing ATR Stop (Chandelier) und Ausstiegsprüfung.

Der ATR-Multiplikator k wird pro Aktie kalibriert: Wie tief setzen Gewinner-Trades dieser Aktie
typischerweise vom laufenden Hoch zurück (in ATR)? Der Stop kommt jenseits des 85. Perzentils.
Die Schätzung wird zum Standardwert des Horizonts gezogen (Schrumpfung, w = n/(n+40)) und auf
k_min..k_max begrenzt, damit nichts auf Zufall optimiert wird.

Stops sind ein Risikowerkzeug, kein Renditewerkzeug (Kaminski/Lo; Trailing-Stop-Studien senken die
Bruttorendite, verringern aber Verlustspitzen). Darum weit, in ATR, als Chandelier.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import config


def atr_col(horizon: str) -> str:
    return f"atr{config.horizon(horizon)['atr_period']}"


def calibrate_k(df: pd.DataFrame, feats: pd.DataFrame, horizon: str, side: str = "long",
                step: int = 5) -> tuple[float, int]:
    """MAE-Kalibrierung des ATR-Multiplikators je Aktie. Gibt (k, Anzahl Gewinner-Stichproben) zurück.

    d_i = größter Rücksetzer vom laufenden Hoch (Short: Anstieg vom laufenden Tief) in ATR während
          historischer Gewinner-Setups (Trend in Signalrichtung, Kurs am Horizont-Ende besser)
    k_aktie = Perzentil (Standard 85) von d_i
    k = w·k_aktie + (1−w)·k_default mit w = n/(n+k_shrink_n), begrenzt auf [k_min, k_max]
    Die Stichproben überlappen sich (Schritt 5 Tage), daher ist n optimistisch -> starke Schrumpfung.
    """
    s = config.settings()
    hz = config.horizon(horizon)
    k_default = float(hz["k_default"])
    days = min(int(hz["max_days"]), 63)
    atr = feats[atr_col(horizon)].to_numpy()
    close = df["Close"].to_numpy()
    low = df["Low"].to_numpy()
    high = df["High"].to_numpy()
    ma50 = feats["ma50"].to_numpy()
    ma200 = feats["ma200"].to_numpy()
    depths = []
    for i in range(0, len(df) - days - 1, step):
        if not np.isfinite(atr[i]) or not np.isfinite(ma200[i]) or atr[i] <= 0:
            continue
        hi = high[i + 1:i + days + 1]
        lo = low[i + 1:i + days + 1]
        if side == "long":
            if not (close[i] > ma50[i] > ma200[i]) or close[i + days] <= close[i]:
                continue
            peak = np.maximum.accumulate(np.concatenate([[close[i]], hi]))[1:]
            d = float(np.max(peak - lo)) / atr[i]
        else:
            if not (close[i] < ma50[i] < ma200[i]) or close[i + days] >= close[i]:
                continue
            trough = np.minimum.accumulate(np.concatenate([[close[i]], lo]))[1:]
            d = float(np.max(hi - trough)) / atr[i]
        depths.append(max(d, 0.0))
    n = len(depths)
    if n < 5:
        return k_default, n
    k_stock = float(np.percentile(depths, s.get("k_percentile", 85)))
    w = n / (n + s["k_shrink_n"])
    k = w * k_stock + (1 - w) * k_default
    return round(float(np.clip(k, s["k_min"], s["k_max"])), 2), n


def trail_level(highs: np.ndarray, lows: np.ndarray, atr: float, k: float, side: str) -> float:
    """Chandelier: höchstes Hoch der Rückschau − k·ATR (Short: tiefstes Tief + k·ATR)."""
    return float(np.max(highs)) - k * atr if side == "long" else float(np.min(lows)) + k * atr


@dataclass
class Levels:
    entry: float
    stop: float
    tp1: float | None
    tp2: float | None
    r: float          # Risiko pro Aktie (Abstand Einstieg - Stop)
    k: float
    atr: float


def initial_levels(entry: float, atr: float, k: float, side: str, horizon: str) -> Levels:
    hz = config.horizon(horizon)
    r = k * atr
    sign = 1 if side == "long" else -1
    stop = entry - sign * r
    tp1 = entry + sign * hz["tp1_r"] * r if hz.get("tp1_r") else None
    tp2 = entry + sign * hz["tp2_r"] * r if hz.get("tp2_r") else None
    return Levels(entry, stop, tp1, tp2, r, k, atr)


def chandelier(extreme: float, atr: float, k: float, side: str) -> float:
    """Trailing-Stop: höchster Kurs seit Einstieg − k·ATR (Short: tiefster Kurs + k·ATR)."""
    return extreme - k * atr if side == "long" else extreme + k * atr


def ratchet(old_stop: float, new_stop: float, side: str) -> float:
    """Stop wird nur in Gewinnrichtung nachgezogen, nie zurück."""
    return max(old_stop, new_stop) if side == "long" else min(old_stop, new_stop)


TP_TRAIL_K = 2.0     # Abstand des Trailing-Take-Profit in ATR, wenn das Profil keinen eigenen nennt (Runde 8d)


@dataclass(frozen=True)
class TrailRule:
    """Eine Nachzieh-Regel: ab `ab_r` R Buchgewinn liegt der Stop höchstens k × ATR unter dem Hoch (Short: über dem Tief)."""
    art: str        # "stop" = Trailing-Stop, "ziel" = Trailing-Take-Profit
    ab_r: float     # 0 = ab Kauf
    k: float


def trail_rules(hz: dict, k: float, plan: dict, vorlage: bool = True) -> list[TrailRule]:
    """Nachzieh-Regeln einer Position. `plan`: Einstellungen des Profils (scanner.with_exit_plan) mit trail_from_r und
    trail_k (Trailing-Stop) sowie tp_trail_r und tp_trail_k (Trailing-Take-Profit), None = aus. Der Trailing-Stop des
    Profils ersetzt den der Horizont-Vorlage; `vorlage` = Regel „Stop nachziehen“ der Vorlage ist an."""
    out = []
    if plan.get("trail_from_r") is not None:
        out.append(TrailRule("stop", float(plan["trail_from_r"]), float(plan.get("trail_k") or k)))
    elif hz.get("trailing") and vorlage:
        out.append(TrailRule("stop", float(hz.get("trail_from_r") or 0), float(k)))
    if plan.get("tp_trail_r") is not None:
        out.append(TrailRule("ziel", float(plan["tp_trail_r"]), float(plan.get("tp_trail_k") or TP_TRAIL_K)))
    return out


def trail_stop(stop: float, gain_r: float, highs: np.ndarray, lows: np.ndarray, atr: float,
               regeln: list[TrailRule], side: str) -> tuple[float, TrailRule | None]:
    """Neuer Stop nach allen Regeln, die schon gestartet sind, und die Regel, die ihn bestimmt (None = unverändert).
    Es gibt nur einen Stop: Trade Republic und Scalable nehmen Stop und Ziel nicht verknüpft an (kein OCO)."""
    best = None
    if np.isfinite(atr):
        for r in regeln:
            if gain_r >= r.ab_r:
                neu = ratchet(stop, trail_level(highs, lows, atr, r.k, side), side)
                if neu != stop:
                    stop, best = neu, r
    return stop, best


TRAIL_NAME = {"stop": "Trailing-Stop", "ziel": "Trailing-Take-Profit"}


@dataclass
class ExitCheck:
    action: str          # "halten", "verkaufen", "teilverkauf", "stop_nachziehen"
    reason: str
    new_stop: float | None = None
    price: float | None = None


STOP_RUECKBLICK = 20     # Handelstage, die `verpasster_stop` zurückschaut


def stop_gilt_seit(pos: dict) -> str | None:
    """Tag, ab dem der heutige Stop galt. Ohne Merker (Kauf vor Einführung der Spalte): der Einstieg, solange der Stop
    nie verändert wurde, sonst unbekannt (None)."""
    if pos.get("stop_since"):
        return str(pos["stop_since"])[:10]
    if pos.get("stop") is not None and pos["stop"] == pos.get("initial_stop"):
        return str(pos["entry_date"])[:10]
    return None


def verpasster_stop(pos: dict, df: pd.DataFrame, dividenden: dict[str, float] | None = None) -> tuple[pd.Timestamp, float] | None:
    """Erste Kerze vor der letzten, die den heutigen Stop schon erreicht hatte: (Tag, Tief bzw. bei Short Hoch).

    `check_position` prüft nur die letzte Kerze, der Stop-Wächter nur, solange der Server im Handel läuft. Fiel beides
    an einem Tag aus und stand der Kurs danach wieder über dem Stop, blieb das unbemerkt, obwohl die Order beim Broker
    vermutlich ausgeführt ist. (Das Papier-Profil prüft seine Kerzen lückenlos in autopilot.check_stops.)

    Geprüft werden nur Tage, an denen dieser Stop sicher schon galt. Die gespeicherten Kurse sind um Dividenden
    bereinigt, frühere Tiefs also niedriger als gehandelt: `dividenden` (Ex-Tag -> Betrag je Aktie) wird zurückgerechnet."""
    seit = stop_gilt_seit(pos)
    if pos.get("stop") is None or seit is None or len(df) < 2:
        return None
    stop, long = float(pos["stop"]), pos["side"] == "long"
    bars = df.iloc[-1 - STOP_RUECKBLICK:-1]
    for tag, bar in bars[bars.index > pd.Timestamp(seit)].iterrows():
        plus = sum(v for ex, v in (dividenden or {}).items() if pd.Timestamp(ex) > tag)
        wert = float(bar["Low" if long else "High"]) + plus
        if wert <= stop if long else wert >= stop:
            return tag, wert
    return None


def check_position(pos: dict, df: pd.DataFrame, feats: pd.DataFrame, rules: dict | None = None) -> list[ExitCheck]:
    """Prüft eine offene Position gegen die neuesten Kurse. Kurse in Handelswährung.

    `rules`: eigene Regeln des Profils (regeln.py). None = alle Regeln der Horizont-Vorlage (Backtest, Papier-Profil).
    Der Stop selbst wird immer geprüft: Er ist vom Nutzer gesetzt und liegt als Order beim Broker."""
    on = (lambda key: True) if rules is None else (lambda key: bool(rules.get(key)))
    side = pos["side"]
    horizon = pos["horizon"]
    hz = config.horizon(horizon)
    since = df[df.index >= pd.Timestamp(pos["entry_date"])]
    if since.empty:
        return [ExitCheck("halten", "noch keine neuen Kurse")]
    if pos.get("stop") is None:
        # Langfristig gehaltene Position ohne Stop (z. B. ETF aus Sparplan, Round up, Saveback):
        # keine Swing-Ausstiegsregeln anwenden, sonst gäbe es Verkaufssignale für ein Dauerinvestment.
        return [ExitCheck("halten", "langfristig gehalten, kein Stop hinterlegt")]
    last = since.iloc[-1]
    f = feats.loc[since.index[-1]]
    atr = float(f[atr_col(horizon)])
    k = float(pos.get("k") or hz["k_default"])
    stop = float(pos["stop"])
    sign = 1 if side == "long" else -1
    out: list[ExitCheck] = []

    # 1. Stop gerissen? `stop_ab`: Kerze, nach der die App den Stop nachgezogen hat. Ihr Tief lag schon davor.
    gilt = not pos.get("stop_ab") or since.index[-1] > pd.Timestamp(pos["stop_ab"])
    if gilt and ((side == "long" and last["Low"] <= stop) or (side == "short" and last["High"] >= stop)):
        fill = min(stop, last["Open"]) if side == "long" else max(stop, last["Open"])
        nach = pos.get("initial_stop") is not None and sign * (stop - float(pos["initial_stop"])) > 1e-9
        return [ExitCheck("verkaufen", f"Stop bei {stop:.2f} erreicht" + (" (nachgezogen)" if nach else ""),
                          price=float(fill))]

    # 2. Ziele (als Alarm; es gibt bei TR/Scalable kein OCO, daher nur der Stop als Order)
    tp1, tp2 = (pos.get("tp1"), pos.get("tp2")) if on("ziel") else (None, None)
    hit = (lambda lvl: last["High"] >= lvl) if side == "long" else (lambda lvl: last["Low"] <= lvl)
    if tp2 and hit(tp2):
        return [ExitCheck("verkaufen", f"Ziel bei {tp2:.2f} erreicht", price=float(tp2))]
    if tp1 and not pos.get("tp1_done") and hit(tp1):
        out.append(ExitCheck("teilverkauf", f"Ziel 1 bei {tp1:.2f} erreicht (Regel: Hälfte der Position)",
                             price=float(tp1)))

    # 3. Break-even und Chandelier-Trailing
    entry = float(pos["entry_price"])
    initial_r = abs(entry - float(pos.get("initial_stop") or stop)) or 1e-9
    if side == "long":
        extreme = max(float(pos.get("highest") or entry), float(since["High"].max()))
    else:
        extreme = min(float(pos.get("lowest") or entry), float(since["Low"].min()))
    gain_r = sign * (extreme - entry) / initial_r
    new_stop = stop
    be = hz.get("breakeven_r")
    if be is not None and gain_r >= be and on("nachziehen"):
        new_stop = ratchet(new_stop, entry, side)
    # Trailing-Stop und Trailing-Take-Profit aus dem Profil gelten auch in Horizonten ohne Trailing und unabhängig von
    # der Regel „Stop nachziehen“ der Vorlage: Der Nutzer hat sie selbst eingeschaltet.
    window = since.iloc[-int(hz.get("trail_lookback", 22)):]
    new_stop, regel = trail_stop(new_stop, gain_r, window["High"].to_numpy(), window["Low"].to_numpy(), atr,
                                 trail_rules(hz, k, pos, on("nachziehen")), side)
    close = float(last["Close"])
    eigen = eigenes_trailing(pos)
    if eigen and sign * (close - new_stop) <= 0:
        # Schluss schon hinter dem nachgezogenen Stop (Regel gerade eingeschaltet oder Kurssturz am selben Tag): Eine
        # Stop-Order läge auf der falschen Seite des Kurses. Wie im Backtest: Verkauf zur nächsten Eröffnung.
        out.append(ExitCheck("verkaufen", f"{TRAIL_NAME[regel.art] if regel else 'Nachgezogener Stop'} bei "
                             f"{new_stop:.2f} {'unter' if side == 'long' else 'über'}schritten, Schluss {close:.2f}",
                             price=close))
    if abs(new_stop - stop) > 1e-9:
        name = f" ({TRAIL_NAME[regel.art]}, {regel.k:.1f} × ATR)" if regel and eigen else ""
        out.append(ExitCheck("stop_nachziehen", f"Nachzieh-Regel: Stop {new_stop:.2f} statt {stop:.2f}{name}",
                             new_stop=round(float(new_stop), 4)))

    held = len(since) - 1
    # 4. Trendbruch (optional)
    if hz.get("trend_exit") and on("trendbruch") and np.isfinite(f["ma50"]):
        if side == "long" and close < f["ma50"] and close < entry:
            out.append(ExitCheck("verkaufen", "Trend gebrochen: Schluss unter MA50", price=close))
        if side == "short" and close > f["ma50"] and close > entry:
            out.append(ExitCheck("verkaufen", "Trend gebrochen: Schluss über MA50", price=close))
    # 5. Zeitstops
    if hz.get("stall_days") and on("zeitstop") and held >= hz["stall_days"] and gain_r < 1:
        out.append(ExitCheck("verkaufen", f"Zeitstop: {held} Tage ohne +1 R Fortschritt", price=close))
    if hz.get("underwater_days") and on("zeitstop") and held >= hz["underwater_days"] and sign * (close - entry) < 0:
        out.append(ExitCheck("verkaufen", f"Zeitstop: nach {held} Tagen noch unter Einstieg", price=close))
    if held >= hz["max_days"] and on("zeitstop"):
        out.append(ExitCheck("verkaufen", f"Zeitstop: {held} Handelstage gehalten (Horizont {hz['max_days']})",
                             price=close))
    if not out:
        out.append(ExitCheck("halten", "keine Regel ausgelöst"))
    return out


def eigenes_trailing(plan: dict) -> bool:
    """Hat das Profil Trailing-Stop oder Trailing-Take-Profit eingeschaltet?"""
    return plan.get("trail_from_r") is not None or plan.get("tp_trail_r") is not None


def trail_status(pos: dict, df: pd.DataFrame, feats: pd.DataFrame) -> list[dict]:
    """Stand der eigenen Nachzieh-Regeln für die Anzeige: je Regel Startkurs, ob sie läuft, und Abstand in ATR und in
    Handelswährung (für die Trailing-Stop-Order beim Broker). Leer, wenn das Profil nichts eingeschaltet hat."""
    if not eigenes_trailing(pos) or pos.get("stop") is None:
        return []
    hz = config.horizon(pos["horizon"])
    since = df[df.index >= pd.Timestamp(pos["entry_date"])]
    entry, long = float(pos["entry_price"]), pos["side"] == "long"
    r = abs(entry - float(pos.get("initial_stop") or pos["stop"]))
    if since.empty or r <= 0:
        return []
    atr = float(feats[atr_col(pos["horizon"])].loc[since.index[-1]])
    extrem = (max(float(pos.get("highest") or entry), float(since["High"].max())) if long
              else min(float(pos.get("lowest") or entry), float(since["Low"].min())))
    gain_r = (extrem - entry if long else entry - extrem) / r
    regeln = trail_rules(hz, float(pos.get("k") or hz["k_default"]), pos, vorlage=False)
    return [{"art": x.art, "name": TRAIL_NAME[x.art], "ab_r": x.ab_r, "k": x.k, "aktiv": gain_r >= x.ab_r,
             "start": round(entry + (1 if long else -1) * x.ab_r * r, 4),
             "abstand": round(x.k * atr, 4) if np.isfinite(atr) else None} for x in regeln]


def trail_path(df: pd.DataFrame, feats: pd.DataFrame, horizon: str, k: float, side: str = "long",
               entry_date: str | None = None, entry: float | None = None, stop: float | None = None,
               plan: dict | None = None) -> tuple[pd.Series, bool, float]:
    """Trailing-Stop-Linie für den Chart. Gibt (Linie, gehört zur Strategie, k) zurück.

    Mit Einstieg (Position): Tag für Tag dieselbe Regel wie check_position (Break-even, Chandelier ab
    trail_from_r, nur nachziehen), Start beim Einstiegs-Stop. Ohne Einstieg (Signal): reiner Chandelier,
    Hoch der letzten trail_lookback Tage − k·ATR, also wo ein nachgezogener Stop jeweils läge.
    Horizonte ohne Trailing (Mittel, Ausstieg über Halteband) bekommen die Chandelier-Variante aus dem
    Backtest (k 3) als reine Info-Linie: zweiter Rückgabewert False.
    `plan`: Trailing-Einstellungen des Profils wie in trail_rules; damit gehört die Linie in jedem Horizont dazu.
    """
    hz = config.horizon(horizon)
    plan = plan or {}
    strategy = bool(hz.get("trailing")) or eigenes_trailing(plan)
    regeln = trail_rules(hz, k, plan)
    if not strategy:
        k = 3.0
        regeln = [TrailRule("stop", 0.0, k)]
    elif regeln:
        k = regeln[0].k
    lb = int(hz.get("trail_lookback", 22))
    atr = feats[atr_col(horizon)]
    sign = 1 if side == "long" else -1
    if entry_date is None or entry is None or stop is None:
        ext = (df["High"].rolling(lb, min_periods=1).max() if side == "long"
               else df["Low"].rolling(lb, min_periods=1).min())
        return (ext - sign * k * atr).rename("trail"), strategy, k
    out = pd.Series(np.nan, index=df.index, name="trail")
    initial_r = abs(entry - stop) or 1e-9
    be = hz.get("breakeven_r") if strategy else None
    cur = float(stop)
    idx = np.flatnonzero(df.index >= pd.Timestamp(entry_date))
    for i in idx:
        win = df.iloc[idx[0]:i + 1]
        extreme = (max(entry, float(win["High"].max())) if side == "long"
                   else min(entry, float(win["Low"].min())))
        gain_r = sign * (extreme - entry) / initial_r
        if be is not None and gain_r >= be:
            cur = ratchet(cur, entry, side)
        w = win.iloc[-lb:]
        cur, _ = trail_stop(cur, gain_r, w["High"].to_numpy(), w["Low"].to_numpy(), float(atr.iloc[i]), regeln, side)
        out.iloc[i] = cur
    return out, strategy, k
