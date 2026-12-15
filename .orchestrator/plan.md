# Plan — subsidiary build scripts must not block on stdin (task: `.orchestrator/tasks/build-noninteractive-prompts.md`)

Run `20261215T203611-code-a3bd45`, worktree `/tmp/nubifer-work-380raa3d/tree`, branch `work/code-run`.
Task file: `.orchestrator/tasks/build-noninteractive-prompts.md` (NOT `.orchestrator/task.md`,
which is the spent item-11 task and a different subject). Gate: `bash testing/run-gate.sh`.

**This file replaces the item-11 plan that was here** (run `20261215T044440-code-c73a28`,
`# Plan — task.md item 11: secret-scan.sh reports "clean" when gitleaks itself fails`). That plan is
spent; `.orchestrator/tests-written.md` likewise still describes item 11's test stage and does not
apply to anything below.

Neither `CLAUDE.md` nor the task file carried a truncation warning in this stage's injection; both
were read in full.

---

## What is actually true in the tree right now (this changes the shape of the fix)

The task says the two `read -p` lines block. They are there, at the lines named:

    build/download-debian.sh:53   read -p "Re-download? (y/N): " -n 1 -r
    build/extract-debian.sh:104   read -p "Remove and re-bootstrap? (y/N): " -n 1 -r

But **each already has a `NON_INTERACTIVE` guard directly above it** (`download-debian.sh:49-52`,
`extract-debian.sh:100-103`), and each script already does `NON_INTERACTIVE=${NON_INTERACTIVE:-false}`
(both at line 16). These are committed, not stray working-tree edits — `git log` shows them in old
commits and `git status` is clean. So "make both scripts respect non-interactive mode" is **already
half done**, and a test that merely exports `NON_INTERACTIVE=true` and asserts no prompt would be
**green on the unmodified tree** and could never go red. That matters: `verify_red` must FAIL, so the
test has to be aimed at the part that is genuinely broken.

The genuinely broken part is the **default** — i.e. exactly the task's sentence "It does not reach
these two scripts":

- The CI / non-tty detection lives *only* in the wrapper, `build-nubiferos.sh:8-11`
  (`CI`, `GITHUB_ACTIONS`, `GITLAB_CI`, `JENKINS_URL`, `[ ! -t 0 ]`), which exports the result at
  `build-nubiferos.sh:56`.
- `build/config.sh` — the one file both subsidiary scripts source (`download-debian.sh:10`,
  `extract-debian.sh:10`) — **never mentions `NON_INTERACTIVE`**. Verified by grep: the only
  references in the entire tree are `build-nubiferos.sh` (4), `download-debian.sh` (2),
  `extract-debian.sh` (2). Nothing else consumes it, so changing its default has no side effect on
  any other build script.
- So whenever the wrapper is not the entry point — a direct `build/build-iso.sh` (which invokes both
  scripts at `build/build-iso.sh:164` and `:171`, passing no environment of its own), a direct
  `bash build/download-debian.sh`, or any CI step calling a build script directly — the mode defaults
  to `false` even under CI and with stdin closed. The guard is skipped and `read` takes whatever
  stdin happens to be: closed stdin makes `read` return 1 and `set -e` kills the build; a pipe makes
  it silently eat a byte of someone else's input. Neither is a decision anybody made, which is the
  task's complaint verbatim.

Two further facts, from reading the scripts, that the test design depends on:

1. `download-debian.sh` `main()` **deletes** `SHA256SUMS`/`SHA256SUMS.sign` (`:163-167`) and then
   calls `download_file` for each *before* the ISO. The ISO prompt is therefore the **third**
   `download_file` call, and the first two always invoke `wget`. A `wget` stub that fails loudly
   would abort the script under `set -e` **before** the prompt site is ever reached; the stub must
   succeed and create the file it was asked for.
2. `extract-debian.sh` checks `[ "$EUID" -ne 0 ]` and exits 1 at `:21-24` — **top-level, before any
   function definition and before the prompt**. An unprivileged run can never reach
   `bootstrap_debian`. The gate runs unprivileged, so the test must obtain an apparent EUID 0
   (`fakeroot`, present at `/usr/bin/fakeroot`; `unshare -r` as fallback, present at
   `/usr/bin/unshare`) or report could-not-run. Do **not** weaken, move, or condition that root check
   to make testing easier.

## Files to touch

