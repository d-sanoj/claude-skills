# Before / after: the audit on the author's two repos

December 6, 2026. The audit ran with the default report (no flags) on
`sine-portfolio` and `claude-skills`, with `gh` installed. The full
machine-readable reports are `audit-sine-portfolio.json` and
`audit-claude-skills.json` in this folder.

## Before: sine-portfolio

`git branch -a` listed 18 branches. The audit's verdict: 15 DELETE,
1 ASK, 2 KEEP.

```text
repo: /home/hatch/workspace/sine-portfolio  (base: main, remote: origin)
18 branches: 15 DELETE, 1 ASK, 2 KEEP

verdict branch                                               last         age  evidence
DELETE  local:anim/gather-circle-breaks-into-beads           2026-11-30    6d  merged into main (0 unique commits); pull request #53 merged
DELETE  local:blog/2026-11-29-dead-code-detectors-cry-wolf   2026-11-29    7d  merged into main (0 unique commits); pull request #49 merged
DELETE  local:blog/2026-12-01-readme-examples-one-section    2026-12-01    5d  merged into main (0 unique commits); pull request #54 merged
DELETE  local:blog/2026-12-04-readme-listed-11-repo-had-13   2026-12-04    2d  merged into main (0 unique commits); pull request #61 merged
DELETE  local:docs/readme-refresh                            2026-11-28    8d  merged into main (0 unique commits); pull request #48 merged
DELETE  local:fix/blog-branch-links                          2026-11-25   11d  merged into main (0 unique commits); pull request #40 merged
DELETE  local:fix/epigcorpus-blog-link                       2026-11-26   10d  merged into main (0 unique commits); pull request #41 merged
DELETE  local:fix/matrix-post-gist-links                     2026-12-02    3d  merged into main (0 unique commits); pull request #59 merged
DELETE  local:fix/measure-chrome-cleanup                     2026-11-16   20d  patch-equivalent: all 1 commit(s) already on main as other commits (same patch, different commit id — e.g. squash/rebase merge, or a re-created commit); pull request #24 merged
DELETE  local:fix/sine-links-right-click                     2026-11-20   16d  merged into main (0 unique commits); pull request #34 merged
KEEP    local:main                                           2026-12-06    0d  base branch
ASK     local:restructure/blog-folders                       2026-11-17   19d  1 unique commit(s) not on main; 1 commit(s) with no equivalent patch; pull request #26 closed unmerged
DELETE  local:site/sine-portfolio-first-project              2026-12-06    0d  merged into main (0 unique commits); pull request #63 merged
DELETE  remote:blog/2026-11-18-chunk-by-section-not-by-word-count 2026-11-18   18d  merged into main (0 unique commits); pull request #30 merged
DELETE  remote:blog/2026-11-26-what-0-7-actually-means       2026-11-26   10d  merged into main (0 unique commits); pull request #42 merged
DELETE  remote:blog/2026-11-27-link-rot-is-self-inflicted    2026-11-27    9d  merged into main (0 unique commits); pull request #43 merged
DELETE  remote:blog/2026-12-01-readme-examples-one-section   2026-12-01    5d  merged into main (0 unique commits); pull request #54 merged
KEEP    remote:main                                          2026-12-06    0d  base branch
```

Two rows deserve a second look. `fix/measure-chrome-cleanup` is the
trap: PR #24 merged on November 16, but `git branch --merged` does not
list the branch, because the commit that landed on main (`b638081`) is
a different commit from the one on the branch (`63c00b3`) — same parent,
same subject, same patch, different id. `git cherry` marks the branch's
commit `-`, equivalent patch on main — that is the evidence that makes
it DELETE. Squash-merged branches land in the same trap for the same
reason: the commit that lands is a new commit, and ancestry cannot
connect it back to the branch. `restructure/blog-folders`
is the counterweight: one unique commit, no equivalent patch, PR #26
closed unmerged on November 17. The restructure it contains did land on
main through a different route, but git cannot prove that, so the audit
says ASK and leaves it for a human.

## Before: claude-skills

```text
repo: /home/hatch/workspace/claude-skills  (base: main, remote: origin)
3 branches: 1 DELETE, 0 ASK, 2 KEEP

verdict branch                                               last         age  evidence
KEEP    local:main                                           2026-12-04    2d  base branch
KEEP    remote:main                                          2026-12-04    2d  base branch
DELETE  remote:skill/readme-run                              2026-12-01    5d  merged into main (0 unique commits); pull request #13 merged
```

## After (planned — nothing deleted yet)

The audit is a report, not a deletion: the author runs the delete step
only after reading it. After `python3 scripts/audit-branches.py
--delete --yes` on both repos, the branch lists become:

```text
$ git branch
* main
  restructure/blog-folders
$ git branch -r
  origin/main
```

on sine-portfolio — `restructure/blog-folders` stays until a human
decides what to do with its one unique commit — and on claude-skills,
`main` alone on both sides. Sixteen refs deleted,
fifteen distinct branch names (`blog/2026-12-01-readme-examples-one-section`
existed both locally and on the remote), one branch deliberately left
standing.

The same run also reports the cause: both repos have GitHub's
"Automatically delete head branches" off (`delete_branch_on_merge:
false`). Turning it on (`gh repo edit --delete-branch-on-merge`) stops
the next pile; the audit clears the one already there.
