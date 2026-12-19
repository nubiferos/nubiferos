#!/bin/bash
# Automated END-TO-END install test: boots the ISO, drives Calamares through a
# real encrypted install, then verifies the disk it produced and boots it.
#
# WHY THIS EXISTS. test-iso-boot.sh proves Calamares STARTS. 0.1.7 passed that
# test, shipped, and could not be installed by anyone: grub-pc declares
# Conflicts: grub-efi-amd64, so the packages module died minutes after the
# installer appeared. Every automated check was green because none of them
# installed anything. Starting is not installing.
#
# THE THREE STAGES, and what each one actually proves:
#   1. install  — drives the installer and waits for the install-finished
#                 marker from nubifer-boot-test.sh. Hard gate. An install that
#                 fails or stalls reports install-failed/install-outcome-unknown
#                 and fails here with the installer's own log on serial.
#   2. disk     — verify-installed-disk.py on the resulting qcow2: ESP present
#                 and FAT, GRUB's EFI binary where the firmware will look,
#                 LUKS header on the root partition, crypttab/fstab agreeing.
#                 Hard gate, and the one that would have caught a missing
#                 bootloader.
#   3. boot     — boots the installed disk with no ISO attached and asserts the
#                 firmware handed off to something that renders. This stage is
#                 DELIBERATELY WEAKER than the other two: without OCR it can
#                 tell a live frame from a black one, not a passphrase prompt
#                 from a UEFI shell. The screenshot is the evidence; read it.
#                 Treat stage 3 as "did not fail", and stages 1-2 as the proof.
#
# Usage: test-iso-install.sh <path-to-iso> [artifacts-dir]
# Env:   DISK_SIZE (default 25G), QEMU_RAM (MB), LUKS_PASS, INSTALL_TIMEOUT,
#        STEPS_FILE (override the keystroke choreography)
#
# Exit: 0 all stages passed  1 a stage failed  2 setup error
#
# The keystroke choreography in install_steps() was written against Calamares
# 3.3's page order, not against a recording of a passing run. Expect the first
# run on a new branding or page set to need tuning; every step screenshots
# itself to $ART_DIR/step-NN-*.ppm so a failure says which page it was on
# rather than only that the install never finished.

set -u

ISO_PATH="${1:?usage: test-iso-install.sh <iso> [artifacts-dir]}"
ART_DIR="${2:-install-test-artifacts}"

# A 25GB target disk must not land on a tmpfs. On this project's workstation
# /tmp is a 31GB tmpfs with a user quota — it is RAM — and a series of install
# runs staged there filled it, at which point every command on the box started
# failing, including the ones that would have diagnosed it. The disk image is
# the single biggest thing this harness creates; refuse to put it somewhere
# that cannot hold it rather than discovering that 22GB in.
check_not_tmpfs() {
    local dir="$1" fstype
    fstype="$(stat -f -c %T "$dir" 2>/dev/null)" || return 0
    case "$fstype" in
        tmpfs|ramfs)
            echo "ERROR: $dir is on $fstype — that is RAM, not disk."
            echo "       This harness writes a ${DISK_SIZE:-25G} disk image plus screenshots."
            echo "       Pass an artifacts directory on real storage, e.g."
            echo "         test-iso-install.sh <iso> /var/tmp/nubiferos-vm/run1"
            return 1 ;;
    esac
    return 0
}
QEMU_RAM="${QEMU_RAM:-4096}"
DISK_SIZE="${DISK_SIZE:-25G}"
LUKS_PASS="${LUKS_PASS:-nubiferos123}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
QMP_PY="$HERE/lib/qmp.py"

[ -f "$ISO_PATH" ] || { echo "ERROR: ISO not found: $ISO_PATH"; exit 2; }
[ -f "$QMP_PY" ]   || { echo "ERROR: missing $QMP_PY"; exit 2; }
[ -f "$HERE/lib/find_button.py" ] || { echo "ERROR: missing $HERE/lib/find_button.py"; exit 2; }
for bin in qemu-system-x86_64 qemu-img python3; do
    command -v "$bin" > /dev/null || { echo "ERROR: $bin not installed"; exit 2; }
