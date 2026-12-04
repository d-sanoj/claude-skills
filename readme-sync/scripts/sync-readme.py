#!/usr/bin/env python3
"""Keep a repo README's index list in sync with the folders on disk.

A README that lists a repo's contents — skills, plugins, examples, tools —
goes stale the moment someone adds a folder and forgets the list. The list
looks complete, so nobody notices: the missing entry is invisible from the
front door.

This checker owns membership, order, and ordinals — and nothing else:

- every folder with a marker file (default: SKILL.md) must have one entry
- entries must be in the order the folders landed (git first-commit date)
- the trailing ordinal ("Eleventh skill in this repo.") must match position

It never rewrites an existing entry's wording. Descriptions are the author's;
the checker only adds missing lines, removes orphans and duplicates, reorders,
and renumbers. A generated entry takes its display name from the folder's
README.md title line and its description from the first sentence of the
SKILL.md frontmatter description.

Usage:
    python3 sync-readme.py [--root DIR] [--check] [--json REPORT] [README.md]

--check exits 0 when the list is in sync, 1 when it drifted, 2 on error.
Without --check it rewrites the README in place and exits 0. --json writes
a machine-readable report. Standard library only; Python 3.10+.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ENTRY_RE = re.compile(
    r"^-\s+\*\*(?P<name>.+?)\*\*\s+—\s+\[(?P<slug>[^\]]+)\]\((?P<link>[^)]+)\)"
    r":\s+(?P<body>.*)$"
)
ORDINAL_TAIL_RE = re.compile(
    r"\s+(?P<word>[A-Z][A-Za-z-]+)\s+skill in this repo\.$"
)
HEADING_RE = re.compile(r"^##\s+(?P<title>.+?)\s*$")

_ONES = ["", "first", "second", "third", "fourth", "fifth", "sixth",
         "seventh", "eighth", "ninth"]
_TEENS = ["tenth", "eleventh", "twelfth", "thirteenth", "fourteenth",
          "fifteenth", "sixteenth", "seventeenth", "eighteenth",
          "nineteenth"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty"]


def ordinal_word(n):
    """1 -> 'First', 21 -> 'Twenty-first', 13 -> 'Thirteenth'."""
    if n < 1 or n > 59:
        raise ValueError(f"ordinal out of range: {n}")
    if n < 10:
        word = _ONES[n]
    elif n < 20:
        word = _TEENS[n - 10]
    else:
        tens, ones = divmod(n, 10)
        word = _TENS[tens] + ("-" + _ONES[ones] if ones else "")
    return word.capitalize()


def first_sentence(text):
    """Text up to the first period followed by a space or end of string."""
    text = " ".join(text.split())
    match = re.search(r"\.\s|\.$", text)
    if match:
        return text[: match.start() + 1]
    return text


def frontmatter_description(skill_md):
    """The description: line of the SKILL.md frontmatter, or None."""
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("---"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None
    for line in parts[1].splitlines():
        if line.startswith("description:"):
            value = line.split("description:", 1)[1].strip().strip("\"'")
            return value or None
    return None


def readme_title(folder_readme):
    """The '# Title' line of a folder README, or None."""
    for line in folder_readme.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return None


def readme_first_paragraph(folder_readme):
    """First non-heading, non-blank paragraph of a folder README, or None."""
    in_code = False
    for line in folder_readme.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("```"):
            in_code = not in_code
        if in_code or not line.strip() or line.startswith("#"):
            continue
        return line.strip()
    return None


def git_first_commit_dates(root):
    """{folder: (unix timestamp, log position) of its first commit}.

    Log position counts commits from the top of `git log` (newest first),
    so a larger position means an older commit. The timestamp is the
    primary order; the position only breaks same-second ties, and the
    folder name breaks ties inside one commit.
    """
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "log", "--diff-filter=A",
             "--format=COMMIT:%at", "--name-only"],
            capture_output=True, text=True, timeout=30, check=True,
        )
    except (subprocess.SubprocessError, FileNotFoundError, OSError):
        return {}
    dates = {}
    current_stamp = None
    position = -1
    for raw in out.stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("COMMIT:"):
            current_stamp = int(line.split(":", 1)[1])
            position += 1
            continue
        folder = line.split("/", 1)[0]
        if current_stamp is not None:
            # git log runs newest first; overwriting keeps the oldest
            # commit, which is the folder's first commit.
            dates[folder] = (current_stamp, position)
    return dates


def discover_folders(root, marker):
    """Subdirectories of root containing the marker file, in landing order."""
    folders = sorted(
        p.name for p in root.iterdir()
        if p.is_dir() and not p.name.startswith(".") and (p / marker).is_file()
    )
    dates = git_first_commit_dates(root)
    dated = sorted(
        (f for f in folders if f in dates),
        key=lambda f: (dates[f][0], -dates[f][1], f),
    )
    undated = sorted(f for f in folders if f not in dates)
    return dated + undated, bool(dates) and len(undated) == 0


def parse_section(lines, heading):
    """Return (start, end) line indexes of the entries block in the section.

    start is the first entry line, end is one past the last entry line.
    Returns (None, None) when the heading or no entries are found.
    """
    in_section = False
    start = end = None
    for i, line in enumerate(lines):
        m = HEADING_RE.match(line)
        if m:
            if in_section:
                break
            if m.group("title") == heading:
                in_section = True
            continue
        if in_section and ENTRY_RE.match(line):
            if start is None:
                start = i
            end = i + 1
    return start, end


def generated_entry(folder, root, position):
    """The list line for a folder that has none, from its own files."""
    skill_md = root / folder / "SKILL.md"
    folder_readme = root / folder / "README.md"
    name = readme_title(folder_readme) if folder_readme.is_file() else None
    name = name or folder
    desc = frontmatter_description(skill_md) if skill_md.is_file() else None
    if desc is None and folder_readme.is_file():
        desc = readme_first_paragraph(folder_readme)
    if desc:
        desc = first_sentence(desc)
        desc = desc[0].lower() + desc[1:]
    else:
        desc = folder
    ordinal = ordinal_word(position)
    return f"- **{name}** — [{folder}]({folder}): {desc} {ordinal} skill in this repo."


def renumber(line, position):
    """Replace the trailing ordinal phrase with the one for position."""
    m = ORDINAL_TAIL_RE.search(line)
    if not m:
        return line, False
    new_word = ordinal_word(position)
    if m.group("word") == new_word:
        return line, False
    return line[: m.start()] + f" {new_word} skill in this repo.", True


def check(root, readme_path, heading="Skills", marker="SKILL.md"):
    """Compare the README list against the folders. Returns (report, lines)."""
    text = readme_path.read_text(encoding="utf-8")
    lines = text.split("\n")
    folders, order_verified = discover_folders(root, marker)
    start, end = parse_section(lines, heading)
    entries = []
    unparsed = []
    if start is not None:
        for line in lines[start:end]:
            m = ENTRY_RE.match(line)
            if m:
                entries.append(m.groupdict() | {"line": line})
            elif line.strip():
                unparsed.append(line)
    listed = [e["slug"] for e in entries]
    missing = [f for f in folders if f not in listed]
    orphans = [s for s in listed if s not in folders]
    seen, duplicates = set(), []
    for slug in listed:
        if slug in seen:
            duplicates.append(slug)
        seen.add(slug)
    listed_in_order = [s for s in listed if s in folders]
    order_ok = listed_in_order == [f for f in folders if f in listed]
    renumber_needed = []
    for pos, slug in enumerate(listed_in_order, start=1):
        entry = next(e for e in entries if e["slug"] == slug)
        _, changed = renumber(entry["line"], pos)
        if changed:
            renumber_needed.append(slug)
    drift = bool(missing or orphans or duplicates or not order_ok
                 or renumber_needed or unparsed)
    report = {
        "readme": str(readme_path),
        "section": heading,
        "listed": len(listed),
        "on_disk": len(folders),
        "missing": missing,
        "orphans": orphans,
        "duplicates": sorted(set(duplicates)),
        "order_ok": order_ok,
        "renumber_needed": renumber_needed,
        "unparsed_lines": unparsed,
        "order_verified_by_git": order_verified,
        "in_sync": not drift,
    }
    return report, lines, (start, end), entries, folders


def fix(root, readme_path, heading="Skills", marker="SKILL.md"):
    """Rewrite the README list to match the folders. Returns the report."""
    report, lines, (start, end), entries, folders = check(
        root, readme_path, heading, marker
    )
    if report["unparsed_lines"]:
        raise ValueError(
            "non-entry lines inside the ## "
            f"{heading} list that I will not rewrite: {report['unparsed_lines']}"
        )
    if report["in_sync"]:
        return report, []
    by_slug = {}
    for e in entries:
        by_slug.setdefault(e["slug"], e["line"])
    new_lines = []
    actions = []
    for pos, folder in enumerate(folders, start=1):
        if folder in by_slug:
            line, changed = renumber(by_slug[folder], pos)
            if changed:
                actions.append(f"renumbered {folder} to {ordinal_word(pos)}")
            new_lines.append(line)
        else:
            line = generated_entry(folder, root, pos)
            new_lines.append(line)
            actions.append(f"added {folder} as {ordinal_word(pos)}")
    for orphan in report["orphans"]:
        actions.append(f"removed orphan entry {orphan}")
    for dup in report["duplicates"]:
        actions.append(f"removed duplicate entry {dup}")
    if start is None:
        # No entries yet: insert after the heading (and its blank line).
        for i, line in enumerate(lines):
            m = HEADING_RE.match(line)
            if m and m.group("title") == heading:
                insert_at = i + 1
                if insert_at < len(lines) and lines[insert_at] == "":
                    insert_at += 1
                lines[insert_at:insert_at] = new_lines + [""]
                break
        else:
            raise ValueError(f"section '## {heading}' not found in {readme_path}")
    else:
        lines[start:end] = new_lines
    readme_path.write_text("\n".join(lines), encoding="utf-8")
    report["in_sync"] = True
    report["actions"] = actions
    return report, actions


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("readme", nargs="?", default="README.md")
    parser.add_argument("--root", default=".")
    parser.add_argument("--section", default="Skills")
    parser.add_argument("--marker", default="SKILL.md")
    parser.add_argument("--check", action="store_true",
                        help="report drift, do not rewrite; exit 1 if drifted")
    parser.add_argument("--json", dest="json_path", default=None,
                        help="write the report as JSON to this file")
    args = parser.parse_args(argv)

    root = Path(args.root)
    readme_path = Path(args.readme)
    if not readme_path.is_absolute():
        readme_path = root / readme_path
    if not readme_path.is_file():
        print(f"error: no such file: {readme_path}", file=sys.stderr)
        return 2

    if args.check:
        report, _, _, _, _ = check(root, readme_path, args.section, args.marker)
        actions = []
    else:
        try:
            report, actions = fix(root, readme_path, args.section, args.marker)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

    if args.json_path:
        Path(args.json_path).write_text(json.dumps(report, indent=2) + "\n",
                                        encoding="utf-8")
    listed, on_disk = report["listed"], report["on_disk"]
    print(f"README list: {listed} entries; folders on disk: {on_disk}")
    if report["missing"]:
        print(f"missing from the list: {', '.join(report['missing'])}")
    if report["orphans"]:
        print(f"listed but no folder: {', '.join(report['orphans'])}")
    if report["duplicates"]:
        print(f"listed twice: {', '.join(report['duplicates'])}")
    if not report["order_ok"]:
        print("listed in the wrong order")
    if report["renumber_needed"]:
        print(f"wrong ordinal: {', '.join(report['renumber_needed'])}")
    if report["unparsed_lines"]:
        print(f"non-entry lines in the list: {report['unparsed_lines']}")
    if not report["order_verified_by_git"]:
        print("warning: order not verified by git history "
              "(no git dates for some folders)")
    for action in actions:
        print(f"fixed: {action}")
    if report["in_sync"] and args.check:
        print("in sync")
    return 0 if (report["in_sync"] or not args.check) else 1


if __name__ == "__main__":
    sys.exit(main())
