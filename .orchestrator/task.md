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

## Scope

### 1. `testing/test-install-bootloader.sh` — assertion 3's reason-grep is too broad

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

`read_opts` ends in `print("\n".join(out))`, which emits a single newline for an
empty list. `mapfile -t` turns that into an array of one empty string, so

    [ "${#EFI_OPTS[@]}" -gt 0 ]

passes having parsed nothing. If `grubInstallOptions` were renamed or removed,
`grub-install ""` would run with no `--target`, default to the host platform,
and plausibly still satisfy assertion 3 — a gate testing nothing from the config
it exists to check. Fix is one line (`if out:` before the print, or guard on
`[ -n "${EFI_OPTS[0]}" ]`).

### 3. `configs/security/security-monitor.sh` — a comment states the mechanism incorrectly

The fix is correct and verified; the comment added alongside it is not. It
claims a passing check leaves `$x` empty "so `[ -n "$x" ]` fails and the && list
aborts just the same". That is false: bash exempts a failing *non-final* command
in an `&&` list from `set -e`. Only the `((n++))`-returns-1-at-zero mechanism is
real. The comment contradicts the commit message two paragraphs away, and a
wrong explanation next to right code is how the next person reintroduces the bug.

### 4. Unverified high-severity findings — confirm before acting

These came from an audit and have NOT been independently reproduced. Reproduce
each first; do not fix on the strength of the report.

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
  (`CHECKED` is incremented and echoed but never compared).
- `build-iso.yml` computes `VULN_CRITICAL`/`VULN_HIGH` and nothing reads them
  (confirmed: those names appear on exactly two lines, both writes), and the
  step is `continue-on-error` with `grype ... || true`.
- Seven gating scripts in `scripts/security/` have zero callers (confirmed), so
  `build-iso.yml` calls bare `syft`/`grype` with `|| true` instead of the
  wrappers that would gate.

### 5. `testing/verify-installed-disk.py` — two known residual defects

- FAT type is inferred from cluster count rather than the BPB, so a genuine
  FAT32 ESP with fewer than 65525 clusters reads as FAT16 and yields a false NOT
  BOOTABLE. Not reachable with the 512MiB ESP `partition.conf` declares, but
  reachable via `mkfs.fat -F32 -s 8`.
- The verdict conflates "would this boot" with "is it encrypted": a bootable but
  unencrypted disk is reported NOT BOOTABLE. Defensible as policy, wrong as an
  answer to the question the tool says it answers.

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

- `bash testing/run-component-tests.sh` passes (it is the pipeline's gate).
- Every check touched can be shown to fail for the right reason, demonstrated by
  a mutation or an injected failure, not asserted.
- Anything left unfixed is recorded in `docs/KNOWN_ISSUES.md` with its evidence,
  rather than left as a green tick that means nothing.
