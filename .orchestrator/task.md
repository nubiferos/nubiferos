# Task: close the remaining "checks that cannot fail" in the test and CI surface

## Context

An audit on 2026-12-13 found that a large part of this repo's verification
reported success regardless of input. Five instances were fixed that day
(`security-scan.yml` steps that could not fail, a `tee` pipeline without
`pipefail` that hid a failing ISO build, `tests/security/` suites that no
workflow referenced, `nubifer-cli` tests that ran nowhere, and a check that
reported "workflow syntax invalid" when PyYAML was merely absent). A follow-up
audit found more. The items below are the ones still open, each with the
evidence that identified it.

The governing principle for all of them, and the thing to preserve in any fix:
**"could not determine" must never be reported as a verdict** — in either
direction. A check that cannot fail is worse than no check, and a check that
reports a finding when it did not run is worse still, because it spends
attention on a defect that does not exist.

## How this file is scoped, and why it was narrowed

The `code` pipeline's gate is `bash testing/run-gate.sh`. A run's `verify_red`
must FAIL and its `verify_green` must pass, which only means something for work
the gate can execute. An earlier version of this file listed five items, none of
which the gate could see: the gate then ran `components/*/tests` only, so
`verify_red` had nothing to go red on and `verify_green` proved only that
nothing else broke. A real run hit exactly that, and the planner refused to
repoint the gate mid-run — correctly; the gate is this project's to choose, not
a running agent's.

Two things changed in response, and both are deliberate:

- The gate was widened to `testing/run-gate.sh`, which runs the component suites
  **and** `testing/verify-installed-disk.py --selftest`. That makes item 5
  gateable — and only item 5.
- Everything the gate still cannot execute was moved out of **Scope** into
  **Out of the gate's reach**, below, with the reason and the way it does get
  verified. The original item numbers are kept so earlier commits and comments
  still resolve.

Widening further was considered and rejected. `tests/security/*.sh` mostly
assert that a script *contains* a string rather than that it behaves; they are
this task's subject, and putting them in the gate would be adding more checks
that cannot fail. The reasoning for every inclusion and exclusion is at the top
of `testing/run-gate.sh`.

## Scope — gateable, and therefore the work a `code` run should do

### 11. `secret-scan.sh` reports "clean" when gitleaks itself fails

From the `pr-reviewer` AMEND findings on the item 10 run. 11a is the core defect
of this entire task file, found one layer below where we were looking — inside
the script item 10 just repaired.

**11a (the important one).** `scripts/security/secret-scan.sh:212-230`:

    local exit_code=0
    gitleaks dir ... || exit_code=$?

captures the status and never reads it again. shellcheck agrees —
`SC2034: exit_code appears unused`. stderr goes to `/dev/null`, and
`finding_count` defaults to 0 when the report file is missing. So a gitleaks
*failure* prints a green tick. Measured by the reviewer, with an invalid TOML via
`--config`, over a directory containing a real exported AWS secret:

    exit = 0
    stdout: "✓ No secrets found!"
    secrets.json exists: False

A scanner that cannot run must say so — exit 2, per this script's own documented
contract (0 none, 1 found, 2 error). Reporting zero findings from zero scanned
input is the defect the whole audit was about.

- Read `exit_code` and act on it. gitleaks' own exit 1 means "secrets found";
  anything else means it failed.
- Do not discard stderr unconditionally; a failure's reason is the one thing
  worth keeping.
- Treat a missing report file as a failure, never as zero findings.
- The regression test must assert the FAILURE direction: an invalid `--config`
  over a dirty fixture has to produce a non-zero exit and must not print a
  success line.

**11b.** `--config <path that does not exist>` is silently dropped, taking the
repo's rules with it — so a typo in the config path scans with gitleaks'
defaults instead of NubiferOS's. Make an unreadable `--config` a setup error.

