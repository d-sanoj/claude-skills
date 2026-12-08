#!/usr/bin/env python3
"""Check dated claims against their cited sources, live.

Reads the JSON from extract-claims.py. For every claim with a cited
source link, it fetches that page today and checks whether the claimed
date appears on it, in any common rendering ("December 8, 2026",
"Dec 8, 2026", "2026-12-08", "December 8", ...). The matched rendering
and its surrounding text are recorded, because a date on a page only
counts when it is the same event — the human reads the context.

Verdicts:
  MATCH        the date appears on the cited source, fetched today.
  ABSENT       the source was fetched, the date is not on it.
  NO-SOURCE    the claim cites no source: unverifiable by construction.
  FETCH-FAILED the source could not be fetched (HTTP error, timeout,
               DNS, or a bot-challenge page instead of the article);
               the claim stays unverified, with the reason.
  UNPARSED     the source is a PDF (or another non-HTML document);
               the checker does not extract its text, so the claim
               stays unverified.
  SKIPPED      a retrieval note ("verified Dec 7"): a note about the
               author's own checking, not a claim about the world.

Usage:
    python3 check-claims.py claims.json [--json report.json]
    python3 check-claims.py claims.json --check   # CI: exit 1 unless
                                                  # every claim is MATCH
                                                  # or SKIPPED

Exit 0 when every claim is MATCH or SKIPPED, 1 when any claim is
ABSENT, NO-SOURCE, or FETCH-FAILED, 2 on usage or input errors.
Standard library only. No model calls.
"""

import argparse
import html
import json
import re
import sys
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
]
MONTH_ABBR = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
    "Oct", "Nov", "Dec",
]

USER_AGENT = "claim-check/1.0 (+https://sanoj.dev/blog/)"


def renderings(year, month, day):
    """(label, regex) pairs for every common way this date is written.

    A month-precision claim ("November 2026") also matches a full date
    in that month ("Nov 24, 2026"): the page is more precise than the
    claim, not contradicting it.
    """
    name = MONTH_NAMES[month - 1]
    abbr = MONTH_ABBR[month - 1]
    pairs = []

    def lit(text):
        pairs.append((text, r"\b" + re.escape(text) + r"\b"))

    if day is None:
        # Month precision only: "March 2026".
        for text in (f"{name} {year}", f"{abbr} {year}",
                     f"{abbr}. {year}", f"{year}-{month:02d}"):
            lit(text)
        # A full date in the same month also satisfies the claim.
        pairs.append((f"{abbr} ?, {year} (any day)",
                      rf"\b(?:{name}|{abbr})\.?\s+\d{{1,2}}"
                      rf"(?:st|nd|rd|th)?,?\s+{year}\b"))
        pairs.append((f"? {abbr} {year} (any day)",
                      rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+"
                      rf"(?:{name}|{abbr})\.?,?\s+{year}\b"))
        return pairs
    if year:
        for text in (
            f"{name} {day}, {year}", f"{abbr} {day}, {year}",
            f"{abbr}. {day}, {year}", f"{day} {name} {year}",
            f"{day} {abbr} {year}", f"{name} {day}th, {year}",
            f"{name} {day}st, {year}", f"{name} {day}nd, {year}",
            f"{name} {day}rd, {year}", f"{year}-{month:02d}-{day:02d}",
            f"{month:02d}/{day:02d}/{year}", f"{month}/{day}/{year}",
            f"{name} {day:02d}, {year}", f"{abbr} {day:02d}, {year}",
            f"{day:02d} {name} {year}",
        ):
            lit(text)
    for text in (
        f"{name} {day}", f"{abbr} {day}", f"{abbr}. {day}",
        f"{day} {name}", f"{name} {day}th", f"{name} {day}st",
        f"{name} {day}nd", f"{name} {day}rd",
    ):
        lit(text)
    return sorted(pairs, key=lambda p: -len(p[0]))