done

# This test only means something on an ISO that reports install outcome. On an
# older ISO stage 1 could never pass, and a harness that cannot observe the
# install must say so rather than fall back to a weaker check and call it green.
# BOOT-TEST.txt declares which markers the ISO emits. v1 reports only that
# Calamares started; v2 adds the install outcome. Checking merely that the file
# EXISTS is not enough — every ISO since July 2026 has one, so a v1 ISO would
# sail past the guard, get driven through a full install, and then fail stage 1
# on a marker it was never going to send. That reads as "the ISO is broken"
# when the truth is "this harness cannot see inside this ISO".
if command -v xorriso > /dev/null; then
    # xorriso -extract RESTORES to a path; it does not stream, and aiming it at
    # /dev/stdout silently yields nothing. That bug made this guard read every
    # ISO as having no capability at all — including the v2 ISOs it is supposed
    # to admit — while still exiting 2, so it looked correct on the v1 ISO it
    # was first tried against. Extract to a real file and read that.
    _cap_file="$(mktemp)"
    xorriso -osirrox on -indev "$ISO_PATH" \
        -extract /BOOT-TEST.txt "$_cap_file" > /dev/null 2>&1 || true
    MARKER_CAP="$(grep -oE 'markers=v[0-9]+' "$_cap_file" 2>/dev/null | head -1)"
    rm -f "$_cap_file"
    case "$MARKER_CAP" in
        markers=v1|"")
            echo "ERROR: this ISO reports '${MARKER_CAP:-no marker capability}'."
            echo "       test-iso-install.sh needs markers=v2, which adds the"
            echo "       install-outcome markers. Without them the install cannot"
            echo "       be observed, and a harness that cannot observe the"
            echo "       install must not report one. Build from trunk and re-run."
            echo "       (test-iso-boot.sh still works on this ISO.)"
            exit 2 ;;
        *)
            echo "marker capability: $MARKER_CAP" ;;
    esac
fi

OVMF_CODE=""; OVMF_VARS_SRC=""
for pair in \
    "/usr/share/OVMF/OVMF_CODE_4M.fd:/usr/share/OVMF/OVMF_VARS_4M.fd" \
    "/usr/share/OVMF/OVMF_CODE.fd:/usr/share/OVMF/OVMF_VARS.fd" \
    "/usr/share/edk2/x64/OVMF_CODE.4m.fd:/usr/share/edk2/x64/OVMF_VARS.4m.fd" \
    "/usr/share/edk2/x64/OVMF_CODE.fd:/usr/share/edk2/x64/OVMF_VARS.fd"; do
    c="${pair%%:*}"; v="${pair##*:}"
    if [ -f "$c" ] && [ -f "$v" ]; then OVMF_CODE="$c"; OVMF_VARS_SRC="$v"; break; fi
done
[ -n "$OVMF_CODE" ] || { echo "ERROR: OVMF not found — install the 'ovmf' package."; exit 2; }

# The host must not give up before the GUEST does. nubifer-boot-test.sh
# watches the installer for 2700s and then reports install-outcome-unknown;
# a host ceiling below that throws away the guest's own verdict and
# substitutes a less informative one. A measured KVM install of this ISO runs
# close to 30 minutes — unpackfs, then ~35 packages over the network — so
# 1800s was not far from cutting off healthy runs either.
if [ -r /dev/kvm ]; then
    ACCEL=(-enable-kvm -cpu host)
    INSTALL_TIMEOUT="${INSTALL_TIMEOUT:-2900}"
