# Plan — stage `plan` (pipeline `code`) — item 9, plus 8b

**This file replaces the item-7 plan that was here.** That one is stale: `task.md` now marks
item 7 `DONE (145336b)`, which `git log` confirms, and `.orchestrator/tests-written.md` likewise
still describes item 7's test stage. Nothing below inherits from either.

## Scope

`.orchestrator/task.md` **"Scope — gateable, and therefore the work a `code` run should do"**:

- **Item 9** — `tests/security/test_pipeline_integration.sh` invokes `generate-sbom.sh` and
  `vuln-scan.sh` positionally; neither script accepts positional arguments.
- **Item 8b** — the one fragment of item 8 still in scope: `testing/run-gate.sh`'s COULD NOT RUN
  message names dependencies that contradict the header of its own file.

Everything else in `task.md` is settled there: items 5, 6, 7 are DONE; item 8's real work moved
to `verify_iso --in-place` because an ISO can never exist in a `code` worktree (`output/` is
gitignored); items 1–4 are under "Out of the gate's reach — tracked here, verified by hand" and
are "not work for a `code` run". One carve-out, argued in step 4 below.

Neither `.orchestrator/task.md` nor `CLAUDE.md` carried a truncation warning; both were read in full.

---

## Measured on this worktree before planning (not taken on trust)

At `dd9c482`, so the implement stage need not re-derive any of it:

1. **The red is real and already present.** `bash tests/security/test_pipeline_integration.sh`
   → `Passed: 21  Failed: 2`, exit 1 — exactly the figure item 9 quotes. The suite entered the
   gate at `c6322d6`, and `python3 testing/verify-installed-disk.py --selftest` →
   `SELFTEST PASSED: 11/11`, so **these two failures are the gate's only red**. `verify_red`
   already has something genuine to go red on; no new test is needed to manufacture failure. The
   implement stage's job is to make it green *for the right reason*.

2. **The declared interfaces**, read from source:
   - `generate-sbom.sh:32-70` — `--chroot PATH`, `--iso PATH`, `--output DIR`, `--version VER`,
     `--quiet`. A positional arg hits `*)` → `echo "Unknown option: $1"; exit 1`.
   - `vuln-scan.sh:42-90` — `--sbom PATH`, `--dir PATH`, `--threshold LVL`, `--allowlist PATH`,
     `--output DIR`, `--quiet`, `--json-only`. Positional → `exit 2`.
   - `secret-scan.sh:43-60` — `--path PATH`, `--config PATH`, `--output DIR`, `--baseline PATH`,
     `--quiet`, `--json-only`, `--fail-on-leak`.

3. **The filenames the test asserts are also wrong** — item 9 requires these be checked "against
   what the scripts actually write, not against the names the test currently guesses":
   - `generate-sbom.sh --chroot D --output O --version V` → `O/nubiferos-<V>.sbom.json`
     (CycloneDX) and `O/nubiferos-<V>.sbom.spdx.json` (SPDX). Prefix is
     `nubiferos-$(get_nubiferos_version)` (`:329`), used at `:193`/`:203`. **Not**
     `sbom-cyclonedx.json`, asserted at test line 127. Without `--version` the prefix comes from
     `brand/brand.conf:12` (`BRAND_VERSION="0.1.7"`), so the filename would drift every release
     cycle — pass `--version` and assert a fixed name.
   - `vuln-scan.sh --sbom S --output O` → prefix is `basename S .sbom.json` (`:306`), giving
     `O/<prefix>.vulns.json` (`:310`) and `O/<prefix>.vulns.txt` (`:311`).
     `O/<prefix>.vulns.raw.json` (`:309`) is created and then **deleted** at `:380` — do not
     assert on it. **Not** `vuln-report.json`, asserted at test line 163. Note the suffix-strip
     only fires for a `*.sbom.json` name; today's fixture `test-sbom.json` would yield
     `test-sbom.json.vulns.json`.
   - `secret-scan.sh --path P --output O` → `O/secrets.json`, `O/secrets.sarif` (`:179-180`).
     The test passes a *file* path where the script wants a *directory*.

