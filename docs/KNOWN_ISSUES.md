# Known Issues - NubiferOS

This document tracks known bugs, issues, and planned fixes for NubiferOS.

## Status Legend
- 🔴 **CRITICAL** - Blocks installation/boot
- 🟡 **HIGH** - Impacts user experience significantly
- 🟢 **MEDIUM** - Minor inconvenience
- 🔵 **LOW** - Nice to have

---

## Active Issues

### 🟡 HIGH: credential-manager — 575 Statements of Dead Code, and the Shipped Executable Is 52% Covered
**Status**: OPEN
**Priority**: High
**Discovered**: 2026-12-17, first time this component's coverage was measured

**Two findings, and the first one makes the obvious measurement lie.**

**1. Four `src/` files are dead: not packaged, not imported by anything.**

    src/cli.py                 206 statements    0%
    src/credential_service.py  147 statements    0%
    src/dbus_interface.py       96 statements    0%
    src/pass_backend.py        126 statements    0%
                               ---
                               575 statements

`build/build-debs.sh:159-163` packages exactly four things from this component:
`nubifer-creds`, `nubifer-aws-credential-helper`, `src/token_cache.py` and
`src/token_generators/*.py`. None of the four files above is copied. And
`nubifer-creds` imports only the standard library — it imports none of them.

So this is an abandoned parallel implementation (a D-Bus credential service),
exactly the shape of the two uncalled kiosk scripts recorded above and the seven
uncalled `scripts/security/` wrappers. `pass_backend.py` at 0% is the one worth
noticing: it reads as the GPG/pass integration, and it is not the code that runs.

Consequence for anyone measuring: `coverage run --source=src` reports **27%** for
this component, which is a number about dead code. It also EXCLUDES the shipped
executable, because `nubifer-creds` is a top-level script rather than a module
under `src/`.

**2. The shipped executable is 841 statements at 52%.**

Measured over only what ships
(`--include="nubifer-creds,nubifer-aws-credential-helper,src/token_cache.py,src/token_generators/*"`):

    nubifer-creds                  841 statements   52%
    src/token_cache.py             219 statements   79%
    src/token_generators/aws.py    121 statements   63%
    TOTAL                         1183 statements   58%

407 uncovered statements in the credential CLI that ships to installed machines.
`testing/run-gate.sh` runs this component's four unittest suites and they pass,
but passing is not coverage: nearly half of `nubifer-creds` is never executed by
them.

**Why this was invisible**: the gate measures coverage for `components/nubifer-cli`
only (`testing/measure-coverage.sh`). No other component has ever had its coverage
measured, so "4 suites, 167 tests, RESULT: PASS" was the whole picture.

**Next steps, in order of value**: establish whether the four dead files should be
deleted or wired up (a human decision, and `pass_backend.py` deserves a look
before deletion); then raise `nubifer-creds` coverage, which is security-relevant
shipped code. Neither is gateable today — `measure-coverage.sh` is scoped to one
component.

**Also measured, for the record**: `resource-viewer` is at 84% (281 statements).
`context-indicator` and `workspace-manager` have no Python under `src/` at all —
their `--source=src` runs report "No data to report", which is not 0% coverage and
must not be read as such.

---

### 🔵 LOW: `nubifer dashboard` Blames wmctrl When pgrep Is Missing
**Status**: OPEN
**Priority**: Low
**Discovered**: 2026-12-17, while covering `cmd/dashboard.py`

`dashboard.py:46-52` has one `except FileNotFoundError` for three different
binaries and distinguishes them by substring:

    except FileNotFoundError as e:
        if "nubifer-dashboard" in str(e):
            ...  "nubifer-dashboard not found" + apt hint
        else:
            ...  "wmctrl not found (optional, for window focus)"

The `else` arm is reached by a missing **`pgrep`** as well as a missing
`wmctrl`, because the pgrep probe at `:22` is inside the same `try`. So on a
system without `pgrep`, the user is told that `wmctrl` is missing and that it is
"optional" — naming the wrong binary and understating the failure, while the
command exits 1.

Same defect class as a test reporting `rc=127` as an assertion failure: a
diagnostic that misattributes its own cause. Low priority only because `pgrep`
(procps) is present on any practical NubiferOS install.

**Covered, not pinned**:
`tests/test_scan_dashboard_version.py::TestDashboardLaunch::test_missing_pgrep_still_exits_one`
asserts the exit code and that something is reported, and deliberately does NOT
assert the message — a coverage gate cannot fail on a wrong assertion, so
agreeing with the wrong text would make it permanent.

**Fix**: branch on which binary is absent, e.g. catch the pgrep probe separately,
or compare `e.filename` rather than substring-matching `str(e)`.

---

### ✅ RESOLVED: `nubifer config set` Exited 0 When the Save Failed
**Status**: FIXED 2026-12-17
**Priority**: was High
**Discovered**: 2026-12-17, while covering `cmd/config.py`

`_save_config` returns False and prints `✗ Failed to save config: <err>` to
stderr. Every caller then does:

    if _save_config(config):
        typer.echo(f"✓ Set {key} = {config[key]}")

