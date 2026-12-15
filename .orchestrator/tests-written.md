# Tests written — task.md item 10 (secret detection is only tested where it proves nothing)

Stage `test` of pipeline `code`, run `20261215T033250-code-63c8eb`.

This report replaces the one left in this file from the prior `test`-stage run
(item 9 + 8b, now `DONE` per `.orchestrator/plan.md`'s measurement table and
commit `8f7bc56`). Nothing here inherits from that report; it covered a
different plan.

## Test files written

- `tests/security/test_pipeline_integration.sh` — Test 6 ("Secret Scanning",
  inside the existing `command -v gitleaks` guard, now spanning roughly
  `:285-373`). No other file was touched; no test framework was added.

## Planned behaviours covered

| Plan requirement | Test |
|---|---|
| Comment at old `:286` promising "test files with and without secrets" while creating only `clean.py` must be fixed | Replaced with a comment describing both the clean and dirty fixtures that now actually exist below it. Not a separate assertion — landed with the fixture it describes, per plan step 2. |
| Clean-repo case must stay exactly as it is | Unchanged: same `${TEMP_DIR}/test-repo/clean.py`, same `--path/--output/--quiet` invocation, same exit-0 + `secrets.json`-exists assertions, same `log_pass`/`log_fail` wording. |
| Plant a credential matching a real `security/gitleaks.toml` rule | `${TEMP_DIR}/scan-dirty/deploy.sh` containing `export AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMIK7MDENGbPxRfiCYzzzzKEYzzzz`, matching rule `aws-credential-export` (`security/gitleaks.toml:19-24`) by both regex and both required keywords (`export`, `AWS`). Fixture and output-dir names (`scan-dirty`, `secret-output-dirty`) avoid all four allowlist-path traps (`test.*`, `mock.*`, `example.*`, `fixture.*`, `.md$`, `.txt$`) and all allowlist-regex traps (`EXAMPLE_`, `PLACEHOLDER_`, `YOUR_..._HERE`, `<...>`, `${...}`, `echo.*export\s+AWS`) per the plan's analysis — documented inline in the new comment block. |
| `secret-scan.sh` must exit **1** on the dirty fixture, captured without a bare invocation under `set -e`, and exit 2 must NOT be treated as a pass | `dirty_exit_code` captured via `if cmd; then dirty_exit_code=0; else dirty_exit_code=$?; fi`, then compared with `[ "${dirty_exit_code}" -eq 1 ]` (not a generic non-zero check). Mismatch → `log_fail "... exited ${dirty_exit_code}, expected 1 ..."`, naming the actual code observed. |
| The finding must be in `secrets.json`, specifically `RuleID == "aws-credential-export"` | `${TEMP_DIR}/secret-output-dirty/secrets.json` existence check `&&`-chained with `jq -e 'any(.[]; .RuleID == "aws-credential-export")' ...`. Written to its own `--output` dir, separate from the clean run's, per the plan's explicit warning that sharing a dir makes the clean assertion silently become an assertion about the dirty scan. |
| Both branches must not call `log_pass` (the shape `8f7bc56` removed) | Every failure path here calls `log_fail` with a message naming which direction failed (`"...exited 1 on the dirtied fixture, but secrets.json has no aws-credential-export finding"` vs. `"...exited ${dirty_exit_code}, expected 1..."`); success path calls `log_pass` only when both the exit code and the `RuleID` match. |
| `command -v gitleaks` guard must stay conditional (no-gitleaks hosts still skip) | New fixture lives inside the pre-existing `if command -v gitleaks &>/dev/null; then ... else log_skip ...; fi` block — the guard itself was not touched. |
| No hand-maintained pass-count assertion | None added. The suite's existing `TESTS_PASSED`/`TESTS_FAILED` counters are unchanged mechanisms; nothing asserts a specific total (the plan calls out 23→25 as a number nothing should check). |

## Planned behaviours NOT covered, and why

