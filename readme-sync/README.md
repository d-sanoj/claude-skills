# Readme-sync

Keep a repo README's index list in sync with the folders on disk — and prove it with a checker instead of remembering.

Friday, December 4: my skills repo had 13 skill folders. Its README listed 11. Link-guard and dead-code-hunt were invisible from the front door — link-guard for 7 days, dead-code-hunt for 5 — and the list itself insisted it was complete: the last entry read "Thirteenth skill in this repo", sitting right after "Tenth". Two of the last three skill PRs had skipped the "add it to the list" step, and nothing checked. The full story is in the [December 4, 2026 post on sanoj.dev](https://sanoj.dev/blog/readme-listed-11-repo-had-13/).

Original work, built from the author's own measurement on this repo (13 folders, 11 listed, 2 missing) with a stdlib-only checker. MIT license.

## Install

Copy this folder into `~/.claude/skills/` (every project) or `<project>/.claude/skills/` (one project):

```bash
cp -r readme-sync ~/.claude/skills/
```

Requires Python 3.10+. Standard library only — no packages, no network, no model calls.

## Use

Check the list without changing anything (exit 1 when it drifted — use this in CI):

```bash
python3 scripts/sync-readme.py --check
python3 scripts/sync-readme.py --check --json report.json
```

Fix it in place:

```bash
python3 scripts/sync-readme.py
```

The checker owns membership, order, and ordinals — every folder with a `SKILL.md` must have one entry, entries must be in git landing order, and the trailing "Nth skill in this repo." must match the position. It never rewrites an existing entry's wording: a generated entry takes its name from the folder README's title line and its description from the first sentence of the SKILL.md frontmatter description, and the author can polish it afterwards.

Run the tests:

```bash
python3 tests/run_skill_tests.py
```

10 tests, all self-contained (fixtures are built in temp dirs, including a git repo for the landing-order test).
