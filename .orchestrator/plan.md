# Plan — stage `plan` (pipeline `code`)

## Scope

`.orchestrator/task.md` **item 6 only**: `testing/verify-installed-disk.py`
exits early from `inspect()` without printing either verdict line, so for those
disks the encryption question is never answered. Items 1–4 are declared in
task.md as out of the gate's reach and explicitly "not work for a `code` run";
item 5 is DONE (and was the scope of the previous run's plan at this path).
Items 1–4 appear below only under *Will NOT do* and in the one documentation
change the Definition of Done requires.

### Measurement correction — read this before implementing

task.md quotes the reviewer as measuring **6** verdict lines over 9 cases, and
says "Three disks produce no verdict line whatsoever." Re-measured on this
worktree at `6b9ed58`:

```
python3 testing/verify-installed-disk.py --selftest   -> exit 0
grep -cE "^BOOTABLE:|^NOT BOOTABLE"                   -> 7
grep -c -- "--- selftest:"                            -> 9
grep -cE "^ENCRYPTED:|^NOT ENCRYPTED:"                -> 7
```

It is **7 of 9**, and **two** disks print nothing — not 6 and three. The two
silent cases, identified by interleaving case headers with verdict lines:

| Silent case | Early return | Site |
|---|---|---|
| `LUKS carrying the ESP type GUID is NOT bootable (the July 2026 shape)` | `fat is None` → no usable ESP | `verify-installed-disk.py:410-414` |
| `an unpartitioned disk is NOT bootable` | no MBR 0x55AA signature | `verify-installed-disk.py:342-344` |

The reviewer's 6 was most likely taken before `121e893` added the ninth case
(6/8). The *defect* is real and unchanged; only the count was stale. The
direction of the fix is unaffected, but the implementer must not expect three
cases to go red from the existing set — **two** will.

The other two early returns, `no usable GPT` (`:350-352`) and `no EFI System
Partition` (`:376-378`), are **unreachable by any current selftest case**. Giving
them a banner with no case that exercises it would be adding exactly the kind of
check that cannot fail that this task exists to close, so this plan adds a
fixture for each. Total after the change: **11 cases, 11 verdict pairs.**

## Files to touch

| Path | Change |
|---|---|
| `testing/verify-installed-disk.py` | The only code file. Stage `test`: make `_verdict()` capture stdout, assert one boot banner and one encryption banner per case, add two fixtures/cases for the unreachable early returns. Stage `implement`: print a verdict banner before all four early returns in `inspect()`, with encryption reported as UNKNOWN. |
| `docs/KNOWN_ISSUES.md` | One new `### 🟡 HIGH` entry under `## Active Issues` recording task.md items 1–4 as still open, each with its evidence and how it is verified by hand, plus the 6→7 measurement correction above. Required by the Definition of Done ("anything left unfixed is recorded ... rather than left as a green tick"); there is no such entry today (checked every heading in the file). |

Nothing else. Both paths are outside `publish-packages.yml`'s trigger list
(confirmed at `.github/workflows/publish-packages.yml:6-13`: `components/**`,
`scripts/**`, `configs/**`, `brand/**`, `packaging/**`, two `build/` scripts —
`testing/**` and `docs/**` are absent), so this change cannot republish a
package to installed machines.

## Interfaces added or changed

In `testing/verify-installed-disk.py`:

```python
# --- new module-level banner prefixes, so the printer and the assertions
#     cannot drift apart ---
BOOT_BOOTABLE     = "BOOTABLE:"
BOOT_NOT_BOOTABLE = "NOT BOOTABLE"          # existing line continues " — N problem(s)..."
ENC_ENCRYPTED     = "ENCRYPTED:"
ENC_UNENCRYPTED   = "NOT ENCRYPTED:"
ENC_UNKNOWN       = "ENCRYPTION UNKNOWN:"   # new

def print_verdict(boot_line: str, encryption_line: str) -> None
    """The two-line banner inside its '=' rules. The ONLY place that prints it."""

def not_bootable_line() -> str
    """f'NOT BOOTABLE — {len(boot_failures)} problem(s) on the boot path'"""

def unknown_encryption_line() -> str
    """ENC_UNKNOWN + ': the disk was unreadable before the LUKS scan ran, so
       this is not a finding of "not encrypted" — nothing scanned it'"""

# --- changed ---
def inspect(fh, bootloader_id) -> int
    # signature UNCHANGED; exit codes UNCHANGED (0/1/3). Each of the four
    # `return 1` early paths is now preceded by
    #   print_verdict(not_bootable_line(), unknown_encryption_line())

def _verdict(path, bootloader_id="nubiferos") -> tuple[int, str]
    # WAS -> int. Now returns (exit_code, captured_stdout). Captures via
    # contextlib.redirect_stdout into io.StringIO, then re-prints the captured
    # text so the human/CI log is unchanged.

def _banner_lines(output: str, prefixes: tuple[str, ...]) -> list[str]
    # new; every line of `output` whose lstrip() starts with any prefix.

def _build_esp_image(path, with_bootloader, branded_only=False,
                     fat32_small_clusters=False, bogus_root_ent_count=0) -> None
    # UNCHANGED.

def _make_disk(path, esp_payload, root_is_luks1, luks_as_esp=False,
               root_type_guid=LINUX_LUKS_GUID, include_esp=True) -> None
    # new kwarg `include_esp`: when False, _write_gpt receives only the root
    # entry, so NO partition carries the ESP type GUID — the honest shape of an
    # install that produced no ESP. Needed to reach verify-installed-disk.py:376.
```

Selftest case tuples widen from `(label, path, expected_exit)` to:

```python
(label, path, expected_exit, expected_boot_prefix, expected_encryption_prefix)
```

The assertion per case, and the thing that must go red first:

- exactly **one** line matching `(BOOT_BOOTABLE, BOOT_NOT_BOOTABLE)`, and it
  starts with `expected_boot_prefix`
- exactly **one** line matching `(ENC_ENCRYPTED, ENC_UNENCRYPTED, ENC_UNKNOWN)`,
  and it starts with `expected_encryption_prefix`

"Exactly one" is deliberate: `>= 1` would not catch a case printing nothing,
which is the whole defect, and `>= 1` would not catch a refactor printing both
banners twice. Note `ENC_UNKNOWN` does not begin with `ENC_ENCRYPTED` or
`ENC_UNENCRYPTED`, so prefix matching stays unambiguous.

**Hard constraint — do not reword the summary line.** `testing/run-gate.sh:97`
greps `SELFTEST PASSED: [1-9][0-9]*/[1-9][0-9]* verdicts correct`. Keep that
sentence exactly; a banner count may be added as an *extra* line, not instead of
it. No other file in the repo greps the banner text (checked across `*.sh`,
`*.py`, `*.yml`, `*.yaml`: zero consumers), so `ENCRYPTION UNKNOWN:` breaks no
caller. The only other invocation of this script is
`.github/workflows/component-tests.yml:142`, which reads the exit code only.

## Order of work

1. **(stage `test`) Make the existing assertion able to fail, before adding any
   case.** Change `_verdict()` to return `(rc, output)`, add `_banner_lines()`,
   widen the 9 existing case tuples with their expected prefixes, and assert
   exactly-one-of-each. Run `python3 testing/verify-installed-disk.py
   --selftest`. It **must** go red on exactly the two cases named in the
   correction above. Save that output as the red evidence. This is first because
   `_verdict()` compares only exit codes today: until the assertion reads stdout,
   the fix in step 3 is unverifiable in precisely the way this task is about.
2. **(stage `test`) Add the two cases that reach the unexercised early returns**,
   both expecting exit `1`, `BOOT_NOT_BOOTABLE`, `ENC_UNKNOWN`:
   - *no GPT*: inline, like the existing `blank` case — truncate to
     `TOTAL_SECTORS * SECTOR`, write `0x55AA` at offset 510 and nothing else, so
     the MBR check passes and `parse_gpt` raises → `:350-352`.
   - *no ESP*: `_make_disk(..., include_esp=False, root_is_luks1=True)` → a GPT
     whose only entry is the LUKS root, so `esps` is empty → `:376-378`.

   Red count is now 4 of 11. Both new cases go red for the *reported* reason, not
   the exit code: exit 1 is already correct for them today.
3. **(stage `implement`) Give every exit path a banner.** Extract the existing
   tail-of-`inspect()` banner into `print_verdict()` so there is one printer, and
   call it with `unknown_encryption_line()` immediately before each of the four
   `return 1`s at `:343`, `:351`, `:377`, `:411`. The final banner keeps its
   current content and ordering. Verdict semantics do not change.
4. **Prove it green.** `bash testing/run-gate.sh` → `GATE: PASS`, with
   `SELFTEST PASSED: 11/11 verdicts correct`, and
   `grep -cE "^BOOTABLE:|^NOT BOOTABLE"` over the selftest output → `11`, and the
   encryption-line grep (widened to include `^ENCRYPTION UNKNOWN:`) → `11`.
5. **Mutation evidence, per the Definition of Done — injected into a copy of the
   tree, confirmed non-zero, restored.** At minimum:
   - delete one `print_verdict()` call from an early return → selftest red with
     "no boot verdict line", not a silent pass;
   - swap one early return's `unknown_encryption_line()` for the
     `NOT ENCRYPTED:` wording → red, since UNKNOWN is what that case expects.
     This is the specific wrong answer task.md forbids, so it must be shown to
     fail.

   Record the commands and exit codes; do not merely assert they were run.
6. **Write the `docs/KNOWN_ISSUES.md` entry** for items 1–4 and the measurement
   correction. Last, because it should describe what actually ended up unfixed.

## Will NOT do

- **Items 1 and 2 — `testing/test-install-bootloader.sh`.** Needs root, loop
  devices, `cryptsetup` and both grub-install platforms; unprivileged it exits 2.
  No change to it, because this run cannot execute it and so cannot show the
  narrowed grep or the `if out:` guard failing for the right reason. Recorded in
  `KNOWN_ISSUES.md` instead.
- **Item 3 — the wrong comment in `configs/security/security-monitor.sh`.** No
  test proves a comment accurate, and `configs/**` is a `publish-packages.yml`
  trigger path. Recorded, not edited.
- **Item 4 — the six unverified findings.** Reproduction work, and the property
  suites need pytest+hypothesis that PEP 668 blocks here. Recorded with the
  reproduction each needs, fixed by nobody on the strength of the report.
- **Change any exit code, or add one.** task.md is explicit: the early returns
  are all NOT bootable, so `1` stays correct. This is about what is reported.
- **Hoist the LUKS scan above the early returns** so those disks get a real
  encryption answer instead of UNKNOWN. Considered: it would make the
  LUKS-as-ESP case report ENCRYPTED and would be a truer answer. Rejected — it
  restructures `inspect()` well beyond what item 6 asks ("what is REPORTED, not
  ... the verdict"), and UNKNOWN is the honest report for a scan that did not
  run. A reader seeing the LUKS-as-ESP note above an UNKNOWN line is why
  `unknown_encryption_line()` must say *why* it is unknown.
- **Touch `testing/run-gate.sh`**, `.orchestrator/project.yaml`, or
  `.orchestrator/task.md`. The gate is the project's to choose, and its
  `SELFTEST PASSED: N/N verdicts correct` contract is a constraint on this work,
  not a thing to relax.
- **Wire `build/setup-calamares-minimal.sh` into anything**, add any `|| true`,
  or add a `tee` without `pipefail`.
- Anything in `packaging/`, anything needing the GPG passphrase or org-level
  GitHub secrets, and any new pip dependency — the selftest must keep running on
  `mtools` + `dosfstools` alone, both present on this host.

## CLAUDE.md claims I could not confirm

- **`.kiro/specs/modern-cloud-auth/` does not exist in this worktree.** CLAUDE.md
  names it twice (Project State, and "Current Focus ... Spec:"). `.kiro/specs/`
  contains only `custom-linux-distro/` plus a `tasks.md`. Nothing in this plan
  depends on it, but the pointer is dead as written.
- Everything else CLAUDE.md names and this plan touches or cites was verified
  present: `testing/run-gate.sh`, `testing/verify-installed-disk.py`,
  `testing/test-install-bootloader.sh`, `testing/test-iso-boot.sh`,
  `testing/launch-vm.sh`, `testing/verify-iso-contents.sh`, all four
  `installer/calamares/` files in the Key Files table, 13 `scripts/calamares-*.sh`,
  `scripts/grub-install-luks-wrapper.sh`, `build/build-iso.sh`,
  `build/setup-calamares-minimal.sh` (present on disk, correctly not wired into
  CI), `.github/workflows/build-iso.yml`, `docs/KNOWN_ISSUES.md`, `docs/fixes/`.
- Neither `CLAUDE.md` nor `.orchestrator/task.md` carried a truncation warning;
  both were read in full.