else
    ACCEL=()
    INSTALL_TIMEOUT="${INSTALL_TIMEOUT:-4200}"
    echo "WARNING: no /dev/kvm — TCG emulation, timeout ${INSTALL_TIMEOUT}s"
fi

mkdir -p "$ART_DIR"
check_not_tmpfs "$ART_DIR" || exit 2
SERIAL_LOG="$ART_DIR/serial.log"
BOOT2_SERIAL="$ART_DIR/serial-installed.log"
# The QMP socket does NOT live in the artifacts dir. A UNIX socket path is
# capped at ~108 bytes, and an artifacts dir nested a few levels deep blows
# past it — QEMU then refuses to start at all. Seen for real: a run under a
# session scratchpad died with "UNIX socket path is too long" before the VM
# existed. Keep the socket short and the artifacts wherever the caller wants.
SOCK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/nbqmp-XXXXXX")"
QMP_SOCK="$SOCK_DIR/q.sock"
TARGET_DISK="$ART_DIR/installed.qcow2"
OVMF_VARS="$ART_DIR/OVMF_VARS.fd"
: > "$SERIAL_LOG"
rm -f "$QMP_SOCK" "$TARGET_DISK"
cp "$OVMF_VARS_SRC" "$OVMF_VARS"
qemu-img create -f qcow2 "$TARGET_DISK" "$DISK_SIZE" > /dev/null
echo "UEFI firmware: $OVMF_CODE"
echo "target disk:   $TARGET_DISK ($DISK_SIZE)"

QEMU_PID=""
cleanup() {
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    wait 2>/dev/null
    [ -n "${SOCK_DIR:-}" ] && rm -rf "$SOCK_DIR"
}
trap cleanup EXIT

qmp() { python3 "$QMP_PY" "$QMP_SOCK" "$@"; }
shot() { qmp shot "$ART_DIR/$1.ppm" > /dev/null 2>&1 || true; }

# A real installer frame has many distinct colors; a dead display has one or
# two. Shared with test-iso-boot.sh's notion of "alive".
ppm_alive() {
    python3 - "$1" << 'PYEOF'
import sys
try:
    data = open(sys.argv[1], 'rb').read()
    if len(data) < 1000:
        sys.exit(1)
    body = data[data.find(b'255\n') + 4:]
    colors = set()
    for i in range(0, len(body) - 3, 3):
        colors.add(body[i:i + 3])
        if len(colors) > 16:
            sys.exit(0)
    sys.exit(1)
except Exception:
    sys.exit(1)
PYEOF
}

wait_for_marker() {
    # wait_for_marker <timeout> <pattern...> — returns 0 on the first pattern
    # seen, 1 on timeout. Prints which one matched.
    local deadline=$(( SECONDS + $1 )); shift
    while [ "$SECONDS" -lt "$deadline" ]; do
        for pat in "$@"; do
            if grep -q "NUBIFER-BOOT-TEST: $pat" "$SERIAL_LOG" 2>/dev/null; then
                echo "$pat"
                return 0
            fi
        done
        if [ -n "$QEMU_PID" ] && ! kill -0 "$QEMU_PID" 2>/dev/null; then
            echo "qemu-exited"
            return 1
        fi
        sleep 5
    done
    echo "timeout"
    return 1
}

# ---- the choreography ------------------------------------------------------
# Click Next until the page stops changing. Counting clicks does not work:
# the first click is consumed ACTIVATING the window, so a fixed count lands a
# page short — measured, by a run that typed a passphrase into the keyboard
# page and never noticed. Advancing until the frame is stable is
# self-correcting and survives a page being added or removed.
# The primary button is LOCATED, never assumed. The Calamares window resizes
# per page: Next sits at y=637 on Partitions and Install at y=769 on Summary,
# because Summary is taller. A fixed coordinate clicks Next correctly for four
# pages and then misses Install, landing in the body text — the install never
# starts and the harness waits out its timeout on nothing. That is exactly
# what happened on the first full run.
FIND_BTN="$HERE/lib/find_button.py"
click_primary_button() {
    local shot="$ART_DIR/btn-$$.ppm" coords
    qmp shot "$shot" > /dev/null 2>&1 || true
    coords="$(python3 "$FIND_BTN" "$shot" 2>/dev/null)"
    if [ -z "$coords" ]; then
        echo "    note: no primary button found in this frame — not clicking blind"
        return 1
    fi
    # shellcheck disable=SC2086
    qmp click $coords > /dev/null 2>&1
}

