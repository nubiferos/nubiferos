---
status: open
verdict: BLOCK
---

# PR review — stage `review`, pipeline `code` — run 20261215T035303-code-eabd70

**Date:** 2026-12-14 (`date +%F`)
**Reviewed:** `git diff ab43e5c..HEAD` on `work/code-run` — 5 files:
`.orchestrator/plan.md`, `.orchestrator/tests-written.md`, `docs/KNOWN_ISSUES.md`,
`scripts/security/secret-scan.sh`, `tests/security/test_pipeline_integration.sh`.
Item: task.md item 10 ("secret detection is still only tested in the direction that
proves nothing").

There is no GitHub PR for this branch (`gh pr list --state all --limit 5` → empty), so
every CI statement below is a faithful local reproduction of the workflow step, not an
observed Actions run. I say which is which.

This report replaces the previous `.reviews/pr-reviewer.md` (AMEND, run
`20261215T003946-code-438cf0`, items 6/7 — closed by `145336b` per task.md).

---

## Blocking

### B1. The PR's own new comment makes the active CI secret-scan job fail

`scripts/security/secret-scan.sh:204`:

```
    #     A file containing a bare `export AWS_SECRET_ACCESS_KEY=<literal>` —
```

That line matches this repo's own `aws-credential-export` rule
(`security/gitleaks.toml`: `export\s+(AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN)\s*=`).
The allowlist does **not** save it: `[allowlist].regexes` has `'''<.*>'''`, but gitleaks
matches that against the finding's `Secret`/`Match` (`export AWS_SECRET_ACCESS_KEY=` /
`AWS_SECRET_ACCESS_KEY`), neither of which contains angle brackets; and
`[allowlist].paths` lists `scripts/nubifer-setup-wizard` and
`scripts/cleanup-s3-checksums.sh` but not `scripts/security/secret-scan.sh`. There is no
`.gitleaksignore` in the tree (`git ls-files | grep -i gitleaksignore` → empty).

Failure scenario, concretely: open this branch as a PR against `trunk` → the `Security
Scan` workflow fires (`on: pull_request: branches: [trunk, main]`, and
`gh workflow list --all` shows it **active**, not `disabled_inactivity`) → the step `Run
gitleaks (secret detection)` runs `./gitleaks dir . --config security/gitleaks.toml
--redact --no-banner --exit-code 1`, which returns 1, so the step takes the `else` branch
and runs `exit 1` with `::error title=gitleaks found potential secrets`. Job red.

Measured, not predicted-from-reading — baseline vs HEAD, each exported clean with
`git archive` (so: tracked files only, exactly what `actions/checkout` gives CI) and
scanned with the CI config:

```
=== ab43e5c: 0 finding(s)
=== HEAD: 1 finding(s)
    aws-credential-export | scripts/security/secret-scan.sh : 204 | export AWS_SECRET_ACCESS_KEY=
```

and the CI invocation reproduced verbatim at the worktree root:

```
CI-equivalent gitleaks rc = 1 (0 = job passes, 1 = job FAILS)
... WRN leaks found: 1
```

The planted literal in `tests/security/test_pipeline_integration.sh:325` is *not* the
problem — it survives only because `[allowlist].paths` carries the unanchored `test.*`,
which matches the reported path `tests/security/...`. The comment in `scripts/` has no
such cover.

Why neither existing check caught it: `testing/run-gate.sh` does not run a repo-wide
`gitleaks dir .` anywhere — it runs only the integration suite — so `GATE: PASS` is true
and silent about this. The peer review in `.reviews/security-reviewer.md` states in its
own "What I did" that it deliberately did not run a full-repo scan. So this is a gap
between both reviews, not a duplicate finding.

**Fix is one line and must not be an allowlist edit** (the PR's own `KNOWN_ISSUES.md`
text says "never to loosen the allowlist, which would weaken real detection", and the
plan forbids touching `security/gitleaks.toml`). Reword the comment so the literal token
never appears — e.g. `export AWS_SECRET_ACCESS_[K]EY=` in the same `[P]RIVATE KEY` style
the repo already uses at `.github/workflows/security-scan.yml:148-153` for exactly this
self-match problem, or drop the `export ` prefix. Re-run the archive scan afterwards and
expect 0.