4. **A third positional call site in the same file, reproduced today.** Test 6 (lines 243-255)
   calls `secret-scan.sh` positionally too:

   ```
   --- Test 6: Secret Scanning ---
   Unknown option: /tmp/tmp.rasd2tNXDo/test-repo
   ✓ PASS: Secret scanning completes (may have findings)
   ```

   The script rejected its arguments outright and the suite reported PASS, because `log_pass` is
   called on **both** branches. This is `task.md` item 4's third bullet, which says it "**may**"
   do this and that "each must be reproduced before anything is changed — do not fix on the
   strength of the report." It is now reproduced, so that precondition is met. Step 4 bounds how
   far this goes.

5. **`grype` is installed but its database is absent — this is the trap that will bite.**
   `grype db status` → exit 1, `database does not exist`, `Status: invalid`. So
   `command -v grype` is true, Test 4 enters the block, and `vuln-scan.sh:338`
   (`grype "$target" -o json`) either stalls on a large network download or fails →
   `log_error "grype scan failed"; exit 2` → the fallback finds no output →
   `log_fail "Vulnerability scan script failed"`.

   **Fixing only the flags therefore leaves Test 4 red for a reason that is not a defect.** That
   is the exact shape `task.md` forbids: "a check that reports a finding when it did not run is
   worse still, because it spends attention on a defect that does not exist." The guard must
   cover the database, not just the binary.

6. **Tool inventory here:** `syft`, `grype`, `gitleaks` in `/usr/local/bin`; `jq`, `shellcheck`,
   `mcopy`, `mkfs.fat` present; **`yq` absent**, so `vuln-scan.sh:153-159` takes its grep
   fallback for the allowlist — harmless, noted so it is not mistaken for a bug. `jq` is a hard
   dependency of both wrappers (`generate-sbom.sh:314-318`, `vuln-scan.sh:401-404`, both exit on
   absence) and is in neither guard today.

7. **`scripts/**` is a `publish-packages.yml` trigger path** (that workflow, lines 6-9), so
   editing `scripts/security/*.sh` republishes every package at `${BASE_VERSION}-build.${run_number}`
   and ships it to installed machines via the six-hourly updater — the accident its own comment
   records happening twice on 2026-12-13. `task.md`'s "Out of scope" names this. The callee is
   correct and the caller is wrong, so caller-only is both the right fix and the publish-safe
   one. `tests/security/**`, `testing/**` and `docs/**` are not trigger paths; all three files
   below are safe.

---

## Files to touch

| Path | Change |
|---|---|
| `tests/security/test_pipeline_integration.sh` | Tests 3, 4, 6: replace positional invocations with each script's declared flags; re-point the post-call assertions at the filenames the scripts actually write; widen the prerequisite guards to what each script genuinely needs (`jq`, and a *usable* grype DB) so an unusable environment SKIPs rather than FAILs; make Test 6's failure branch a real `log_fail`. |
| `testing/run-gate.sh` | Item 8b: line 112's COULD NOT RUN message says "(mtools, qemu-img)", while lines 51-55 of the same file say the selftest needs mtools and **dosfstools** and explicitly does **not** need qemu-img. Fix the message — it is the one the operator actually sees. Comment/string only; no control flow changes. |
| `docs/KNOWN_ISSUES.md` | Correct the two findings `task.md` says are now resolved or overstated, and stop hand-maintaining the counts in two headings. Detail in step 6. |

No new files. Nothing under `scripts/`, `components/`, `configs/`, `brand/`, `packaging/`,
`.github/workflows/`, or `installer/calamares/`.

---

## Interfaces added or changed

No production interface changes. The wrappers' CLIs stay byte-identical. What changes is how the
test calls them:

```sh
# Test 3 — tests/security/test_pipeline_integration.sh:126
- "${SECURITY_SCRIPTS}/generate-sbom.sh" "${TEMP_DIR}/mock-system" "${TEMP_DIR}/sbom"
+ "${SECURITY_SCRIPTS}/generate-sbom.sh" --chroot  "${TEMP_DIR}/mock-system" \
+                                        --output  "${TEMP_DIR}/sbom" \
+                                        --version "test" --quiet
# assertion :127
- [ -f "${TEMP_DIR}/sbom/sbom-cyclonedx.json" ]
+ [ -f "${TEMP_DIR}/sbom/nubiferos-test.sbom.json" ]

# Test 4 — call at :162, fixture name at :147
- "${SECURITY_SCRIPTS}/vuln-scan.sh" "${TEMP_DIR}/test-sbom.json" "${TEMP_DIR}/vuln-report"
+ "${SECURITY_SCRIPTS}/vuln-scan.sh" --sbom   "${TEMP_DIR}/test.sbom.json" \
+                                    --output "${TEMP_DIR}/vuln-report" --quiet
# assertions :163 and :170
- [ -f "${TEMP_DIR}/vuln-report/vuln-report.json" ]
+ [ -f "${TEMP_DIR}/vuln-report/test.vulns.json" ]

# Test 6 — :248
- "${SECURITY_SCRIPTS}/secret-scan.sh" "${TEMP_DIR}/test-repo" "${TEMP_DIR}/secret-report.json"
+ "${SECURITY_SCRIPTS}/secret-scan.sh" --path   "${TEMP_DIR}/test-repo" \
+                                      --output "${TEMP_DIR}/secret-output" --quiet
```

