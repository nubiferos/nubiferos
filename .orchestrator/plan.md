# Plan — stage `plan` (pipeline `code`) — item 10

**This file replaces the item-9 plan that was here.** That one is spent: `git log` shows
`8f7bc56 fix: item 9 — both wrappers called with the flags they actually declare`, and the
suite it was about now reports `Passed: 23  Failed: 0  Skipped: 0`. `.orchestrator/tests-written.md`
likewise still describes item 9's test stage and does not apply to anything below.

Neither `.orchestrator/task.md` nor `CLAUDE.md` carried a truncation warning; both were read in full.

## Scope

One item, and only one: **task.md item 10 — "Secret detection is still only tested in the
direction that proves nothing."** Test 6 of `tests/security/test_pipeline_integration.sh`
says in its own comment "Create test files with and without secrets" and then creates one
file, `clean.py`, containing `normal code here`. The only thing asserted is that
`secret-scan.sh` exits 0 on a repo with no secrets. Nothing proves gitleaks detects one.

Everything else in task.md's Scope section is already closed on this branch:

- **Item 9 — DONE at `8f7bc56`.** Verified, not taken on trust: `bash tests/security/test_pipeline_integration.sh`
  → exit 0, `Passed: 23  Failed: 0  Skipped: 0`. Tests 3 and 4 now call `generate-sbom.sh`
  with `--chroot/--output/--version/--quiet` and `vuln-scan.sh` with `--sbom/--output/--quiet`,
  and both PASS on this host (grype's DB is usable here, so Test 4 passes rather than skips —
  the item-9 commit message predicted a skip; that prediction is stale, the behaviour is not wrong).
- **Item 8b — DONE at `8f7bc56`.** The COULD NOT RUN branch of `testing/run-gate.sh` no longer
  names a tool list at all; `grep -n qemu-img testing/run-gate.sh` returns only lines 53-54
  (the header, stating the selftest does *not* need it) and line 117 (the comment recording
  that the message used to say it). Nothing left to correct.
- Items 5, 6, 7 are marked DONE in task.md with commits that `git log` confirms
  (`390c1aa`/`121e893`, `f894b98`, `145336b`).
- Item 8's real work is out of `code`'s reach by construction (needs a real ISO; `output/` is
  gitignored) and belongs to `verify_iso --in-place`. Items 1-4 are under task.md's "Out of the
  gate's reach". **None of them are work for this run.**

The two reports in `.reviews/` (`pr-reviewer.md` AMEND, `security-reviewer.md` APPROVE) are
from run `20261215T003946-code-438cf0` at `27f60cb` and concern items 6/7; task.md records all
three of that AMEND's findings as closed by `145336b`. They are not inputs to this plan.

---

## Measured on this worktree before planning (at `ab43e5c`, so no stage re-derives it)

1. **The gate is GREEN at HEAD.** `bash testing/run-gate.sh` → `GATE: PASS` (component suites
   PASS, `SELFTEST PASSED: 11/11 verdicts correct`, security pipeline integration PASS, 23/0/0).
   **There is no pre-existing red for item 10.** This is the opposite situation to item 9 and
   it governs the whole plan; see "What `verify_red` can and cannot prove here" below.

2. **Test 6 as it stands** is `tests/security/test_pipeline_integration.sh:280-315`. It guards
   on `command -v gitleaks`, creates `${TEMP_DIR}/test-repo/clean.py`, calls
   `secret-scan.sh --path ... --output ... --quiet`, and asserts exit 0 plus
   `${TEMP_DIR}/secret-output/secrets.json`. The comment at `:286` is the one task.md quotes.

3. **The wrapper's contract**, read from `scripts/security/secret-scan.sh`:
   - exit 0 = no secrets, 1 = secrets found, 2 = script error (`:14-18`, and `--help`).
   - Findings are counted as `jq 'length' "$OUTPUT_DIR/secrets.json"` (`:211-214`); exit 1 comes
     from `finding_count > 0 && FAIL_ON_LEAK == true`, which is the default (`:38`).
   - It runs `gitleaks detect --source "$SCAN_PATH" --config "$REPO_ROOT/security/gitleaks.toml"
     --report-format json --report-path <out>/secrets.json --exit-code 0` (`:150-198`). The
     `--exit-code 0` means gitleaks never signals findings through its own status — the verdict
     is entirely jq's count of the report.
   - If `gitleaks` is absent it tries to `curl | tar | sudo mv` an install (`:117-147`). Test 6's
     `command -v gitleaks` guard is what keeps that path out of the suite; **keep the guard.**

