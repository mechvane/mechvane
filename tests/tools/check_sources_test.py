#!/usr/bin/env python3
"""Offline unit tests for check_sources.py components.

Tests markdown parsing, link extraction, quotation fuzzy matching,
number normalization (German comma vs dot), and HTML-to-text conversion
without requiring network access.

Usage:
  python3 tests/tools/check_sources_test.py
"""

import sys
from pathlib import Path

# Add repo root to sys.path so tools can be imported
REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from tools.check_sources import (
    SourceFetcher,
    clean_latex,
    extract_markdown_links,
    find_urls_in_text,
    find_quotes_in_text,
    find_numbers_in_text,
    parse_markdown_entries,
    check_quote_in_text,
    check_number_in_text,
    json_entry_numbers,
    verify_json_entry,
    html_to_text,
    normalize_text_for_matching
)


def test_json_catalog_entry():
    """Catalog entries (#168): numbers of `werte` (wert, both ends of bereich), zitat per source, no network."""
    import json, tempfile
    data = {"id": "x", "werte": [{"name": "a", "wert": 1.2, "einheit": "mm"}, {"name": "b", "bereich": [1.2, 1.5]},
                                 {"name": "c", "wert": 8}, {"name": "d", "wert": True}],
            "quellen": [{"url": "https://a.example/1", "zitat": "Wanddicke 1,2 mm"},
                        {"url": "https://b.example/2", "zitat": "erfunden"}]}
    assert json_entry_numbers(data) == ["1.2", "1.5", "8"], json_entry_numbers(data)

    class Fetcher:
        pages = {"https://a.example/1": "Die Wanddicke 1,2 mm genügt, 8 Stück.", "https://b.example/2": "Nichts dazu."}

        def fetch(self, url):
            return {"status_code": 200, "text": self.pages[url]}

    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "x.json"
        f.write_text(json.dumps(data), encoding="utf-8")
        res = verify_json_entry(f, Fetcher())
    assert [r["quote"] for r in res] == ["ja", "nein"], res
    assert res[0]["missing_numbers"] == ["1.5"] and res[0]["numbers"] == "2 von 3", res[0]


def test_markdown_link_extraction():
    # Regular markdown link
    text1 = "[Bossard PDF](https://assets.example.com/doc.pdf)"
    links1, _ = extract_markdown_links(text1)
    assert links1 == [("Bossard PDF", "https://assets.example.com/doc.pdf")], f"Failed: {links1}"

    # Nested parentheses inside URL (e.g., ECSS revision or smw download)
    text2 = "[ECSS Handbook](https://ecss.nl/doc-Rev.1(6February2023).pdf)"
    links2, _ = extract_markdown_links(text2)
    assert links2 == [("ECSS Handbook", "https://ecss.nl/doc-Rev.1(6February2023).pdf")], f"Failed: {links2}"

    # Multiple links and bare URLs
    text3 = """
    * Link 1: [Aramfix](https://www.aramfix.com/ds.pdf)
    * Bare: https://www.example.org/bare-link.html
    * Incomplete: https://www.broken.com/...
    """
    urls = find_urls_in_text(text3)
    assert "https://www.aramfix.com/ds.pdf" in urls
    assert "https://www.example.org/bare-link.html" in urls
    assert not any("..." in u for u in urls), f"Incomplete url not filtered: {urls}"


def test_quote_extraction():
    sample = '''
    ### 1. Quelle: Test
    * **Wörtliches Zitat:**
      > *„Sollen Schrauben in geschnittene Innengewinde eingeschraubt werden und wird volle Tragfähigkeit erwartet...“*
    * **Englisch:**
      > *"The lockwasher serves as a spring while the bolt is being tightened."*
    * `Thread d: M2,5 | dk max.: 4,50 | k max.: 2,50 | s nominal: 2`
    '''
    quotes = find_quotes_in_text(sample)
    assert any("geschnittene Innengewinde" in q for q in quotes), f"German quote missing: {quotes}"
    assert any("lockwasher serves as a spring" in q for q in quotes), f"English quote missing: {quotes}"
    assert any("Thread d: M2,5" in q for q in quotes), f"Table code quote missing: {quotes}"


