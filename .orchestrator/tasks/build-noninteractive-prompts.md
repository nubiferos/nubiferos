# Task: subsidiary build scripts still block on stdin (spec 3.1 and 3.2)

Spec: `.kiro/specs/non-interactive-build/tasks.md`, items 3.1 and 3.2.

## The defect, confirmed before writing this

    build/download-debian.sh:53   read -p "Re-download? (y/N): " -n 1 -r
    build/extract-debian.sh:104   read -p "Remove and re-bootstrap? (y/N): " -n 1 -r

`make iso-ci` already runs `sudo ./build-nubiferos.sh --non-interactive`, so the
top-level flag exists. It does not reach these two scripts. Under CI or any
unattended build, whichever of these fires reads from a closed or empty stdin —
so the build either hangs until a timeout or takes the default silently,
depending on what stdin happens to be. Neither is a decision anybody made.

Both prompts fire only when a previous artifact is already present, which is why
this has survived: a clean build never reaches either line.

## Scope

- Make both scripts respect non-interactive mode. Find how the mode is already
  signalled before inventing a new one — read `build/config.sh`,
  `build-nubiferos.sh` and whatever `--non-interactive` currently sets. If there
  is an existing variable, use it; if there is not, add ONE and use it in both
  places, not two different ones.
- Non-interactive must take an explicit, documented default at each site. Say in
  a comment which branch it takes and why. "Re-download?" and "Remove and
  re-bootstrap?" are destructive-ish; defaulting to *no* and proceeding with the
  existing artifact is the safe reading, but state it rather than leaving it to
  be inferred.
- Interactive behaviour must be unchanged when a human is at the terminal.

## The test, and the constraint that shapes it

**It must not download Debian or run debootstrap.** Those are slow and need the
network; a gate that does either is not a gate anybody will run. The seam is
that both prompts are reached only when the prior artifact exists, so a fixture
plus non-interactive mode exercises the branch without doing the work.

- The failing test must prove the script does not read stdin in non-interactive
  mode: run it with stdin closed (`< /dev/null`) under a timeout, with a fixture
  that makes the prompt branch reachable, and assert it completes rather than
  blocking.
- A test that merely greps for `read -p` is NOT acceptable. This repo's open
  task list exists because of checks that assert a script *contains* a string
  rather than that it behaves; adding another would be the exact defect.
- Put the test where the gate can see it. `testing/` is the right home —
  `scripts/` is a `publish-packages.yml` trigger path and `tests/security/` is
  for the security surface. If `testing/run-gate.sh` must be extended to run it,
  do that in the same change and say so, because a test the gate does not run is
  how item 11d got recorded.

## How to run the tests here — use this exact command

    bash testing/run-gate.sh

Use it instead of invoking pytest or a suite directly. Permission rules match a
command by its leading token, so `cd ... &&` chains and `VAR=... cmd` prefixes
match no rule even when the underlying tool is granted; two earlier runs of
another task lost their whole turn budget to exactly that. Write scratch files
with `mktemp`, inside the worktree — invented `/tmp` paths are refused.

## Definition of done

- `bash testing/run-gate.sh` passes.
- The new test fails before the fix and passes after. Do not write the fix first.
- Tick 3.1 and 3.2 in `.kiro/specs/non-interactive-build/tasks.md`.

## Out of scope

- `build/build-debs.sh` and `build/publish-repo.sh` are `publish-packages.yml`
  trigger paths. So are `packaging/`, `scripts/`, `configs/`, `brand/` and
  `components/`. Do not touch them.
- Do not trigger or modify any ISO build workflow.
- Do not "fix" the other prompts in the build tree beyond these two; the spec
  lists them as separate items and they are not this task.
