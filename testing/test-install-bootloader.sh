#!/bin/bash
# Prove that NubiferOS's declared partition layout and bootloader options can
# actually produce a bootable disk — and that the unsupported firmware path
# genuinely cannot.
#
# Why this exists: test-iso-boot.sh proves the ISO boots and Calamares STARTS.
# Nothing proved an install FINISHES with a working bootloader, and that gap
# hid a real defect for months. Installs ran to completion and left disks with
# a zeroed MBR and no GRUB, while every nightly boot test stayed green.
#
# The mechanism: bootloader.conf is EFI-first, and partition.conf lays out GPT
# with an ESP but no BIOS boot partition (type ef02). Booted under legacy BIOS,
# Calamares falls back to grubPCInstallOptions (i386-pc), where grub-install
# cannot embed core.img on GPT without an ef02 partition. The hybrid ISO boots
# under either firmware, so nothing upstream of the bootloader step noticed.
#
# This builds the real layout (GPT + FAT32 ESP + LUKS1 root) on a scratch loop
# device, runs the project's OWN grub-install option sets against it, and
# asserts:
#
#   1. the layout is creatable, and the root container is LUKS1 (GRUB can only
#      read LUKS1 — partition.conf pins luksGeneration: luks1)
#   2. the EFI option set SUCCEEDS and lands a bootloader on the ESP
#   3. the BIOS option set FAILS on this layout
#
# Assertion 3 is the regression guard. It encodes the UEFI-only policy as
# something executable rather than a comment: if anyone later adds an ef02
# partition, this flips and forces a deliberate decision about firmware
# support instead of a silent return to broken installs.
#
# grub-install REFUSES to touch an encrypted disk unless GRUB_ENABLE_CRYPTODISK=y
# is set in /etc/default/grub, and it reads that from its own compiled-in
# sysconfdir, not from the target. In a real install the sequence handles this:
# scripts/calamares-prepare-bootloader.sh runs in the chroot (step 8) and sets
# the flag in the TARGET's /etc/default/grub before the bootloader module runs.
#
# To reproduce that faithfully without a full chroot, this re-executes itself in
# a private mount namespace and bind-mounts a scratch /etc/default/grub over the
# host's, then runs the project's OWN prepare-bootloader script against it. The
# host's file is never modified — the bind is visible only inside the namespace.
# That also means this test covers the real interaction between the two project
# scripts, not just grub-install in isolation.
#
# Scope, stated honestly: this does NOT run Calamares, so it cannot catch bugs
# in Calamares' own module sequencing. It tests the configs, the layout, the
# prepare-bootloader script and GRUB — which is where the defect was. A
# genuinely end-to-end check needs an unattended Calamares configuration
# (issue #12).
#
# Usage: test-install-bootloader.sh [repo-root]
# Needs: root (loop devices, cryptsetup, mounts), unshare, sgdisk, cryptsetup,
#        mkfs.vfat, grub-install with the x86_64-efi and i386-pc platforms.
#
# Exit codes: 0 all assertions held, 1 an assertion failed, 2 setup error

set -u

# Re-exec in a private mount namespace so the /etc/default/grub bind mount
# below cannot leak to the host. Everything after this point is namespaced.
if [ -z "${NUBIFER_BOOTLOADER_TEST_NS:-}" ]; then
    command -v unshare > /dev/null || { echo "ERROR: unshare not installed (util-linux)"; exit 2; }
    export NUBIFER_BOOTLOADER_TEST_NS=1
    exec unshare --mount --propagation private -- bash "${BASH_SOURCE[0]}" "$@"
fi

REPO="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
BOOTLOADER_CONF="$REPO/installer/calamares/modules/bootloader.conf"
PARTITION_CONF="$REPO/installer/calamares/modules/partition.conf"
PREPARE_BOOTLOADER="$REPO/scripts/calamares-prepare-bootloader.sh"

# A scratch passphrase for a throwaway container. Not a credential.
LUKS_PASS="nubiferos-install-test-passphrase"

