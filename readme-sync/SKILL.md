---
name: readme-sync
description: Check a repo README's index list against the folders on disk and fix the drift — missing entries, orphans, wrong order, wrong ordinals. Use when a README lists a repo's contents, after any pull request that adds a folder, or in CI to stop the list going stale.
---

# Readme-sync: 11 listed, 13 on disk — two skills invisible from the front door

Friday, December 4. My skills repo had 13 skill folders. Its README listed 11. Link-guard and dead-code-hunt were invisible from the front door — link-guard for 7 days, dead-code-hunt for 5 — and the list itself insisted it was complete: the last entry read "Thirteenth skill in this repo", sitting right after "Tenth". The numbering was right for the repo and wrong for the list as written, which is how a stale list lies about its own completeness. Two of the last three skill PRs had skipped the "add it to the list" step. The full story is in the blog post ["My README listed 11 skills. The repo had 13."](https://sanoj.dev/blog/readme-listed-11-repo-had-13/) (December 4, 2026).

```bash
S="${CLAUDE_SKILL_DIR}/scripts"
python3 "$S/sync-readme.py" --check                  # exit 1 when the list drifted
python3 "$S/sync-readme.py" --check --json report.json
python3 "$S/sync-readme.py"                          # rewrite the list in place
```

Tools: Python 3.10+. Standard library only, no packages, no network, no model calls. `--check` exits 0 when the list is in sync, 1 when it drifted, 2 on error. Fix mode exits 0 and prints what it changed. A generated entry takes its display name from the folder's README.md title line and its description from the first sentence of the SKILL.md frontmatter description.

## The measurement behind it

Thirteen skill folders, landed one every two days from November 7 to December 1. The README listed eleven of them.

| Skill | Landed | Listed? |
| --- | --- | --- |
| Motion-reel | Nov 7 | Yes — First |
| Claude-guard | Nov 9 | Yes — Second |
| Nerf-watch | Nov 11 | Yes — Third |
| Prove-the-tests | Nov 13 | Yes — Fourth |
| Convention-check | Nov 15 | Yes — Fifth |
| Output-eval | Nov 17 | Yes — Sixth |
| Commit-craft | Nov 19 | Yes — Seventh |
| Log-triage | Nov 21 | Yes — Eighth |
| Scope-guard | Nov 23 | Yes — Ninth |
| Flake-hunt | Nov 25 | Yes — Tenth |
| Link-guard | Nov 27 | **No — invisible 7 days** |
| Dead-code-hunt | Nov 29 | **No — invisible 5 days** |
| Readme-run | Dec 1 | Yes — Thirteenth |

2 of 13 folders missing — 15% of the repo invisible from its own front door. The README's history shows a list-update commit for each of the first ten skills ("Docs: add X to the skills list", or a one-line README upload for scope-guard and flake-hunt). Link-guard (PR #11) and dead-code-hunt (PR #12) have none. Readme-run (PR #13) did update the list and numbered itself "Thirteenth", counting the two skills it could not see.

The checker, run on the repo before the fix:

```text
$ python3 scripts/sync-readme.py --check
README list: 11 entries; folders on disk: 13
missing from the list: link-guard, dead-code-hunt
wrong ordinal: readme-run
```

The "wrong ordinal" line is the tell: readme-run is the 11th entry in the list as written, so "Thirteenth" is wrong for the list — right for the repo, wrong for the list. That contradiction is what a missing entry looks like from the inside.

The fix:

```text
$ python3 scripts/sync-readme.py
README list: 11 entries; folders on disk: 13
missing from the list: link-guard, dead-code-hunt
wrong ordinal: readme-run
fixed: added link-guard as Eleventh
fixed: added dead-code-hunt as Twelfth
```

The diff is two added lines and nothing else. Readme-run's "Thirteenth" needed no change — once the two missing entries are in, it is thirteenth again. After the fix, `--check` passes:

```text
$ python3 scripts/sync-readme.py --check
README list: 13 entries; folders on disk: 13
in sync
```

10 tests in `tests/run_skill_tests.py` cover the cases: in sync, one missing, two missing in the middle, orphan, duplicate, wrong ordinal, wrong order, JSON report, git landing order beating alphabetical, and an empty list. All pass.

## What it checks — and what it does not

It owns membership, order, and ordinals, and nothing else:

- **Membership.** Every folder containing the marker file (default `SKILL.md`) must have exactly one entry. Folders with no entry are missing; entries with no folder are orphans; an entry listed twice is a duplicate.
- **Order.** Entries must be in the order the folders landed, taken from git first-commit dates. Without git history it falls back to alphabetical and says so in the report.
- **Ordinals.** The trailing "Nth skill in this repo." phrase must match the entry's position, and is renumbered when it does not.

It never rewrites an existing entry's wording. The listed descriptions are hand-written paraphrases, and the checker has no business "fixing" them — its job is that the skill is listed at all, in the right place, with the right number. A generated entry is deliberately plain (the skill's own first sentence), and the author can polish the wording afterwards; the checker will not touch it again.

## The convention it needs

The repo's list must follow the shape this one does: a `## Skills` section containing only entries, one per line, in the form `- **Name** — [slug](slug): description. Ordinal skill in this repo.` Each item is a folder with a `SKILL.md` (the marker) and a `README.md` whose `# Title` line supplies the display name. Use `--section` and `--marker` to point it at a differently-shaped list. If the section contains lines that are not entries, the checker refuses to rewrite it rather than guessing.

## Use it in CI

Run `--check` on every pull request that touches the repo. A PR that adds a folder without adding its list entry fails the check the same way a failing test does — which is the point: the list update stops being a step someone remembers and becomes a step something enforces. Fix locally, review the two-line diff, commit it with the skill.
