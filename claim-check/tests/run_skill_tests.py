#!/usr/bin/env python3
"""Tests for extract-claims.py and check-claims.py.
Run: python3 tests/run_skill_tests.py

Self-contained: claims are extracted from fixture Markdown in temp
dirs, and the checker is tested against a tiny HTTP server on
localhost serving fixture pages — no real network, no real sites.
The /offer page is the Crunch case in miniature: the claimed date
(Dec 12) is absent, the real date (July 11) is present.
"""

import functools
import http.server
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
EXTRACT = SCRIPTS / "extract-claims.py"
CHECK = SCRIPTS / "check-claims.py"


def run(script, *args, cwd=None):
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=cwd, capture_output=True, text=True, timeout=60,
    )


def extract(md_text):
    tmp = tempfile.TemporaryDirectory()
    path = Path(tmp.name) / "draft.md"
    path.write_text(md_text, encoding="utf-8")
    proc = run(EXTRACT, str(path), "--json", str(Path(tmp.name) / "c.json"))
    data = json.loads((Path(tmp.name) / "c.json").read_text(encoding="utf-8"))
    tmp.cleanup()
    return proc, data


OFFER_PAGE = """<html><head><title>Crunch Eldorado</title></head><body>
<h1>One-day Cyber Sale</h1>
<p>Join online July 11, 2026 for $1 enrollment and your first month free.
First 500 members only.</p>
<p>See also our <a href="/north">new North club</a>, opening soon.</p>
</body></html>"""

BELLS_PAGE = """<html><body>
<h1>Join Crunch McKinney</h1>
<p>Use code BELLS: $1 enrollment (normally $75) plus 30 days free.
Offer ends December 8, 2026.</p>
</body></html>"""


class LocalServer:
    """A tiny HTTP server on localhost serving fixture pages."""

    def __init__(self, pages):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/challenge":
                    body = ("<html><head><title>Client Challenge</title>"
                            "</head><body>checking your browser</body></html>")
                    ctype = "text/html"
                elif self.path.endswith(".pdf"):
                    body = "%PDF-1.4 fake pdf with November 24, 2026 inside"
                    ctype = "application/pdf"
                else:
                    body = pages.get(self.path)
                    ctype = "text/html"
                if body is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                data = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return f"http://127.0.0.1:{self.port}"

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()


def check(claims, base_url):
    tmp = tempfile.TemporaryDirectory()
    claims_path = Path(tmp.name) / "claims.json"
    claims_path.write_text(json.dumps(
        {"files": ["draft.md"], "total": len(claims), "claims": claims}),
        encoding="utf-8")
    out_path = Path(tmp.name) / "report.json"
    proc = run(CHECK, str(claims_path), "--json", str(out_path))
    data = json.loads(out_path.read_text(encoding="utf-8"))
    tmp.cleanup()
    return proc, data


