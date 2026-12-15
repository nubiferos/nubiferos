# Tests written — stage `test` (pipeline `code`)

This overwrites the report left by the previous run at this path (which
covered task.md item 5, already DONE). This run's scope is task.md **item 6
only**, per `.orchestrator/plan.md`: `testing/verify-installed-disk.py`'s
`inspect()` exits early, without printing either verdict banner, for disks
that fail before the final two print statements — so for those disks the
encryption question (and sometimes the boot question too) is never answered
at all, not even "unknown".

## Convention matched

No separate test framework or file: this repo's convention (confirmed in
CLAUDE.md, `.orchestrator/project.yaml`'s `test_command`, and
`testing/run-gate.sh`'s own comments) is that `testing/verify-installed-disk.py`
is its own harness — synthetic disk images built and asserted inside its
`selftest()` function, invoked as `python3 testing/verify-installed-disk.py
--selftest`, which `testing/run-gate.sh` runs as half of the project's gate.
I extended that same `cases.append((...))` / `_make_disk()` / `_build_esp_image()`
style rather than introducing pytest or a new file.

## Test file written

- `testing/verify-installed-disk.py` — the only file touched (`git diff --stat`:
  1 file changed, 132 insertions, 26 deletions). No other file was created or
  modified.

Changes, all confined to the self-test harness and new module-level constants
used only by it (no line in `inspect()`, `parse_gpt()`, `Fat`, `bad()`/`ok()`/
`info()`/`unencrypted()`, or the CLI was touched):

- Added five module-level banner-prefix constants (`BOOT_BOOTABLE`,
  `BOOT_NOT_BOOTABLE`, `ENC_ENCRYPTED`, `ENC_UNENCRYPTED`, `ENC_UNKNOWN`) per
  the plan's "Interfaces added or changed", with a comment noting `ENC_UNKNOWN`
  is not emitted by `inspect()` yet — that gap is exactly item 6.
- `_verdict(path, bootloader_id="nubiferos")` now returns `(exit_code,
  captured_stdout)` instead of just the exit code, capturing via
  `contextlib.redirect_stdout` into `io.StringIO()` and re-printing the
  captured text afterward so the human/CI log is unchanged.
- Added `_banner_lines(output, prefixes)`: every line of `output` whose
  `lstrip()` starts with any of `prefixes`.
- `_make_disk()` gained `include_esp=True`: when `False`, the GPT written
  contains only the root entry, so no partition anywhere carries the ESP type
  GUID — needed to reach the `if not esps:` early return, which no existing
  fixture reaches.
- Widened all 9 existing `cases` tuples from `(label, path, expected_exit)` to
  `(label, path, expected_exit, expected_boot_prefix, expected_encryption_prefix)`.
- Added 2 new cases/fixtures for the two early returns no existing case
  reached (`no usable GPT` and `no EFI System Partition`), both expecting exit
  `1`, `BOOT_NOT_BOOTABLE`, `ENC_UNKNOWN`.
