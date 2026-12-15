# Plan — item 8 (+8b): the ISO fidelity check that cannot report "compared nothing"

## What is actually left

Verified against this worktree before planning, not assumed:

| task.md item | State | Evidence |
|---|---|---|
| 5, 6, 7a, 7b, 7c | **DONE** | `390c1aa`, `121e893`, `f894b98`, `145336b` all in `git log`. The four `ENC_UNKNOWN_WHY_*` constants exist (`verify-installed-disk.py:89-92`) and are wired at all four call sites (`:424`, `:434`, `:462`, `:500`). `run-gate.sh:19-28` no longer asserts a hand-maintained count. |
| 8 | **OPEN** | `verify-iso-contents.sh:82` echoes `CHECKED` and never compares it; `:101` prints PASS on `FAIL=0` regardless. |
| 8b | **OPEN** | `run-gate.sh:112` tells the operator to install "mtools, qemu-img"; `:51-55` of the same file says mtools + **dosfstools** and explicitly NOT qemu-img. |
| 1, 2, 3, 4 | Out of the gate's reach — **not this run's work**, per task.md | — |

Baseline measured this stage: `bash testing/run-gate.sh` → `GATE: PASS`,
`component suites run: 4`, `SELFTEST PASSED: 11/11 verdicts correct`.

## The problem this plan has to solve first, stated plainly

`testing/run-gate.sh` **does not run** `testing/verify-iso-contents.sh` — its own
header says so at `:39-41`, and the reason given is factual: that script needs a
built ISO. So as the gate stands, no change to `verify-iso-contents.sh` can make
`verify_red` go red, and the run would fail at `verify_red` for the same reason
an earlier run did.

Two further facts close off the route task.md suggests:

- `output/` **does not exist in this worktree** and cannot. It is in
  `.gitignore:3`, a run builds its worktree from committed state, and
  `verify_iso.yaml` already records that the pipeline must be run `--in-place`
  from the project checkout. So "a real run against the fetched ISO" is
  **structurally impossible from here**. It is recorded below as a manual
  follow-up rather than quietly dropped.
- Therefore the guard has to be demonstrated some other way, and the only way
  that is a *test* rather than an assertion is a fixture the gate can build
  itself.

**Resolution: give `verify-iso-contents.sh` a `--selftest` that builds tiny
synthetic ISOs, and run that from the gate.** Confirmed feasible: `mksquashfs`,
`xorriso` and `unsquashfs` are all present on this host (`/usr/bin/...`), all
unprivileged, and the fixture is a handful of KB. This mirrors the convention
`verify-installed-disk.py` already established (synthetic fixtures, a case list,
assertions on printed output, `SELFTEST PASSED: N/N`).

**What I am deliberately NOT doing:** changing `test_command` in
`.orchestrator/project.yaml`. It stays `bash testing/run-gate.sh`. A previous
planner refused to repoint the gate mid-run and task.md endorses that refusal.
Adding a newly-runnable check *inside* the gate body is a different act, and
necessary — but a reviewer should be able to disagree with it knowingly, so:
the exclusion at `run-gate.sh:39-41` is justified by "needs a built ISO", and a
selftest over synthetic fixtures does not need one. That exclusion comment must
be amended in the same commit, or it becomes exactly the stale claim this task
exists to kill.

## A correction to task.md's suggested injection — read before demonstrating

task.md says to demonstrate by pointing `MAP` "at a path the squashfs does not
carry". Walking `:62-81`, that does **not** exercise the zero-compare bug:

- mapped path absent from ISO **and** present in source at the commit → the
  `MISSING from ISO` branch sets `FAIL=1`, so it already exits 1 today;
- mapped path absent from ISO **and** absent from source at the commit →
  `continue`, no `FAIL`, `CHECKED` stays 0 → **PASS over zero comparisons**.

Only the second is the defect. An implementer who demonstrates with the first
will have shown a failure that was already failing, for an unrelated reason —
a fake demonstration, which is the thing this task is about. The fixture must
make the **repo side** miss too.

This also confirms task.md's own framing: the bug is **latent, not active**. The
real v0.1.6 run reported `Checked 11 file(s).` and its PASS was earned.

## Files to touch

| Path | Change | Owner |
|---|---|---|
| `testing/verify-iso-contents.sh` | Accept `--selftest`; let `MAP` come from `$VERIFY_ISO_MAP_FILE` when set (inert otherwise); add the selftest harness + cases | **test** stage |
| `testing/verify-iso-contents.sh` | The two guards: unparseable/empty `MAP` → exit 2; `CHECKED -eq 0` → exit 1 "compared zero files" | **implement** stage |
| `testing/run-gate.sh` | `:112` — replace "mtools, qemu-img" with "mtools, dosfstools" (8b); amend the `:39-41` exclusion so it no longer claims this script never runs here; add a third section running the new selftest | **implement** stage |
| `.github/workflows/component-tests.yml` | New step running the ISO-contents selftest, installing `squashfs-tools xorriso` (CI runs the selftests directly — it never invokes `run-gate.sh`; confirmed by grep) | **implement** stage |
| `docs/KNOWN_ISSUES.md` | Correct item 4's fourth bullet (`:94-97`) to "latent, not active" with the measured `Checked 11 file(s).`; move it to resolved once the guard lands; record the undemonstrable real-ISO re-run | **implement** stage |

The ownership split matters: if the **test** stage writes the guards, there is no
red left to go green. If it cannot touch `$VERIFY_ISO_MAP_FILE`, it cannot write
a runnable test at all — hence that one inert hook is test-owned, exactly as the
shared constant block was last run.

