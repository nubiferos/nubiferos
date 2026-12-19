#!/usr/bin/env python3
"""Minimal QMP client: screenshots, pointer, keystrokes, typing, shutdown.

Exists so testing/test-iso-install.sh can DRIVE the installer rather than only
watch it boot. test-iso-boot.sh inlines its own screendump helper; this is the
same idea with a keyboard attached, kept in one place because the install
harness needs several operations and three copies of the socket handshake was
never going to stay in step.

Every subcommand exits non-zero on failure and prints why. Nothing here
returns success for "the socket did not answer" — a harness that cannot reach
the VM must not report a passing install.

THE FIRST INPUT MUST BE A CLICK. The live session runs `exec sudo calamares -d`
from .xinitrc with NO window manager, so nothing ever activates the installer
window. Until it is clicked, keyboard events go nowhere: measured on the 0.1.7
ISO, six alt-n presses and four tabs produced byte-identical frames, and moving
the pointer over the window did NOT change that. One click on Next advanced the
page — and after that click, alt-n advanced the next page too. So a pointer
MOVE does not grant focus; a CLICK does, and from then on both clicks and keys
work.

This needs `-usb -device usb-tablet` on the VM, for an absolute pointer. QEMU's
default mouse is relative, so a harness can neither know nor set where the
guest pointer is.

Coordinates are FRACTIONS of the display (0.0-1.0), not pixels. QEMU's absolute
axis spans the whole display whatever its resolution, so fractions need no
knowledge of the guest's mode and do not silently mis-aim if it changes.

Usage:
  qmp.py SOCK shot OUT.ppm
  qmp.py SOCK move 0.86 0.80
  qmp.py SOCK click 0.86 0.80
  qmp.py SOCK key alt-n [ctrl-alt-f2 ...]
  qmp.py SOCK type 'text to type'
  qmp.py SOCK powerdown
"""
import json
import socket
import sys
import time

# Characters we can type without a US-layout lookup table being wrong about
# them. The installer only ever receives passphrases and usernames we choose,
# so an unmappable character is a bug in the caller's test data, not input we
# have to handle.
_PUNCT = {
    '-': 'minus', '=': 'equal', '[': 'bracket_left', ']': 'bracket_right',
    ';': 'semicolon', "'": 'apostrophe', '`': 'grave_accent', '\\': 'backslash',
    ',': 'comma', '.': 'dot', '/': 'slash', ' ': 'spc', '\n': 'ret', '\t': 'tab',
}
_SHIFTED = {
    '!': '1', '@': '2', '#': '3', '$': '4', '%': '5', '^': '6', '&': '7',
    '*': '8', '(': '9', ')': '0', '_': 'minus', '+': 'equal', '{': 'bracket_left',
    '}': 'bracket_right', ':': 'semicolon', '"': 'apostrophe', '~': 'grave_accent',
    '|': 'backslash', '<': 'comma', '>': 'dot', '?': 'slash',
}


def qcodes_for_char(ch):
    """Return the qcode list for one character, or None if unmappable."""
    if ch.isdigit():
        return [ch]
    if 'a' <= ch <= 'z':
        return [ch]
    if 'A' <= ch <= 'Z':
        return ['shift', ch.lower()]
    if ch in _PUNCT:
        return [_PUNCT[ch]]
    if ch in _SHIFTED:
        return ['shift', _SHIFTED[ch]]
    return None


class Qmp:
    def __init__(self, path, timeout=15):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(timeout)
        self.sock.connect(path)
        self.f = self.sock.makefile('rw')
        self.f.readline()                                   # greeting
        self.command('qmp_capabilities')

    def command(self, name, **args):
        self.f.write(json.dumps({"execute": name, "arguments": args} if args
                                else {"execute": name}) + "\n")
        self.f.flush()
        # Skip async events; the reply is the first object carrying return/error.
        while True:
            line = self.f.readline()
            if not line:
                raise RuntimeError(f"QMP closed while waiting for {name}")
            msg = json.loads(line)
            if 'error' in msg:
                raise RuntimeError(f"{name}: {msg['error'].get('desc', msg['error'])}")
            if 'return' in msg:
                return msg['return']

    def send_combo(self, combo):
        keys = [{"type": "qcode", "data": k} for k in combo.split('-')]
        self.command('send-key', keys=keys)

    def move_to(self, fx, fy):
        """Move the absolute pointer to a fraction of the display."""
        if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
            raise RuntimeError(f"coordinates must be fractions 0.0-1.0, got {fx},{fy}")
        self.command('input-send-event', events=[
            {"type": "abs", "data": {"axis": "x", "value": round(fx * 32767)}},
            {"type": "abs", "data": {"axis": "y", "value": round(fy * 32767)}}])

    def click_at(self, fx, fy):
        self.move_to(fx, fy)
        time.sleep(0.3)         # let the guest process the motion first
        self.command('input-send-event',
                     events=[{"type": "btn", "data": {"down": True, "button": "left"}}])
        time.sleep(0.1)
        self.command('input-send-event',
                     events=[{"type": "btn", "data": {"down": False, "button": "left"}}])

    def type_text(self, text):
        for ch in text:
            codes = qcodes_for_char(ch)
            if codes is None:
                raise RuntimeError(f"cannot type character {ch!r} — "
                                   "choose test data this harness can enter")
            self.command('send-key',
                         keys=[{"type": "qcode", "data": k} for k in codes])
            time.sleep(0.03)        # the guest's X server needs to keep up


def main():
    if len(sys.argv) < 3:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    sock_path, cmd, rest = sys.argv[1], sys.argv[2], sys.argv[3:]
    try:
        q = Qmp(sock_path)
    except OSError as e:
        print(f"ERROR: cannot reach QEMU at {sock_path}: {e}", file=sys.stderr)
        return 1
    try:
        if cmd == 'shot':
            q.command('screendump', filename=rest[0])
            time.sleep(1)           # screendump returns before the file lands
        elif cmd == 'move':
            q.move_to(float(rest[0]), float(rest[1]))
        elif cmd == 'click':
            q.click_at(float(rest[0]), float(rest[1]))
        elif cmd == 'key':
            for combo in rest:
                q.send_combo(combo)
                time.sleep(0.25)
        elif cmd == 'type':
            q.type_text(rest[0])
        elif cmd == 'powerdown':
            q.command('system_powerdown')
        else:
            print(f"ERROR: unknown subcommand {cmd!r}", file=sys.stderr)
            return 2
    except (RuntimeError, IndexError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