- Rewrote the per-case loop and summary in `selftest()` to assert, per case:
  exactly one line matching `(BOOT_BOOTABLE, BOOT_NOT_BOOTABLE)` starting with
  the expected boot prefix, AND exactly one line matching `(ENC_ENCRYPTED,
  ENC_UNENCRYPTED, ENC_UNKNOWN)` starting with the expected encryption prefix
  — in addition to the pre-existing exit-code check. "Exactly one" rather than
  "at least one" is deliberate per the plan: it is what catches a case printing
  zero banners (today's defect) as well as a future refactor printing one twice.
- Kept the summary's final line **verbatim**:
  `SELFTEST PASSED: {len(results)}/{len(results)} verdicts correct` — the
  exact sentence `testing/run-gate.sh:97` greps for
  (`SELFTEST PASSED: [1-9][0-9]*/[1-9][0-9]* verdicts correct`). Confirmed
  present and unchanged via `grep -n "SELFTEST PASSED" testing/verify-installed-disk.py`.

## Planned behaviours covered

| Plan behaviour | Test (selftest case label) | Expects |
|---|---|---|
| A disk where the ESP type GUID is stamped on a LUKS volume prints no verdict banner today (early return at the `fat is None` check) | `LUKS carrying the ESP type GUID is NOT bootable (the July 2026 shape)` | exit 1, one `BOOT_NOT_BOOTABLE` line, one `ENC_UNKNOWN` line |
| An unpartitioned disk (no MBR 0x55AA signature) prints no verdict banner today | `an unpartitioned disk is NOT bootable` | exit 1, one `BOOT_NOT_BOOTABLE` line, one `ENC_UNKNOWN` line |
| A disk with a valid MBR but no GPT header at all (the `no usable GPT` early return, unreachable by any pre-existing case) | `an MBR signature with no GPT header is NOT bootable` (new fixture) | exit 1, one `BOOT_NOT_BOOTABLE` line, one `ENC_UNKNOWN` line |
| A GPT whose only partition is the LUKS root, so no partition carries the ESP type GUID (the `no EFI System Partition` early return, unreachable by any pre-existing case) | `a GPT with no ESP-type partition is NOT bootable` (new fixture) | exit 1, one `BOOT_NOT_BOOTABLE` line, one `ENC_UNKNOWN` line |
| Every other existing case must still print exactly one boot banner and one encryption banner with the correct text, so the new assertion doesn't just add new failure modes without re-checking the old passing paths | all 7 remaining pre-existing cases, each widened with its expected prefixes | exit code and banner prefixes as recorded in each case tuple |

All 11 cases (9 existing + 2 new) now carry the widened assertion; total
verdict pairs checked once the feature is implemented: 11, matching the plan's
"Total after the change: 11 cases, 11 verdict pairs."

## Planned behaviours NOT covered, and why

- **Printing the banners themselves** (`print_verdict()`, `not_bootable_line()`,
  `unknown_encryption_line()`, and wiring them into `inspect()`'s four early
  returns) — this is production code, explicitly the `implement` stage's job
  per the plan's "Files to touch" table ("Stage `implement`: print a verdict
  banner before all four early returns"). Not added here.
- **`docs/KNOWN_ISSUES.md` entry for task.md items 1-4 and the 6→7 measurement
  correction** — documentation, not a test, and the plan's own "Order of work"
  places it last, after the implementation and mutation-evidence steps ("Last,
  because it should describe what actually ended up unfixed"). Not written in
  this stage.
- **Mutation evidence** (deleting a `print_verdict()` call, swapping
  `unknown_encryption_line()` for `NOT ENCRYPTED:` wording) — plan step 5,
  explicitly tagged `(stage implement)`, and it requires the banners to exist
  first. Not performed here; the test assertions added in this stage are what
  will make that mutation evidence possible to produce later.
- **Items 1-4 of task.md** (`test-install-bootloader.sh`, the
  `security-monitor.sh` comment, the six unverified findings) — explicitly
  out of scope per the plan's "Will NOT do": "task.md is explicit ... Items
  1-4 appear below only under *Will NOT do*". No tests added for them.

## Confirmed red, for the right reason

Ran `python3 testing/verify-installed-disk.py --selftest` against the
**unmodified** `inspect()`/`Fat`/`parse_gpt` logic (only the self-test harness
above was changed):

```
$ python3 testing/verify-installed-disk.py --selftest
...
Self-test summary
============================================================
✓ a complete UEFI install is BOOTABLE and ENCRYPTED
✓ a FAT ESP with no bootloader is NOT bootable
✗ LUKS carrying the ESP type GUID is NOT bootable (the July 2026 shape) (expected exactly one boot verdict line, found 0: []; expected exactly one encryption verdict line, found 0: [])
✓ a LUKS2 root is NOT bootable by GRUB
✓ a loader only at EFI/<id>/grubx64.efi is BOOTABLE (9-char id, FAT short name NUBIFE~1)
✗ an unpartitioned disk is NOT bootable (expected exactly one boot verdict line, found 0: []; expected exactly one encryption verdict line, found 0: [])
✓ a FAT32 ESP with few clusters is BOOTABLE (cluster-count inference misreads it as FAT16)
✓ a bootable but unencrypted disk is BOOTABLE, not NOT BOOTABLE
✓ a FAT32 ESP with a non-zero RootEntCnt is BOOTABLE (FAT32 has no fixed root region; firmware ignores it)
✗ an MBR signature with no GPT header is NOT bootable (expected exactly one boot verdict line, found 0: []; expected exactly one encryption verdict line, found 0: [])
✗ a GPT with no ESP-type partition is NOT bootable (expected exactly one boot verdict line, found 0: []; expected exactly one encryption verdict line, found 0: [])
============================================================
SELFTEST FAILED: 4/11 case(s) disagreed
```
Exit code: `1`.

This is exactly the shape the plan's "Order of work" predicts:

- Step 1 predicted the widened assertion (alone, before adding any case) would
  go red on **exactly** the two cases named in the measurement correction —
  `LUKS carrying the ESP type GUID...` and `an unpartitioned disk...` — both of
  which fail here with `found 0` boot lines and `found 0` encryption lines
  (i.e. `inspect()` returns before printing anything), not a wrong-prefix
  mismatch. Confirmed.
- Step 2 predicted the two new fixtures would also go red, for the same
  "reaches an early return, prints nothing" reason, bringing the count to
  **4 of 11**. Confirmed: `an MBR signature with no GPT header...` and `a GPT
  with no ESP-type partition...` both fail with `found 0`/`found 0` too.

Cross-checked with the re-measurement commands from the plan, re-run against
this modified file (harness changes only, no production change):

```
$ python3 testing/verify-installed-disk.py --selftest > /tmp/log 2>&1; echo $?
1
$ grep -c -- "--- selftest:" /tmp/log
11
$ grep -cE "^BOOTABLE:|^NOT BOOTABLE" /tmp/log
7
$ grep -cE "^ENCRYPTED:|^NOT ENCRYPTED:" /tmp/log
7
```

11 cases now run (up from 9), and exactly 7 of 11 still print each banner
line today (the 2 original silent cases plus the 2 new fixtures making up the
missing 4) — consistent with the plan's corrected "7 of 9" baseline extended
by two more never-reachable-until-now cases, and with `SELFTEST FAILED: 4/11`
above.

Also ran the full project gate, unmodified except for this one file:

```
$ bash testing/run-gate.sh; echo $?
...
   disk verifier selftest: FAILED (exit 1)

GATE: FAIL
1
```

`testing/run-component-tests.sh` and the component suites it runs are
untouched by this diff and are not implicated in this stage's defect; the
gate's only red contributor is the disk-verifier selftest, as expected.

`python3 -c "import ast; ast.parse(open('testing/verify-installed-disk.py').read())"`
confirms the file still parses — every failure above is behavioural (missing
verdict output), not a syntax error or import failure.

## Confirmation

No production logic was added, modified, or stubbed: `inspect()`,
`parse_gpt()`, `Fat.__init__` and its methods, `bad()`/`ok()`/`info()`/
`unencrypted()`, the exit-code logic, and `main()`/the CLI are byte-for-byte
unchanged from before this stage (`git diff` shows edits only inside the
`# --- Self-test` section plus the five new banner-prefix constants, which are
inert string literals not referenced by any production code path yet). No
early return in `inspect()` was touched, so every case that is red above is
red because `inspect()` genuinely has not been given the fix yet — not because
a test was miswritten or a stub was added to force a pass. `verify_red` should
see `bash testing/run-gate.sh` exit 1 with `GATE: FAIL`, for this reason.
