# Claim-check

Check every dated claim in a draft against a live primary source, the same day — and refuse the ones that don't trace.

Monday, December 7: two Crunch Fitness offers, both specific, one real and one not. The `BELLS` code — $1 to join plus 30 days free — was verified live on the join page, stated to end December 8. The one-day Cyber Sale on December 12 at the new McKinney North club was wrong: the only one-day Cyber Sale in the record was a July 10 press release announcing a sale on Saturday, July 11, for the Eldorado Parkway club, not North. The date had been copied away from its club and its month. The full story is in the [December 8, 2026 post on sanoj.dev](https://sanoj.dev/blog/).

Original work, built from the author's own audit of his last seven posts (114 dated claims, checked live on December 8, 2026) with stdlib-only scripts. MIT license — see LICENSE.

## Install

Copy this folder into `~/.claude/skills/` (every project) or `<project>/.claude/skills/` (one project):

```bash
cp -r claim-check ~/.claude/skills/
```

Requires Python 3.10+. Standard library only — no packages, no network beyond fetching the cited sources, no model calls.

## Use

Extract the dated claims from a draft, then check each one against its cited source, live:

```bash
python3 scripts/extract-claims.py draft.md --json claims.json
python3 scripts/check-claims.py claims.json --json report.json
```

Gate a draft before it publishes (exit 1 unless every claim is MATCH or SKIPPED — use this on a schedule over published posts, too):

```bash
python3 scripts/check-claims.py claims.json --check
```

The extractor finds full dates, month precision, and deadline language, skips frontmatter and code blocks, and attaches each claim to the link nearest its date in the sentence. The checker fetches each cited source today and reports one of five verdicts: MATCH (the date is on the source — read the recorded context to confirm it is the same event), ABSENT (fetched, date not on it), NO-SOURCE (no cited link: unverifiable by construction), FETCH-FAILED (HTTP error, timeout, or a bot-challenge page instead of the article), UNPARSED (a PDF or other non-HTML source). It never rewrites the draft and never decides a claim is true; it reports, with evidence, and a human decides.

Run the tests:

```bash
python3 tests/run_skill_tests.py
```

23 tests, all self-contained (fixture Markdown for the extractor, a local HTTP server for the checker — including the Crunch case in miniature: a December 12 claim against a page that only says July 11).
