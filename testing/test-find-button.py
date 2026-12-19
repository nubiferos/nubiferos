#!/usr/bin/env python3
"""Synthetic-frame tests for testing/lib/find_button.py.

Every case here is a false positive or false negative that actually happened
while building the install harness, each of which cost a real VM run:

  - the install progress bar at LOW fill was read as a button at x=0.29, and a
    completion check built on "a button reappeared" powered a VM off at 1.3GB;
  - the progress bar at HIGH fill was read as a dialog, because the percentage
    label drawn over it splits the fill into button-width segments;
  - the sidebar's permanently-visible About/Debug buttons were the only thing
    found on a page with no Next button;
  - the confirmation dialog went UNDETECTED when span-merging used a 10px
    tolerance, because Install Now and Go Back are 7px apart.

Frames are synthetic rather than captured so this runs anywhere, in CI, with
no 1GB artifacts. Coordinates mirror the real 1280x800 installer.

Run: python3 testing/test-find-button.py
"""
import importlib.util
import os
import subprocess
import sys
import tempfile

BTN = (52, 152, 219)          # Calamares' button blue, measured from a frame
BG = (236, 240, 241)          # page background
DARK = (46, 62, 80)           # desktop / sidebar
W, H = 1280, 800

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("fb", os.path.join(HERE, "lib", "find_button.py"))
fb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fb)


class Frame:
    def __init__(self):
        self.px = bytearray()
        for _ in range(W * H):
            self.px += bytes(BG)

    def rect(self, x0, y0, x1, y1, colour):
        for y in range(max(0, y0), min(H, y1)):
            row = y * W * 3
            for x in range(max(0, x0), min(W, x1)):
                self.px[row + x * 3: row + x * 3 + 3] = bytes(colour)

    def write(self, path):
        with open(path, "wb") as fh:
            fh.write(b"P6\n%d %d\n255\n" % (W, H))
            fh.write(bytes(self.px))


def sidebar(f):
    """Every real frame has the branding sidebar with About/Debug."""
    f.rect(128, 139, 318, 790, DARK)
    f.rect(128, 762, 222, 790, BTN)        # About
    f.rect(222, 762, 318, 790, BTN)        # Debug


def run(name, build, expect_primary, expect_dialog):
    f = Frame()
    build(f)
    with tempfile.NamedTemporaryFile(suffix=".ppm", delete=False) as t:
        path = t.name
    f.write(path)
    try:
        prim = fb.find(path, dialog=False)
        dlg = fb.find(path, dialog=True)
    finally:
        os.unlink(path)

    ok = True
    for got, want, label in ((prim, expect_primary, "primary"), (dlg, expect_dialog, "dialog")):
        if want is None:
            if got is not None:
                print(f"  FAIL {name} [{label}]: expected nothing, got {got}")
                ok = False
        else:
            if got is None:
                print(f"  FAIL {name} [{label}]: expected ~{want}, got nothing")
                ok = False
            elif abs(got[0] - want[0]) > 0.04 or abs(got[1] - want[1]) > 0.04:
                print(f"  FAIL {name} [{label}]: expected ~{want}, got {got}")
                ok = False
    if ok:
        print(f"  ok   {name}")
    return ok


def page_with_next(f):
    sidebar(f)
    f.rect(1007, 624, 1067, 652, BTN)      # Back
    f.rect(1075, 624, 1133, 652, BTN)      # Next


def summary_taller(f):
    sidebar(f)
    f.rect(1001, 756, 1060, 784, BTN)      # Back, lower: taller page
    f.rect(1068, 756, 1133, 784, BTN)      # Install


def confirm_dialog(f):
    summary_taller(f)
    f.rect(647, 442, 763, 470, BTN)        # Install Now  (7px gap follows)
    f.rect(770, 442, 868, 470, BTN)        # Go Back


def install_low_fill(f):
    sidebar(f)
    f.rect(329, 730, 400, 757, BTN)        # ~10% progress: 71px of blue


def install_high_fill(f):
    sidebar(f)
    f.rect(329, 730, 680, 757, BTN)        # fill left of the % label
    f.rect(710, 730, 900, 757, BTN)        # fill right of it: 190px segment


def finished_page(f):
    sidebar(f)
    f.rect(1001, 756, 1060, 784, BTN)
    f.rect(1068, 756, 1133, 784, BTN)      # Done


def main():
    print("find_button synthetic frames")
    results = [
        run("page with Next", page_with_next, (0.8625, 0.797), None),
        run("summary (taller page)", summary_taller, (0.8598, 0.9625), None),
        run("confirmation dialog", confirm_dialog, (0.8598, 0.9625), (0.5508, 0.57)),
        run("install, low fill", install_low_fill, None, None),
        run("install, high fill", install_high_fill, None, None),
        run("finished page", finished_page, (0.8598, 0.9625), None),
        run("sidebar only (no page buttons)", sidebar, None, None),
    ]
    bad = results.count(False)
    print(f"{len(results) - bad}/{len(results)} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
