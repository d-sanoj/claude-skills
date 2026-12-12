# The synthetic test set, December 12, 2026

Ten chart-like figures built with known layout faults or none, checked
with default settings. Raw output: `synthetic-results.json`.

| Figure | Built as | Margins L/R/T/B | Verdict |
|---|---|---|---|
| 01-centered.png | centered chart, full-width tracks | 60/60/29/89 | ok |
| 02-cutoff-title.png | title drawn at x=-14 | 0/60/29/89 | EDGE-TOUCH:left, OFF-CENTER |
| 03-offcenter-24-57.png | the Dec 11 imbalance, rebuilt | 24/57/29/89 | OFF-CENTER |
| 04-decorative-wave.png | sine wave spanning full width, deliberate | 0/2/29/21 | EDGE-TOUCH:left,right |
| 05-gradient-bg.png | background lightens grey 19 to 69 | 0/0/29/0 | EDGE-TOUCH:bottom,left,right (false flag) |
| 06-light-bg.png | near-white background, dark ink | 60/60/29/185 | ok |
| 07-transparent.png | transparent background | 60/60/80/80 | ok |
| 08-small-offcenter.png | 8/19 margins on a 300 px image | 8/19/30/30 | OFF-CENTER |
| 09-centered.jpg | case 01 as JPEG quality 80 | 58/60/29/89 | ok |
| 10-narrow-left.png | diagram in left half only, deliberate | 60/440/29/89 | OFF-CENTER |

Tally: 4 clean passed, 3 faults caught, 2 deliberate designs flagged
for a human call, 1 false flag (the gradient — the checker assumes
one flat background colour).

Notes:

- The JPEG's left margin measured 58, not 60: compression halo around
  the content counts as content at the default threshold of 24. Two
  pixels, inside tolerance, but a reason not to set tolerances at zero.
- An earlier version of case 01 had no full-width bar tracks, so the
  longest bar ended at 90% of the layout width. The checker reported
  60/137 and flagged it. That was the ink telling the truth: without
  tracks or right-aligned labels, the empty space really is on the
  right, whatever the layout code intended.
- Case 04 is what `--allow-full-bleed` exists for. Case 10 has no
  exemption flag on purpose: a narrow diagram is a design decision,
  and the numbers (60 vs 440) are how it gets made explicitly.