and falls off the end. So on a failed write the user sees an error and the
process **exits 0**. Three sites: `set` (`config.py:112`), `reset <key>` (`:129`),
and the all-keys reset below it.

Why it matters beyond tidiness: `nubifer config set default_region eu-west-1 &&
echo ok` prints `ok` after failing to persist anything, and any script or
provisioning step that checks the exit status believes the setting took. This is
the repo's recurring defect — a failure reported as success — in production code
rather than in a test.

**Reproduced, not reasoned**: point `CONFIG_DIR` beneath a regular file so
`mkdir(parents=True)` raises. `tests/test_config.py::TestSaveFailureIsReportedToTheUser`
exercises all three paths and asserts the error reaches the user and no success
line is printed. It deliberately does **not** assert the exit code: a coverage
gate cannot fail on a wrong assertion, so a test agreeing with `exit 0` would
make the defect permanent.

**Fixed**: `raise typer.Exit(1)` when `_save_config` returns False, at all three
sites (`config.py:114-118, 136-137, 146-147`), with the exit-code assertion added
to those three tests in the same change.

Shown to discriminate, not merely to pass: removing the three `else: raise`
arms turns exactly those 3 tests red (3 failed, 24 passed) and the file restores
byte-identical. Before the fix the same tests passed without asserting the exit
code, which is why the assertion and the fix had to land together.

**Also recorded here, same file**: `config.py:105` (`elif default_type == int`)
and its `ValueError` arm at `:108-110` are **unreachable**. Every key in
`DEFAULT_CONFIG` is `str` or `bool`, so `default_type == int` is never true.
Coverage of `cmd/config.py` is therefore capped below 100% by dead code, and any
test "covering" those lines would have to fake the schema and would be testing
the fake. Either delete the branch or add an int-typed key that needs it.

---

### 🟢 MEDIUM: Two Kiosk Scripts Have Zero Callers, and a Spec Task Says Otherwise
**Status**: OPEN
**Priority**: Medium
**Discovered**: 2026-12-15

**Not a security gap — checked first.** The kiosk hardening does ship. It is
applied by `build/install-desktop-installer.sh`, which `build/build-iso.sh:192`
actually invokes, and which performs the getty autologin
(`--autologin installer`), the X11 `DontVTSwitch` lockdown, and the
`.bash_profile` → `startx` → `.xinitrc` → Calamares chain. `build-iso.sh:207`
says as much: "Lockdown is now handled by install-desktop-installer.sh".

**What is wrong**, in order of how much it will cost somebody:

**1. `.kiro/specs/installer-kiosk-mode/tasks.md` task 5.1 is ticked and is false.**
It reads "Modify `build/build-iso.sh` to use kiosk mode scripts". `build-iso.sh`
does not use them. Its only mention of one is a comment at line 190 — "Kiosk mode
is applied AFTER via configure-kiosk-session.sh" — describing a plan that was
superseded. A ticked box whose implementation is a comment is the same defect
class as the rest of this document.

**2. Both kiosk scripts have zero callers.**

    build/install-kiosk-packages.sh
    build/configure-kiosk-session.sh

Confirmed: every reference to either is a comment or a log line, including
`install-kiosk-packages.sh:286,288` which logs "Next step: Run
configure-kiosk-session.sh" — advice nothing follows. Same shape as the seven
uncalled `scripts/security/` wrappers in the entry above.

**3. `configure-kiosk-session.sh` still contains the reboot-on-exit bombs that
CLAUDE.md records as removed.** CLAUDE.md states "All reboot-on-exit bombs in the
session files were removed." That is true of the path that ships. It is not true
of this script, which generates a `.xinitrc` ending in

    # When Calamares exits (for ANY reason), reboot the system
    sudo systemctl reboot --force

and a `.bash_logout` described as a "fallback reboot mechanism" that tries three
escalating reboot methods. Harmless while the script is dead — and a live hazard
the moment anyone acts on the `build-iso.sh:190` comment inviting them to wire it
up. CLAUDE.md's "Do NOT re-add" list should name this script explicitly.

**Why it is recorded rather than fixed**: deleting dead scripts is not gateable —
no test goes red for their absence or their presence, so
`bash testing/run-gate.sh` cannot see the change either way. The honest options
are a human deleting them with the spec corrected in the same pass, or leaving
them with this entry as the warning.

---

### 🟡 HIGH: "Checks That Cannot Fail" Still Open, Mostly Outside the Gate's Reach
**Status**: OPEN
**Priority**: High
**Discovered**: 2026-12-13 (audit), re-measured 2026-12-14, 2026-12-15

**Why this entry exists**: the 2026-12-13/14 audit of this repo's verification
surface found checks that reported success regardless of input. Most are now
fixed. The ones enumerated below are **not**, and are recorded here rather than
left as a green tick, because an unfixed check that looks covered is the same
defect the audit was about.

**No counts in the headings.** This heading said "Four" and item 4's said "Six";
both were hand-maintained and both went stale — the third time a count in this
file has gone stale, twice inside the very entry that documents staleness (see
the measurement correction at the end). The items are enumerated, not counted.

