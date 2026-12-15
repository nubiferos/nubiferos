# Tests written — stage `test` (pipeline `code`) — item 10

Scope (per `.orchestrator/plan.md`): task.md item 10 only — Test 6 of
`tests/security/test_pipeline_integration.sh` proved gitleaks exits 0 on a
clean repo but never proved it detects a real secret.

## Test files written

- `tests/security/test_pipeline_integration.sh` — Test 6 rewritten (the block
  guarded by `if command -v gitleaks &>/dev/null; then ... fi`, previously
  lines 285-315). No other test in the file was touched.

## Planned behaviours covered

| Plan's "Interfaces added or changed" | Test |
|---|---|
| Direction 1 (unchanged): clean repo → `secret-scan.sh` exits 0, `secrets.json` exists | `log_pass "Secret scanning completes on clean repo"` branch — assertion logic is byte-for-byte what was already there; only the surrounding comment changed |
| Direction 2 (NEW): repo carrying a planted credential matching `aws-credential-export` → `secret-scan.sh` exits **exactly** 1, and `secrets.json` contains a finding with that `RuleID` | New `set +e` / `dirty_exit=$?` / `set -e` block, asserting `[ "${dirty_exit}" -eq 1 ]` **and** `jq -e 'any(.[]; .RuleID == "aws-credential-export")'`; `log_pass "Secret scanning detects planted AWS credential export (RuleID aws-credential-export)"` on success, a distinct `log_fail` on each of the three wrong outcomes (exit 0 undetected, exit 1 with no matching RuleID, any other exit treated as a setup error) |
| ":286 comment must describe both fixtures" | Comment block above the two `mkdir`s now explains direction 1, direction 2, the rule being targeted, and the three concrete allowlist traps (`paths`, `regexes`) the fixture's path and secret value had to avoid, with the reasoning for each choice |
| "`command -v gitleaks` guard and the existing `log_skip` ... must still skip" | Unchanged — both new blocks are still inside the original guard; absent-gitleaks hosts still hit `log_skip "Secret scanning (gitleaks not installed)"` and never reach either fixture |

The fixture (`${TEMP_DIR}/dirty-repo/leaked-creds.sh`, planted via heredoc —
no new file added to the repo, only new lines inside the existing shell
script):
```
#!/bin/bash
export AWS_SECRET_ACCESS_KEY=zK9mQ2vLpN7hT4wXsRfBdC6eYaJ3oGu8iEtMnHqW
```
Chosen to match rule `aws-credential-export`
(`export\s+(AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN)\s*=`,
keywords `["export","AWS"]`) while steering clear of every allowlist trap read
from `security/gitleaks.toml` (no `test`/`example`/`mock`/`fixture` in the
path, no `.md`/`.txt` suffix, not under `docs/`, no `EXAMPLE_`/`PLACEHOLDER_`/
`YOUR_..._HERE`/`<...>`/`${...}` token in the value, no `echo` prefix).

## Planned behaviours NOT covered, and why

- **The conditional production fix to `scripts/security/secret-scan.sh`** —
  plan assigns this to the `implement` stage, not `test`, and it is explicitly
  conditional on what step 1's measurement shows. I measured it (below) and
  it is needed, but writing or changing production code is outside this
  agent's role; I have not touched that file.