I am calling this BLOCK rather than AMEND only because the thing it breaks is the
project's gating security workflow, and the substance of the change is otherwise sound —
see "Verified correct" below. One comment reword clears it.

---

## Should fix (AMEND-level)

### A1. A gitleaks *failure* still reads as "clean, exit 0" — the same zero-input defect, one layer down

`scripts/security/secret-scan.sh:212-230`. `local exit_code=0; gitleaks dir ... || exit_code=$?`
captures the status and then **never reads it again** — shellcheck agrees:

```
scripts/security/secret-scan.sh:217:24: warning: exit_code appears unused. Verify use
  (or export if used externally). [SC2034]
```

stderr is discarded (`2>/dev/null`), and `finding_count` defaults to 0 when the report is
missing. So when gitleaks itself fails, the wrapper prints a green tick. Measured with an
invalid TOML passed via `--config`, over a directory containing a plain
`export AWS_SECRET_ACCESS_KEY=<40-char literal>`:

```
F2 invalid-config: exit= 0
   stdout tail: ['✓ No secrets found!', '', 'Output: /tmp/probe2-.../outA/secrets.json']
   secrets.json exists: False
```

Exit 0, "No secrets found!", and the report file it names does not exist. This is
pre-existing and the diff does not worsen it — but it is in the function this PR rewrote,
it is precisely the defect class item 10 exists to kill, and `docs/KNOWN_ISSUES.md` now
states in the past tense that "**every exit-0 'clean' verdict this wrapper had ever
produced was a statement about zero scanned input**", implying closure. A zero-input
exit 0 is still reachable. Either check `exit_code` (and fail 2 on a non-finding error, as
the documented contract allows) or amend the claim. CI already models the right behaviour
in words — `::warning title=Secret scan did NOT run::... This is NOT a finding and NOT a
clean result` — the wrapper just doesn't.

### A2. `--config <path that does not exist>` is silently dropped, taking the repo's rules with it

`scripts/security/secret-scan.sh:160-167` adds `--config` only `if [[ -f "$CONFIG_PATH" ]]`,
with no warning on the else branch. gitleaks then runs on its bundled defaults, so none
of NubiferOS's own rules apply. Measured on a fixture whose only secret is one the
default ruleset does not catch (`export AWS_SESSION_TOKEN=abc`):

```
F3 nonexistent-config, secret only custom rule catches: exit= 0  tail: ['✓ No secrets found!'...]
   same fixture WITH real config: exit= 1
```

A typo in `--config` converts a detection into a clean bill of health. Pre-existing; same
class as A1.

### A3. The `detect`→`dir` fix closes the CI/wrapper divergence only half-way: absolute `--path` re-routes the allowlist

With `gitleaks dir "$SCAN_PATH"`, the `File` field is the path as gitleaks walked it —
absolute when the caller passes an absolute `--path` (the test suite does). The
`[allowlist].paths` regexes are unanchored, so they are then matched against **ancestor
directory names that have nothing to do with the repo**. Identical files, identical
content, four invocations:

```
F1 parent='mock-parent':   exit=0 findings=0
F1 parent='clean-parent':  exit=1 findings=2
F1 parent='my-examples':   exit=0 findings=0
F1b same files, --path . from inside mock-parent/srcC: exit= 1 findings= 2
```

and in realistic checkout locations:

```
checkout under 'dev/nubiferos':         exit=0     <-- matched by 'dev/.*'
checkout under 'projects/nubiferos':    exit=1
checkout under 'home/tester/nubiferos': exit=0     <-- matched by unanchored 'test.*'
```

