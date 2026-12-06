---
name: branch-janitor
description: Audit a repo's branches and say, with evidence, which ones are safe to delete — and refuse the rest. Use when a branch list has grown past remembering, before deleting a branch someone asks "are you sure?" about, after a run of merged pull requests, or on a schedule to stop dead branches piling up. Classifies every local and remote branch as DELETE, ASK, or KEEP, proves the DELETEs with ancestry, patch-equivalence, and pull-request state, and deletes nothing unless told twice.
---

# Branch-janitor: sixteen branches outlived their pull requests

Saturday, December 6. My portfolio repo had 18 branches. Two of them were `main`. One held a unique commit nobody could prove was elsewhere. The other fifteen were dead: every one of them had a merged pull request behind it, and the oldest had been dead for 20 days. My skills repo had one more. Sixteen dead branch refs across two repos, and the reason was a single checkbox: GitHub's "Automatically delete head branches" was off on both repos, so, unless somebody deleted it by hand, every merge since November had left its branch behind. The full story is in the blog post ["Sixteen branches outlived their pull requests"](https://sanoj.dev/blog/sixteen-branches-outlived-their-pull-requests/) (December 6, 2026).

```bash
S="${CLAUDE_SKILL_DIR}/scripts"
python3 "$S/audit-branches.py" --check                # exit 1 when cleanup is pending
python3 "$S/audit-branches.py" --json report.json     # the full audit
python3 "$S/audit-branches.py" --delete --yes         # delete only the DELETEs
```

Tools: Python 3.10+. Standard library only, no packages, no model calls. `gh` is used for pull-request state when installed; without it, PR state is reported as unknown and never blocks a DELETE that git proves. `--check` exits 0 when there is nothing to delete, 1 when any branch is DELETE, 2 on error. Deletion uses `git branch -d` locally (never `-D`) and `git push <remote> --delete` remotely, and only runs when `--delete` and `--yes` are both given.

## The measurement behind it

The audit on the two repos, December 6, 2026. Every DELETE below has no commit without an equivalent patch on main, and a merged pull request; the one ASK has a unique commit git cannot place.

sine-portfolio — 18 branches: 15 DELETE, 1 ASK, 2 KEEP.

| Branch | Last commit | Evidence |
| --- | --- | --- |
| local anim/gather-circle-breaks-into-beads | Nov 30 | merged; PR #53 merged |
| local blog/2026-11-29-dead-code-detectors-cry-wolf | Nov 29 | merged; PR #49 merged |
| local blog/2026-12-01-readme-examples-one-section | Dec 1 | merged; PR #54 merged |
| local blog/2026-12-04-readme-listed-11-repo-had-13 | Dec 4 | merged; PR #61 merged |
| local docs/readme-refresh | Nov 28 | merged; PR #48 merged |
| local fix/blog-branch-links | Nov 25 | merged; PR #40 merged |
| local fix/epigcorpus-blog-link | Nov 26 | merged; PR #41 merged |
| local fix/matrix-post-gist-links | Dec 2 | merged; PR #59 merged |
| local fix/measure-chrome-cleanup | Nov 16 | **patch-equivalent**; PR #24 merged |
| local fix/sine-links-right-click | Nov 20 | merged; PR #34 merged |
| local site/sine-portfolio-first-project | Dec 6 | merged; PR #63 merged |
| remote blog/2026-11-18-chunk-by-section-not-by-word-count | Nov 18 | merged; PR #30 merged |
| remote blog/2026-11-26-what-0-7-actually-means | Nov 26 | merged; PR #42 merged |
| remote blog/2026-11-27-link-rot-is-self-inflicted | Nov 27 | merged; PR #43 merged |
| remote blog/2026-12-01-readme-examples-one-section | Dec 1 | merged; PR #54 merged |
| local restructure/blog-folders | Nov 17 | **ASK** — 1 unique commit, no equivalent patch; PR #26 closed unmerged |

claude-skills — 3 branches: 1 DELETE, 0 ASK, 2 KEEP.

| Branch | Last commit | Evidence |
| --- | --- | --- |
| remote skill/readme-run | Dec 1 | merged; PR #13 merged |

The trap is `fix/measure-chrome-cleanup`. Its pull request (#24) merged on November 16, but `git branch --merged` does not list it: the commit that landed on main (`b638081`) is a different commit from the one on the branch (`63c00b3`) — same parent, same subject, same patch, different id — so git sees the branch as unmerged. `git cherry` is what catches it — the branch's commit has an equivalent patch already on main, marked `-`. Squash-merged branches land in the same trap for the same reason: the commit that lands is a new commit, and ancestry cannot connect it back to the branch.

The counterweight is `restructure/blog-folders`. It looks the same — an old branch, no merge — but its one commit has no equivalent patch on main, and its pull request (#26) was closed without merging. The restructure it contains did land on main, through a different route, but git cannot prove that, so the skill says ASK and a human decides. A tool that deletes by age or by "looks merged" would have deleted both. This one deletes the first and refuses the second, and prints why.

Both repos had GitHub's "Automatically delete head branches" off (`delete_branch_on_merge: false`), which is why the pile existed at all. Turning it on stops the next pile; it does nothing about the branches already there, which is what the audit is for. The full before/after audit is in `examples/before-after.md`, with the JSON reports.

## What it checks — and what it does not

It owns the verdict for every branch, and nothing else:

- **DELETE.** The tip is an ancestor of the base branch, or every commit on the branch has an equivalent patch on the base (`git cherry` says `-` for all of them), or the branch's tree adds nothing over the merge-base (empty diff). No open pull request, no tag on the tip.
- **ASK.** The branch holds unique commits git cannot prove are elsewhere, has an open pull request, or its pull-request state is unknown. Nothing in this class is ever deleted by the script.
- **KEEP.** The base branch, the checked-out branch, a branch a tag points at, or a branch on the `--keep` list.

It never force-deletes. Local deletion is `git branch -d`, which itself refuses unmerged branches — the script's classification and git's own check have to agree. Remote deletion is one `git push <remote> --delete` per branch, after the same classification. It does not decide whether a branch *should* exist for process reasons (a release line, a branch someone is about to revive); that is what `--keep` and ASK are for.

## The convention it needs

A git repo, with the base branch detectable from `origin/HEAD`, or passed with `--base`. Remote branches are audited against `origin` by default (`--remote` to change it). The audit runs `git fetch --prune` first so remote-tracking refs match the remote; pass `--no-fetch` to skip that. Pull-request state comes from `gh pr list --head <branch>`; without `gh`, the report says so and the git evidence still stands on its own.

## Use it in CI

Run `--check` on a schedule, not on every pull request — branch cleanup is a weekly habit, not a gate. A failing check means dead branches are waiting; a human reads the table, runs `--delete --yes` when the DELETEs are all as expected, and the ASKs stay until someone looks at them. Pair it with turning on "Automatically delete head branches" (Settings → General → Pull Requests, or `gh repo edit --delete-branch-on-merge`) so the pile stops growing back.
