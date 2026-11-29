#!/usr/bin/env python3
"""Tests for the dead-code-hunt skill (run: python3 tests/run_skill_tests.py).

Covers the classifier end to end on two fixtures -- a tiny Python
package and a tiny JS project with known dead/alive items -- the
--baseline diff (a finding hidden in run 1, revealed in run 2), the
parsers, and the JS stripper's regex handling. No network, no
pytest, no knip/vulture install: the audits read saved detector
output via --vulture-output / --knip-output.
"""

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SCRIPT = SKILL / "scripts" / "dead-code-hunt.py"
FIXTURES = HERE / "fixtures"
PYPROJ = FIXTURES / "pyproj"
JSPROJ = FIXTURES / "jsproj"

_spec = importlib.util.spec_from_file_location("dead_code_hunt", SCRIPT)
dead_code_hunt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dead_code_hunt)


def run(cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          timeout=300)


def audit_fixture(root, *extra):
    """Run the audit CLI on a fixture dir; return (proc, report)."""
    with tempfile.TemporaryDirectory() as tmp:
        report_path = Path(tmp) / "report.json"
        proc = run([sys.executable, str(SCRIPT), "audit", str(root),
                    "--json", str(report_path)] + list(extra))
        report = json.loads(report_path.read_text()) \
            if report_path.exists() else None
        return proc, report


def verdicts(report):
    return {(f["file"], f["line"], f["name"]): f["verdict"]
            for f in report["findings"]}


def test_pyproj_audit_verdicts():
    proc, report = audit_fixture(
        PYPROJ, "--tool", "vulture", "--vulture-paths", "app",
        "--min-confidence", "60",
        "--vulture-output", str(FIXTURES / "vulture-pyproj-run1.txt"))
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert report["counts"] == {"findings": 15, "dead": 6, "alive": 8,
                                "needs_human": 1}, report["counts"]
    got = verdicts(report)
    expected = {
        ("app/api.py", 11, "health"): "ALIVE",
        ("app/api.py", 16, "dead_endpoint_helper"): "DEAD",
        ("app/models.py", 18, "model_config"): "ALIVE",
        ("app/models.py", 20, "label"): "ALIVE",
        ("app/models.py", 21, "count"): "ALIVE",
        ("app/models.py", 22, "dead_field"): "DEAD",
        ("app/models.py", 28, "pad_id"): "ALIVE",
        ("app/config.py", 34, "model_config"): "ALIVE",
        ("app/config.py", 36, "live_setting"): "ALIVE",
        ("app/config.py", 37, "dead_setting"): "DEAD",
        ("app/service.py", 16, "save_runs"): "ALIVE",
        ("app/service.py", 20, "unused_function"): "DEAD",
        ("app/service.py", 24, "legacy_hook"): "NEEDS-HUMAN",
        ("app/repo.py", 9, "sample"): "DEAD",
        ("app/store.py", 9, "from_file"): "DEAD",
    }
    assert got == expected, (
        "verdict mismatch:\n" + "\n".join(
            f"  {k}: got {got.get(k)}, want {v}"
            for k, v in expected.items() if got.get(k) != v))
    # The evidence must name the mechanism, not just the verdict.
    by_key = {(f["file"], f["name"]): f for f in report["findings"]}
    assert "route handler" in by_key[("app/api.py", "health")]["evidence"]
    assert "dict key" in by_key[("app/models.py", "label")]["evidence"]
    assert "outside the scanned tree" in \
        by_key[("app/service.py", "save_runs")]["evidence"]
    assert "dynamic" in \
        by_key[("app/service.py", "legacy_hook")]["evidence"]
    assert "prose/string mention" in \
        by_key[("app/store.py", "from_file")]["evidence"]


def test_jsproj_audit_verdicts():
    proc, report = audit_fixture(
        JSPROJ, "--tool", "knip",
        "--knip-output", str(FIXTURES / "knip-jsproj.txt"))
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert report["counts"] == {"findings": 7, "dead": 3, "alive": 4,
                                "needs_human": 0}, report["counts"]
    assert report["unresolved_imports"], "unresolved imports lost"
    assert "Unresolved imports (1)" in proc.stdout
    got = verdicts(report)
    expected = {
        ("src/main.js", None, "src/main.js"): "ALIVE",
        ("src/orphan.js", None, "src/orphan.js"): "DEAD",
        ("package.json", None, "axe-core"): "ALIVE",
        ("src/config.js", 2, "BACKGROUND"): "DEAD",
        ("src/config.js", 1, "THEME"): "ALIVE",
        ("src/util.js", 1, "findChrome"): "ALIVE",
        ("src/util.js", 10, "deadHelper"): "DEAD",
    }
    assert got == expected, (
        "verdict mismatch:\n" + "\n".join(
            f"  {k}: got {got.get(k)}, want {v}"
            for k, v in expected.items() if got.get(k) != v))
    by_key = {(f["file"], f["name"]): f for f in report["findings"]}
    # axe-core must cite the path load, not a prose mention.
    assert "scripts/check.js:4" in \
        by_key[("package.json", "axe-core")]["evidence"]
    # The shadowed BACKGROUND in scripts/other.js must not save it.
    assert by_key[("src/config.js", "BACKGROUND")]["verdict"] == "DEAD"


