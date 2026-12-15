# Plan — task.md item 11: `secret-scan.sh` reports "clean" when gitleaks itself fails

Run `20261215T044440-code-c73a28`, stage `plan`, pipeline `code`.
Worktree `/tmp/nubifer-work-kzkjkiin/tree`, branch `work/code-run`, HEAD `3868050`.

**This file replaces the item-10 plan that was here.** That one is spent —
`51b64ba fix: item 10 — secret detection now tested in the direction that can fail`.
`.orchestrator/tests-written.md` likewise still describes item 10's test stage and does
not apply to anything below.

Neither `.orchestrator/task.md` nor `CLAUDE.md` carried a truncation warning; both were
read in full.

---

## What is actually still open (verified, not assumed)

`.orchestrator/task.md` keeps superseded item numbers so old commits resolve. Before
planning I checked each Scope item against this worktree:

| Item | State at `3868050` | Evidence |
|---|---|---|
| 9 — wrappers called positionally | **DONE** | `8f7bc56 fix: item 9 — both wrappers called with the flags they actually declare` |
| 10 — detection only tested clean | **DONE** | `51b64ba`; `tests/security/test_pipeline_integration.sh:300-377` now has the dirty fixture + `dirty_exit -eq 1` + `jq -e 'any(.[]; .RuleID == "aws-credential-export")'` |
| 8b — gate names "mtools, qemu-img" | **DONE** | `testing/run-gate.sh:108-119` no longer lists tools; it defers to the message `verify-installed-disk.py` prints. Introduced by `8f7bc56` (`git log -S`) |
| B1 (pr-reviewer BLOCK) — self-match at `secret-scan.sh:204` | **DONE** | line 204 now reads ``export AWS_SECRET_ACCESS_[K]EY=<literal>``, the `[K]` style the repo already uses at `security-scan.yml:148-153`. **Not re-measured** — see "Could not verify" |
| **11a, 11b, 11c, 11d, 11e** | **OPEN — this plan** | below |

So this run is item 11 only. Items 1–4 and 8/8-ORIGINAL are "Out of the gate's reach"
and are not work for a `code` run; 5, 6, 7 are marked DONE in task.md and confirmed by
`390c1aa`/`121e893`, `f894b98`, `145336b` in the log.

### The defects, restated from the measured evidence

**11a** `scripts/security/secret-scan.sh:212-230`. `local exit_code=0; gitleaks dir … || exit_code=$?`
captures the status and never reads it (`SC2034`). stderr goes to `/dev/null` (`:217`),
`finding_count` defaults to `0` when `$json_report` is absent (`:227-230`), and
`jq 'length' … || echo "0"` (`:229`) turns an unparseable report into zero findings too.
A gitleaks *failure* therefore prints `✓ No secrets found!` and exits 0. Reviewer's
measurement, invalid TOML via `--config` over a directory holding a real exported AWS
secret: `exit = 0`, stdout `"✓ No secrets found!"`, `secrets.json exists: False`.

**11b** `:160-167`. `--config` is appended only `if [[ -f "$CONFIG_PATH" ]]`, with no
else branch. A typo in the path silently scans with gitleaks' bundled defaults, so none
of NubiferOS's five custom rules apply. Measured: a fixture whose only secret is
`export AWS_SESSION_TOKEN=…` (caught by `aws-credential-export`, not by any default
rule) → `exit 0, "✓ No secrets found!"` with a non-existent `--config`, `exit 1` with
the real one.

**11c** `:213` / `:220` pass `"$SCAN_PATH"` through to `gitleaks dir`, so the `File`
field — and therefore `[allowlist].paths` matching — is the path *as gitleaks walked
it*, absolute when the caller passes an absolute `--path` (the integration suite does).
`security/gitleaks.toml:50-67` entries are unanchored regexes: `test.*`, `example.*`,
`mock.*`, `fixture.*`, `dev/.*`. Measured over identical files: parent `mock-parent` →
0 findings; parent `clean-parent` → 2 findings; checkout under `home/tester/nubiferos` →
0 findings. CI is unaffected because `security-scan.yml` passes `.`; the wrapper and CI
still disagree about which allowlist entries bite.

