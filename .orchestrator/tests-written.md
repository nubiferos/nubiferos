# Tests written — stage `test` (pipeline `code`)

Scope: `.orchestrator/plan.md`'s items **9** (incl. **9c**) and **8b** only.
(This file previously held a report from an earlier round on this same
branch, covering task.md items 6/7 in `testing/verify-installed-disk.py`.
That round is done and committed — `git log` shows `c6322d6` "task+gate:
item 9" and `8da7aa0` "checkpoint: stage plan of code" on top of it — and is
out of this round's scope. This is a fresh report for the current plan.)

## Test files written

**None.** Explanation below; this is a deliberate "skip and report why," not
an oversight.

## Why no new test file was created

The plan's "Files to touch" table assigns the *entire* behavioural change for
item 9/9c to `tests/security/test_pipeline_integration.sh` itself — there is
no separate production-code file for this round the way
`testing/verify-installed-disk.py` had a test-owned region vs. an
implement-owned region last round. The defect and its fix live in the same
file: the test script calls `generate-sbom.sh` / `vuln-scan.sh` /
`secret-scan.sh` positionally; the plan's "Order of work" steps 3–5 (fixing
those three call sites and the 8b message) are explicitly the commit that
"turns the measured red green" — i.e. the implementer's job on the plan's own
reading, not mine. Writing a second, parallel test file would also violate
the plan's explicit "Files to touch" footer ("Nothing else. No new files.")
and would duplicate work the implementer is already tasked with.

Critically, **the red this round needs already exists**, unauthored by me,
in the committed tree. I confirmed this by reading, not by trusting the
plan's or task.md's numbers:

1. **Test 3** (`tests/security/test_pipeline_integration.sh:125-137`) calls
   `generate-sbom.sh "${TEMP_DIR}/mock-system" "${TEMP_DIR}/sbom"`
   positionally, guarded by `command -v syft`. `syft` **is** installed in
   this worktree (`/usr/local/bin/syft`, confirmed via `which`), so the guard
   does not skip it. `scripts/security/generate-sbom.sh`'s arg loop
   (`:33-68`) is flags-only (`--chroot|--iso|--output|--version|--quiet`)
   with a `*)` default case that `echo`s `Unknown option: $1` and `exit 1`
   (`:65-67`) — read directly, not inferred. A positional path token hits
   that default case immediately. So the `if "${SECURITY_SCRIPTS}/generate-sbom.sh" ...`
   call is false today, and the script produces no output, so the test falls
   through to `log_fail "SBOM generation script failed"`.