- **Step 1's probe (determine whether `secret-scan.sh`'s `gitleaks detect --source DIR` works against a non-git directory, i.e. Branch A vs. Branch B) was not resolved by me.** I attempted it exactly as the plan's Order of work specifies: `gitleaks version`, and later `bash -n` on the edited test file to sanity-check it. Both were refused by this session's permission gate ("This command requires approval"), with no interactive approver available — the identical refusal the plan itself reports hitting during the planning stage for the same class of command. I did not substitute a guess for a measurement, and I did not weaken or skip the assertions over it: the test as written requires exit 1 and the `aws-credential-export` RuleID regardless of which branch is eventually found true, exactly as the plan specifies — the assertions are branch-independent; only whether `scripts/security/secret-scan.sh` itself needs a code fix depends on the branch, and that fix (conditional, and explicitly a publishing hazard per the plan's *Constraints*) belongs to the implementer, not to this stage.
- **The mutation demonstration (plan step 4: delete the planted `export` line from a *copy* of the suite, run it, confirm the new assertion goes red, restore) was not performed**, for the same reason — it requires executing `secret-scan.sh`/`gitleaks`, which this session's permission gate refused outright. This is implement/verify work, not test-authoring work, but it is named explicitly in the plan and has not happened yet in this worktree.
- **`docs/KNOWN_ISSUES.md`** and **`scripts/security/secret-scan.sh`** (conditional) are both named in the plan's "Files to touch" table, but neither is a test file. Per this stage's remit ("write test files only... never add production code... never stub a function"), I left both untouched. `docs/KNOWN_ISSUES.md`'s update specifically depends on evidence (exit code, `RuleID`, mutation result) from the probe/mutation above, which I could not produce here — that write belongs to whichever stage can actually execute the scripts.
- **task.md items 1, 2, 3, 4, 8, 9, 7a/b/c, 8b** — all out of scope per the plan's "Will NOT do" / already-DONE table; no new tests written for any of them, matching the plan.

## Whether this test can go red right now

Per the plan's own "On `verify_red`" section: if the environment is on **Branch A**
(wrapper already detects correctly in a plain directory), this new assertion is
expected to pass the moment it exists — there is nothing to force red for, and
that is a property of the item, not a defect in this test. I did not engineer an
artificial red (did not break the scanner, pad the fixture, or loosen the
assertion) to manufacture one. If `verify_red` reports this test green on
arrival, that is consistent with Branch A and should be read that way, not as
evidence the test is checking nothing — the discrimination evidence is the
exit-code/RuleID assertion pair itself, which would fail if the finding or the
exit code were absent (e.g. on Branch B, or if the fixture and the rule ever
drift apart).

## Framework and convention matched

- No test framework beyond plain Bash + `set -e` + hand-rolled
  `log_pass`/`log_fail`/`log_skip` helpers — matched from the file itself
  (`tests/security/test_pipeline_integration.sh:5-38`), which is the only
  suite under `tests/security/` that `testing/run-gate.sh` actually executes
  (`testing/run-gate.sh:130,144`; confirmed by grep — `test_secret_code_scan.sh`
  and the rest of `tests/security/*.sh` are not invoked by the gate and were
  correspondingly not touched or extended).
- `.orchestrator/plan.md`'s "Gate" line names `bash testing/run-gate.sh` (from
  `.orchestrator/project.yaml: test_command`) as the authority for what "the
  suite" means; `CLAUDE.md`'s Testing section and the plan both point at the
  same `tests/security/*.sh` layer.
- Fixture style (`mktemp -d` TEMP_DIR with a `trap ... EXIT`, heredocs with a
  quoted delimiter for literal content, `--path/--output/--quiet` flags)
  matched from the immediately-preceding clean-repo case in the same test and
  from Test 7's `${TEMP_DIR}/test-scripts/good.sh` heredoc.
- The "capture exit code without a bare invocation under `set -e`" idiom
  matches the existing `if ! gpg --verify ...; then ...; fi` pattern already
  used in Test 5 of this same file (`:264`) for an expected-failure check,
  extended here to capture the specific numeric code rather than just
  non-zero, because the plan requires distinguishing exit 1 from exit 2.

## Confirmation

No implementation code was written or modified. No function, script, or config
was stubbed to force this test to pass. `scripts/security/secret-scan.sh`,
`security/gitleaks.toml`, `docs/KNOWN_ISSUES.md`, and `testing/run-gate.sh` are
all unmodified in this worktree — the only file changed is
`tests/security/test_pipeline_integration.sh`.
