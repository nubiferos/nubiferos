# Task: cover the creds subcommand (spec 5.3, 5.4, 5.5)

Spec: `.kiro/specs/nubifer-unified-cli/tasks.md`, items 5.3, 5.4, 5.5.
Pipeline: `coverage` — the code already works; nothing tests it.

## Verified genuinely open before this was written

`components/nubifer-cli/tests/` contains `test_common.py` and nothing else.
No test references `creds` at all (`grep -rl creds tests/` returns nothing).
`src/nubifer_cli/cmd/creds.py` is 77 lines, entirely uncovered. Baseline for the
package on trunk: **8.56%, 38 covered statements.**

Why the check is stated: two tasks in this directory were written from spec
checkboxes without it, and one asserted a defect that did not exist.

## Why this module and not the workspace one

`test_workspace.py` already exists — but only on the unmerged branch
`feature/cli-workspace-coverage`, and a run now branches from trunk. Targeting
workspace again would re-derive work that is already written. `creds` does not
overlap anything on any branch.

## What to cover — these are SECURITY properties

All three are about credentials not leaking. Treat them as such: an assertion
that happens to pass is not the same as one that would catch a leak.

- **5.3 — no credentials in env vars.** Running any `creds` command must not put
  secret material into the environment of the child process or of the CLI
  itself. Assert on what is actually passed, not on a happy-path return.
- **5.4 — credentials bound to workspace path.** Credential lookup must be scoped
  to the active workspace; a command run under workspace A must not resolve
  workspace B's credentials.
- **5.5 — no credentials in error messages.** The failure paths matter more than
  the success ones here. Force errors and assert the secret does not appear in
  stdout, stderr, or the exception text.

`creds.py` delegates to `nubifer-creds` via subprocess. **Do not invoke the real
`nubifer-creds`** — it talks to pass/GPG and real credential state. Fake the
subprocess boundary, as `test_workspace.py` does with `FakeWorkspaceBackend`.

Use a hypothesis strategy that generates plausible secret-shaped strings and
assert they never appear where they must not. Do not write a `@given` whose body
ignores its parameters — that defect is on record here
(`test_vuln_properties.py`).

## The gate, and what it cannot check

`coverage` requires the suite to stay GREEN and
`bash testing/measure-coverage.sh` to strictly INCREASE (covered statements, not
a test count).

It is weaker than `code`'s red-to-green: no prior state exists where the
behaviour is absent, so nothing can be made to fail first, and a test asserting
the wrong thing raises coverage just as well as a correct one. For security
properties that gap matters more than usual. Make every assertion state what it
expects and why, and prefer asserting a secret's ABSENCE from a captured stream
over asserting a command's exit code.

## How to run things here

    bash testing/run-gate.sh          # the suite, pass/fail
    bash testing/measure-coverage.sh  # the number the gate compares

Use those exact commands. Permission rules match on the leading token, so
`cd ... &&` chains and `VAR=... cmd` prefixes match no rule even when the tool is
granted. Write scratch files with `mktemp`, inside the worktree.

## Definition of done

- `bash testing/run-gate.sh` passes.
- `bash testing/measure-coverage.sh` reports more than 38.
- Tick 5.3, 5.4, 5.5 in the spec (`.kiro/` is gitignored; disk only).

## Out of scope

- `components/**` is a `publish-packages.yml` trigger path, so this lands on a
  feature branch, never trunk directly.
- Do not touch the `nubifer-creds` script, the other `cmd/` modules, or any other
  component.
- No pip installs; PEP 668 blocks them. `PYTHONPATH=src` plus apt
  `python3-coverage` is the whole toolchain.