Guard shape — the one judgement call here, stated plainly so a reviewer can reject it:

```sh
# Test 3 guard (:125)
if command -v syft >/dev/null 2>&1 && command -v jq >/dev/null 2>&1; then …
else log_skip "SBOM generation (syft or jq not installed)"; fi

# Test 4 guard (:145) — binary AND database
if command -v grype >/dev/null 2>&1 && command -v jq >/dev/null 2>&1 \
   && grype db status >/dev/null 2>&1; then …
else log_skip "Vulnerability scanning (grype, jq, or grype vulnerability DB unavailable)"; fi
```

This narrows nothing. `task.md`: "Do NOT make the guards unconditional. Absent scanners must
still skip — that policy is right." A `grype` whose DB does not exist **is** an absent scanner
for this test's purpose, as is a wrapper whose hard `jq` dependency is missing. The skip message
must name *which* prerequisite is missing so it can never be read as a pass. No `|| true`
anywhere. The existing `2>/dev/null` on the three script invocations should be **dropped** — it
hides the very `Unknown option:` line that exposed this bug.

---

## Order of work

1. **Reproduce before editing.** Run `bash tests/security/test_pipeline_integration.sh`; confirm
   `Passed: 21  Failed: 2`.

   *Permission note — this is what killed the two previous stages (max_turns, 18 then 17
   denials).* `.claude/settings.json` grants that command as an **exact match** (`dd9c482`): run
   it plain, with **no pipe, no redirect, no `tee`**, or it is denied. `grype db status` is
   likewise exact — no redirect when you run it yourself (inside the test script a redirect is
   fine; the script runs under the permitted command). Do **not** try to invoke `syft` or `grype`
   scans directly: those are deliberately un-wildcarded because both accept an output-file
   option, which `eb93902` caught as a write primitive. Also expect the sandbox to refuse writes
   outside the worktree and `$(...)`-derived redirect targets, regardless of what CLAUDE.md's
   auto-approve list says.

2. **Fix Test 3 (SBOM).** Flags, then assertion, then guard. Run the suite; `syft` needs no
   database so this one should genuinely execute and pass. **Confirm the asserted filename
   against what actually landed, not against this plan.** If the real name differs from
   `nubiferos-test.sbom.json`, the real name wins and this plan was wrong — item 9 is explicit on
   that point.

3. **Fix Test 4 (vuln scan).** Flags, fixture rename to `test.sbom.json`, assertion, and the
   DB-aware guard. Expect a SKIP on this host (measurement 5), visible as `Skipped: 1` with a
   message naming the DB. A skip is the honest outcome; a pass would be a lie and a fail would be
   a lie in the other direction. Keep the existing both-branches structure that tolerates a
   non-zero exit when findings exist — that part is legitimate (`vuln-scan.sh:383-392` exits 1
   above threshold) — but both branches must still assert the output file, as they already do.

4. **Fix Test 6 (secret scan) — bounded, and flagged rather than buried.**
   - **In:** the call site — same defect, same one-line shape, same file, now reproduced
     (measurement 4) — and `log_pass` on the failure branch becomes `log_fail`. `secret-scan.sh`
     documents exit 0 = no secrets / 1 = secrets found / 2 = script error (`:14-17`) and the
     fixture is a clean repo, so anything but 0 is a real failure. Add an assertion on
     `"${TEMP_DIR}/secret-output/secrets.json"` so the check proves the scan ran rather than that
     a script merely exited.
   - **Out:** planting a real secret and asserting it is *detected*. That is a new test case, not
     the repair of a broken call. It goes to KNOWN_ISSUES in step 6.
   - **If a reviewer judges even the "in" part to exceed item 9's "both call sites":** revert
     step 4 entirely and record all of Test 6 in KNOWN_ISSUES with the measurement-4 evidence.
     Raised explicitly because item 4 is filed under "Out of the gate's reach" even though this
     one line is now plainly inside it, and because the alternative — repairing two positional
     call sites while knowingly leaving the third beside them — is the thing this task forbids.