class ExtractTests(unittest.TestCase):
    def test_finds_full_dates_in_prose(self):
        _, data = extract(
            "The sale ends December 12, 2026. The release shipped 2026-11-02.\n")
        self.assertEqual(data["total"], 2)
        raws = {c["date_raw"] for c in data["claims"]}
        self.assertIn("December 12, 2026", raws)
        self.assertIn("2026-11-02", raws)

    def test_yearless_date_keeps_month_day(self):
        _, data = extract("Offer ends Dec 8. Join before then.\n")
        self.assertEqual(data["total"], 1)
        claim = data["claims"][0]
        self.assertEqual(claim["date_iso"], "--12-08")
        self.assertIsNone(claim["year"])

    def test_deadline_type_from_context(self):
        _, data = extract(
            "The BELLS offer expires Dec 8. The first post went up March 3, 2026.\n")
        by_raw = {c["date_raw"]: c for c in data["claims"]}
        self.assertEqual(by_raw["Dec 8"]["type"], "deadline")
        self.assertEqual(by_raw["March 3, 2026"]["type"], "date")

    def test_frontmatter_and_code_fences_are_not_claims(self):
        _, data = extract(
            "---\ntitle: Draft\ndate: 2026-12-08\n---\n\n"
            "The offer ends Dec 8.\n\n```\n# example: 2026-01-01\n```\n")
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["claims"][0]["date_raw"], "Dec 8")

    def test_retrieval_notes_are_marked(self):
        _, data = extract(
            "The price was $15.99 (checked Dec 7). The sale ends Dec 12.\n")
        by_raw = {c["date_raw"]: c for c in data["claims"]}
        self.assertEqual(by_raw["Dec 7"]["type"], "retrieval")
        self.assertEqual(by_raw["Dec 12"]["type"], "deadline")

    def test_source_is_the_link_in_the_paragraph(self):
        _, data = extract(
            "The offer ends Dec 8 — see [the join page]"
            "(https://example.com/join) for the terms.\n")
        self.assertEqual(data["claims"][0]["source"],
                         "https://example.com/join")

    def test_sentence_link_beats_paragraph_link(self):
        _, data = extract(
            "See [the index](https://example.com/index). "
            "Dead-code-hunt landed on November 29 as PR #12, the skill "
            "behind the [dead-code post](https://example.com/dead-code).\n")
        by_raw = {c["date_raw"]: c for c in data["claims"]}
        self.assertEqual(by_raw["November 29"]["source"],
                         "https://example.com/dead-code")

    def test_two_claims_one_sentence_get_nearest_link(self):
        _, data = extract(
            "The two skills that went missing: "
            "[link-guard](https://example.com/link-guard) "
            "(PR #11, merged November 27) and "
            "[dead-code-hunt](https://example.com/dead-code-hunt) "
            "(PR #12, merged November 29).\n")
        by_raw = {c["date_raw"]: c for c in data["claims"]}
        self.assertEqual(by_raw["November 27"]["source"],
                         "https://example.com/link-guard")
        self.assertEqual(by_raw["November 29"]["source"],
                         "https://example.com/dead-code-hunt")

    def test_no_source_when_no_link(self):
        _, data = extract("The offer ends Dec 8, trust me.\n")
        self.assertIsNone(data["claims"][0]["source"])

    def test_price_flag_on_same_sentence(self):
        _, data = extract(
            "Join for $1 before Dec 8. The club opened in March 2026.\n")
        by_raw = {c["date_raw"]: c for c in data["claims"]}
        self.assertTrue(by_raw["Dec 8"]["has_price"])
        self.assertFalse(by_raw["March 2026"]["has_price"])

    def test_table_rows_are_separate_claims(self):
        _, data = extract(
            "| Library | Pinned |\n| --- | --- |\n"
            "| xmltodict | 2026-08-19 |\n| humanize | 2026-11-30 |\n")
        self.assertEqual(data["total"], 2)
        contexts = [c["text"] for c in data["claims"]]
        self.assertTrue(any("xmltodict" in t for t in contexts))
        self.assertTrue(any("humanize" in t for t in contexts))
        # No claim's sentence is the whole table.
        self.assertTrue(all("xmltodict" not in t or "humanize" not in t
                            for t in contexts))

    def test_list_items_do_not_share_sources(self):
        _, data = extract(
            "- First item, Dec 1: [a](https://example.com/a)\n"
            "- Second item, Dec 2, no link\n")
        by_raw = {c["date_raw"]: c for c in data["claims"]}
        self.assertEqual(by_raw["Dec 1"]["source"], "https://example.com/a")
        self.assertIsNone(by_raw["Dec 2"]["source"])

    def test_autolinks_count_as_sources(self):
        _, data = extract(
            "- Preprint, November 24, 2026: <https://example.com/paper>\n")
        self.assertEqual(data["claims"][0]["source"],
                         "https://example.com/paper")


