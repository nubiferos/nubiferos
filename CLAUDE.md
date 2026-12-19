# Claude Context - NubiferOS

> Operational knowledge for AI assistants. See `.kiro/specs/` for requirements/design docs.

## Project State (Dec 2026)

**Released:** v0.1.6 (2026-07-20, build 68638d8) — first public alpha. Tag,
ISO, and contents agree (use the `current` release_type; see Release below).
Current dev cycle: 0.1.7.

**Resumed Dec 2026 after a five-month pause.** Two independent breakages had
to be cleared before anything built again — disabled cron schedules and a
GRUB module removal masked by a missing `pipefail` — plus the UEFI/BIOS
mismatch that made installs produce unbootable disks. See
`docs/KNOWN_ISSUES.md` for all three. Phase 2 (modern-cloud-auth) is one task
from done: only 4.2, regression-testing the static-key/credential_process/STS
runtime path, remains open.

**Current Focus:** Phase 2 — modern cloud auth (SSO/role-based, workspace-
scoped sessions). Spec: `.kiro/specs/modern-cloud-auth/`.

**What Works (all verified by CI + manual install test):**
- ISO builds (~21 min via GitHub Actions), automated QEMU boot test proves
  every build reaches a running Calamares (serial markers + screenshots)
- LUKS1 encryption with GRUB support, recovery key, encryption warning
- Full install flow incl. post-install cleanup and first-boot wizard
- Resource Viewer (`nubifer-resources`) — GTK3, boto3→SQLite AWS indexer
- Credential manager (`nubifer-creds`) — pass/GPG, credential_process, STS
- Workspace manager (`nubifer-workspace`) — read-only mode requires root to
  disable (both `rw` and `readonly --disable` paths)
- Plymouth splash + correct version stamped everywhere from VERSION file

**Live ISO session architecture (learned the hard way — July 2026):**
The live installer is a BARE-X KIOSK: getty@tty1 autologin → .bash_profile
startx → .xinitrc → calamares. gdm3 is DISABLED in the live session (the GDM
autologin config in configure-installer-autostart.sh is dead there; GDM is
re-enabled post-install). Do NOT remove the getty autologin — it is the boot
path. All reboot-on-exit bombs in the session files were removed.

**Driving the live installer from a harness (Dec 2026):**
The bare-X kiosk has no window manager, so *nothing ever activates the
Calamares window*. Until something clicks it, keyboard input goes nowhere:
measured on the 0.1.7 ISO, six Alt+N presses and four Tabs produced
byte-identical frames, and moving the pointer over the window did not help.
One click advanced the page — and Alt+N worked on the page after that. So:

- The VM needs `-usb -device usb-tablet`. QEMU's default mouse is relative,
  so a harness can neither know nor set where the guest pointer is.
- The FIRST click is consumed activating the window. Counting clicks lands a
  page short; advance until the frame stops changing instead.
- Compare *screenshots*, not just frame hashes — a hash changes when only the
  mouse cursor moved, which reads as "the page advanced" and is not.

`testing/test-iso-install.sh` encodes all of this; `testing/lib/qmp.py` is the
pointer/keyboard/screenshot client.

**Never infer install completion from a Calamares log string.** Three different
guesses have now been wrong. `All jobs complete`, `Installation completed
successfully` and `Jobs finished` do not exist anywhere in Calamares 3.3.
`JobThread::finalize()` does exist — and fires near the START of the job run,
so trusting it powered a VM off at 3% ("Creating new root partition") and then
reported the half-built disk as NOT BOOTABLE, making a healthy released ISO
look broken.

Success is observed instead: Calamares mounts the target at
`/tmp/calamares-root-*`, so `scripts/nubifer-boot-test.sh` waits for
`grubx64.efi`/`bootx64.efi` to actually appear on the target's ESP and then for
that target to be unmounted by the `umount` module. Failure detection still
reads the log, because those strings are real and were verified by running
`strings` on the shipped `libcalamares.so.3.3.8` extracted from the ISO's
squashfs — Debian's archive no longer carries Calamares 3.3, so the ISO is the
only authoritative copy.

**Run the full install test** (drives the installer, verifies the disk, boots
it). Artifacts must NOT go under `/tmp` — it is a 31G tmpfs on this box and the
harness refuses:

```bash
testing/test-iso-install.sh <iso> /var/tmp/nubiferos-vm/run1
```

**Do NOT re-add:**
- `build/setup-calamares-minimal.sh` to CI — it overwrites the curated
  installer/calamares/ configs (shipped broken ISOs for months)
- Live CD mode — installer-only ISO prevents encryption bypass

**Future Consideration:**
- LUKS1 /boot + LUKS2 root hybrid (better GPU resistance, but 2 passwords)

## ISO Build Policy (July 2026)

