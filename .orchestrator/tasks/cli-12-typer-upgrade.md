# Task: lift the `typer<0.20` cap, or prove it has to stay

Pipeline: `code` — this changes source and tests, and the gate can see all of it
(`components/nubifer-cli` is the gate's fourth tier).

## Why this exists

`components/nubifer-cli/pyproject.toml` pins `typer>=0.9.0,<0.20`. The cap was
added on 2026-12-17 in 546d5df to stop CI breaking, not because 0.20+ is known
bad:

    ImportError while importing .../tests/test_completion.py
    E   ModuleNotFoundError: No module named 'click'

This host resolves typer 0.19.2, whose metadata declares `click>=8.0.0`. CI
resolved **0.29.4**, which pulls pydantic, shellingham, annotated-doc and
typing-extensions and **no click** — typer dropped the dependency somewhere in
between. Collection aborted on the first `import click`, so **nothing was learned
about whether the rest of the suite works on 0.29.4**. The cap records "untested",
not "incompatible". That distinction is the whole task.

Lifting it matters because the remaining feature work lives here:
`.kiro/specs/nubifer-unified-cli` has open tasks, and a CLI held two dozen minor
versions behind its framework accumulates migration debt silently.

## Scope

### 12.1 Establish what actually breaks on modern typer

Install current typer (0.29.x) into a throwaway environment and run the suite.
Record, per failure, whether it is a TEST assumption or a SOURCE incompatibility.
The two known risk points, both in the completion work:

- `tests/test_completion.py` calls `typer.main.get_command(app)` and then
  `click.shell_completion.get_completion_class(shell)`. If modern typer no longer
  wraps click, `get_command` may not return a click `Command` and the whole
  approach to asserting completion candidates needs rethinking — not patching.
- `src/nubifer_cli/main.py` and the `cmd/` modules use typer's decorator surface.
  Check `Annotated`-style parameters, `typer.Option`/`typer.Argument` defaults,
  and whether `rich` formatting still routes the same way.

Do NOT fix anything in this step. Produce the list first.

### 12.2 Decide, then act on the decision

Three honest outcomes, and the task is done by reaching any of them:

- **Clean**: the suite passes on 0.29.x → widen to `typer>=0.9.0` (or a floor
  that reflects what is actually required) and delete the cap's comment.
- **Test-only breakage**: rewrite the affected tests against whatever API modern
  typer exposes for completion. `click` stays a declared dependency only if the
  tests still import it directly; if they no longer do, remove it.
- **Source breakage**: keep the cap, and replace its comment with the specific
  incompatibility and its upstream reference. A cap justified by a named breakage
  is a different artifact from one justified by "untested".

### 12.3 Keep the local/CI divergence from recurring

The defect was invisible locally because click also resolves from
`/usr/lib/python3/dist-packages` (the Debian `python3-click` package), so a local
pass never proved the declared dependencies were sufficient. Add a check that
would have caught it — the cheapest honest one is a CI step that installs the
package into a clean environment and imports every top-level module, failing if
anything resolves only by accident of the host.

## How to run the tests here — use this exact command

    cd components/nubifer-cli && PYTHONPATH=src python3 -m pytest -q

182 tests, ~3.5s. The gate (`bash testing/run-gate.sh`) runs this as its fourth
tier, so `verify_red`/`verify_green` can see this work.

For 12.1, do NOT install modern typer into system Python — PEP 668 blocks it and
`python3-venv` is unreliable on this host. Use `pip install --target <dir>` and
drive it with `PYTHONPATH`, which is how hypothesis was handled here before.

## Definition of done

- `bash testing/run-gate.sh` reports `GATE: PASS`.
- The cap is either gone, or present with a named, referenced incompatibility —
  the word "untested" no longer appears as its justification.
- Whatever is concluded about 0.29.x is demonstrated by a transcript, not
  asserted.

## Out of scope

- `packaging/nubifer-cli/**` and anything that republishes the APT repo. Note
  that `components/**` is itself a publish trigger, so landing a pyproject change
  republishes packages at a new build number; that is expected and unavoidable.
- Any change to `testing/run-gate.sh` or `test_command`.
- The `.kiro/specs/nubifer-unified-cli` feature tasks themselves. This is the
  dependency work that unblocks them, not the features.