**Reachability is no longer uniform.** This entry originally said none of these
was reachable by `bash testing/run-gate.sh`. That is no longer true: `c6322d6`
added `tests/security/test_pipeline_integration.sh` to the gate, so task.md
item 9 — the positional-argument defect in its SBOM, vuln-scan and secret-scan
checks — was **inside** the gate's reach, and is now fixed there (see item 4's
secret-scan bullet). The remaining items below are still outside it; read each
item's own *Not gateable* note rather than assuming this framing covers all.

The governing principle for any fix: **"could not determine" must never be
reported as a verdict**, in either direction. A check that cannot fail is worse
than no check; a check that reports a finding it did not make is worse still,
because it spends attention on a defect that does not exist.

**1. `testing/test-install-bootloader.sh` — assertion 3's reason-grep is too broad**

Assertion 3 proves `grub-install --target=i386-pc` fails *because* the GPT
layout has no BIOS boot partition, but matches the reason with
`grep -qiE 'bios boot partition|embed|core\.img|no space'`. Only the first
alternative is specific to the intended cause. `core.img version mismatch` is a
realistic CI failure (the job installs `grub-efi-amd64-bin`, `grub-pc-bin` and
`grub2-common` separately, which can skew); it affects only the i386-pc path, so
assertion 2 still passes and the whole run goes green with assertion 3 asserting
nothing. Fix: narrow to the BIOS-Boot-Partition message, and consider a positive
control (add an ef02 partition, show `grub-install` succeeds, remove it, show it
fails) — without one the assertion means "failed with a message mentioning one of
several things", not "failed because of the missing partition".

*Not gateable:* needs root, loop devices, `cryptsetup`, and both the `x86_64-efi`
and `i386-pc` grub-install platforms; unprivileged it exits 2 as a setup error.
*Verified by hand:* run it under `sudo` and record the output.

**2. `testing/test-install-bootloader.sh` — the config-drift guard cannot detect "parsed nothing"**

`read_opts` ends in `print("\n".join(out))`, which emits a single newline for an
empty list. `mapfile -t` turns that into an array of one empty string, so
`[ "${#EFI_OPTS[@]}" -gt 0 ]` passes having parsed nothing. If
`grubInstallOptions` were renamed or removed, `grub-install ""` would run with no
`--target`, default to the host platform, and plausibly still satisfy assertion 3
— a gate testing nothing from the config it exists to check. Fix is one line
(`if out:` before the print, or guard on `[ -n "${EFI_OPTS[0]}" ]`).

*Not gateable:* same script, same root requirement; the root check at line 78 runs
before the config parsing at line 120, so the parsing cannot be exercised on its
own without changing the script. *Verified by hand:* under `sudo`, rename
`grubInstallOptions` in a scratch copy of `bootloader.conf` and show the guard now
fails.

**3. `configs/security/security-monitor.sh` — a comment states the mechanism incorrectly**

The fix is correct; the comment added alongside it is not. It claims a passing
check leaves `$x` empty "so `[ -n "$x" ]` fails and the && list aborts just the
same". That is false — bash exempts a failing *non-final* command in an `&&` list
from `set -e`. Only the `((n++))`-returns-1-at-zero mechanism is real (see the
resolved security-monitor entry below). The comment contradicts the commit message
two paragraphs away, and a wrong explanation next to right code is how the next
person reintroduces the bug.

*Not gateable, by nature:* no test proves a comment accurate. Also note
`configs/**` is a `publish-packages.yml` trigger path, so editing it ships a
package to installed machines via the six-hourly updater — not a change to make
casually. *Verified by hand:* by a reviewer reading it.

**4. Unverified high-severity findings — reproduce before acting**

Each is a *report*, not a confirmed defect, unless marked otherwise below. Do not
fix on the strength of the report; reproduce first. Bullets that have since been
reproduced say so explicitly, with the observed output as evidence.

- The `tests/security/` property suites may be green while zero property
  assertions execute, and `test_signing_properties.py:140` may turn a genuine
  `sign-iso.sh` failure into a `pytest.skip`.
- `test_vuln_properties.py` may assert its own mock helpers rather than
  `vuln-scan.sh`, including a parametrized test whose body uses neither parameter.
