#!/usr/bin/env python3
"""Extract dated claims from a Markdown draft.

A dated claim is a sentence that states a date: a deadline, an expiry,
a price that holds until a date, a release or event date. Each claim is
reported with the sentence it appears in, its line number, its type,
and the nearest link in the same paragraph, if any — that link is the
claim's cited source, and check-claims.py tests it.

Usage:
    python3 extract-claims.py draft.md [--json claims.json]
    python3 extract-claims.py post1.md post2.md --json claims.json

Skips YAML frontmatter and fenced code blocks: a date in a code sample
or in the post's own metadata is not a claim. A date in a sentence
about when something was checked ("verified Dec 7") is marked
type "retrieval": it is a note about the author's own checking, not a
claim about the world, and the checker skips it.

Exit 0. Prints a summary and, without --json, the claims as JSON.
"""

import argparse
import json
import re
import sys
from pathlib import Path

MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9, "october": 10,
    "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}
MONTH_RE = (
    r"(January|February|March|April|May|June|July|August|September|"
    r"October|November|December|Jan\.?|Feb\.?|Mar\.?|Apr\.?|Jun\.?|"
    r"Jul\.?|Aug\.?|Sep\.?|Sept\.?|Oct\.?|Nov\.?|Dec\.?)"
)
ORD = r"(?:st|nd|rd|th)?"

DATE_PATTERNS = [
    # 2026-12-08
    re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"),
    # December 8, 2026 / Dec 8, 2026 / December 8th / Dec 8
    re.compile(rf"\b{MONTH_RE}\s+(\d{{1,2}}){ORD},?\s*(\d{{4}})?\b"),
    # 8 December 2026 / 8 Dec 2026 / 8 December
    re.compile(rf"\b(\d{{1,2}}){ORD}\s+{MONTH_RE},?\s*(\d{{4}})?\b"),
    # 12/08/2026 (month/day/year)
    re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b"),
    # March 2026 (month precision, no day)
    re.compile(rf"\b{MONTH_RE}\s+(\d{{4}})\b"),
]

DEADLINE_WORDS = re.compile(
    r"\b(ends?|until|expir\w+|deadline|last day|sale|offer|"
    r"cutoff|cut-off|closes?|closing|starts?|begins?|"
    r"launches?|releases?|ships?|announced|published)\b",
    re.IGNORECASE,
)
RETRIEVAL_WORDS = re.compile(
    r"\b(checked|verified|accessed|retrieved|confirmed|"
    r"re-?checked|looked up|fetched)\b",
    re.IGNORECASE,
)
PRICE_RE = re.compile(r"\$\s?\d")
LINK_RE = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)")
AUTOLINK_RE = re.compile(r"<(https?://[^>\s]+)>")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
TABLE_RE = re.compile(r"^\s*\|")

SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(`])")


def month_number(name):
    return MONTHS[name.rstrip(".").lower()]


def parse_date(match, pattern_index):
    """Return (year, month, day, raw) or None for a regex match."""
    g = match.groups()
    # Strip a trailing ", " left when the year is absent ("Dec 2, no link").
    raw = match.group(0).strip().rstrip(",").strip()
    if pattern_index == 0:  # ISO
        year, month, day = int(g[0]), int(g[1]), int(g[2])
    elif pattern_index == 1:  # Month Day[, Year]
        month = month_number(g[0])
        day = int(g[1])
        year = int(g[2]) if g[2] else None
    elif pattern_index == 2:  # Day Month[, Year]
        day = int(g[0])
        month = month_number(g[1])
        year = int(g[2]) if g[2] else None
    elif pattern_index == 3:  # M/D/YYYY
        month, day, year = int(g[0]), int(g[1]), int(g[2])
    else:  # Month YYYY, no day
        month = month_number(g[0])
        day = None
        year = int(g[1])
    if not (1 <= month <= 12 and (day is None or 1 <= day <= 31)):
        return None
    return year, month, day, raw


def strip_body_lines(text):
    """Yield (line_number, line) with frontmatter and fenced code removed."""
    lines = text.splitlines()
    out = []
    i = 0
    if lines and lines[0].strip() == "---":
        i = 1
        while i < len(lines) and lines[i].strip() != "---":
            i += 1
        i += 1  # skip closing ---
    in_fence = False
    for n, line in enumerate(lines[i:], start=i + 1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        out.append((n, line))
    return out


def split_sentences(paragraph_lines):
    """Split paragraph lines into (sentence_text, start_line)."""
    text = " ".join(line.strip() for _, line in paragraph_lines)
    start_line = paragraph_lines[0][0] if paragraph_lines else 0
    sentences = []
    pos = 0
    for part in SENTENCE_SPLIT.split(text):
        sentences.append((part.strip(), start_line))
    return [s for s in sentences if s[0]]


def extract_file(path):
    text = Path(path).read_text(encoding="utf-8")
    kept = strip_body_lines(text)
    # Group into paragraphs (blank-line separated). A table row and a
    # list item are each their own paragraph: a whole table is not one
    # sentence, and one bullet's link is not another bullet's source.
    paragraphs = []
    current = []
    for n, line in kept:
        if not line.strip():
            if current:
                paragraphs.append(current)
                current = []
        elif TABLE_RE.match(line) or LIST_RE.match(line):
            if current:
                paragraphs.append(current)
            paragraphs.append([(n, line)])
            current = []
        else:
            current.append((n, line))
    if current:
        paragraphs.append(current)

    claims = []
    seen = set()
    for para in paragraphs:
        para_text = " ".join(line for _, line in para)
        para_links = LINK_RE.findall(para_text) or AUTOLINK_RE.findall(para_text)
        for sentence, line_no in split_sentences(para):
            # Links in the sentence, with end positions: a claim's source
            # is the link whose text ends nearest before its date — the
            # link that introduces it, not the next link along. A sentence
            # can hold two claims about two things ("link-guard merged
            # Nov 27 and dead-code-hunt merged Nov 29"), each with its
            # own link.
            sent_links = [
                (m.end(), m.group(1))
                for m in LINK_RE.finditer(sentence)
            ] or [
                (m.end(), m.group(1))
                for m in AUTOLINK_RE.finditer(sentence)
            ]
            for idx, pattern in enumerate(DATE_PATTERNS):
                for m in pattern.finditer(sentence):
                    parsed = parse_date(m, idx)
                    if parsed is None:
                        continue
                    year, month, day, raw = parsed
                    key = (sentence, raw)
                    if key in seen:
                        continue
                    seen.add(key)
                    if sent_links:
                        source = min(sent_links,
                                     key=lambda p: abs(p[0] - m.start()))[1]
                    else:
                        source = para_links[0] if para_links else None
                    if RETRIEVAL_WORDS.search(sentence):
                        kind = "retrieval"
                    elif DEADLINE_WORDS.search(sentence):
                        kind = "deadline"
                    else:
                        kind = "date"
                    if day is None:
                        date_iso = f"{year:04d}-{month:02d}"
                    elif year:
                        date_iso = f"{year:04d}-{month:02d}-{day:02d}"
                    else:
                        date_iso = f"--{month:02d}-{day:02d}"
                    claims.append({
                        "id": len(claims) + 1,
                        "file": str(path),
                        "line": line_no,
                        "text": sentence,
                        "date_raw": raw,
                        "date_iso": date_iso,
                        "month": month,
                        "day": day,
                        "year": year,
                        "type": kind,
                        "has_price": bool(PRICE_RE.search(sentence)),
                        "source": source,
                    })
    return claims


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+", help="Markdown files to scan")
    ap.add_argument("--json", dest="json_out", default=None,
                    help="Write the claims as JSON to this file")
    args = ap.parse_args(argv)

    claims = []
    for f in args.files:
        claims.extend(extract_file(f))
    # Renumber across files.
    for i, claim in enumerate(claims, start=1):
        claim["id"] = i

    data = {"files": args.files, "total": len(claims), "claims": claims}
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(data, indent=2), encoding="utf-8")
    else:
        print(json.dumps(data, indent=2))

    by_type = {}
    for c in claims:
        by_type[c["type"]] = by_type.get(c["type"], 0) + 1
    with_source = sum(1 for c in claims if c["source"])
    print(f"{len(claims)} dated claims "
          f"({', '.join(f'{k}: {v}' for k, v in sorted(by_type.items()))}); "
          f"{with_source} with a cited source, "
          f"{len(claims) - with_source} without one.",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
