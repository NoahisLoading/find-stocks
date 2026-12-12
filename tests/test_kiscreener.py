"""KI-Screener: Filterplan von Claude (hier gefälscht) wird nur auf echte Zeilen angewendet."""
import json
from types import SimpleNamespace

from find_stocks.web import kiscreener


class FakeClient:
    def __init__(self, plan):
        self.plan, self.calls = plan, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=json.dumps(self.plan))])


ROWS = [
    {"ticker": "A", "name": "Alpha", "market": "us", "sector": "Technologie", "revenue_growth": 0.30, "trailing_pe": 18, "near_high": 95, "own": False, "signal": "long"},
    {"ticker": "B", "name": "Beta", "market": "us", "sector": "Technologie", "revenue_growth": 0.25, "trailing_pe": 40, "near_high": 97, "own": True, "signal": None},
    {"ticker": "C", "name": "Gamma", "market": "de", "sector": "Industrie", "revenue_growth": 0.40, "trailing_pe": 12, "near_high": 80, "own": False, "signal": None},
    {"ticker": "D", "name": "Delta", "market": "us", "sector": "Technologie", "revenue_growth": None, "trailing_pe": 10, "near_high": 99, "own": False, "signal": None},
]


def test_plan_and_apply_only_filters_real_rows():
    plan = {"filters": [{"field": "sector", "op": "=", "value": "Technologie"},
                        {"field": "revenue_growth", "op": ">=", "value": "0.2"},
                        {"field": "trailing_pe", "op": "<=", "value": "30"}],
            "sort_field": "revenue_growth", "sort_desc": True, "limit": 25,
            "explanation": "Tech, Umsatz +20 %, KGV bis 30.", "not_possible": ""}
    fc = FakeClient(plan)
    p = kiscreener.plan("günstige Techwerte mit Wachstum", ["Technologie", "Industrie"], ["USA"], client=fc)
    assert [r["ticker"] for r in kiscreener.apply(ROWS, p)] == ["A"]      # D ohne Umsatzwert fällt raus
    kw = fc.calls[0]
    assert kw["output_config"]["format"]["type"] == "json_schema" and "Technologie" in kw["system"]
    assert "ROWS" not in kw["system"] and "Alpha" not in kw["system"]      # Claude sieht keine Kennzahlen
    assert "Erfinde" in kw["system"] and "vollständig oder aktuell" in kw["system"]


def test_match_bool_exists_contains_and_sort():
    p = {"filters": [{"field": "own", "op": "=", "value": "false"}, {"field": "name", "op": "contains", "value": "a"}],
         "sort_field": "near_high", "sort_desc": True, "limit": 2}
    assert [r["ticker"] for r in kiscreener.apply(ROWS, p)] == ["D", "A"]
    p = {"filters": [{"field": "signal", "op": "exists", "value": ""}], "sort_field": "name", "sort_desc": False, "limit": 10}
    assert [r["ticker"] for r in kiscreener.apply(ROWS, p)] == ["A"]


def test_invalid_claude_filter_is_rejected_instead_of_ignored():
    p = {"filters": [{"field": "not_a_field", "op": ">=", "value": "0"}],
         "sort_field": "name", "sort_desc": False, "limit": 10000,
         "explanation": "", "not_possible": ""}
    try:
        kiscreener.apply(ROWS, p)
    except ValueError as exc:
        assert "unbekannten Filter" in str(exc)
    else:
        raise AssertionError("Ungültiger Claude-Filter wurde stillschweigend ignoriert")


def test_missing_numeric_values_do_not_match_claude_filters():
    p = {"filters": [{"field": "revenue_growth", "op": ">=", "value": "0.2"}],
         "sort_field": "revenue_growth", "sort_desc": True, "limit": 10000,
         "explanation": "", "not_possible": ""}
    assert {r["ticker"] for r in kiscreener.apply(ROWS, p)} == {"A", "B", "C"}


def test_api_key_from_file(home, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert kiscreener.api_key() is None and not kiscreener.status()["available"]
    (home / "anthropic_api_key").write_text("sk-test\n")
    assert kiscreener.api_key() == "sk-test" and kiscreener.status()["available"]
    assert "sk-test" not in json.dumps(kiscreener.status())


def test_describe_readable():
    assert kiscreener.describe({"field": "revenue_growth", "op": ">=", "value": "0.2"}) == "Umsatzwachstum zum Vorjahr ab 20 %"
    assert kiscreener.describe({"field": "cap_eur", "op": ">", "value": "10000000000"}) == "Börsenwert über 10 Mrd. €"
    assert kiscreener.describe({"field": "own", "op": "=", "value": "false"}) == "nicht im eigenen Depot"