CHALLENGE_TITLES = re.compile(
    r"(client challenge|just a moment|attention required|"
    r"please verify|verify you are human|are you a robot|"
    r"access denied|security check)",
    re.IGNORECASE,
)


def strip_html(page):
    """Crude but honest text extraction: drop script/style, strip tags."""
    page = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", page)
    page = re.sub(r"(?s)<[^>]+>", " ", page)
    page = html.unescape(page)
    return re.sub(r"\s+", " ", page).strip()


def fetch_text(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        raw = resp.read(2_000_000)
    return raw.decode(charset, errors="replace"), \
        resp.headers.get_content_type(), raw


def find_rendering(text, pairs):
    """Return (label, context) for the first rendering found, else None."""
    for label, pattern in pairs:
        m = re.compile(pattern, re.IGNORECASE).search(text)
        if m:
            start = max(0, m.start() - 80)
            end = min(len(text), m.end() + 80)
            return label, text[start:end].strip()
    return None


def check_claim(claim, timeout):
    if claim["type"] == "retrieval":
        return {**claim, "verdict": "SKIPPED",
                "detail": "retrieval note, not a claim about the world"}
    if not claim.get("source"):
        return {**claim, "verdict": "NO-SOURCE",
                "detail": "no cited source link in the paragraph"}
    try:
        page, content_type, _raw = fetch_text(claim["source"], timeout)
    except urllib.error.HTTPError as e:
        return {**claim, "verdict": "FETCH-FAILED",
                "detail": f"HTTP {e.code} fetching {claim['source']}"}
    except Exception as e:  # timeout, DNS, SSL, ...
        return {**claim, "verdict": "FETCH-FAILED",
                "detail": f"{type(e).__name__}: {e}"}
    if content_type == "application/pdf":
        return {**claim, "verdict": "UNPARSED",
                "detail": "source is a PDF; date text is not extracted"}
    title = re.search(r"(?is)<title>(.*?)</title>", page)
    if title and CHALLENGE_TITLES.search(title.group(1)):
        return {**claim, "verdict": "FETCH-FAILED",
                "detail": "bot-challenge page returned instead of the "
                          f"article ({title.group(1).strip()!r})"}
    text = strip_html(page)
    found = find_rendering(
        text, renderings(claim["year"], claim["month"], claim["day"]))
    if found:
        label, context = found
        return {**claim, "verdict": "MATCH",
                "detail": f"found as {label!r} on the source",
                "match": label, "context": context}
    return {**claim, "verdict": "ABSENT",
            "detail": f"date {claim['date_raw']!r} not found on the source"}


def report_table(results):
    lines = ["| # | Claim | Verdict | Detail |",
             "| --- | --- | --- | --- |"]
    for r in results:
        lines.append(
            f"| {r['id']} | {r['text'][:90]} | {r['verdict']} | "
            f"{r['detail'][:110]} |")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("claims", help="claims JSON from extract-claims.py")
    ap.add_argument("--json", dest="json_out", default=None,
                    help="Write the full report as JSON to this file")
    ap.add_argument("--check", action="store_true",
                    help="Exit 1 unless every claim is MATCH or SKIPPED")
    ap.add_argument("--timeout", type=float, default=20,
                    help="Seconds per source fetch (default 20)")
    args = ap.parse_args(argv)

    try:
        data = json.loads(Path(args.claims).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"claim-check: cannot read {args.claims}: {e}", file=sys.stderr)
        return 2

    today = date.today().isoformat()
    results = [check_claim(c, args.timeout) for c in data["claims"]]
    counts = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1

    report = {
        "checked_on": today,
        "files": data.get("files", []),
        "total": len(results),
        "counts": counts,
        "results": results,
    }
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(report, indent=2), encoding="utf-8")

    print(f"Checked {len(results)} dated claims on {today}: "
          + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    print()
    print(report_table(results))

    bad = counts.get("ABSENT", 0) + counts.get("NO-SOURCE", 0) \
        + counts.get("FETCH-FAILED", 0) + counts.get("UNPARSED", 0)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