# Park the pointer out of the way before any frame we intend to COMPARE.
# The mouse cursor is drawn into the screendump, so a frame taken with the
# pointer resting on a button differs from one taken a few pixels higher even
# though the page is identical. That is not hypothetical: the locator aims at
# the hover-highlighted button (y~627) or the plain one (y~637) depending on
# where the pointer already was, and the resulting hashes ALTERNATED between
# two values forever — a static page reported as "still changing".
CORNER_X=0.02
CORNER_Y=0.02
# Calamares puts a modal in front of erasing a disk: "You will not be able to
# undo these changes", Install Now on the LEFT, Go Back on the right. Until it
# is answered the install does not start, and the page's own button row is
# disabled behind it — so a harness that keeps clicking Next sits there until
# its timeout and reports an install that never began. Measured: that is
# exactly what the first two full runs did.
#
# find_button.py --dialog takes the LEFTMOST button of the non-bottom row,
# because the rightmost one is Go Back and clicking that cancels the install.
# Is the installer's GUI actually on screen? The locator finding a primary
# button is a good proxy: Calamares always has one, and nothing else in this
# session draws that button blue.
#
# This gates TYPING. When Calamares segfaulted mid-run, X died and the bare
# login shell took its place — and the choreography carried on typing into it,
# leaving `installer@nubiferos:~$ nubifernubiferos123nubiferos123` on the
# console. Nothing executed, because nothing sends Return, but a harness that
# types a passphrase at whatever happens to have focus should not be one
# keystroke away from running it.
gui_present() {
    local shot="$ART_DIR/gui-$$.ppm"
    qmp shot "$shot" > /dev/null 2>&1 || return 1
    python3 "$FIND_BTN" "$shot" > /dev/null 2>&1
}

click_dialog_button() {
    local shot="$ART_DIR/dlg-$$.ppm" coords
    qmp shot "$shot" > /dev/null 2>&1 || true
    coords="$(python3 "$FIND_BTN" "$shot" --dialog 2>/dev/null)"
    [ -n "$coords" ] || return 1
    # shellcheck disable=SC2086
    qmp click $coords > /dev/null 2>&1
    echo "    answered a confirmation dialog at $coords"
}

advance_until_stuck() {
    local max="${1:-8}" prev="" h i
    for i in $(seq 1 "$max"); do
        click_primary_button || return 1
        sleep 7
        qmp move "$CORNER_X" "$CORNER_Y" > /dev/null 2>&1 || true
        sleep 1
        qmp shot "$ART_DIR/adv-$$-$i.ppm" > /dev/null 2>&1 || true
        h="$(md5sum "$ART_DIR/adv-$$-$i.ppm" 2>/dev/null | cut -c1-8)"
        if [ -n "$h" ] && [ "$h" = "$prev" ]; then
            echo "    page stable after $i clicks"
            return 0
        fi
        prev="$h"
    done
    # Not an error here: the caller decides. Say it plainly rather than
    # letting "still moving" pass as "arrived".
    echo "    note: page was STILL changing after $max clicks"
    return 0
}

