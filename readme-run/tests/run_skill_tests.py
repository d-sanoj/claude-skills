#!/usr/bin/env python3
"""Tests for the readme-run skill (run: python3 tests/run_skill_tests.py).

Covers the checker end to end on fixtures: a good README (all pass,
in order and standalone), a broken README with one example of each
failure mode (missing import, stale output, needs-earlier-context,
network block skipped), the three leniencies (whitespace-only,
unshown output, expected exception), an .rst fixture, the --setup
flag, and the extract/classify/deny helpers. No network, no pytest:
the checker is stdlib only and the fixtures run against stdlib code.
"""

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SCRIPT = SKILL / "scripts" / "readme-run.py"
FIXTURES = HERE / "fixtures"

_spec = importlib.util.spec_from_file_location("readme_run", SCRIPT)
readme_run = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(readme_run)


def run(cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          timeout=300)


def check_fixture(name, *extra):
    """Run the checker CLI on a fixture; return (proc, report-or-None)."""
    with tempfile.TemporaryDirectory() as tmp:
        report_path = Path(tmp) / "report.json"
        proc = run([sys.executable, str(SCRIPT), "check",
                    str(FIXTURES / name), "--json", str(report_path)]
                   + list(extra))
        report = json.loads(report_path.read_text()) \
            if report_path.exists() else None
        return proc, report


def test_good_readme_all_pass():
    proc, report = check_fixture("good.md")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "5/5 examples pass in order (5/5 standalone)" in proc.stdout, \
        proc.stdout
    assert "in 3/3 blocks (1 plain python blocks listed, not run)" \
        in proc.stdout, proc.stdout
    assert report["examples_passed_in_order"] == 5
    assert report["examples_passed_standalone"] == 5
    assert all(b["status"] == "pass" for b in report["blocks"])


def test_broken_readme_modes():
    proc, report = check_fixture("broken.md")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "0/3 examples pass in order (0/3 standalone)" in proc.stdout, \
        proc.stdout
    assert "in 0/4 blocks (1 plain python blocks listed, not run)" \
        in proc.stdout, proc.stdout
    blocks = report["blocks"]
    assert len(blocks) == 4
    # Block 1: json is never imported anywhere in the file.
    assert blocks[0]["status"] == "fail", blocks[0]
    assert blocks[0]["mode"] == "missing import/setup", blocks[0]
    assert "never imported" in blocks[0]["why"], blocks[0]
    # Block 2: the code runs, the shown output is wrong.
    assert blocks[1]["status"] == "fail", blocks[1]
    assert blocks[1]["mode"] == "stale output", blocks[1]
    assert "no longer matches" in blocks[1]["why"], blocks[1]
    # Block 3: Counter is defined in the plain block above, which the
    # checker lists but does not run -- so it fails in order too, and
    # the classifier says it needs that earlier context.
    assert blocks[2]["status"] == "fail", blocks[2]
    assert blocks[2]["mode"] == "needs earlier context", blocks[2]
    assert "earlier block" in blocks[2]["why"], blocks[2]
    # Block 4: network -- skipped, not run, and not a failure.
    assert blocks[3]["status"] == "skipped", blocks[3]
    assert "network call" in blocks[3]["detail"], blocks[3]


def test_whitespace_only_passes_with_note():
    proc, report = check_fixture("whitespace.md")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "1/1 examples pass in order (1/1 standalone)" in proc.stdout, \
        proc.stdout
    assert report["blocks"][0]["status"] == "pass"
    assert "whitespace-only difference" in report["blocks"][0]["note"], \
        report["blocks"][0]
    assert "whitespace-only" in proc.stdout, proc.stdout


def test_unshown_output_passes_with_note():
    proc, report = check_fixture("unshown.md")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "1/1 examples pass in order (1/1 standalone)" in proc.stdout, \
        proc.stdout
    assert report["blocks"][0]["status"] == "pass"
    assert "print output the README does not show" \
        in report["blocks"][0]["note"], report["blocks"][0]


def test_expected_exception_passes_with_note():
    proc, report = check_fixture("expected-exception.md")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "1/1 examples pass in order (1/1 standalone)" in proc.stdout, \
        proc.stdout
    assert report["blocks"][0]["status"] == "pass"
    assert "raise the exception the README shows" \
        in report["blocks"][0]["note"], report["blocks"][0]


def test_rst_fixture():
    proc, report = check_fixture("example.rst")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "2/2 examples pass in order (2/2 standalone)" in proc.stdout, \
        proc.stdout
    assert report["total"] == 1
    assert report["plain_blocks_listed"] == 0


def test_setup_flag_supplies_the_missing_import():
    # --setup "import json" is the xmltodict story in miniature: the
    # missing import in block 1 goes away, the other failures stay.
    proc, report = check_fixture("broken.md", "--setup", "import json")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert report["blocks"][0]["status"] == "pass", report["blocks"][0]
    assert report["blocks"][1]["mode"] == "stale output"
    assert report["blocks"][2]["mode"] == "needs earlier context"
    assert report["blocks"][3]["status"] == "skipped"


def test_extract_markdown():
    doctest_blocks, plain_blocks = readme_run.extract_markdown(
        "# t\n\n```python\n>>> 1 + 1\n2\n```\n\n```python\nx = 1\n```\n\n"
        "```bash\necho hi\n```\n")
    assert len(doctest_blocks) == 1
    assert doctest_blocks[0]["line"] == 3
    assert len(plain_blocks) == 1
    assert plain_blocks[0]["text"] == "x = 1"


def test_extract_rst():
    doctest_blocks, plain_blocks = readme_run.extract_rst(
        "t\n=\n\n::\n\n    >>> 1 + 1\n    2\n")
    assert len(doctest_blocks) == 1
    assert doctest_blocks[0]["text"] == ">>> 1 + 1\n2"
    assert plain_blocks == []


def test_deny_reason():
    assert readme_run.deny_reason("requests.get('https://x')") == \
        "network call"
    assert readme_run.deny_reason("os.remove('x')") == \
        "deletes or moves files"
    assert readme_run.deny_reason("subprocess.run(['ls'])") == "shells out"
    assert readme_run.deny_reason("input('name: ')") == \
        "waits on interactive input"
    assert readme_run.deny_reason("x = 1 + 1") is None


def test_classify_stale_vs_truncated():
    detail = ("File \"block 1 (in order)\", line 1\nFailed example:\n"
              "    1 + 1\nExpected:\n    3\nGot:\n    2\n")
    mode, _why = readme_run.classify_failure(detail, ">>> 1 + 1\n3", "")
    assert mode == "stale output", mode
    detail_trunc = detail.replace("    3\n", "    3 ...\n")
    mode, _why = readme_run.classify_failure(
        detail_trunc, ">>> 1 + 1\n3 ...", "")
    assert mode == "truncated output", mode


def main():
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"PASS {t.__name__}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {t.__name__}: {exc}")
    print(f"{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