- **CONFIRMED, now FIXED (2026-12-15)** — `tests/security/test_pipeline_integration.sh`
  called `log_pass` on both branches of the secret-scan check. Reproduced before
  fixing: the check invoked `secret-scan.sh` with positional arguments, which that
  script rejects outright, and the suite reported a pass anyway:

  ```
  --- Test 6: Secret Scanning ---
  Unknown option: /tmp/tmp.rasd2tNXDo/test-repo
  ✓ PASS: Secret scanning completes (may have findings)
  ```

  So the check never exercised gitleaks at all, in either direction. Fixed as part
  of task.md item 9 (the same positional-argument defect as the SBOM and vuln-scan
  checks): the call now uses `--path`/`--output`/`--quiet`, the failure branch is a
  real `log_fail`, and the check asserts `secrets.json` exists so it proves the scan
  ran rather than that a script merely exited. Demonstrated by re-injecting the old
  `log_pass`-on-both-branches shape with a failing call: the suite went green at
  exit 0, which is precisely the defect removed.

  **Positive detection now tested too, and it exposed a real wrapper defect
  (2026-12-15, task.md item 10).** Test 6 gained a second fixture — a directory
  holding a bare `export AWS_SECRET_ACCESS_KEY=<opaque literal>`, a plain match for
  this repo's own `aws-credential-export` rule — and asserts `secret-scan.sh` exits
  **exactly** 1 (0, 1 and 2 are three distinct verdicts here, so a script error can
  no longer be mistaken for either answer) with that `RuleID` present in
  `secrets.json`. Asserting the project's own rule ID, rather than merely "some
  finding", is what proves `security/gitleaks.toml` was loaded at all; `useDefault
  = true` means a bundled-rule hit would have proved nothing about this repo's
  config.

  Writing that case turned out not to be a test-only addition. It went red, and the
  cause was production code: **`secret-scan.sh` was scanning git history, not the
  filesystem.** It called `gitleaks detect --source "$SCAN_PATH"`, and in gitleaks
  8.x `detect` is the git-history scanner unless `--no-git` is passed — nothing
  passed it. `detect --help` on the pinned 8.30.1 says so outright: `--no-git`
  means "treat git repo as a regular directory and scan those files". Without it,
  `--source` is not a file-selection root; it only names a repository whose history
  to walk. Observed, not inferred:

  ```
  Scanning: /tmp/<fixture>/dirty-repo
  ✓ No secrets found!            # exit 0, over a file containing a plain match
  ```

  So `--path` silently did not mean what its `--help` says, and **every exit-0
  "clean" verdict this wrapper had ever produced was a statement about zero scanned
  input** rather than about the path the caller named — the clean-repo case above
  included. That is the same "a check that cannot fail" defect class as the
  `log_pass`-on-both-branches bug recorded higher in this bullet, one layer down.

  This is also the `detect` vs `dir` divergence that had never been written down:
  `.github/workflows/security-scan.yml` has always scanned with `gitleaks dir .`
  (the filesystem scanner), so CI and this wrapper were running different scanners
  against the same config, and only the wrapper's half was blind. Fixed by making
  the wrapper scan the way CI already does — `gitleaks dir "$SCAN_PATH"`, the path
  positional rather than `--source`. The CLI (`--path/--config/--output/--baseline/
  --quiet/--json-only/--no-fail`) and the documented 0/1/2 exit contract are
  unchanged, and `--config`/`--baseline-path`/`--report-*`/`--exit-code` are global
  flags that `dir` accepts identically.

  *Demonstrated, not asserted* — two mutations of the fixture, each confirming the
  new check discriminates rather than passing by construction:

  | Mutation | Result |
  |---|---|
  | Credential line blanked | exit 0, no findings → check goes red ("did not detect") |
  | Same secret, path renamed to match `test.*` | exit 0, no findings → red |

  The second is a positive control for the allowlist, and worth keeping in mind
  before writing any future fixture: `[allowlist].paths` entries are **unanchored
  regexes matched against the path gitleaks reports, which outside a repo is
  absolute** (`File` came back as `/tmp/<fixture>/dirty-repo/leaked-creds.sh`). So
  `test.*`, `example.*`, `mock.*`, `fixture.*`, `.*\.md$` and `.*\.txt$` will
  swallow a planted secret anywhere in the path, which is why the dirty fixture's
  directory and filename avoid all of those while the clean one is still free to be
  called `test-repo`. The fix for a fixture that will not fire is to rename the
  fixture — **never** to loosen the allowlist, which would weaken real detection.
- `testing/verify-iso-contents.sh` — **latent, not active; the original "may print
  PASS having compared zero files" overstated it.** `CHECKED` is incremented and
  echoed but never compared against zero, so a future layout change that matched no
  files would print PASS over an empty comparison. Measured against the real v0.1.6
  ISO on 2026-12-15, however, it reported `Checked 11 file(s).` and an **earned**
  PASS — it does not lie today. The missing guard is still worth adding (`CHECKED
  -eq 0` must fail, and an unparseable `MAP` must exit 2), but it is a guard against
  a future regression, not a check that currently reports a finding it did not make.
  Overstating a finding is the same class of error as understating one, which is why
  this is corrected here. *That work needs a real ISO, which cannot exist in a `code`
  worktree (`output/` is gitignored), so it belongs to `verify_iso --in-place`, per
  task.md item 8 — not to a `code` run.*
- `build-iso.yml` computes `VULN_CRITICAL`/`VULN_HIGH` and nothing reads them
  (confirmed: those names appear on exactly two lines, both writes), and the step
  is `continue-on-error` with `grype ... || true`.
- Seven gating scripts in `scripts/security/` have zero callers (confirmed), so
  `build-iso.yml` calls bare `syft`/`grype` with `|| true` instead of the wrappers
  that would gate.

*Not gateable:* this is reproduction work, not a change with a failing test in
front of it. The property suites need pytest+hypothesis, which PEP 668 blocks on
this host. *Verified by hand:* the workflow and caller findings are static facts
confirmable by grep; the suite findings need the suites actually run.

**Measurement correction (2026-12-14), recorded because the number was quoted
widely**: the review that opened the verdict-banner defect reported
`grep -cE "^BOOTABLE:|^NOT BOOTABLE"` over `testing/run-gate.sh` output as **6**
across 9 selftest cases, i.e. "three disks produce no verdict line whatsoever".
Re-measured at commit `6b9ed58`, it was **7 of 9**, and **two** disks printed
nothing — the LUKS-carrying-the-ESP-GUID case and the unpartitioned-disk case.
The reviewer's 6 was taken before `121e893` added the ninth case (so 6/8). The
defect was real and is now fixed (all four early returns print both verdict
lines; the selftest asserts exactly one of each per case, 11/11); only the count
was stale. Noted so nobody re-derives a third silent case that never existed.

**Related**: `.orchestrator/task.md` items 1-4, and the resolved Security Scan
and security-monitor entries below.

---

### 🟡 HIGH: Install Completion Is Still Unverified by CI
**Status**: OPEN
**Priority**: High
**Discovered**: 2026-12-13

**Current State**: The CI boot test proves the ISO boots and Calamares
starts. Nothing verifies that an installation *finishes* and yields a
bootable system. That gap concealed a real defect for months (see the
resolved bootloader entry below): every nightly run was green while real
installs produced disks with no bootloader.

**Desired State**: An unattended install in CI that asserts the installed
disk boots — at minimum a GRUB EFI binary present on the ESP and a
successful second boot into the installed system.

**Partial mitigation (2026-12-13)**: two checks now exist, neither of which
needs a human.
- `testing/test-install-bootloader.sh` (Component Tests, every push) builds
  the declared layout and proves the EFI option set lands a bootloader while
  the BIOS set cannot.
- `testing/verify-installed-disk.py` inspects a finished disk read-only and
  answers two questions separately: would it boot (ESP present and really FAT,
  with a GRUB EFI binary on it), and is it encrypted (LUKS1 root — GRUB cannot
  read LUKS2, so a LUKS2 root is a BOOT failure, not a policy one). Run it
  after any manual install:
  `testing/verify-installed-disk.py ~/.cache/nubiferos-iso/NubiferOS-Test.qcow2`.
  It reproduces the July 2026 diagnosis in seconds and self-tests in CI.

  **Exit codes, because 3 will surprise you** (2026-12-14):

  | code | meaning |
  |---|---|
  | 0 | bootable **and** encrypted |
  | 1 | NOT bootable |
  | 2 | setup error — missing prerequisite or unreadable disk, never a verdict |
  | 3 | **bootable but NOT encrypted** — it boots; it violates NubiferOS policy |

  Until 2026-12-14 the tool collapsed these: an unencrypted disk that boots
  perfectly well was reported NOT BOOTABLE, a false answer to the question the
  tool says it answers. If you ran it before that date and got NOT BOOTABLE on
  a disk you believed was fine, re-run it — the honest answer may be 3.

**The middle now exists (2026-12-19)**: `testing/test-iso-install.sh` drives
Calamares unattended over QMP and runs three stages — the install itself, then
`verify-installed-disk.py` on the result, then booting that disk with no
install medium attached. All three have passed against real ISOs:

    ✓ bootloader present: EFI/BOOT/BOOTX64.EFI
    ✓ bootloader present: EFI/NUBIFE~1/GRUBX64.EFI
    ✓ partition 2 is LUKS1 (22.2GiB) — GRUB can read it
    BOOTABLE / ENCRYPTED

and, booting that disk:

    BdsDxe: starting Boot0009 "nubiferos" .../EFI\nubiferos\shimx64.efi
    Welcome to GRUB!
    Enter passphrase for hd0,gpt2 (...)        Slot 0 opened

Stage 3 asserts the passphrase PROMPT on the serial console rather than "some
frame rendered" — a prompt proves the firmware handed off, GRUB ran, and GRUB
could read the LUKS1 header, which is the whole reason this project uses LUKS1
over LUKS2 and was never tested before.

**Still open until it gates.** The step exists in Test ISO behind an
`install_test` dispatch input, so it does not yet block a release. Promoting it
is one `if:` removal, deliberately not done until a build proves the guest's
install markers fire unattended — gating releases on a signal that silently
never fires would be worse than no gate at all. Three wrong signals have
already been tried and corrected (a guessed log string, a guessed mount path,
and waiting for a root unmount that never happens).

**Related**: issue #12, and the firmware policy in CLAUDE.md.

---

### ✅ RESOLVED: Installs Completed With No Bootloader (UEFI/BIOS mismatch)
**Status**: FIXED
**Fixed**: 2026-12-13
**Commit**: d45290b

**Issue**: Installs ran to completion and left an unbootable disk. Reading a
July 2026 install image showed the LUKS1 root created correctly
(aes-xts-plain64, sha256) but GPT with a zeroed MBR bootstrap area, no BIOS
boot partition, no FAT ESP, and no GRUB in the first 1MB — GRUB was never
installed.

**Cause**: `bootloader.conf` is EFI-first (`--target=x86_64-efi`) and
`partition.conf` declares no ef02 BIOS boot partition, but both
`testing/launch-vm.sh` and `testing/test-iso-boot.sh` booted SeaBIOS. Calamares
took its i386-pc fallback, where `grub-install` cannot embed core.img on GPT
without an ef02 partition. The hybrid ISO boots under either firmware, which
is why the boot test never caught it.

**Fix**: Both harnesses attach OVMF via pflash on q35; CI installs the `ovmf`
package; the live `.xinitrc` refuses a legacy-BIOS install with an explanation
rather than producing an unbootable disk. NubiferOS is UEFI-only.

---

### ✅ RESOLVED: ISO Builds Failed Silently for Five Months
**Status**: FIXED
**Fixed**: 2026-12-13
**Commit**: 6bb2d40

**Issue**: No ISO built between 2026-07-22 and 2026-12-13.

**Causes**: Two, compounding.
1. `efi_uga` was removed from GRUB upstream; the hardcoded module list in
   `build-iso.sh` still requested it, so `grub-mkstandalone` failed once the
   runner image picked up a newer `grub-efi-amd64-bin`.
2. The CI build step piped through `tee` without `pipefail`, so the step
   reported tee's exit status. The build failed, the step passed, and the job
   only tripped later on "No ISO found!" with nothing naming the cause.

Compounding both: GitHub disabled the nightly `Build NubiferOS ISO` and
`Security Scan` schedules for repository inactivity after 60 days, so between
September and December no build was even attempted.

**Fix**: `grub_available_modules()` filters the requested module list to what
the installed grub ships and warns about the rest; `BOOTX64.EFI` is asserted
non-empty; `set -o pipefail` added to the build step. Re-enable disabled
schedules with `gh workflow enable`.

---

### ✅ RESOLVED: Security Monitor Went Silent Exactly When Something Was Wrong
**Status**: FIXED
**Fixed**: 2026-12-13
**Commit**: 3466dcf

**Issue**: `nubifer-security-monitor.service` (shipped in nubifer-security)
produced no status at all whenever it detected an issue. The dashboard and GUI
warning read empty counts, so a machine with LUKS disabled or no TPM looked
indistinguishable from a healthy one.

**Cause**: `generate_report()` counted with `[ -n "$x" ] && ((n++))` under
`set -e`. `((n++))` returns status 1 when `n` is 0, so the first issue ever
counted failed the `&&` list and aborted the function — before it wrote
CRITICAL_ISSUES and WARNINGS to the status file. The monitor therefore worked
only while there was nothing to report.

Reproduced both directions with stubbed checks: on trunk, one warning gives
rc=1 and an empty status file; after the fix, rc=0 and all three lines written.
(A first attempt to reproduce it wrongly called the function as
`generate_report || true`, which suppresses `set -e` for the whole function
body and hid the very bug under test.)

A second defect in the same function: the secure-boot test used
`[ "$sb_warn" != *"ℹ️"* ]`, a literal string comparison inside `[ ]` rather
than a glob match, so informational secure-boot output was counted as a
warning. Fixed with `[[ ]]`.

**Why it went unnoticed**: shellcheck would have caught the glob comparison,
but the Security Scan workflow could not fail — see below.

---

### ✅ RESOLVED: Security Scan Could Not Fail
**Status**: FIXED
**Fixed**: 2026-12-13
**Commit**: 3466dcf

**Issue**: Every step in `security-scan.yml` was incapable of failing, so a
green Security Scan meant nothing.

- gitleaks had `continue-on-error: true` — a leaked secret could not fail it.
- The shellcheck step counted with `((WARNINGS++))` inside a
  `find | while read` subshell, discarding every increment, and nothing
  examined the count regardless.
- The credential-pattern step computed `FOUND=1` and never used it.

**Fix**: gitleaks is authoritative (it had been concluding success anyway);
shellcheck fails on error-severity findings; the credential check exits
non-zero on a match. Two credential patterns had to be corrected first —
one matched boto3 keyword arguments bound to variables, and one matched the
workflow's own pattern list.

**Related**: making shellcheck authoritative surfaced four real bugs, listed in
commit 3466dcf — including the security monitor above.

---

### 🟢 LOW: Legacy v1.x Git Tags
**Status**: KNOWN
**Priority**: Low (cosmetic, no functional impact)
**Discovered**: 2026-03-09

**Current State**: Old git tags `v1.0.0`, `v1.0.1`, `v1.0.2` exist from before the versioning reset. The project is now on `0.x.x` (alpha) versioning. The `release.yml` workflow filters these out by only matching `v0.*` tags.

**Resolution**: Tags can be deleted once alpha is stable, or left as historical artifacts. They don't affect anything.

---

### 🟡 MEDIUM: Automated Installation Testing Needed
**Status**: PLANNED  
**Priority**: After Phase 1 complete  
**Discovered**: 2026-01-15

**Current State**:
- Manual testing of installation in QEMU
- No automated post-installation smoke tests
- No verification that installed system boots
- No testing of core features after install

**Desired State**:
- Automated unattended Calamares installation
- Post-install smoke tests (network, sudo, CLI tools)
- Verify installed system boots successfully
- Test core NubiferOS features work

**Blocked By**:
- Phase 1 must complete first (basic installer working)
- Need unattended Calamares configuration
- Need SSH/serial console access to installed system

**Implementation Plan**:
1. Create unattended Calamares config
2. Extend pytest suite with installation tests
3. Add post-install smoke test script
4. Integrate into GitHub Actions workflow

**Estimated Effort**: 6-8 hours

**Related Files**:
- `testing/test-iso-pytest.py` - Existing test suite
- `.github/workflows/build-iso.yml` - CI workflow
- Future: `scripts/smoke-test.sh`
- Future: `installer/calamares/unattended.conf`

**Next Steps**:
1. Complete Phase 1 (installer working)
2. Document manual test checklist
3. Design unattended installation approach
4. Implement automated tests

---

### ✅ Installer-Only Mode Has Full Desktop Access
**Status**: FIXED  
**Fixed**: 2026-02-04  
**Commit**: feature/installer-kiosk-mode branch

**Issue**:
- Calamares ran as a window on top of GNOME desktop
- User could access Firefox, Terminal, Files, and other apps during installation
- Full desktop environment was available

**Solution**: Implemented "Option 3: Direct Boot to Calamares (Minimal)"
- Removed GNOME Shell, GDM, and all desktop packages
- Boot directly to minimal X session running only Calamares
- Getty auto-login on tty1, masked tty2-6
- X server configured with DontVTSwitch and DontZap
- System reboots automatically when Calamares exits

**Implementation Files**:
- `build/install-desktop-installer.sh` - Package installation + lockdown (consolidated)
- `scripts/calamares-post-install-cleanup.sh` - Reverses lockdown for installed system
- `docs/testing/KIOSK_SECURITY_TESTS.md` - Security test checklist

**Security Tests**: See `docs/testing/KIOSK_SECURITY_TESTS.md` for full checklist

---

### 🔵 LOW: AI Development Tools Integration
**Status**: PLANNED  
**Priority**: Phase 3 (after Phase 1 complete + read-only mode)  
**Discovered**: 2026-01-18

**Description**:
Add optional AI development tools during Calamares installation to support cloud engineers working with AI/ML services.

**Scope**:

**1. AI Coding Assistants (Calamares Package Selection)**:
- Kiro (VS Code extension)
- Claude Desktop (Anthropic's desktop app)
- GitHub Copilot (VS Code extension)
- Cursor (AI-first code editor)
- Continue.dev (open source AI assistant)

**2. AI CLI Tools**:
- aider (AI pair programming in terminal)
- fabric (AI patterns for CLI)
- llm (Simon Willison's CLI tool)

**3. Cloud Provider AI Services Documentation**:

**AWS AI Services**:
- Amazon Bedrock (managed LLMs - Claude, Llama, etc.)
- SageMaker (ML model training/deployment)
- CodeWhisperer (AI coding assistant)
- Q Developer (AI assistant for AWS)

**Azure AI Services**:
- Azure OpenAI Service (GPT-4, GPT-3.5, DALL-E)
- Azure AI Studio (model deployment)
- GitHub Copilot (Microsoft-owned)
- Azure Cognitive Services (vision, speech, language)

**GCP AI Services**:
- Vertex AI (unified ML platform)
- Gemini API (Google's LLM)
- Duet AI (coding assistant)
- AI Platform (model training/serving)

**4. Implementation Tasks**:
1. Pre-install CLI tools for AI services (boto3 for Bedrock, Azure SDK, GCP SDK)
2. Add workspace templates for AI development workflows
3. Include example configs for common AI/ML tasks
4. Document API key management for each cloud provider's AI services
5. Create Calamares `netinstall.conf` module for optional AI tools
6. Package AI tools via snap/flatpak/npm for easy installation
7. Post-install script to configure API keys (optional, secure)

**Benefits**:
- Positions NubiferOS as AI-ready cloud workstation
- Supports growing AI/ML use cases in cloud engineering
- Differentiates from generic Linux distros
- Aligns with market trends (AI adoption in DevOps)

**Implementation Plan**:
1. Research Calamares netinstall module configuration
2. Create package groups for AI tools
3. Document cloud provider AI services
4. Create workspace templates for AI workflows
5. Add API key management documentation
6. Test installation and configuration

**Estimated Effort**: 12-16 hours

**Related Files**:
- Future: `installer/calamares/modules/netinstall.conf`
- Future: `docs/AI_TOOLS.md`
- Future: `docs/CLOUD_AI_SERVICES.md`
- Future: `scripts/configure-ai-tools.sh`
- Future: `workspaces/templates/ai-development/`

**Dependencies**:
- Phase 1 complete (basic installer working)
- Read-only mode implemented (alpha blocker)
- Workspace system functional

**Next Steps**:
1. Complete Phase 1 and read-only mode
2. Research Calamares netinstall module
3. Survey popular AI tools and SDKs
4. Create documentation structure
5. Design workspace templates

---

## Fixed Issues

### ✅ STS Temporary Credentials for AWS Workspaces
**Status**: COMPLETE
**Fixed**: 2026-02-05
**Discovered**: 2026-02-04

**Implementation**:
- STS token mode now enabled by default when adding AWS credentials
- `nubifer-creds add -t aws` automatically enables STS token generation
- Base credentials stay in pass, only temporary tokens are used by AWS CLI
- Tokens cached with auto-refresh (5-minute buffer before expiry)
- Token duration configurable (default: 1 hour, range: 15 min - 12 hours)

**Commands**:
- `nubifer-creds add -t aws -n profile` - Add creds with STS enabled (default)
- `nubifer-creds add -t aws -n profile --no-sts` - Disable STS, use static creds
- `nubifer-creds token status -t aws -n profile` - Check token status
- `nubifer-creds token disable -t aws -n profile` - Disable STS mode
- `nubifer-creds token refresh -t aws -n profile` - Force token refresh

**Related Files**:
- `components/credential-manager/nubifer-creds`
- `components/credential-manager/nubifer-aws-credential-helper`
- `components/credential-manager/src/token_cache.py`
- `components/credential-manager/src/token_generators/aws.py`

---

### ✅ GRUB Installation Fails During Calamares Install
**Status**: FIXED  
**Fixed**: 2026-01-15  
**Discovered**: 2026-01-15

**Issue**:
- Installation completed but failed at bootloader step
- Error: "The bootloader could not be installed"

**Solution**:
- Fixed GRUB configuration and wrapper scripts
- Verified working across 50+ successful builds

**Related Files**:
- `installer/calamares/modules/bootloader.conf`
- `scripts/grub-install-safe-wrapper.sh`

---

### ✅ Auto-Login Not Working on ISO Boot
**Status**: OBSOLETE  
**Reason**: Kiosk mode eliminated GDM entirely  
**Fixed**: 2026-02-04

**Issue**:
- ISO booted to GDM login screen requiring manual login

**Resolution**:
- Kiosk mode uses getty auto-login on tty1
- No GDM, no login screen
- Calamares starts automatically

---

### ✅ "Login Without Password" Option Should Be Disabled
**Status**: OBSOLETE  
**Reason**: Kiosk mode eliminated user creation during live session  
**Fixed**: 2026-02-04

**Issue**:
- Calamares users module allowed creating user without password

**Resolution**:
- Kiosk mode has no desktop session
- User creation only happens during installation (password required)

---

### ✅ GRUB Boot - ISO Drops to Rescue Shell
**Status**: FIXED  
**Fixed**: 2026-01-15  
**Commit**: Current

**Issue**:
- ISO booted to GRUB rescue shell
- Required manual commands: `set root=(cd)`, `set prefix=...`, `configfile ...`
- Happened 3+ times with different "fixes"

**Root Cause**:
- Conditional logic in embedded GRUB config doesn't work
- Absolute paths to config files break grub-mkstandalone
- Search commands are slow and unreliable

**Solution**:
- Sequential device tries without conditionals
- Relative paths for embedded.cfg
- Simple approach: try (cd), (cd0), (cd1) in order

**Protection**:
- Critical documentation: `docs/fixes/GRUB_EMBEDDED_CONFIG_CRITICAL.md`
- Validation script: `build/validate-grub-config.sh`
- Code comments in `build/build-iso.sh`

---

### ✅ Calamares Slideshow - Only 3 Slides Repeating
**Status**: FIXED  
**Fixed**: 2026-01-15  
**Commit**: Current

**Issue**:
- Slideshow showed only 3 generic slides during installation
- Repeated the same content
- Not NubiferOS-specific

**Root Cause**:
- `build/setup-calamares-minimal.sh` was generating a simple 3-slide slideshow
- Overwrote the proper 15-slide version in `installer/calamares/branding/nubiferos/show.qml`

**Solution**:
- Removed slideshow generation from setup script
- Proper 15-slide QML file is now used
- Each slide displays for 35 seconds

**Verification**:
- ✅ All 15 slides display during installation
- ✅ Content is NubiferOS-specific (security features, benefits, etc.)

---

## Issue Tracking Guidelines

### When to Add an Issue Here

Add issues that are:
- Confirmed and reproducible
- Not immediately fixable
- Need tracking across sessions
- Require investigation
- Impact multiple users

### When to Create a Task

Create a task in `.kiro/specs/*/tasks.md` when:
- Issue has a clear solution
- Work is planned/scheduled
- Part of a larger feature
- Needs formal tracking

### When to Create a Critical Doc

Create a critical doc in `docs/fixes/*_CRITICAL.md` when:
- Same issue fixed 2+ times
- Non-obvious solution
- High cost of failure
- Multiple "clever" alternatives exist

See: `docs/WHAT_IS_A_CRITICAL_DOC.md`

---

## Related Documentation

- `docs/WHAT_IS_A_CRITICAL_DOC.md` - When to create critical docs
- `docs/fixes/` - Directory for fix documentation
- `.kiro/specs/*/tasks.md` - Formal task tracking
- Git commit history - Detailed change log

---

**Last Updated**: 2026-03-09
**Maintainer**: Jesse Toporowski