def test_number_extraction():
    sample = r"""
    * Mindesteinschraubtiefe: $2{,}0 \cdot d$
    * Festigkeit: $R_m = 150\,\text{N/mm}^2$
    * Versatz: M6 ($P=1{,}0$): $21{,}3\,\text{mm}$
    * Toleranz: $\pm 0{,}3\text{ mm}$
    """
    numbers = find_numbers_in_text(sample)
    num_vals = [n["number"] for n in numbers]
    assert "2,0" in num_vals, f"2,0 missing: {num_vals}"
    assert "150" in num_vals, f"150 missing: {num_vals}"
    assert "1,0" in num_vals, f"1,0 missing: {num_vals}"
    assert "21,3" in num_vals, f"21,3 missing: {num_vals}"
    assert "0,3" in num_vals, f"0,3 missing: {num_vals}"


def test_number_normalization_and_matching():
    doc_text = """
    Technische Daten: M6 Schraube mit Steigung 1.0 mm, Laenge 21.3 mm,
    Vorspannung 150 N/mm2. Fuer M8 gilt 27,9 mm. Kantenabstand ist 1215 mm.
    """
    # German comma in query matching English dot in document
    assert check_number_in_text("21,3", doc_text) is True
    # German comma in query matching German comma in document
    assert check_number_in_text("27,9", doc_text) is True
    assert check_number_in_text("27.9", doc_text) is True
    # Integer check
    assert check_number_in_text("150", doc_text) is True
    # Value not present in doc
    assert check_number_in_text("23,2", doc_text) is False
    # Substring avoidance (e.g., '21' should not match inside '1215')
    assert check_number_in_text("12", doc_text) is False
    assert check_number_in_text("1215", doc_text) is True


def test_quote_verification():
    doc_text = """
    Auslegungshinweise: Sollen Schrauben in geschnittene Innengewinde eingeschraubt werden
    und wird volle Tragfaehigkeit erwartet, sind minimale Eindrehtiefen festzulegen.
    Bei Eindrehtiefen ueber 1,5 d koennen extreme Toleranzlagen zum Klemmen fuehren.
    """

    # 1. Exact / near-exact match
    q1 = "Sollen Schrauben in geschnittene Innengewinde eingeschraubt werden und wird volle Tragfähigkeit erwartet"
    status1, ratio1 = check_quote_in_text(q1, doc_text)
    assert status1 == "ja", f"Expected 'ja', got '{status1}' with ratio {ratio1}"
    assert ratio1 >= 0.85

    # 2. Quotation with typographic variations (curly quotes, dashes)
    q2 = "„Sollen Schrauben in geschnittene Innengewinde eingeschraubt werden und wird volle Tragfaehigkeit erwartet...“"
    status2, ratio2 = check_quote_in_text(q2, doc_text)
    assert status2 == "ja", f"Expected 'ja', got '{status2}' with ratio {ratio2}"

    # 3. Ellipsis splitting
    q3 = "Sollen Schrauben in geschnittene Innengewinde eingeschraubt werden [...] extreme Toleranzlagen zum Klemmen fuehren."
    status3, ratio3 = check_quote_in_text(q3, doc_text)
    assert status3 == "ja", f"Expected 'ja', got '{status3}' with ratio {ratio3}"

    # 4. Partial match
    q4 = "Sollen Schrauben in geschnittene Innengewinde eingeschraubt werden [...] aber dieser zweite Teil ist voellig frei erfunden."
    status4, ratio4 = check_quote_in_text(q4, doc_text)
    assert status4 == "teilweise", f"Expected 'teilweise', got '{status4}' with ratio {ratio4}"

    # 5. Non-matching quote
    q5 = "Diese Norm legt ausschliesslich Abmessungen fuer Zylinderstifte fest."
    status5, ratio5 = check_quote_in_text(q5, doc_text)
    assert status5 == "nein", f"Expected 'nein', got '{status5}' with ratio {ratio5}"