# One step per line: `wait N`, `click FX FY`, `move FX FY`,
# `key <combo>[,<combo>...]`, `type <text>`. Coordinates are FRACTIONS of the
# display, so they survive a resolution change.
#
# THE FIRST STEP MUST BE A CLICK. The first version of this drove the installer
# with alt-n, on the strength of the &Next accelerator that the button visibly
# advertises with an underlined N. It does nothing: six alt-n presses and four
# tabs produced byte-identical frames on a real 0.1.7 ISO. Moving the pointer
# over the window did not help either. One click advanced the page — and alt-n
# worked on the page after that. The live session has no window manager, so
# nothing activates the installer window until something clicks it; a pointer
# move is not enough.
#
# So: click first, and click a text field before typing into it. Keys are
# usable after that, but this choreography sticks to clicks for navigation
# because a click is what it had to do anyway.
#
# Coordinates measured from a real 0.1.7 installer at 1280x800:
#   Next button          1104,637  -> 0.8625 0.7963
#   Partitions: passphrase      553,447  -> 0.4320 0.5588
#   Partitions: confirm         778,447  -> 0.6078 0.5588
#   Users: full name            427,190  -> 0.3336 0.2375
#   Users: password             427,370  -> 0.3336 0.4625
#   Users: repeat password      633,370  -> 0.4945 0.4625
#
# The Users page also defaults helpfully: "Use the same password for the
# administrator account" is pre-checked and auto-login is not, so only the
# name and the two password fields need filling. The login name and computer
# name derive from the full name.
#
# The Partitions page needs less driving than expected: "Erase disk" and
# "Encrypt system" are BOTH selected by default, so the only thing blocking
# Next is the two empty passphrase fields. Verified by clicking Next four
# times — the first three advanced Welcome -> Location -> Keyboard ->
# Partitions, and the fourth did nothing because the passphrase was empty.
install_steps() {
    if [ -n "${STEPS_FILE:-}" ]; then cat "$STEPS_FILE"; return; fi
    cat <<'STEPS'
wait 20
activate
advance 6
click 0.4320 0.5588
type LUKS_PASS
wait 2
click 0.6078 0.5588
type LUKS_PASS
wait 3
advance 3
click 0.3336 0.2375
type nubifer
wait 2
click 0.3336 0.4625
type LUKS_PASS
wait 1
click 0.4945 0.4625
type LUKS_PASS
wait 3
advance 3
wait 4
confirm
wait 6
confirm
STEPS
}

echo ""
echo "=== stage 1: install ==="
qemu-system-x86_64 \
    "${ACCEL[@]}" \
    -m "$QEMU_RAM" -smp 2 -machine q35 \
    -drive if=pflash,format=raw,unit=0,readonly=on,file="$OVMF_CODE" \
    -drive if=pflash,format=raw,unit=1,file="$OVMF_VARS" \
    -cdrom "$ISO_PATH" -boot d \
    -drive file="$TARGET_DISK",format=qcow2,if=virtio \
    -usb -device usb-tablet \
    -display none -vga std \
    -serial "file:$SERIAL_LOG" \
    -qmp "unix:$QMP_SOCK,server,nowait" \
    -no-reboot &
QEMU_PID=$!

echo "waiting for the installer to appear..."
if ! got=$(wait_for_marker 900 calamares-running); then
    echo "FAIL[stage 1]: installer never came up ($got)"
    shot "fail-no-installer"
    echo "--- serial ---"; tail -40 "$SERIAL_LOG"
    exit 1
fi
echo "✓ installer is up"
shot "step-00-installer-up"