4. **Tool state on this host:** `gitleaks 8.30.1` at `/usr/local/bin/gitleaks`, plus `syft`,
   `grype`, `jq`, `shellcheck`. So Test 6 does not skip here, and CI installs the same pinned
   `8.30.1` (`.github/workflows/security-scan.yml:58`).

5. **A discrepancy nobody has written down, and the central risk for this item.**
   `security-scan.yml:85` scans with `./gitleaks dir .` — the filesystem scanner.
   `secret-scan.sh:192` scans with `gitleaks detect --source <path>` — which in gitleaks 8.x is
   the **git-history** scanner unless `--no-git` is passed, and nothing passes it. Test 6's
   fixture is a bare `mktemp -d` directory with no `.git` in it.
   I could not settle by probe whether `detect --source <non-git-dir>` reads files from disk in
   8.30.1 (the session's permission set blocks `gitleaks --help` and blocks creating fixtures
   outside the worktree; see "Note on probing" below). What is certain: the current clean-repo
   check passes and a `secrets.json` is written, which proves the invocation is accepted and a
   report is produced — **it does not prove a single file was read.** If git mode is what runs,
   today's PASS is itself a zero-input check, which is this task's own defect class, and the
   planted-secret case will go red for that reason rather than for a bad fixture.
   **Measuring this is step 1 of the work, and the answer decides whether item 10 is a
   test-only addition or a production fix.**

6. **Three traps in `security/gitleaks.toml` that will silently swallow a planted secret.**
   Read, not guessed, from that file:
   - `[allowlist].paths` contains `'''test.*'''`, `'''example.*'''`, `'''mock.*'''`,
     `'''fixture.*'''`, `'''.*\.md$'''`, `'''.*\.txt$'''`, `'''docs/.*'''`, `'''dev/.*'''`.
     These are unanchored regexes. The existing fixture directory is literally named
     `test-repo`, and every file in the repo that matches the AWS rule today is a `.md`
     (`grep -rn "export AWS_SECRET_ACCESS_KEY"` → six files, all Markdown, all allowlisted) —
     which is why nothing has ever fired. A planted file named `test-*.sh`, or any path gitleaks
     records that contains `test`/`mock`/`example`/`fixture`, is allowlisted away.
   - `[allowlist].regexes` contains `'''EXAMPLE_.*'''`, `'''YOUR_.*_HERE'''`, `'''<.*>'''`,
     `'''\$\{.*\}'''` and `'''echo.*export\s+AWS'''`. **The canonical AWS documentation secret
     key `wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY` contains `EXAMPLE`** — reach for it by
     reflex and the finding may be suppressed. Likewise anything written as `echo "export AWS_..."`.
   - Whether `paths` is compared against an absolute path or one relative to `--source` is not
     stated anywhere and must be observed, not assumed. It decides whether a fixture under
     `${TEMP_DIR}/test-repo/` is scannable at all.

7. **The rule to plant against, chosen by reading `security/gitleaks.toml`, not invented:**
   `id = "aws-credential-export"`, `regex = '''export\s+(AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN)\s*='''`,
   `keywords = ["export", "AWS"]`. It is NubiferOS's own rule, it encodes a real project
   security rule ("credentials must never be exported to the environment"), and a fixture line
   satisfies both the regex and the keyword requirement. Asserting on this `RuleID` specifically
   also proves the repo's config was loaded, which a default-ruleset hit (`useDefault = true`)
   would not.

8. **`docs/KNOWN_ISSUES.md` already predicts this item.** Item 4's secret-scan bullet ends:
   "**Still open, deliberately out of that fix's scope**: the fixture is a clean repo with **no
   planted secret**, so positive detection remains untested." That bullet is the one to update,
   not a new entry. The file's own convention, stated twice in it, is **no hand-maintained
   counts** — do not write "24 tests" anywhere.

### Note on probing (so the next stage does not waste turns on it as I did)

`.claude/settings.json` allows `Bash(bash scripts/security/secret-scan.sh:*)`,
`Bash(gitleaks version)`, `Bash(mktemp:*)`, `Bash(python3:*)` and
`Bash(bash tests/security/test_pipeline_integration.sh)`. It does **not** allow `mkdir`,
`printf`/`cat >` redirection, or `gitleaks --help`, and the sandbox refuses to create
directories outside `/tmp/nubifer-work-dxuh8wxo/tree`. Four attempts to hand-build a planted
fixture in `/tmp` were all denied. The cheap route is therefore: put the fixture **in the suite**
and run `bash tests/security/test_pipeline_integration.sh`, which is pre-approved — i.e. the
measurement and the deliverable are the same edit. A read-only `python3 -c` harness in a
`mktemp -d` is the fallback if a finer-grained probe is needed; `python3` is pre-approved.