**11c.** An absolute `--path` re-routes allowlist matching, so the `detect`→`dir`
fix closes the CI/wrapper divergence only halfway. The reviewer has the detail.

**11d (not code, record it).** The item 10 regression test does not run in CI:
`security-scan.yml:189-230` installs shellcheck and pytest/pyyaml/hypothesis and
no gitleaks, so Test 6 takes `log_skip` in both directions. That is per the plan
— absent scanners must still skip — and not a violation, but it means the guard
against the defect just fixed executes only on hosts that happen to have
gitleaks. `secret-scan.sh` could revert tomorrow and CI would stay green. State
it in `docs/KNOWN_ISSUES.md` as a limit of the new coverage; do not "fix" it by
making the block unconditional.

**11e.** The new KNOWN_ISSUES paragraph is misdated. Trivial, fix in passing.

### 10. Secret detection is still only tested in the direction that proves nothing

Item 9's run fixed three real things in `tests/security/test_pipeline_integration.sh`
Test 6 — the positional-argument call, the `log_pass`-on-both-branches, and an
assertion on a report filename the script never writes. It left the half that
matters.

The block's own comment says:

    # Create test files with and without secrets

and then creates exactly one file, `clean.py`, containing `normal code here`.
So the only thing asserted is that `secret-scan.sh` exits 0 on a repo with no
secrets in it. **Nothing anywhere proves gitleaks detects a secret.** Delete the
detection logic entirely, or point the scanner at an empty allowlist, and this
check stays green.

A scanner only tested on clean input is the original audit's finding restated:
it cannot fail for the reason it exists.

- Add a second fixture: a repo containing a credential that matches a rule in
  `security/gitleaks.toml` (read that file; do not invent a pattern and hope).
- Assert `secret-scan.sh` exits **1** on it — the script documents 0 = none,
  1 = found, 2 = error — and that the finding appears in `secrets.json`.
- Keep the clean-repo case. Both directions, or the pair proves nothing.
- Fix the comment, which currently promises the fixture that does not exist.

Now gateable, where it was not before: gitleaks is installed, and
`tests/security/test_pipeline_integration.sh` is part of `test_command` as of
c6322d6, so `verify_red` can see this.

**Watch for the obvious wrong fix.** Planting a credential that `gitleaks.toml`
does not match would make the test fail, then "pass" once someone loosened the
assertion. The fixture must match a real rule, and the demonstration is that
removing the planted secret turns the new assertion red.

### 9. Two checks call their scripts with an interface those scripts do not have

Found 2026-12-15, the first time these have ever executed. They fail.

`tests/security/test_pipeline_integration.sh` invokes both wrappers
positionally:

    "${SECURITY_SCRIPTS}/generate-sbom.sh" "${TEMP_DIR}/mock-system" "${TEMP_DIR}/sbom"
    "${SECURITY_SCRIPTS}/vuln-scan.sh"     "${TEMP_DIR}/test-sbom.json" "${TEMP_DIR}/vuln-report"

Neither script accepts positional arguments. `generate-sbom.sh --help` declares
`--chroot PATH` / `--output DIR`; `vuln-scan.sh --help` declares `--sbom PATH` /
`--output DIR` / `--threshold LVL`. So both calls fail, the suite reports
`SBOM generation script failed` and `Vulnerability scan script failed`, and the
run ends `Passed: 21  Failed: 2`.

This is the same defect as the Calamares `args` key recorded in CLAUDE.md: a
caller using an interface the callee never implemented.

**WHY IT WAS INVISIBLE, which is the interesting part.** Both blocks are guarded
by `command -v syft` / `command -v grype`. CI deliberately does not install
either — `security-scan.yml:204-206` says so outright, "let the heavier scanners
stay skipped rather than pretending the skips are passes" — and they were absent
on this host too until today. So the code inside those guards has never run
anywhere, in CI or locally, since it was written. The skip was honest; nobody
ever checked that what it skipped was correct.

A third species of the defect this task is about: not a check that passes
wrongly, but one that has never executed and fails the moment it does.

