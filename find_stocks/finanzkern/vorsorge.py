"""Altersvorsorge: Rentenlücke und der Vergleich ETF gegen Riester-Nachfolge, bAV und Basisrente (Rürup).

Reine Rechnung mit deinen Annahmen, keine Empfehlung und keine Steuerberatung. Regeln, soweit sie hier eingehen
(Stand Dezember 2026, jeweils als Eingabe überschreibbar):
- Altersvorsorgedepot (Riester-Nachfolge, ab 2027, Gesetz im Mai 2026 vom Bundesrat beschlossen): Zulage 50 Cent je
  Euro bis 360 Euro Eigenbeitrag, 25 Cent je Euro für weitere bis 1.440 Euro (höchstens 540 Euro), Sonderausgabenabzug
  falls günstiger (hier mit Deckel 2.100 Euro angenommen), Auszahlung nachgelagert besteuert, Standarddepot bis 1 % Kosten.
- bAV (Entgeltumwandlung): bis 8 % der Beitragsgrenze (2026: 8.112 Euro im Jahr) steuerfrei, bis 4 % (4.056 Euro)
  zusätzlich sozialversicherungsfrei; Auszahlung voll steuerpflichtig und mit Kranken- und Pflegebeitrag.
- Basisrente (Rürup): Beiträge zu 100 % absetzbar (Höchstbetrag rund 30.000 Euro, nicht geprüft), Rente zu einem
  Besteuerungsanteil steuerpflichtig (Rentenbeginn 2026: 84 %, jedes Jahr +0,5 Punkte bis 100 % im Jahr 2058).
- ETF: Abgeltungsteuer mit 30 % Teilfreistellung (vergleich.etf_sparplan), Vorabpauschale nicht gerechnet.
Nicht gerechnet: Lebensdauer (Basisrente zahlt lebenslang, die Entnahme hier endet nach der gewählten Dauer),
Beitragsgarantien, Kinderzulage, Kirchensteuer bei Auszahlung, Freibeträge der Krankenversicherung, Rentenanpassung der
Zulagen.
"""
from __future__ import annotations

from . import kredit, vergleich, ziel as zielmod

BBG_2026 = 101_400.0
BAV_STEUERFREI = 0.08 * BBG_2026         # 8.112 Euro im Jahr
BAV_SV_FREI = 0.04 * BBG_2026            # 4.056 Euro im Jahr
SA_DECKEL = 2_100.0


def besteuerungsanteil(rentenbeginn_jahr: int) -> float:
    """Anteil der Basisrente, der steuerpflichtig ist (Anteil, nicht Prozent)."""
    return min(1.0, (82.0 + 0.5 * (rentenbeginn_jahr - 2022)) / 100) if rentenbeginn_jahr >= 2022 else 0.82


def riester_zulage(eigenbeitrag_pa: float) -> float:
    e = max(eigenbeitrag_pa, 0.0)
    return 0.5 * min(e, 360.0) + 0.25 * min(max(e - 360.0, 0.0), 1440.0)


def rente_aus_kapital(kapital: float, rendite_pa: float, jahre: int) -> float:
    """Monatliche Entnahme, die ein Kapital über `jahre` Jahre aufzehrt (Verzinsung nominal p. a.)."""
    if jahre <= 0:
        raise ValueError("Die Auszahlungsdauer muss positiv sein")
    return kredit.rate(kapital, rendite_pa, jahre * 12) if kapital > 0 else 0.0


def kapital_fuer_rente(rente_monat: float, rendite_pa: float, jahre: int) -> float:
    """Kapital, das nötig ist, damit `rente_monat` Euro `jahre` Jahre lang gezahlt werden können."""
    n, m = jahre * 12, rendite_pa / 12
    if rente_monat <= 0:
        return 0.0
    return rente_monat * n if m == 0 else rente_monat * (1 - (1 + m) ** -n) / m


def _sparkapital(monatlich: float, rendite_pa: float, jahre: int) -> float:
    """Sparplan ohne laufende Steuer (steuerlich geförderte Verträge), Beiträge am Monatsende."""
    n, m = jahre * 12, (1 + rendite_pa) ** (1 / 12) - 1
    return monatlich * n if m == 0 else monatlich * ((1 + m) ** n - 1) / m


def luecke(alter: int, rentenalter: int, wunsch_netto: float, gesetzliche_rente_brutto: float, abzug: float,
           inflation: float, rendite_auszahlung: float, auszahlung_jahre: int, rendite_sparen: float,
           church: float = 0.0, start: float = 0.0, dynamik: float = 0.0) -> dict:
    """Wunsch-Nettorente und gesetzliche Rente in heutigen Euro; Lücke, nötiges Kapital und Sparrate."""
    if rentenalter <= alter or wunsch_netto <= 0 or gesetzliche_rente_brutto < 0 or not 0 <= abzug < 1:
        raise ValueError("Bitte Alter, Rentenalter und Beträge prüfen")
    jahre = rentenalter - alter
    gesetzlich_netto = gesetzliche_rente_brutto * (1 - abzug)
    luecke_heute = max(wunsch_netto - gesetzlich_netto, 0.0)
    out = {"jahre_bis_rente": jahre, "gesetzlich_netto_heute": gesetzlich_netto, "luecke_heute": luecke_heute,
           "luecke_nominal": luecke_heute * (1 + inflation) ** jahre,
           "deckung_pct": min(gesetzlich_netto / wunsch_netto * 100, 100.0)}
    # Kapital in heutiger Kaufkraft: reale Verzinsung während der Entnahme
    real = (1 + rendite_auszahlung) / (1 + inflation) - 1
    kap_heute = kapital_fuer_rente(luecke_heute, max(real, 0.0), auszahlung_jahre)
    out["kapital_heute"] = kap_heute
    out["kapital_nominal"] = kap_heute * (1 + inflation) ** jahre
    out["sparrate"] = (zielmod.rate_fuer_ziel(kap_heute, start, rendite_sparen, jahre, dynamik, inflation, church)
                       if kap_heute > 0 else 0.0)
    return out


