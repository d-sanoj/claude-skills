# Branch-janitor

Audit a repo's branches and say, with evidence, which ones are safe to delete — and refuse the rest.

Saturday, December 6: my portfolio repo had 18 branches. Fifteen were dead — every one with a merged pull request behind it, the oldest dead for 20 days — and my skills repo had one more. The cause was one checkbox: GitHub's "Automatically delete head branches" was off on both repos, so every merge since November had left its branch behind. The full story is in the [December 6, 2026 post on sanoj.dev](https://sanoj.dev/blog/sixteen-branches-outlived-their-pull-requests/).

Original work, built from the author's own measurement on two repos (16 dead branch refs, 1 branch that must not be deleted) with a stdlib-only checker. MIT license — see LICENSE.

## Install

Copy this folder into `~/.claude/skills/` (every project) or `<project>/.claude/skills/` (one project):

```bash
cp -r branch-janitor ~/.claude/skills/
```

Requires Python 3.10+. Standard library only — no packages, no network, no model calls. `gh` is used for pull-request state when installed; without it, PR state is reported as unknown.

## Use

Audit without changing anything (exit 1 with `--check` when cleanup is pending — use this on a schedule):

```bash
python3 scripts/audit-branches.py --check
python3 scripts/audit-branches.py --json report.json
```

Delete only the branches classified DELETE — and only when you confirm twice:

```bash
python3 scripts/audit-branches.py --delete --yes
```

The checker classifies every local and remote branch as DELETE, ASK, or KEEP. DELETE means the work is provably in the base branch: the tip is an ancestor of it, or every commit has an equivalent patch already on it (`git cherry` says `-`, which is how squash-merged branches are caught), or the branch's tree adds nothing over the merge-base. ASK means the branch holds unique commits git cannot prove are elsewhere, or has an open pull request — a human decides, the script never deletes these. KEEP means the base branch, the checked-out branch, a tagged tip, or a branch on the `--keep` list. Deletion is `git branch -d` locally (never `-D`) and `git push <remote> --delete` remotely.

Run the tests:

```bash
python3 tests/run_skill_tests.py
```

11 tests, all self-contained (fixtures are built in temp dirs, including synthetic repos for the merged, squash-merged, unmerged, tagged, and empty-diff cases, and a fake `gh` on PATH for the pull-request tests).
