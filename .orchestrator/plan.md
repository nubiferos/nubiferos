# Plan — task.md item 10: secret detection is only tested where it proves nothing

Stage `plan` of pipeline `code`, run `20261215T033250-code-63c8eb`.
Gate: `bash testing/run-gate.sh` (from `.orchestrator/project.yaml: test_command`).

## State of the task file, measured in this worktree before planning

`.orchestrator/task.md` lists three things under **Scope**: items 10, 9 and 8b.
Two of the three are already in this history, so the plan below is **item 10
only**. Verified, not assumed:

| Item | Claim | Measured here |
|---|---|---|
| 9 | both wrappers called positionally | **DONE** in `8f7bc56`. `tests/security/test_pipeline_integration.sh:139-143` uses `--chroot/--output/--version/--quiet`; `:199-202` uses `--sbom/--output/--quiet`; `:301-304` uses `--path/--output/--quiet`. Suite reports `Passed: 23  Failed: 0  Skipped: 0`. |
| 8b | gate's COULD NOT RUN names "mtools, qemu-img" | **DONE** in `8f7bc56`. `testing/run-gate.sh:110-121` no longer lists prerequisites; the only remaining `qemu-img` mentions (`:53`, `:117`) both say the selftest does *not* need it. |
| 7a/b/c | pr-reviewer AMEND findings | **DONE** in `145336b`. Per-site reasons exist (`ENC_UNKNOWN_WHY_NO_MBR/NO_GPT/NO_ESP/BAD_ESP` at `:424`, `:434`, `:462`, `:500`), the selftest asserts reason text (`:808-819`), and the hand-maintained verdict count is gone from `run-gate.sh`. |
| 10 | detection never tested | **OPEN.** `tests/security/test_pipeline_integration.sh:285-315` creates exactly one fixture, `clean.py`. This is the work. |

Baseline run of the gate in this worktree, before any change: `GATE: PASS`
(component suites PASS, disk selftest PASS, security pipeline integration PASS).

`.reviews/pr-reviewer.md` is still `status: open` with verdict AMEND, but every
finding in it is item 7 and every one is fixed in the tree as shown above. It is
a stale status file, not open work. Do not re-fix item 7.

## The unresolved fact this plan is built around — READ THIS FIRST

**I could not determine whether `secret-scan.sh` can detect anything in a plain
directory, and the plan must not pretend otherwise.** The evidence pulls both
ways and resolving it is step 1 of the work, not a guess to be baked in:

- `scripts/security/secret-scan.sh:192-196` runs `gitleaks detect --source "$SCAN_PATH"`.
  `detect` is gitleaks' **git-history** mode.
- `.github/workflows/security-scan.yml:85-90` — the production invocation —
  uses `gitleaks dir .`, the **directory** mode, with `GITLEAKS_VERSION: 8.30.1`
  pinned at `:58`. `dir` does not exist in 8.18.4, which is the version
  `secret-scan.sh:41` pins for its own installer. So CI and the wrapper are on
  different gitleaks eras and different subcommands.
- Test 6's fixture is `mktemp -d`, which is **not** a git repository. If `detect`
  is running in git mode against it, gitleaks errors; `secret-scan.sh:191-196`
  assigns `exit_code=$?` and then **never reads `exit_code` again**, so a
  scanner that failed outright is indistinguishable from one that found nothing.
- Yet the suite passes today *and* asserts `secrets.json` exists (`:305`), which
  means a report file was written. Either the scan genuinely ran, or gitleaks
  wrote an empty report on the way out.

I could not run `gitleaks version` or create a scratch fixture from this stage —
both were refused by the environment's permission gate, so there is no
measurement to report and I am not substituting an inference for one.

**Which branch is true decides the shape of the fix, so determine it before
writing anything** (see Order of work, step 1). Whichever it is, the resolution
is *never* to loosen the new assertion.

## Files to touch

| Path | Change |
|---|---|
| `tests/security/test_pipeline_integration.sh` | Test 6 (`:280-315`) only. Fix the comment at `:286` that promises a fixture that does not exist. Keep the clean-repo case exactly as it is. Add a second fixture containing a credential matching a real `security/gitleaks.toml` rule, assert `secret-scan.sh` exits **1** on it and that the finding is in `secrets.json`. |
| `docs/KNOWN_ISSUES.md` | Rewrite the "**Still open, deliberately out of that fix's scope**" paragraph at `:123-126` to record item 10 as closed, with the observed evidence (exit code, `RuleID`, and the mutation result). If any part could not be done, record *that* there instead — a green tick that means nothing is what this task exists to remove. |
| `scripts/security/secret-scan.sh` | **CONDITIONAL — only if step 1 shows the wrapper cannot detect in a plain directory.** See the decision tree below. This path carries a publishing hazard, stated under *Constraints*. |

