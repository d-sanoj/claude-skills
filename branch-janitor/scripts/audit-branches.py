#!/usr/bin/env python3
"""Audit a repo's branches and say, with evidence, which are safe to delete.

Every merged pull request leaves a branch behind unless the repo deletes
it — GitHub only does that when "Automatically delete head branches" is
on, and it is off unless someone turns it on. The branches pile up until
nobody can tell which ones still hold work, and the one-liner everyone
reaches for (`git branch --merged | xargs git branch -d`) gets two things
wrong: it cannot see squash-merged branches, whose commits were rewritten
on the way in, and it will happily delete anything merged — including a
branch someone meant to keep.

This checker classifies every local and remote branch into one of three
verdicts, each with the evidence behind it:

- DELETE: the branch's work is provably in the base branch — its tip is
  an ancestor of the base, or every one of its commits has an equivalent
  patch already on the base (`git cherry` says `-`), or its tree adds
  nothing over the merge-base (empty diff). No open pull request.
- ASK: the branch holds unique commits git cannot prove are elsewhere,
  has an open pull request, or its pull-request state is unknown. A
  human decides; the script never deletes these.
- KEEP: the base branch, the checked-out branch, a branch a tag points
  at, or a branch on the --keep list.

Nothing is deleted unless --delete --yes are both given, and even then
only DELETE branches, with `git branch -d` (never -D) locally and
`git push <remote> --delete` remotely. The default run is a report.

Usage:
    python3 audit-branches.py [--root DIR] [--base BRANCH]
        [--remote NAME] [--keep a,b] [--check] [--json REPORT]
        [--delete --yes] [--no-fetch]

--check exits 1 when any branch is classified DELETE (cleanup pending),
0 when there is nothing to delete, 2 on error. --json writes a
machine-readable report. Standard library only; Python 3.10+. `gh` is
used for pull-request state when it is installed; without it, PR state
is reported as unknown and never blocks a DELETE that git proves.
"""

import argparse
import json
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path


def run_git(root, args, check=False):
    """Run git in root; return (returncode, stdout). Raises on spawn failure."""
    proc = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True, text=True, timeout=60,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def is_git_repo(root):
    rc, _, _ = run_git(root, ["rev-parse", "--git-dir"])
    return rc == 0


def detect_base(root, remote):
    """The default branch: origin/HEAD, else main, else master."""
    rc, out, _ = run_git(root, ["symbolic-ref", "--short",
                                f"refs/remotes/{remote}/HEAD"])
    if rc == 0 and out.startswith(f"{remote}/"):
        return out[len(remote) + 1:]
    for candidate in ("main", "master"):
        rc, _, _ = run_git(root, ["show-ref", "--verify", "--quiet",
                                  f"refs/heads/{candidate}"])
        if rc == 0:
            return candidate
    raise RuntimeError("could not detect the base branch; pass --base")


def current_branch(root):
    _, out, _ = run_git(root, ["branch", "--show-current"])
    return out or None


def list_branches(root, remote):
    """[(kind, name, sha, unix_ts, date, author)] for local + remote refs."""
    branches = []
    rc, out, _ = run_git(root, ["for-each-ref",
                                "--format=%(refname) %(objectname) "
                                "%(committerdate:unix) %(committerdate:short) "
                                "%(authorname)",
                                "refs/heads/", f"refs/remotes/{remote}/"])
    if rc != 0:
        raise RuntimeError("could not list branches")
    for line in out.splitlines():
        parts = line.split(" ", 4)
        if len(parts) < 5:
            continue
        ref, sha, ts, day, author = parts
        if ref == f"refs/remotes/{remote}/HEAD":
            continue
        if ref.startswith("refs/heads/"):
            kind, name = "local", ref[len("refs/heads/"):]
        else:
            kind, name = "remote", ref[len(f"refs/remotes/{remote}/"):]
        branches.append({
            "kind": kind, "name": name, "sha": sha,
            "last_commit_unix": int(ts), "last_commit": day, "author": author,
        })
    return branches


def is_ancestor(root, sha, base):
    rc, _, _ = run_git(root, ["merge-base", "--is-ancestor", sha, base])
    return rc == 0


def cherry_status(root, base, sha):
    """'+' commits (no equivalent on base) and '-' commits (equivalent)."""
    _, out, _ = run_git(root, ["cherry", base, sha])
    plus = minus = 0
    for line in out.splitlines():
        if line.startswith("+ "):
            plus += 1
        elif line.startswith("- "):
            minus += 1
    return plus, minus