**11d** `.github/workflows/security-scan.yml:201-215` installs `shellcheck` and
`pytest pyyaml hypothesis` and **no gitleaks** (confirmed by reading the step). Test 6
is guarded by `command -v gitleaks &>/dev/null` (`:285`), so both directions take
`log_skip` in CI. That is per policy — the step's own comment says to "let the heavier
scanners stay skipped rather than pretending the skips are passes" — but it means the
guard against the defect fixed here runs only on hosts that happen to have gitleaks.
**Record it; do not fix it by installing gitleaks or dropping the guard.**

**11e** `docs/KNOWN_ISSUES.md` carries `2026-12-15` on lines 18, 104, 124 and 185. Every
commit that introduced them is authored **2026-12-14** (`git log --date=format` on
`8f7bc56`, `51b64ba`, `3868050`), and `date +%F` here returns `2026-12-14`. The run id
says `20261215T…`, which is the UTC/local split; the repo's convention, per the
neighbouring entries and `security-scan.yml`, is the local date.

---

## Files to touch

| Path | What changes |
|---|---|
| `scripts/security/secret-scan.sh` | The whole of item 11's production fix: read gitleaks' exit status (11a), treat a missing/unparseable JSON report as an error rather than zero findings (11a), stop discarding stderr unconditionally (11a), make an unreadable `--config` a setup error (11b), scan as `cd "$SCAN_PATH" && gitleaks dir .` so allowlist matching matches CI (11c). Header docstring (`:14-17`) and `--help` text (`:85-90`) extended to name the new exit-2 cases. |
| `tests/security/test_pipeline_integration.sh` | Test 6 gains the failure-direction assertions. **Written by the `test` stage, not by `implement`.** `implement` may not weaken, skip or re-scope them. |
| `docs/KNOWN_ISSUES.md` | Item 4's secret-scan bullet: record 11a/11b/11c as fixed with the measured evidence; add the 11d limit-of-coverage paragraph; correct the 11e dates. |
| `.orchestrator/plan.md` | This file (already written). |

Nothing else. In particular **not** `security/gitleaks.toml`, **not**
`.github/workflows/*.yml`, **not** `testing/run-gate.sh`, **not** `.orchestrator/task.md`.

---

## Interfaces added or changed

`secret-scan.sh`'s CLI is unchanged — `--path`, `--config`, `--output`, `--baseline`,
`--quiet`, `--json-only`, `--no-fail`, `-h|--help`. `tests/security/test_secret_code_scan.sh`
asserts only that the file still contains `install_gitleaks`, `--config`, `--baseline`,
`json`, `sarif`, and that `--help` prints `Usage` (`:42-82`); none of that may be
removed.

What changes is the **exit contract**, which widens within its documented 0/1/2 shape:

```
secret-scan.sh [--path DIR] [--config TOML] [--output DIR] [--baseline FILE]
               [--quiet] [--json-only] [--no-fail]

  exit 0  gitleaks ran and reported no findings
  exit 1  gitleaks ran and reported >= 1 finding   (suppressed to 0 by --no-fail)
  exit 2  SETUP OR SCANNER ERROR — no verdict was reached. Now covers:
            - --path is not a directory                      (pre-existing)
            - unknown option                                 (pre-existing)
            - gitleaks could not be installed                (pre-existing)
            - NEW: --config names a path that is not a readable file
            - NEW: gitleaks exited with a status that is neither
                   "no findings" nor "findings found"
            - NEW: the JSON report is absent or not parseable by jq
```