FAIL=0
pass() { echo "✓ $*"; }
fail() { echo "✗ $*"; FAIL=1; }

[ "$(id -u)" = "0" ] || { echo "ERROR: must run as root (loop devices, cryptsetup, mounts)"; exit 2; }
[ -f "$BOOTLOADER_CONF" ] || { echo "ERROR: not found: $BOOTLOADER_CONF"; exit 2; }
[ -f "$PARTITION_CONF" ]  || { echo "ERROR: not found: $PARTITION_CONF"; exit 2; }
[ -f "$PREPARE_BOOTLOADER" ] || { echo "ERROR: not found: $PREPARE_BOOTLOADER"; exit 2; }

for cmd in sgdisk cryptsetup mkfs.vfat mkfs.ext4 grub-install losetup truncate; do
    command -v "$cmd" > /dev/null || { echo "ERROR: $cmd not installed"; exit 2; }
done
for platform in x86_64-efi i386-pc; do
    [ -d "/usr/lib/grub/$platform" ] || {
        echo "ERROR: /usr/lib/grub/$platform missing (need grub-efi-amd64-bin and grub-pc-bin)"
        exit 2
    }
done

# ---- Read the project's own options, so this test cannot drift from config --
read_opts() {
    python3 - "$BOOTLOADER_CONF" "$1" <<'PYEOF'
import sys
path, key = sys.argv[1], sys.argv[2]
out, in_key = [], False
for raw in open(path):
    line = raw.rstrip("\n")
    if line.startswith(key + ":"):
        in_key = True
        continue
    if in_key:
        stripped = line.strip()
        if stripped.startswith("- "):
            out.append(stripped[2:].strip().strip('"').strip("'"))
        elif stripped and not stripped.startswith("#"):
            break
print("\n".join(out))
PYEOF
}

mapfile -t EFI_OPTS < <(read_opts grubInstallOptions)
mapfile -t PC_OPTS  < <(read_opts grubPCInstallOptions)
BOOTLOADER_ID=$(sed -n 's/^efiBootloaderId:[[:space:]]*//p' "$BOOTLOADER_CONF" | tr -d '"' | head -1)
BOOTLOADER_ID="${BOOTLOADER_ID:-nubiferos}"
LUKS_GEN=$(sed -n 's/^luksGeneration:[[:space:]]*//p' "$PARTITION_CONF" | tr -d '"' | head -1)

[ "${#EFI_OPTS[@]}" -gt 0 ] || { echo "ERROR: parsed no grubInstallOptions from $BOOTLOADER_CONF"; exit 2; }
[ "${#PC_OPTS[@]}"  -gt 0 ] || { echo "ERROR: parsed no grubPCInstallOptions from $BOOTLOADER_CONF"; exit 2; }

echo "=========================================="
echo "Install bootloader test"
echo "=========================================="
echo "bootloader id : $BOOTLOADER_ID"
echo "luksGeneration: ${LUKS_GEN:-<unset>}"
echo "EFI options   : ${EFI_OPTS[*]}"
echo "BIOS options  : ${PC_OPTS[*]}"
echo ""

# ---- Scratch disk ----------------------------------------------------------
WORK=$(mktemp -d)
DISK="$WORK/disk.img"
LOOP=""
MAPPER="nubifer_install_test_$$"
ESP_MNT="$WORK/root/boot/efi"
ROOT_MNT="$WORK/root"