def diff_is_empty(root, base, sha):
    _, out, _ = run_git(root, ["diff", "--stat", f"{base}...{sha}"])
    return out == ""


def tags_pointing_at(root, sha):
    _, out, _ = run_git(root, ["tag", "--points-at", sha])
    return [t for t in out.splitlines() if t]


def unique_commit_count(root, base, sha):
    _, out, _ = run_git(root, ["rev-list", "--count", f"{base}..{sha}"])
    try:
        return int(out)
    except ValueError:
        return -1


def pr_state(root, branch_name, gh_available):
    """(state, number, title) for the newest PR with this head branch.

    state is MERGED, OPEN, CLOSED, NONE, or UNKNOWN (gh missing/failed).
    """
    if not gh_available:
        return "UNKNOWN", None, None
    proc = subprocess.run(
        ["gh", "pr", "list", "--head", branch_name, "--state", "all",
         "--limit", "1", "--json", "number,state,title"],
        cwd=str(root), capture_output=True, text=True, timeout=60,
    )
    if proc.returncode != 0:
        return "UNKNOWN", None, None
    try:
        items = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        return "UNKNOWN", None, None
    if not items:
        return "NONE", None, None
    pr = items[0]
    return pr["state"], pr["number"], pr["title"]


def age_days(unix_ts):
    return (date.today() - date.fromtimestamp(unix_ts)).days


def classify(root, branch, base, current, keep, gh_available):
    """Return the branch dict with verdict + reasons filled in."""
    name, sha = branch["name"], branch["sha"]
    branch["age_days"] = age_days(branch["last_commit_unix"])
    branch["reasons"] = []
    branch["pr_state"], branch["pr_number"], branch["pr_title"] = \
        pr_state(root, name, gh_available)
    branch["tags"] = tags_pointing_at(root, sha)

    if name == base:
        branch["verdict"] = "KEEP"
        branch["reasons"].append("base branch")
        return branch
    if branch["kind"] == "local" and name == current:
        branch["verdict"] = "KEEP"
        branch["reasons"].append("currently checked out")
        return branch
    if name in keep:
        branch["verdict"] = "KEEP"
        branch["reasons"].append("on the --keep list")
        return branch
    if branch["tags"]:
        branch["verdict"] = "KEEP"
        branch["reasons"].append(f"tag points at it: {', '.join(branch['tags'])}")
        return branch
    if branch["pr_state"] == "OPEN":
        branch["verdict"] = "ASK"
        branch["reasons"].append(f"open pull request #{branch['pr_number']}")
        return branch

    merged = is_ancestor(root, sha, base)
    unique = unique_commit_count(root, base, sha)
    branch["unique_commits"] = unique
    if merged:
        branch["verdict"] = "DELETE"
        branch["reasons"].append(f"merged into {base} ({unique} unique commits)")
        if branch["pr_state"] == "MERGED":
            branch["reasons"].append(f"pull request #{branch['pr_number']} merged")
        return branch

    plus, minus = cherry_status(root, base, sha)
    branch["cherry_plus"] = plus
    branch["cherry_minus"] = minus
    if unique == 0 or (plus == 0 and minus > 0):
        branch["verdict"] = "DELETE"
        branch["reasons"].append(
            f"patch-equivalent: all {minus} commit(s) already on {base} "
            "as other commits (same patch, different commit id — "
            "e.g. squash/rebase merge, or a re-created commit)")
        if branch["pr_state"] == "MERGED":
            branch["reasons"].append(f"pull request #{branch['pr_number']} merged")
        return branch
    if diff_is_empty(root, base, sha):
        branch["verdict"] = "DELETE"
        branch["reasons"].append(
            "no net change over the merge-base (empty diff) — "
            "the tip tree is already in history")
        return branch

    branch["verdict"] = "ASK"
    branch["reasons"].append(f"{unique} unique commit(s) not on {base}")
    if plus:
        branch["reasons"].append(f"{plus} commit(s) with no equivalent patch")
    if branch["pr_state"] == "CLOSED":
        branch["reasons"].append(
            f"pull request #{branch['pr_number']} closed unmerged")
    elif branch["pr_state"] == "NONE":
        branch["reasons"].append("no pull request found for this branch")
    elif branch["pr_state"] == "UNKNOWN":
        branch["reasons"].append("pull-request state unknown (gh not available)")
    return branch


