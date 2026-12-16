# Task: cover the scan subcommand (spec 6.3, 6.4)

Spec: `.kiro/specs/nubifer-unified-cli/tasks.md`, items 6.3 and 6.4.
Pipeline: `coverage` — the code works; almost nothing tests it.

## Measured before writing this

    src/nubifer_cli/cmd/scan.py    57 statements, 43 missing, 16% covered

Package total on trunk: 44%, 204 covered statements. `workspace.py` is at 93%
because `test_workspace.py` covers it; nothing covers `scan.py` beyond import.

Stated because two earlier tasks here were written from spec checkboxes without
measuring, and one asserted a defect that did not exist.

## What to cover

- **6.3 — scan JSON output is valid.** Whatever `scan` emits as JSON must parse,
  and must carry the fields a consumer reads. Assert on parsed structure, not on
  a substring of the rendered text.
- **6.4 — scan results are persisted.** A scan writes its results where it says
  it does, and a subsequent read finds them. Assert the round trip.

`scan.py` shells out to the security scanning scripts. **Do not invoke the real
scanners** — syft, grype and gitleaks are installed on this host and a real scan
is slow and machine-dependent. Fake the subprocess boundary the way
`tests/test_workspace.py` does with `FakeWorkspaceBackend`; copy that shape
rather than inventing a second one.

Use hypothesis where a property generalises (scan payload shapes are a candidate)
and a plain test where it does not. Do not write a `@given` whose body ignores
its parameters — on record here as `test_vuln_properties.py`.

## The gate, and its honest limit

`coverage` needs the suite GREEN and `bash testing/measure-coverage.sh` to
strictly INCREASE — covered statements, not a test count. It is weaker than
`code`'s red-to-green: nothing can be made to fail first, so a test asserting the
wrong thing raises coverage as well as a correct one. Make each assertion state
what it expects and why.

## How to run things

    bash testing/run-gate.sh          # suite, pass/fail
    bash testing/measure-coverage.sh  # the number the gate compares

Exactly those. Permission rules match on the leading token, so `cd ... &&` chains
and `VAR=... cmd` prefixes match nothing even when the tool is granted. Scratch
files via `mktemp`, inside the worktree.

## Definition of done

- `bash testing/run-gate.sh` passes.
- `bash testing/measure-coverage.sh` reports more than 204.
- Tick 6.3 and 6.4 in the spec (`.kiro/` is gitignored; disk only).

## Out of scope

- Other `cmd/` modules, the security scripts themselves, any other component.
- No pip installs — PEP 668. `PYTHONPATH=src` plus apt `python3-coverage`.