class CheckTests(unittest.TestCase):
    def test_match_when_date_on_source(self):
        with LocalServer({"/join": BELLS_PAGE}) as base:
            claims = [{
                "id": 1, "file": "d.md", "line": 1,
                "text": "Offer ends December 8, 2026.",
                "date_raw": "December 8, 2026", "date_iso": "2026-12-08",
                "month": 12, "day": 8, "year": 2026, "type": "deadline",
                "has_price": False, "source": base + "/join",
            }]
            proc, data = check(claims, base)
        self.assertEqual(data["counts"], {"MATCH": 1})
        result = data["results"][0]
        self.assertEqual(result["verdict"], "MATCH")
        self.assertIn("December 8, 2026", result["context"])
        self.assertEqual(proc.returncode, 0)

    def test_absent_when_date_not_on_source(self):
        # The Crunch case: Dec 12 claimed, the page only says July 11.
        with LocalServer({"/sale": OFFER_PAGE}) as base:
            claims = [{
                "id": 1, "file": "d.md", "line": 1,
                "text": "North is advertising a one-day Cyber Sale on Dec 12.",
                "date_raw": "Dec 12", "date_iso": "--12-12",
                "month": 12, "day": 12, "year": None, "type": "deadline",
                "has_price": False, "source": base + "/sale",
            }]
            proc, data = check(claims, base)
        self.assertEqual(data["counts"], {"ABSENT": 1})
        self.assertEqual(proc.returncode, 1)

    def test_match_by_alternate_rendering(self):
        # Claim written "Dec 8, 2026", page writes "December 8, 2026".
        with LocalServer({"/join": BELLS_PAGE}) as base:
            claims = [{
                "id": 1, "file": "d.md", "line": 1,
                "text": "Offer ends Dec 8, 2026.",
                "date_raw": "Dec 8, 2026", "date_iso": "2026-12-08",
                "month": 12, "day": 8, "year": 2026, "type": "deadline",
                "has_price": False, "source": base + "/join",
            }]
            _, data = check(claims, base)
        self.assertEqual(data["results"][0]["verdict"], "MATCH")
        self.assertEqual(data["results"][0]["match"], "December 8, 2026")

    def test_month_claim_matches_full_date_in_that_month(self):
        # Claim says "November 2026"; the page says "Nov 24, 2026".
        # More precise, not contradicting: MATCH.
        with LocalServer({"/a": "<html><body><p>NetSnippets "
                         "Nov 24, 2026</p></body></html>"}) as base:
            claims = [{
                "id": 1, "file": "d.md", "line": 1,
                "text": "NetSnippets article, November 2026.",
                "date_raw": "November 2026", "date_iso": "2026-11",
                "month": 11, "day": None, "year": 2026, "type": "date",
                "has_price": False, "source": base + "/a",
            }]
            _, data = check(claims, base)
        self.assertEqual(data["results"][0]["verdict"], "MATCH")

    def test_bot_challenge_page_is_fetch_failed(self):
        with LocalServer({}) as base:
            claims = [{
                "id": 1, "file": "d.md", "line": 1,
                "text": "Version 0.1.0 went up on PyPI on December 3, 2026.",
                "date_raw": "December 3, 2026", "date_iso": "2026-12-03",
                "month": 12, "day": 3, "year": 2026, "type": "date",
                "has_price": False, "source": base + "/challenge",
            }]
            proc, data = check(claims, base)
        self.assertEqual(data["results"][0]["verdict"], "FETCH-FAILED")
        self.assertIn("challenge", data["results"][0]["detail"])
        self.assertEqual(proc.returncode, 1)

    def test_pdf_source_is_unparsed(self):
        with LocalServer({}) as base:
            claims = [{
                "id": 1, "file": "d.md", "line": 1,
                "text": "Preprint, November 24, 2026.",
                "date_raw": "November 24, 2026", "date_iso": "2026-11-24",
                "month": 11, "day": 24, "year": 2026, "type": "date",
                "has_price": False, "source": base + "/paper.pdf",
            }]
            proc, data = check(claims, base)
        self.assertEqual(data["results"][0]["verdict"], "UNPARSED")
        self.assertEqual(proc.returncode, 1)

    def test_no_source_is_unverifiable(self):
        claims = [{
            "id": 1, "file": "d.md", "line": 1,
            "text": "The sale ends Dec 12, trust me.",
            "date_raw": "Dec 12", "date_iso": "--12-12",
            "month": 12, "day": 12, "year": None, "type": "deadline",
            "has_price": False, "source": None,
        }]
        proc, data = check(claims, "http://127.0.0.1:1")
        self.assertEqual(data["results"][0]["verdict"], "NO-SOURCE")
        self.assertEqual(proc.returncode, 1)

    def test_fetch_failed_on_404(self):
        with LocalServer({}) as base:
            claims = [{
                "id": 1, "file": "d.md", "line": 1,
                "text": "Offer ends Dec 8, 2026.",
                "date_raw": "Dec 8, 2026", "date_iso": "2026-12-08",
                "month": 12, "day": 8, "year": 2026, "type": "deadline",
                "has_price": False, "source": base + "/gone",
            }]
            proc, data = check(claims, base)
        self.assertEqual(data["results"][0]["verdict"], "FETCH-FAILED")
        self.assertIn("404", data["results"][0]["detail"])
        self.assertEqual(proc.returncode, 1)

    def test_retrieval_notes_are_skipped(self):
        claims = [{
            "id": 1, "file": "d.md", "line": 1,
            "text": "The price was $15.99 (checked Dec 7).",
            "date_raw": "Dec 7", "date_iso": "--12-07",
            "month": 12, "day": 7, "year": None, "type": "retrieval",
            "has_price": True, "source": None,
        }]
        proc, data = check(claims, "http://127.0.0.1:1")
        self.assertEqual(data["results"][0]["verdict"], "SKIPPED")
        self.assertEqual(proc.returncode, 0)

    def test_check_flag_exit_codes(self):
        with LocalServer({"/join": BELLS_PAGE}) as base:
            good = [{
                "id": 1, "file": "d.md", "line": 1,
                "text": "Offer ends December 8, 2026.",
                "date_raw": "December 8, 2026", "date_iso": "2026-12-08",
                "month": 12, "day": 8, "year": 2026, "type": "deadline",
                "has_price": False, "source": base + "/join",
            }]
            tmp = tempfile.TemporaryDirectory()
            path = Path(tmp.name) / "c.json"
            path.write_text(json.dumps(
                {"files": [], "total": 1, "claims": good}), encoding="utf-8")
            self.assertEqual(
                run(CHECK, str(path), "--check").returncode, 0)
            bad = [dict(good[0], source=None)]
            path.write_text(json.dumps(
                {"files": [], "total": 1, "claims": bad}), encoding="utf-8")
            self.assertEqual(
                run(CHECK, str(path), "--check").returncode, 1)
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main(verbosity=2)
