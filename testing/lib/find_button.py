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

Prints "<fx> <fy>" as display fractions, for qmp.py click. Exits 1 and prints
nothing usable if no button is found: a harness must not click a guess.

Usage: find_button.py SHOT.ppm [--debug]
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


def is_button_blue(r, g, b):
    """Calamares' primary button fill: a saturated mid blue (~#2a7fd4).

    Deliberately narrow. A loose test matches the desktop background, the
    sidebar, and the partition bar's blue segments, and a locator that
    matches the wrong blue is worse than one that finds nothing.
    """
    return b > 140 and b - r > 55 and b - g > 30 and g > 60


def find(path, debug=False):
    w, h, px = read_ppm(path)
    runs = []                       # (y, xstart, xend)
    for y in range(h - 1, int(h * 0.3), -1):
        row = y * w * 3
        x, start = 0, None
        for x in range(w):
            o = row + x * 3
            if is_button_blue(px[o], px[o + 1], px[o + 2]):
                if start is None:
                    start = x
            else:
                if start is not None and x - start >= 40:
                    runs.append((y, start, x))
                start = None
        if start is not None and w - start >= 40:
            runs.append((y, start, w))
        if runs and y < min(r[0] for r in runs) - 60:
            break               # past the button row; stop scanning upward
    if not runs:
        return None
    bottom = max(r[0] for r in runs)
    band = [r for r in runs if bottom - r[0] < 45]      # one button row
    if debug:
        print(f"# {w}x{h}, {len(runs)} runs, row y={bottom}", file=sys.stderr)
    rightmost = max(band, key=lambda r: r[2])
    ys = [r[0] for r in band if r[2] == rightmost[2] or r[1] == rightmost[1]]
    cx = (rightmost[1] + rightmost[2]) / 2
    cy = (min(ys) + max(ys)) / 2 if len(ys) > 1 else bottom - 10
    return cx / w, cy / h


def main():
    if len(sys.argv) < 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        found = find(sys.argv[1], '--debug' in sys.argv)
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