- Fix both call sites to use the flags each script declares.
- The assertions after them (`-f .../sbom-cyclonedx.json`,
  `-f .../vuln-report.json`) must be checked against what the scripts actually
  write, not against the names the test currently guesses.
- Do NOT make the guards unconditional. Absent scanners must still skip — that
  policy is right, and `security-scan.yml`'s comment explains why.

Gateable because syft, grype and gitleaks are system binaries in `/usr/local/bin`
that a worktree inherits from PATH, unlike an ISO in a gitignored directory.
`test_command` is widened to include this suite in the same commit, so
`verify_red` has something real to go red on.

### 8. MOVED OUT OF SCOPE — it cannot be gated by `code`, for a structural reason

Two `code` runs died at `test` on this (max_turns, 18 then 17 denials), and the
reason is not permissions. **The subject of this item needs an ISO, and an ISO
can never exist in a `code` run's worktree.** A run builds its worktree from
committed state; `output/` is gitignored because a 1.08GB artifact does not
belong in git; so `testing/verify-iso-contents.sh` has nothing to run against in
there. The test-author correctly reached for `mksquashfs` to BUILD a fixture
instead — which is why the denials are dominated by it — but building a fake ISO
inside a worktree to test a real-ISO checker is the wrong shape of test.

This is the same structural fact that forced `verify_iso` to `--in-place`
(see `.orchestrator/pipelines/verify_iso.yaml`), discovered from the other
direction.

**Where it belongs instead.** `verify_iso`, which runs `--in-place` against the
real ISO in `output/`. The seam already exists: the test-author's
`VERIFY_ISO_MAP_FILE` env var lets `MAP` be supplied from a file, so the
zero-compare guard can be demonstrated against the genuine v0.1.6 ISO by handing
it a MAP whose paths the squashfs does not carry. No `mksquashfs`, no fixture
ISO, no worktree.

**The work itself, unchanged and still worth doing** — but as a `verify_iso`
concern, demonstrated by `nubifer run verify_iso --in-place`:

- `CHECKED -eq 0` must FAIL (exit 1) with "compared zero files", not PASS.
- An empty or unparseable `MAP` is a setup error (exit 2): nothing was asked for,
  so nothing was proven either way.
- Measured 2026-12-15 against the real ISO: `Checked 11 file(s).` and `PASS: ISO
  contents faithful to source @ 68638d8`. The comparison genuinely happens, so
  this is a missing guard against a future layout change, NOT a check that lies
  today. `KNOWN_ISSUES` item 4 overstates it and should be corrected.

**8b stays in scope** and is gateable, being a comment: `testing/run-gate.sh`'s
COULD NOT RUN message still tells the operator to install "mtools, qemu-img",
while the header of that same file now says the selftest needs mtools and
**dosfstools** and explicitly does NOT need qemu-img. One file, two contradictory
claims, and the operator only ever sees the wrong one.

### 8-ORIGINAL (superseded by the above)

This is KNOWN_ISSUES item 4's fourth bullet, promoted to Scope because it is now
reachable: a released ISO (`NubiferOS-0.1.6-20260719-68638d8-amd64.iso`, build
commit `68638d8`, which IS in this history) can be fetched into `output/`, so
`nubifer run verify_iso` exercises this script for real instead of theoretically.

`CHECKED` is incremented per compared file and echoed at the end, but never
compared against zero. With `FAIL=0` the script prints PASS, so an ISO whose
squashfs lacks every mapped path — a layout change, a renamed install prefix, a
botched `MAP` — reports build fidelity confirmed while confirming nothing. That
is the same defect class as the rest of this file, in the one check that is
supposed to prove the ISO contains what the source says.