5. **Item 8b — `testing/run-gate.sh:110-113`.** Preferred fix: **delete the parenthetical**
   rather than correct it. `verify-installed-disk.py` already names its own missing prerequisite
   precisely, with a path — `"ERROR: selftest needs mtools (mformat/mmd/mcopy)"` (`:780`) and
   `"ERROR: selftest needs dosfstools (mkfs.fat) …"` (`:795-796`) — and the gate message already
   says "Install what it named above". A second hand-maintained copy of a list beside the thing
   that already prints it accurately is the same shape as 7b, whose own conclusion was "either
   derive it or stop asserting a number there; a wrong count is worse than no count." If a
   parenthetical is kept for the operator's benefit it must read `(mtools, dosfstools)` and must
   not mention qemu-img, which `:52-55` states the selftest never uses.

6. **`docs/KNOWN_ISSUES.md`**, last, so it records what landed rather than what was intended:
   - **Item 4, bullet 3** (lines 91-93, the `test_pipeline_integration.sh:248-252` secret-scan
     finding): promote from "may call `log_pass` on both branches" to **confirmed**, quoting the
     `Unknown option:` + `✓ PASS` output as evidence, and mark it fixed — or, if step 4 was
     reverted, leave it open with that evidence and with "may" removed, since it has been
     reproduced.
   - **Item 4, bullet 4** (lines 94-97, `verify-iso-contents.sh`): `task.md` asks for this
     correction twice. The entry says it "may print PASS having compared zero files"; measured
     against the real v0.1.6 ISO on 2026-12-15 it reported `Checked 11 file(s).` and an earned
     `PASS`. Rewrite as **latent** — a missing guard against a future layout change, not a check
     that lies today — and note the work now belongs to `verify_iso --in-place` per item 8.
     Overstating a finding is itself forbidden by this task's governing principle; this
     correction is the task holding itself to it.
   - **Item 4's heading** ("Six unverified high-severity findings") and the **section heading**
     at line 15 ("Four … Remain Open"): both are hand-maintained counts this commit makes stale
     — the third time a count here has gone stale inside the comment documenting staleness. Drop
     the numbers; enumerate without counting.
   - Record that item 9 is now **inside** the gate's reach (`c6322d6` put the suite in
     `run-gate.sh`), so the "Outside the Gate's Reach" framing no longer covers it.

7. **Demonstrate each fix fails for the right reason.** Definition of Done requires a mutation or
   injected failure, "not asserted. Inject into a copy, confirm the non-zero exit, restore."
   Minimum three, each into a **copy**, each confirmed non-zero, each restored:
   - revert the SBOM call to positional → expect `Unknown option:` and
     `log_fail "SBOM generation script failed"`;
   - keep correct flags but mutate the asserted SBOM filename to a name nothing writes → expect
     `SBOM generation did not produce CycloneDX output`. **This is the important one**: it proves
     the assertion is checked against reality rather than re-guessed;
   - restore Test 6's failure branch to `log_pass` and feed it a failing call → the suite goes
     green, demonstrating precisely the defect that was removed.
   Record the commands and exit codes in the commit message.

8. **Green the gate.** `bash testing/run-gate.sh` must exit 0 / `GATE: PASS`. Expect the security
   suite at roughly `Passed: 23  Failed: 0  Skipped: 1` (Test 4 skipped for the absent grype DB),
   component suites 167 tests, selftest 11/11. Anything else red is unrelated to this change and
   must be reported, not worked around.

**Order rationale:** reproduce before editing, so the fix is anchored to observed behaviour
rather than to this plan's reading of the source; Test 3 before Test 4, because Test 3 genuinely
executes and proves the flag-fix pattern while Test 4 can only be shown to skip correctly; docs
last, so they describe what landed; injections before done, because an unmutated fix is an
assertion and this entire task exists because assertions were trusted.

---

## Will NOT do

