---
name: claim-check
description: Check every dated claim in a draft against a live primary source, the same day — and refuse the ones that don't trace. Use when a draft states dates, deadlines, prices that hold until a date, release or event dates, or an offer's expiry; before publishing anything with a date in it; or on a schedule over published posts, because dates rot faster than any other claim. Extracts the dated claims, fetches each cited source live, and reports MATCH, ABSENT, NO-SOURCE, FETCH-FAILED, or UNPARSED — with the matched text, so a human confirms the date is the same event.
---

# Claim-check: a date is the fastest-rotting claim in a draft

Monday, December 7. Somebody asked about Crunch Fitness coupons in McKinney, Texas. I found two offers. The first was real: code `BELLS`, $1 to join plus 30 days free at the Eldorado Parkway club, stated to end December 8, verified live on the join page that day. The second was not: a one-day Cyber Sale on December 12 at the new McKinney North club, first 500 join online for $1 plus the first month free. It sounded specific — a date, a club, a number of people — and it was wrong. A re-check the same day could not verify any December 12 sale at North. The only one-day Cyber Sale anywhere in the record was a July 10 press release announcing a sale on Saturday, July 11 — for the Eldorado Parkway club, not North, five months earlier. North was still in presale with Founder's Rate reservations, and its own pages said "coming soon". If the December 12 date had been waited for, the real offer — which ended December 8 — would have been gone.

The error was not a typo. It was a date taken from somewhere that was not the thing itself: a search result, an aggregator, a page that had copied the words "one-day Cyber Sale" away from their date and their club. Dates are the fastest-rotting claims in a draft. A price can sit still for a year; a deadline moves every day, and yesterday's true date is today's false one. The rule this skill enforces is simple: every dated claim in a draft must trace to a live primary source checked the same day, with the check date and the URL recorded. Search snippets, aggregators, and coupon sites do not count — they copy each other and never say when they checked.

```bash
S="${CLAUDE_SKILL_DIR}/scripts"
python3 "$S/extract-claims.py" draft.md --json claims.json
python3 "$S/check-claims.py" claims.json --json report.json
python3 "$S/check-claims.py" claims.json --check   # exit 1 unless
                                                   # every claim is MATCH
                                                   # or SKIPPED
```

Tools: Python 3.10+. Standard library only, no packages, no model calls. The checker fetches each cited source over HTTPS with a 20-second timeout. `--check` exits 0 when every claim is MATCH or SKIPPED, 1 when any claim is ABSENT, NO-SOURCE, FETCH-FAILED, or UNPARSED, 2 on input errors.

## The measurement behind it

The audit that built this skill ran on December 8, 2026, over the author's last seven blog posts (December 1–7). The extractor found 114 dated claims. The checker fetched every cited source live that day. The full report is in `examples/before-after.md`, with the JSON.

- **84 of 114 claims (74%) cite no source at all.** 30 of those are in tables (commit dates, landing dates in audit tables); the other 54 are in prose. Most are the author's own dated actions ("cloned on December 1", "run on December 2–3") or dates in figure captions — claims whose evidence is a measurement file in the post folder, not a web page. The rule for those is not "add a URL" but "name the file next to the claim, so a reader can re-run it".
- **23 claims had a cited source and were checked live: 16 MATCH, 4 ABSENT, 2 FETCH-FAILED, 1 UNPARSED.**
- **6 of the 16 MATCHes matched the date as a different event.** The date was on the page, but it was the author's dev.to join date, a blog's archive menu, an audit date, a post's publication date, a date a link disappeared, and the author's run date in a skill's README — not the event the claim was about. The checker records the matched text and its context for exactly this reason: MATCH means "the date is on the page", and a human reads the context to confirm it is the same event. A script that stopped at MATCH would have certified six claims on the wrong evidence.
- **The 4 ABSENTs were not wrong dates; they were wrong sources.** A repo front page was cited for a historical state ("13 folders on main at commit f76b8b8, December 1") that only the commit page can show, and an experiment repo was cited for the author's own run dates, whose evidence is the measurement file. The fix in each case is a better source, not a different date.
- **2 fetches hit a bot-challenge page** (PyPI returns "Client Challenge" to a plain HTTP client), and **1 source was a PDF**, which the checker does not parse. Both are reported as unverified, not as absent: the date might be right, and the tool cannot tell.

