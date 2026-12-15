# Plan — stage `plan` (pipeline `code`)

## Scope

`.orchestrator/task.md` **item 7 only** — the three amendments the `pr-reviewer`
left open on item 6 (run `20261215T003946-code-438cf0`, verdict AMEND, report
still open at `.reviews/pr-reviewer.md`):

- **7a** `unknown_encryption_line()` states a reason that is false at 2 of its 4
  call sites.
- **7b** `testing/run-gate.sh:19-24` understates the selftest it gates (says
  nine, suite reports 11), inside the comment that documents that staleness.
- **7c** `_verdict()` discards the captured diagnostics when `inspect()` raises.

Items 5 and 6 are marked DONE in task.md and reproduce as done here. Items 1–4
are declared "Out of the gate's reach — tracked here, verified by hand" and are
explicitly "not work for a `code` run"; they are already recorded in
`docs/KNOWN_ISSUES.md` under *🟡 HIGH: Four "Checks That Cannot Fail" Remain
Open, Outside the Gate's Reach* (verified: lines 15–124), so the Definition of
Done's documentation requirement is already satisfied for them and needs no new
entry from this run.

### Measured on this worktree before planning (not taken on trust)

```
git log --oneline -1                                  -> fd69c47
python3 testing/verify-installed-disk.py --selftest   -> exit 0, SELFTEST PASSED: 11/11
grep -n "nine verdicts" testing/run-gate.sh           -> :19
```

So 7b's premise holds exactly: the gate comment says nine, the suite reports 11.
Prerequisites are present on this host (the two `mkfs.fat` cases ran, so
`mtools` and `dosfstools` are installed — the selftest would have exited 2
otherwise).

### One structural fact that governs the whole plan

`testing/verify-installed-disk.py` holds **both** the implementation and its
test harness in one file. The split that matters for the pipeline:

| Region | Lines | Owner |
|---|---|---|
| `ENC_*`/`BOOT_*` banner constants | 66–75 | shared contract |
| `unknown_encryption_line()`, `inspect()` and its four early returns | 131–143, 383–559 | **implement** stage |
| `_verdict()`, `_banner_lines()`, fixtures, `selftest()` case list and assertion loop | 666–928 | **test** stage |

