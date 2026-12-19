#!/usr/bin/env python3
"""
Verify that a finished NubiferOS install is actually bootable.

This is the check whose absence let installs ship for months with no
bootloader: the ISO booted, Calamares started, every nightly run went green,
and the disk that came out the other end could not boot under any firmware.
Diagnosing that took manual byte-level forensics on a disk image. This is that
forensics, made repeatable.

Point it at the disk an install produced and it answers the one question that
matters — would this boot? — by reading the structures directly:

  * protective MBR, and whether its bootstrap area is empty (a GPT disk with
    no BIOS boot partition and a zeroed bootstrap cannot boot legacy BIOS)
  * the GPT partition table: an EFI System Partition must exist as its own
    FAT partition, not as a type GUID stamped on something else
  * the ESP must really be FAT, and must contain a GRUB EFI binary at
    EFI/BOOT/BOOTX64.EFI or EFI/<id>/grubx64.efi
  * the encrypted root must be a LUKS1 container, since GRUB cannot read LUKS2

Everything is parsed from raw bytes in Python: no root, no loop devices, no
cryptsetup, no mounting. The disk is opened read-only and never written to.

Usage:
    testing/verify-installed-disk.py <disk.img | /dev/sdX | disk.qcow2>
    testing/verify-installed-disk.py --bootloader-id nubiferos <disk>

qcow2 input is converted to a temporary sparse raw file with qemu-img, which
needs free space roughly equal to the disk's used size.

"Would this boot?" and "is it encrypted?" are two questions, and the answer to
each is reported separately — on its own line, and in the exit code. An
unencrypted disk boots; calling it NOT BOOTABLE would be a false answer to the
question this tool exists to answer. A LUKS2 root is different: GRUB cannot read
LUKS2, so with /boot inside one the disk genuinely does not boot.

Exit codes:
    0  bootable AND encrypted
    1  NOT bootable
    2  setup error (missing prerequisite, unreadable disk) — never a verdict
    3  bootable but NOT encrypted (violates NubiferOS policy; it still boots)
"""

import argparse
import contextlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import traceback
import uuid

SECTOR = 512

# GPT partition type GUIDs, as they appear in the published specs.
ESP_GUID = "C12A7328-F81F-11D2-BA4B-00A0C93EC93B"
BIOS_BOOT_GUID = "21686148-6449-6E6F-744E-656564454649"
LINUX_LUKS_GUID = "CA7D7CCB-63ED-4C53-861C-1742536059CC"
LINUX_FS_GUID = "0FC63DAF-8483-4772-8E79-3D69D8477DE4"

LUKS_MAGIC = b"LUKS\xba\xbe"

# Banner prefixes the selftest asserts against, so the printer and the
# assertions cannot drift apart. ENC_UNKNOWN is not emitted by inspect() yet —
# that is exactly the gap item 6 of task.md is about: four early `return 1`s
# below print neither of these banners at all, so for those disks today the
# encryption question is never answered, let alone answered UNKNOWN.
BOOT_BOOTABLE = "BOOTABLE:"
BOOT_NOT_BOOTABLE = "NOT BOOTABLE"          # existing line continues " — N problem(s)..."
ENC_ENCRYPTED = "ENCRYPTED:"
ENC_UNENCRYPTED = "NOT ENCRYPTED:"
ENC_UNKNOWN = "ENCRYPTION UNKNOWN:"

# task.md item 7a. unknown_encryption_line() used to print ONE shared reason at
# all four of inspect()'s early-return call sites, and that reason ("the disk
# was unreadable before the LUKS scan ran") was false at two of them: the
# no-ESP and unusable-ESP sites run only after the GPT has already been parsed
# and its partitions listed, so the disk plainly WAS read before the LUKS scan
# was reached. These four constants are the per-site text — one true, distinct
# reason per call site — that each early return now passes to
# unknown_encryption_line(reason), and that the selftest below asserts against
# the FIRST banner line. Asserting the reason and not merely the ENCRYPTION
# UNKNOWN: prefix is the point: a regression back to one shared (and partly
# false) reason would otherwise go green.
ENC_UNKNOWN_WHY_NO_MBR = "no MBR 0x55AA: nothing read past sector 0"
ENC_UNKNOWN_WHY_NO_GPT = "no GPT header parsed: no partition was located"
ENC_UNKNOWN_WHY_NO_ESP = "GPT parsed; no partition carries the ESP type GUID"
ENC_UNKNOWN_WHY_BAD_ESP = "ESP unusable as FAT; LUKS scan of root never ran"

# Two questions, two answers. "Would this boot?" and "is it encrypted?" are
# independent, and collapsing them into one list made the tool report a
# perfectly bootable unencrypted disk as NOT BOOTABLE — a false answer to the
# question the docstring above says it answers.
boot_failures = []      # MBR/GPT/ESP/bootloader, and a LUKS2 root (see below)
policy_failures = []    # encryption policy only — never affects BOOTABLE
notes = []


def ok(msg):
    print(f"✓ {msg}")


def bad(msg):
    """A boot failure: firmware or GRUB genuinely cannot start this disk."""
    print(f"✗ {msg}")
    boot_failures.append(msg)


def unencrypted(msg):
    """An encryption-policy failure. The disk still boots.

    Only "no LUKS container at all" belongs here. A LUKS2 root stays a BOOT
    failure via bad(): GRUB cannot read LUKS2, so with /boot inside it the disk
    really does not boot — that is not a policy nicety.
    """
    print(f"✗ {msg}")
    policy_failures.append(msg)


def info(msg):
    print(f"  {msg}")


def print_verdict(boot_line, encryption_line):
    """The two-line verdict banner inside its '=' rules.

    The ONLY place that prints it. Every exit path out of inspect() goes
    through here, including the early returns — a disk this tool refuses to
    read still gets both questions answered, because silence is not an answer.
    Previously the four early `return 1`s in inspect() printed neither line, so
    for those disks "is it encrypted?" was never answered at all.
    """
    print("\n" + "=" * 60)
    print(boot_line)
    print(encryption_line)
    print("=" * 60)


def not_bootable_line():
    """The NOT BOOTABLE half of the banner, counting the problems found."""
    return f"NOT BOOTABLE — {len(boot_failures)} problem(s) on the boot path"