None of these paths triggers `publish-packages.yml` (its paths are
`components/**`, `scripts/**`, `configs/**`, `brand/**`, `packaging/**`,
`build/build-debs.sh`, `build/publish-repo.sh` — confirmed at
`publish-packages.yml:5-22`). Nothing here ships a package.

## Interfaces added or changed

```
# testing/verify-iso-contents.sh
verify-iso-contents.sh --selftest            # synthetic fixtures, no ISO needed
verify-iso-contents.sh <iso> <commit> [ref]  # unchanged

VERIFY_ISO_MAP_FILE=<path>   # env; when set, MAP is read from this file
                             # instead of the built-in heredoc. Unset =>
                             # byte-identical behaviour to today.

# exit codes
0  every mapped file compared and matched
1  a mismatch, a MISSING-but-in-source file, OR  <-- new
   CHECKED -eq 0 ("compared zero files")         <-- new
2  setup error: missing tool, absent ISO, commit not in history, OR
   MAP empty / no line with two non-empty tab-separated fields  <-- new

# stdout contract the selftest and the gate assert on
"compared zero files"                      # on the new exit-1 path
"SELFTEST PASSED: N/N checks correct"      # N derived, never hand-written
```

```
# testing/run-gate.sh — third section, same discipline as the existing two
bash testing/verify-iso-contents.sh --selftest
  rc 0 + "SELFTEST PASSED: N/N" with N>0 -> PASS
  rc 2                                   -> COULD NOT RUN -> status=1 (never 0)
  rc *                                   -> FAILED        -> status=1
```

## Order of work

1. **8b first** — one line at `run-gate.sh:112`. It has no red of its own, it is
   isolated, and doing it before the file grows a third section avoids editing
   the same region twice.
2. **The `MAP` parse guard (exit 2)** — before the count guard, because it
   decides which of the two new exits a blank `MAP` takes. Nothing was asked
   for, so nothing was proven either way: that is a setup error, not a verdict.
3. **The `CHECKED -eq 0` guard (exit 1)** — at `:100-106`, ahead of the PASS
   branch, so a zero-file run can never reach `PASS`. Keep `Checked N file(s).`
   printing; the guard is an addition, not a replacement.
4. **Wire the selftest into `run-gate.sh`**, and in the same edit amend the
   `:39-41` exclusion comment. Hazard: `:90` already does
   `trap 'rm -f "$selftest_log"' EXIT` — a second bare `trap ... EXIT`
   **replaces** it and leaks the first temp file. Use one trap covering both.
5. **The CI step** in `component-tests.yml`, beside the existing disk-selftest
   step at `:127-142`, installing `squashfs-tools xorriso`. Without it the new
   check runs locally and nowhere else — a check that does not run in CI is half
   the defect class this task is closing.
6. **Demonstrate both guards by injection**, into a copy, then restore:
   - blank `VERIFY_ISO_MAP_FILE` → expect exit 2, not 1 and not 0;
   - a `MAP` whose install path is absent from the fixture squashfs **and**
     whose repo path does not exist at the commit → today PASS +
     `Checked 0 file(s).`; after the guard, exit 1 + `compared zero files`;
   - a healthy fixture → still exit 0, with `Checked N file(s).`, N>0. This one
     matters most: it proves the guard did not simply break the passing path.
7. **`docs/KNOWN_ISSUES.md` last**, once the measurements above exist, so the
   entry records what was observed rather than what was intended.
8. **Re-run `bash testing/run-gate.sh`** — must end `GATE: PASS` with the
   component suites still at 4 and the disk selftest still at 11/11. Any change
   in either number means this work reached outside its scope.

## Will NOT do

- **Not** change `test_command` in `.orchestrator/project.yaml`. The gate command
  string is the project's to choose.
- **Not** fetch, build, or commit an ISO. `output/` is gitignored and cannot
  exist in a worktree; a 1.08GB artifact is not this run's business. The real-ISO
  re-run (`nubifer run verify_iso --in-place` from the project checkout) is a
  **manual follow-up to be recorded in `docs/KNOWN_ISSUES.md`**, not claimed as
  done. Do not assert it passed.
- **Not** touch items 1, 2, 3 or 4 of task.md, or the scripts they name
  (`test-install-bootloader.sh`, `security-monitor.sh`, `tests/security/**`,
  `build-iso.yml`, `scripts/security/**`). task.md puts them out of the gate's
  reach deliberately; `configs/**` and `scripts/**` are publish triggers besides.
- **Not** add, remove or rename any `verify-installed-disk.py` fixture or case.
  The count stays 11; it is a regression witness for this change, and moving it
  destroys that.
- **Not** add `tests/security/*.sh` to the gate. task.md considered and rejected
  that: they assert a script *contains* a string, so adding them adds checks that
  cannot fail.
- **Not** change the `MAP` contents, the 11 mapped paths, or the staleness
  check. This is a guard against a future layout change, not a remapping.
- **Not** write the real ISO's PASS up as a lie. It compared 11 files and the
  PASS was earned; overstating it spends attention on a defect that does not
  exist, which task.md forbids in as many words.

## Notes on CLAUDE.md

Every CLAUDE.md path I relied on was confirmed present:
`installer/calamares/settings.conf`, `modules/bootloader.conf`,
`modules/partition.conf`, `build/build-iso.sh`,
`.github/workflows/build-iso.yml`, `docs/KNOWN_ISSUES.md`, `VERSION`.
One correction, relevant because it is where a reader would look for the gate:
CLAUDE.md's **Testing → Quick Test Cycle** still says "Push to `trunk` triggers
GitHub Actions build". Its own **ISO Build Policy** section contradicts this —
"Pushes NEVER trigger ISO builds" — and the policy section is the accurate one.
Out of scope to fix here; noted so it is not read as current.