| Path | What changes |
|---|---|
| `build/config.sh` | **Edit.** Add the single shared default for the already-existing `NON_INTERACTIVE` signal: when unset/empty, detect CI or a non-tty stdin and default to `true`, else `false`; `export` it. It goes here because this is the one file both scripts already source. No second variable is introduced. |
| `build/download-debian.sh` | **Edit — comments, plus at most line 16.** Keep the existing guard and its `return 0`; add the comment naming *which* branch non-interactive takes (keep the existing download, do not re-fetch) and why that is the safe reading. Line 16's `${NON_INTERACTIVE:-false}` becomes redundant once config.sh sets a default; leave it or drop it, but it must never override config.sh's value. |
| `build/extract-debian.sh` | **Edit — comments, plus at most line 16.** Same for "Remove and re-bootstrap?": non-interactive keeps the existing chroot and does **not** `rm -rf` it. Say so explicitly in the comment — this is the destructive one. |
| `testing/test-noninteractive-build-prompts.sh` | **New, written at the `test` stage.** The behavioural test described below. Bash, like every other harness in `testing/`. |
| `testing/run-gate.sh` | **Edit.** Add one block that runs the new test, in the same change — a test the gate does not run is how item 11d got recorded. Follow the existing block shape: exit 0 → PASS; exit 2 → `COULD NOT RUN` + `status=1`; anything else → `FAILED` + `status=1`. No `\|\| true`. |
| `.kiro/specs/non-interactive-build/tasks.md` | **Does not exist.** Create it only under the conditions in "Discrepancies" below. |

Nothing else. In particular `build-nubiferos.sh` is **not** edited: it already sets and exports the
variable correctly, and an explicit value from it always wins over config.sh's `:-` default, so the
two cannot disagree in effect. That does leave two copies of the detection expression, which is a
real (small) smell; the alternative — making the wrapper source `build/config.sh` — drags brand
loading and ~40 unrelated variables into a thin wrapper that works today, a far bigger blast radius
than this task earns. Record the duplication in a comment in `build/config.sh` pointing at
`build-nubiferos.sh:8-11`.

## Interfaces added or changed

```sh
# build/config.sh — NEW. The one definition for build-stage scripts; build-nubiferos.sh:8-11
# is the wrapper's pre-existing copy, and an exported value from it wins because of the :- default.
# The ${CI:-} form is required: config.sh is sourced by many scripts, some may run under `set -u`.
NON_INTERACTIVE="${NON_INTERACTIVE:-<true if CI|GITHUB_ACTIONS|GITLAB_CI|JENKINS_URL non-empty, or [ ! -t 0 ]; else false>}"
export NON_INTERACTIVE
# Contract: the value is exactly the string "true" or "false". Both existing call sites compare
# with [ "$NON_INTERACTIVE" = "true" ], so no other spelling is acceptable.
```

No function signatures change. `download_file()` and `bootstrap_debian()` keep their arguments and
their 0/1 return contract. No new CLI flag on either script — the env var is the existing signal.

```sh
# testing/test-noninteractive-build-prompts.sh — NEW executable contract
bash testing/test-noninteractive-build-prompts.sh
#   exit 0 = every case ran and passed
#   exit 1 = a case failed (a script prompted, or consumed stdin, or blocked)
#   exit 2 = COULD NOT RUN (no fakeroot and no working `unshare -r`) — a setup error,
#            not a verdict; run-gate.sh must render it as a red gate, never as a pass
```

## Order of work

1. **`test` stage first: write `testing/test-noninteractive-build-prompts.sh`, confirm it is RED, and
   record in `.orchestrator/tests-written.md` which assertion failed and with what output.** The fix
   is one `export` and three comments; written first, nothing would prove the gate can see it. Mind
   the trap above — the obvious test (`NON_INTERACTIVE=true`, assert no prompt) passes on the
   unmodified tree. Red comes from the *default* cases (1 and 3), with no `NON_INTERACTIVE` in the
   environment at all.
2. **Extend `testing/run-gate.sh` in the same change**, before touching `build/`. Re-run
   `bash testing/run-gate.sh` and confirm it reports `GATE: FAIL` *because of the new block*, not for
   some pre-existing reason. If the gate is already red for an unrelated reason, say so in the report
   instead of fixing it here.
3. **Then `build/config.sh`** — the default plus its comment. Re-run the gate: cases 1 and 3 flip to
   green. This ordering is what proves the default was the defect.
4. **Then the two comment edits** in `download-debian.sh` / `extract-debian.sh`. They change no
   behaviour, so the gate must stay green across them; if it moves, the edit did more than it claimed.
5. **Spec ticking last** (see Discrepancies), once the gate is green, so the tick records something
   true.
6. **Confirm the worktree is clean**: `git status --short` should show only the intended files. The
   test must leave no `downloads/`, `work/`, `logs/` or `nonint.*` residue in the repo — those paths
   are gitignored (`.gitignore:2-6`), which is exactly why residue is easy to miss.

## Test design — the non-obvious parts, so the `test` stage need not rediscover them

Hermetic by construction: no network, no Debian download, no `debootstrap`, no root.