A developer whose clone lives under `~/dev/...`, or whose username contains "test", gets
a guaranteed clean verdict from `secret-scan.sh --path "$PWD"` regardless of content. CI
is unaffected because it passes `.` to gitleaks directly — which is also the point: the
PR says it made "the wrapper scan the way CI already does", and on the subcommand it did,
but not on the path form, so the two still disagree about which allowlist entries bite.
`docs/KNOWN_ISSUES.md` does record the absolute-path property (credit where due) but
frames it as advice for writing future *fixtures*, not as a production silent-clean.
A `cd "$SCAN_PATH" && gitleaks dir .` would make wrapper and CI agree exactly; at minimum
the KNOWN_ISSUES paragraph should say the verdict depends on the caller's path form.

### A4. The new regression test does not run in CI

`.github/workflows/security-scan.yml:189-230` (`security-pipeline-tests`) installs
`shellcheck` and `pytest pyyaml hypothesis` — and no gitleaks. Test 6 is guarded by
`command -v gitleaks`, so in CI the whole block, both directions, takes `log_skip`. The
job's own comment is explicit that it wants the heavier scanners "to stay skipped rather
than pretending the skips are passes", so this is per the plan ("absent scanners must
still skip") and not a plan violation. The consequence is still worth stating plainly:
the guard against the exact production defect just fixed executes only on hosts that
happen to have gitleaks. `secret-scan.sh` could revert to `detect --source` tomorrow and
every CI job would stay green. Nothing to change in this diff; it belongs in the
KNOWN_ISSUES bullet as a stated limit of the new coverage.

### A5. Nit: the new KNOWN_ISSUES paragraph is dated `2026-12-15`

`docs/KNOWN_ISSUES.md` — local date here is `2026-12-14` (`date +%F`); neighbouring
entries and `security-scan.yml` use local dates (`2026-12-13`). Harmless, but it reads as
a day in the future.

---

## What I verified as correct

- **The central claim is true, and I reproduced it from scratch rather than trusting the
  write-up.** Same fixture, same config, the two invocations side by side:
  `gitleaks detect --source <non-git dir>` → `0 commits scanned`, `scanned ~0 bytes`,
  `no leaks found`, **0 findings**; `gitleaks dir <same dir>` → `scanned ~82 bytes`,
  `leaks found: 2`, including `('aws-credential-export', '.../leaked-creds.sh')`. The
  wrapper really was blind, and `gitleaks dir` really fixes it. This was the hypothesis
  most worth falsifying and it survived.
- **The new assertion discriminates — it does not pass by construction.** Three
  mutations, all run through the shipped wrapper, all landing on the test's
  `elif dirty_exit -eq 0` → `log_fail` branch:
  - *pre-fix wrapper* (`git show ab43e5c:scripts/security/secret-scan.sh`, run against the
    identical fixture): `exit= 0`, report 0 findings → the new case goes red without the
    production fix, so the fix is load-bearing;
  - *credential line blanked*: `exit= 0` → red;
  - *same secret under a path matching `test.*`*: `exit= 0`, `findings: []` → red, which is
    the positive control proving the fixture's naming steers around the allowlist by
    design rather than by luck.
- **Author's numbers, re-run by me, match.** `bash tests/security/test_pipeline_integration.sh`
  → `Passed: 24  Failed: 0  Skipped: 0`, including
  `✓ PASS: Secret scanning detects planted AWS credential export (RuleID aws-credential-export)`.
  `bash testing/run-gate.sh` → `SELFTEST PASSED: 11/11 verdicts correct`, security suite
  24/0/0, `GATE: PASS`. 23 → 24 is the single added assertion, as claimed.
