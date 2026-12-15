# Tests written — stage `test` (pipeline `code`)

## Scope note

Plan item 7 has three parts (7a, 7b, 7c). Per the plan's explicit file
ownership table ("`_verdict()`, `_banner_lines()`, fixtures, `selftest()` case
list and assertion loop | 666–928 | **test** stage" vs. "`unknown_encryption_line()`,
`inspect()` and its four early returns | 131–143, 383–559 | **implement** stage"),
this stage touched only the test-owned region of
`testing/verify-installed-disk.py`, plus the shared constant block beside the
existing `BOOT_*`/`ENC_*` banner prefixes (lines 66–75) that the plan's "Order
of work" step 2 explicitly assigns to "7a, test side". No production code
(`unknown_encryption_line()`'s signature, its four call sites, or `inspect()`)
was touched — that is the implementer's job per the plan, and per this
pipeline's own rule that this stage writes tests only.

## Test files written

- `testing/verify-installed-disk.py` — this is the project's single
  implementation+selftest file (no separate `tests/` tree exists for this
  script; `CLAUDE.md`'s "Testing" section and `.orchestrator/project.yaml`'s
  gate both point at `testing/run-gate.sh`, which runs this file's
  `--selftest`). Matched the project's existing convention exactly: synthetic
  disk-image fixtures built in a tempdir, a `(label, path, expected_exit,
  expected_boot_prefix, expected_enc_prefix)` case-tuple list in `selftest()`,
  and a loop that asserts against the banner lines `inspect()` actually
  prints. No new framework introduced.

## Changes made (all inside the test-owned region, plus the one shared block)

1. **Four new module constants** beside the existing `BOOT_*`/`ENC_*` prefixes
   (lines 66–75 area): `ENC_UNKNOWN_WHY_NO_MBR`, `ENC_UNKNOWN_WHY_NO_GPT`,
   `ENC_UNKNOWN_WHY_NO_ESP`, `ENC_UNKNOWN_WHY_BAD_ESP`. Each is true at its
   call site, distinct from the other three, ≤55 chars, and makes no claim of
   "disk unreadable" at the two sites (`:428`, `:465`) where the disk
   demonstrably had already been read (GPT parsed and listed / ESP header
   read to diagnose the FAT failure).
2. **`_verdict()`** (7c): wrapped the capture in `try/finally` so
   `buf.getvalue()` is re-printed to the real stdout even when `inspect()`
   raises, before the exception re-propagates.
3. **`selftest()` case tuples**: widened from 5 to 6 fields, adding
   `expected_enc_reason` — one of the four `ENC_UNKNOWN_WHY_*` constants for
   the four `ENC_UNKNOWN` cases (`luks-as-esp` → `BAD_ESP`/`:465`,
   `blank` → `NO_MBR`/`:392`, `no-gpt` → `NO_GPT`/`:401`,
   `no-esp` → `NO_ESP`/`:428`), `None` for the other seven (prefix-only,
   never skipped).
4. **Assertion loop**: added an `elif expected_enc_reason is not None and
   expected_enc_reason not in enc_lines[0]` branch asserting the reason text
   against the first banner line (7a); wrapped the `_verdict()` call in
   `try/except Exception`, calling `traceback.print_exc()` and recording
   `f"inspect() raised {type(exc).__name__}: {exc}"` as that case's problem
   instead of letting the suite abort (7c).
5. Added `import traceback` (needed by #4).

No fixture or case was added, removed, or renamed — the count stays 11, as
`.orchestrator/plan.md`'s "Will NOT do" section requires.

## Planned behaviours covered

| Plan item | Test name / location | Currently |
|---|---|---|
| 7a: each of the four `ENC_UNKNOWN` call sites must state a reason that is true for *that* site, not one shared (partly false) reason | `selftest()` cases `"LUKS carrying the ESP type GUID is NOT bootable…"`, `"an unpartitioned disk is NOT bootable"`, `"an MBR signature with no GPT header is NOT bootable"`, `"a GPT with no ESP-type partition is NOT bootable"`, via the new `elif expected_enc_reason not in enc_lines[0]` assertion | **RED** — confirmed by running `python3 testing/verify-installed-disk.py --selftest`: `SELFTEST FAILED: 4/11`, all four failures reporting `expected encryption verdict to contain reason '<site text>', got 'ENCRYPTION UNKNOWN: the disk was unreadable before the LUKS scan ran, so this is'` — i.e. red for exactly the reason 7a names (one shared string still being emitted), not for an unrelated typo or import error. |
| 7c: `_verdict()` must not discard captured diagnostics when `inspect()` raises, and the assertion loop must record a raise as a failed case rather than aborting the suite | `_verdict()`'s `try/finally`; the assertion loop's `try/except Exception` | **No red of its own** — matches the plan exactly ("7c… has no red of its own"; no 12th case was added per "Will NOT do", since one would abort the pre-fix suite before its summary printed and would muddy the 7a red). Demonstrated instead by injection, per plan step 5: patched a throwaway copy's `inspect()` to `raise EOFError("injected-for-7c-demo")` at entry, ran its `--selftest`. Result: exit 1, full `Self-test summary` printed, all 11 cases recorded as failed with `inspect() raised EOFError: injected-for-7c-demo`, no bare traceback aborting the run. Copy deleted afterward; nothing in the tracked tree carries the injected line. |
| 7b: `run-gate.sh:19-24`'s comment understates the selftest count | — | **Not covered here, correctly.** This is a comment-only change to `testing/run-gate.sh`, not a test assertion — the plan says so explicitly ("7b: not demonstrable by a test… same class as task.md item 3. Verified by reading the diff"). It is outside the file-ownership table given to this stage (which covers only `testing/verify-installed-disk.py` lines 666–928 plus the shared constant block) and outside the gate's reach as "no test proves a comment accurate". Left for the implementer stage to edit per the plan's "Files to touch" table. |

## Planned behaviours NOT covered, and why

- **7b** — not a testable behaviour (see table above); belongs to the
  implementer's comment edit in `testing/run-gate.sh`, verified by hand
  against the measured `SELFTEST PASSED: 11/11` (now `SELFTEST FAILED: 4/11`
  until 7a's implementation side lands — the count 11 as a *denominator* is
  unchanged either way).
- **7a implementation side** (giving `unknown_encryption_line()` a `reason`
  parameter and passing the site-true constant at each of the four call
  sites) — this is production code inside `inspect()`/`unknown_encryption_line()`
  (lines 131–143, 383–559), explicitly owned by the implement stage. Writing
  it here would both violate "never add production code" and remove the red
  this stage exists to produce.
- **Items 1–4, and any `docs/KNOWN_ISSUES.md` change** — explicitly out of
  scope per the plan's "Will NOT do"; no new test or doc entry was added for
  them.

## Verification performed (read-only to the suite; demonstrations run against throwaway copies, not committed)

- `python3 -m py_compile testing/verify-installed-disk.py` → compiles clean.
- `python3 testing/verify-installed-disk.py --selftest` → **exit 1**,
  `SELFTEST FAILED: 4/11 case(s) disagreed`, all four failures showing the
  expected-reason-not-found message — the right kind of red.
- `bash testing/run-gate.sh` → **exit 1**, `GATE: FAIL`; the
  `components/*/tests` section still reports `component suites run: 4` /
  `PASS` (167 tests unaffected) — only the disk-verifier selftest went red,
  confirming this stage did not break anything outside its scope.
- 7c injection demo on a throwaway copy (`testing/.demo7c/verify-copy.py`,
  created, exercised, and deleted within this session — not present in the
  final tree) → confirmed the try/finally + catch-and-record behaviour works
  as designed before any implementation change exists to drive it.

## Confirmation

No production code was added or stubbed to force a pass. The four new
constants are currently unused by any call site (by design — that's exactly
what keeps the suite red until the implement stage wires them in).
`unknown_encryption_line()`, `inspect()`, and all four early-return call sites
are untouched. The only non-test-assertion change (`_verdict()`'s
`try/finally`) is itself test-harness code within this stage's owned line
range, has no effect on today's 11 passing-shape cases (none of them raise),
and does not make any currently-red assertion green.