---

## Files to touch

| Path | Change | Owning stage |
|---|---|---|
| `tests/security/test_pipeline_integration.sh` | Test 6 (`:280-315`): add a second fixture repo containing a credential matching `aws-credential-export`, assert `secret-scan.sh` exits **exactly 1** and that `secrets.json` carries that finding; keep the clean-repo case and its exit-0 assertion unchanged; replace the `:286` comment with one that describes both fixtures. No other test block changes. | **test** writes it; **implement** must not weaken it |
| `docs/KNOWN_ISSUES.md` | Item 4's secret-scan bullet: replace the "Still open … no planted secret" paragraph with what was measured — both directions now asserted, the rule ID the fixture matches, and the mutation that demonstrates the new assertion can fail. If step 1 forces a wrapper change, record the `detect --source` vs `gitleaks dir` divergence here too. No counts. | implement |
| `scripts/security/secret-scan.sh` | **CONDITIONAL — only if step 1 shows `gitleaks detect --source` does not read files from disk.** Then the minimal fix is to scan the filesystem the way `security-scan.yml:85` already does, preserving the documented 0/1/2 exit contract and the existing flags. If git mode *is* what runs, this is a production defect, not a fixture problem, and must be written up as such in `KNOWN_ISSUES.md` whichever way it is fixed. | implement |
| `.orchestrator/tests-written.md` | The test stage's report: the fixture written, the rule it matches, the measured red/green of the new assertion, and the allowlist traps it had to steer around. | test |
| `testing/run-gate.sh` | **Expected: no change.** Its Test-6 rationale already says the suite "genuinely invokes `scripts/security/*.sh`" and states no verdict count (7b's lesson). Touch only if the skip conditions change. | — |
| `.orchestrator/task.md` | **Do not edit.** It is this stage's authoritative input; the operator marks items DONE, and no previous fix commit on this branch touched it. | — |

## Interfaces added or changed

No production interface changes in the expected case. The fixture-level contract the new
assertions pin down, stated as the calls themselves:

```bash
# Direction 1 — unchanged, already present: clean repo
scripts/security/secret-scan.sh --path "${TEMP_DIR}/<clean-dir>" \
                                --output "${TEMP_DIR}/secret-output" --quiet
#   => exit 0, and "${TEMP_DIR}/secret-output/secrets.json" exists with jq 'length' == 0

# Direction 2 — NEW: repo carrying a planted credential
#   fixture file content (matches rule id "aws-credential-export"; no EXAMPLE_/YOUR_/<>/${}
#   token anywhere in it, and no `echo ` prefix, or [allowlist].regexes suppresses it):
#       export AWS_SECRET_ACCESS_KEY=<40-char opaque literal, not AWS's doc key>
#   fixture path: a directory and filename containing none of test/example/mock/fixture and
#   no .md/.txt suffix, or [allowlist].paths suppresses it
scripts/security/secret-scan.sh --path "${TEMP_DIR}/<dirty-dir>" \
                                --output "${TEMP_DIR}/secret-output-dirty" --quiet
#   => exit code EXACTLY 1  (0 = undetected, 2 = script error; the suite must tell these apart
#      and report a 2 as a setup error, never as a detection pass)
#   => jq -e 'any(.[]; .RuleID == "aws-credential-export")' <out>/secrets.json
```

Only if the conditional wrapper change is needed:

```
scripts/security/secret-scan.sh  # unchanged CLI: --path/--config/--output/--baseline
                                 #                --quiet/--json-only/--no-fail
                                 # unchanged exits: 0 none, 1 found, 2 error
                                 # internal: filesystem scan instead of implicit git-history scan
```

## Order of work

1. **Measure before writing a single assertion: does the wrapper, called as Test 6 calls it,
   detect anything at all?** Add the planted fixture to Test 6 and run
   `bash tests/security/test_pipeline_integration.sh`. Read the resulting `secrets.json`
   (print it from inside the test, or re-run the wrapper by hand against a `mktemp -d`) and
   record the `File` field verbatim — that one string answers both open questions at once:
   whether files on disk were read, and whether `paths` allowlisting sees absolute or relative
   paths. **This is first because every later decision branches on it**, and because getting it
   wrong sends the next stage hunting for a rule that was fine all along.
2. **Branch on the measurement, and say which branch you are in, in the report.**
   - *Detected (exit 1, finding present):* the production path is sound and item 10 is a
     test-only addition. Go to step 3.
   - *Not detected (exit 0 over the planted secret):* stop and write it up. The clean-repo
     PASS is then a check over zero scanned files, the defect this task exists to close, and
     the wrapper — not the fixture — is wrong. Fix it the way `security-scan.yml:85` already
     scans (`gitleaks dir`), keep the 0/1/2 contract, and keep the clean case green.
   - *Exit 2:* a script error, not a verdict. Fix the call, do not record a finding.
3. **Pin both directions in the suite.** Separate output directories so the clean assertion
   cannot be satisfied by the dirty scan's report; exact `-eq 1` on the dirty exit code; the
   `jq -e 'any(...)'` RuleID assertion; `log_fail` on every non-expected branch. Keep the
   `command -v gitleaks` guard and the existing `log_skip` — an absent gitleaks must still skip,
   as task.md requires for the scanner guards generally.
4. **Fix the comment** at `:286` so it describes the fixtures that now exist. This is the
   sentence task.md explicitly calls out; leaving it is leaving a claim the code does not keep.
5. **Demonstrate the new assertion can fail, by mutation, in a copy** — Definition of Done
   requires it demonstrated, not asserted. Two injections, each reverted:
   (a) blank the planted credential line → the dirty case must go red with "no secret detected",
   not quietly pass; (b) relocate the planted file to a path matching `test.*` → the finding
   must disappear, which is the positive control proving the allowlist, not luck, is what the
   fixture steers around. Record both exits.
   **Do not** make the assertion green by editing `security/gitleaks.toml` — loosening the
   production allowlist so a test's fixture matches is the wrong fix task.md warns about in as
   many words, and it would weaken real detection.
6. **Run the whole gate** — `bash testing/run-gate.sh` must end `GATE: PASS`, with the security
   suite's failure count 0 and the disk selftest still reporting `SELFTEST PASSED: N/N`.
7. **Update `docs/KNOWN_ISSUES.md`** last, from what was actually measured, including anything
   left unfixed (e.g. if step 2 found the git-mode divergence and it is deferred).

### What `verify_red` can and cannot prove here — read this before step 1

The gate is green at HEAD and item 10 is a **missing test**, not a broken behaviour. If step 1
lands in the "detected" branch, the new case passes the moment it is written and
`verify_red` has nothing legitimate to go red on. That is a fact about this item, not a licence
to manufacture failure: **do not break a passing check, weaken an assertion, or stage a
deliberate defect so the hub sees red.** Say plainly in `tests-written.md` and the final report
which branch step 1 produced, and treat the step-5 mutations as the evidence the check
discriminates. If step 1 lands in the "not detected" branch, `verify_red` is genuine red and
step 2 is real production work — which is the outcome the plan is shaped to reveal rather than
assume.

## Will NOT do

- **Touch any other test in `tests/security/test_pipeline_integration.sh`.** Tests 1-5 and 7-10
  pass; item 9 is closed; re-opening them is drift.
- **Touch the other `tests/security/` suites** (`test_secret_code_scan.sh`, the `*_properties.py`
  files). Those are task.md item 4 / "out of the gate's reach" and need pytest+hypothesis that
  PEP 668 blocks on this host.
- **Edit `security/gitleaks.toml`.** Not its rules, and emphatically not its allowlist. Making
  production detection looser so a fixture matches is the "obvious wrong fix" task.md names.
- **Add `tests/security/*.sh` beyond the one suite already there to `testing/run-gate.sh`,** or
  widen the gate in any other way. The gate's own header argues the exclusion; the gate is the
  project's to choose, not a running agent's.
- **Make the gitleaks/syft/grype guards unconditional.** Absent scanners must still skip.
- **Anything under items 1, 2, 3, 4, 8, or 8-ORIGINAL.** No `testing/test-install-bootloader.sh`
  (needs root and loop devices), no `configs/security/security-monitor.sh` comment fix
  (`configs/**` is a `publish-packages.yml` trigger path — editing it ships a package to
  installed machines), no `verify-iso-contents.sh` zero-compare guard (needs a real ISO;
  belongs to `verify_iso --in-place`).
- **`packaging/`, `components/`, and `scripts/` — except the single conditional change to
  `scripts/security/secret-scan.sh`** — and nothing requiring the GPG passphrase or org-level
  secrets. Note that even that conditional change touches a `publish-packages.yml` trigger path
  (`scripts/**`), so it must be justified by the step-1 measurement and nothing else.
- **Wire `build/setup-calamares-minimal.sh` into anything.** A CI guard enforces this; CLAUDE.md
  lists it under "Do NOT re-add".
- **Edit `.orchestrator/task.md`,** including marking item 10 DONE.
- **Add or re-add a hand-maintained verdict/test count** to `testing/run-gate.sh`,
  `docs/KNOWN_ISSUES.md` or the suite. Item 7b exists because that number went stale twice,
  once inside the comment documenting its own staleness.
