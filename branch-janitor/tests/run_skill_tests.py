#!/usr/bin/env python3
"""Tests for audit-branches.py. Run: python3 tests/run_skill_tests.py

Each test builds a small fake repo in a temp dir with git: a main branch
and a few branches in different states — merged, squash-merged,
unmerged, tagged, empty-diff. The fake repos have no remote, so the
audit only sees local branches; gh is faked on PATH where a test needs
pull-request state.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "audit-branches.py"


def git(root, *args, check=True):
    return subprocess.run(["git", "-C", str(root), *args],
                          capture_output=True, text=True, timeout=30,
                          check=check)


def init_repo(root):
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "T")
    (root / "a.txt").write_text("a\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-qm", "initial")


def commit_file(root, filename, content, message):
    (root / filename).write_text(content, encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-qm", message)


def run(root, *args, env=None):
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=root, capture_output=True, text=True, timeout=60, env=env,
    )
    return proc


def report(root, *args, env=None):
    path = root / "report.json"
    proc = run(root, "--json", str(path), *args, env=env)
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    return proc, data


def verdicts(data):
    return {r["name"]: r["verdict"] for r in data["results"]}


def make_fake_gh(bin_dir, mapping):
    """A gh stub that answers `pr list` from mapping: head -> [pr dicts]."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/bin/sh\n"
        "head=\"\"\nprev=\"\"\n"
        "for a in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--head\" ]; then head=\"$a\"; fi\n"
        "  prev=\"$a\"\n"
        "done\n"
        "case \"$head\" in\n"
        + "".join(
            f"  {name}) echo '{json.dumps(prs)}' ;;\n"
            for name, prs in mapping.items()
        )
        + "  *) echo '[]' ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    gh.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    return env


class AuditBranchesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        init_repo(self.root)
        # Fake-gh binaries live outside the repo: `git add .` in the
        # tests must never stage or delete them on checkout.
        self.bin_tmp = tempfile.TemporaryDirectory()
        self.bindir = Path(self.bin_tmp.name)

    def tearDown(self):
        self.tmp.cleanup()
        self.bin_tmp.cleanup()

    def test_merged_branch_is_delete(self):
        git(self.root, "checkout", "-qb", "feat")
        commit_file(self.root, "b.txt", "b\n", "add b")
        git(self.root, "checkout", "-q", "main")
        git(self.root, "merge", "-q", "--no-ff", "feat", "-m", "merge feat")
        _, data = report(self.root, "--no-fetch")
        self.assertEqual(verdicts(data)["feat"], "DELETE")
        feat = next(r for r in data["results"] if r["name"] == "feat")
        self.assertIn("merged into main", feat["reasons"][0])
        self.assertEqual(data["delete"], 1)

    def test_squash_merged_branch_is_delete_via_cherry(self):
        # The squash-merge trap: --merged misses this branch, cherry catches it.
        git(self.root, "checkout", "-qb", "feat")
        commit_file(self.root, "b.txt", "b\n", "add b")
        git(self.root, "checkout", "-q", "main")
        git(self.root, "merge", "-q", "--squash", "feat")
        git(self.root, "commit", "-qm", "squash feat")
        proc = git(self.root, "branch", "--merged", "main", check=False)
        self.assertNotIn("feat", proc.stdout)
        _, data = report(self.root, "--no-fetch")
        feat = next(r for r in data["results"] if r["name"] == "feat")
        self.assertEqual(feat["verdict"], "DELETE")
        self.assertTrue(any("patch-equivalent" in r for r in feat["reasons"]))
        self.assertEqual(feat["cherry_plus"], 0)
        self.assertEqual(feat["cherry_minus"], 1)

    def test_unmerged_branch_is_ask(self):
        git(self.root, "checkout", "-qb", "wip")
        commit_file(self.root, "b.txt", "b\n", "add b")
        git(self.root, "checkout", "-q", "main")
        _, data = report(self.root, "--no-fetch")
        wip = next(r for r in data["results"] if r["name"] == "wip")
        self.assertEqual(wip["verdict"], "ASK")
        self.assertEqual(wip["unique_commits"], 1)
        self.assertTrue(any("1 unique commit" in r for r in wip["reasons"]))

    def test_base_and_current_branches_are_keep(self):
        _, data = report(self.root, "--no-fetch")
        self.assertEqual(verdicts(data)["main"], "KEEP")
        main = next(r for r in data["results"] if r["name"] == "main")
        self.assertIn("base branch", main["reasons"])

    def test_tagged_branch_is_keep(self):
        git(self.root, "checkout", "-qb", "release")
        commit_file(self.root, "b.txt", "b\n", "add b")
        git(self.root, "tag", "v1.0")
        git(self.root, "checkout", "-q", "main")
        git(self.root, "merge", "-q", "--no-ff", "release", "-m", "merge release")
        _, data = report(self.root, "--no-fetch")
        rel = next(r for r in data["results"] if r["name"] == "release")
        self.assertEqual(rel["verdict"], "KEEP")
        self.assertTrue(any("tag points at it: v1.0" in r for r in rel["reasons"]))

    def test_empty_diff_branch_is_delete(self):
        # A branch whose commits cancel out: tip tree equals the merge-base.
        git(self.root, "checkout", "-qb", "noop")
        commit_file(self.root, "b.txt", "b\n", "add b")
        git(self.root, "rm", "-q", "b.txt")
        git(self.root, "commit", "-qm", "revert b")
        git(self.root, "checkout", "-q", "main")
        _, data = report(self.root, "--no-fetch")
        noop = next(r for r in data["results"] if r["name"] == "noop")
        self.assertEqual(noop["verdict"], "DELETE")
        self.assertTrue(any("empty diff" in r for r in noop["reasons"]))

    def test_check_exit_codes(self):
        git(self.root, "checkout", "-qb", "wip")
        commit_file(self.root, "b.txt", "b\n", "add b")
        git(self.root, "checkout", "-q", "main")
        # Only an ASK branch: nothing to delete, --check passes.
        self.assertEqual(run(self.root, "--check", "--no-fetch").returncode, 0)
        # Add a merged branch: --check now fails.
        git(self.root, "checkout", "-qb", "done")
        commit_file(self.root, "c.txt", "c\n", "add c")
        git(self.root, "checkout", "-q", "main")
        git(self.root, "merge", "-q", "--no-ff", "done", "-m", "merge done")
        self.assertEqual(run(self.root, "--check", "--no-fetch").returncode, 1)

    def test_delete_needs_yes_and_spares_ask(self):
        git(self.root, "checkout", "-qb", "done")
        commit_file(self.root, "c.txt", "c\n", "add c")
        git(self.root, "checkout", "-q", "main")
        git(self.root, "merge", "-q", "--no-ff", "done", "-m", "merge done")
        git(self.root, "checkout", "-qb", "wip")
        commit_file(self.root, "b.txt", "b\n", "add b")
        git(self.root, "checkout", "-q", "main")
        # --delete without --yes: refuses, deletes nothing.
        proc = run(self.root, "--delete", "--no-fetch")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--delete --yes", proc.stdout + proc.stderr)
        self.assertIn("done", git(self.root, "branch", "--format=%(refname:short)").stdout)
        # --delete --yes: deletes the merged branch, leaves the ASK branch.
        proc = run(self.root, "--delete", "--yes", "--no-fetch")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("deleted local:done", proc.stdout)
        branches = git(self.root, "branch", "--format=%(refname:short)").stdout
        self.assertNotIn("done", branches)
        self.assertIn("wip", branches)

    def test_json_report_shape(self):
        git(self.root, "checkout", "-qb", "done")
        commit_file(self.root, "c.txt", "c\n", "add c")
        git(self.root, "checkout", "-q", "main")
        git(self.root, "merge", "-q", "--no-ff", "done", "-m", "merge done")
        _, data = report(self.root, "--no-fetch")
        self.assertEqual(data["base"], "main")
        self.assertEqual(data["branches"], 2)
        self.assertEqual(data["delete"], 1)
        self.assertEqual(data["keep"], 1)
        done = next(r for r in data["results"] if r["name"] == "done")
        for key in ("kind", "sha", "last_commit", "age_days", "verdict", "reasons"):
            self.assertIn(key, done)

    def test_open_pr_is_ask_and_merged_pr_corroborates(self):
        env = make_fake_gh(self.bindir, {
            "open-pr": [{"number": 7, "state": "OPEN", "title": "WIP: thing"}],
            "squashed": [{"number": 9, "state": "MERGED", "title": "Add thing"}],
        })
        git(self.root, "checkout", "-qb", "open-pr")
        commit_file(self.root, "b.txt", "b\n", "add b")
        git(self.root, "checkout", "-q", "main")
        git(self.root, "checkout", "-qb", "squashed")
        commit_file(self.root, "c.txt", "c\n", "add c")
        git(self.root, "checkout", "-q", "main")
        git(self.root, "merge", "-q", "--squash", "squashed")
        git(self.root, "commit", "-qm", "squash squashed")
        _, data = report(self.root, "--no-fetch", env=env)
        open_pr = next(r for r in data["results"] if r["name"] == "open-pr")
        self.assertEqual(open_pr["verdict"], "ASK")
        self.assertTrue(any("open pull request #7" in r for r in open_pr["reasons"]))
        sq = next(r for r in data["results"] if r["name"] == "squashed")
        self.assertEqual(sq["verdict"], "DELETE")
        self.assertTrue(any("pull request #9 merged" in r for r in sq["reasons"]))

    def test_not_a_repo_is_error(self):
        # A directory that is not inside any repo: git must not walk up
        # into the test repo above it.
        outside = tempfile.TemporaryDirectory()
        try:
            proc = run(Path(outside.name), "--no-fetch")
            self.assertEqual(proc.returncode, 2)
            self.assertIn("not a git repository", proc.stderr)
        finally:
            outside.cleanup()


if __name__ == "__main__":
    unittest.main(verbosity=2)
