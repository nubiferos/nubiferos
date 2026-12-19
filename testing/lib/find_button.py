#!/usr/bin/env python3
"""Locate Calamares' primary button (Next / Install) in a screendump.

WHY. The Calamares window RESIZES per page: the button row sits at y=637 on
Partitions and y=769 on Summary, because the Summary page is taller. A step
list with a fixed Next coordinate therefore clicks Next correctly for four
pages and then misses Install — landing in the body text, starting nothing,
and leaving a harness to wait out its timeout on an install that never began.
Measured on a real 0.1.7 installer.

The primary button is the RIGHTMOST filled blue button on the bottom-most
button row. Find it by colour rather than position.

--dialog finds the CONFIRMATION dialog's accept button instead. Calamares puts
a modal in front of erasing a disk ("You will not be able to undo these
changes") with Install Now on the LEFT and Go Back on the right. Two things
make that dangerous for the default rule: the dialog's buttons sit ABOVE the
page's own button row, so the bottom-most-row rule finds the page buttons that
the modal has disabled; and the rightmost-button rule would pick Go Back, which
cancels the install. In dialog mode we take the LEFTMOST button of the
non-bottom row.

Prints "<fx> <fy>" as display fractions, for qmp.py click. Exits 1 and prints
nothing usable if no button is found: a harness must not click a guess.

Usage: find_button.py SHOT.ppm [--dialog] [--debug]
"""
import sys


def read_ppm(path):
    with open(path, 'rb') as fh:
        data = fh.read()
    if not data.startswith(b'P6'):
        raise ValueError("not a binary PPM")
    # header: P6 <w> <h> <maxval>, whitespace separated, # comments allowed
    fields, i = [], 2
    while len(fields) < 3:
        while i < len(data) and data[i:i + 1].isspace():
            i += 1
        if data[i:i + 1] == b'#':
            while i < len(data) and data[i] != 0x0A:
                i += 1
            continue
        j = i
        while j < len(data) and not data[j:j + 1].isspace():
            j += 1
        fields.append(int(data[i:j]))
        i = j
    w, h, _maxval = fields
    return w, h, data[i + 1:]


# A button is blue AND button-shaped. Width matters because the install
# progress bar is a 731px-wide blue rectangle that passes any colour test —
# and did: a dialog probe during the install "found" it at 0.5426 0.9000 and
# clicked it. Inert there, but a locator that reports a progress bar as a
# button will eventually click something that is not inert.
# Measured button widths on a real installer: Next 58, Go Back 98,
# Install Now 116, "Change..." 83.
MIN_BTN_W = 40
MAX_BTN_W = 300

# The branding sidebar carries its own permanently-visible blue buttons —
# "About" and "Debug" — in exactly the button colour, at the very bottom of
# the screen, on every page including the install progress page. Until now the
# right answer came out only because "rightmost wins" happened to beat them;
# on a page with no Next button at all they are what gets found. Anything
# living entirely inside the sidebar is not a page button. Sidebar occupies
# x < 318 of 1280 on the observed layout; 0.26 leaves a little margin.
SIDEBAR_FRAC = 0.26

# Primary buttons sit in the bottom-right. Measured centres: Next 0.8625,
# Install 0.8598, Done 0.8707. 0.5 leaves wide margin while excluding the
# progress bar's fill, which starts at x=0.26 and grows rightward.
PRIMARY_MIN_X = 0.5


def is_button_blue(r, g, b):
    """Calamares' primary button fill: a saturated mid blue (~#2a7fd4).

    Deliberately narrow. A loose test matches the desktop background, the
    sidebar, and the partition bar's blue segments, and a locator that
    matches the wrong blue is worse than one that finds nothing.
    """
    return b > 140 and b - r > 55 and b - g > 30 and g > 60


