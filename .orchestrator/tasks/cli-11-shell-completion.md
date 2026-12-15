# Task: nubifer-cli shell completion (spec tasks 11.1 and 11.2)

Spec: `.kiro/specs/nubifer-unified-cli/tasks.md`, items 11.1 and 11.2.
Component: `components/nubifer-cli` (Typer app, `src/` layout).

## Why this one is `code`-shaped

11.1 is genuinely unimplemented. Every other open item in that spec (3.3-3.5,
5.3-5.5, 6.3-6.4, 10.3, 12.1) is a property test for behaviour that already
works, so a test written for it passes immediately and `verify_red` cannot go
red. This one has no implementation at all, so the failing test is real.

## Scope

### 11.1 Configure Typer shell completion

Typer ships completion support; it has to be enabled and exposed.

- Enable completion on the main app so `--install-completion` and
  `--show-completion` work for bash, zsh and fish.
- Check what the app currently passes to `typer.Typer(...)` before changing it.
  Do not add a hand-rolled completion generator — if Typer already provides it,
  the work is wiring, not invention.
- The CLI's subcommands and their aliases (`workspace`/`ws`, `creds`, `scan`,
  `config`) must all appear in generated completion.

### 11.2 Property test: generated completion scripts are valid

- For each supported shell, generating a completion script must succeed and
  produce non-empty output.
- A generated bash script must be syntactically valid — `bash -n` on it, which
  is a real check rather than a substring match.
- Assert the subcommand names appear. A completion script that omits half the
  commands is worse than none, and that is the regression this guards.
- Use hypothesis where a property genuinely generalises; a plain parametrized
  test over the three shells is fine where it does not. Do not add a `@given`
  that ignores its own parameters — that defect is on record in this repo
  (`test_vuln_properties.py`) and must not be reintroduced.

## How to run the tests here — use this exact command

    bash testing/run-gate.sh

That is the gate, and it already runs this component's suite as of `43bbbcf`.
**Use it instead of invoking pytest yourself.** A previous run of this task lost
its whole turn budget because the planner reached for

    cd components/nubifer-cli && PYTHONPATH=src python3 -m pytest -q
    PYTHONPATH=.../src python3 -c "..."

and both were refused: permission rules match a command by its leading token, so
a `cd ... &&` chain and a `PYTHONPATH=...` prefix match no rule even though
`python3` itself is granted. The gate script is granted as a whole and does the
same work.

There is no granted way to run the suite alone. `bash -c '...'` was considered
and deliberately NOT granted: an exact-string rule containing `bash -c` is still
a shell escape hatch, and the permission classifier refused it on exactly that
basis. Run the whole gate; it is a few seconds longer and it is the thing the
pipeline actually judges you by.

Write scratch files with `mktemp`, inside the worktree. Writes to `/tmp` paths of
your own invention are refused, and that also cost a previous run.

## Definition of done

- `bash testing/run-gate.sh` passes.
- The new test is shown to FAIL before the implementation and pass after —
  that is what `verify_red` and `verify_green` assert, so do not write the
  implementation first.
- Tick the spec boxes for 11.1 and 11.2 in
  `.kiro/specs/nubifer-unified-cli/tasks.md`.

## Out of scope

- **Do not touch `packaging/`, `scripts/`, `configs/`, `brand/` or
  `build/build-debs.sh`.** Those are `publish-packages.yml` trigger paths.
  `components/**` is one too, so this work must NOT be merged to `trunk`
  directly — it lands on a feature branch. Writing inside the run's own worktree
  is fine; that is what it is for.
- No changes to the other components.
- Do not install anything with pip. PEP 668 blocks it on this host, and the
  suite runs with `PYTHONPATH=src` precisely so it does not need to.