def _bisect(f, lo: float, hi: float, ziel_wert: float) -> float:
    """Kleinstes x in [lo, hi] mit f(x) >= ziel_wert (f wachsend)."""
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if f(mid) >= ziel_wert else (mid, hi)
    return hi


def vergleich_produkte(aufwand: float, jahre: int, rentenbeginn_jahr: int, rendite: float, kosten_etf: float,
                       kosten_av: float, kosten_bav: float, kosten_rurup: float, t_jetzt: float, t_alter: float,
                       sv_satz: float, az_pct: float, kv_pv_auszahlung: float, rendite_auszahlung: float,
                       auszahlung_jahre: int, inflation: float, church: float = 0.0) -> dict:
    """Gleicher Nettoaufwand je Monat in ETF, Altersvorsorgedepot, bAV und Basisrente; Netto-Rente im Alter."""
    if aufwand <= 0 or jahre <= 0:
        raise ValueError("Aufwand und Jahre müssen positiv sein")
    n = jahre * 12
    out = {}
    # ETF: ganzer Aufwand, Steuer am Ende (Abgeltungsteuer) in vergleich.etf_sparplan
    etf_k = vergleich.etf_sparplan(0.0, [aufwand] * n, rendite - kosten_etf, church).monate[-1]
    out["etf"] = {"name": "ETF-Sparplan", "beitrag": aufwand, "einzahlung_gesamt": aufwand * n, "kapital": etf_k,
                  "netto_faktor": 1.0, "vorteil_pa": 0.0}
    # Altersvorsorgedepot: Eigenbeitrag E so, dass E minus Steuervorteil gleich dem Aufwand ist
    def aufwand_riester(e_monat: float) -> float:
        e = e_monat * 12
        z = riester_zulage(e)
        vorteil = max(min(e + z, SA_DECKEL) * t_jetzt - z, 0.0)
        return (e - vorteil) / 12
    e_monat = _bisect(aufwand_riester, 0.0, 3000.0, aufwand) if aufwand_riester(3000.0) >= aufwand else 3000.0
    z = riester_zulage(e_monat * 12)
    av_k = _sparkapital(e_monat + z / 12, rendite - kosten_av, jahre)
    out["altersvorsorgedepot"] = {"name": "Altersvorsorgedepot (Riester-Nachfolge)", "beitrag": e_monat,
                                  "einzahlung_gesamt": e_monat * n, "kapital": av_k, "netto_faktor": 1 - t_alter,
                                  "vorteil_pa": z + max(min(e_monat * 12 + z, SA_DECKEL) * t_jetzt - z, 0.0)}
    # bAV: Bruttoumwandlung B, Aufwand = B * (1 - t - SV-Anteil), Arbeitgeberzuschuss auf die Umwandlung
    def aufwand_bav(b_monat: float) -> float:
        b = b_monat * 12
        sv = sv_satz * min(b, BAV_SV_FREI) + 0.0           # nur bis 4 % der Beitragsgrenze sozialversicherungsfrei
        sv_pflichtig_teil = max(min(b, BAV_STEUERFREI) - BAV_SV_FREI, 0.0)
        steuerfrei = min(b, BAV_STEUERFREI)
        return (b - steuerfrei * t_jetzt - sv - 0.0 * sv_pflichtig_teil) / 12
    b_monat = _bisect(aufwand_bav, 0.0, BAV_STEUERFREI / 12 * 1.5, aufwand) if aufwand_bav(BAV_STEUERFREI / 12 * 1.5) >= aufwand \
        else BAV_STEUERFREI / 12 * 1.5
    b = b_monat * 12
    az = az_pct * min(b, BAV_SV_FREI)
    bav_k = _sparkapital(b_monat + az / 12, rendite - kosten_bav, jahre)
    out["bav"] = {"name": "Betriebliche Altersvorsorge (Entgeltumwandlung)", "beitrag": b_monat,
                  "einzahlung_gesamt": aufwand * n, "kapital": bav_k, "netto_faktor": 1 - t_alter - kv_pv_auszahlung,
                  "vorteil_pa": b - aufwand * 12 + az, "brutto_umwandlung": b_monat}
    # Basisrente: Beitrag R, 100 % absetzbar
    r_monat = aufwand / (1 - t_jetzt)
    ru_k = _sparkapital(r_monat, rendite - kosten_rurup, jahre)
    ba = besteuerungsanteil(rentenbeginn_jahr)
    out["basisrente"] = {"name": "Basisrente (Rürup)", "beitrag": r_monat, "einzahlung_gesamt": aufwand * n,
                         "kapital": ru_k, "netto_faktor": 1 - ba * t_alter, "vorteil_pa": (r_monat - aufwand) * 12,
                         "besteuerungsanteil_pct": ba * 100}
    real = (1 + rendite_auszahlung) / (1 + inflation) - 1
    for k, p in out.items():
        brutto = rente_aus_kapital(p["kapital"], max(rendite_auszahlung, 0.0), auszahlung_jahre)
        p["rente_brutto"] = brutto
        p["rente_netto"] = brutto * p["netto_faktor"]
        p["rente_netto_heute"] = p["rente_netto"] / (1 + inflation) ** jahre
    return {"produkte": out, "real_auszahlung": real}
