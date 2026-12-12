"""Rechtliche Leitplanke: Die App meldet Fakten zu eigenen Regeln, sie rät nicht zu Kauf, Verkauf oder Halten.

Hintergrund: Ein Hinweis zu einem bestimmten Wertpapier, gestützt auf Depot oder Vermögen eines Nutzers, wäre
Anlageberatung (§ 1 Abs. 1a Nr. 1a KWG, Erlaubnis der BaFin). Darum stehen in Nutzertexten keine Aufforderungen
wie „Verkaufen“, „Verkauf erwägen“ oder „Nicht kaufen“, sondern „Regel ausgelöst“ mit Kurs und Marke.
Neue Texte bitte so schreiben, dass dieser Test grün bleibt.
"""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "find_stocks"
FILES = ["web/static/app.js", "web/static/index.html", "scanner.py", "exits.py", "push.py", "rules.py",
         "tradejournal.py", "autopilot.py", "cli.py", "web/server.py", "web/einstieg.py", "web/kurzvorsignal.py", "web/kerncheck.py", "web/kernplan.py",
         "web/signale_oeffentlich.py"]

# Aufforderungen und Rat, die in Nutzertexten nicht vorkommen dürfen
VERBOTEN = [
    (r"erwägen", "Rat („… erwägen“)"),
    (r"[Nn]icht (hinterher)?kaufen", "Kaufverbot als Rat"),
    (r"Empfehlung der App", "App als Empfehlungsgeber"),
    (r"status\(\"(Verkaufen|Halten|Kaufen|Teilverkauf)\"", "Handlungsstatus statt Regelstand"),
    (r"halbe Position verkaufen", "Verkaufsaufforderung"),
    (r"nachziehen sollst", "Aufforderung"),
    (r"Verkaufen laut", "Verkaufsaufforderung"),
    (r"Guter Einstieg|Zu teuer", "Urteil über einen Kauf"),
    (r"\bvorher schließen\b|\bhalbieren\b", "Rat zur Positionsgröße"),
    (r"könntest du|\blohnt\b|Nichts zu tun|in den Kern investieren|Erst im Dezember machen", "Rat statt Rechnung"),
    (r"Wer im Dezember für rund", "Verkaufsbetrag als Aufgabe"),
]


def _python_texts(path: Path) -> list[tuple[int, str]]:
    """Textkonstanten einer Python-Datei ohne Docstrings, Kommentare und Alias-Tabellen für alte Einträge."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                skip.add(id(first.value))
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id.endswith("_ALIAS") for t in node.targets):
            skip.update(id(k) for k in getattr(node.value, "keys", []) or [])
    return [(n.lineno, n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip]


def _js_texts(path: Path) -> list[tuple[int, str]]:
    """Zeilen ohne reine Kommentarzeilen."""
    out = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip().startswith(("//", "*", "/*", "<!--")):
            out.append((i, line))
    return out


def _texts(path: Path) -> list[tuple[int, str]]:
    return _python_texts(path) if path.suffix == ".py" else _js_texts(path)


def test_keine_aufforderungen_in_nutzertexten():
    hits = []
    for rel in FILES:
        path = ROOT / rel
        if not path.exists():
            continue
        for i, line in _texts(path):
            for pat, why in VERBOTEN:
                if re.search(pat, line):
                    hits.append(f"{rel}:{i}: {why}: {line.strip()[:120]}")
    assert not hits, "Texte mit Rat statt Regelstand:\n" + "\n".join(hits)


def test_status_je_position_nennt_regelstand():
    js = (ROOT / "web/static/app.js").read_text(encoding="utf-8")
    m = re.search(r"const RULE_STATE = \{([^}]*)\}", js)
    assert m, "RULE_STATE fehlt in app.js"
    for word in ("Regel ausgelöst", "Keine Regel ausgelöst"):
        assert word in m.group(1)
