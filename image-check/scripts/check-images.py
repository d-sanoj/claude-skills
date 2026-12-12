#!/usr/bin/env python3
"""Measure figure margins and flag cut-off or off-center content.

For each image: estimate the background colour from the border pixels,
mark every pixel that differs from it as content, take the content
bounding box, and report the four margins. Flags:

  EDGE-TOUCH   content reaches an edge (margin <= --edge px): the
               classic cut-off label. Reports how many content pixels
               sit on each edge, so a deliberate full-bleed band is
               distinguishable from one clipped letter.
  OFF-CENTER   left and right margins differ by more than
               --center-tol px and more than --center-pct of the width.
  LOW-MARGIN   a margin is positive but under --min-margin-pct of
               that dimension: technically inside, visually cramped.
  EMPTY        no pixel differs from the background.
  UNREADABLE   the file could not be opened as an image.

Exit codes: 0 = no flags, 1 = at least one flag, 2 = usage/input error.
With --check the same codes apply; it exists so CI reads clearly.
--allow-full-bleed NAME (repeatable, substring match) exempts a file
from EDGE-TOUCH only; its margins are still reported.

Requires Pillow. No network, no model calls.
"""
import argparse
import json
import os
import sys
from collections import Counter

try:
    from PIL import Image, ImageChops
except ImportError:
    sys.exit("check-images.py needs Pillow: pip install Pillow")


def background_colour(im):
    """Most common colour among border pixels (sampled)."""
    w, h = im.size
    px = im.load()
    step = max(1, min(w, h) // 200)
    border = []
    for x in range(0, w, step):
        border.append(px[x, 0][:3])
        border.append(px[x, h - 1][:3])
    for y in range(0, h, step):
        border.append(px[0, y][:3])
        border.append(px[w - 1, y][:3])
    return Counter(border).most_common(1)[0][0]


def analyse(path, args):
    result = {"file": path}
    try:
        im = Image.open(path)
        im.load()
    except Exception as exc:  # unreadable is a verdict, not a crash
        result.update(flags=["UNREADABLE"], error=str(exc))
        return result
    if getattr(im, "is_animated", False):
        im.seek(0)
    im = im.convert("RGBA")
    w, h = im.size
    result.update(width=w, height=h, bytes=os.path.getsize(path))
    bg = background_colour(im)
    result["background"] = "#%02x%02x%02x" % bg
    # Composite transparency onto the background, then diff against it:
    # a pixel is content when any channel differs by more than tol.
    flat = Image.new("RGB", (w, h), bg)
    flat.paste(im, mask=im.split()[3])
    diff = ImageChops.difference(flat, Image.new("RGB", (w, h), bg))
    r_ch, g_ch, b_ch = diff.split()
    strongest = ImageChops.lighter(ImageChops.lighter(r_ch, g_ch), b_ch)
    mask = strongest.point(lambda v: 255 if v > args.threshold else 0)
    bbox = mask.getbbox()  # (min_x, min_y, max_x+1, max_y+1) or None
    def edge_count(box):
        return mask.crop(box).histogram()[255]
    edge = {"left": edge_count((0, 0, 1, h)),
            "right": edge_count((w - 1, 0, w, h)),
            "top": edge_count((0, 0, w, 1)),
            "bottom": edge_count((0, h - 1, w, h))}
    if bbox is None:
        min_x = min_y = 0
        max_x = max_y = -1
    else:
        min_x, min_y, max_x, max_y = bbox[0], bbox[1], bbox[2] - 1, bbox[3] - 1
    if max_x < 0:
        result.update(flags=["EMPTY"], margins=None, edge_pixels=edge)
        return result
    margins = {"left": min_x, "right": w - 1 - max_x,
               "top": min_y, "bottom": h - 1 - max_y}
    result.update(bbox=[min_x, min_y, max_x, max_y], margins=margins,
                  edge_pixels=edge)
    flags = []
    full_bleed = any(s in os.path.basename(path)
                     for s in args.allow_full_bleed)
    touched = [side for side, m in margins.items() if m <= args.edge]
    if touched and not full_bleed:
        flags.append("EDGE-TOUCH:" + ",".join(sorted(touched)))
    lr_diff = abs(margins["left"] - margins["right"])
    # Tolerance scales with width, with a floor so small images are
    # not held to sub-pixel centring.
    if lr_diff > max(args.center_tol, args.center_pct / 100.0 * w):
        flags.append("OFF-CENTER")
    low = [side for side in ("left", "right")
           if args.edge < margins[side] < args.min_margin_pct / 100.0 * w]
    low += [side for side in ("top", "bottom")
            if args.edge < margins[side] < args.min_margin_pct / 100.0 * h]
    if low:
        flags.append("LOW-MARGIN:" + ",".join(sorted(low)))
    result["flags"] = flags
    result["full_bleed_exempt"] = bool(full_bleed and touched)
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("images", nargs="+", help="image files to check")
    p.add_argument("--json", metavar="FILE", help="write JSON report")
    p.add_argument("--check", action="store_true",
                   help="gate mode for CI (same exit codes)")
    p.add_argument("--threshold", type=int, default=24,
                   help="colour distance from background that counts "
                        "as content (default 24)")
    p.add_argument("--edge", type=int, default=2,
                   help="margin at or below this is EDGE-TOUCH (default 2)")
    p.add_argument("--center-tol", type=int, default=8,
                   help="left/right margin difference in px that counts "
                        "as off-center (default 8)")
    p.add_argument("--center-pct", type=float, default=2.0,
                   help="...and above this %% of width (default 2)")
    p.add_argument("--min-margin-pct", type=float, default=1.5,
                   help="margin under this %% of the dimension is "
                        "LOW-MARGIN (default 1.5)")
    p.add_argument("--allow-full-bleed", action="append", default=[],
                   metavar="NAME",
                   help="filename substring exempt from EDGE-TOUCH "
                        "(repeatable); margins still reported")
    args = p.parse_args(argv)
    for path in args.images:
        if not os.path.isfile(path):
            print(f"no such file: {path}", file=sys.stderr)
            return 2
    results = [analyse(path, args) for path in args.images]
    for r in results:
        name = os.path.basename(r["file"])
        if r.get("margins"):
            m = r["margins"]
            print(f"{name}: {r['width']}x{r['height']} "
                  f"margins L{m['left']} R{m['right']} "
                  f"T{m['top']} B{m['bottom']} "
                  f"{' '.join(r['flags']) if r['flags'] else 'ok'}")
        else:
            print(f"{name}: {' '.join(r['flags'])}")
    flagged = sum(1 for r in results if r["flags"])
    print(f"{len(results)} images, {flagged} flagged")
    if args.json:
        with open(args.json, "w") as fh:
            json.dump(results, fh, indent=2)
    return 1 if flagged else 0


if __name__ == "__main__":
    sys.exit(main())
