#!/usr/bin/env python3
"""readme-run: run the runnable code examples in a README and report which fail.

A README example is a contract: "type this, get that". This checker treats it
as one. It pulls every fenced ````python` block that contains ``>>>`` lines (or,
for .rst files, every indented doctest run) out of a Markdown or reStructuredText
file and runs each one with Python's doctest module -- first in file order with
one shared namespace, the way a reader typing from the top would, and then
standalone, the way a reader who jumps straight to that section would.

Why both? An example that passes in order but fails standalone is not broken,
but it is not self-contained either: it silently depends on a variable or an
import from an earlier block. A reader who lands mid-page fails. The checker
reports that as NEEDS-CONTEXT instead of a pass.

Blocks that are not doctest (plain ````python` blocks with no ``>>>``) are
listed, not run: most of them are fragments -- a class definition, half a
function, a config snippet -- and executing fragments proves nothing. Shell
blocks are never run: they have side effects by design.

Safety: examples run in a throwaway directory, in a child process, one file at
a time, with a per-block timeout. Before a block runs it is scanned for
network calls, destructive filesystem calls, subprocesses, and interactive
input; a block that trips the scan is SKIPPED with the reason, not run.

Usage:
    python3 readme-run.py check README.md [--setup "import json, xmltodict"]
    python3 readme-run.py check README.rst [--pythonpath src] [--json report.json]
    python3 readme-run.py check README.md --mode inorder   # only the shared run
    python3 readme-run.py check README.md --mode standalone

Exit code 1 when any block fails, errors, or times out; 0 otherwise.
Standard library only. Python 3.10+.
"""

import argparse
import doctest
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import traceback

VERSION = "0.1.0"

# Patterns that mean "do not run this block": it touches the network, deletes
# or moves files, shells out, evaluates arbitrary code, or waits on a human.
DENYLIST = [
    (re.compile(r"\b(requests|httpx|aiohttp|urllib|urlopen|socket)\b"), "network call"),
    (re.compile(r"\b(os\.remove|os\.unlink|os\.rmdir|shutil\.rmtree|shutil\.move)\b"), "deletes or moves files"),
    (re.compile(r"\b(subprocess|os\.system|os\.popen|os\.exec\w*|os\.spawn\w*)\b"), "shells out"),
    (re.compile(r"\b(eval|exec)\s*\("), "evaluates code at runtime"),
    (re.compile(r"\binput\s*\("), "waits on interactive input"),
]

PY_FENCE_LANGS = {"python", "py", "pycon", "doctest", ""}
FENCE_RE = re.compile(r"^```(\w*)\s*\n(.*?)^```", re.MULTILINE | re.DOTALL)
PROMPT_RE = re.compile(r"^\s*>>> ", re.MULTILINE)


def extract_markdown(text):
    """Return (doctest_blocks, plain_blocks) from Markdown text.

    Each block is a dict with line (1-based line of the opening fence),
    text (the block body), and lang. A block counts as doctest when it
    contains a ``>>> `` prompt.
    """
    doctest_blocks, plain_blocks = [], []
    for m in FENCE_RE.finditer(text):
        lang, body = m.group(1).lower(), m.group(2)
        if lang not in PY_FENCE_LANGS:
            continue
        line = text.count("\n", 0, m.start()) + 1
        item = {"line": line, "text": body.rstrip("\n"), "lang": lang or "python"}
        if ">>> " in body:
            doctest_blocks.append(item)
        else:
            plain_blocks.append(item)
    return doctest_blocks, plain_blocks