The audit's lesson is the skill's design: the script does triage — extraction, fetching, matching — and the human does the verdict. The two failure modes it catches are the two that matter: claims with no source at all, and claims whose source does not say what the draft says it says.

## What it checks — and what it does not

A dated claim is a sentence that states a date: a deadline, an expiry, a price that holds until a date, a release or event date. The extractor finds full dates ("December 8, 2026", "Dec 8", "2026-12-08", "8 December", "12/08/2026"), month precision ("November 2026"), and classifies each claim as `deadline` (an end/until/expiry word is nearby), `date`, or `retrieval` (a note about the author's own checking, like "verified Dec 7" — skipped by the checker, because it is not a claim about the world). It skips YAML frontmatter and fenced code blocks. A table row and a list item are each their own paragraph, so one bullet's link is never another bullet's source, and a claim's source is the link nearest its date in the sentence — a sentence can hold two claims about two things, each with its own link.

Verdicts:

- **MATCH.** A rendering of the claimed date appears on the cited source, fetched today. Renderings cover "December 8, 2026", "Dec 8, 2026", "8 December 2026", "2026-12-08", "12/08/2026", and zero-padded days; a month-precision claim also matches a full date in that month ("Nov 24, 2026" satisfies "November 2026"). The report records the matched rendering and the surrounding text. Read it: MATCH is the start of the human check, not the end of it.
- **ABSENT.** The source was fetched and the date is not on it. The usual causes are a wrong source (a front page cited for a historical state), a claim the page has since updated away, or a date that was never there. Fix the source or drop the claim; do not reword the date to fit.
- **NO-SOURCE.** The claim cites no link. Unverifiable by construction, and the most common verdict — 74% of the audit. For an outward claim, add the primary source. For a first-hand claim, name the measurement file.
- **FETCH-FAILED.** The source could not be fetched: HTTP error, timeout, DNS, or a bot-challenge page returned instead of the article (PyPI does this to plain HTTP clients). The claim stays unverified; a human opens the page in a browser.
- **UNPARSED.** The source is a PDF or another non-HTML document. The checker does not extract its text. Open it and check by hand.

It never rewrites the draft. It never decides a claim is true. It reports, with evidence, and the human decides. It does not check undated claims, numbers without dates, or whether a source is trustworthy — only whether the date the draft states is on the page the draft cites, today.

## What counts as a primary source

- The official page for the thing: the join page for an offer, the release page for a version, the preprint server for a paper, the repo's commit or release page for a landing date.
- A press release from the organization itself, on its own wire.
- A publication's own article page, for its own publication date.

Not a primary source: a search snippet, an aggregator, a coupon site, a summary page, a front page cited for a historical state, or a page about a different club, version, or event with the same name. Two clubs with the same brand, in the same town, are two different sources. "One-day Cyber Sale" is not a source; the release that announced it, with its date and its address, is.

## The convention it needs

A Markdown draft. Dates in prose, one claim per sentence where possible, the source linked in the same sentence as the claim — the extractor attaches the nearest link, so a link two paragraphs away is not a citation. Record the check date and the report alongside the draft; a dated claim verified last week is a dated claim verified last week, and the reader deserves to know which week.

## Use it in CI

Run `--check` on a draft before it publishes, not on every commit — a dated claim is checked the day the draft is finished, because the page it cites can change overnight. A failing check means a claim has no source, a wrong source, or a date the source does not carry; a human reads the table, fixes the source or drops the claim, and the ABSENTs stay until someone looks at them. Pair it with a rule the script cannot enforce: no dated claim ships without a primary source link in its own sentence.
