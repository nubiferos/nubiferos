# Task: the installed system's GRUB hunts for live-ISO paths on every boot

Pipeline: `code`. Small, self-contained, and purely cosmetic — but it is the
first thing a user sees after installing.

## The evidence

Booting a freshly installed 0.1.9 disk in QEMU/OVMF, with no ISO attached:

    BdsDxe: loading Boot0009 "nubiferos" from HD(1,GPT,...)/EFI\nubiferos\shimx64.efi
    BdsDxe: starting Boot0009 "nubiferos" ...
    Welcome to GRUB!

    error: no such device: /.disk/info.
    error: no such device: /.disk/mini-info.
    Attempting to decrypt master key...
    Enter passphrase for hd0,gpt2 (ec0234bded3e4d18be0f109def0afe36):

The boot is otherwise perfect — firmware finds the NVRAM entry, loads shim,
GRUB starts, and GRUB reads the LUKS1 header to prompt for the passphrase.

## Why it matters

Two red `error:` lines are the first thing a user sees on every single boot of
a security-focused distro, immediately above a password prompt. That is a bad
place to train people to ignore errors — the one prompt where they should be
paying attention is the one we have taught them has errors above it.

It also signals that something live-medium-specific survived into the installed
system's GRUB configuration.

## Where to look

`/.disk/info` and `/.disk/mini-info` are Debian LIVE MEDIA markers. Nothing in
this repo greps for them (checked across scripts/, build/, configs/,
installer/), so they are coming from generated config rather than ours:

- `os-prober` is in `installer/calamares/modules/packages.conf` and runs at
  `grub-mkconfig` time. It probes removable media and can emit `search`
  commands for the install medium.
- Calamares' `bootloader` module runs `grub-mkconfig` inside the target while
  the ISO is still attached, so whatever it detects then gets baked in.

Reproduce without a full install by reading the installed `/boot/grub/grub.cfg`
for `.disk` or for `search` lines referencing the ISO's UUID.

## Out of scope

The boot itself. It works — do not "fix" anything on the path that currently
succeeds.

## Done when

A freshly installed disk boots to the LUKS prompt with no `error:` lines above
it, proven by the boot test (`/var/tmp/nubiferos-vm/bootdisk.sh` pattern, or
whatever it becomes in `testing/`).
