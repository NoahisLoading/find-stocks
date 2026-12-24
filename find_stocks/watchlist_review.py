"""Watchlist-Reviewer: Pydantic-Kontrakt für Eingabe und Ausgabe des Prüf-Prompts.

Der Prompt (`config/watchlist_review_prompt.md`) lässt ein Sprachmodell eine bestehende Watchlist gegen das
Tool-Universum prüfen. Damit das Modell nichts erfindet, wird die Antwort hier hart geprüft:

- Form: erlaubte Actions, Thesis-Status, Datum je Quelle, keine Zusatzfelder (`ReviewOutput`).
- Closed World: jeder Ticker, Kurs, Delta, Sektor, Faktor-Tag und jede Quelle muss aus `tool_universe` bzw.
  `recent_news` stammen; Ersatzkandidaten kommen aus dem Universum und nicht aus der alten Liste.
- Gates: Listengröße, Sektor-Cap und Faktor-Anteil werden aus der finalen Liste nachgerechnet. Ein verletztes
  Gate ist erlaubt, muss aber im `risk_gate_report` als `false` stehen und begründet sein.
- Konsistenz: `stayed_with_prior_list` genau dann `true`, wenn die Tickermenge gleich blieb; Quellen älter als
  `stale_after_days` tragen `stale_flag: true`; Markdown-Tabelle und JSON nennen dieselben Ticker und Actions.

Die Checks, die die Eingabe brauchen, laufen über den Pydantic-Kontext:
`ReviewOutput.model_validate(daten, context={"input": review_input})` oder bequemer `validate_output(...)`.
Alle gefundenen Fehler kommen gesammelt in einer Meldung zurück, damit man sie dem Modell zur Korrektur
zurückgeben kann.

Schemas neu schreiben: `python -m find_stocks.watchlist_review schema`.
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

CONFIG_DIR = Path(__file__).parent / "config"
PROMPT_PATH = CONFIG_DIR / "watchlist_review_prompt.md"
INPUT_SCHEMA_PATH = CONFIG_DIR / "watchlist_review_input.schema.json"
OUTPUT_SCHEMA_PATH = CONFIG_DIR / "watchlist_review_output.schema.json"

# Toleranz beim Nachrechnen der Faktor-Anteile (das Modell rundet) und beim Abgleich von Kursen/Deltas.
SHARE_TOL = 0.011
_TICKER_RE = r"^[A-Z0-9][A-Z0-9.&\-]{0,14}$"   # & für M&M.NS (Nifty 50)

Ticker = Annotated[str, Field(pattern=_TICKER_RE, description="Börsenkürzel in Großbuchstaben, z. B. GOOGL oder SAP.DE")]
Currency = Literal["EUR", "USD"]


def prompt() -> str:
    """Systemprompt des Watchlist-Reviewers."""
    return PROMPT_PATH.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------------------------------------
# Eingabe-Kontrakt (vom Tool injiziert)
# ---------------------------------------------------------------------------------------------------------

class RiskGates(BaseModel):
    model_config = ConfigDict(extra="forbid")

    watchlist_size: int = Field(5, ge=1, le=50, description="Exakte Zielgröße der Watchlist")
    max_per_sector: int = Field(2, ge=1, description="Maximale Anzahl Titel je Sektor")
    max_single_factor_share: float = Field(0.40, gt=0, le=1, description="Maximaler Anteil eines Faktors über die Liste")
    max_stale_sources_per_position: int = Field(
        1, ge=0, description="Mehr veraltete Quellen als das: ein KEEP muss in den Hinweisen begründet werden")
    stale_after_days: int = Field(30, ge=1, description="Quellen älter als so viele Tage gelten als veraltet")
    min_fcf_or_quality_check: bool = Field(False, description="Bilanz-/Cashflow-Prüfung verlangen")

    @classmethod
    def fuer_kapital(cls, kapital: float, **abweichend) -> RiskGates:
        """Gates passend zur Depotgröße, damit die Watchlist nicht mehr Titel hat, als das Depot halten soll.

        Größe nach `limits.base_positions` (ohne die Regel für kleine Depots), mindestens 3: unter 1.000 € 3,
        bis 5.000 € 5, bis 25.000 € 8 (`max_open_positions`), darüber 10. Sektor-Cap 1 bis 3 Titel, 2 bis 9, ab 10 drei.
        Faktor-Anteil so, dass höchstens 1 (bis 3 Titel), 2 (bis 5) oder 3 Titel einen Faktor teilen.
        """
        from .limits import base_positions

        n = max(3, int(base_positions(float(kapital))))
        sektor = 1 if n <= 3 else (2 if n < 10 else 3)
        je_faktor = 1 if n <= 3 else (2 if n <= 5 else 3)
        werte = {"watchlist_size": n, "max_per_sector": sektor, "max_single_factor_share": je_faktor / n}
        werte.update(abweichend)
        return cls(**werte)


class UniverseItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: Ticker
    name: str | None = None
    sector: str | None = None
    industry: str | None = None
    price: float | None = Field(None, gt=0)
    currency: str | None = Field(None, pattern=r"^([A-Z]{3}|GBp)$")
    delta_1m_pct: float | None = None
    delta_ytd_pct: float | None = None
    forward_pe: float | None = None
    ev_ebitda: float | None = None
    fcf_yield_pct: float | None = None
    net_debt_to_ebitda: float | None = None
    factor_tags: list[str] = Field(default_factory=list)
    liquidity_flag: Literal["ok", "low", "n/a"] | None = None
    data_as_of: date | None = None


class NewsItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: Ticker
    headline: str = Field(min_length=1)
    source: str = Field(min_length=1)
    published_at: date
    summary: str | None = None
    sentiment_or_event_type: str | None = None


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of_date: date
    horizon: str = Field(min_length=1, examples=["12M / 2027"])
    base_currency: Currency
    current_watchlist: list[Ticker] = Field(min_length=1)
    tool_universe: list[UniverseItem] = Field(min_length=1)
    recent_news: list[NewsItem] = Field(default_factory=list)
    risk_gates: RiskGates = Field(default_factory=RiskGates)

    @field_validator("current_watchlist")
    @classmethod
    def _watchlist_unique(cls, v: list[str]) -> list[str]:
        dup = sorted(t for t, n in Counter(v).items() if n > 1)
        if dup:
            raise ValueError(f"Ticker doppelt in current_watchlist: {', '.join(dup)}")
        return v

    @model_validator(mode="after")
    def _closed_world(self) -> ReviewInput:
        problems = []
        dup = sorted(t for t, n in Counter(u.ticker for u in self.tool_universe).items() if n > 1)
        if dup:
            problems.append(f"Ticker doppelt in tool_universe: {', '.join(dup)}")
        known = set(self.universe) | set(self.current_watchlist)
        for n in self.recent_news:
            if n.ticker not in known:
                problems.append(f"recent_news nennt {n.ticker}, der weder im Universum noch auf der Watchlist steht")
            if n.published_at > self.as_of_date:
                problems.append(f"recent_news {n.ticker} '{n.headline}' liegt nach as_of_date ({n.published_at})")
        for u in self.tool_universe:
            if u.data_as_of and u.data_as_of > self.as_of_date:
                problems.append(f"tool_universe {u.ticker}: data_as_of {u.data_as_of} liegt nach as_of_date")
        if problems:
            raise ValueError("; ".join(problems))
        return self

    @property
    def universe(self) -> dict[str, UniverseItem]:
        return {u.ticker: u for u in self.tool_universe}

    def news_for(self, ticker: str) -> list[NewsItem]:
        return [n for n in self.recent_news if n.ticker == ticker]


# ---------------------------------------------------------------------------------------------------------
# Ausgabe (JSON-Payload des Modells)
# ---------------------------------------------------------------------------------------------------------

class Action(str, Enum):
    KEEP = "KEEP"
    WATCH_PULLBACK = "WATCH_PULLBACK"
    TRIM_OR_EXIT = "TRIM_OR_EXIT"
    REPLACE = "REPLACE"


REPLACEABLE = {Action.TRIM_OR_EXIT, Action.REPLACE}


class ThesisStatus(str, Enum):
    intact = "intact"
    challenged = "challenged"
    stale = "stale"
    extended = "extended"


class PriceSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    price: float | None = Field(None, gt=0)
    currency: str | None = Field(None, pattern=r"^([A-Z]{3}|GBp)$", description="Währung des Instruments laut Universum")
    delta_1m_pct: float | None = None
    delta_ytd_pct: float | None = None


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")

    headline: str = Field(min_length=1)
    source: str = Field(min_length=1)
    published_at: date = Field(description="Pflicht: jede Quelle trägt ein Datum (YYYY-MM-DD)")
    stale_flag: bool


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: Ticker
    action: Action
    role: str = Field(min_length=1, examples=["core_tech"])
    sector: str = Field(min_length=1, description="Sektor laut Universum oder 'n/a'")
    price_snapshot: PriceSnapshot
    factor_tags: list[str] = Field(default_factory=list)
    thesis_status: ThesisStatus
    rationale: str = Field(min_length=1)
    main_risk: str = Field(min_length=1)
    execution_rule: str = Field(min_length=1)
    data_gaps: list[str] = Field(default_factory=list)
    sources: list[Source] = Field(default_factory=list)


class Replacement(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    out: Ticker
    in_: Ticker = Field(alias="in")
    reason: str = Field(min_length=1)
    gate_impact: str = Field(min_length=1)

    @model_validator(mode="after")
    def _not_same(self) -> Replacement:
        if self.out == self.in_:
            raise ValueError(f"Ersatz {self.out} -> {self.in_}: out und in sind gleich")
        return self


class RiskGateReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    watchlist_size_ok: bool
    sector_cap_ok: bool
    factor_concentration_ok: bool
    sector_counts: dict[str, int] = Field(default_factory=dict)
    factor_shares_approx: dict[str, float] = Field(default_factory=dict)
    violations_or_notes: list[str] = Field(default_factory=list)


class ReviewOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", title="WatchlistReviewOutput")

    as_of_date: date
    horizon: str = Field(min_length=1)
    base_currency: Currency
    stayed_with_prior_list: bool
    executive_summary: str = Field(min_length=1)
    positions: list[Position] = Field(min_length=1)
    replacements: list[Replacement] = Field(default_factory=list)
    risk_gate_report: RiskGateReport

    @field_validator("executive_summary")
    @classmethod
    def _max_three_sentences(cls, v: str) -> str:
        sentences = [s for s in re.split(r"(?<=[.!?])\s+", v.strip()) if s]
        if len(sentences) > 3:
            raise ValueError(f"executive_summary hat {len(sentences)} Sätze, erlaubt sind höchstens 3")
        return v

    # Checks ohne Eingabe: Struktur der Liste in sich
    @model_validator(mode="after")
    def _self_consistent(self) -> ReviewOutput:
        problems = []
        tickers = [p.ticker for p in self.positions]
        dup = sorted(t for t, n in Counter(tickers).items() if n > 1)
        if dup:
            problems.append(f"Ticker doppelt in positions: {', '.join(dup)}")
        by = {p.ticker: p for p in self.positions}
        outs = [r.out for r in self.replacements]
        ins = [r.in_ for r in self.replacements]
        for t, n in Counter(outs).items():
            if n > 1:
                problems.append(f"{t} wird mehrfach ersetzt")
        for t, n in Counter(ins).items():
            if n > 1:
                problems.append(f"{t} ist mehrfach Ersatzkandidat")
        for r in self.replacements:
            p = by.get(r.out)
            if p is None:
                problems.append(f"Ersatz: {r.out} steht nicht in positions")
            elif p.action not in REPLACEABLE:
                problems.append(f"Ersatz: {r.out} hat Action {p.action.value}; ersetzt werden dürfen nur "
                                f"TRIM_OR_EXIT oder REPLACE")
            if r.in_ not in by:
                problems.append(f"Ersatz: neuer Titel {r.in_} fehlt als eigene Position in positions")
            if r.in_ in outs:
                problems.append(f"Ersatz: {r.in_} wird gleichzeitig hinein- und herausgenommen")
        for p in self.positions:
            if p.action == Action.REPLACE and p.ticker not in outs:
                problems.append(f"{p.ticker} hat Action REPLACE, aber keinen Eintrag in replacements")
        rep = self.risk_gate_report
        failed = [n for n, ok in (("watchlist_size_ok", rep.watchlist_size_ok), ("sector_cap_ok", rep.sector_cap_ok),
                                  ("factor_concentration_ok", rep.factor_concentration_ok)) if not ok]
        if failed and not rep.violations_or_notes:
            problems.append(f"Gate verletzt ({', '.join(failed)}), aber violations_or_notes ist leer")
        if problems:
            raise ValueError("; ".join(problems))
        return self

    # Checks gegen die Eingabe (nur mit context={"input": ReviewInput})
    @model_validator(mode="after")
    def _against_input(self, info: ValidationInfo) -> ReviewOutput:
        inp = (info.context or {}).get("input")
        if inp is None:
            return self
        if not isinstance(inp, ReviewInput):
            inp = ReviewInput.model_validate(inp)
        problems = check_against_input(self, inp)
        if problems:
            raise ValueError("; ".join(problems))
        return self

    @property
    def final_watchlist(self) -> list[str]:
        """Finale Liste: alle Positionen ohne die herausgenommenen Ticker, in Reihenfolge von positions."""
        outs = {r.out for r in self.replacements}
        return [p.ticker for p in self.positions if p.ticker not in outs]


# ---------------------------------------------------------------------------------------------------------
# Nachrechnen und Abgleich
# ---------------------------------------------------------------------------------------------------------

def sector_counts(positions: list[Position]) -> dict[str, int]:
    return dict(Counter(p.sector for p in positions))


def factor_shares(positions: list[Position]) -> dict[str, float]:
    if not positions:
        return {}
    c = Counter(tag for p in positions for tag in set(p.factor_tags))
    return {tag: n / len(positions) for tag, n in c.items()}


def _close(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-3, abs_tol=0.01)


def check_against_input(out: ReviewOutput, inp: ReviewInput) -> list[str]:
    """Alle Regeln, die die Eingabe brauchen. Gibt die Liste der Verstöße zurück (leer = in Ordnung)."""
    problems: list[str] = []
    gates = inp.risk_gates
    uni = inp.universe
    prior = inp.current_watchlist

    if out.as_of_date != inp.as_of_date:
        problems.append(f"as_of_date {out.as_of_date} weicht von der Eingabe ({inp.as_of_date}) ab")
    if out.horizon != inp.horizon:
        problems.append(f"horizon '{out.horizon}' weicht von der Eingabe ('{inp.horizon}') ab")
    if out.base_currency != inp.base_currency:
        problems.append(f"base_currency {out.base_currency} weicht von der Eingabe ({inp.base_currency}) ab")

    by = {p.ticker: p for p in out.positions}
    missing = [t for t in prior if t not in by]
    if missing:
        problems.append(f"Bestands-Audit unvollständig, keine Position für: {', '.join(missing)}")

    ins = {r.in_ for r in out.replacements}
    for r in out.replacements:
        if r.in_ not in uni:
            problems.append(f"Ersatz {r.in_} stammt nicht aus tool_universe")
        if r.in_ in prior:
            problems.append(f"Ersatz {r.in_} steht schon auf current_watchlist")
        if r.out not in prior:
            problems.append(f"Ersatz: {r.out} stand nicht auf current_watchlist")
    for p in out.positions:
        if p.ticker not in prior and p.ticker not in ins:
            problems.append(f"{p.ticker} ist weder auf current_watchlist noch Ersatzkandidat")

    # Closed World je Position
    for p in out.positions:
        problems += _check_position(p, uni.get(p.ticker), inp)

    # Kontinuität
    final = out.final_watchlist
    same = set(final) == set(prior)
    if out.stayed_with_prior_list != same:
        problems.append(f"stayed_with_prior_list ist {str(out.stayed_with_prior_list).lower()}, die Tickermenge "
                        f"ist aber {'gleich' if same else 'verändert'} ({', '.join(final)} gegen {', '.join(prior)})")

    # Gates nachrechnen
    final_pos = [by[t] for t in final]
    rep = out.risk_gate_report
    size_ok = len(final) == gates.watchlist_size
    if rep.watchlist_size_ok != size_ok:
        problems.append(f"watchlist_size_ok ist {str(rep.watchlist_size_ok).lower()}, die finale Liste hat aber "
                        f"{len(final)} statt {gates.watchlist_size} Titel")

    sc = sector_counts(final_pos)
    over = {s: n for s, n in sc.items() if n > gates.max_per_sector}
    if rep.sector_cap_ok != (not over):
        detail = ", ".join(f"{s} {n}" for s, n in over.items()) or "kein Sektor über dem Cap"
        problems.append(f"sector_cap_ok ist {str(rep.sector_cap_ok).lower()}, nachgerechnet bei max_per_sector "
                        f"{gates.max_per_sector}: {detail}")
    if rep.sector_counts != sc:
        problems.append(f"sector_counts {rep.sector_counts} passt nicht zur finalen Liste {sc}")

    fs = factor_shares(final_pos)
    too_big = {f: s for f, s in fs.items() if s > gates.max_single_factor_share + 1e-9}
    if rep.factor_concentration_ok != (not too_big):
        detail = ", ".join(f"{f} {s:.0%}" for f, s in too_big.items()) or "kein Faktor über dem Limit"
        problems.append(f"factor_concentration_ok ist {str(rep.factor_concentration_ok).lower()}, nachgerechnet bei "
                        f"max_single_factor_share {gates.max_single_factor_share:.0%}: {detail}")
    for f, s in rep.factor_shares_approx.items():
        if abs(fs.get(f, 0.0) - s) > SHARE_TOL:
            problems.append(f"factor_shares_approx[{f}] = {s} passt nicht zur finalen Liste ({fs.get(f, 0.0):.2f})")
    for f, s in too_big.items():
        if f not in rep.factor_shares_approx:
            problems.append(f"factor_shares_approx fehlt der Faktor über dem Limit: {f} ({s:.2f})")

    # Veraltete Quellen bei KEEP müssen in den Hinweisen auftauchen
    notes = " ".join(rep.violations_or_notes)
    for p in final_pos:
        n_stale = sum(s.stale_flag for s in p.sources)
        if p.action == Action.KEEP and n_stale > gates.max_stale_sources_per_position and p.ticker not in notes:
            problems.append(f"{p.ticker}: KEEP mit {n_stale} veralteten Quellen (Limit "
                            f"{gates.max_stale_sources_per_position}) ohne Hinweis in violations_or_notes")
    return problems


_SNAPSHOT_FIELDS = ("price", "currency", "delta_1m_pct", "delta_ytd_pct")


def _check_position(p: Position, u: UniverseItem | None, inp: ReviewInput) -> list[str]:
    problems: list[str] = []
    t = p.ticker
    if u is None:
        # Ticker der alten Liste ohne Daten im Universum: alles null, Lücke dokumentiert.
        if any(getattr(p.price_snapshot, f) is not None for f in _SNAPSHOT_FIELDS):
            problems.append(f"{t}: nicht im Universum, price_snapshot muss null sein")
        if p.factor_tags:
            problems.append(f"{t}: nicht im Universum, factor_tags müssen leer sein")
        if not p.data_gaps:
            problems.append(f"{t}: nicht im Universum, data_gaps muss das dokumentieren")
    else:
        for f in _SNAPSHOT_FIELDS:
            got, want = getattr(p.price_snapshot, f), getattr(u, f)
            if want is None:
                if got is not None:
                    problems.append(f"{t}: price_snapshot.{f} = {got} steht nicht im Universum (erfunden)")
                if f not in p.data_gaps:
                    problems.append(f"{t}: {f} fehlt im Universum, gehört in data_gaps")
            elif got is not None:
                ok = got == want if f == "currency" else _close(float(got), float(want))
                if not ok:
                    problems.append(f"{t}: price_snapshot.{f} = {got} weicht vom Universum ({want}) ab")
        if u.sector is None:
            if p.sector != "n/a":
                problems.append(f"{t}: Sektor fehlt im Universum, sector muss 'n/a' sein")
        elif p.sector != u.sector:
            problems.append(f"{t}: sector '{p.sector}' weicht vom Universum ('{u.sector}') ab")
        extra = sorted(set(p.factor_tags) - set(u.factor_tags))
        if extra:
            problems.append(f"{t}: factor_tags {', '.join(extra)} stehen nicht im Universum")
        if inp.risk_gates.min_fcf_or_quality_check:
            for f in ("fcf_yield_pct", "net_debt_to_ebitda"):
                if getattr(u, f) is None and f not in p.data_gaps:
                    problems.append(f"{t}: Qualitätsprüfung verlangt, {f} fehlt und steht nicht in data_gaps")

    news = inp.news_for(t)
    for s in p.sources:
        match = [n for n in news if n.headline == s.headline]
        if not match:
            problems.append(f"{t}: Quelle '{s.headline}' steht nicht in recent_news")
            continue
        n = match[0]
        if s.published_at != n.published_at:
            problems.append(f"{t}: Quelle '{s.headline}' hat Datum {s.published_at}, recent_news sagt {n.published_at}")
        if s.source != n.source:
            problems.append(f"{t}: Quelle '{s.headline}' nennt '{s.source}', recent_news sagt '{n.source}'")
        age = (inp.as_of_date - s.published_at).days
        if age > inp.risk_gates.stale_after_days and not s.stale_flag:
            problems.append(f"{t}: Quelle '{s.headline}' ist {age} Tage alt (Limit {inp.risk_gates.stale_after_days}), "
                            f"stale_flag muss true sein")
    return problems


# ---------------------------------------------------------------------------------------------------------
# Antwort des Modells auswerten (Markdown-Bericht + genau ein json-Block)
# ---------------------------------------------------------------------------------------------------------

_JSON_BLOCK = re.compile(r"```json\s*\n(.*?)\n```", re.DOTALL)


class ReviewResponseError(ValueError):
    pass


def extract_json(text: str) -> dict:
    blocks = _JSON_BLOCK.findall(text)
    if len(blocks) != 1:
        raise ReviewResponseError(f"Antwort muss genau einen json-Block enthalten, gefunden: {len(blocks)}")
    try:
        return json.loads(blocks[0])
    except json.JSONDecodeError as e:
        raise ReviewResponseError(f"json-Block ist kein gültiges JSON: {e}") from e


def table_rows(text: str) -> dict[str, str]:
    """Ticker -> Action aus der Markdown-Tabelle `Ticker | Action | ...` (vor dem json-Block)."""
    head = text.split("```json", 1)[0]
    rows: dict[str, str] = {}
    in_table = False
    for line in head.splitlines():
        cells = [c.strip().strip("*` ") for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0].lower() == "ticker" and cells[1].lower() == "action":
            in_table = True
            continue
        if not in_table:
            continue
        if not line.strip().startswith("|"):
            in_table = False
            continue
        if set(cells[0]) <= set("-: "):
            continue
        rows[cells[0]] = cells[1]
    return rows


def validate_output(data: dict | str, inp: ReviewInput | dict) -> ReviewOutput:
    if not isinstance(inp, ReviewInput):
        inp = ReviewInput.model_validate(inp)
    if isinstance(data, str):
        return ReviewOutput.model_validate_json(data, context={"input": inp})
    return ReviewOutput.model_validate(data, context={"input": inp})


def parse_response(text: str, inp: ReviewInput | dict) -> ReviewOutput:
    """Komplette Modellantwort prüfen: JSON-Block gegen Schema und Eingabe, Tabelle gegen JSON."""
    out = validate_output(extract_json(text), inp)
    rows = table_rows(text)
    if not rows:
        raise ReviewResponseError("Markdown-Tabelle 'Ticker | Action | ...' fehlt")
    want = {p.ticker: p.action.value for p in out.positions}
    if rows != want:
        only_t = sorted(set(rows) - set(want))
        only_j = sorted(set(want) - set(rows))
        diff = sorted(t for t in set(rows) & set(want) if rows[t] != want[t])
        parts = []
        if only_t:
            parts.append(f"nur in der Tabelle: {', '.join(only_t)}")
        if only_j:
            parts.append(f"nur im JSON: {', '.join(only_j)}")
        if diff:
            parts.append("Action abweichend: " + ", ".join(f"{t} {rows[t]} gegen {want[t]}" for t in diff))
        raise ReviewResponseError("Tabelle und JSON passen nicht zusammen: " + "; ".join(parts))
    return out


# ---------------------------------------------------------------------------------------------------------
# JSON-Schemas
# ---------------------------------------------------------------------------------------------------------

def input_schema() -> dict:
    return ReviewInput.model_json_schema()


def output_schema() -> dict:
    return ReviewOutput.model_json_schema(by_alias=True)


def _dump(schema: dict) -> str:
    return json.dumps(schema, ensure_ascii=False, indent=2) + "\n"


def write_schemas() -> list[Path]:
    INPUT_SCHEMA_PATH.write_text(_dump(input_schema()), encoding="utf-8")
    OUTPUT_SCHEMA_PATH.write_text(_dump(output_schema()), encoding="utf-8")
    return [INPUT_SCHEMA_PATH, OUTPUT_SCHEMA_PATH]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["schema"]:
        for p in write_schemas():
            print(p)
        return 0
    if argv[:1] == ["check"] and len(argv) == 3:
        inp = ReviewInput.model_validate_json(Path(argv[1]).read_text(encoding="utf-8"))
        text = Path(argv[2]).read_text(encoding="utf-8")
        out = parse_response(text, inp) if "```json" in text else validate_output(text, inp)
        print("in Ordnung, finale Liste:", ", ".join(out.final_watchlist))
        return 0
    print("Aufruf: python -m find_stocks.watchlist_review schema | check <eingabe.json> <antwort.md|.json>")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
