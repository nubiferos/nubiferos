# Running `CloudLinux` through nubifer-agents

Written by `nubifer init`. The hub holds the workflow; this project holds the work.

This file is GENERATED and gains sections as the hub learns things. Refresh it with
`nubifer docs`, which rewrites only this file. Do NOT use `nubifer init --force` to
refresh it: that re-renders `project.yaml`, where your gate lives.

Pipelines configured here: **code, refine, verify_iso**

## Check, before spending anything

```bash
nubifer doctor                     # is this project connected? must end 'Connected.'
nubifer plan code                  # resolves every stage. Free.
nubifer plan code --check          # ALSO runs the preflight checks. Free.
```

`plan --check` is the one worth running every time. It is the only thing that tells
you a run cannot succeed *before* it spends — a test command that cannot load a
suite, a missing allowlist, an unset value.

## Run it

```bash
nubifer run code                   # SPENDS. Isolated on a work branch.
```

**Commit first.** A run executes in a `git worktree` taken from **committed** state,
so anything uncommitted is simply absent from it. The run prints the commit it is
using — read that line; it is how you catch a run answering a superseded question.

## See what happened

```bash
nubifer runs                        # this project's runs, and which stage stopped one
git log --oneline work/*-run        # one checkpoint commit per stage that PASSED
git diff                            # what the run delivered into this project
grep -i '^verdict:' .reviews/*.md   # each reviewer's verdict
ls .orchestrator/reports/           # what each agent says it did
git branch -D work/<pipeline>-run   # discard the whole run
```

A stage that FAILED still delivers its agent report to `.orchestrator/reports/`.
Its product is withheld, but the reason is not — that is where to look first.

## Four things that confuse people

1. **`nubifer status` will say `served=0` for work that definitely ran.** It reports
   the unattended governor's queue. `nubifer run` touches neither, so the ledger,
   `git log`, and the delivered files are the real evidence that something happened.
2. **A preflight failing is not a broken pipeline.** It means a prerequisite is
   unmet, and finding out cost nothing. Fix what it names and run again.
3. **`plan` refusing on `TODO-set-this` is also working.** The hub will not guess a
   value this project has not supplied; a guessed test command is how a run tests
   nothing and reports success.
4. **The hub does not author this project's content.** `task_file`, `question_file`
   and the code are this project's to write. Nobody else has the context to.

## Checks the hub cannot run: declare them as STAGES

`test_command` is ONE command. A project whose verification is several things —
a long build, a signing check, a hardware probe — cannot express that in one
string, and the gate then cannot see the work. The answer is not to widen
`test_command` until it means nothing, and it is NOT for a session to decide when
to run the extra checks. Ship a pipeline instead.

```yaml
# .orchestrator/pipelines/<your-name>.yaml
  - id: slow_check
    kind: deterministic
    command: "bash scripts/your-wrapper.sh"   # YOUR script. See the note below.
    requires: ["<wherever your artifact lands>/*.bin"]
    requires_green: [verify_green]
```

**`command` IS NOT RUN IN A SHELL.** It is `shlex.split` and executed directly, so
every argument is a LITERAL: a glob stays an unexpanded `*`, and `$(...)` is passed
through as those characters. That is deliberate — a stage command that can run
arbitrary shell is a stage that can do anything — but it means **a stage cannot
compute its own arguments**. If a check needs the path of a file it has to find, or
two commands in sequence, that logic goes in a wrapper script in YOUR tree and the
stage calls the wrapper. That wrapper is the extension point for anything
project-specific; the hub does not grow an agent for it.

Name the file something of your own, NOT after a hub pipeline. A project pipeline
overrides the hub's of the same name, so a `code.yaml` here freezes a copy of the
hub's shape and this project stops receiving hub fixes to it.

`requires` is the important line. A check that cannot run must record that it did
not run — a missing artifact makes the stage FAIL and stops the chain, because a
check reported green without running is indistinguishable from a passing one.
A pipeline whose every stage is blocked is still worth committing: `plan --check`
names exactly what is missing, and it works unchanged once the artifact exists.
Keep blocked stages SEPARATE from portable ones, or the checks that can run never
will — `plan --check` refuses the whole pipeline.

A deterministic-only pipeline declares `budget: {max_model_calls: 0}`.

A model may DRAFT this file; a human reviews and commits it. That is different in
kind from a model choosing stages at runtime: once committed, the order is fixed
and the orchestrator executes it the same way every time.

## This project CONSUMES the orchestrator. It does not patch it.

Read the hub freely — that is how a hub bug gets diagnosed, and project sessions
have found real ones. **Do not edit it.** A `PreToolUse` hook refuses the write.

One clone of the hub serves every project, so a local fix there silently changes
behaviour for all of them. And a project pinned to a hub tag loses the fix the
moment it moves tags — so it looks applied and is not.

When you find a hub bug, report: **the file, the behaviour you saw, and what you
expected.** It gets fixed once, in the hub, with a test that keeps it fixed. Two
hub bugs were found and fixed that way in a day — a reviewer persona that could
not write its own report, and a citation gate that was over-strict.

Equally, the hub does not write in here. It owns `.orchestrator/` and nothing
else: not your code, not your `task_file`, not your `question_file`. Nobody else
has the context to write those.

## Optional: let the orchestrator speak at session start

Add the hub's `guardrails` plugin to this project's Claude Code config, and every
session begins by saying whether it is orchestrator-managed, what the spend window
looks like, and which review reports are still open. There is no channel into a
session already running — this file is the substitute for one.