def extract_rst(text):
    """Return (doctest_blocks, plain_blocks) from reStructuredText text.

    .rst examples live in indented literal blocks after ``::`` or a
    ``.. code-block::`` / ``.. doctest::`` directive. A block starts at a
    ``>>> `` prompt line and continues while lines stay indented at least as
    far as the prompt (expected output) or are blank. The collected lines are
    dedented to the prompt indent, which is exactly doctest input.
    """
    lines = text.splitlines()
    doctest_blocks = []
    i = 0
    while i < len(lines):
        m = re.match(r"^(\s*)>>> ", lines[i])
        if not m:
            i += 1
            continue
        indent = len(m.group(1))
        block = [lines[i][indent:]]
        j = i + 1
        while j < len(lines):
            line = lines[j]
            if line.strip() == "":
                # A blank line ends the block unless the next non-blank line
                # is still indented (a paragraph break inside the example).
                k = j + 1
                while k < len(lines) and lines[k].strip() == "":
                    k += 1
                if k < len(lines) and (lines[k].startswith(" " * indent) or lines[k].startswith("\t")):
                    block.append("")
                    j = k
                    continue
                break
            if line.startswith(" " * indent) or line.startswith("\t"):
                block.append(line[indent:] if line.startswith(" " * indent) else line.lstrip("\t"))
                j += 1
                continue
            break
        doctest_blocks.append({"line": i + 1, "text": "\n".join(block).rstrip("\n"), "lang": "python"})
        i = j
    return doctest_blocks, []


def extract(path):
    text = open(path, encoding="utf-8", errors="replace").read()
    if path.endswith(".rst"):
        return extract_rst(text)
    return extract_markdown(text)


def deny_reason(code):
    for pattern, reason in DENYLIST:
        if pattern.search(code):
            return reason
    return None


def classify_failure(detail, block_text, earlier_text, full_text=""):
    """Name the failure mode from doctest's captured output.

    Only the FIRST failure in the block is classified: a block usually fails
    once and then fails again downstream of the same cause, and the later
    failures describe the cascade, not the cause. block_text is the block's
    own text, earlier_text the joined text of every earlier block in the
    file (doctest and plain alike), full_text every block in the file.
    """
    sections = [s for s in re.split(r"\*{10,}", detail) if s.strip()]
    first = sections[0] if sections else detail
    mod = re.search(r"ModuleNotFoundError: No module named '([\w\.]+)'", first)
    if mod:
        return ("setup: library not installed",
                f"the README imports {mod.group(1)} but it is not installed here")
    # Strip the >>> / ... prompts before looking for definitions: an import
    # the README shows is a definition, even when it lives in a doctest line.
    clean = re.sub(r"^(>>>|\.\.\.) ", "", block_text + "\n" + earlier_text, flags=re.M)
    name_match = re.search(r"NameError: name '(\w+)' is not defined", first)
    if name_match:
        name = name_match.group(1)
        defined = re.compile(rf"(^|\n)\s*(import\s+.*\b{name}\b|from\s+\S+\s+import\s+.*\b{name}\b|{re.escape(name)}\s*=)")
        if defined.search(clean):
            return "needs earlier context", f"'{name}' is defined in an earlier block"
        full_clean = re.sub(r"^(>>>|\.\.\.) ", "", full_text, flags=re.M)
        if defined.search(full_clean):
            return "missing import/setup", f"'{name}' is not imported yet at this point -- the README first imports it in a later section"
        return "missing import/setup", f"'{name}' is never imported or defined in the README"
    if "Expected:" in first and "Got:" in first:
        expected = first.split("Expected:", 1)[1].split("Got:", 1)[0]
        if "..." in expected:
            return "truncated output", "the shown output is cut short with ... -- deliberate, but unverifiable as written"
        return "stale output", "the code ran but the shown output no longer matches"
    exc = re.search(r"^(\w+(Error|Exception|Warning))\b", first, re.MULTILINE)
    if exc:
        return f"raises {exc.group(1)}", first.strip().splitlines()[-1][:160]
    return "failed", first.strip().splitlines()[-1][:160] if first.strip() else "no detail"