The implement stage must not loosen, delete or re-word any assertion in
`selftest()` to go green — in particular not the per-call-site reason
assertions 7a adds, which are the whole point of 7a ("the selftest must assert
the reason text, not just the `ENCRYPTION UNKNOWN:` prefix, or this reverts
silently"). The way to green is to make each call site pass its own true reason.

## Files to touch

| Path | Change |
|---|---|
| `testing/verify-installed-disk.py` | 7a: add four per-site reason constants next to the existing banner constants; give `unknown_encryption_line()` a `reason` parameter; pass the site-true reason at each of the four call sites (`:392`, `:401`, `:428`, `:465`). 7a (test side): extend each selftest case tuple with an expected reason and assert it against the emitted encryption banner line. 7c: wrap `_verdict()`'s capture in `try/finally` so captured output is re-printed even when `inspect()` raises, and catch a raising case in the assertion loop so it is recorded as a failed verdict instead of aborting the suite. |
| `testing/run-gate.sh` | 7b: in the `verify-installed-disk.py --selftest` bullet (lines 19–28), remove the hand-maintained count **and** the hand-maintained enumeration of cases; state instead that the case list lives in `selftest()` and that the count is derived at runtime by the existing `SELFTEST PASSED: N/N` grep at `:97`. Keep the historical "this said six while the suite reported 8/8" sentence — it is the reason the number is no longer written here. Comment-only; no executable line changes. |

Nothing else. No new files. No `docs/KNOWN_ISSUES.md` change (see *Will NOT do*).

## Interfaces added or changed

```python
# testing/verify-installed-disk.py — new module constants, beside BOOT_*/ENC_* (66-75).
# One per early-return site. Each must be (a) true at its site, (b) distinct from
# the other three, (c) short enough to sit on the banner's FIRST line after the
# "ENCRYPTION UNKNOWN: " prefix (<= ~55 chars), (d) free of any claim that the
# disk was unreadable at the two sites where it demonstrably was read.
ENC_UNKNOWN_WHY_NO_MBR: str   # :392 — no MBR 0x55AA: nothing was read past sector 0
ENC_UNKNOWN_WHY_NO_GPT: str   # :401 — GPT would not parse, so no partition was located
ENC_UNKNOWN_WHY_NO_ESP: str   # :428 — GPT parsed and partitions listed; boot path failed first
ENC_UNKNOWN_WHY_BAD_ESP: str  # :465 — same, plus: LUKS magic here was read only to explain the ESP failure

# changed signature — was unknown_encryption_line()
def unknown_encryption_line(reason: str) -> str:
    """ENCRYPTION UNKNOWN banner. `reason` goes on the FIRST line, directly
    after the prefix; the shared, always-true tail ('not a finding of "not
    encrypted" — nothing scanned it') continues on indented lines below."""

# changed call sites, one argument each
inspect() :392 -> print_verdict(not_bootable_line(), unknown_encryption_line(ENC_UNKNOWN_WHY_NO_MBR))
inspect() :401 -> print_verdict(not_bootable_line(), unknown_encryption_line(ENC_UNKNOWN_WHY_NO_GPT))
inspect() :428 -> print_verdict(not_bootable_line(), unknown_encryption_line(ENC_UNKNOWN_WHY_NO_ESP))
inspect() :465 -> print_verdict(not_bootable_line(), unknown_encryption_line(ENC_UNKNOWN_WHY_BAD_ESP))

# selftest case tuple — widened from 5 fields to 6
# (label, path, expected_exit, expected_boot_prefix, expected_enc_prefix, expected_enc_reason)
#   expected_enc_reason is one of the four ENC_UNKNOWN_WHY_* constants for the
#   four UNKNOWN cases (luks-as-esp, blank, no-gpt, no-esp) and None for the
#   other seven. None means "assert the prefix only", never "skip the case".

# _verdict() — signature unchanged, (exit_code, stdout); behaviour changed:
#   captured output is re-printed in a `finally`, then the exception re-raised.
```

Unchanged on purpose, because other things depend on them: exit codes 0/1/2/3;
the `BOOT_*`/`ENC_*` prefixes; the `SELFTEST PASSED: N/N verdicts correct`
summary line that `run-gate.sh:97` greps; `--selftest`'s exit 2 on a missing
prerequisite.

## Order of work

1. **7b first — it is comment-only and independent.** Doing it first keeps it
   out of the way of the red/green sequence, and it cannot affect either. Verify
   with `bash -n testing/run-gate.sh` and by confirming the diff touches only
   comment lines.
2. **7a, test side (the red).** Add the four reason constants, widen the case
   tuple, and assert `expected_enc_reason in enc_lines[0]` for the four UNKNOWN
   cases. With `unknown_encryption_line()` still emitting one shared string,
   this must go red — report which cases and with what message. This is what
   makes `verify_red` fail for the right reason; 7b and 7c cannot produce a red,
   so if this assertion is not in place the gate has nothing to go red on.
3. **7a, implementation side (the green).** Add the `reason` parameter and pass
   the site-true constant at each of the four call sites. Re-run: 11/11.
   Two constraints while writing the banner text:
   - `_banner_lines()` matches on `lstrip().startswith(prefix)`, and the loop
     requires **exactly one** encryption line per case. No continuation line may
     begin with `ENCRYPTED:`, `NOT ENCRYPTED:` or `ENCRYPTION UNKNOWN:` after
     lstripping — the existing continuation starts lowercase `not a finding…`
     for exactly this reason. Keep that property.
   - The reason must land on the first banner line, otherwise the simple
     `in enc_lines[0]` assertion in step 2 cannot see it.
4. **7c.** `try/finally` in `_verdict()` around the capture, re-printing
   `buf.getvalue()` before the exception propagates (the `redirect_stdout`
   context exits before the `finally` body, so the re-print reaches the real
   stdout). Then, in the assertion loop, catch `Exception` from `_verdict()`,
   `traceback.print_exc()`, and append
   `f"inspect() raised {type(exc).__name__}: {exc}"` as that case's problem so
   the suite still prints its summary and still reports `SELFTEST FAILED: n/N`.
   A crash must be reported as a failed case — never as a pass, and never as a
   verdict about the disk. Last because it is pure diagnostics and has no red of
   its own; doing it earlier would blur the step-2 red.
5. **Demonstrate each touched check can fail, per the Definition of Done.**
   Inject into a **copy**, confirm the non-zero exit, delete the copy:
   - 7a: swap the reasons passed at `:428` and `:465` → two cases red with
     "expected encryption verdict … reason" messages. Also re-confirm the
     reviewer's own mutation still bites: replace one site's
     `unknown_encryption_line(...)` with a literal `NOT ENCRYPTED:` line → red.
   - 7c: `raise EOFError("injected")` at the top of `inspect()`. Before the
     step-4 change: bare traceback, no per-case diagnostics, no summary. After:
     the captured diagnostics print, the case is recorded, exit 1 with a summary.
   - 7b: not demonstrable by a test (no test proves a comment accurate — same
     class as task.md item 3). Verified by reading the diff against the measured
     `SELFTEST PASSED: 11/11`.
6. **`bash testing/run-gate.sh`** — the pipeline's gate, per
   `.orchestrator/project.yaml:34`. Must end `GATE: PASS` (component suites
   167 tests + selftest 11/11).
7. **Record the numbers you measured** in the implement stage's own notes, not
   as a claim copied from here. If the count ever stops being 11, 7b's premise
   says do not hand-write the new number into `run-gate.sh`.

## Will NOT do

- **Add, remove or rename any selftest fixture or case.** The count stays 11.
  `docs/KNOWN_ISSUES.md:118-124` and `.orchestrator/tests-written.md` both quote
  11/11; changing the number would make two documents stale to fix a complaint
  about a stale number. Item 7 asks for nothing new to be covered.
- **A 12th case for 7c.** A fixture that makes `inspect()` raise is buildable —
  a GPT header whose `entries_lba` points past EOF raises `EOFError` from
  `read_at()` inside `parse_gpt()`, and only `ValueError` is caught at `:399` —
  but adding it would abort the pre-fix suite before its summary printed, which
  muddies the step-2 red that `verify_red` depends on. It is also a different
  defect (an uncaught `EOFError` path) from the one 7c describes. task.md's
  Definition of Done explicitly accepts "a mutation or an injected failure" as
  the demonstration, which step 5 does. If that `EOFError` path is to be closed,
  it belongs in a new task.md item, not here.
- **Hoist the LUKS scan above the early returns** so the four sites could print
  a real encryption verdict. The pr-reviewer called the existing decision not to
  "sound and well argued"; 7a is about the stated reason, not the verdict.
- **Change any exit code**, including inventing one for "not bootable,
  encryption unknown" — task.md forbids it explicitly.
- **Touch the `SELFTEST PASSED: N/N` contract or the `grep` at
  `run-gate.sh:97`.** 7b is satisfied by deleting a hand-maintained number, not
  by relaxing the runtime check that derives it.
- **Any new `docs/KNOWN_ISSUES.md` entry.** Items 1–4 are already recorded there
  with their evidence; item 7 is being fixed, not deferred. If any of 7a/7b/7c
  is left unfixed, that one must be added there with its evidence before the run
  is called done.
- **Anything under `components/`, `scripts/`, `configs/`, `brand/`,
  `packaging/`, `build/build-debs.sh` or `build/publish-repo.sh`.** Confirmed at
  `.github/workflows/publish-packages.yml:5-13`: those are the trigger paths for
  the package publisher, which versions every package `-build.<run>` and ships
  it to installed machines via the six-hourly updater. `testing/**` is not among
  them, so this plan's blast radius is nil.
- **Wire `build/setup-calamares-minimal.sh` into anything** (CLAUDE.md
  prohibition; a CI guard enforces it).
- **Items 1–4, and widening the gate.** task.md settles both: items 1–4 cannot
  go red under this gate, and `tests/security/*.sh` would be "adding more checks
  that cannot fail".

## CLAUDE.md claims I could not confirm against the repo

- **`.kiro/specs/modern-cloud-auth/`** does not exist. CLAUDE.md names it twice
  (the "Current Focus" spec pointer); `.kiro/specs/` contains only
  `custom-linux-distro`. The pr-reviewer flagged the same thing. Nothing in this
  plan depends on it, but the pointer is dead.
- Every other path CLAUDE.md names that this plan relies on was verified to
  exist: `installer/calamares/{settings.conf,modules/{bootloader,fix-dev-mounts,partition}.conf}`,
  `scripts/grub-install-luks-wrapper.sh`, `build/build-iso.sh`,
  `.github/workflows/build-iso.yml`, `docs/KNOWN_ISSUES.md`, `docs/fixes/`.
- CLAUDE.md's "Testing / Quick Test Cycle" says "Push to `trunk` triggers
  GitHub Actions build", which its own *ISO Build Policy* section contradicts
  ("Pushes NEVER trigger ISO builds"). Not load-bearing here — this run touches
  only `testing/**` and triggers neither — but the two sections disagree.
- Neither `.orchestrator/task.md` nor `CLAUDE.md` carried a truncation warning,
  so both were read in full.
