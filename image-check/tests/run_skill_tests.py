#!/usr/bin/env python3
"""Self-contained tests for check-images.py. Run: python3 tests/run_skill_tests.py"""
import json
import os
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "check-images.py")
BG = (19, 19, 19)
INK = (235, 232, 225)
YELLOW = (242, 193, 78)

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"ok   {name}")
    else:
        failed += 1
        print(f"FAIL {name} {detail}")


def make(tmp, name, draw, size=(900, 500)):
    im = Image.new("RGB", size, BG)
    draw(ImageDraw.Draw(im))
    path = os.path.join(tmp, name)
    im.save(path)
    return path


def run(paths, *extra):
    out = os.path.join(tempfile.mkdtemp(), "report.json")
    proc = subprocess.run(
        [sys.executable, SCRIPT, *paths, "--json", out, *extra],
        capture_output=True, text=True)
    report = json.load(open(out)) if os.path.exists(out) else []
    return proc, {os.path.basename(r["file"]): r for r in report}


def main():
    tmp = tempfile.mkdtemp()
    centered = make(tmp, "centered.png",
                    lambda d: d.rectangle([100, 80, 799, 419], fill=INK))
    cutoff = make(tmp, "cutoff.png",
                  lambda d: d.rectangle([0, 80, 700, 419], fill=INK))
    # The December 11 case in miniature: 24 px left, 57 px right.
    offcenter = make(tmp, "offcenter.png",
                     lambda d: d.rectangle([24, 80, 842, 419], fill=INK))
    blank = make(tmp, "blank.png", lambda d: None)
    bleed = make(tmp, "cover-bleed.png",
                 lambda d: (d.rectangle([100, 80, 799, 300], fill=INK),
                            d.rectangle([0, 440, 899, 499], fill=YELLOW)))
    cramped = make(tmp, "cramped.png",
                   lambda d: d.rectangle([8, 80, 891, 419], fill=INK))
    faint = make(tmp, "faint.png",
                 lambda d: d.rectangle([100, 80, 799, 419],
                                       fill=(35, 35, 35)))
    broken = os.path.join(tmp, "broken.png")
    open(broken, "wb").write(b"not an image")

    proc, r = run([centered])
    check("centered passes", proc.returncode == 0 and r["centered.png"]["flags"] == [])
    check("centered margins exact",
          r["centered.png"]["margins"] == {"left": 100, "right": 100,
                                           "top": 80, "bottom": 80},
          str(r["centered.png"]["margins"]))

    proc, r = run([cutoff])
    check("cut-off flagged EDGE-TOUCH:left",
          proc.returncode == 1
          and "EDGE-TOUCH:left" in r["cutoff.png"]["flags"])
    check("cut-off edge pixels counted",
          r["cutoff.png"]["edge_pixels"]["left"] == 340,
          str(r["cutoff.png"]["edge_pixels"]))

    proc, r = run([offcenter])
    check("24 vs 57 flagged OFF-CENTER",
          "OFF-CENTER" in r["offcenter.png"]["flags"]
          and r["offcenter.png"]["margins"]["left"] == 24
          and r["offcenter.png"]["margins"]["right"] == 57)

    proc, r = run([blank])
    check("blank flagged EMPTY", r["blank.png"]["flags"] == ["EMPTY"])

    proc, r = run([bleed])
    check("full-bleed band flagged without exemption",
          any(f.startswith("EDGE-TOUCH") for f in r["cover-bleed.png"]["flags"]))
    proc, r = run([bleed], "--allow-full-bleed", "cover")
    check("full-bleed exempt by name, margins still reported",
          proc.returncode == 0 and r["cover-bleed.png"]["full_bleed_exempt"]
          and r["cover-bleed.png"]["margins"]["bottom"] == 0)

    proc, r = run([cramped])
    check("8px margin flagged LOW-MARGIN",
          any(f.startswith("LOW-MARGIN") for f in r["cramped.png"]["flags"]))

    proc, r = run([faint])
    check("near-background content is not content at threshold 24",
          r["faint.png"]["flags"] == ["EMPTY"])
    proc, r = run([faint], "--threshold", "8")
    check("lower threshold finds faint content",
          r["faint.png"]["flags"] == []
          and r["faint.png"]["margins"]["left"] == 100)

    proc, r = run([broken])
    check("unreadable file is a verdict, not a crash",
          proc.returncode == 1 and r["broken.png"]["flags"] == ["UNREADABLE"])

    proc = subprocess.run([sys.executable, SCRIPT, "/no/such/file.png"],
                          capture_output=True, text=True)
    check("missing file exits 2", proc.returncode == 2)

    proc, r = run([centered, cutoff, offcenter], "--check")
    check("batch gate exits 1 when any image flagged", proc.returncode == 1)
    check("batch summary counts", "3 images, 2 flagged" in proc.stdout,
          proc.stdout)

    # A GIF checks its first frame (the poster-frame convention).
    gif = os.path.join(tmp, "anim.gif")
    f1 = Image.new("RGB", (900, 500), BG)
    ImageDraw.Draw(f1).rectangle([100, 80, 799, 419], fill=INK)
    f2 = Image.new("RGB", (900, 500), BG)
    ImageDraw.Draw(f2).rectangle([0, 0, 899, 499], fill=INK)
    f1.save(gif, save_all=True, append_images=[f2])
    proc, r = run([gif])
    check("GIF first frame checked, later frames ignored",
          proc.returncode == 0 and r["anim.gif"]["margins"]["left"] == 100)

    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
