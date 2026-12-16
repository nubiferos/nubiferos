# Task: cover the config subcommand (spec 10.3)

Spec: `.kiro/specs/nubifer-unified-cli/tasks.md`, item 10.3.
Pipeline: `coverage` — the code works; almost nothing tests it.

## Measured before writing this

    src/nubifer_cli/cmd/config.py   85 statements, 66 missing, 17% covered

The largest uncovered module in the package. Package total on trunk: 44%, 204
covered statements.

Stated because two earlier tasks here were written from spec checkboxes without
measuring, and one asserted a defect that did not exist.

## What to cover

**10.3 — config round-trip.** A value written through `config` is the value read
back. That is the property; everything else is detail.

Worth testing beyond the happy path, because a config layer is where these go
wrong:

- A key that was never set reads back as absent, not as an empty string.
- Setting a key twice leaves the second value, not both.
- A value containing whatever the storage format treats specially — quotes,
  newlines, `=`, unicode — survives the round trip intact. This is the obvious
  hypothesis property: generate values, write, read, assert equality.
- Reading from a missing or unreadable config file is a setup error, not a
  silently empty config. If the current code does the latter, that is a finding:
  record it rather than asserting the broken behaviour is correct.

That last point matters. `coverage` cannot fail on a wrong assertion, so a test
that enshrines current-but-wrong behaviour passes the gate and makes the defect
permanent. If something looks wrong, say so in the stage report instead of
pinning it.

**Do not write to the user's real config.** Point the module at a temp path via
whatever seam it already has, or fake the filesystem boundary — see
`tests/test_workspace.py`'s `FakeWorkspaceBackend` for the shape used here.

Do not write a `@given` whose body ignores its parameters — on record here as
`test_vuln_properties.py`.

## The gate, and its honest limit

`coverage` needs the suite GREEN and `bash testing/measure-coverage.sh` to
strictly INCREASE — covered statements, not a test count. Weaker than `code`'s
red-to-green: nothing can be made to fail first.

## How to run things

    bash testing/run-gate.sh          # suite, pass/fail
    bash testing/measure-coverage.sh  # the number the gate compares

Exactly those. Permission rules match on the leading token, so `cd ... &&` chains
and `VAR=... cmd` prefixes match nothing. Scratch files via `mktemp`, inside the
worktree.

## Definition of done

- `bash testing/run-gate.sh` passes.
- `bash testing/measure-coverage.sh` reports more than 204.
- Tick 10.3 in the spec (`.kiro/` is gitignored; disk only).

## Out of scope

- Other `cmd/` modules, any other component.
- No pip installs — PEP 668. `PYTHONPATH=src` plus apt `python3-coverage`.