echo "driving the installer..."
n=0
while read -r verb arg; do
    [ -n "$verb" ] || continue
    n=$((n + 1))
    # $arg is intentionally unquoted below: `click 0.86 0.80` and
    # `key a b` pass several words as separate arguments.
    # shellcheck disable=SC2086
    case "$verb" in
        wait)  sleep "$arg" ;;
        click) qmp click $arg || echo "  note: step $n (click $arg) did not send" ;;
        # One click purely to activate the window — on the BRANDING SIDEBAR,
        # which is inert. It used to click the middle of the page at
        # 0.352 0.375, which on the Welcome page is close enough to the
        # language combo to open its dropdown. The consequences were not
        # subtle: the popup covered the page buttons (two frames with no
        # primary button), then the locator found the popup's blue-HIGHLIGHTED
        # list item, clicked it, and the installer switched to Norwegian —
        # "Plassering", "Tilbake", "Neste" — for the rest of the run.
        #
        # The sidebar is solid branding colour on every page, so a click there
        # activates the window and does nothing else.
        activate) qmp click 0.1734 0.5625 || echo "  note: step $n could not activate" ;;
        advance)  advance_until_stuck "${arg:-8}" ;;
        button)   click_primary_button || echo "  note: step $n found no button" ;;
        # No dialog is a normal outcome, not a failure: it only means the
        # advance did not open one. Say so, do not fail, do not click blind.
        confirm)  click_dialog_button || echo "    no confirmation dialog on screen" ;;
        move)  qmp move $arg || echo "  note: step $n (move $arg) did not send" ;;
        key)   qmp key ${arg//,/ } || echo "  note: step $n ($verb $arg) did not send" ;;
        type)  if ! gui_present; then
                   echo "  REFUSING to type at step $n: the installer GUI is not"
                   echo "    on screen. Something else has the keyboard — typing"
                   echo "    a passphrase into it is not safe. (Calamares may have"
                   echo "    died; check the serial log.)"
               else
                   [ "$arg" = "LUKS_PASS" ] && arg="$LUKS_PASS"
                   qmp type "$arg" || echo "  note: step $n could not type"
               fi ;;
        *)     echo "  note: step $n has unknown verb '$verb' — skipped" ;;
    esac
    shot "$(printf 'step-%02d-%s' "$n" "$verb")"
done < <(install_steps)
echo "choreography done ($n steps); waiting on the install itself"

# "calamares-exited-early" belongs in this list. The ISO emits it the moment
# Calamares dies before any job ran, and without it the harness waits out the
# full timeout and then reports "no outcome" — when the guest had said exactly
# what happened, 22 minutes earlier. Measured: a run where Calamares
# segfaulted on the Partitions page at minute 8.
got=$(wait_for_marker "$INSTALL_TIMEOUT" install-finished install-failed \
                      install-outcome-unknown "WARN calamares-exited-early") || true
shot "final-installer"
case "$got" in
    install-finished)
        echo "✓ stage 1: the installer reported a completed install" ;;
    "WARN calamares-exited-early")
        echo "FAIL[stage 1]: Calamares EXITED before the install started."
        echo "       Not a choreography problem — the installer died. The guest"
        echo "       dumps its own diagnostics to serial; the exit reason is in"
        echo "       the tail below (look for 'Segmentation fault' or an Xorg EE)."
        echo "--- serial (tail) ---"; tail -60 "$SERIAL_LOG"
        exit 1 ;;
    install-failed)
        echo "FAIL[stage 1]: the installer reported a FAILED install"
        echo "--- serial (tail) ---"; tail -60 "$SERIAL_LOG"
        exit 1 ;;
    *)
        echo "FAIL[stage 1]: no install outcome after ${INSTALL_TIMEOUT}s ($got)."
        echo "       The installer was driven but never reported finishing. Most"
        echo "       likely the keystroke choreography did not reach the install"
        echo "       page — compare $ART_DIR/step-*.ppm against the page order."
        echo "--- serial (tail) ---"; tail -60 "$SERIAL_LOG"
        exit 1 ;;
esac

qmp powerdown > /dev/null 2>&1 || true
for _ in $(seq 1 30); do kill -0 "$QEMU_PID" 2>/dev/null || break; sleep 2; done
kill "$QEMU_PID" 2>/dev/null; wait "$QEMU_PID" 2>/dev/null
QEMU_PID=""

echo ""
echo "=== stage 2: the disk it produced ==="
if python3 "$HERE/verify-installed-disk.py" "$TARGET_DISK"; then
    echo "✓ stage 2: the installed disk is structurally bootable"
