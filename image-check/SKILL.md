---
name: image-check
description: Measure every figure's margins before publishing and flag content that touches an edge or sits off-center — instead of trusting a glance at the preview. Use when a post, deck, or report ships generated figures, charts, covers, or diagrams; after regenerating any image; or in CI over an image folder. Estimates the background from the border pixels, takes the content bounding box, and reports EDGE-TOUCH, OFF-CENTER, LOW-MARGIN, EMPTY, or UNREADABLE with the measured margins, so a deliberate full-bleed design is a named exemption, not an accident nobody noticed.
---

# Image-check: a glance is not a measurement

December 11, 2026. A post went up with two figures wrong: one had content cut off at the edge, one sat off-center. Both had been looked at. Both had been called fine. A later measurement of a third figure put numbers on the same failure: 24 px of margin on the left, 57 px on the right — a 33 px imbalance that is obvious once measured and easy to miss in a preview thumbnail, where the eye reads the chart and not the frame.

The rule this skill enforces: no figure ships on a glance. Every image gets its content bounding box measured and its four margins reported before the pull request opens. Content touching an edge is flagged with the count of content pixels on that edge, so how much ink sits on the edge is on the record — a solid band puts hundreds of pixels there, a clipped letter or thin line a handful — and a deliberate design becomes a named exemption instead of an accident. Left and right margins that disagree beyond a width-scaled tolerance are flagged with both numbers, so "off-center" is a measurement a human can accept or fix, not a vibe.

```bash
S="${CLAUDE_SKILL_DIR}/scripts"
python3 "$S/check-images.py" img/*.png img/*.gif
python3 "$S/check-images.py" img/*.png --allow-full-bleed cover --check
python3 "$S/check-images.py" img/*.png --json report.json
```

Tools: Python 3.10+ and Pillow. No network, no model calls. Exit 0 when nothing is flagged, 1 when anything is, 2 on input errors.

## The measurement behind it

Built and tested December 12, 2026, on ten synthetic chart-like figures with known layout faults or none (full table in `examples/before-after.md`, raw results in `examples/synthetic-results.json`):

- **4 clean figures passed**: a centered chart (margins 60/60), the same chart on a near-white background (60/60), a transparent-background figure (60/60), and the centered chart re-saved as JPEG quality 80 (58/60 — compression halo moved the measured left margin by 2 px, still inside tolerance).
- **3 real faults were caught**: a title drawn at x=-14 (EDGE-TOUCH:left, left margin 0), the December 11 imbalance rebuilt at 24/57 (OFF-CENTER), and the same imbalance scaled to a 300 px image at 8/19 (OFF-CENTER — the tolerance has an 8 px floor so small images are checked, not excused).
- **2 deliberate designs were flagged for a human call**: a decorative wave spanning the full width (EDGE-TOUCH:left,right) and a narrow diagram occupying roughly the left half (OFF-CENTER, margins 60/440). The checker measures ink, not intent. The first is what `--allow-full-bleed` is for; the second is a design decision the numbers make explicit.
- **1 false flag**: a vertical gradient background (lightening from grey 19 to 69) was reported as content touching three edges, because the checker assumes one flat background colour. Gradient and photographic backgrounds need a human look; the flag at least forces one.

One more lesson from building the test set: the first synthetic "centered" chart had bars ending at 90% of the layout width and no full-width track, and the checker reported margins of 60/137. It was right about the ink. A bar chart whose longest bar stops short genuinely has more empty space on the right, whatever the layout code intended.

## What it checks — and what it does not

For each image it estimates the background as the most common colour among sampled border pixels, marks every pixel differing from it by more than `--threshold` (default 24, any channel) as content, and reports the content bounding box and margins. GIFs are checked on their first frame, the frame that shows before the animation runs; a separate poster image is checked as its own file.

- **EDGE-TOUCH** — a margin of 2 px or less (`--edge`). The report counts content pixels on each edge. `--allow-full-bleed NAME` exempts matching filenames from this flag only; margins are still reported, and the exemption is named in the JSON.
- **OFF-CENTER** — left/right margins differ by more than max(8 px, 2% of width). Vertical imbalance is reported but not flagged: titles at the top and captions at the bottom make vertical asymmetry normal.
- **LOW-MARGIN** — a margin above the edge-touch threshold but under 1.5% of that dimension: inside the frame, visually cramped.
- **EMPTY** — no pixel differs from the background. Also what a figure drawn in near-background colours reports at the default threshold; lower `--threshold` if faint content is real.
- **UNREADABLE** — the file is not an image the checker can open. A verdict, not a crash.

It does not judge whether a figure is good, legible, or honest. It does not read text, check labels against data, or know that a wave was meant to bleed. Flat backgrounds only: gradients and photos will flag, by design, until a human looks. It never edits the image; it reports margins and a human (or the generating script) fixes them.

## The convention it needs

Figures generated by a script, on a flat background, with margins chosen in code — so a flag has a one-line fix in the generator and a re-run proves it. Name deliberate full-bleed files so the exemption list stays short and readable (`cover`, not `final-v2`). Run it on the exact files being published, at final size: margins measured on a draft export are margins of a different image.

## Use it in CI

Gate the image folder before publish:

```bash
python3 scripts/check-images.py content/**/img/*.png --allow-full-bleed cover --check
```

A failing check means a figure touches an edge nobody exempted, sits off-center beyond tolerance, or could not be read. Fix the generator, regenerate, and re-measure — never widen the tolerance to make a specific figure pass without writing down why. Pair it with the rule the script cannot enforce: a human still opens every figure at full size once. The checker catches the frame; the human catches the content.