def audit(root, base, remote, keep, do_fetch=True):
    if not is_git_repo(root):
        raise RuntimeError(f"not a git repository: {root}")
    if do_fetch:
        run_git(root, ["fetch", "--prune", remote])
    current = current_branch(root)
    gh_available = shutil.which("gh") is not None
    branches = list_branches(root, remote)
    results = [classify(root, b, base, current, keep, gh_available)
               for b in branches]
    results.sort(key=lambda b: (b["kind"], b["name"]))
    summary = {
        "repo": str(Path(root).resolve()),
        "base": base,
        "remote": remote,
        "current_branch": current,
        "gh_available": gh_available,
        "branches": len(results),
        "delete": sum(1 for b in results if b["verdict"] == "DELETE"),
        "ask": sum(1 for b in results if b["verdict"] == "ASK"),
        "keep": sum(1 for b in results if b["verdict"] == "KEEP"),
    }
    return summary, results


def delete_branches(root, remote, results):
    """Delete DELETE branches. Returns (deleted, failed) name lists."""
    deleted, failed = [], []
    for b in results:
        if b["verdict"] != "DELETE":
            continue
        if b["kind"] == "local":
            rc, _, err = run_git(root, ["branch", "-d", b["name"]])
        else:
            rc, _, err = run_git(root, ["push", remote, "--delete", b["name"]])
        if rc == 0:
            deleted.append(f"{b['kind']}:{b['name']}")
        else:
            failed.append(f"{b['kind']}:{b['name']} ({err.strip()})")
    return deleted, failed


def print_table(summary, results):
    print(f"repo: {summary['repo']}  (base: {summary['base']}, "
          f"remote: {summary['remote']})")
    if not summary["gh_available"]:
        print("warning: gh not found — pull-request state unknown")
    print(f"{len(results)} branches: "
          f"{summary['delete']} DELETE, {summary['ask']} ASK, "
          f"{summary['keep']} KEEP")
    print()
    print(f"{'verdict':<7} {'branch':<52} {'last':<11} {'age':>4}  evidence")
    for b in results:
        label = f"{b['kind']}:{b['name']}"
        evidence = "; ".join(b["reasons"])
        print(f"{b['verdict']:<7} {label:<52} {b['last_commit']:<11} "
              f"{b['age_days']:>3}d  {evidence}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", default=".")
    parser.add_argument("--base", default=None,
                        help="base branch (default: detected from origin/HEAD)")
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--keep", default="",
                        help="comma-separated extra branches to keep")
    parser.add_argument("--check", action="store_true",
                        help="exit 1 when any branch is DELETE, else 0")
    parser.add_argument("--json", dest="json_path", default=None,
                        help="write the report as JSON to this file")
    parser.add_argument("--delete", action="store_true",
                        help="delete DELETE branches (requires --yes)")
    parser.add_argument("--yes", action="store_true",
                        help="confirm the deletion plan printed above")
    parser.add_argument("--no-fetch", action="store_true",
                        help="skip git fetch --prune before auditing")
    args = parser.parse_args(argv)

    root = Path(args.root)
    if not is_git_repo(root):
        print(f"error: not a git repository: {root}", file=sys.stderr)
        return 2
    try:
        base = args.base or detect_base(root, args.remote)
        summary, results = audit(root, base, args.remote,
                                 [k for k in args.keep.split(",") if k],
                                 do_fetch=not args.no_fetch)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    report = dict(summary)
    report["results"] = results
    if args.json_path:
        Path(args.json_path).write_text(json.dumps(report, indent=2) + "\n",
                                        encoding="utf-8")

    if args.delete and not args.yes:
        print_table(summary, results)
        print()
        print(f"error: {summary['delete']} branch(es) would be deleted — "
              "re-run with --delete --yes to confirm",
              file=sys.stderr)
        return 2

    if args.delete:
        deleted, failed = delete_branches(root, args.remote, results)
        for name in deleted:
            print(f"deleted {name}")
        for name in failed:
            print(f"failed to delete {name}", file=sys.stderr)
        if failed:
            return 1
        print(f"deleted {len(deleted)} branch(es); "
              f"{summary['ask']} ASK branch(es) left untouched")
        return 0

    print_table(summary, results)
    if args.check:
        return 1 if summary["delete"] else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
