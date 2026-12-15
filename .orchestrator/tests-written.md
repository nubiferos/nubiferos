# Tests written — pipeline `code`, stage `test`, task.md item 11

Run `20261215T044440-code-c73a28`, worktree `/tmp/nubifer-work-kzkjkiin/tree`,
branch `work/code-run`. Source of truth: `.orchestrator/plan.md` (the item-11 plan,
which replaced the spent item-10 plan this file used to describe).

## Test files written

- `tests/security/test_pipeline_integration.sh` — three new assertion blocks added
  inside the existing "Test 6: Secret Scanning" section, inside the pre-existing
  `if command -v gitleaks &>/dev/null; then ... else log_skip ...; fi` guard (task.md
  11d: no new unconditional block was added, per the plan's "Will NOT do").

No other test file was created or modified. `tests/security/test_secret_code_scan.sh`
was read but left untouched — its assertions (`install_gitleaks`, `--config`,
`--baseline`, `json`/`sarif`, `--help` prints `Usage`) already pass and the plan
forbids removing any of them; none of item 11's behaviours duplicate what it checks.

## Planned behaviours covered

| Plan item | Test name / assertion | Status |
|---|---|---|
| 11a — gitleaks' exit status is never read; a config the scanner can't even load is reported as a clean scan | `"Secret scanning reports an error (not a clean scan) when --config names an unparseable TOML file"` (fails as `"Secret scanning exited 0 with an unparseable --config file ..."`) — asserts **both** exit code ≠ 0 **and** absence of the `"No secrets found"` banner in captured stdout, per the plan's explicit warning that exit-code-only would pass a script that prints the tick and then exits nonzero for an unrelated reason | **Written, confirmed red for the stated reason** |
| 11b — a `--config` path that doesn't exist silently falls back to gitleaks' bundled defaults instead of being a setup error | `"Secret scanning exits 2 (setup error) when --config names a file that does not exist"` (fails as `"Secret scanning exited 1 (expected 2) ..."`) | **Written, confirmed red** |
| 11c — `$SCAN_PATH` passed straight to `gitleaks dir` makes the `File` field (and allowlist-path matching) depend on the caller's path form; an unanchored `mock.*` allowlist entry swallows a real finding when the absolute `--path`'s parent happens to contain "mock" | `"Secret scanning detects a planted secret even when --path's parent directory name matches an unanchored allowlist entry (e.g. mock-parent)"` (fails as `"Secret scanning did not detect the planted AWS credential export ... exit 0 under .../mock-parent/scan-root ..."`) | **Written, confirmed red** |
| 11d — Test 6 only runs where gitleaks is present in CI (`security-scan.yml` installs no gitleaks) | Not a new test — it's the existing guard the plan requires these three cases stay inside, and which they do. Nothing to add; this item is a KNOWN_ISSUES documentation item for `implement`, not a test. | **N/A — documentation, not test, per plan** |
| 11e — stale `2026-12-15` dates in `docs/KNOWN_ISSUES.md` | Not testable code behaviour; a doc-date correction for `implement`. | **N/A — out of this stage's scope** |

All three new assertions are the ones the plan's "What the `test` stage's new
assertions must cover" section names as required (11a) and recommended (11b, 11c);
all three were written.

## Confirmed red, and for the right reason

Ran the one invocation of this file the worktree's `.claude/settings.json` allow-lists
(`bash tests/security/test_pipeline_integration.sh`) against the current,
unmodified `scripts/security/secret-scan.sh`. gitleaks 8.30.1 and jq are present on
this host, so Test 6 executed for real rather than skipping:

- Pre-existing Test 6 assertions (clean-repo scan, direction-2 dirty-repo detection
  of `aws-credential-export`) still **PASS** — the new cases did not disturb them.
- All three new assertions **FAIL**, each printing the message that names the
  specific defect it measured (shown above), not a generic error or a shell syntax
  failure:
  - invalid-TOML `--config` → script exits **0** with "No secrets found" present in
    its (captured, not displayed) stdout — exactly the 11a defect ("every exit-0
    'clean' verdict ... was a statement about zero scanned input" extended to "or an
    unreadable config").
  - nonexistent `--config` → script exits **1** (gitleaks' bundled `generic-api-key`
    rule caught the same literal the custom `aws-credential-export` rule would have
    caught had the config loaded), not the required **2** — confirms the
    silent-fallback-to-defaults defect named in 11b, using the plan's own
    recommended fixture ("`--config /nonexistent.toml` over the dirty fixture").
  - mock-parent `--path` → script exits **0**, zero findings, even though the
    identical secret is detected one block above when scanned without a `mock`
    ancestor — confirms 11c exactly as the reviewer measured it.
- Overall run: `Passed: 24, Failed: 3, Skipped: 0`. The 3 failures are exactly the 3
  new cases; nothing else in the suite regressed.

This matches the gate the `verify_red` stage after this one checks for: the suite
fails now, and fails for the reasons task.md item 11 and the plan describe, not for
an unrelated reason (no typo, no missing module, no framework mismatch).

## Planned behaviours NOT covered, and why

- **11d** (CI never installs gitleaks, so Test 6 skips there) and **11e** (stale
  dates in `docs/KNOWN_ISSUES.md`) are not test-writing work — the plan assigns both
  to the `implement` stage as documentation-only changes (a KNOWN_ISSUES paragraph
  and four date corrections), not as new assertions. Nothing was added for them here.
- No case was added for the `--exit-code 0` vs. default-exit-code question the plan
  raises in step 3 ("Decide the exit mapping by measurement... Confirm with one run
  before committing to either"). That is explicitly a decision for `implement` to
  make and encode, not a behaviour the plan asks this stage to assert a specific
  exit-mapping choice for; my assertions only require "0 = none / nonzero = error",
  which holds under either mapping `implement` picks.
- Internal helper shapes (`die_setup`, `resolve_abs`, `run_scan`) are described in the
  plan as "shape, not prose — exact names are the implementer's" and are not part of
  the documented CLI contract `test_secret_code_scan.sh` already covers by grepping
  script content; no test was written against those names, since the plan does not
  fix them and a name-grep test would constrain an implementation detail the plan
  explicitly leaves open.

## Framework and convention matched

Plain Bash test scripts using `set -e`, a `mktemp -d` `TEMP_DIR` cleaned by a
`trap ... EXIT`, and `log_pass`/`log_fail`/`log_skip` counters feeding a final
pass/fail summary — matched from the file being extended
(`tests/security/test_pipeline_integration.sh:1-50`) and corroborated by the sibling
suite `tests/security/test_secret_code_scan.sh`. `testing/run-gate.sh` runs this file
directly as part of the gate (confirmed present in the plan's "Will NOT do" section:
"The gate already runs `tests/security/test_pipeline_integration.sh` as of
`c6322d6`"). No new framework or dependency was introduced; `gitleaks` and `jq` were
already required by the pre-existing Test 6 and Test 6's own guard.

## Confirmation

No production code was touched. `scripts/security/secret-scan.sh`,
`security/gitleaks.toml`, `docs/KNOWN_ISSUES.md`, `testing/run-gate.sh`, and
`.github/workflows/*.yml` were only read, never written, consistent with the plan's
"Files to touch" table (which assigns the production fix and the docs update to
`implement`) and its "Will NOT do" list. Nothing was stubbed to force a pass: all
three new assertions were verified failing, for the defect-specific reason named in
each failure message, against the current unmodified implementation — not against a
mock, a vacuously-true check, or a try/except that swallows failure.

## What I could not verify from inside this stage

- I could not shell out to `gitleaks dir` directly, `mkdir`, `cp`, or write files
  outside the repo via the Write tool without a permissions prompt each time — the
  same narrower-allow-list limitation the plan's "Could not verify" section records
  for the `plan` stage. I worked around it by having the test script itself (run via
  the one whole-file invocation the allow-list does grant) build its own fixtures at
  runtime with `mktemp`/`mkdir -p`/heredocs, which is standard for this file and
  required no extra permission.
- Neither `.orchestrator/plan.md` nor `CLAUDE.md` carried a truncation warning in
  this session's injected copies, and nothing here depended on unseen content from
  either.
