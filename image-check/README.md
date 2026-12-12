# Image-check

Measure every figure's margins before publishing and flag content that touches an edge or sits off-center — instead of trusting a glance at the preview.

December 11, 2026: a post shipped with one figure cut off at the edge and one off-center, after both had been looked at and called fine. A later measurement found 24 px of margin on the left of a third figure and 57 px on the right. This skill is the measurement that should have run first. The full story is in the [December 12, 2026 post on sanoj.dev](https://sanoj.dev/blog/).

Original work, built from the author's own figure failures and tested on ten synthetic figures with known faults. MIT license — see LICENSE.

## Install

Copy this folder into `~/.claude/skills/` (every project) or `<project>/.claude/skills/` (one project):

```bash
cp -r image-check ~/.claude/skills/
```

Requires Python 3.10+ and Pillow (`pip install Pillow`). No network, no model calls.

## Use

Check a folder of figures before publishing:

```bash
python3 scripts/check-images.py img/*.png img/*.gif
```

Gate it in CI, exempting a deliberate full-bleed cover by name:

```bash
python3 scripts/check-images.py img/*.png --allow-full-bleed cover --check
```

For each image the checker estimates the background from the border pixels, takes the content bounding box, and reports the four margins with one of five verdicts: EDGE-TOUCH (content reaches an edge — the cut-off label; edge-pixel counts show how much ink sits on the edge), OFF-CENTER (left/right margins disagree beyond a width-scaled tolerance), LOW-MARGIN (inside the frame but cramped), EMPTY (nothing differs from the background), UNREADABLE (not an image it can open). GIFs are checked on their first frame. It assumes a flat background — gradients and photos flag for a human look — and it never edits the image.

On the ten synthetic figures it was built against: 4 clean figures passed, 3 real faults were caught (a cut-off title, a 24/57 off-center chart, the same imbalance at 300 px wide), 2 deliberate designs were flagged for a human call, and 1 gradient background false-flagged. Details in `examples/before-after.md`.

Run the tests:

```bash
python3 tests/run_skill_tests.py
```

16 tests, all self-contained (synthetic figures generated in a temp folder, including the 24 vs 57 case at full size and a GIF whose later frames touch every edge).
