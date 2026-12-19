# Task: swap asks for a third passphrase, and the module to stop it already ships

Pipeline: `code`, then a dispatched build and the install test. Touches the
install path, so it needs a real install to verify — not just a green gate.

## The design (Jesse, 2026-12-19) — not in question here

/boot AND root are both LUKS so nobody can boot a live CD and read the disk or
quietly reinstall. That costs two unlocks by design:

1. GRUB unlocks /boot so it can read the kernel
2. initramfs unlocks root

Both go away when NubiferOS moves to TPM + LUKS2. Do not "fix" either of them.

## What is NOT part of that design

A freshly installed 0.1.9 disk asks a THIRD time, for swap:

    Enter passphrase for hd0,gpt2 (ec0234bd...)          <- GRUB, /boot      [by design]
    Please unlock disk luks-ec0234bd-...                  <- initramfs, root  [by design]
    cryptsetup: luks-ec0234bd-...: set up successfully
    Please unlock disk luks-1d8596df-9eb8-47bb-b0da-e8321648f92d   <- /dev/vda3, SWAP

Observed by booting an installed disk in QEMU/OVMF with no ISO attached.

## Why it happens

`installer/calamares/modules/fstab.conf` sets `crypttabOptions: luks,discard`
— no keyfile — and **neither of the two Calamares modules that exist for this
is in `installer/calamares/settings.conf`**:

- `luksbootkeyfile` — creates a keyfile and adds it to the LUKS header, so
  volumes beyond root unlock without re-prompting
- `luksopenswaphookcfg` — writes the swap hook config that uses it

Both ARE shipped in our ISO; confirmed in the squashfs at
`usr/lib/x86_64-linux-gnu/calamares/modules/`. They are simply not sequenced.

## The wrinkle — read before starting

The sequence has **no `initramfs` or `initramfscfg` module either**. A keyfile
that is never baked into the initramfs will not be found at unlock time, so
adding `luksbootkeyfile` alone will not help and may make things worse. The
standard Calamares order is:

    users
    luksbootkeyfile
    luksopenswaphookcfg
    initramfscfg
    initramfs
    ... bootloader

Adding initramfs regeneration to an install path that currently works is the
risky part of this task, not the keyfile.

## ATTEMPT 1 (2026-12-19) — FAILED, and reverted

Added `luksbootkeyfile`, `initramfscfg` and `initramfs` to the exec sequence
after `packages@nubiferos`. Built, installed and booted the result.

What worked: the install completed, the disk verified BOOTABLE / ENCRYPTED with
both EFI binaries, and the system booted to a GNOME desktop. The three modules
broke nothing.

What did not: swap still asks. Counted on a real boot of the installed disk,
one prompt at a time:

    Please unlock disk luks-a1e0fb68-...:*************
    cryptsetup: luks-a1e0fb68-...: set up successfully      <- root, by design
    Please unlock disk luks-f786c678-...:The /dev/vda3 ...  <- swap, STILL asking

Reverted in 368252c rather than left in place. It changed the install path and
did not do the thing it was added for.

## The most likely reason — test this first next time

**`fstab` runs at sequence position 9; `luksbootkeyfile` ran at ~23.**

The `fstab` module is what writes `/etc/crypttab`. By the time
`luksbootkeyfile` created `/crypto_keyfile.bin`, crypttab had already been
written with no keyfile reference, so nothing ever used the keyfile. The
initramfs then had no reason to carry it, and swap kept prompting.

Next attempt should order `luksbootkeyfile` BEFORE `fstab`, not after
`packages`. Confirm by reading `/etc/crypttab` on an installed disk: the swap
line should name a keyfile, not `none`.

Note the ordering tension to resolve: `luksbootkeyfile` needs the passphrase,
which comes from the `users`/`partition` modules, and `fstab` currently runs
before `users`. Check what Calamares actually requires rather than assuming.

## Done when

An installed disk asks for the passphrase exactly twice — GRUB, then root —
and swap unlocks on its own, proven by booting the installed disk, not by
reading `/etc/crypttab`.