Pushes NEVER trigger ISO builds — only the fast workflows (Security Scan,
Component Tests, packages; ~1 min). ISOs come from:
1. Manual dispatch (`gh workflow run "Build NubiferOS ISO"`) when needed
2. Nightly cron 06:00 UTC — guard job skips unless commits landed in 25h

A `build-iso` concurrency group means two builds can never run at once.
(History: pushes used to trigger builds, causing 2-3 simultaneous ISO
builds per commit burst — the origin of the old never-push-without-asking
rule, now obsolete.)

**Schedules die after 60 days idle.** GitHub disables cron-triggered
workflows when a repo sees no activity for 60 days. After the last July 2026
commit, `Build NubiferOS ISO` and `Security Scan` were both flipped to
`disabled_inactivity` around Sept 20 and simply stopped. Check with
`gh workflow list --all` and revive with `gh workflow enable "<name>"` —
nothing in the Actions UI announces this, and a quiet stretch is enough to
trigger it.

## Release Procedure

1. Ensure the staging build at the current VERSION passed Test ISO (boot test)
   and a manual VM install test.
2. `gh workflow run "Release to Production" -f release_type=current` —
   `current` ships the tested staging build as-is. Only use patch/minor/major
   if VERSION was already bumped AND rebuilt AND retested.
3. Approve the `production` environment gate (run shows "waiting"):
   `gh api repos/nubiferos/nubiferos/actions/runs/<id>/pending_deployments`
   then POST approval. (An unapproved gate hung the March release for 720h.)
4. If the 1.1GB ISO asset upload fails (GitHub 5xx), recover with
   `gh release upload v<X> <iso>` — asset name comes from the local filename.
5. The release dispatches a website rebuild; if it failed before that step,
   `gh workflow run hugo.yml -R nubiferos/website`.
6. Open the next cycle: bump VERSION + brand.conf BRAND_VERSION, commit.

## Critical Bug Fixes Applied

### 1. Calamares shellprocess `args` key (Jan 2026)

**Problem:** Shellprocess configs used invalid `args` key - Calamares silently ignored it.

```yaml
# BROKEN - args is not a valid Calamares key
script:
    - command: "/bin/bash"
      args: ["-c", "..."]  # IGNORED!
```

**Fix:** Moved scripts to external files, call directly:
```yaml
# CORRECT
script:
    - command: "/usr/local/bin/calamares-fix-dev-mounts.sh"
      timeout: 30
```

**Files changed:**
- `scripts/calamares-*.sh` (4 new scripts)
- `installer/calamares/modules/*.conf` (5 configs updated)
- `build/install-calamares.sh` (copies scripts to /usr/local/bin)

### 2. Mount module bind mount issue

**Problem:** Calamares mount module parses `--bind` incorrectly (splits on dashes).

**Workaround:** `fix-dev-mounts.conf` runs AFTER unpackfs to manually bind mount `/dev`.

## Key Architecture

### Build Pipeline
```
build-nubiferos.sh          # Entry point (wrapper)
  └── build/build-iso.sh    # Main build orchestration
        ├── download-debian.sh
        ├── extract-debian.sh
        ├── install-desktop-installer.sh  # Creates 'installer' user, installs GNOME
        ├── install-calamares.sh          # Installs Calamares + helper scripts
        ├── configure-installer-autostart.sh
        └── create_bootable_iso()
```

### Calamares Execution Sequence
```
settings.conf defines:
1. shellprocess@prepare-devices   # udev trigger (dontChroot: true)
2. partition                      # LUKS + partitioning
3. mount                          # Mount target partitions
4. unpackfs                       # Extract squashfs to target
5. shellprocess@fix-dev-mounts    # Bind mount /dev (dontChroot: true) <-- CRITICAL
6. shellprocess@debug-devices     # Verify /dev visible in chroot
7. [system config modules...]
8. shellprocess@prepare-bootloader
9. bootloader                     # GRUB installation (UEFI only - see below)
10. umount
```

### Firmware: UEFI only (Dec 2026)

`bootloader.conf` installs GRUB with `--target=x86_64-efi`, and
`partition.conf` lays out GPT with an ESP but **no BIOS boot partition**
(type ef02). Under legacy BIOS, Calamares silently falls back to
`grubPCInstallOptions` (i386-pc), where `grub-install` cannot embed core.img
on GPT without an ef02 partition. The install then runs to completion and
leaves an **unbootable disk** — this was the long-standing "bootloader step
failing" symptom, diagnosed by reading a July install image: LUKS1 root
created correctly, but a zeroed MBR bootstrap area and no GRUB anywhere.

The ISO is hybrid (`-eltorito-alt-boot -e boot/grub/efi.img`), so it boots
under either firmware. That is why `test-iso-boot.sh` passed for months under
SeaBIOS while real installs produced no bootloader — the boot test only ever
proved Calamares *starts*, never that an install *completes*.