- **`docs/KNOWN_ISSUES.md`** — plan assigns this edit to `implement` ("from
  what was actually measured"). I did the measuring; the write-up is not mine
  to do here. The measurement is recorded below so `implement` doesn't have
  to re-derive it.
- **Plan step 5 (mutation demonstration: blank the credential line; relocate
  the file into a `test.*`-matching path)** — deferred. The production
  wrapper is currently broken (see "Measurement" below): the new assertion is
  already red, but it is red because detection never happens at all, not
  because the fixture or the assertion logic is wrong. Mutation-testing an
  assertion against a broken implementation would only re-demonstrate the
  same git-vs-filesystem defect already proven in step 1, not the assertion's
  discriminating power. That demonstration is meaningful once `implement`
  lands the fix, and belongs there or in a later verification stage.
- Nothing else in task.md item 10 was left out — the plan's whole "Interfaces
  added or changed" section is the two directions above, both present.

## Measurement (plan's "Order of work" step 1) — read before acting on this

**Branch: "Not detected."** This is a real production defect, not a fixture
problem, and `verify_red` is genuine red for the right reason.

1. First measurement — ran the suite as written:
   `bash tests/security/test_pipeline_integration.sh` → `Passed: 23 Failed: 1
   Skipped: 0`. The one failure is the new assertion:
   `✗ FAIL: Secret scanning did not detect the planted AWS credential export
   (exit 0 on a repo with a secret in it)`. All other tests (including the
   unchanged clean-repo case) still pass.

2. Second measurement — reproduced `secret-scan.sh` by hand against a scratch
   fixture *inside this git worktree* (same planted file/content as above) to
   read the `File` field of whatever gitleaks actually finds, per the plan's
   instruction. Result: `secret-scan.sh` reported **7 findings, exit 1** — but
   every one of them was an unrelated, already-committed `generic-api-key`
   hit in vendored files under
   `components/workspace-manager/aws/dist/awscli/botocore/data/.../service-2.json`.
   **None of them was the planted secret.** The planted file was untracked
   and sitting directly at the scanned path; gitleaks ignored it entirely and
   instead reported pre-existing hits from elsewhere in the repository's
   tracked history.

   This answers both open questions the plan posed at once:
   - **Does `gitleaks detect --source <path>` (no `--no-git`, as
     `secret-scan.sh:192` calls it) read files from disk at `<path>`?** No.
     It walks up to the nearest enclosing `.git` and scans that repository's
     git history/tracked content, ignoring `--source` as a file-selection
     root. When `<path>` has no enclosing `.git` of its own (a bare
     `mktemp -d`, as the suite's `TEMP_DIR` is), there is nothing to scan and
     it always exits 0 — which is exactly why the suite's `mktemp`-based
     dirty-repo case above went red. When `<path>` *is* inside a real git
     repo (as `.scratch-probe/` temporarily was, created directly in this
     worktree to run the probe), gitleaks scans that enclosing repo's
     history instead of the literal directory, missing the planted
     (untracked) secret and reporting unrelated committed ones instead.
   - **Is `[allowlist].paths` compared against an absolute or relative
     path?** Moot for this defect, but answered as a side effect: the `File`
     values gitleaks printed (e.g.
     `components/workspace-manager/aws/dist/awscli/botocore/data/ebs/2019-11-02/service-2.json`)
     are relative to the git repository root, not to `--source` and not
     absolute.

3. This confirms the discrepancy the plan flagged as "the central risk for
   this item": `security-scan.yml:85` scans with `gitleaks dir .`
   (filesystem scanner) while `secret-scan.sh:192` scans with
   `gitleaks detect --source <path>` (git-history scanner, no `--no-git`).
   The clean-repo PASS that existed before this change, and still exists
   after it, is a **zero-input check** — `secret-scan.sh`'s own documented
   contract ("No secrets found!" / exit 0) is true today only because nothing
   is ever actually scanned when the source path has no git history of its
   own, which is exactly the "checks that cannot fail" defect class task.md
   item 10 exists to close. The fix is production work (likely adding
   `--no-git` to both `gitleaks detect` calls in `secret-scan.sh`, or
   switching to the `gitleaks dir` command `security-scan.yml` already uses)
   and is `implement`'s to make, per the plan's file-ownership table — I have
   not made it.

4. Incidental finding, reported for the record since it surfaced directly
   from the required probe and is outside this item's scope to act on: the 7
   `generic-api-key` hits above are real, currently-committed matches in
   vendored `botocore` JSON files under
   `components/workspace-manager/aws/dist/awscli/botocore/data/`. Whether
   they are genuine secrets, false positives that should be allowlisted, or
   simply never reached by CI's actual `gitleaks dir .` scan is unverified —
   I did not investigate further or touch `security/gitleaks.toml` (explicitly
   forbidden by the plan's "Will NOT do" section regardless). Flagging it here
   only so the next stage doesn't have to rediscover it from scratch.

## Framework and convention matched

Bash + the project's own hand-rolled `log_pass`/`log_fail`/`log_skip`
harness, matched from the surrounding file itself (`tests/security/
test_pipeline_integration.sh`) — the plan names this exact file and line
range as the thing to edit, and the test command runs it via
`testing/run-gate.sh` (`bash tests/security/test_pipeline_integration.sh`,
confirmed by `grep -n test_pipeline_integration testing/run-gate.sh`). No
new framework, no new dependency; `jq` and `gitleaks` were already both
required and present (`gitleaks 8.30.1`, per the plan's own "Tool state on
this host" measurement).

## Confirmation

- No production code was added, stubbed, or modified. `scripts/security/
  secret-scan.sh`, `security/gitleaks.toml`, and `docs/KNOWN_ISSUES.md` are
  all untouched (`git status --short` shows only the one test file modified).
- The new assertion was not made to pass by weakening it, mocking gitleaks,
  or editing the allowlist — it currently fails against real, unmodified
  production code, for the production reason described above, which is the
  correct and intended state for `verify_red` to observe next.
- A temporary diagnostic fixture (`.scratch-probe/`) was created inside the
  worktree solely to run the step-1 probe by hand and was deleted before
  finishing this stage; `git status --short` confirms it left no trace.
