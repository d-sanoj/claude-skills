#!/usr/bin/env python3
"""Tests for sync-readme.py. Run: python3 tests/run_skill_tests.py

Each test builds a small fake repo in a temp dir: a README.md with a
## Skills list and a few skill folders, each with SKILL.md (frontmatter
description) and README.md (title line). The fake repos are NOT git repos
unless a test says so, so folder order falls back to alphabetical — tests
that need landing order either list folders alphabetically already or
initialise git.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "sync-readme.py"


def make_skill(root, slug, title, description, body=""):
    folder = root / slug
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {slug}\ndescription: {description}\n---\n\n# {title}\n",
        encoding="utf-8",
    )
    (folder / "README.md").write_text(
        f"# {title}\n\n{description.split('. ')[0]}.\n\n{body}\n",
        encoding="utf-8",
    )


def make_readme(root, entries):
    lines = ["# Skills repo", "", "## Skills", ""]
    lines += entries
    lines += ["", "## Install", "", "Copy a folder.", ""]
    (root / "README.md").write_text("\n".join(lines), encoding="utf-8")


def entry(name, slug, desc, ordinal):
    return f"- **{name}** — [{slug}]({slug}): {desc}. {ordinal} skill in this repo."


def run(root, *args):
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=root, capture_output=True, text=True, timeout=30,
    )
    return proc


class SyncReadmeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_in_sync_passes_check(self):
        make_skill(self.root, "alpha", "Alpha", "Do the alpha thing. Use when alpha.")
        make_skill(self.root, "beta", "Beta", "Do the beta thing. Use when beta.")
        make_readme(self.root, [
            entry("Alpha", "alpha", "do the alpha thing", "First"),
            entry("Beta", "beta", "do the beta thing", "Second"),
        ])
        proc = run(self.root, "--check")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("in sync", proc.stdout)

    def test_missing_entry_found_and_fixed(self):
        make_skill(self.root, "alpha", "Alpha", "Do the alpha thing. Use when alpha.")
        make_skill(self.root, "beta", "Beta", "Do the beta thing. Use when beta.")
        make_readme(self.root, [entry("Alpha", "alpha", "do the alpha thing", "First")])
        proc = run(self.root, "--check")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("missing from the list: beta", proc.stdout)
        proc = run(self.root)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("fixed: added beta as Second", proc.stdout)
        text = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertIn(
            "- **Beta** — [beta](beta): do the beta thing. Second skill in this repo.",
            text,
        )
        self.assertEqual(run(self.root, "--check").returncode, 0)

    def test_two_missing_inserted_in_the_middle(self):
        # The real-repo shape: 11 listed, 13 on disk, the gap in the middle.
        for slug, title in [("a", "A"), ("b", "B"), ("c", "C"), ("d", "D")]:
            make_skill(self.root, slug, title, f"Do the {slug} thing. Use when {slug}.")
        make_readme(self.root, [
            entry("A", "a", "do the a thing", "First"),
            entry("D", "d", "do the d thing", "Fourth"),
        ])
        proc = run(self.root)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        text = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertIn("- **B** — [b](b): do the b thing. Second skill in this repo.", text)
        self.assertIn("- **C** — [c](c): do the c thing. Third skill in this repo.", text)
        self.assertIn("- **D** — [d](d): do the d thing. Fourth skill in this repo.", text)
        self.assertEqual(run(self.root, "--check").returncode, 0)

    def test_orphan_entry_removed(self):
        make_skill(self.root, "alpha", "Alpha", "Do the alpha thing. Use when alpha.")
        make_readme(self.root, [
            entry("Alpha", "alpha", "do the alpha thing", "First"),
            entry("Ghost", "ghost", "does not exist", "Second"),
        ])
        proc = run(self.root, "--check")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("listed but no folder: ghost", proc.stdout)
        self.assertEqual(run(self.root).returncode, 0)
        self.assertNotIn("ghost", (self.root / "README.md").read_text())
        self.assertEqual(run(self.root, "--check").returncode, 0)

    def test_duplicate_entry_removed(self):
        make_skill(self.root, "alpha", "Alpha", "Do the alpha thing. Use when alpha.")
        make_readme(self.root, [
            entry("Alpha", "alpha", "do the alpha thing", "First"),
            entry("Alpha", "alpha", "do the alpha thing", "First"),
        ])
        self.assertEqual(run(self.root, "--check").returncode, 1)
        self.assertEqual(run(self.root).returncode, 0)
        text = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertEqual(text.count("[alpha](alpha)"), 1)
        self.assertEqual(run(self.root, "--check").returncode, 0)

    def test_wrong_ordinal_renumbered_description_untouched(self):
        make_skill(self.root, "alpha", "Alpha", "Do the alpha thing. Use when alpha.")
        make_skill(self.root, "beta", "Beta", "Do the beta thing. Use when beta.")
        make_readme(self.root, [
            entry("Alpha", "alpha", "do the alpha thing, hand-written wording", "Second"),
            entry("Beta", "beta", "do the beta thing", "First"),
        ])
        proc = run(self.root, "--check")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("wrong ordinal: alpha, beta", proc.stdout)
        self.assertEqual(run(self.root).returncode, 0)
        text = (self.root / "README.md").read_text(encoding="utf-8")
        # Ordinals fixed, the hand-written description left alone.
        self.assertIn("do the alpha thing, hand-written wording. First skill", text)
        self.assertIn("do the beta thing. Second skill", text)
        self.assertEqual(run(self.root, "--check").returncode, 0)

    def test_wrong_order_reordered(self):
        make_skill(self.root, "alpha", "Alpha", "Do the alpha thing. Use when alpha.")
        make_skill(self.root, "beta", "Beta", "Do the beta thing. Use when beta.")
        make_readme(self.root, [
            entry("Beta", "beta", "do the beta thing", "First"),
            entry("Alpha", "alpha", "do the alpha thing", "Second"),
        ])
        proc = run(self.root, "--check")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("listed in the wrong order", proc.stdout)
        self.assertEqual(run(self.root).returncode, 0)
        text = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertLess(text.index("[alpha]"), text.index("[beta]"))
        self.assertEqual(run(self.root, "--check").returncode, 0)

    def test_json_report(self):
        make_skill(self.root, "alpha", "Alpha", "Do the alpha thing. Use when alpha.")
        make_readme(self.root, [])
        report_path = self.root / "report.json"
        proc = run(self.root, "--check", "--json", str(report_path))
        self.assertEqual(proc.returncode, 1)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["listed"], 0)
        self.assertEqual(report["on_disk"], 1)
        self.assertEqual(report["missing"], ["alpha"])
        self.assertFalse(report["in_sync"])

    def test_git_order_beats_alphabetical(self):
        # Folders land zebra first, then apple: the list must follow landing.
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.email", "t@example.com"],
                       cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.name", "T"], cwd=self.root, check=True)
        make_skill(self.root, "zebra", "Zebra", "Do the zebra thing. Use when zebra.")
        subprocess.run(["git", "add", "."], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "zebra"], cwd=self.root, check=True)
        make_skill(self.root, "apple", "Apple", "Do the apple thing. Use when apple.")
        subprocess.run(["git", "add", "."], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-qm", "apple"], cwd=self.root, check=True)
        make_readme(self.root, [
            entry("Apple", "apple", "do the apple thing", "First"),
            entry("Zebra", "zebra", "do the zebra thing", "Second"),
        ])
        proc = run(self.root, "--check")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("listed in the wrong order", proc.stdout)
        self.assertEqual(run(self.root).returncode, 0)
        text = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertLess(text.index("[zebra]"), text.index("[apple]"))
        self.assertIn("First skill in this repo.", text.split("[zebra]")[1].split("\n")[0])

    def test_empty_list_gets_all_entries(self):
        make_skill(self.root, "alpha", "Alpha", "Do the alpha thing. Use when alpha.")
        make_readme(self.root, [])
        self.assertEqual(run(self.root).returncode, 0)
        text = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertIn("- **Alpha** — [alpha](alpha): do the alpha thing. First skill", text)
        self.assertEqual(run(self.root, "--check").returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