- **Touch `scripts/security/*.sh`.** The wrappers are correct; the callers are wrong — which is
  what item 9 asks ("Fix both call sites"). `scripts/**` also triggers `publish-packages.yml`
  (measurement 7), shipping a rebuilt package to every installed machine within six hours.
- **Make the syft/grype guards unconditional.** `task.md` forbids it in as many words, and
  `security-scan.yml:204-206` explains why. Absent or unusable scanners SKIP, naming the missing
  prerequisite.
- **Install a grype database**, by download or otherwise, to force Test 4 to run. That makes the
  gate network-dependent and slow; the skip is the honest verdict.
- **Add `|| true`, a bare `tee`, or any redirect that swallows a script's exit status.**
  `run-gate.sh:65-68` forbids this shape and the hub detects it from the output.
- **Item 8's real work** — `verify-iso-contents.sh`'s `CHECKED -eq 0` guard and exit 2 on an
  unparseable `MAP`. It needs an ISO, which cannot exist in a `code` worktree because `output/`
  is gitignored; it belongs to `verify_iso --in-place`. Only the KNOWN_ISSUES correction about it
  is in scope here. Do **not** build a fixture ISO with `mksquashfs` — that is what consumed the
  two dead runs, and `task.md` calls it "the wrong shape of test".
- **Items 1, 2, 3** (`test-install-bootloader.sh` ×2, `security-monitor.sh`'s comment). All under
  "Out of the gate's reach": 1 and 2 need root, loop devices and both grub-install platforms; 3 is
  a comment no test can verify, and `configs/**` is another publish trigger.
- **The `tests/security/` property suites** (`test_*_properties.py`). They need pytest+hypothesis,
  blocked by PEP 668 on this host, so any claim about them would be unverifiable here — which is
  the defect, not a fix for it.
- **Add the other `tests/security/*.sh` suites to the gate.** `run-gate.sh:47-49` excludes them
  deliberately: they assert that a script *contains* a string. Adding them would be adding more
  checks that cannot fail.
- **Write a planted-secret detection test** (step 4) — recorded in KNOWN_ISSUES instead.
- **Change `.orchestrator/project.yaml`'s `test_command`.** The gate is the project's to choose,
  not a running agent's — the precedent set when an earlier planner refused to repoint it mid-run.
- **Re-wire `build/setup-calamares-minimal.sh`** into any workflow (CLAUDE.md prohibition; a CI
  guard enforces it).
- **Touch `testing/verify-installed-disk.py`.** It is at 11/11 and items 5, 6, 7 are DONE.
- **Refresh `.orchestrator/tests-written.md`**, which still describes item 7's test stage. It
  belongs to the `test` stage, not to me.

---

## CLAUDE.md claims I could not confirm against the repo

- **`.kiro/specs/modern-cloud-auth/` does not exist.** CLAUDE.md names it as the Current Focus
  spec pointer; `.kiro/specs/` contains only `custom-linux-distro`. Verified directly this
  session, independently of the previous plan's identical claim. Nothing here depends on it, but
  the pointer is dead and the task.md context line "Phase 2 … Spec: `.kiro/specs/modern-cloud-auth/`"
  inherits the same dead pointer.
- **CLAUDE.md's "Testing / Quick Test Cycle" contradicts its own "ISO Build Policy".** The former
  says "Push to `trunk` triggers GitHub Actions build"; the latter says "Pushes NEVER trigger ISO
  builds". The ISO Build Policy section is the one dated and reasoned, so it is the one to
  believe. Not load-bearing here.
- **CLAUDE.md's "Auto-approve" list does not match this sandbox's actual behaviour.** It claims
  auto-approval for "bash build/build-debs.sh and other build scripts", `cat`/`head`/`tail`, and
  "any command using shell substitution". In this session, direct invocation of
  `bash scripts/security/generate-sbom.sh …` was denied, as were `$(...)`-derived redirect targets
  and writes outside the worktree. **The effective permission set is `.claude/settings.json`, not
  CLAUDE.md's prose** — plan around the former and expect exact-match grants (step 1). This is the
  single biggest turn-budget risk for the implement stage.
- Paths CLAUDE.md names that this plan relies on were all verified present:
  `docs/KNOWN_ISSUES.md`, `docs/fixes/`, `.github/workflows/build-iso.yml`, `brand/brand.conf`,
  `scripts/security/*`, `tests/security/*`, `testing/run-gate.sh`.