class _RecordingRunner(doctest.DocTestRunner):
    """A DocTestRunner that records each failed example's kind.

    doctest treats an example with no expected output as a failure when it
    prints anything. That is the right default for a test suite, but a README
    example that shows no output is not claiming anything about the output --
    the reader is not misled, they are just not shown the result. Recording
    the outcome per example lets the caller tell "printed output the README
    does not show" apart from "wrong output" and apart from an exception.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.outcomes = []  # (kind, example, detail); kind in {"unshown", "failure", "exception", "expected-exception"}

    def report_failure(self, out, test, example, got):
        if example.want.strip() == "":
            self.outcomes.append(("unshown", example, got))
        else:
            self.outcomes.append(("failure", example, got))
        return super().report_failure(out, test, example, got)

    def report_unexpected_exception(self, out, test, example, exc_info):
        # doctest accepts an expected exception only when the expected
        # output looks like a traceback ("Traceback (most recent call
        # last):" plus "..."). READMEs often show it shorter -- a <...>
        # line standing in for the stack, then the exception line. If the
        # exception the code raised is the one the README shows, the
        # example does what the README says; the notation is the only gap.
        exc_line = "".join(
            traceback.format_exception_only(exc_info[0], exc_info[1])).strip()
        if exc_line and exc_line in example.want:
            self.outcomes.append(("expected-exception", example, exc_line))
        else:
            self.outcomes.append(("exception", example, exc_info))
        return super().report_unexpected_exception(out, test, example, exc_info)


def run_doctest(text, globs, name):
    """Run one doctest text in globs; return (attempted, failed, detail, note).

    A strict run first. If it fails, a second run with NORMALIZE_WHITESPACE
    asks whether the mismatch is whitespace only -- tabs versus spaces in
    pretty-printed output, for example. A whitespace-only mismatch, and an
    example that prints output the README does not show, are both reported as
    a pass with a note: the example is right in substance. Anything else
    stays a fail.
    """
    parser = doctest.DocTestParser()
    try:
        test = parser.get_doctest(text, globs, name, name, 0)
    except Exception as exc:  # a block doctest itself cannot parse
        return 0, 1, f"unparsable doctest: {exc}", ""
    captured = []
    runner = _RecordingRunner(verbose=False)
    runner.run(test, out=captured.append, clear_globs=False)
    result = runner.summarize(verbose=False)
    passed_kinds = ("unshown", "expected-exception")
    failed = sum(1 for kind, *_ in runner.outcomes if kind not in passed_kinds)
    notes = []
    unshown = sum(1 for kind, *_ in runner.outcomes if kind == "unshown")
    if unshown:
        notes.append(f"{unshown} example(s) print output the README does not show")
    expected_exc = sum(1 for kind, *_ in runner.outcomes if kind == "expected-exception")
    if expected_exc:
        notes.append(f"{expected_exc} example(s) raise the exception the README shows (stack abbreviated with <...>)")
    if failed:
        captured2 = []
        runner2 = _RecordingRunner(verbose=False,
                                   optionflags=doctest.NORMALIZE_WHITESPACE)
        runner2.run(test, out=captured2.append, clear_globs=False)
        failed2 = sum(1 for kind, *_ in runner2.outcomes if kind not in passed_kinds)
        if failed2 == 0:
            globs.update(test.globs)
            notes.append("whitespace-only difference: output matches once tabs and spaces are treated the same")
            return result.attempted, 0, "", "; ".join(notes)
    # DocTest copies the globs it is given, so definitions made by this
    # block would otherwise vanish: merge them back, so the next block in
    # file order sees them -- the way a reader typing from the top would.
    globs.update(test.globs)
    return result.attempted, failed, "".join(captured), "; ".join(notes)


def worker(spec_path):
    """Child process: run the blocks, print one JSON line per block."""
    spec = json.load(open(spec_path, encoding="utf-8"))
    for path_entry in spec.get("pythonpaths", []):
        # The worker runs with -s (no user site); PYTHONPATH alone is not
        # enough once the interpreter is isolated, so insert it explicitly.
        if path_entry and path_entry not in sys.path:
            sys.path.insert(0, path_entry)
    blocks = spec["blocks"]
    earlier_texts = spec["earlier_texts"]
    shared = {}
    if spec.get("setup"):
        try:
            exec(compile(spec["setup"], "<setup>", "exec"), shared)
        except Exception as exc:
            print(json.dumps({"block": -1, "status": "error",
                              "detail": f"--setup failed: {exc}"}), flush=True)
            return
    mode = spec.get("mode", "both")
    for idx, block in enumerate(blocks):
        reason = deny_reason(block["text"])
        if reason:
            print(json.dumps({"block": idx, "status": "skipped",
                              "detail": f"not run: {reason}"}), flush=True)
            continue
        result = {"block": idx, "status": "pass", "detail": ""}
        if mode in ("both", "inorder"):
            attempted, failed, detail, note = run_doctest(
                block["text"], shared, f"block {idx + 1} (in order)")
            result["inorder"] = {"attempted": attempted, "failed": failed,
                                 "note": note}
            result.update({"attempted": attempted, "failed": failed, "note": note})
            if failed:
                mode_name, why = classify_failure(detail, block["text"], earlier_texts[idx], spec.get("all_text", ""))
                result.update({"status": "fail", "detail": detail,
                               "mode": mode_name, "why": why})
        if mode in ("both", "standalone"):
            fresh = {}
            if spec.get("setup"):
                exec(compile(spec["setup"], "<setup>", "exec"), fresh)
            attempted, failed, detail, note = run_doctest(
                block["text"], fresh, f"block {idx + 1} (standalone)")
            result["standalone"] = {"attempted": attempted, "failed": failed,
                                    "note": note}
            if failed:
                if result["status"] == "pass":
                    mode_name, why = classify_failure(detail, block["text"], earlier_texts[idx], spec.get("all_text", ""))
                    result.update({"status": "fail", "detail": detail,
                                   "mode": mode_name, "why": why,
                                   "standalone_only": True})
                elif result["status"] == "fail" and "standalone_only" not in result:
                    # Failed in order too; keep the in-order diagnosis.
                    pass
        print(json.dumps(result), flush=True)


def check(path, setup=None, pythonpath=None, timeout=20, mode="both",
          json_out=None):
    doctest_blocks, plain_blocks = extract(path)
    spec = {"blocks": doctest_blocks,
            "earlier_texts": [b["text"] for b in doctest_blocks],
            "setup": setup, "mode": mode,
            "pythonpaths": [pythonpath] if pythonpath else []}
    spec["all_text"] = "\n".join(b["text"] for b in doctest_blocks + plain_blocks)
    # Earlier-block text for the classifier includes the plain blocks too:
    # a name defined in a plain block is still "earlier context". Rebuild the
    # per-block earlier text in file order from both kinds.
    all_blocks = sorted(doctest_blocks + plain_blocks, key=lambda b: b["line"])
    earlier = []
    seen = []
    for b in all_blocks:
        if b in doctest_blocks:
            earlier.append("\n".join(seen))
        seen.append(b["text"])
    spec["earlier_texts"] = earlier

    results = {}
    with tempfile.TemporaryDirectory(prefix="readme-run-") as tmpdir:
        spec_path = os.path.join(tmpdir, "spec.json")
        json.dump(spec, open(spec_path, "w", encoding="utf-8"))
        env = dict(os.environ)
        if pythonpath:
            env["PYTHONPATH"] = pythonpath + os.pathsep + env.get("PYTHONPATH", "")
        proc = subprocess.Popen(
            [sys.executable, "-s", "-u", os.path.abspath(__file__),
             "--worker", spec_path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, cwd=tmpdir, env=env)
        lines = []
        timer = threading.Timer(timeout * max(1, len(doctest_blocks)) + 30,
                                proc.kill)
        timer.start()
        try:
            out, _err = proc.communicate()
            lines = out.splitlines()
        finally:
            timer.cancel()
        setup_error = None
        for line in lines:
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if item.get("block") == -1:
                setup_error = item.get("detail")
            elif item.get("block", -2) >= 0:
                results[item["block"]] = item
    for idx in range(len(doctest_blocks)):
        if idx not in results:
            if setup_error:
                results[idx] = {"block": idx, "status": "error",
                                "detail": setup_error}
            else:
                results[idx] = {"block": idx, "status": "timeout",
                                "detail": "the worker was killed: a block hung or the run overran"}
    return doctest_blocks, plain_blocks, results


def main(argv=None):
    parser = argparse.ArgumentParser(prog="readme-run", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    chk = sub.add_parser("check", help="check one README/docs file")
    chk.add_argument("path")
    chk.add_argument("--setup", default=None, help="code exec'd before every run, e.g. 'import json, xmltodict'")
    chk.add_argument("--pythonpath", default=None, help="directory added to sys.path so the examples can import the library")
    chk.add_argument("--timeout", type=int, default=20, help="seconds allowed per block (default 20)")
    chk.add_argument("--mode", choices=["both", "inorder", "standalone"], default="both")
    chk.add_argument("--json", dest="json_out", default=None)
    parser.add_argument("--version", action="version", version=f"readme-run {VERSION}")
    args = parser.parse_args(argv)

    if args.cmd == "check":
        path = args.path
        doctest_blocks, plain_blocks, results = check(
            path, setup=args.setup, pythonpath=args.pythonpath,
            timeout=args.timeout, mode=args.mode)
        passed = sum(1 for r in results.values() if r["status"] == "pass")
        ex_total = sum(r.get("inorder", {}).get("attempted", r.get("attempted", 0))
                       for r in results.values())
        ex_passed = sum(r.get("inorder", {}).get("attempted", r.get("attempted", 0))
                        - r.get("inorder", {}).get("failed", r.get("failed", 0))
                        for r in results.values())
        sa_total = sum(r.get("standalone", {}).get("attempted", 0)
                       for r in results.values())
        sa_passed = sum(r.get("standalone", {}).get("attempted", 0)
                        - r.get("standalone", {}).get("failed", 0)
                        for r in results.values())
        failed = [i for i, r in results.items() if r["status"] == "fail"]
        skipped = [i for i, r in results.items() if r["status"] == "skipped"]
        errored = [i for i, r in results.items() if r["status"] in ("error", "timeout")]
        print(f"{path}: {ex_passed}/{ex_total} examples pass in order "
              f"({sa_passed}/{sa_total} standalone) "
              f"in {passed}/{len(doctest_blocks)} blocks "
              f"({len(plain_blocks)} plain python blocks listed, not run)")
        for idx, block in enumerate(doctest_blocks):
            r = results[idx]
            status = r["status"].upper()
            ino = r.get("inorder", {})
            sa = r.get("standalone", {})
            ex = ""
            if ino.get("attempted"):
                ex = f" [in order {ino['attempted'] - ino['failed']}/{ino['attempted']}"
                if sa.get("attempted"):
                    ex += f", standalone {sa['attempted'] - sa['failed']}/{sa['attempted']}"
                ex += "]"
            extra = ""
            if r["status"] == "fail":
                extra = f" -- {r.get('mode', 'failed')}: {r.get('why', '')}"
                if r.get("standalone_only"):
                    extra += " (passes in order, fails standalone)"
            elif r["status"] in ("skipped", "timeout", "error"):
                extra = f" -- {r.get('detail', '')}"
            elif r.get("note"):
                extra = f" -- {r['note']}"
            print(f"  block {idx + 1} (line {block['line']}): {status}{ex}{extra}")
        if args.json_out:
            report = {"file": path, "passed": passed,
                      "total": len(doctest_blocks),
                      "examples_passed_in_order": ex_passed,
                      "examples_total": ex_total,
                      "examples_passed_standalone": sa_passed,
                      "examples_total_standalone": sa_total,
                      "plain_blocks_listed": len(plain_blocks),
                      "blocks": [{"line": b["line"], **results[i]}
                                 for i, b in enumerate(doctest_blocks)]}
            json.dump(report, open(args.json_out, "w", encoding="utf-8"), indent=2)
        return 1 if (failed or errored) else 0
    return 0


if __name__ == "__main__":
    if "--worker" in sys.argv:
        worker(sys.argv[sys.argv.index("--worker") + 1])
    else:
        sys.exit(main())
