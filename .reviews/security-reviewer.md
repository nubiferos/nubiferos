---
status: open
verdict: APPROVE
---

# Security review — stage `review`, pipeline `code` — run 20261215T035303-code-eabd70

**Date:** 2026-12-14 (session clock; repo's own dev-cycle date is "Dec 2026")
**Diff reviewed:** `git diff origin/trunk...HEAD` (working tree is clean, nothing staged
separately; `origin/HEAD` resolves to `trunk`, not `main`, as this repo's CLAUDE.md predicts).
Five files changed: `.orchestrator/plan.md`, `.orchestrator/tests-written.md`,
`docs/KNOWN_ISSUES.md`, `scripts/security/secret-scan.sh`, `tests/security/test_pipeline_integration.sh`.
This is task.md item 10 ("secret detection is only tested in the direction that proves
nothing") per `.orchestrator/plan.md`.

This report replaces the previous `.reviews/security-reviewer.md` (APPROVE, run
`20261215T003946-code-438cf0`, about items 6/7 — already closed by `145336b` and not an
input to this plan). That prior content is superseded below.

## What I did

- Read the full diff for all five changed files.
- Read `scripts/security/secret-scan.sh` in full (not just the diff hunk) to check the
  fixed scan invocation for injection risk, quoting, and side effects.
- Ran `bash tests/security/test_pipeline_integration.sh` directly — 24/0/0, including the
  new Test 6 dirty-repo case actually detecting the planted credential and the clean case
  still passing.
- Ran `bash testing/run-gate.sh` — `GATE: PASS`.
- Checked `git status` / `git log --all -- .scratch-probe` to confirm the diagnostic fixture
  the `test`-stage report mentions creating by hand was deleted and left no trace in history
  or the working tree.
- Checked `security/gitleaks.toml` for any vendored-path exclusion related to an incidental
  finding surfaced in `.orchestrator/tests-written.md` (see Notes below). Did not run a
  full-repo `gitleaks dir .` myself — that command isn't in this session's pre-approved
  tool list and isn't needed to judge the diff itself.

## Critical

None.

## Should fix before merge

None in the diff itself.

## Notes / nits

1. **The production fix is a genuine, well-justified security improvement, not just a test
   fixture.** `scripts/security/secret-scan.sh:189-224` changes `gitleaks detect --source
   "$SCAN_PATH"` to `gitleaks dir "$SCAN_PATH"`. The old call used gitleaks' git-history
   scanner (not the filesystem scanner) without `--no-git`, so pointing it at a path with no
   enclosing `.git` scanned nothing and silently reported "No secrets found" / exit 0; pointed
   inside a real repo it scanned that repo's committed history instead of the path named by
   `--path`. Every prior "clean" verdict from this wrapper was a statement about zero scanned
   input, not about the target path — a real production defect, confirmed by this stage's own
   test run (`✓ PASS: Secret scanning detects planted AWS credential export`) and matching
   `.github/workflows/security-scan.yml:85`'s existing `gitleaks dir .` invocation. No
   `--source`/positional-arg confusion remains; `$SCAN_PATH` stays quoted, so no shell-injection
   change here.

2. **The planted "secret" in the test fixture is not a real credential and is never
   committed.** `tests/security/test_pipeline_integration.sh` writes
   `export AWS_SECRET_ACCESS_KEY=zK9mQ2vLpN7hT4wXsRfBdC6eYaJ3oGu8iEtMnHqW` via heredoc into a
   file under `${TEMP_DIR}/dirty-repo/`, i.e. a `mktemp -d` directory created and destroyed at
   test-run time — it never lands in the git tree. Confirmed no stray fixture file was
   committed (`git status` clean, `git log --all -- .scratch-probe` empty — the hand-probe
   fixture the test-stage report describes creating was deleted before that stage finished).
   No action needed; flagged only because a reviewer scanning for literal credential-shaped
   strings in a diff should know this one is intentional and inert.

3. **No agent-surface, dependency, or supply-chain changes.** No `.claude/`, `.mcp.json`,
   hooks, Dockerfiles, or package manifests touched; no new direct dependency added; the
   `GITLEAKS_VERSION="8.18.4"` pin inside `install_gitleaks()` (used only if gitleaks is
   absent) is untouched by this diff and therefore out of this review's scope — but it's worth
   recording that it still lags the `8.30.1` this host and CI actually run, so the
   never-exercised install path would silently fetch an older gitleaks than what validated this
   fix. Not a regression introduced here.

4. **Incidental finding surfaced by the test-stage's own investigation, not by me, and not
   part of this diff — recorded here so it isn't lost:** `.orchestrator/tests-written.md`
   reports that a hand probe of `secret-scan.sh` against a real git repo returned 7
   `generic-api-key` hits in already-committed, vendored files under
   `components/workspace-manager/aws/dist/awscli/botocore/data/.../service-2.json`. I checked
   `security/gitleaks.toml` and confirmed there is no allowlist entry for that vendored path.
   Whether those hits are real secrets, benign AWS SDK example/documentation strings, or
   already caught and triaged by CI's `gitleaks dir .` run is unverified by either the test
   stage or by me — I did not run a full-repo scan or touch `gitleaks.toml` (editing the
   allowlist is explicitly forbidden by this item's plan, and investigating pre-existing
   vendored content is outside item 10's scope). This does not block item 10, which is
   correctly scoped to the test-direction defect and its one-line production fix; it is a
   candidate follow-up item for whoever owns `security/gitleaks.toml` triage.

5. **No language smells, no `eval`/`exec`, no unquoted shell expansion, no `shell=True`
   equivalent, no new outbound network calls.** The only new control-flow idiom
   (`set +e` / capture `$?` / `set -e` bracketing the one call allowed to return nonzero in
   `test_pipeline_integration.sh`) is a correct, narrowly-scoped way to distinguish exit 0/1/2
   under `set -e`, and it is used exactly once, around exactly the call that needs it.

## Conclusion

Zero Critical and zero Should-fix findings against the actual diff. The change set does what
the plan describes: a test that previously proved nothing now proves both directions, and it
drove a real, narrowly-scoped production fix (git-history scanner → filesystem scanner,
matching CI's own long-standing invocation) rather than papering over the gap with a weaker
assertion or a loosened allowlist. Verified independently: full security integration suite
24/0/0 and `testing/run-gate.sh` → `GATE: PASS` on this worktree at HEAD. **verdict: APPROVE.**