**MEASURED FIRST, and it is LATENT rather than active.** Run against the real
v0.1.6 release ISO on 2026-12-15 (`nubifer run verify_iso --in-place`, 2/2
stages, exit 0) it reported `Checked 11 file(s).` and `PASS: ISO contents
faithful to source @ 68638d8`. So the comparison genuinely happens today and the
PASS it printed was earned. Do not write this up as a check that is currently
lying — it is a missing guard against a future layout change, which is a smaller
claim than KNOWN_ISSUES item 4 implies, and that entry should be corrected to
say so. Overstating a finding spends attention on a defect that does not exist,
which this file forbids in as many words.

The guard is still worth adding: the 11 paths are hardcoded in `MAP`, and the
failure mode is silent — if the build moves `usr/local/bin/` or the squashfs
layout changes, every path misses at once and PASS is exactly what it prints.

- `CHECKED -eq 0` must FAIL (exit 1) with "compared zero files", not PASS.
- An empty or unparseable `MAP` is a setup error (exit 2), not a comparison
  result: nothing was asked for, so nothing was proven either way.
- The demonstration has to be a real run against the fetched ISO, plus an
  injected failure — blank the `MAP` in a copy, or point it at a path the
  squashfs does not carry, and show PASS becomes FAIL for the right reason.

**8b, found while landing item 7.** `testing/run-gate.sh`'s COULD NOT RUN message
still tells the operator to install "mtools, qemu-img". The header of that same
file now states, correctly, that the selftest needs mtools and **dosfstools** and
explicitly does NOT need qemu-img. One file, two contradictory claims, and the
one the operator actually sees is the wrong one.

### 7. The three amendments the `pr-reviewer` left open on item 6 — DONE (145336b)

From run `20261215T003946-code-438cf0`: security-reviewer APPROVE, pr-reviewer
AMEND. None is critical; all three are the same family as everything else in this
file — a claim that does not hold, or a check that cannot see what it asserts.

**7a. `unknown_encryption_line()` states a reason that is false at half its call
sites.** `testing/verify-installed-disk.py:131-143`, called at `:392`, `:401`,
`:428`, `:465`. The line says "the disk was unreadable before the LUKS scan ran".
True at `:392` (no MBR signature) and `:401` (no usable GPT). **False** at `:428`
(no ESP-type partition) and `:465` (LUKS wearing the ESP GUID): both read the
disk fine, parsed the GPT, and enumerated every partition first. On the
`luks-as-esp` fixture the tool prints positive evidence that it read the disk and
identified a LUKS container, then four lines later asserts it was unreadable.

Give the reason per call site — "nothing scanned for LUKS" is the shared truth;
*why* differs. The selftest must assert the reason text, not just the
`ENCRYPTION UNKNOWN:` prefix, or this reverts silently.

**7b. `testing/run-gate.sh:19-24` understates the suite again.** It says nine
verdicts; the suite reports 11/11. This is the second time that number has gone
stale, and it is stale *inside the comment that documents the staleness* —
evidence the count should not be hand-maintained. Either derive it or stop
asserting a number there; a wrong count is worse than no count.

**7c. `_verdict()` discards captured diagnostics when `inspect()` raises.** A
case that crashes loses the output that would say why, which is the one moment
the diagnostics matter most.

### 6. `verify-installed-disk.py` — early returns printed no verdict — DONE (f894b98)

Fixed by run `20261215T003946-code-438cf0`, the first clean 6/6 pass.
`print_verdict()` is now the sole printer and every exit path goes through it;
banner prefixes are constants the selftest asserts against; 11/11 verdicts, with
assertions on output rather than exit code alone.

Found by the `pr-reviewer` persona on run `20261214T161837-code-133c4b`, which
returned BLOCK. Not yet fixed, and the last open finding from that review.

`inspect()` returns 1 early at four places — no MBR signature, no GPT, no usable
ESP, and a LUKS volume wearing the ESP type GUID — all of them *before* the LUKS
scan and before the two-line verdict banner. So for those disks neither verdict
line prints and the encryption question is never answered, against this script's
own docstring ("the answer to each is reported separately — on its own line") and
against the split that commit `390c1aa` exists to deliver.