def find(path, debug=False, dialog=False):
    w, h, px = read_ppm(path)
    runs = []                       # (y, xstart, xend)
    bar_rows = set()                # rows holding an over-wide blue run
    for y in range(h - 1, int(h * 0.3), -1):
        row = y * w * 3
        x, start = 0, None
        for x in range(w):
            o = row + x * 3
            if is_button_blue(px[o], px[o + 1], px[o + 2]):
                if start is None:
                    start = x
            else:
                if start is not None:
                    width = x - start
                    if width > MAX_BTN_W:
                        # A blue run too wide to be a button means this row is
                        # a BAR. The install progress bar's own fill is split
                        # into segments by the "78%" label drawn over it, and
                        # a segment can land inside button width — so judging
                        # runs one at a time is not enough. Condemn the row.
                        bar_rows.add(y)
                    elif width >= MIN_BTN_W and x > w * SIDEBAR_FRAC:
                        runs.append((y, start, x))
                start = None
        if start is not None and MIN_BTN_W <= w - start <= MAX_BTN_W:
            runs.append((y, start, w))
        # Stop once clearly past the page's button row — but NOT in dialog
        # mode, where the button we want sits several hundred pixels higher.
        # This break is why --dialog first found nothing at all.
        if not dialog and runs and y < min(r[0] for r in runs) - 60:
            break
    runs = [r for r in runs if r[0] not in bar_rows]
    if not runs:
        return None
    bottom = max(r[0] for r in runs)
    if dialog:
        # A row clearly above the page's own button row, containing EXACTLY
        # TWO button-sized runs. Colour alone is not enough to recognise a
        # dialog: the Welcome page's three support buttons match it, and so
        # does the blue ocean on the Location page's world map. Calamares'
        # confirmation has precisely two buttons — Install Now and Go Back —
        # so requiring two discriminates cheaply and without OCR.
        above = [r for r in runs if bottom - r[0] >= 60]
        if not above:
            return None
        band, rowy = None, None
        for cand in sorted({r[0] for r in above}, reverse=True):
            row = [r for r in above if abs(r[0] - cand) < 45]
            # collapse scanlines of the same button into distinct x-spans
            spans = []
            for r in sorted(row, key=lambda r: r[1]):
                # Merge only genuinely OVERLAPPING spans. A 10px tolerance
                # here fused Install Now (647-763) with Go Back (770-868),
                # because the gap between them is 7px — and the dialog then
                # looked like a single wide button and was never found.
                if spans and r[1] <= spans[-1][1]:
                    spans[-1] = (min(spans[-1][0], r[1]), max(spans[-1][1], r[2]))
                else:
                    spans.append((r[1], r[2]))
            if len(spans) == 2:
                band, rowy = row, cand
                break
        if band is None:
            return None
        pick = min(band, key=lambda r: r[1])            # LEFTMOST = accept
    else:
        # Calamares' primary button (Next / Install / Done) is always in the
        # bottom-RIGHT. Requiring that is not cosmetic: the install progress
        # bar at low fill is a narrow blue run that passes the width test and
        # does not trigger the over-wide bar rule, so it was reported as a
        # button at x=0.29 one minute into an install — and a harness using
        # "a button reappeared" as its completion signal powered the VM off at
        # 1.3GB.
        band = [r for r in runs
                if bottom - r[0] < 45 and (r[1] + r[2]) / 2 > w * PRIMARY_MIN_X]
        if not band:
            return None
        pick = max(band, key=lambda r: r[2])            # rightmost = primary
        rowy = bottom
    if debug:
        print(f"# {w}x{h}, {len(runs)} runs, row y={rowy}, dialog={dialog}",
              file=sys.stderr)
    ys = [r[0] for r in band if r[2] == pick[2] or r[1] == pick[1]]
    cx = (pick[1] + pick[2]) / 2
    cy = (min(ys) + max(ys)) / 2 if len(ys) > 1 else rowy - 10
    return cx / w, cy / h


def main():
    if len(sys.argv) < 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        found = find(sys.argv[1], '--debug' in sys.argv,
                     dialog='--dialog' in sys.argv)
    except (OSError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    if not found:
        print("ERROR: no primary button found in this frame", file=sys.stderr)
        return 1
    print(f"{found[0]:.4f} {found[1]:.4f}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