else
    echo "FAIL[stage 2]: the install reported success but produced a disk that"
    echo "       cannot boot. This is the shape of the bug that shipped twice."
    exit 1
fi

echo ""
echo "=== stage 3: boot what was installed ==="
rm -f "$QMP_SOCK"; : > "$BOOT2_SERIAL"
qemu-system-x86_64 \
    "${ACCEL[@]}" \
    -m "$QEMU_RAM" -smp 2 -machine q35 \
    -drive if=pflash,format=raw,unit=0,readonly=on,file="$OVMF_CODE" \
    -drive if=pflash,format=raw,unit=1,file="$OVMF_VARS" \
    -drive file="$TARGET_DISK",format=qcow2,if=virtio \
    -usb -device usb-tablet \
    -display none -vga std \
    -serial "file:$BOOT2_SERIAL" \
    -qmp "unix:$QMP_SOCK,server,nowait" \
    -no-reboot &
QEMU_PID=$!

# This used to assert only that SOME frame rendered, which a UEFI shell or a
# firmware error screen satisfies just as well as a working boot. GRUB and the
# initramfs both write their passphrase prompts to the SERIAL console, so the
# prompts themselves are the evidence: a prompt means the firmware handed off,
# GRUB ran, and GRUB could read the LUKS header.
#
# What this can and cannot see: GRUB writes to the serial console, the KERNEL
# does not. Once GRUB hands off, the initramfs prompts appear on the VGA
# console only. So this counts GRUB'"'"'s prompt and no others — it is a floor,
# not a census, and must not be read as "how many times a user must type the
# passphrase". Measured: a disk that prompts three times reports 1 here.
#
# Counting unlocks properly needs the screen, and reading text off a screen
# needs OCR this harness does not have. The passphrase is typed blind at every
# phase so the boot proceeds regardless.
PROMPTS=0
for phase in 1 2 3 4 5 6; do
    sleep 30
    shot "boot-phase$phase"
    NEW="$(tr -d '\000' < "$BOOT2_SERIAL" 2>/dev/null \
           | grep -ciE 'enter passphrase|please unlock disk' || true)"
    NEW="${NEW:-0}"
    if [ "$NEW" -gt "$PROMPTS" ]; then
        echo "    passphrase prompt #${NEW} — answering"
        PROMPTS="$NEW"
        qmp type "$LUKS_PASS" > /dev/null 2>&1 || true
        qmp key ret > /dev/null 2>&1 || true
    fi
    [ -n "$QEMU_PID" ] && ! kill -0 "$QEMU_PID" 2>/dev/null && break
done
shot "boot-final"

if [ "$PROMPTS" -ge 1 ]; then
    echo "✓ stage 3: firmware handed off, GRUB read the LUKS header and asked"
    echo "    to unlock ($PROMPTS prompt(s))"
    echo "    (serial sees GRUB only; initramfs prompts go to the VGA"
    echo "     console, so this is not a count of user keystrokes)"
else
    echo "FAIL[stage 3]: the installed disk never asked for a passphrase."
    echo "       No prompt on the serial console means the firmware did not"
    echo "       reach GRUB, or GRUB could not read the LUKS header. This is"
    echo "       the shape of the July 2026 defect: the install completes and"
    echo "       the disk will not boot."
    echo "--- serial (tail) ---"
    tr -d '\000' < "$BOOT2_SERIAL" | sed -E 's/\x1b\[[0-9;]*[a-zA-Z]//g' \
        | grep -vE '^[[:space:]]*$' | tail -20
    exit 1
fi

echo ""
echo "PASS: installed and booted."
echo "  stage 1 install  — installer reported install-finished"
echo "  stage 2 disk     — verify-installed-disk.py passed"
echo "  stage 3 boot     — firmware reached GRUB and it read the LUKS header"
exit 0
