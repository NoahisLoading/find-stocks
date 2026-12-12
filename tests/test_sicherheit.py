"""Sicherheit der Web-App: Header, Größengrenze, keine Fehlerdetails, kein ungeschütztes HTML."""
import http.client
import io
import json
import re
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from find_stocks import db, portfolio, trimport
from find_stocks.web import server

STATIC = Path(server.__file__).parent / "static"


@pytest.fixture
def port(home):
    conn = db.connect()
    portfolio.create_profile(conn, "P", 10_000, "tr", "bestpreis")
    conn.close()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def test_security_headers_on_pages_and_api(port):
    for path in ("/", "/api/overview?profil=P"):
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}") as r:
            csp = r.headers["Content-Security-Policy"]
            assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
            assert r.headers["X-Content-Type-Options"] == "nosniff"
            assert r.headers["X-Frame-Options"] == "DENY"
            assert r.headers["Referrer-Policy"] == "same-origin"


def test_fonts_are_served_locally(port):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/vendor/fonts/outfit-latin.woff2") as r:
        assert r.headers["Content-Type"] == "font/woff2" and r.read(4) == b"wOF2"


def test_too_large_request_is_refused_without_reading_it(port):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.putrequest("POST", "/api/trimport/preview")
    c.putheader("Content-Type", "application/json")
    c.putheader("Content-Length", str(server.MAX_BODY_BYTES + 1))
    c.endheaders()
    r = c.getresponse()
    assert r.status == 413 and "zu groß" in json.loads(r.read())["error"]


def test_negative_length_is_a_bad_request(port):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.putrequest("POST", "/api/watch/add")
    c.putheader("Content-Type", "application/json")
    c.putheader("Content-Length", "-5")
    c.endheaders()
    assert c.getresponse().status == 400


def test_internal_errors_do_not_reach_the_browser(port, monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError("geheim: /data/find_stocks.db Tabelle positions")

    monkeypatch.setattr(portfolio, "list_profiles", boom)
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/overview?profil=P")
        raise AssertionError("500 erwartet")
    except urllib.error.HTTPError as exc:
        assert exc.code == 500
        body = json.loads(exc.read())
    assert "geheim" not in body["error"] and body["ref"] in body["error"]
    assert "geheim" in capsys.readouterr().err   # Details stehen im Protokoll


def test_pdf_with_too_many_pages_is_refused():
    from pypdf import PdfWriter

    w = PdfWriter()
    for _ in range(trimport.MAX_PDF_PAGES + 1):
        w.add_blank_page(width=100, height=100)
    buf = io.BytesIO()
    w.write(buf)
    with pytest.raises(trimport.ImportError_, match="Seiten"):
        trimport.extract_text(buf.getvalue())


# ---------------------------------------------------------------- Oberfläche (statische Prüfung)

def test_page_loads_nothing_from_other_servers():
    html = (STATIC / "index.html").read_text()
    assert not re.search(r'(src|href)="(https?:)?//', html)
    assert "<script>" not in html and not re.search(r"\son[a-z]+=", html)


def test_no_inline_event_handlers_in_app_js():
    """Die CSP verbietet Inline-Skript; onclick="…" im erzeugten HTML würde still nicht mehr gehen."""
    js = (STATIC / "app.js").read_text()
    assert not re.findall(r'<[^>]*\son[a-z]+="', js)
    assert "javascript:" not in js


# Felder, die Text von außen enthalten (Yahoo, News, Abrechnungen, Eingaben des Nutzers)
EXTERNAL = r"(name|title|notiz|note|grund|gefuehl|source|summary|link|url|sector|sector_name|industry|country|detail|error|message|topic|isin|wkn|symbol|currency|hint)"


def _interpolations(js: str):
    i = 0
    while (i := js.find("${", i)) != -1:
        depth, j = 0, i + 1
        while True:
            depth += {"{": 1, "}": -1}.get(js[j], 0)
            if depth == 0:
                break
            j += 1
        yield js.count("\n", 0, i) + 1, js[i + 2:j].strip()
        i = j


def test_external_text_is_escaped_before_it_becomes_html():
    """Jede Stelle, die ein Feld mit fremdem Text direkt einsetzt (`${x.name}`), muss durch esc() gehen.
    Erlaubt sind nur Zeilen, deren Ergebnis kein HTML wird (Toast nutzt textContent, Suchschlüssel, Beschriftungen,
    die später escapt werden)."""
    js = (STATIC / "app.js").read_text()
    lines = js.splitlines()
    plain = re.compile(rf"^[\w$]+(\??\.[\w$]+)*\??\.{EXTERNAL}$")
    bad = []
    for line, expr in _interpolations(js):
        if not plain.match(expr):
            continue
        src = lines[line - 1]
        if re.search(r"toast\(|fold\(|label: `|encodeURIComponent|// (esc\(\)|chip\(\))", src):
            continue
        bad.append(f"Zeile {line}: ${{{expr}}}")
    assert not bad, "Ungeschützter Text im HTML:\n" + "\n".join(bad)