Nothing else. In particular **not** `testing/run-gate.sh` (it already runs this
suite, as of `c6322d6`), not `security/gitleaks.toml`, and not
`.orchestrator/project.yaml`.

## Interfaces added or changed

No new public interface. The contracts in play, as the scripts actually declare
them (`scripts/security/secret-scan.sh:5-17`):

```
secret-scan.sh --path PATH --output DIR [--config PATH] [--baseline PATH]
               [--quiet] [--json-only] [--no-fail]
  exit 0 = no secrets found
  exit 1 = secrets found
  exit 2 = script error
writes: <DIR>/secrets.json, <DIR>/secrets.sarif
```

New test fixture, inside the existing `TEMP_DIR` (no new top-level paths):

```
${TEMP_DIR}/scan-dirty/deploy.sh      # planted credential, one line
${TEMP_DIR}/secret-output-dirty/      # --output for the dirty run; must NOT
                                      # share a directory with the clean run,
                                      # or the second scan overwrites the first
                                      # report and the clean assertion becomes
                                      # an assertion about the dirty scan
```

Planted line, and why this exact one:

```sh
export AWS_SECRET_ACCESS_KEY=<40 chars of invented base64-ish text>
```

It matches rule `aws-credential-export` at `security/gitleaks.toml:22-27`,
regex `export\s+(AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN)\s*=`,
keywords `["export", "AWS"]` — both keywords appear on the line. This is a rule
**this repo wrote**, so a finding proves `--config security/gitleaks.toml` was
actually loaded, which a hit on a gitleaks default rule would not.

If an additional, non-conditional assertion is wanted, assert the `RuleID`:

```sh
jq -e 'any(.[]; .RuleID == "aws-credential-export")' "${TEMP_DIR}/secret-output-dirty/secrets.json"
```

### Four allowlist traps in `security/gitleaks.toml:57-75` that will silently eat the fixture

These are the mechanism by which "planted a secret, got no finding, loosened the
assertion" happens. `[allowlist].paths` entries are **unanchored** regexes, so
they match a substring of the path anywhere:

1. `'''test.*'''` — matches any path **containing** `test`. The existing clean
   fixture lives in `${TEMP_DIR}/test-repo/`. **Do not put the dirty fixture
   under `test-repo/` or any directory with `test` in its name**, and do not
   name the file `test*.sh`. If gitleaks reports paths including the source
   prefix, everything under `test-repo` is allowlisted and detection can never
   fire. Verify empirically by reading `.File` out of `secrets.json`.
2. `'''mock.*'''`, `'''example.*'''`, `'''fixture.*'''` — same shape. A directory
   called `secret-fixtures/` matches `fixture.*`. Avoid all four words.
3. `'''.*\.md$'''`, `'''.*\.txt$'''` — the fixture must not be `.md` or `.txt`.
   `.sh` is clean.
4. `[allowlist].regexes` at `:68-75` — the planted **value** must not contain
   `EXAMPLE_`, `PLACEHOLDER_`, `YOUR_..._HERE`, `<...>` or `${...}`, and the
   line must not be of the form `echo ... export AWS` (`'''echo.*export\s+AWS'''`).
   So: no `echo` prefix, no shell interpolation, no angle brackets.

`${TEMP_DIR}` from `mktemp -d` is `/tmp/tmp.XXXXXXXX`, which trips none of these.
`scan-dirty/deploy.sh` trips none of these. That is why those names.

## Order of work

**1. Probe before writing a line of test code.** The unresolved fact above is a
prerequisite, not a detail. In a scratch directory outside the repo:

```sh
gitleaks version
D=$(mktemp -d); mkdir -p "$D/scan-dirty"
printf '#!/bin/bash\nexport AWS_SECRET_ACCESS_KEY=%s\n' 'wJalrXUtnFEMIK7MDENGbPxRfiCYzzzzKEYzzzz' > "$D/scan-dirty/deploy.sh"
bash scripts/security/secret-scan.sh --path "$D/scan-dirty" --output "$D/out"; echo "EXIT=$?"
jq -r '.[] | "\(.RuleID) | \(.File)"' "$D/out/secrets.json"
```