cleanup() {
    set +u
    mountpoint -q /etc/default/grub 2>/dev/null && umount /etc/default/grub
    mountpoint -q "$ESP_MNT"  2>/dev/null && umount "$ESP_MNT"
    mountpoint -q "$ROOT_MNT" 2>/dev/null && umount "$ROOT_MNT"
    [ -e "/dev/mapper/$MAPPER" ] && cryptsetup close "$MAPPER" 2>/dev/null
    [ -n "$LOOP" ] && losetup -d "$LOOP" 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT

mkdir -p "$ROOT_MNT"
truncate -s 3G "$DISK" || { echo "ERROR: could not create scratch image"; exit 2; }

LOOP=$(losetup --find --show --partscan "$DISK") || { echo "ERROR: losetup failed"; exit 2; }
echo "scratch disk: $DISK on $LOOP"

# GPT exactly as partition.conf declares it: an ESP plus an encrypted root,
# and deliberately NO ef02 BIOS boot partition.
sgdisk --zap-all "$LOOP" > /dev/null 2>&1
sgdisk --new=1:2048:+512M --typecode=1:ef00 --change-name=1:"EFI system partition" \
       --new=2:0:0        --typecode=2:8309 --change-name=2:"root" \
       "$LOOP" > /dev/null || { echo "ERROR: sgdisk failed"; exit 2; }
partprobe "$LOOP" 2> /dev/null || true
udevadm settle --timeout=10 2> /dev/null || true

ESP_PART="${LOOP}p1"
ROOT_PART="${LOOP}p2"
[ -b "$ESP_PART" ] && [ -b "$ROOT_PART" ] || { echo "ERROR: partition nodes missing"; exit 2; }

if sgdisk --print "$LOOP" 2>/dev/null | grep -q 'EF02'; then
    fail "layout unexpectedly contains an ef02 partition — see assertion 3 below"
else
    pass "layout has no BIOS boot partition (ef02), matching partition.conf"
fi

mkfs.vfat -F32 -n NUBIFER_ESP "$ESP_PART" > /dev/null 2>&1 || { echo "ERROR: mkfs.vfat failed"; exit 2; }

# ---- Assertion 1: the root container is LUKS1 ------------------------------
luks_type_arg="luks1"
[ "$LUKS_GEN" = "luks2" ] && luks_type_arg="luks2"
printf '%s' "$LUKS_PASS" | cryptsetup luksFormat --type "$luks_type_arg" \
    --batch-mode "$ROOT_PART" - > /dev/null 2>&1 || {
    echo "ERROR: luksFormat failed"; exit 2; }
printf '%s' "$LUKS_PASS" | cryptsetup open "$ROOT_PART" "$MAPPER" - > /dev/null 2>&1 || {
    echo "ERROR: cryptsetup open failed"; exit 2; }

detected=$(cryptsetup luksDump "$ROOT_PART" 2>/dev/null | sed -n 's/^Version:[[:space:]]*//p' | head -1)
if [ "$detected" = "1" ]; then
    pass "root container is LUKS1 (GRUB can read it)"
else
    fail "root container reports LUKS version '$detected' — GRUB only reads LUKS1"
fi

mkfs.ext4 -q -L nubiferos_root "/dev/mapper/$MAPPER" || { echo "ERROR: mkfs.ext4 failed"; exit 2; }
mount "/dev/mapper/$MAPPER" "$ROOT_MNT" || { echo "ERROR: mount root failed"; exit 2; }
mkdir -p "$ESP_MNT"
mount "$ESP_PART" "$ESP_MNT" || { echo "ERROR: mount ESP failed"; exit 2; }

# ---- Build the real argv, substituting Calamares' @@ROOT@@ placeholder -----
# Calamares expands @@ROOT@@ to the install mountpoint. --boot-directory keeps
# the GRUB payload on the target rather than the host's /boot.
expand() {
    local o
    for o in "$@"; do
        printf '%s\n' "${o//@@ROOT@@/$ROOT_MNT}"
    done
}

mapfile -t EFI_ARGV < <(expand "${EFI_OPTS[@]}")
mapfile -t PC_ARGV  < <(expand "${PC_OPTS[@]}")

# ---- Run the project's own prepare-bootloader step -------------------------
# This is sequence step 8 (shellprocess@prepare-bootloader). It sets
# GRUB_ENABLE_CRYPTODISK=y, without which grub-install refuses an encrypted
# disk outright. The bind mount keeps this inside our namespace.
echo ""
echo "--- calamares-prepare-bootloader.sh (sequence step 8) ---"
SCRATCH_GRUB_DEFAULT="$WORK/default-grub"
if [ -f /etc/default/grub ]; then
    cp /etc/default/grub "$SCRATCH_GRUB_DEFAULT"
else
    : > "$SCRATCH_GRUB_DEFAULT"
fi
touch /etc/default/grub 2>/dev/null || { mkdir -p /etc/default && : > /etc/default/grub; }
mount --bind "$SCRATCH_GRUB_DEFAULT" /etc/default/grub || {
    echo "ERROR: could not bind-mount a scratch /etc/default/grub"; exit 2; }

bash "$PREPARE_BOOTLOADER" > "$WORK/prepare.log" 2>&1
prepare_rc=$?
if [ "$prepare_rc" != 0 ]; then
    fail "calamares-prepare-bootloader.sh exited $prepare_rc"
    sed 's/^/    /' "$WORK/prepare.log" | tail -10
fi
if grep -q '^GRUB_ENABLE_CRYPTODISK=y' /etc/default/grub; then
    pass "prepare-bootloader set GRUB_ENABLE_CRYPTODISK=y"
else
    fail "GRUB_ENABLE_CRYPTODISK=y not set — grub-install will refuse the encrypted disk"
    sed 's/^/    /' /etc/default/grub | tail -10
fi

# ---- Assertion 2: the EFI path works --------------------------------------
echo ""
echo "--- grub-install, EFI option set ---"
efi_log="$WORK/grub-efi.log"
if grub-install "${EFI_ARGV[@]}" --boot-directory="$ROOT_MNT/boot" "$LOOP" \
        > "$efi_log" 2>&1; then
    pass "grub-install succeeded with the project's EFI options"
else
    fail "grub-install FAILED with the project's EFI options"
    sed 's/^/    /' "$efi_log" | tail -15
fi

# --removable writes the firmware fallback path; --bootloader-id writes its own.
removable_efi="$ESP_MNT/EFI/BOOT/BOOTX64.EFI"
branded_efi="$ESP_MNT/EFI/$BOOTLOADER_ID/grubx64.efi"
if [ -s "$removable_efi" ]; then
    pass "ESP carries EFI/BOOT/BOOTX64.EFI ($(stat -c%s "$removable_efi") bytes)"
elif [ -s "$branded_efi" ]; then
    pass "ESP carries EFI/$BOOTLOADER_ID/grubx64.efi ($(stat -c%s "$branded_efi") bytes)"
else
    fail "no bootloader on the ESP — this is exactly the July 2026 failure"
    find "$ESP_MNT" -maxdepth 3 2>/dev/null | sed 's/^/    /' | head -10
fi

# ---- Assertion 3: the BIOS path cannot work on this layout ----------------
echo ""
echo "--- grub-install, BIOS option set (expected to FAIL) ---"
pc_log="$WORK/grub-pc.log"
if grub-install "${PC_ARGV[@]}" --boot-directory="$ROOT_MNT/boot" "$LOOP" \
        > "$pc_log" 2>&1; then
    fail "grub-install SUCCEEDED with the BIOS options on a GPT disk with no ef02
    partition. That contradicts the UEFI-only policy this test enforces. If an
    ef02 BIOS boot partition was deliberately added, update partition.conf,
    CLAUDE.md's firmware section, and this assertion together."
elif grep -qiE 'bios boot partition|embed|core\.img|no space' "$pc_log"; then
    pass "grub-install refused the BIOS path for the expected reason"
    echo "    reason: $(grep -iEm1 'bios boot partition|embed|core\.img|no space' "$pc_log")"
else
    # It failed, but not because of the missing ef02 partition. Treating that
    # as a pass is how a test quietly stops testing anything.
    fail "grub-install failed on the BIOS path, but NOT for the expected reason.
    This assertion only means something if the failure is about the missing
    BIOS boot partition; any other error makes it a vacuous pass."
    sed 's/^/    /' "$pc_log" | tail -10
fi

echo ""
echo "=========================================="
if [ "$FAIL" = 0 ]; then
    echo "PASS: the declared layout yields a UEFI-bootable install"
    echo "=========================================="
    exit 0
fi
echo "FAIL: an install from this configuration would not boot"
echo "=========================================="
exit 1