Internal helpers in that file (shape, not prose — exact names are the implementer's):

```bash
die_setup <msg>            # log_error to stderr, exit 2. Never prints a success line.
resolve_abs <path>         # absolutise config/baseline/output BEFORE the cd of 11c
run_scan                   # returns 0 none / 1 found; calls die_setup on scanner error
```

No new flags. No change to `secrets.json` / `secrets.sarif` filenames or to `--output`
being a directory.

**One behavioural change worth stating:** after 11c, the `File` field in `secrets.json`
becomes relative to `--path` instead of absolute. The existing assertion at
`test_pipeline_integration.sh:367` keys on `.RuleID` only, so it is unaffected — but any
future assertion on `File` must expect the relative form.

---

## Order of work

1. **Reproduce all four code defects first, before changing a line.** The Definition of
   Done requires demonstration, not assertion, and task.md forbids fixing on the
   strength of a report. Build fixtures **under `/tmp` via `mktemp -d`, never inside the
   worktree** — a planted `export AWS_SECRET_ACCESS_KEY=` in a tracked file is exactly
   the B1 breakage that blocked the last run. Record exit code and stdout tail for:
   invalid-TOML `--config` over a dirty fixture (11a), non-existent `--config` over a
   fixture only a custom rule catches (11b), the same files under a `mock-*` parent vs a
   neutral parent (11c).
   *First, because every later step's "it now fails for the right reason" claim is
   measured against these baselines.*

2. **11b — unreadable `--config` → exit 2.** Smallest, and it must land before 11a so
   the two error paths stay distinguishable. `:160-167`: if `--config` was given and is
   not a readable file, `die_setup`. If it was *not* given and the default
   `$REPO_ROOT/security/gitleaks.toml` is missing, also `die_setup`, with a distinct
   message — a scan on bundled defaults is the silent-clean this task exists to kill,
   and no workflow calls this wrapper (`grep -rn secret-scan` over `*.yml` → nothing),
   so nothing depends on the lenient behaviour.
   *Before 11a, because otherwise the 11a fix gets credit for errors 11b should catch.*

3. **11a — read the status, and stop inventing zero findings.** Three parts, all in
   `run_scan`:
   - read `exit_code`. Treat the "no findings" status as 0-findings and the "findings
     found" status as 1; **anything else is `die_setup` (exit 2)**.
   - drop the blanket `2>/dev/null` on the authoritative JSON call. Capture stderr to a
     file or a variable and emit it on the error path only, so a clean run stays quiet
     for `--quiet`/`--json-only` callers but a failure's reason survives.
   - `if [[ ! -f "$json_report" ]]` → `die_setup`; and `jq 'length'` failing →
     `die_setup`, not `echo "0"`.
   *After 11b and before 11c, because this is the item's core and the gate test targets
   it directly.*

   **Decide the exit mapping by measurement, not by reading this plan.** `:216` passes
   `--exit-code 0`, which overrides gitleaks' default of 1 for "leaks found" — so under
   the flag as-written, *any* non-zero gitleaks status is an error and findings are read
   from the report. task.md's phrasing ("gitleaks' own exit 1 means secrets found") is
   the *default* semantics. Both are coherent; pick one and make the code say which:
   - keep `--exit-code 0` → non-zero is unambiguously an error (smaller diff), or
   - drop `--exit-code 0` → 0 = none, 1 = found, other = error.
   Confirm with one run before committing to either. The report-presence guard above is
   the part that holds regardless of which is true, so implement it either way.

   **The trap to avoid.** Do NOT satisfy the failure-direction test by pre-validating
   the TOML (`tomllib`, a `grep`, or a `--config` parse check). That would make the test
   green without ever reading gitleaks' status, leaving every *other* scanner failure —
   unreadable file, OOM, a future flag rename — still printing a green tick. The defect
   is "the status is never read"; the fix must read the status. 11b's existence-check is
   a separate, earlier guard and must not be stretched to cover parse errors.

4. **11c — make wrapper and CI agree on the path form.** Run the scan inside a subshell:
   `( cd "$SCAN_PATH" && gitleaks dir . … )`, capturing the subshell's status.
   Preconditions, all of which must be done *before* the `cd`:
   - absolutise `OUTPUT_DIR`, `CONFIG_PATH` and `BASELINE_PATH`, or they resolve against
     the scanned directory;
   - keep `mkdir -p "$OUTPUT_DIR"` before the `cd`.
   Note in a comment that an `--output` *inside* `--path` makes gitleaks scan its own
   report; out of scope to prevent, worth naming.
   *Last of the code changes, because it alters what "the report" contains and would
   otherwise confuse step 3's measurements.*

5. **Re-run the step-1 reproductions against the fixed script** and confirm each now
   exits non-zero / exit 2 for the stated reason. Then inject a mutation and confirm the
   new test goes red: revert just the `exit_code` read (or just the report-presence
   check) in a scratch copy, run the suite, see the failure-direction assertion fail,
   restore. Inject into a copy — never commit the mutation.

6. **`docs/KNOWN_ISSUES.md`**, last, so it describes what was measured rather than what
   was intended:
   - extend item 4's secret-scan bullet with 11a/11b/11c, each with its observed
     exit/stdout pair;
   - the 11a paragraph must also **soften the existing past-tense over-claim** at
     `:148-150` ("every exit-0 'clean' verdict this wrapper had ever produced was a
     statement about zero scanned input"), which implied closure while a zero-input
     exit 0 was still reachable;
   - 11c: the existing `:172-180` paragraph frames the absolute-path property as advice
     for writing fixtures. Say plainly that it *was* a production silent-clean and is
     now fixed;
   - 11d: a new paragraph stating that Test 6 skips in CI because
     `security-scan.yml:201-215` installs no gitleaks, that this is deliberate, and that
     the consequence is the regression guard runs only where gitleaks is present;
   - 11e: `2026-12-15` → `2026-12-14` on lines 18, 104, 124, 185. **Confirm provenance
     per line** with `git log -S '<the surrounding phrase>' --format='%h %ad'
     --date=format:'%Y-%m-%d'` rather than blanket-replacing the string — a date that
     genuinely belongs to a 12-15 event must stay.

7. **`bash testing/run-gate.sh`** — the pipeline's gate, and allow-listed. Expect
   `SELFTEST PASSED: 11/11 verdicts correct`, the component suites green, and the
   security suite at 24 passed + however many assertions the `test` stage added.

---

## What the `test` stage's new assertions must cover

Stated so `implement` knows what it is being measured against; `implement` does not
write these.

- **Required by task.md 11a:** an invalid `--config` (a file that exists but is not
  parseable TOML) over the existing dirty fixture must produce a **non-zero** exit and
  must **not** print a success line. Assert both — the exit code *and* the absence of
  `No secrets found`. Exit-code-only would pass against a script that printed the green
  tick and then exited 2.
- **Recommended for 11b:** `--config /nonexistent.toml` over the dirty fixture → exit 2.
  This is the one that discriminates between 11b's guard and 11a's, so it is worth
  having as its own case.
- **Recommended for 11c:** the dirty fixture placed under a parent directory whose name
  matches an unanchored allowlist entry (e.g. `mock-parent/scan-root/leaked-creds.sh`,
  scanned with an absolute `--path .../mock-parent/scan-root`). Pre-fix this returns
  exit 0 with zero findings — the reviewer measured exactly that case; post-fix it must
  return exit 1 with the `aws-credential-export` finding.
- All new cases stay inside the existing `command -v gitleaks` guard (11d).
- All fixtures stay under `${TEMP_DIR}`; the invalid-TOML file is generated at runtime,
  not committed.

---

## Will NOT do

- **Install gitleaks in CI, or make Test 6's block unconditional.** task.md 11d says so
  in as many words: absent scanners must still skip. The output is a KNOWN_ISSUES
  paragraph, not a workflow edit.
- **Touch `security/gitleaks.toml`.** Loosening the allowlist to make a fixture fire
  weakens real detection; the fix for a fixture that will not fire is to rename the
  fixture. (`KNOWN_ISSUES.md:180` already states this.)
- **Touch `testing/run-gate.sh`.** The gate already runs
  `tests/security/test_pipeline_integration.sh` as of `c6322d6`, so item 11 is gateable
  as-is. Repointing the gate mid-run is not a running agent's call.
- **Items 1, 2, 3, 4 and 8/8-ORIGINAL.** Out of the gate's reach by task.md's own
  scoping — root/loop-devices, a comment-accuracy fix, reproduction work, and an ISO
  that cannot exist in a `code` worktree. `verify_iso --in-place` owns item 8.
- **`testing/verify-iso-contents.sh`'s `CHECKED -eq 0` guard.** Explicitly reassigned to
  `verify_iso` by task.md item 8; not a `code` change.
- **The `|| true` on the SARIF call (`:224`).** The JSON report is the authoritative one
  and is what the new guards read; failing the whole scan because the secondary SARIF
  render broke is a bigger change than item 11 asks for. Add a comment saying which call
  is authoritative and why — do not re-plumb it.
- **`install_gitleaks()`'s pinned `GITLEAKS_VERSION="8.18.4"`** (`:41`) while the host
  runs 8.30.1. Real, noted by the reviewer under "could not check", and out of item 11's
  scope — the install path is never exercised here. If anything, a KNOWN_ISSUES line.
- **`packaging/`, `components/**`, `configs/**`** — task.md's Out of scope: pushing those
  to trunk fires `publish-packages.yml` and ships to installed machines.
- **Weakening or re-scoping any assertion the `test` stage writes.** If one looks wrong,
  say so in the implement report; do not edit it green.

---

## Could not verify

- **B1's fix, by re-running the scan.** `.claude/settings.json` allows
  `Bash(gitleaks version)` and `Bash(bash scripts/security/secret-scan.sh:*)` but not a
  bare `gitleaks dir`, and `mkdir`/`tar`/`git archive` into `/tmp` were denied here, so I
  could not reproduce the reviewer's `git archive`-and-scan. I confirmed the `[K]`
  guard is present at `:204` by reading the file; **the implementer should re-run the
  repo-wide CI-equivalent scan through the wrapper** (`bash scripts/security/secret-scan.sh
  --path . --config security/gitleaks.toml --output <tmp> --quiet`) and expect zero
  findings before committing anything new to `scripts/`.
- **gitleaks' exit codes for a config-parse failure, and the effect of `--exit-code 0`
  on them.** I could not run `gitleaks dir --help` (not allow-listed). Hence step 3's
  instruction to measure rather than assume; the report-presence guard is written so it
  holds either way.
- **Any real CI run.** No PR exists for `work/code-run`; everything about
  `security-scan.yml` above is read from the file at `:120-234`.
- **The three `tests/security/*_properties.py` suites.** They need `hypothesis`, which
  PEP 668 blocks on this host, and `testing/run-gate.sh:40-43` records the same. Not
  item 11's business.

## CLAUDE.md claims I could not confirm against the repo

- **`.kiro/specs/modern-cloud-auth/`** — cited twice ("Spec: `.kiro/specs/modern-cloud-auth/`",
  "Phase 2 … is one task from done"). `ls .kiro/specs/` returns only
  `custom-linux-distro`. The modern-cloud-auth spec directory does not exist in this
  worktree, so neither the Phase 2 task list nor the "only 4.2 remains open" claim can
  be checked here. Nothing in this plan depends on it.
- Everything else I needed resolved: `docs/KNOWN_ISSUES.md`, `docs/fixes/`,
  `.kiro/specs/custom-linux-distro/`, `build/setup-calamares-minimal.sh` (present and
  correctly *not* wired into any workflow), `scripts/grub-install-luks-wrapper.sh`,
  `installer/calamares/settings.conf`, `testing/verify-iso-contents.sh`, and `VERSION`
  (`0.1.7`, matching the stated dev cycle) all exist as described.
- The autonomy section lists many commands as auto-approved (`ls`, `find`, `cat`,
  `python3`, `git add/commit/push`). In this worktree `.claude/settings.json` is the
  narrower authority: its 24-entry allow list does not include `mkdir`, `cp`, `rm`,
  `tar`, `git archive`, `shellcheck`, or `gitleaks dir`, and several were denied to me
  during planning. The implement stage should prefer the Write tool for fixture
  creation and `mktemp -d` (allow-listed) for scratch space rather than shelling out.