- **Throwaway tree.** `PROJECT_ROOT` (`build/config.sh:51`) is recomputed from `BASH_SOURCE` and
  cannot be overridden from the environment, so fixtures would otherwise land in the real
  `downloads/` and `work/`. Create `tmp="$(mktemp -d -p "$REPO_ROOT" nonint.XXXXXX)"`,
  `cp -a build brand VERSION "$tmp"/`, build the fixtures under `$tmp`, and `trap` a guarded
  `rm -rf` of `$tmp` alone (assert it is non-empty and under `$REPO_ROOT` first). `config.sh` needs
  only `brand/brand.conf`, `VERSION` and a writable `logs/`, all of which the copy provides.
  (Copying `brand/` is reading it, not editing it; it stays out of scope for edits.)
- **PATH stubs, first on PATH.** `wget` must **succeed** and create its `-O` target (fact 1 above) —
  except when the URL ends in `.iso`, where it must print `STUB-WGET-ISO-DOWNLOAD-ATTEMPTED` and
  exit 1, so a real Debian download turns the test red instead of running. `curl` loud-fail (never
  reached: `command -v wget` finds the stub first). `gpg` exit 0 printing nothing — otherwise
  `verify_signature` contacts `keyring.debian.org`. `debootstrap`, `mount`, `umount`, `chroot` print
  a marker and fail; `check_dependencies` (`extract-debian.sh:53+`) only requires them to exist on
  PATH.
- **Fixtures that make the prompt branch reachable** — the whole seam:
  `$tmp/downloads/debian-12.8.0-amd64-netinst.iso` (a few bytes) for the download prompt;
  `$tmp/work/chroot/bin/` plus `$tmp/downloads/debian-iso-path.txt` containing the path to that
  fixture ISO for the extract prompt.
- **The stdin assertion.** `< /dev/null` alone is a weak oracle: `read` over a closed stdin returns
  at once, so "it completed" cannot distinguish *did not prompt* from *prompted and silently took the
  default*. Use a **sentinel**: stdin is a file holding a known line, the script runs as
  `bash -c '<script>; cat'`, and the test asserts the trailing `cat` emits the sentinel **intact**.
  `read -n 1` eats one byte, so a consumed stdin is unambiguous. Run everything under `timeout 30`
  and treat **exit 124** as the distinct "blocked" verdict.
- **Cases.**
  1. *download, default mode* — `NON_INTERACTIVE` **absent from the environment**, sentinel stdin.
     Assert: not 124; `Re-download?` never printed; sentinel intact;
     `STUB-WGET-ISO-DOWNLOAD-ATTEMPTED` never printed. **RED today.**
  2. *download, stdin closed* — the task's literal requirement. `< /dev/null` under `timeout`; assert
     it terminates (not 124) and logs the explicit non-interactive decision line.
  3. *extract, default mode* — as case 1, under `fakeroot` (fallback `unshare -r`, else exit 2),
     asserting `Remove and re-bootstrap?` is never printed, the sentinel is intact, and no
     `STUB-DEBOOTSTRAP` marker appears. **RED today.** Do **not** assert exit 0: past the prompt,
     `main()` continues into `configure_base_system`/`mount_chroot` against stubs and may legitimately
     fail. "Did not prompt, did not read stdin, did not block" is the whole claim.
  4. *interactive is unchanged* — `NON_INTERACTIVE=false` exported, sentinel stdin: the prompt text
     **must** appear and the sentinel **must** be consumed. Green before and after the fix, and it is
     the assertion that stops "delete the `read -p`" from counting as a fix. Without case 4, the
     cheapest way to pass 1-3 is to remove the prompts, breaking the task's "interactive behaviour
     must be unchanged when a human is at the terminal".
- If case 1 is also to assert exit 0, the stub `wget` must reproduce the real `SHA256SUMS` two-line
  shape that `verify_checksum` greps (`download-debian.sh:84`, `grep -B1 netinst.iso` then
  `grep debian-12.8.0-amd64`): line 1 `<digest>␣␣debian-12.8.0-amd64`, line 2 `-netinst.iso`, with the
  fixture's actual `sha256sum` as `<digest>`. Asserting markers only and skipping the exit-status
  claim is equally acceptable; what is not acceptable is asserting exit 0 while feeding a digest that
  cannot match.
- `set -uo pipefail`, no `|| true`, no `tee` without `pipefail` — `testing/run-gate.sh:70` is
  explicit that a wrapper swallowing its child's status is the shape the hub detects.
- **No assertion may grep the scripts for `read -p`, `NON_INTERACTIVE`, or any other string.** The
  task names this as the exact defect to avoid, and `testing/run-gate.sh:40-43` keeps most of
  `tests/security/` out of the gate for precisely that reason.

## Will NOT do