def unknown_encryption_line(reason):
    """The encryption half when the LUKS scan never ran.

    Reporting NOT ENCRYPTED here would be the wrong answer, not a cautious one:
    nothing looked for a LUKS container, so "no LUKS container found" is a
    finding this code did not make. The line says WHY it is unknown, because a
    reader who has just been told the ESP GUID sits on a LUKS volume needs to
    know the UNKNOWN below it is about the scan, not about the disk.

    `reason` is the caller's own, site-true explanation — one of the four
    ENC_UNKNOWN_WHY_* constants — and lands on the FIRST line, directly after
    the prefix, which is where the selftest asserts it. It used to be one
    shared string claiming "the disk was unreadable before the LUKS scan ran",
    and that was false at two of the four call sites: both the no-ESP and the
    unusable-ESP returns are reached only AFTER the GPT parsed and its
    partitions were listed, so the disk demonstrably HAD been read. A reason
    that is wrong about what the tool did is worse than no reason at all,
    because it reads as a finding.

    The tail below is true at every site and continues on indented lines. Those
    continuation lines must never begin (after lstrip) with ENCRYPTED:,
    NOT ENCRYPTED: or ENCRYPTION UNKNOWN:, or _banner_lines() would count two
    encryption verdicts for one banner — hence the lowercase "not a finding".
    """
    return (f"{ENC_UNKNOWN} {reason}. This is\n"
            '                    not a finding of "not encrypted" — nothing '
            "scanned it")


def read_at(fh, offset, length):
    fh.seek(offset)
    data = fh.read(length)
    if len(data) < length:
        raise EOFError(f"short read at {offset}: wanted {length}, got {len(data)}")
    return data


def decode_type_guid(raw16):
    """GPT stores the first three GUID fields little-endian, the rest big."""
    return str(uuid.UUID(bytes_le=raw16)).upper()


def parse_gpt(fh):
    """Return the GPT partition entries as dicts, or raise ValueError."""
    if read_at(fh, SECTOR, 8) != b"EFI PART":
        raise ValueError("no GPT header at LBA 1")

    header = read_at(fh, SECTOR, 92)
    entries_lba, num_entries, entry_size = struct.unpack_from("<QII", header, 72)
    if not (0 < num_entries <= 1024) or not (128 <= entry_size <= 4096):
        raise ValueError(f"implausible GPT entry table: {num_entries} x {entry_size}")

    parts = []
    for i in range(num_entries):
        raw = read_at(fh, entries_lba * SECTOR + i * entry_size, entry_size)
        type_guid = decode_type_guid(raw[0:16])
        if type_guid == "00000000-0000-0000-0000-000000000000":
            continue
        first_lba, last_lba = struct.unpack_from("<QQ", raw, 32)
        name = raw[56:128].decode("utf-16-le", errors="replace").rstrip("\x00")
        parts.append({
            "index": i + 1,
            "type": type_guid,
            "first_lba": first_lba,
            "last_lba": last_lba,
            "name": name,
            "size_bytes": (last_lba - first_lba + 1) * SECTOR,
        })
    return parts


def human(n):
    size = float(n)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{int(size)}B" if unit == "B" else f"{size:.1f}{unit}"
        size /= 1024
    return f"{size:.1f}TiB"