- **The `RuleID` assertion does what its comment says.** The scan returns both
  `generic-api-key` (a bundled default) and `aws-credential-export` (this repo's rule);
  asserting the latter genuinely proves `security/gitleaks.toml` was loaded, which a
  default-rule hit would not.
- **The doc's compatibility claim is true, and I tested the flag most likely to falsify
  it.** "`--config`/`--baseline-path`/`--report-*`/`--exit-code` are global flags that
  `dir` accepts identically": `gitleaks dir <path> --config <toml> --baseline-path <report>`
  → rc 0, `no leaks found`, and through the wrapper `--baseline` suppressed the previously
  reported findings and returned exit 0. Had `dir` rejected `--baseline-path`, A1 would
  have turned that into a silent clean — it does not.
- **No collateral callers.** `grep -rln "secret-scan"` over the tree: only the wrapper,
  the two `tests/security/` suites, docs, and orchestrator/review files. No workflow
  invokes the wrapper. `grep -n "detect\|gitleaks" tests/security/test_secret_code_scan.sh`
  shows that suite asserts only on config contents and on `install_gitleaks` existing, so
  the `detect`→`dir` change does not break it. `docs/SECURITY_SCANNING.md` and
  `docs/man/nubifer-security-scan.1` contain no stale `--source`/`detect` references.
- **`set +e` / `set -e` bracketing is correct.** The suite sets `set -e` at its own line 5,
  so line 363 restores the file's pre-existing state rather than silently enabling `-e` for
  Tests 7-10; line 393 already used the same idiom before this diff.
- **The other two gating CI steps stay green at HEAD.** `Check for hardcoded credentials
  patterns` reproduced over `git ls-files` with its four patterns and its
  `example|placeholder|/tests?/|test_` filter → **0 hits** (uppercase
  `AWS_SECRET_ACCESS_KEY` does not match the lowercase `aws_secret_access_key` pattern, and
  the fixture is excluded by `/tests?/`). `shellcheck -S error` over both changed files →
  no error-severity findings, only SC2329/SC2034/SC2064 notes and warnings, which that step
  reports without gating.
- **Plan compliance.** `git diff --stat ab43e5c..HEAD` touches exactly the five files the
  plan authorises; `security/gitleaks.toml`, `testing/run-gate.sh`, `.orchestrator/task.md`,
  `configs/**`, `packaging/**` and `components/**` are untouched; no verdict/test count was
  hand-written into the gate, the suite, or KNOWN_ISSUES.

## What I could NOT check, and why

- **Any real CI run.** No PR exists for this branch and `Security Scan` only triggers on
  push/PR to `trunk`/`main` plus a Monday cron, so B1 is a local reproduction of the exact
  step (same binary, 8.30.1; same config; same flags; `git archive` to mimic
  `actions/checkout`), not an observed red job. I did not dispatch the workflow — that is a
  write action.
- **The `security-pipeline-tests` job end to end.** `python -m pytest tests/security -q`
  needs `hypothesis`, which PEP 668 blocks on this host; the plan records the same. The
  three `*_properties.py` suites are unexercised here by me and by the gate.
- **The test stage's "7 `generic-api-key` hits in vendored
  `components/workspace-manager/aws/dist/...`" claim**, relayed in
  `.reviews/security-reviewer.md` note 4. That path does not exist in this worktree — my
  full-tree scan read only ~1.73 MB and found the single finding in B1 — so those hits came
  from some other checkout (one with a built `dist/`). Unresolved, and not item 10's
  business, but note the implication: if `dist/` is ever committed, or produced before CI's
  scan step, the secret-scan job gains findings no allowlist entry covers.
- **Whether the repo's path allowlist hides anything that matters.** For context only, with
  `[allowlist].paths` emptied in a /tmp copy of the config (the repo's file was not
  touched), the tree yields **68** findings instead of 1 — mostly `docs/` and
  `.orchestrator/` Markdown, plus 2 in `aws-testing/`, which is exempt solely because the
  unanchored `test.*` matches "testing". I triaged none of them; it is outside item 10 and
  the plan forbids editing that config. It does show A3's unanchored-path hazard is already
  live in this repo rather than hypothetical.
- **Behaviour under any gitleaks other than 8.30.1.** `install_gitleaks()` still pins
  `GITLEAKS_VERSION="8.18.4"` (untouched by this diff), so the never-exercised install path
  would fetch a build I did not test `dir` against.