- **No edits to** `build/build-debs.sh`, `build/publish-repo.sh`, `packaging/`, `scripts/`,
  `configs/`, `brand/`, `components/` — `publish-packages.yml` trigger paths. (`brand/` and `VERSION`
  are *copied* by the test harness; copying is not editing.)
- **No ISO build triggered or modified.** No `gh workflow run`, no edit to
  `.github/workflows/build-iso.yml`.
- **No `.github/workflows/` change at all**, including `component-tests.yml`. CI does not run
  `testing/run-gate.sh` (verified — that workflow carries its own job list), so wiring the new test
  into CI, and installing `fakeroot` there, is a genuine follow-up but a separate change; this task's
  "how to run the tests here" is the local gate.
- **No other prompts fixed.** Grep confirms `download-debian.sh:53` and `extract-debian.sh:104` are
  the only `read -p` prompts in `build/` (`publish-repo.sh`'s two `read -r` are `while read` loops,
  not prompts, and are out of scope regardless). The root-level `test-non-interactive.sh` is a weak
  help-text/grep test of the *wrapper*; leave it exactly as it is — do not extend it, do not delete it.
- **No restructuring of the two scripts**: no `main "$@"` sourcing seam, no moving the `EUID` root
  check out of `extract-debian.sh`'s top level, no change to `download_file`/`bootstrap_debian`
  control flow beyond comments. The harness reaches both branches without any of it.
- **No new mode variable and no new flag.** `NON_INTERACTIVE` exists; it is reused. No
  `--non-interactive`/`--yes` flag is added to the subsidiary scripts.
- **No inverted default.** `NON_INTERACTIVE=${NON_INTERACTIVE:-true}` at line 16 of either script
  would pass cases 1-3 while silently breaking a human at a terminal. The default must come from the
  CI/tty detection.
- **No network and no `debootstrap`** anywhere in the test, and no ISO artifact committed.
- **Nothing from CLAUDE.md's backlog** — no `modern-cloud-auth` work, no LUKS2 experiment, no release
  steps, no `docs/KNOWN_ISSUES.md` edits. Only this task.

## Discrepancies and unconfirmed claims (read before the Definition of Done is ticked)

1. **`.kiro/specs/non-interactive-build/tasks.md` does not exist.** `.kiro/specs/` holds exactly one
   entry, `custom-linux-distro/`, which contains only `tasks.md`; its items 3.1 and 3.2 are "Create
   credential storage backend" and "Implement D-Bus interface" — unrelated to build prompts. A
   repo-wide grep finds the string `non-interactive-build` only inside the task file itself. The
   Definition of Done ("Tick 3.1 and 3.2 in `.kiro/specs/non-interactive-build/tasks.md`") is
   therefore not satisfiable as written, and I will not paper over that by inventing a spec history.
   **Instruction for `implement`:** if the file still does not exist, create it minimally and
   honestly — a header stating it was created during this run because the referenced spec was absent,
   then exactly the two items (3.1 `build/download-debian.sh`, 3.2 `build/extract-debian.sh`) ticked,
   each with a one-line statement of the default it now takes. Do **not** back-fill items 1.x, 2.x, or
   the "other prompts" items the task alludes to; guessing a spec's contents is worse than a two-item
   file that says what it is. Report that the file was created, not edited.
2. **CLAUDE.md claims I could not confirm against this repo:**
   - `.kiro/specs/modern-cloud-auth/` ("Current Focus … Spec:") — **does not exist**, and no file in
     the tree names its task 4.2. "Phase 2 is one task from done" is unverifiable from here.
   - "See `.kiro/specs/` for requirements/design docs" — `.kiro/specs/custom-linux-distro/` contains
     `tasks.md` only; there are no requirements or design documents there.
   - "Kiro Specs: `.kiro/specs/custom-linux-distro/`" (Links) resolves, but only to that one file.
   - Everything else this plan relies on **did** check out: `docs/KNOWN_ISSUES.md`, `docs/fixes/`,
     `build/setup-calamares-minimal.sh` (present, and correctly absent from CI), `testing/launch-vm.sh`,
     `testing/test-iso-boot.sh`, the whole Key Files table (`installer/calamares/settings.conf`,
     `modules/bootloader.conf`, `modules/fix-dev-mounts.conf`, `modules/partition.conf`,
     `scripts/grub-install-luks-wrapper.sh`, `build/build-iso.sh`,
     `.github/workflows/build-iso.yml`), and `make iso-ci` → `sudo ./build-nubiferos.sh
     --non-interactive` (`Makefile:34-38`), exactly as the task states.
3. **Two open review reports** sit in `.reviews/` from earlier runs (`pr-reviewer.md`: BLOCK,
   `security-reviewer.md`: APPROVE). They concern the item-11 secret-scanner work, not this task.
   Nothing in this plan claims they are addressed.