def test_html_to_text():
    sample_html = """
    <!DOCTYPE html>
    <html>
      <head>
        <title>Ignored</title>
        <style>.hidden { display: none; }</style>
        <script>console.log("secret code");</script>
      </head>
      <body>
        <h1>Produktdatenblatt</h1>
        <p>Mindesteinschraubtiefe betr&auml;gt <b>2,5 &times; d</b>.</p>
        <table>
          <tr><th>Gewinde</th><th>Ma&szlig;</th></tr>
          <tr><td>M6</td><td>21,3 mm</td></tr>
        </table>
      </body>
    </html>
    """
    text = html_to_text(sample_html)
    assert "secret code" not in text
    assert "Produktdatenblatt" in text
    assert "beträgt 2,5 × d" in text or "2,5" in text
    assert "M6" in text
    assert "21,3 mm" in text


def test_url_with_balanced_parentheses():
    text = "[Passung](https://de.wikipedia.org/wiki/Passung_(Technik))"
    links, _ = extract_markdown_links(text)
    assert links == [("Passung", "https://de.wikipedia.org/wiki/Passung_(Technik)")], f"Failed: {links}"


def test_german_decimal_comma():
    text = "2,5 mm and 0,05 mm"
    numbers = find_numbers_in_text(text)
    num_vals = [n["number"] for n in numbers]
    assert "2,5" in num_vals, f"2,5 missing: {num_vals}"
    assert "0,05" in num_vals, f"0,05 missing: {num_vals}"


def test_number_range():
    text = "12 … 15 mm"
    numbers = find_numbers_in_text(text)
    num_vals = [n["number"] for n in numbers]
    assert "12" in num_vals, f"12 missing: {num_vals}"
    assert "15" in num_vals, f"15 missing: {num_vals}"


def test_cache_skips_429():
    """HTTP 429 must not be written to disk cache or memory cache (#177)."""
    import hashlib, http.server, tempfile, threading
    calls = 0

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal calls
            calls += 1
            if calls == 1:
                self.send_response(429)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"Too Many Requests")
            else:
                body = b"<html><body><p>Recovered page content</p></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/rate-limited"
        with tempfile.TemporaryDirectory() as cache_dir:
            cache = Path(cache_dir)
            f1 = SourceFetcher(cache_dir=cache, timeout=2)
            r1 = f1.fetch(url)
            assert r1["status_code"] == 429, r1
            assert list(cache.glob("*.json")) == [], f"429 was cached on disk: {list(cache.iterdir())}"
            assert url not in f1.memory_cache, "429 was kept in memory_cache"

            # Second fetcher must hit the server again and cache the 200 response
            f2 = SourceFetcher(cache_dir=cache, timeout=2)
            r2 = f2.fetch(url)
            assert r2["status_code"] == 200 and "Recovered page content" in r2["text"], r2
            assert calls == 2, f"Expected 2 server calls, got {calls}"
            key = hashlib.sha256(url.encode("utf-8")).hexdigest()
            assert (cache / f"{key}.json").exists(), "200 metadata was not cached"

            # Third fetcher must serve the cached 200 without hitting the server
            f3 = SourceFetcher(cache_dir=cache, timeout=2)
            r3 = f3.fetch(url)
            assert r3["status_code"] == 200 and "Recovered page content" in r3["text"], r3
            assert calls == 2, f"Expected cached 200 without new server call, got {calls}"
    finally:
        srv.shutdown()
        srv.server_close()


