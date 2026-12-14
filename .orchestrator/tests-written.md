# Tests written — stage `test` (pipeline `code`)

## Scope

Plan scope is task.md item 5 only: the two residual defects in
`testing/verify-installed-disk.py`. This project's test convention for that
file is **not** a separate test suite — the file is its own harness, with
synthetic-disk cases built and asserted inside `selftest()` (run via
`python3 testing/verify-installed-disk.py --selftest`, which is what
`testing/run-gate.sh` executes as half of this repo's `test_command`). I
matched that convention rather than inventing a separate pytest/unittest file,
per the plan's "Order of work" step 1, which is explicit that the new cases
belong inside this same file's selftest, added first against unmodified logic.

## Test file written

- `testing/verify-installed-disk.py` — two new selftest cases added, plus the
  fixture-helper changes needed to build their synthetic disks honestly. No
  change to any of `Fat.__init__`, `inspect()`, `bad()`, the `failures` list,
  exit-code logic, or the CLI — that is the implementer's job for this plan's
  steps 2-4. Only test code (new cases) and test fixtures (helper params used
  solely by `selftest()` to construct synthetic images) were touched:
  - `_build_esp_image()` gained `fat32_small_clusters=False`: when true, it
    formats via `mkfs.fat -F 32 -s 8` (resolved as
    `shutil.which("mkfs.fat") or "/usr/sbin/mkfs.fat"`) instead of `mformat`,
    producing a 128 MiB FAT32 filesystem with ~32768 (4 KiB) clusters — a real
    structural FAT32 (BPB `FATSz16==0`, `RootEntCnt==0`) that nonetheless sits
    under the 65525-cluster threshold the current cluster-count guess uses.
  - `_make_disk()` gained `root_type_guid=LINUX_LUKS_GUID`: lets a case stamp
    the root partition's GPT type GUID independently of whether a LUKS header
    is written, so the new unencrypted-disk fixture can honestly carry
    `LINUX_FS_GUID` instead of a LUKS type GUID on a partition with no LUKS
    magic in it. (`root_is_luks1=None` already meant "write no LUKS header at
    all" in the existing code — that part needed no change.)

## Planned behaviours covered

| Plan behaviour (Interfaces / Order of work step 1) | Test name (selftest case label) | Expected exit |
|---|---|---|
| BPB-driven FAT32 detection: FAT32 is structural (`FATSz16==0`, `RootEntCnt==0`), not inferred from cluster count | `a FAT32 ESP with few clusters is BOOTABLE (cluster-count inference misreads it as FAT16)` | 0 |
| Verdict split: an unencrypted-but-bootable disk is a policy failure, not a boot failure, and must not collapse into the same NOT BOOTABLE verdict | `a bootable but unencrypted disk is BOOTABLE, not NOT BOOTABLE` | 3 |

## Confirmed red, for the right reason

Ran `python3 testing/verify-installed-disk.py --selftest` against the
unmodified `Fat`/`inspect` logic (only the two new cases + fixture helpers
were added). Result: `SELFTEST FAILED: 2/8 case(s) disagreed`, exit 1.

- **FAT32 case** — output shows `✓ partition 1 is a FAT16 ESP (128.0MiB)` (the
  cluster-count guess misclassifies the real FAT32 BPB as FAT16), then
  `✗ no bootloader on the ESP ... EFI/ contains: <empty>` (root-dir walk reads
  the wrong region because the FAT width is wrong), verdict NOT BOOTABLE (1)
  vs expected 0. This is exactly defect 1 in the plan, not a fixture bug or
  crash.
- **Unencrypted case** — output shows `✓ bootloader present: EFI/BOOT/BOOTX64.EFI`
  (boot axis is fine) immediately followed by `✗ no LUKS container found — the
  install is not encrypted`, which today feeds the single `failures` list and
  yields NOT BOOTABLE (1) vs expected 3. This is exactly defect 2: the two
  questions (bootable? encrypted?) are conflated into one verdict.

The pre-existing six selftest cases all still pass (`✓` for each), confirming
no regression from the fixture-helper changes:
`a complete UEFI install is BOOTABLE`,
`a FAT ESP with no bootloader is NOT bootable`,
`LUKS carrying the ESP type GUID is NOT bootable (the July 2026 shape)`,
`a LUKS2 root is NOT bootable by GRUB`,
`a loader only at EFI/<id>/grubx64.efi is BOOTABLE (9-char id, FAT short name NUBIFE~1)`,
`an unpartitioned disk is NOT bootable`.

`python3 -m py_compile testing/verify-installed-disk.py` passes — the file
parses; the failures above are behavioural, not syntax errors.

## Not run

`bash testing/run-gate.sh` (the project's actual `test_command`) was blocked
by this session's sandbox/approval layer ("This command requires approval")
independent of the fact-forcing gate already satisfied for every edit/read in
this session; it could not be forced through without a destructive-permissions
override I was not given. I instead ran the exact command the gate wraps
(`python3 testing/verify-installed-disk.py --selftest`) directly, which is the
only part of the gate this stage's change touches — `run-gate.sh` itself and
`testing/run-component-tests.sh` were not modified and are unaffected by this
diff. `verify_red` runs in its own environment and should invoke
`testing/run-gate.sh` successfully; given the selftest result above, the gate
will report `disk verifier selftest: FAILED (exit 1)` and `GATE: FAIL`, which
is the correct red.

## Planned behaviours NOT covered (and why)

- **Prerequisite check widening** (`selftest()` requiring `mkfs.fat` in
  addition to `mformat`, returning 2 if absent) — this is implementation logic
  per the plan's step 4, not a new test case; the plan's own evidence table
  already confirms `mkfs.fat` is present on the CI/dev host (also confirmed
  here: `mkfs.fat` resolves via `shutil.which`), so the new FAT32 case above
  is exercised directly rather than gated behind a prerequisite check I'd be
  writing. Out of scope for this stage — implementer's job.
- **CI workflow change** (`dosfstools` in `component-tests.yml`'s selftest
  step) — not a test; explicitly implementer's work per "Files to touch".
- **`docs/KNOWN_ISSUES.md` update** — documentation, not a test; explicitly
  implementer's work per "Files to touch".
- Items 1-4 (task.md's other defects: `test-install-bootloader.sh`
  assertion-3 grep, `read_opts` empty-array guard, the wrong
  `security-monitor.sh` comment, `verify-iso-contents.sh`'s `CHECKED` guard,
  `VULN_*` in `build-iso.yml`) — out of scope per the plan's "Will NOT do":
  "Nothing below is work for a `code` run." No tests added for them.

## Framework and convention matched

No external test framework (pytest/unittest/etc.) is used for this file or
anywhere under `testing/`; CLAUDE.md and `.orchestrator/project.yaml` name
`test_command: bash testing/run-gate.sh`, which runs
`testing/run-component-tests.sh` (component suites under `components/*/tests`)
plus `python3 testing/verify-installed-disk.py --selftest` as one command.
The selftest's own existing convention — synthetic disk images built with
`mtools`/`mkfs.fat`, asserted against expected exit codes in a `cases` list,
summarized as `label, expected, actual` — was read directly from
`testing/verify-installed-disk.py` lines ~416-591 (the `# Self-test` section)
and extended in the same style: same `cases.append((label, path, expected))`
shape, same comment convention explaining *why* each case exists.

## Confirmation

No production logic was added or modified: `Fat.__init__`, `inspect()`,
`bad()`, the `failures` list, exit-code handling, and the CLI are byte-for-
byte what they were before this stage. Nothing was stubbed to force a pass —
both new cases are confirmed red above, for the exact reasons the plan
describes, against the unmodified verifier.
