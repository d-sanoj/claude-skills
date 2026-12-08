# Before / after: the Crunch date error, and the audit that followed

## Before — December 7, 2026

Somebody asked about Crunch Fitness coupons in McKinney, Texas. Two offers came back:

| Offer | What was said | What the live check found |
| --- | --- | --- |
| `BELLS` at the Eldorado Parkway club | $1 to join + 30 days free, ends December 8 | Verified live on the join page the same day: the code applied, $1 enrollment, 30 days free. |
| One-day Cyber Sale on December 12 at McKinney North | First 500 join online for $1 + first month free | Could not be verified. The only one-day Cyber Sale in the record was a July 10 press release announcing a sale on Saturday, July 11 — for the Eldorado Parkway club, not North, five months earlier. North was still in presale, "coming soon". |

The December 12 date had been copied away from its club and its month. It was specific — a date, a club, a number of people — and it was wrong. The correction went out the same day: do not wait for December 12. The real offer ended December 8.

Re-checked on the morning of December 8, 2026 (06:58 CST, live browser): the `BELLS` offer was still live and applied — $1.00 enrollment and 30 days free on all three membership cards, $1.08 due today. But the rendered page stated no end date at all: no "expire", no "December" anywhere on it. So "ends December 8" could not be re-confirmed from the page itself; the offer was live that morning and the page was silent on when it stops. The page also showed a third date for the annual fee — $59.99 due Feb 6 — where December 7 had seen Feb 1 in one place and Feb 3 in another. Prices were unchanged: Base $15.99/mo, Peak $24.99/mo, Peak Results $29.99/mo, $2.25 processing fee.

## After — the audit, December 8, 2026

The skill was run over the author's last seven blog posts (December 1–7, 2026):

```bash
python3 scripts/extract-claims.py content/blog/blog-30-12-01-2026/*.md \
  content/blog/blog-31-12-02-2026/*.md content/blog/blog-32-12-03-2026/*.md \
  content/blog/blog-33-12-04-2026/*.md content/blog/blog-34-12-05-2026/*.md \
  content/blog/blog-35-12-06-2026/*.md content/blog/blog-36-12-07-2026/*.md \
  --json claims-30-36.json
python3 scripts/check-claims.py claims-30-36.json --json report-30-36.json
```

Result: **114 dated claims. 84 (74%) cite no source. 7 are retrieval notes. 23 were checked live: 16 MATCH, 4 ABSENT, 2 FETCH-FAILED, 1 UNPARSED.** The full report is `audit-posts-30-36.json`.

Reading the 16 MATCHes, 6 matched the date as a *different event*:

| Claim | Matched text | Why it does not confirm the claim |
| --- | --- | --- |
| dev.to article, November 28, 2026 | "Joined Nov 28, 2026" | The author's account join date, not the article's date. |
| The Bored Dev article, October 2026 | "October 2026" in the archive menu | The blog's archive list, not the article's date. |
| Link-guard landed November 27 | "The second audit is today, Friday, November 27" | The audit's date, not the merge date. |
| Dead-code-hunt landed November 29 | "29 November 2026" | The post's publication date, not the landing date. |
| Dead-code-hunt merged November 29 | "Saturday, November 29: I ran knip…" | The author's run date in the skill's README, not the merge date. |
| Link-guard merged November 27 | "gone by November 27" | The date a linked article disappeared, not the merge date. |

The other 10 MATCHes genuinely confirm their claims — a publication date on the publisher's page, a submission date on the preprint server, a release date in a CHANGELOG. The 4 ABSENTs were not wrong dates but wrong sources: a repo front page cited for a historical state only a commit page can show, and an experiment repo cited for the author's own run dates, whose evidence is the measurement file in the post folder. The 2 FETCH-FAILEDs are PyPI returning a bot-challenge page to a plain HTTP client; the 1 UNPARSED is a preprint PDF.

The audit changed nothing in the seven posts — the dates were all fine. It changed how the next draft gets written: every dated claim gets its primary source in its own sentence, or it does not ship.