def test_cache_skips_timeout():
    """Timeouts (status 0) must not be cached (#177)."""
    import http.server, tempfile, threading
    calls = 0
    unblock = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal calls
            calls += 1
            if calls == 1:
                unblock.wait(timeout=2.0)
                return
            body = b"<html><body><p>Fast response</p></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/slow"
        with tempfile.TemporaryDirectory() as cache_dir:
            cache = Path(cache_dir)
            f1 = SourceFetcher(cache_dir=cache, timeout=0.2)
            r1 = f1.fetch(url)
            assert r1["status_code"] == 0, r1
            assert "timed out" in r1["error"].lower(), r1
            assert list(cache.glob("*.json")) == [], f"Timeout was cached on disk: {list(cache.iterdir())}"
            assert url not in f1.memory_cache, "Timeout was kept in memory_cache"

            f2 = SourceFetcher(cache_dir=cache, timeout=2)
            r2 = f2.fetch(url)
            assert r2["status_code"] == 200 and "Fast response" in r2["text"], r2
            assert calls == 2, f"Expected 2 server calls, got {calls}"
    finally:
        unblock.set()
        srv.shutdown()
        srv.server_close()


def test_cache_skips_status_zero():
    """Connection errors (status 0) must not be cached (#177)."""
    import socket, tempfile
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    url = f"http://127.0.0.1:{port}/unreachable"
    with tempfile.TemporaryDirectory() as cache_dir:
        cache = Path(cache_dir)
        f1 = SourceFetcher(cache_dir=cache, timeout=2)
        r1 = f1.fetch(url)
        assert r1["status_code"] == 0 and r1["error"], r1
        assert list(cache.glob("*.json")) == [], f"Status 0 was cached on disk: {list(cache.iterdir())}"
        assert url not in f1.memory_cache, "Status 0 was kept in memory_cache"


def test_cache_ignores_stale_error_entries():
    """Existing non-200 cache files on disk (429, 0) must be ignored and re-fetched (#177)."""
    import hashlib, http.server, json, tempfile, threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"<html><body><p>Live 200 page</p></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory() as cache_dir:
            cache = Path(cache_dir)
            for idx, stale_status in enumerate((429, 0)):
                url = f"http://127.0.0.1:{srv.server_address[1]}/page-{idx}"
                key = hashlib.sha256(url.encode("utf-8")).hexdigest()
                (cache / f"{key}.json").write_text(json.dumps({
                    "url": url,
                    "status_code": stale_status,
                    "error": "stale error",
                }), encoding="utf-8")
                res = SourceFetcher(cache_dir=cache, timeout=2).fetch(url)
                assert res["status_code"] == 200 and "Live 200 page" in res["text"], (stale_status, res)
                saved = json.loads((cache / f"{key}.json").read_text(encoding="utf-8"))
                assert saved["status_code"] == 200, saved
    finally:
        srv.shutdown()
        srv.server_close()


def main():
    print("Running check_sources unit tests...")
    test_markdown_link_extraction()
    print("  ✓ Markdown link extraction")
    test_quote_extraction()
    print("  ✓ Quote extraction")
    test_number_extraction()
    print("  ✓ Number extraction")
    test_number_normalization_and_matching()
    print("  ✓ Number normalization & matching")
    test_quote_verification()
    print("  ✓ Quote fuzzy verification")
    test_html_to_text()
    print("  ✓ HTML to text conversion")
    test_url_with_balanced_parentheses()
    print("  ✓ URL with balanced parentheses")
    test_german_decimal_comma()
    print("  ✓ German decimal comma")
    test_number_range()
    print("  ✓ Number range")
    test_json_catalog_entry()
    print("  ✓ JSON catalog entry")
    test_cache_skips_429()
    print("  ✓ Cache skips HTTP 429")
    test_cache_skips_timeout()
    print("  ✓ Cache skips timeout")
    test_cache_skips_status_zero()
    print("  ✓ Cache skips status 0")
    test_cache_ignores_stale_error_entries()
    print("  ✓ Cache ignores stale non-200 entries")
    print("All unit tests passed successfully!")
    sys.exit(0)


if __name__ == "__main__":
    main()