Measured by the reviewer:

    bash testing/run-gate.sh 2>&1 | grep -cE "^BOOTABLE:|^NOT BOOTABLE" -> 6

over 9 cases. Three disks produce no verdict line whatsoever.

**Why the suite did not catch it, and the thing to fix first:** `_verdict()`
compares only exit codes. A case can print nothing at all and still pass. So the
failing test has to assert on the OUTPUT, not just the status — otherwise this
fix is unverifiable in exactly the way the rest of this task is about.

- Give every exit path a verdict banner, including the early returns. A disk
  with no GPT is NOT BOOTABLE and its encryption is UNKNOWN — and "unknown" must
  be printed as unknown, never as "not encrypted", because nothing scanned it.
- Extend the selftest to capture stdout per case and assert the expected banner
  lines are present. That assertion is what must go red before the fix.
- Do not reach for a new exit code for "not bootable, encryption unknown": the
  early returns are all NOT bootable, so exit 1 stays correct. This is about
  what is REPORTED, not about the verdict.

### 5. `testing/verify-installed-disk.py` — two residual defects — DONE (390c1aa, 121e893)

Kept for context; both are fixed and the selftest now covers them with 9
verdicts. The review of this work produced item 6 above, plus a critical in
`.claude/settings.json` fixed in `eb93902`.

Gated by `verify-installed-disk.py --selftest`, which `testing/run-gate.sh`
runs: six verdicts over synthetic disk layouts, proven to go red when a verdict
comparison is broken. A new case added here is a real failing test at
`verify_red` and a real passing one at `verify_green`.

- FAT type is inferred from cluster count rather than the BPB, so a genuine
  FAT32 ESP with fewer than 65525 clusters reads as FAT16 and yields a false NOT
  BOOTABLE. Not reachable with the 512MiB ESP `partition.conf` declares, but
  reachable via `mkfs.fat -F32 -s 8` — which is how to build the selftest case.
- The verdict conflates "would this boot" with "is it encrypted": a bootable but
  unencrypted disk is reported NOT BOOTABLE. Defensible as policy, wrong as an
  answer to the question the tool says it answers. Separating them needs a
  selftest case for each, not one case asserting both.

## Out of the gate's reach — tracked here, verified by hand

Nothing below is work for a `code` run: its `verify_red` cannot go red on any of
it. Each says how it is verified instead. Leaving them here unmarked, as if a
green run covered them, is the same defect this task is about.

### 1. `testing/test-install-bootloader.sh` — assertion 3's reason-grep is too broad

**Not gateable:** needs root, loop devices, `cryptsetup`, and both the
`x86_64-efi` and `i386-pc` grub-install platforms. Unprivileged it exits 2 as a
setup error. Verified by running it under `sudo` and recording the output.

Assertion 3 proves `grub-install --target=i386-pc` fails *because* the GPT
layout has no BIOS boot partition. It matches the failure reason with:

    grep -qiE 'bios boot partition|embed|core\.img|no space'

Only the first alternative is specific to the intended cause. `core.img version
mismatch` is a realistic CI failure (the job installs `grub-efi-amd64-bin`,
`grub-pc-bin` and `grub2-common` separately, which can skew), it affects only
the i386-pc path so assertion 2 still passes, and the whole run would go green
with assertion 3 asserting nothing — the exact shape the assertion was written
to eliminate.

- Narrow the pattern to the BIOS-Boot-Partition message.
- Consider a positive control: add an ef02 partition, show `grub-install`
  succeeds, remove it, show it fails. Without that, the assertion means "failed
  with a message mentioning one of several things", not "failed because of the
  missing partition".

### 2. `testing/test-install-bootloader.sh` — the config-drift guard cannot detect "parsed nothing"