def test_baseline_reveals_hidden():
    with tempfile.TemporaryDirectory() as tmp:
        run1 = Path(tmp) / "run1.json"
        proc = run([sys.executable, str(SCRIPT), "audit", str(PYPROJ),
                    "--tool", "vulture", "--vulture-paths", "app",
                    "--vulture-output",
                    str(FIXTURES / "vulture-pyproj-run1.txt"),
                    "--json", str(run1)])
        assert proc.returncode == 1, proc.stdout + proc.stderr
        proc = run([sys.executable, str(SCRIPT), "audit", str(PYPROJ),
                    "--tool", "vulture", "--vulture-paths", "app",
                    "--vulture-output",
                    str(FIXTURES / "vulture-pyproj-run2.txt"),
                    "--json", str(Path(tmp) / "run2.json"),
                    "--baseline", str(run1)])
        assert proc.returncode == 1, proc.stdout + proc.stderr
        assert "NEWLY REVEALED" in proc.stdout, proc.stdout
        assert "hidden_setting" in proc.stdout, proc.stdout
        assert "GONE since the baseline" in proc.stdout
        assert "dead_setting" in proc.stdout
        report = json.loads((Path(tmp) / "run2.json").read_text())
        new_names = {f["name"] for f in report["baseline"]["new"]}
        assert new_names == {"hidden_setting"}, new_names
        gone_names = {f["name"] for f in report["baseline"]["gone"]}
        assert gone_names == {"dead_setting"}, gone_names


def test_clean_audit_passes():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "app").mkdir()
        (root / "app" / "api.py").write_text(
            "from fastapi import APIRouter\n\nrouter = APIRouter()\n\n\n"
            "@router.get(\"/health\")\ndef health():\n"
            "    return {\"ok\": True}\n")
        vulture_out = root / "vulture.txt"
        vulture_out.write_text(
            "app/api.py:6: unused function 'health' (60% confidence)\n")
        proc = run([sys.executable, str(SCRIPT), "audit", str(root),
                    "--tool", "vulture", "--vulture-paths", "app",
                    "--vulture-output", str(vulture_out)])
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "0 DEAD" in proc.stdout


def test_parsers():
    v = dead_code_hunt.parse_vulture_output(
        "app/a.py:12: unused function 'f' (60% confidence)\n"
        "app/b.py:3: unused variable 'x' (90% confidence)\n"
        "not a finding\n")
    assert len(v) == 2
    assert (v[0].name, v[0].kind, v[0].line) == ("f", "function", 12)
    assert (v[1].name, v[1].kind) == ("x", "variable")

    findings, unresolved, _notes = dead_code_hunt.parse_knip_output(
        "Unused files (1)\nlib/old.js\n"
        "Unused exports (2)\n"
        "a              lib/a.js:1:14\n"
        "b    function  lib/b.js:2:17\n"
        "Unused devDependencies (1)\n"
        "axe-core  package.json:18:6\n"
        "Unresolved imports (1)\n"
        "/core/index.js  lib/a.js:1:23\n")
    kinds = {(f.kind, f.name) for f in findings}
    assert kinds == {("file", "lib/old.js"), ("export", "a"),
                     ("export", "b"), ("dependency", "axe-core")}, kinds
    assert len(unresolved) == 1
    assert "/core/index.js" in unresolved[0]


def test_js_regex_quote_survives_stripping():
    # The original bug: a regex containing a quote (/""/) opened a
    # phantom string that swallowed the rest of the file.
    src = ("const q = /\"/g;\n"
           "const r = /'/g;\n"
           "export function parseFrontMatter(t) { return t; }\n"
           "export function parseMarkdown(t) {\n"
           "  return parseFrontMatter(t);\n"
           "}\n")
    code, _ = dead_code_hunt.strip_js_code(src)
    assert code.count("parseFrontMatter") == 2, code
    assert code.count("\n") == src.count("\n"), "line numbers shifted"


def test_js_template_interpolation_kept():
    src = ("const name = 'world';\n"
           "export function greet() {\n"
           "  return `hello ${name}`;\n"
           "}\n")
    code, _ = dead_code_hunt.strip_js_code(src)
    assert "${name}" in code or "name" in code.splitlines()[2]


def test_audit_rejects_bad_path():
    proc = run([sys.executable, str(SCRIPT), "audit", "/no/such/dir",
                "--tool", "vulture"])
    assert proc.returncode == 2, proc.stdout + proc.stderr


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