class Fat:
    """Just enough FAT12/16/32 to answer 'does this path exist?'."""

    def __init__(self, fh, part_offset):
        self.fh = fh
        self.base = part_offset
        bpb = read_at(fh, part_offset, 512)

        if bpb[510:512] != b"\x55\xaa":
            raise ValueError("no boot-sector signature; partition is not FAT")

        self.bytes_per_sector = struct.unpack_from("<H", bpb, 0x0B)[0]
        self.sectors_per_cluster = bpb[0x0D]
        reserved = struct.unpack_from("<H", bpb, 0x0E)[0]
        num_fats = bpb[0x10]
        root_entries = struct.unpack_from("<H", bpb, 0x11)[0]
        fat_size_16 = struct.unpack_from("<H", bpb, 0x16)[0]
        total_16 = struct.unpack_from("<H", bpb, 0x13)[0]
        total_32 = struct.unpack_from("<I", bpb, 0x20)[0]
        fat_size_32 = struct.unpack_from("<I", bpb, 0x24)[0]

        if self.bytes_per_sector not in (512, 1024, 2048, 4096):
            raise ValueError(f"implausible bytes-per-sector {self.bytes_per_sector}")
        if self.sectors_per_cluster == 0 or num_fats == 0:
            raise ValueError("BPB is not a FAT filesystem")

        self.fat_size = fat_size_32 if fat_size_16 == 0 else fat_size_16
        total_sectors = total_32 if total_16 == 0 else total_16

        # WHERE THE FAT SIZE LIVES is the width signature, decided before the
        # geometry because the geometry depends on it. See the note below.
        is_fat32 = fat_size_16 == 0

        # FAT32 has no fixed root-directory region at all — its root is an
        # ordinary cluster chain — and a FAT32 driver ignores BPB_RootEntCnt
        # outright. Deriving root_dir_sectors from it unconditionally meant a
        # non-zero RootEntCnt on a FAT32 volume shifted data_start by 32 sectors
        # and broke every cluster address after it, so the loader was not found
        # and the disk read as NOT BOOTABLE. Firmware reads such a volume fine.
        root_dir_sectors = 0 if is_fat32 else (
            (root_entries * 32 + self.bytes_per_sector - 1) // self.bytes_per_sector)

        self.fat_start = reserved
        self.root_dir_start = reserved + num_fats * self.fat_size
        self.data_start = self.root_dir_start + root_dir_sectors
        if self.data_start >= total_sectors or self.fat_size == 0:
            raise ValueError("BPB geometry is not self-consistent")

        clusters = (total_sectors - self.data_start) // self.sectors_per_cluster

        # FAT width is a STRUCTURAL fact recorded in the BPB, not something to
        # infer from the cluster count. Only FAT32 sets BOTH BPB_FATSz16 (0x16)
        # and BPB_RootEntCnt (0x11) to zero: its FAT size lives in BPB_FATSz32
        # and its root directory is an ordinary cluster chain rather than a
        # fixed region. This used to guess from the cluster count alone —
        # `12 if clusters < 4085 else (16 if clusters < 65525 else 32)` — which
        # is only the FAT12/FAT16 boundary rule and says nothing about FAT32. A
        # 128 MiB FAT32 ESP with 4 KiB clusters has ~32768 clusters, so it read
        # as FAT16; the root-directory walk then looked at the FAT16 fixed root
        # region, found nothing, and the disk was called NOT BOOTABLE while real
        # firmware read it perfectly well.
        # The signature is WHERE THE FAT SIZE LIVES, which is a single structural
        # fact rather than two that can disagree. FAT32 stores it in BPB_FATSz32
        # (0x24) and leaves BPB_FATSz16 (0x16) zero; FAT12/16 do the reverse. The
        # geometry check above already rejected the case where both are zero, so
        # `fat_size_16 == 0` here means FATSz32 carries it.
        #
        # An earlier version of this fix also required BPB_RootEntCnt (0x11) to be
        # zero and RAISED when exactly one of the two was. That read as NOT
        # BOOTABLE rather than as a setup error — the ValueError is caught by the
        # ESP loop and routed to bad() — so it handed back "could not determine"
        # as a verdict, which is the one thing this repo's task forbids. It was
        # also a branch no selftest case could reach: deleting it left the suite
        # fully green. And it was a live regression: a production 512MiB FAT32
        # whose RootEntCnt is non-zero (out of spec, but readable by firmware and
        # by the old code) became NOT BOOTABLE. Preferring the structural
        # signature removes all three at once.
        if is_fat32:
            self.bits = 32
        else:
            # The FAT size is in the 16-bit field, so this is FAT12 or FAT16 —
            # and there the cluster count IS the defining rule.
            self.bits = 12 if clusters < 4085 else 16
        self.root_cluster = struct.unpack_from("<I", bpb, 0x2C)[0] if self.bits == 32 else 0
        self.root_dir_sectors = root_dir_sectors

    def _sector(self, n, count=1):
        return read_at(self.fh, self.base + n * self.bytes_per_sector,
                       count * self.bytes_per_sector)

    def _next_cluster(self, cluster):
        fat_base = self.base + self.fat_start * self.bytes_per_sector
        if self.bits == 32:
            raw = read_at(self.fh, fat_base + cluster * 4, 4)
            return struct.unpack("<I", raw)[0] & 0x0FFFFFFF
        if self.bits == 16:
            raw = read_at(self.fh, fat_base + cluster * 2, 2)
            return struct.unpack("<H", raw)[0]
        raw = read_at(self.fh, fat_base + cluster * 3 // 2, 2)
        val = struct.unpack("<H", raw)[0]
        return (val >> 4) if cluster & 1 else (val & 0x0FFF)

    def _cluster_bytes(self, cluster):
        first = self.data_start + (cluster - 2) * self.sectors_per_cluster
        return self._sector(first, self.sectors_per_cluster)

    def _chain(self, cluster):
        """Yield each cluster's bytes, guarding against corrupt loops."""
        seen = set()
        end = {12: 0x0FF8, 16: 0xFFF8, 32: 0x0FFFFFF8}[self.bits]
        while 2 <= cluster < end and cluster not in seen:
            seen.add(cluster)
            yield self._cluster_bytes(cluster)
            cluster = self._next_cluster(cluster)

    def _read_dir(self, cluster):
        if cluster == 0 and self.bits != 32:
            return self._sector(self.root_dir_start, self.root_dir_sectors)
        return b"".join(self._chain(cluster))

    @staticmethod
    def _entries(raw):
        """Yield (short_name, attr, cluster, size) for live 8.3 entries."""
        for off in range(0, len(raw) - 31, 32):
            e = raw[off:off + 32]
            if e[0] == 0x00:
                return
            if e[0] == 0xE5 or e[11] == 0x0F:   # deleted, or an LFN fragment
                continue
            base = e[0:8].decode("ascii", errors="replace").rstrip()
            ext = e[8:11].decode("ascii", errors="replace").rstrip()
            name = f"{base}.{ext}" if ext else base
            hi = struct.unpack_from("<H", e, 20)[0]
            lo = struct.unpack_from("<H", e, 26)[0]
            yield name.upper(), e[11], (hi << 16) | lo, struct.unpack_from("<I", e, 28)[0]

    def find(self, path):
        """Resolve an 8.3 path like EFI/BOOT/BOOTX64.EFI -> size, or None."""
        cluster = self.root_cluster if self.bits == 32 else 0
        parts = [p.upper() for p in path.strip("/").split("/")]
        for depth, want in enumerate(parts):
            last = depth == len(parts) - 1
            for name, attr, clust, size in self._entries(self._read_dir(cluster)):
                if name != want:
                    continue
                if last:
                    return size
                if not attr & 0x10:       # need a directory to keep descending
                    return None
                cluster = clust
                break
            else:
                return None
        return None

    def listdir(self, path=""):
        cluster = self.root_cluster if self.bits == 32 else 0
        if path:
            for want in (p.upper() for p in path.strip("/").split("/")):
                for name, attr, clust, _ in self._entries(self._read_dir(cluster)):
                    if name == want and attr & 0x10:
                        cluster = clust
                        break
                else:
                    return []
        return [n for n, _, _, _ in self._entries(self._read_dir(cluster))]


def to_raw(path, stack):
    """Return a raw-readable path, converting qcow2 if needed."""
    with open(path, "rb") as fh:
        magic = fh.read(4)
    if magic != b"QFI\xfb":
        return path

    if not shutil.which("qemu-img"):
        print("ERROR: qcow2 input needs qemu-img", file=sys.stderr)
        sys.exit(2)

    # Where to put a 25GB raw copy. tempfile's default is /tmp, which on this
    # kind of host is a tmpfs — RAM, with a user quota — so the conversion
    # died at 22GB with "Disk quota exceeded" and took the verification with
    # it. Pick somewhere with real space and enough of it, and say which.
    need = qcow2_virtual_size(path)
    candidates = [os.environ.get("NUBIFER_VERIFY_TMP"),
                  os.environ.get("TMPDIR"),
                  "/var/tmp",
                  os.path.dirname(os.path.abspath(path)),
                  tempfile.gettempdir()]
    chosen, free_at_chosen = None, 0
    for cand in candidates:
        if not cand or not os.path.isdir(cand):
            continue
        try:
            st = os.statvfs(cand)
        except OSError:
            continue
        free = st.f_bavail * st.f_frsize
        if free > free_at_chosen:
            chosen, free_at_chosen = cand, free
        if need and free > need * 1.1:
            chosen, free_at_chosen = cand, free
            break
    if chosen is None:
        print("ERROR: no writable scratch directory found", file=sys.stderr)
        sys.exit(2)
    if need and free_at_chosen < need:
        print(f"ERROR: converting this qcow2 needs about {need // 2**30}GiB and "
              f"the best scratch directory ({chosen}) has "
              f"{free_at_chosen // 2**30}GiB free.", file=sys.stderr)
        print("       Set NUBIFER_VERIFY_TMP to a directory with room. Refusing "
              "to start a conversion that cannot finish.", file=sys.stderr)
        sys.exit(2)

    tmpdir = tempfile.mkdtemp(prefix="nubifer-verify-", dir=chosen)
    stack.append(tmpdir)
    raw = os.path.join(tmpdir, "disk.raw")
    print(f"qcow2 detected — converting to a sparse raw copy in {tmpdir} "
          f"({free_at_chosen // 2**30}GiB free)")
    subprocess.run(["qemu-img", "convert", "-O", "raw", path, raw], check=True)
    return raw


def qcow2_virtual_size(path):
    """Virtual size in bytes, or 0 if it cannot be read."""
    try:
        out = subprocess.run(["qemu-img", "info", "--output=json", path],
                             capture_output=True, text=True, check=True).stdout
        return int(json.loads(out)["virtual-size"])
    except Exception:
        return 0


def inspect(fh, bootloader_id):
    print("=" * 60)
    print("Installed disk verification")
    print("=" * 60)

    # ---- protective MBR ----------------------------------------------------
    mbr = read_at(fh, 0, SECTOR)
    if mbr[510:512] != b"\x55\xaa":
        bad("no MBR boot signature (0x55AA) — the disk was never partitioned")
        print_verdict(not_bootable_line(),
                      unknown_encryption_line(ENC_UNKNOWN_WHY_NO_MBR))
        return 1
    bootstrap_empty = mbr[0:440] == b"\x00" * 440

    # ---- GPT ---------------------------------------------------------------
    try:
        parts = parse_gpt(fh)
    except ValueError as exc:
        bad(f"no usable GPT: {exc}")
        print_verdict(not_bootable_line(),
                      unknown_encryption_line(ENC_UNKNOWN_WHY_NO_GPT))
        return 1

    print(f"\n{len(parts)} partition(s):")
    for p in parts:
        label = {
            ESP_GUID: "EFI System",
            BIOS_BOOT_GUID: "BIOS boot",
            LINUX_LUKS_GUID: "Linux LUKS",
            LINUX_FS_GUID: "Linux filesystem",
        }.get(p["type"], p["type"])
        info(f"{p['index']}. {label:<18} {human(p['size_bytes']):>9}  "
             f"name={p['name'] or '<unnamed>'}")

    esps = [p for p in parts if p["type"] == ESP_GUID]
    bios_boot = [p for p in parts if p["type"] == BIOS_BOOT_GUID]

    print()
    if bootstrap_empty and not bios_boot:
        info("MBR bootstrap area is empty and there is no BIOS boot partition: "
             "this disk is UEFI-only, which is expected for NubiferOS.")
    elif not bootstrap_empty:
        info("MBR bootstrap area carries boot code.")

    # ---- the ESP must be a real FAT partition ------------------------------
    if not esps:
        bad("no EFI System Partition — UEFI firmware has nothing to boot")
        print_verdict(not_bootable_line(),
                      unknown_encryption_line(ENC_UNKNOWN_WHY_NO_ESP))
        return 1
    if len(esps) > 1:
        notes.append(f"{len(esps)} partitions carry the ESP type GUID")

    # Firmware tries every ESP, so this must too. Examining only esps[0] made a
    # stale or mis-stamped first partition mask a perfectly good second one.
    fat = None
    esp = None
    esp_problems = []
    for candidate in esps:
        try:
            fat = Fat(fh, candidate["first_lba"] * SECTOR)
            esp = candidate
            ok(f"partition {candidate['index']} is a FAT{fat.bits} ESP "
               f"({human(candidate['size_bytes'])})")
            break
        except (ValueError, EOFError) as exc:
            # The July 2026 signature: the ESP type GUID stamped onto a
            # partition that actually holds something else entirely.
            head = read_at(fh, candidate["first_lba"] * SECTOR, 16)
            if head.startswith(LUKS_MAGIC):
                esp_problems.append(
                    f"partition {candidate['index']} is marked EFI System Partition "
                    "but holds a LUKS container, not FAT")
            else:
                esp_problems.append(
                    f"partition {candidate['index']} is marked EFI System Partition "
                    f"but is not a FAT filesystem: {exc}")

    for problem in esp_problems:
        info(f"note: {problem}")

    if fat is None:
        bad("no usable EFI System Partition — every partition carrying the ESP "
            "type GUID failed to parse as FAT, so firmware will find no "
            "bootloader")
        print_verdict(not_bootable_line(),
                      unknown_encryption_line(ENC_UNKNOWN_WHY_BAD_ESP))
        return 1

    # ---- a bootloader must actually be on it -------------------------------
    #
    # EFI/BOOT/BOOTX64.EFI is the removable fallback path. The branded path is
    # EFI/<bootloader-id>/grubx64.efi, but this used to guess its 8.3 short name
    # as bootloader_id.upper()[:8] — and "nubiferos" is nine characters, so FAT
    # stores it as NUBIFE~1 and the guess NUBIFERO could never match. That made
    # the branded path dead code: a disk installed by bootloader-luks-fix.conf,
    # which does not pass --removable, would have been called NOT BOOTABLE while
    # booting fine. Enumerate EFI/ instead of guessing a mangled name.
    found = []
    size = fat.find("EFI/BOOT/BOOTX64.EFI")
    if size:
        found.append(("EFI/BOOT/BOOTX64.EFI", size))

    for entry in fat.listdir("EFI"):
        if entry in (".", "..", "BOOT"):
            continue
        size = fat.find(f"EFI/{entry}/GRUBX64.EFI")
        if size:
            found.append((f"EFI/{entry}/GRUBX64.EFI", size))

    if found:
        for path, size in found:
            ok(f"bootloader present: {path} ({human(size)})")
    else:
        bad("no bootloader on the ESP — nothing at EFI/BOOT/BOOTX64.EFI and no "
            "grubx64.efi under any EFI/ subdirectory. This is exactly the "
            "failure that shipped unnoticed: the install completes and the disk "
            "cannot boot.")
        listing = fat.listdir("EFI")
        info(f"EFI/ contains: {', '.join(listing) if listing else '<empty>'}")

    # ---- the encrypted root ------------------------------------------------
    luks = []
    for p in parts:
        # Deliberately NOT skipping ESP-GUID partitions. This used to skip them,
        # so a LUKS root wrongly stamped with the ESP GUID — the precise defect
        # this tool was written for — was reported as "not encrypted".
        if esp is not None and p["index"] == esp["index"]:
            continue
        try:
            head = read_at(fh, p["first_lba"] * SECTOR, 8)
        except EOFError:
            continue
        if head.startswith(LUKS_MAGIC):
            luks.append((p, struct.unpack(">H", head[6:8])[0]))

    if not luks:
        # A POLICY failure, not a boot failure: an unencrypted disk boots fine.
        unencrypted("no LUKS container found — the install is not encrypted")
    else:
        for p, version in luks:
            if version == 1:
                ok(f"partition {p['index']} is LUKS1 ({human(p['size_bytes'])})"
                   " — GRUB can read it")
            else:
                bad(f"partition {p['index']} is LUKS{version}; GRUB cannot read "
                    "LUKS2, so this only boots if /boot is unencrypted "
                    "(the TPM path)")

    for n in notes:
        info(f"note: {n}")

    # ---- two verdicts, on two lines ----------------------------------------
    #
    # Never one line standing for both. The encryption line is derived from what
    # the LUKS scan actually found rather than from "policy_failures is empty",
    # because a LUKS2 root leaves policy_failures empty while being emphatically
    # not a readable LUKS1 root — printing "ENCRYPTED: root is LUKS1" there would
    # be reporting a finding the scan did not make.
    versions = sorted({v for _, v in luks})
    if not luks:
        encryption_line = ("NOT ENCRYPTED: no LUKS container found (violates "
                           "NubiferOS policy, but this\n"
                           "               disk does boot)" if not boot_failures
                           else "NOT ENCRYPTED: no LUKS container found "
                                "(violates NubiferOS policy)")
    elif versions == [1]:
        encryption_line = "ENCRYPTED: root is LUKS1 — GRUB can read it"
    else:
        named = ", ".join(f"LUKS{v}" for v in versions)
        encryption_line = (f"ENCRYPTED: root is {named} — GRUB cannot read "
                           "LUKS2, so /boot must be outside it")

    boot_line = (not_bootable_line() if boot_failures
                 else "BOOTABLE: ESP carries a bootloader")
    print_verdict(boot_line, encryption_line)
    if boot_failures:
        return 1
    if policy_failures:
        return 3
    return 0


# ---------------------------------------------------------------------------
# Self-test
#
# A verifier nobody verifies is just a confident opinion. These build synthetic
# disks with known verdicts and check that this script agrees, so the FAT
# traversal and GPT parsing are exercised on every CI run rather than only when
# someone happens to have an installed disk handy.
# ---------------------------------------------------------------------------

ESP_LBA = 2048
ESP_SECTORS = 128 * 2048          # 128 MiB
ROOT_LBA = ESP_LBA + ESP_SECTORS
ROOT_SECTORS = 64 * 2048          # 64 MiB
TOTAL_SECTORS = ROOT_LBA + ROOT_SECTORS + 2048


def _gpt_entry(type_guid, first, last, name):
    e = bytearray(128)
    e[0:16] = uuid.UUID(type_guid).bytes_le
    e[16:32] = uuid.uuid4().bytes_le
    struct.pack_into("<QQ", e, 32, first, last)
    encoded = name.encode("utf-16-le")[:72]
    e[56:56 + len(encoded)] = encoded
    return bytes(e)


def _write_gpt(fh, entries):
    # Protective MBR with a deliberately EMPTY bootstrap area, which is what a
    # UEFI-only install leaves behind.
    fh.seek(446)
    fh.write(bytes([0x00, 0x00, 0x02, 0x00, 0xEE, 0xFF, 0xFF, 0xFF])
             + struct.pack("<II", 1, TOTAL_SECTORS - 1))
    fh.seek(510)
    fh.write(b"\x55\xaa")

    header = bytearray(92)
    header[0:8] = b"EFI PART"
    header[8:12] = struct.pack("<I", 0x00010000)
    header[12:16] = struct.pack("<I", 92)
    struct.pack_into("<QII", header, 72, 2, 128, 128)
    fh.seek(SECTOR)
    fh.write(bytes(header))

    fh.seek(2 * SECTOR)
    for e in entries:
        fh.write(e)


def _build_esp_image(path, with_bootloader, branded_only=False,
                     fat32_small_clusters=False, bogus_root_ent_count=0):
    """Format a FAT image with mtools and optionally drop a bootloader in.

    branded_only places the loader at EFI/<id>/grubx64.efi and NOT at the
    removable EFI/BOOT path. That is what bootloader-luks-fix.conf produces,
    since it does not pass --removable, and it is the case that exposed the
    short-name bug: "nubiferos" is nine characters, so FAT stores the directory
    as NUBIFE~1 and a guessed 8.3 name of NUBIFERO could never match.

    fat32_small_clusters formats with `mkfs.fat -F 32 -s 8` instead of
    mformat's default. On this 128 MiB image that yields 128MiB / 4KiB-per-
    cluster = 32768 data clusters — a real, structural FAT32 filesystem (BPB
    FATSz16==0, RootEntCnt==0) that nonetheless has fewer than 65525 clusters.
    Fat.__init__ currently infers width from the cluster count alone, so it
    misreads this as FAT16: the root-dir walk then looks in the wrong place
    and finds nothing, and the whole disk is reported NOT BOOTABLE even
    though real UEFI firmware would read this FAT32 ESP just fine.
    """
    with open(path, "wb") as fh:
        fh.truncate(ESP_SECTORS * SECTOR)
    if fat32_small_clusters:
        mkfs_fat = shutil.which("mkfs.fat") or "/usr/sbin/mkfs.fat"
        subprocess.run([mkfs_fat, "-F", "32", "-s", "8", path],
                       check=True, capture_output=True)
    else:
        subprocess.run(["mformat", "-i", path, "-F", "-v", "NUBIFERESP", "::"],
                       check=True, capture_output=True)
    if not with_bootloader:
        subprocess.run(["mmd", "-i", path, "::/EFI"], check=True, capture_output=True)
    else:
        payload = path + ".payload"
        with open(payload, "wb") as fh:
            fh.write(b"MZ" + b"\x00" * 4094)   # stand-in for a real GRUB binary
        if branded_only:
            for d in ("::/EFI", "::/EFI/nubiferos"):
                subprocess.run(["mmd", "-i", path, d], check=True, capture_output=True)
            subprocess.run(["mcopy", "-i", path, payload, "::/EFI/nubiferos/grubx64.efi"],
                           check=True, capture_output=True)
        else:
            for d in ("::/EFI", "::/EFI/BOOT"):
                subprocess.run(["mmd", "-i", path, d], check=True, capture_output=True)
            subprocess.run(["mcopy", "-i", path, payload, "::/EFI/BOOT/BOOTX64.EFI"],
                           check=True, capture_output=True)

    # LAST, after mtools has finished with the image. Writing a non-zero
    # BPB_RootEntCnt (0x11) onto a FAT32 volume is out of spec, so mtools would
    # object to it beforehand; firmware, by contrast, simply ignores the field.
    # The three early `return`s this replaced are now an if/else chain so this
    # tail runs on every path rather than only the last one.
    if bogus_root_ent_count:
        with open(path, "r+b") as fh:
            fh.seek(0x11)
            fh.write(struct.pack("<H", bogus_root_ent_count))


def _make_disk(path, esp_payload, root_is_luks1, luks_as_esp=False,
              root_type_guid=LINUX_LUKS_GUID, include_esp=True):
    """Build a synthetic disk.

    root_is_luks1=None writes NO LUKS header into the root partition at all —
    the honest shape of a real unencrypted install, not a LUKS1/LUKS2 toggle.
    Pair it with root_type_guid=LINUX_FS_GUID so the GPT type agrees with the
    content: stamping LINUX_LUKS_GUID on a partition that holds no LUKS magic
    would itself be a dishonest fixture.

    include_esp=False omits the ESP entry from the GPT entirely, so NO
    partition carries the ESP type GUID — the honest shape of an install that
    produced no ESP at all, as opposed to luks_as_esp (an ESP-GUID partition
    that holds the wrong content). Needed to reach the `not esps` early return
    in inspect(), which no other fixture here exercises.
    """
    with open(path, "wb") as fh:
        fh.truncate(TOTAL_SECTORS * SECTOR)
    with open(path, "r+b") as fh:
        if luks_as_esp:
            # The July 2026 shape: the ESP type GUID stamped on a LUKS volume.
            fh.seek(ESP_LBA * SECTOR)
            fh.write(b"LUKS\xba\xbe" + struct.pack(">H", 1))
        elif esp_payload and include_esp:
            fh.seek(ESP_LBA * SECTOR)
            with open(esp_payload, "rb") as src:
                fh.write(src.read())
        if root_is_luks1 is not None:
            fh.seek(ROOT_LBA * SECTOR)
            fh.write(b"LUKS\xba\xbe" + struct.pack(">H", 1 if root_is_luks1 else 2))
        entries = []
        if include_esp:
            entries.append(_gpt_entry(
                ESP_GUID, ESP_LBA, ESP_LBA + ESP_SECTORS - 1,
                "root" if luks_as_esp else "EFI system partition"))
        entries.append(_gpt_entry(root_type_guid, ROOT_LBA,
                                  ROOT_LBA + ROOT_SECTORS - 1, "root"))
        _write_gpt(fh, entries)


def _verdict(path, bootloader_id="nubiferos"):
    """Run inspect() on a disk, isolating the module-level result lists.

    Returns (exit_code, captured_stdout). The exit code alone cannot tell the
    difference between "inspect() printed a verdict and it happened to be
    NOT BOOTABLE" and "inspect() returned 1 via an early return that printed
    no verdict banner at all" — both give the same int. Capturing stdout lets
    callers assert on the banners directly. The captured text is re-printed
    afterwards so the human/CI log is unchanged.

    task.md item 7c: if inspect() raises instead of returning, the capture
    must still reach the real stdout before the exception propagates — a bare
    traceback with everything inspect() had printed so far silently discarded
    tells nobody which disk or which code path was mid-verdict when it broke.
    The re-print happens in `finally`, after the `redirect_stdout` context has
    already exited (so it writes to the REAL stdout, not back into `buf`), and
    then the exception continues propagating to the caller unchanged.
    """
    del boot_failures[:]
    del policy_failures[:]
    del notes[:]
    buf = io.StringIO()
    try:
        with open(path, "rb") as fh:
            with contextlib.redirect_stdout(buf):
                rc = inspect(fh, bootloader_id)
    finally:
        output = buf.getvalue()
        print(output, end="")
    return rc, output


def _banner_lines(output, prefixes):
    """Every line of `output` whose lstrip() starts with any of `prefixes`."""
    return [line for line in output.splitlines() if line.lstrip().startswith(prefixes)]


def selftest():
    if not shutil.which("mformat"):
        print("ERROR: selftest needs mtools (mformat/mmd/mcopy)", file=sys.stderr)
        return 2

    # The FAT32-small-clusters case needs a formatter that will write a FAT32
    # BPB at a chosen cluster size; mformat picks its own geometry, and the
    # entire point of that case is a structural FAT32 with FEWER than 65525
    # clusters. mkfs.fat lives in /usr/sbin, which is not on every non-root
    # PATH, so resolve it both ways.
    #
    # Absent, this is a SETUP ERROR (exit 2), never a silently skipped case.
    # Dropping a case and still exiting 0 is precisely the "check that cannot
    # fail" defect this selftest exists to prevent, and run-gate.sh turns a 2
    # into a red gate with COULD NOT RUN printed rather than a green tick.
    mkfs_fat = shutil.which("mkfs.fat") or "/usr/sbin/mkfs.fat"
    if not os.access(mkfs_fat, os.X_OK):
        print("ERROR: selftest needs dosfstools (mkfs.fat) to build the FAT32 "
              f"small-cluster ESP; no executable at {mkfs_fat}", file=sys.stderr)
        return 2

    tmp = tempfile.mkdtemp(prefix="nubifer-verify-selftest-")
    results = []
    try:
        good_esp = os.path.join(tmp, "esp-good.img")
        bare_esp = os.path.join(tmp, "esp-bare.img")
        _build_esp_image(good_esp, with_bootloader=True)
        _build_esp_image(bare_esp, with_bootloader=False)

        # Each case tuple is (label, path, expected_exit, expected_boot_prefix,
        # expected_encryption_prefix, expected_encryption_reason). The two
        # prefixes are asserted against the ACTUAL banner lines inspect()
        # prints, not just the exit code — see the comment on `cases`
        # processing below for why the exit code alone is not enough.
        #
        # expected_encryption_reason (task.md item 7a) is one of the four
        # ENC_UNKNOWN_WHY_* constants above for the four cases whose
        # encryption prefix is ENC_UNKNOWN, asserted against the SAME first
        # banner line the prefix is checked against — unknown_encryption_line()
        # must put the site-true reason there, not just the shared prefix.
        # None for every other case, which means "assert the prefix only",
        # never "skip the reason check for this case".
        cases = []

        bootable = os.path.join(tmp, "bootable.img")
        _make_disk(bootable, good_esp, root_is_luks1=True)
        cases.append(("a complete UEFI install is BOOTABLE and ENCRYPTED",
                      bootable, 0, BOOT_BOOTABLE, ENC_ENCRYPTED, None))

        no_loader = os.path.join(tmp, "no-bootloader.img")
        _make_disk(no_loader, bare_esp, root_is_luks1=True)
        cases.append(("a FAT ESP with no bootloader is NOT bootable", no_loader, 1,
                      BOOT_NOT_BOOTABLE, ENC_ENCRYPTED, None))

        # One of the two cases task.md's re-measurement found prints NO verdict
        # banner at all today: inspect() hits `if fat is None: ... return 1`
        # before either banner line is printed. Expected here is what the
        # finished feature owes this case — a NOT BOOTABLE banner and an
        # ENCRYPTION UNKNOWN banner (the LUKS scan never ran) — not what the
        # script prints right now. The reason expected is ENC_UNKNOWN_WHY_
        # BAD_ESP: this is the ":465" call site (every ESP-type candidate
        # failed to parse as FAT, so `fat` stayed None), reached after the
        # ESP candidate's header was already read to diagnose *why* it failed
        # as FAT — not to answer the encryption question, which is exactly
        # what the reason text must say rather than claiming the disk was
        # never read.
        luks_esp = os.path.join(tmp, "luks-as-esp.img")
        _make_disk(luks_esp, None, root_is_luks1=True, luks_as_esp=True)
        cases.append(("LUKS carrying the ESP type GUID is NOT bootable "
                      "(the July 2026 shape)", luks_esp, 1,
                      BOOT_NOT_BOOTABLE, ENC_UNKNOWN, ENC_UNKNOWN_WHY_BAD_ESP))

        luks2 = os.path.join(tmp, "luks2-root.img")
        _make_disk(luks2, good_esp, root_is_luks1=False)
        cases.append(("a LUKS2 root is NOT bootable by GRUB", luks2, 1,
                      BOOT_NOT_BOOTABLE, ENC_ENCRYPTED, None))

        branded_esp = os.path.join(tmp, "esp-branded.img")
        _build_esp_image(branded_esp, with_bootloader=True, branded_only=True)
        branded = os.path.join(tmp, "branded-only.img")
        _make_disk(branded, branded_esp, root_is_luks1=True)
        cases.append(("a loader only at EFI/<id>/grubx64.efi is BOOTABLE "
                      "(9-char id, FAT short name NUBIFE~1)", branded, 0,
                      BOOT_BOOTABLE, ENC_ENCRYPTED, None))

        # The second of the two currently-silent cases: inspect() hits
        # `if mbr[510:512] != b"\x55\xaa": ... return 1` before any banner is
        # printed. Same expectation as the LUKS-as-ESP case above: NOT
        # BOOTABLE plus ENCRYPTION UNKNOWN, not nothing — but this is the
        # ":392" call site, where nothing past sector 0 was ever read, so its
        # reason is ENC_UNKNOWN_WHY_NO_MBR, distinct from the BAD_ESP case
        # above even though both land on the same ENC_UNKNOWN prefix.
        blank = os.path.join(tmp, "blank.img")
        with open(blank, "wb") as fh:
            fh.truncate(TOTAL_SECTORS * SECTOR)
        cases.append(("an unpartitioned disk is NOT bootable", blank, 1,
                      BOOT_NOT_BOOTABLE, ENC_UNKNOWN, ENC_UNKNOWN_WHY_NO_MBR))

        # task.md item 5, defect 1: FAT32 is a structural fact in the BPB
        # (FATSz16==0 and RootEntCnt==0), not something to infer from cluster
        # count. A 128 MiB ESP formatted FAT32 with 4 KiB clusters has only
        # ~32768 clusters — under the 65525 threshold the cluster-count guess
        # uses to pick FAT16 — so real UEFI firmware reads this fine while
        # today's inference misreads it as FAT16 and finds no bootloader.
        fat32_small_esp = os.path.join(tmp, "esp-fat32-small.img")
        _build_esp_image(fat32_small_esp, with_bootloader=True,
                         fat32_small_clusters=True)
        fat32_small = os.path.join(tmp, "fat32-small-clusters.img")
        _make_disk(fat32_small, fat32_small_esp, root_is_luks1=True)
        cases.append(("a FAT32 ESP with few clusters is BOOTABLE "
                      "(cluster-count inference misreads it as FAT16)",
                      fat32_small, 0, BOOT_BOOTABLE, ENC_ENCRYPTED, None))

        # task.md item 5, defect 2: boot and encryption are two different
        # questions. A disk with a real bootloader but no LUKS container at
        # all boots fine — it is a policy violation, not a boot failure — and
        # must not be collapsed into the same NOT BOOTABLE verdict as "the
        # firmware finds nothing to run".
        # Named with an _img suffix so it does not shadow the module-level
        # unencrypted() reporter defined above. It did, and while nothing in
        # selftest() called that function today, any future call added below
        # this line would have raised "'str' object is not callable".
        unencrypted_img = os.path.join(tmp, "unencrypted-root.img")
        _make_disk(unencrypted_img, good_esp, root_is_luks1=None,
                  root_type_guid=LINUX_FS_GUID)
        cases.append(("a bootable but unencrypted disk is BOOTABLE, "
                      "not NOT BOOTABLE", unencrypted_img, 3,
                      BOOT_BOOTABLE, ENC_UNENCRYPTED, None))

        # A structural FAT32 whose BPB_RootEntCnt is non-zero. Out of spec, but
        # firmware reads it, and so did the original cluster-count code. Two
        # earlier shapes of this fix got it wrong: requiring RootEntCnt==0 to
        # call it FAT32 raised and surfaced as NOT BOOTABLE, and honouring
        # RootEntCnt for a FAT32's root_dir_sectors shifted data_start by 32
        # sectors so the loader was never found. This case is what makes either
        # mistake go red instead of staying green.
        bogus_rec_esp = os.path.join(tmp, "esp-fat32-bogus-rootent.img")
        _build_esp_image(bogus_rec_esp, with_bootloader=True,
                         fat32_small_clusters=True, bogus_root_ent_count=512)
        bogus_rec = os.path.join(tmp, "fat32-bogus-rootent.img")
        _make_disk(bogus_rec, bogus_rec_esp, root_is_luks1=True)
        cases.append(("a FAT32 ESP with a non-zero RootEntCnt is BOOTABLE "
                      "(FAT32 has no fixed root region; firmware ignores it)",
                      bogus_rec, 0, BOOT_BOOTABLE, ENC_ENCRYPTED, None))

        # task.md item 6, case A: a disk with a valid MBR signature but no GPT
        # header at all. parse_gpt() raises ValueError and inspect() hits
        # `return 1` at the "no usable GPT" early return — reachable by no
        # other case here, and today it prints no verdict banner either. This
        # is the ":401" call site, so its reason is ENC_UNKNOWN_WHY_NO_GPT.
        no_gpt = os.path.join(tmp, "no-gpt.img")
        with open(no_gpt, "wb") as fh:
            fh.truncate(TOTAL_SECTORS * SECTOR)
            fh.seek(510)
            fh.write(b"\x55\xaa")
        cases.append(("an MBR signature with no GPT header is NOT bootable",
                      no_gpt, 1, BOOT_NOT_BOOTABLE, ENC_UNKNOWN,
                      ENC_UNKNOWN_WHY_NO_GPT))

        # task.md item 6, case B: a GPT whose only partition is the LUKS root —
        # no partition anywhere carries the ESP type GUID. `esps` comes back
        # empty and inspect() hits the "no EFI System Partition" early return,
        # the fourth and last early-return site, reachable by no other case.
        # This is the ":428" call site, so its reason is ENC_UNKNOWN_WHY_NO_ESP
        # — distinct from NO_GPT above even though the GPT itself parsed fine
        # here; what's missing is an ESP-type partition, not the table itself.
        no_esp = os.path.join(tmp, "no-esp.img")
        _make_disk(no_esp, None, root_is_luks1=True, include_esp=False)
        cases.append(("a GPT with no ESP-type partition is NOT bootable",
                      no_esp, 1, BOOT_NOT_BOOTABLE, ENC_UNKNOWN,
                      ENC_UNKNOWN_WHY_NO_ESP))

        for (label, path, expected_exit, expected_boot_prefix, expected_enc_prefix,
             expected_enc_reason) in cases:
            print(f"\n--- selftest: {label} ---")
            problems = []

            # task.md item 7c: inspect() raising (rather than returning) must
            # be recorded as a FAILED case, never let the whole suite abort
            # before printing its summary, and never be mistaken for a verdict
            # about the disk. _verdict() re-prints whatever it had captured
            # before re-raising, so the diagnostics the disk produced before
            # the crash are not lost just because this except: block catches
            # the exception here.
            try:
                actual_exit, output = _verdict(path)
            except Exception as exc:
                traceback.print_exc()
                problems.append(f"inspect() raised {type(exc).__name__}: {exc}")
                results.append((label, problems))
                continue

            if actual_exit != expected_exit:
                problems.append(f"expected exit {expected_exit}, got {actual_exit}")

            boot_lines = _banner_lines(output, (BOOT_BOOTABLE, BOOT_NOT_BOOTABLE))
            if len(boot_lines) != 1:
                problems.append(
                    f"expected exactly one boot verdict line, found "
                    f"{len(boot_lines)}: {boot_lines!r}")
            elif not boot_lines[0].startswith(expected_boot_prefix):
                problems.append(
                    f"expected boot verdict to start with {expected_boot_prefix!r}, "
                    f"got {boot_lines[0]!r}")

            enc_lines = _banner_lines(output, (ENC_ENCRYPTED, ENC_UNENCRYPTED, ENC_UNKNOWN))
            if len(enc_lines) != 1:
                problems.append(
                    f"expected exactly one encryption verdict line, found "
                    f"{len(enc_lines)}: {enc_lines!r}")
            elif not enc_lines[0].startswith(expected_enc_prefix):
                problems.append(
                    f"expected encryption verdict to start with "
                    f"{expected_enc_prefix!r}, got {enc_lines[0]!r}")
            elif expected_enc_reason is not None and expected_enc_reason not in enc_lines[0]:
                # task.md item 7a: the selftest must assert the SITE-TRUE
                # reason text, not just the shared ENC_UNKNOWN: prefix, or a
                # future regression back to one shared (and partly false)
                # reason for all four call sites would revert silently.
                problems.append(
                    f"expected encryption verdict to contain reason "
                    f"{expected_enc_reason!r}, got {enc_lines[0]!r}")

            results.append((label, problems))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 60)
    print("Self-test summary")
    print("=" * 60)
    failed = 0
    for label, problems in results:
        if not problems:
            print(f"✓ {label}")
        else:
            print(f"✗ {label} ({'; '.join(problems)})")
            failed += 1
    print("=" * 60)
    if failed:
        print(f"SELFTEST FAILED: {failed}/{len(results)} case(s) disagreed")
        return 1
    print(f"SELFTEST PASSED: {len(results)}/{len(results)} verdicts correct")
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="Verify an installed NubiferOS disk is bootable")
    ap.add_argument("disk", nargs="?", help="raw image, block device, or qcow2")
    ap.add_argument("--bootloader-id", default="nubiferos",
                    help="efiBootloaderId from bootloader.conf (default: nubiferos)")
    ap.add_argument("--selftest", action="store_true",
                    help="check this script against synthetic disks of known verdict")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not args.disk:
        ap.error("a disk is required (or pass --selftest)")

    if not os.path.exists(args.disk):
        print(f"ERROR: no such disk: {args.disk}", file=sys.stderr)
        return 2

    cleanup = []
    try:
        path = to_raw(args.disk, cleanup)
        with open(path, "rb") as fh:
            return inspect(fh, args.bootloader_id)
    except (EOFError, ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        for d in cleanup:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