**Not gateable:** same script, same root requirement. The root check at line 78
runs before the config parsing at line 120, so the parsing cannot be exercised
on its own without changing the script. Verified under `sudo`, by renaming
`grubInstallOptions` in a scratch copy of `bootloader.conf` and showing the
guard now fails.

`read_opts` ends in `print("\n".join(out))`, which emits a single newline for an
empty list. `mapfile -t` turns that into an array of one empty string, so

    [ "${#EFI_OPTS[@]}" -gt 0 ]

passes having parsed nothing. If `grubInstallOptions` were renamed or removed,
`grub-install ""` would run with no `--target`, default to the host platform,
and plausibly still satisfy assertion 3 — a gate testing nothing from the config
it exists to check. Fix is one line (`if out:` before the print, or guard on
`[ -n "${EFI_OPTS[0]}" ]`).

### 3. `configs/security/security-monitor.sh` — a comment states the mechanism incorrectly

**Not gateable, by nature:** no test proves a comment accurate. It is a reading
fix, verified by a reviewer.

The fix is correct and verified; the comment added alongside it is not. It
claims a passing check leaves `$x` empty "so `[ -n "$x" ]` fails and the && list
aborts just the same". That is false: bash exempts a failing *non-final* command
in an `&&` list from `set -e`. Only the `((n++))`-returns-1-at-zero mechanism is
real. The comment contradicts the commit message two paragraphs away, and a
wrong explanation next to right code is how the next person reintroduces the bug.

### 4. Unverified high-severity findings — confirm before acting

**Not gateable:** this is reproduction work, not a change with a failing test in
front of it. The property suites need pytest+hypothesis, which PEP 668 blocks
here; the workflow and caller findings are static facts, confirmed by grep. Each
must be reproduced before anything is changed — do not fix on the strength of
the report.

- The property suites may be green while zero property assertions execute, and
  `test_signing_properties.py:140` may turn a genuine `sign-iso.sh` failure into
  a `pytest.skip`.
- `test_vuln_properties.py` may assert its own mock helpers rather than
  `vuln-scan.sh`, including a parametrized test whose body uses neither
  parameter.
- `tests/security/test_pipeline_integration.sh:248-252` may call `log_pass` on
  both branches of the secret-scan check, against a fixture with no planted
  secret — so detection is never tested in either direction.
- `testing/verify-iso-contents.sh` may print PASS having compared zero files
  (`CHECKED` is incremented and echoed but never compared). This one now at
  least *runs* under `nubifer run verify_iso`, which does not make it correct:
  a zero-file comparison still prints PASS. Fixing the count guard is the work.
- `build-iso.yml` computes `VULN_CRITICAL`/`VULN_HIGH` and nothing reads them
  (confirmed: those names appear on exactly two lines, both writes), and the
  step is `continue-on-error` with `grype ... || true`.
- Seven gating scripts in `scripts/security/` have zero callers (confirmed), so
  `build-iso.yml` calls bare `syft`/`grype` with `|| true` instead of the
  wrappers that would gate.

## Out of scope

- `packaging/` and anything that publishes to the APT repo. Pushing
  `components/**`, `scripts/**`, `configs/**` or `packaging/**` to trunk triggers
  `publish-packages.yml`, which versions every package `-build.<run>` and ships
  it to installed machines via the six-hourly updater. Package work belongs on
  `feature/nubifer-cli-package`, which is deliberately held back.
- Anything needing the GPG passphrase or org-level GitHub secrets — neither is
  available on this machine.
- `build/setup-calamares-minimal.sh` must not be wired into any workflow; a CI
  guard now enforces that.

## Definition of done

- `bash testing/run-gate.sh` passes (it is the `code` pipeline's gate).
- Every check touched can be shown to fail for the right reason, demonstrated by
  a mutation or an injected failure, not asserted. Inject into a copy, confirm
  the non-zero exit, restore.
- Anything left unfixed is recorded in `docs/KNOWN_ISSUES.md` with its evidence,
  rather than left as a green tick that means nothing.