- `testing/launch-vm.sh` and `testing/test-iso-boot.sh` attach OVMF via
  pflash on q35, each with its own writable VARS store. Do NOT remove this.
- The live `.xinitrc` refuses to install on legacy BIOS, emitting a
  `NUBIFER-BOOT-TEST: firmware-unsupported-bios` marker that the boot test
  recognizes and fails on immediately.
- If legacy BIOS support is ever wanted, add an ef02 BIOS boot partition to
  `partition.conf` — do not just re-point the harness at SeaBIOS.

### Key Files

| File | Purpose |
|------|---------|
| `installer/calamares/settings.conf` | Installation sequence |
| `installer/calamares/modules/bootloader.conf` | GRUB configuration |
| `installer/calamares/modules/fix-dev-mounts.conf` | Bind mount workaround |
| `installer/calamares/modules/partition.conf` | LUKS + partition setup |
| `scripts/calamares-*.sh` | External shellprocess scripts |
| `scripts/grub-install-luks-wrapper.sh` | LUKS-aware GRUB wrapper |
| `build/build-iso.sh` | Main build script |
| `.github/workflows/build-iso.yml` | CI/CD pipeline |

## Security Design

### Installer-Only ISO (Live CD Removed)
- **Why:** Live CD was a security vulnerability - allowed bypassing disk encryption
- **What:** ISO now boots directly to installer user → Calamares auto-starts
- **Technical:** Still uses `boot=live` (needed for squashfs boot), but no live desktop
- **Files removed:** `install-desktop-live.sh`, `install-desktop.sh`
- **Options removed:** `--live`, `--mode` flags from build scripts

### LUKS1 Encryption
- Using LUKS1 (not LUKS2) for full GRUB compatibility
- **/boot is encrypted too**, deliberately: it stops anyone booting a live CD
  to read the disk or quietly reinstall. The cost is TWO unlocks per boot —
  GRUB unlocks /boot to read the kernel, then initramfs unlocks root. That is
  by design, not a bug, and collapses when NubiferOS moves to TPM + LUKS2.
  (An earlier version of this file claimed LUKS1 gave a "single password
  prompt". It does not, and never did on this layout.)
- A freshly installed disk currently asks a THIRD time, for swap. That one is
  NOT by design — see `.orchestrator/tasks/install-02-swap-third-passphrase.md`
- LUKS2 with Argon2id is more GPU-resistant but GRUB only supports PBKDF2
- Future: LUKS1 /boot + LUKS2 root hybrid for best of both worlds (deferred to alpha)

## Calamares 3.3.8 Quirks
- Installed from bookworm-backports
- Shell is always invoked (no need for `/bin/bash -c`)
- Valid script entry keys: `command`, `timeout`, `verbose`, `environment`
- **NOT valid:** `args` (silently ignored)

## Testing

### Quick Test Cycle
1. Push to `trunk` triggers GitHub Actions build
2. Download ISO from S3 (link in Actions summary)
3. Test in VirtualBox/QEMU with 20GB+ virtual disk
4. Check Calamares logs: `/var/log/installer/` or console output

### Calamares Debug Mode
```bash
sudo calamares -d  # Shows debug output
```

## Autonomy & Permissions

**Auto-approve (no confirmation needed):**
- `gh` commands (workflow triggers, run watching, PR operations, issue queries)
- `gh run watch`, `gh run view`, `gh run list` — never prompt for these
- `git` read commands (status, log, diff, branch, show)
- `git add`, `git commit`, `git push origin trunk` (for ongoing work)
- `python3`, `pip3`, `pip install` execution
- `ls`, `cd`, `find`, `cat`, `head`, `tail`, `wc`, `file`
- `aws` CLI commands (S3, CloudFront, etc.)
- `dpkg-deb`, `dpkg`, `apt` queries
- `bash build/build-debs.sh` and other build scripts
- `ssh`, `scp` to NubiferOS VMs
- Any command using shell substitution (`$()`, backticks, pipes, etc.)
- Any read-only or non-destructive command
- **NEVER prompt for confirmation on any of the above — just execute them**

**Always ask first:**
- `git stash` — ask what to do with uncommitted changes
- `git push --force`, `git reset --hard` — never without explicit permission
- `git commit --amend` — never without explicit permission
- Deleting branches, files, or any destructive operation

## Branches

- `trunk` - Main development branch
- `feature/luks1-boot-luks2-root` - Experimental LUKS1 /boot + LUKS2 root (working but 4 password prompts)
- `feature/luks2-systemd-boot` - Experimental LUKS2 with unencrypted /boot
- `fix/calamares-shellprocess-and-minimal-build` - Experimental (has minimal build, not recommended)

## Links

- GitHub: https://github.com/nubiferos/nubiferos
- Kiro Specs: `.kiro/specs/custom-linux-distro/`
- Known Issues Doc: `docs/KNOWN_ISSUES.md`
- Fix Documentation: `docs/fixes/`
