# Task: cover the workspace subcommand (spec 3.3, 3.4, 3.5)

Spec: `.kiro/specs/nubifer-unified-cli/tasks.md`, items 3.3, 3.4, 3.5.
Pipeline: `coverage` — the code already works; it has no tests.

## Verified genuinely open before this was written

`components/nubifer-cli/tests/` contains only `test_common.py`, which covers
`nubifer_cli.lib.common` alone — message prefixes and exit codes, 29 tests,
class-based. Nothing touches `cmd/workspace.py`. Measured baseline for the whole
package: **8.56% of statements, 38 covered**.

That check matters: two tasks in this directory were written from spec
checkboxes without it, and one (`build-noninteractive-prompts.md`) asserted a
defect that did not exist. The boxes are wrong in both directions.

## What to cover

`src/nubifer_cli/cmd/workspace.py`. The three spec items name the properties:

- **3.3 — creation persistence.** A created workspace is still there afterwards.
- **3.4 — list completeness.** Every created workspace appears in `list`; nothing
  else does.
- **3.5 — switch updates current.** After `switch`, `current` reports the target.

`workspace.py` delegates to the existing `nubifer-workspace` shell script via
subprocess (spec 3.1). So these are tests of the CLI layer: that it builds the
right invocation, passes arguments through, and maps results and exit codes
correctly. **Do not shell out to the real `nubifer-workspace`** — it mutates real
workspace state on this machine. Fake the subprocess boundary.

Use hypothesis where a property genuinely generalises — workspace names are an
obvious generator — and a plain test where it does not. Do not write a `@given`
that ignores its own parameters; that exact defect is on record in this repo
(`test_vuln_properties.py`).

## The gate, and what it will and will not catch

`coverage` requires the suite to stay GREEN and
`bash testing/measure-coverage.sh` to strictly INCREASE. That number is covered
STATEMENTS in `components/nubifer-cli`, not a test count — chosen deliberately,
because a count is satisfied by one `def test_x(): pass` and coverage mostly is
not.

It is still weaker than `code`'s red-to-green, and the weakness is specific:
there is no prior state where the behaviour is absent, so nothing can be made to
fail first. A test asserting the wrong thing about `workspace.py` raises coverage
just as well as a correct one. The honest defence is that assertions have to be
about behaviour someone can check — so make each one say what it expects and
why, and do not assert on incidental strings.

## How to run things here

    bash testing/run-gate.sh          # the suite, pass/fail
    bash testing/measure-coverage.sh  # the number the gate compares

Use those exact commands. Permission rules match a command by its leading token,
so `cd ... &&` chains and `VAR=... cmd` prefixes match no rule even when the
underlying tool is granted — two earlier runs lost their whole turn budget to
that. Write scratch files with `mktemp`, inside the worktree.

## Definition of done

- `bash testing/run-gate.sh` passes.
- `bash testing/measure-coverage.sh` reports a higher number than 38.
- Tick 3.3, 3.4 and 3.5 in the spec. (`.kiro/` is gitignored, so that lands on
  disk only and no commit can carry it.)

## Out of scope

- `components/**` is a `publish-packages.yml` trigger path, so this must NOT be
  merged to `trunk` directly — it lands on a feature branch. Writing inside the
  run's own worktree is fine.
- Do not touch the `nubifer-workspace` shell script, the other `cmd/` modules, or
  any other component.
- Do not install anything with pip; PEP 668 blocks it. The suite runs with
  `PYTHONPATH=src` and coverage comes from the apt `python3-coverage`.
