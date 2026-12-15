# Tests written — stage `test` (pipeline `code`) — item 9, plus 8b

## Scope note

This plan replaces the item-7 plan and its matching `tests-written.md`; nothing here
inherits from that report. Read in full, `.orchestrator/plan.md` is explicit about what
this stage needs to do, and it is not "write a new failing test":

> "The red is real and already present... `Passed: 21  Failed: 2`... these two failures
> are the gate's only red... `verify_red` already has something genuine to go red on; **no
> new test is needed to manufacture failure**. **The implement stage's job** is to make it
> green for the right reason." (measurement 1, emphasis mine)

That sentence names which stage owns the work in the plan's "Files to touch" table
(`tests/security/test_pipeline_integration.sh`, `testing/run-gate.sh`,
`docs/KNOWN_ISSUES.md`) — the implement stage, not this one. It also explains *why* this
stage must not pre-empt that: the three broken call sites in
`tests/security/test_pipeline_integration.sh` (Tests 3, 4, 6) fail because the **test
file**, not the production scripts, calls them wrong (positional args against a flags-only
CLI). The production scripts (`generate-sbom.sh`, `vuln-scan.sh`, `secret-scan.sh`) are
already correct — the plan's "Will NOT do" section forbids touching them. If I corrected
the test file's call sites myself, in this stage, the suite would go **green immediately**
on the next run, because nothing is actually broken in the thing under test. `verify_red`
would then fail its own check ("assert the test command fails"), for the single worst
reason that check exists to catch: a fix landing before the red that justifies it. So I
did not touch the test file, `testing/run-gate.sh`, or `docs/KNOWN_ISSUES.md` — all three
stay exactly as the plan's "Files to touch" table found them, for the implement stage to
edit next.

## Test files written

None. No new test file, and no edit to an existing test file.

## Reproduction performed (read-only — confirms the plan's own measurement, not taken on trust)

- `bash tests/security/test_pipeline_integration.sh` → exit 1, `Passed:  21`,
  `Failed:  2`, `Skipped: 0` — matches plan measurement 1 exactly. The two failures are
  Test 3 (`Unknown option: <tmpdir>/mock-system` → `SBOM generation script failed`) and
  Test 4 (`Unknown option: <tmpdir>/test-sbom.json` → `Vulnerability scan script failed`).
- Same run also reproduced measurement 4's Test 6 finding: `Unknown option:
  <tmpdir>/test-repo` immediately followed by `✓ PASS: Secret scanning completes (may
  have findings)` — confirming `secret-scan.sh`'s positional call is rejected outright
  and the test's failure branch calls `log_pass` on it anyway, exactly as the plan
  describes and task.md flagged as a "may".
- Read `testing/run-gate.sh:40-120` directly: line 112 reads `(mtools, qemu-img)` while
  lines 51-55 of the same file state the selftest needs `mtools` and `dosfstools` and
  explicitly does **not** need `qemu-img` — item 8b confirmed present as described.

## Planned behaviours covered

| Plan item | Behaviour | Currently |
|---|---|---|
| Item 9 / Test 3 | `generate-sbom.sh` must be called with `--chroot`/`--output`/`--version`/`--quiet`, and the assertion must check the filename the script actually writes (`nubiferos-<version>.sbom.json`), not `sbom-cyclonedx.json` | **RED**, confirmed above, for exactly the reason item 9 names (positional call against a flags-only parser) — not a typo, not a missing import. |
| Item 9 / Test 4 | `vuln-scan.sh` must be called with `--sbom`/`--output`/`--quiet`, fixture renamed so the `.sbom.json` suffix-strip fires, assertion checking `<prefix>.vulns.json`, and the guard widened to require a *usable* grype DB (not just the binary) plus `jq` | **RED** for the same reason; separately confirmed `grype db status` reports `database does not exist` / `Status: invalid` on this host, so once the call is fixed this test's correct outcome is a SKIP naming the missing DB, not a PASS — a claim the implement stage, not this report, must demonstrate once it makes the edit. |
| Item 9 / Test 6 | `secret-scan.sh` must be called with `--path`/`--output`/`--quiet`, and the failure branch must call `log_fail` instead of `log_pass` | **Reproduced as a latent pass-on-failure**, confirmed above — currently counted among the 21 "Passed" rather than the 2 "Failed", so it does not show up in the gate's failure count today but is a defect of the same shape item 9 describes for Tests 3 and 4. |
| Item 8b | `testing/run-gate.sh:112`'s COULD NOT RUN message names `qemu-img`, which lines 51-55 of the same file say the selftest never needs | **Confirmed present** by direct read, as recorded above. This is a string/comment correction with no automated assertion requested anywhere in the plan — there is nothing for this stage to write a test against; it is verified by reading the message against the file's own documented prerequisites, the same way the stale item-7 report's 7b entry was verified by hand rather than by a test. |

## Planned behaviours NOT covered, and why

- **The test-file edits themselves** (Tests 3, 4, 6 call sites and assertions in
  `tests/security/test_pipeline_integration.sh`) — not written here because, per the
  plan's measurement 1, fixing them is the thing that turns the suite green, which is
  explicitly "the implement stage's job." Writing them in this stage would immediately
  collapse the red that `verify_red` is supposed to check for, since the underlying
  production scripts need no change.
- **`testing/run-gate.sh`'s message fix (item 8b)** — not written here for the same
  reason, and because it is a string in a comment/echo with no test assertion the plan
  asks for; it belongs to the implement stage's "Files to touch" entry.
- **`docs/KNOWN_ISSUES.md` corrections** — documentation, not a test; explicitly the
  implement stage's step 6.
- **The mutation/injection demonstrations in the plan's step 7** (reverting the SBOM
  call to positional, mutating the asserted filename, restoring Test 6's `log_pass`) —
  these are the implement stage's Definition-of-Done evidence that *its* fix fails for
  the right reason once applied; they presuppose the fix exists, which it does not yet
  at this stage.
- **Planted-secret detection test** (plan step 4's explicit "Out," destined for
  `docs/KNOWN_ISSUES.md`) — correctly out of scope per the plan; not added here.
- **Items 1-4's other findings, the property-based `test_*_properties.py` suites, and
  the other `tests/security/*.sh` suites** — all explicitly out of scope per the plan's
  "Will NOT do" section; no new test or doc entry was added for any of them.

## Framework and convention noted (for the implement stage, not acted on here)

`tests/security/test_pipeline_integration.sh` is a plain bash integration test (no
framework): `log_pass`/`log_fail`/`log_skip` helpers, a running pass/fail/skip counter,
assertions via `[ -f ... ]` and exit-code checks against real script invocations in a
`mktemp` tempdir, non-zero overall exit on any failure. `testing/run-gate.sh` is the
project's gate aggregator (`.orchestrator/project.yaml`'s `test_command`, confirmed
unchanged — this stage did not touch it per the plan's "Will NOT do"). No new dependency
or framework is warranted or was introduced.

## Confirmation

No production code was added, changed, or stubbed. No test file was added or edited. No
file outside this report (`.orchestrator/tests-written.md`) was modified.
`.orchestrator/plan.md` was read but not touched. The only commands run were read-only:
one execution of the existing (already-failing) test suite to confirm the plan's
measurement, and a direct read of `testing/run-gate.sh`. Nothing was stubbed to force a
pass, and nothing was edited to force a fail — the red already present at `dd9c482`,
reproduced above, is unmodified by this stage.