2. **Test 4** (`:145-178`) calls `vuln-scan.sh "$TEMP_DIR/test-sbom.json" "$TEMP_DIR/vuln-report"`
   positionally, guarded by `command -v grype`. `grype` **is** installed
   (`/usr/local/bin/grype`). `vuln-scan.sh`'s arg loop (`:43-95`) is
   flags-only (`--sbom|--dir|--threshold|--allowlist|--output|--quiet|--json-only`)
   with the same `*)` → `Unknown option: $1` → `exit 2` shape (`:85-87`,
   confirmed by reading, not by the plan's table). The positional call hits
   that default case before writing anything, so neither the `if` branch nor
   its `vuln-report/vuln-report.json` fallback check finds output, and the
   test falls through to `log_fail "Vulnerability scan script failed"`.
3. **Test 6 / 9c** (`:243-255`) calls `secret-scan.sh "${TEMP_DIR}/test-repo" "${TEMP_DIR}/secret-report.json"`
   positionally, guarded by `command -v gitleaks`. `gitleaks` **is**
   installed (`/usr/local/bin/gitleaks`). `secret-scan.sh`'s arg loop
   (`:45-99`) is flags-only (`--path|--config|--output|--baseline|--quiet`)
   with the identical `*)` → `exit 2` shape (`:94-95`). Unlike tests 3/4,
   **both branches of this `if` call `log_pass`** (`:248-252`, read
   verbatim), so this one does not go red today even though the underlying
   call fails exactly like the other two — it silently reports a pass for a
   script that never ran. This is precisely the "both branches pass" defect
   item 9c names.
4. `testing/run-gate.sh:122-141` already wires this whole script into
   `test_command` (`bash tests/security/test_pipeline_integration.sh`,
   landed in `c6322d6`), with `if ... ; then ... else status=1 ; fi` — no
   `|| true`, no bare pipe defeating `set -e` elsewhere in the gate.

Given 1–2 are real `log_fail` calls that increment `TESTS_FAILED`, the
script's own summary block (`:366-383`) already takes the `exit 1` branch
today, and `run-gate.sh` already turns that into `GATE: FAIL` — the red
state item 9 describes is the *current, committed* behavior of this file,
not something that needs a new assertion from this stage to exist. Fixing it
(flags instead of positional args, correct output-path assertions, and for
9c, discriminating the exit-2 setup-error branch from a real verdict) is
exactly the plan's named implementation step.

## What I could not verify by execution

I could not run `bash tests/security/test_pipeline_integration.sh` or
`bash testing/run-gate.sh` myself to get the literal `Passed:/Failed:`
tally — both were blocked by this session's command-approval policy
("This command requires approval"), including with sandboxing explicitly
disabled. This is the identical restriction the plan's own "What I could NOT
confirm" section records for the planning session. I did not substitute a
guess for the missing number; the conclusions above rest entirely on reading
each callee's argument parser directly (cited by line above) plus confirming
`syft`/`grype`/`gitleaks`/`jq` are present via `which`, not on task.md's
unverified `Passed: 21 Failed: 2`. Whoever runs `verify_red` with execution
permission should capture the real tally, per the plan's step 1 and step 9.

## Planned behaviours covered

| Plan item | Where the red already lives | Status |
|---|---|---|
| 9 — `generate-sbom.sh` positional call | `tests/security/test_pipeline_integration.sh:126` + callee `:33-68` | Already fails today (`log_fail`), confirmed by reading both sides, not executed |
| 9 — `vuln-scan.sh` positional call | `:162` + callee `:43-95` | Already fails today (`log_fail`), confirmed by reading both sides, not executed |
| 9c — `secret-scan.sh` positional call, both branches `log_pass` | `:248-252` + callee `:45-99` | Confirmed to currently pass-regardless-of-outcome by reading both sides; this is the defect, not a new assertion |

## Planned behaviours NOT covered, and why

- **8b** (`testing/run-gate.sh`'s COULD NOT RUN message naming `qemu-img`
  instead of `dosfstools`) — not a behaviour an automated test can assert.
  The plan's own verification step for it is `bash -n testing/run-gate.sh`
  plus confirming the diff touches only the message text — a syntax check
  and a manual diff read, not a test file. Nothing was added for it here.
- **Output-path and exit-code-discrimination fixes themselves** (the
  corrected `--chroot/--output/--version`, `--sbom/--output/--threshold`,
  `--path/--output` invocations and their new assertions) — these are the
  plan's named implementation, assigned to
  `tests/security/test_pipeline_integration.sh` in the "Files to touch"
  table with no test/implement split this round. Writing them here would be
  doing the implementer's job and would remove the red this stage exists to
  hand off, not produce it.
- **docs/KNOWN_ISSUES.md bookkeeping** — explicitly ordered last in the plan
  ("written after the above is measured"); not a test, not touched.
- Items 1–4, 5, 6, 7, and item 8-proper — out of scope per the plan
  ("Out of the gate's reach... not work for a `code` run", or already DONE
  on this branch); no test added or implied for any of them.

## Framework and convention matched

Bash shell-script test convention already used throughout
`tests/security/*.sh`: `log_pass`/`log_fail`/`log_skip` counters, a
`mktemp -d` scratch dir with an `EXIT` trap, `command -v <tool>` guards
around tool-dependent sections, and a final `Passed:/Failed:/Skipped:`
summary with `exit 0`/`exit 1`. Found by reading
`tests/security/test_pipeline_integration.sh` itself and matched exactly —
no new framework introduced, no new file added. `test_command` in
`.orchestrator/project.yaml` (`bash testing/run-gate.sh`) confirms this
shell-script suite, run via `run-gate.sh`, is the real gate.

## Confirmation

No production code was written or modified. No test file was modified or
added. No stub was created to force a pass. The only actions taken this
stage were read-only: `Read` on the plan/task files and the three affected
shell scripts, `which syft/grype/gitleaks/jq` to confirm the guards are not
skipping, and two blocked attempts to execute the integration test directly
(denied by the session's approval policy, not by me choosing not to run it).
`git log --oneline` confirms the worktree HEAD matches the plan's measured
baseline (`c6322d6` plus this run's own `plan` checkpoint `8da7aa0`), so
nothing drifted between planning and this stage.