Record the version, the exit code, and the reported `.File` — the last one
settles trap 1. Then branch:

- **Branch A — it exits 1 and names `aws-credential-export`.** The wrapper is
  fine; the defect was purely the missing test. Go to step 2 and touch no
  script. Note that the new assertion will then be **green on arrival**: see
  *On `verify_red`* below. Do not manufacture a red by breaking the scanner.
- **Branch B — it exits 0, or 2, or writes no finding.** Then the clean-repo
  case has been passing vacuously and this is a live defect in
  `secret-scan.sh`, not in the test. Fix the wrapper to match what CI already
  does — directory mode (`gitleaks dir`, or `detect --no-git`, whichever the
  installed version supports) — **and** make `:191-196` stop discarding
  gitleaks' exit status: a scanner that failed must exit **2** (script error,
  which that script's own header at `:17` already documents) and must never be
  reported as 0 = no secrets found. That is the task's governing principle
  applied to the wrapper itself. Read *Constraints* before editing that file.

Writing the fixture first and the probe second is how someone concludes "the
pattern must be wrong" and reaches for a looser rule. Probe first.

**2. Fix the comment at `:286`.** It reads `# Create test files with and without
secrets` above a block that creates only `clean.py`. It is the smallest change
in the task and it is the one that named the defect, so land it with the thing
it describes rather than separately.

**3. Add the dirty fixture and its assertions**, inside the existing
`command -v gitleaks` guard at `:285` — one guard, both directions. Keep the
clean case first and unchanged; a reviewer must be able to see that the pair
asserts opposite outcomes over the same script. Required assertions:

- `secret-scan.sh` exits **1** (not merely non-zero: 2 is a script error and
  must fail the check, because "the scanner broke" is not "the scanner found a
  secret"). Capture the status explicitly — the suite runs under `set -e`
  (`:5`), so use `if ...; then ... else rc=$?; fi` or a guarded call, never a
  bare invocation.
- `${TEMP_DIR}/secret-output-dirty/secrets.json` exists and contains a finding
  for `aws-credential-export`.
- On every failure branch, `log_fail` with a message that says which direction
  failed. Both branches calling `log_pass` is the exact defect `8f7bc56` removed
  from this same block; do not reintroduce its shape.

Do **not** add a hand-maintained test count anywhere. The pass total moves from
23 to 25 and nothing should assert that number — that is finding 7b, twice
burned already.

**4. Demonstrate the check can fail, per Definition of done.** In a *copy* of
the suite, delete the planted `export` line from the fixture (leaving the file
and the assertions), run it, and confirm the new assertion goes red with the
right message; restore. Record the command and output. This is the
demonstration task.md asks for by name: *"removing the planted secret turns the
new assertion red."* An assertion whose red has never been seen is the thing
being fixed.

**5. Re-run `bash testing/run-gate.sh`** end to end and confirm `GATE: PASS`
with the security suite at 25 passed / 0 failed / 0 skipped on this host.

**6. Write `docs/KNOWN_ISSUES.md:123-126`** last, from the recorded evidence
rather than from intent — exit code observed, `RuleID` observed, mutation result
observed. If step 1 landed on Branch B, that paragraph must also say that
`secret-scan.sh` was scanning in git mode against non-git fixtures and that the
clean case had therefore been proving nothing.

### On `verify_red` — stated now so it is not discovered as a surprise

Item 10 is a **missing check over behaviour that may already be correct**. Under
Branch A the new assertion passes the moment it is written, so `verify_red` has
nothing to go red on for this item, and that is a property of the item, not a
failure of the work. task.md's claim that item 10 is "now gateable" is true in
the sense that the gate *executes* this file (`c6322d6`) — it does not promise
the new assertion starts red. Under Branch B it starts red for a real reason and
the pipeline behaves normally.

If Branch A holds: do not break the scanner, pad the fixture, or weaken the
assertion to produce a red. Report plainly that `verify_red` could not go red
here, with the step-4 mutation standing as the discrimination evidence instead,
and put that sentence in `docs/KNOWN_ISSUES.md` too. Reporting a red that was
engineered is the same lie as reporting a green that was not earned.

## Constraints the implement stage must respect

- **`scripts/**` is a `publish-packages.yml` trigger path** (`.github/workflows/publish-packages.yml:6-11`).
  A push of `scripts/security/secret-scan.sh` **to trunk** republishes every
  package at `${BASE_VERSION}-build.${run_number}` and ships it to installed
  machines via the six-hourly updater — the accident that workflow's own comment
  (`:15-20`) records happening twice on 2026-12-13. Work here is on
  `work/code-run`, so a branch push is safe; the hazard is at merge. Prefer the
  caller-only fix (Branch A). If Branch B forces a wrapper change, say so
  explicitly in the commit message so the merge is a decision and not a
  surprise. `tests/security/**` and `docs/**` are not trigger paths.
- **Do not make the scanner guards unconditional.** `command -v gitleaks` at
  `:285` must keep skipping on a host without it. task.md says this in as many
  words, and `security-scan.yml:204-206` explains why.
- The suite runs `set -e` (`:5`). A command expected to exit non-zero must be
  guarded or the suite dies mid-run and reports whatever it had counted so far.
- No `|| true`, and no `tee` without `pipefail`, anywhere near this work —
  `testing/run-gate.sh`'s header is explicit that the hub detects that shape.

## Will NOT do

- **task.md items 1, 2, 3, 4 and 8 (other than 8b).** All are under *Out of the
  gate's reach*; `verify_red` cannot go red on any of them. Items 1 and 2 need
  root, loop devices and both grub-install platforms; item 3 is a comment, which
  no test can verify; item 4 is reproduction work; item 8 needs a real ISO,
  which cannot exist in a `code` worktree because `output/` is gitignored, and
  belongs to `nubifer run verify_iso --in-place`.
- **Re-fixing items 5, 6, 7, 9 or 8b.** All verified present in this worktree
  above. `.reviews/pr-reviewer.md` being `status: open` is a stale file.
- **Correcting `docs/KNOWN_ISSUES.md` item 4's overstatement** of the
  `verify-iso-contents.sh` zero-compare — already done at `:127-138`, which now
  says *latent, not active* with the measured `Checked 11 file(s).` evidence.
- **Widening `testing/run-gate.sh`.** The other `tests/security/*.sh` suites
  mostly assert that a script *contains* a string; adding them would add checks
  that cannot fail, which is the defect, not the fix.
- **Editing `security/gitleaks.toml`.** Loosening the allowlist or adding a rule
  to make the fixture match is the "obvious wrong fix" task.md names. The
  fixture must match a rule that already exists. If it does not match, the
  fixture is wrong — not the config.
- **Any `packaging/` change, anything needing the GPG passphrase or org-level
  secrets, and wiring `build/setup-calamares-minimal.sh` into any workflow.**
- Touching `.orchestrator/task.md`. Marking item 10 DONE has been a separate
  task-file commit for every prior item (`6b9ed58`, `fd69c47`, `84a57f7`); keep
  that pattern rather than mixing it into the fix.

## CLAUDE.md claims I could not confirm against the repo

Everything CLAUDE.md names that this plan depends on was checked and exists:
`installer/calamares/`, `scripts/security/`, `.github/workflows/build-iso.yml`,
`docs/KNOWN_ISSUES.md`, `testing/` and the `trunk` branch convention. Two
caveats worth stating, neither of which blocks the work:

1. CLAUDE.md's *Testing → Quick Test Cycle* says "Push to `trunk` triggers
   GitHub Actions build". That contradicts *ISO Build Policy* in the same file
   ("Pushes NEVER trigger ISO builds") and contradicts the repo:
   `build-iso.yml` is dispatch/cron only. The ISO Build Policy section is the
   accurate one. This is cosmetic for item 10 but it is the same class of stale
   claim the task is about, so it is recorded rather than silently worked around.
2. CLAUDE.md's *Autonomy & Permissions* lists `python3`, `find`, `cat` and "any
   command using shell substitution" as auto-approved. In this stage's sandbox
   they were not: `gitleaks version`, `mkdir`, `printf >file` and
   `bash scripts/security/secret-scan.sh ...` were all refused, and `Write`
   outside the worktree was denied. **That refusal is the sole reason step 1's
   probe is unresolved in this plan.** The implement stage should expect to need
   those permissions and should not read the gap as a finding about the repo.

Neither CLAUDE.md nor `.orchestrator/task.md` carried a truncation warning; both
were read in full.
