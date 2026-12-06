"""Gebühren und Handelskosten für Trade Republic und Scalable Capital."""
from __future__ import annotations

from dataclasses import dataclass

from . import config


@dataclass
class FeeModel:
    broker: str
    tariff: str
    name: str
    monthly_fee: float
    rules: list[dict]
    trailing_stop: bool
    fractional: bool

    def order_fee(self, order_value: float) -> float:
        """Gebühr für eine einzelne Order (Kauf oder Verkauf)."""
        for rule in sorted(self.rules, key=lambda r: -r["min_order"]):
            if order_value >= rule["min_order"]:
                return float(rule["fee"])
        return float(self.rules[-1]["fee"])

    def round_trip(self, buy_value: float, sell_value: float | None = None) -> float:
        sell_value = buy_value if sell_value is None else sell_value
        return self.order_fee(buy_value) + self.order_fee(sell_value)

    def min_position(self, max_fee_pct: float) -> float:
        """Kleinste Position, bei der Kauf + Verkauf höchstens `max_fee_pct` % kosten."""
        # Iterativ, weil die Gebühr vom Volumen abhängen kann (PRIME+ ab 250 €)
        for value in range(10, 100_001, 10):
            if self.round_trip(value) <= value * max_fee_pct / 100:
                return float(value)
        return 100_000.0


def list_tariffs() -> list[tuple[str, str, str]]:
    out = []
    for bkey, b in config.brokers()["brokers"].items():
        for tkey, t in b["tariffs"].items():
            out.append((bkey, tkey, f"{b['name']} – {t['name']}"))
    return out


def model(broker: str, tariff: str) -> FeeModel:
    brokers = config.brokers()["brokers"]
    if broker not in brokers:
        raise ValueError(f"Unbekannter Broker '{broker}'. Erlaubt: {', '.join(brokers)}")
    tariffs = brokers[broker]["tariffs"]
    if tariff not in tariffs:
        raise ValueError(f"Unbekannter Tarif '{tariff}' für {broker}. Erlaubt: {', '.join(tariffs)}")
    t = tariffs[tariff]
    return FeeModel(broker, tariff, f"{brokers[broker]['name']} {t['name']}", float(t.get("monthly_fee", 0)),
                    t["fee_rules"], bool(t.get("trailing_stop")), bool(t.get("fractional", True)))


def spread_pct(avg_turnover_eur: float | None, market: str) -> float:
    """Geschätzter vollständiger Spread in Prozent (Kauf + Verkauf zusammen kosten etwa diesen Wert)."""
    cfg = config.brokers()
    turnover = avg_turnover_eur or 0.0
    spread = cfg["spread_pct"][-1]["spread"]
    for tier in sorted(cfg["spread_pct"], key=lambda t: -t["min_turnover"]):
        if turnover >= tier["min_turnover"]:
            spread = tier["spread"]
            break
    if market == "us":
        spread += cfg.get("us_spread_extra_pct", 0.0)
    else:   # Auslandswerte in Euro an deutschen Plätzen, oft außerhalb der Heimat-Handelszeit (markets.py)
        from . import markets
        spread += markets.spread_extra(market)
    return float(spread)


def knockout_cost_pct(days: int, ref_rate_pa: float | None = None) -> float:
    """Geschätzte Zusatzkosten eines Turbo Puts in % des Basiswert-Exposures für `days` Kalendertage.

    Finanzierung Turbo Put ≈ Emittenten-Marge − Referenzzins (bei hohen Zinsen günstiger), mit
    Untergrenze `financing_floor_pa` (Emittenten geben Zinsen selten voll weiter, dazu Leihekosten).
    """
    ko = config.brokers()["knockout"]
    fin = ko["financing_margin_pa"]
    if ref_rate_pa is not None:
        fin = max(fin - ref_rate_pa, ko.get("financing_floor_pa", 0.5))
    return fin * days / 365 + ko["spread_pct"]


def trade_costs(fm: FeeModel, position_value: float, turnover_eur: float | None, market: str,
                instrument: str = "aktie", days: int = 0, monthly_trades: int = 4,
                ref_rate_pa: float | None = None) -> dict:
    """Alle Kosten eines geplanten Trades (hin und zurück) in EUR."""
    fees = fm.round_trip(position_value)
    if fm.monthly_fee:
        fees += fm.monthly_fee / max(monthly_trades, 1)  # Abo anteilig auf die Trades verteilen
    spread = position_value * spread_pct(turnover_eur, market) / 100
    extra = 0.0
    if instrument == "knockout":
        extra = position_value * knockout_cost_pct(days, ref_rate_pa) / 100
    total = fees + spread + extra
    return {"fees": round(fees, 2), "spread": round(spread, 2), "ko_costs": round(extra, 2),
            "total": round(total, 2), "pct": round(total / position_value * 100, 3) if position_value else None}
