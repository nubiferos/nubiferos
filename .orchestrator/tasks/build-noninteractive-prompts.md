# RETRACTED: spec 3.1 and 3.2 were already implemented

**Do not queue this. The defect it describes does not exist.**

Kept rather than deleted so the next session does not re-derive the same wrong
conclusion from the same grep.

## What I claimed

That `build/download-debian.sh:53` and `build/extract-debian.sh:104` call
`read -p` and therefore block on stdin under CI, because `--non-interactive`
never reaches them.

## What is actually there

Both prompts are already guarded, and the flag already propagates:

    # download-debian.sh, immediately ABOVE the read -p
    if [ "$NON_INTERACTIVE" = "true" ]; then
        log "INFO" "Non-interactive mode: using existing file"
        return 0
    fi
    read -p "Re-download? (y/N): " -n 1 -r

    # extract-debian.sh, same shape
    if [ "$NON_INTERACTIVE" = "true" ]; then
        log "INFO" "Non-interactive mode: using existing chroot"
        return 0
    fi

    # build-nubiferos.sh:56
    export NON_INTERACTIVE

`build/build-iso.sh:164,171` invokes both as subprocesses, which inherit the
exported value. The guards exist, the variable is exported, the children see it.
Nothing blocks.

## How I got it wrong

I grepped for `read -p`, found two matches, and wrote a task asserting the
scripts block — without reading the three lines above either match. That is
precisely the defect this repo's whole task list exists to remove: a conclusion
drawn from a pattern match rather than from behaviour. It is the same mistake as
a test asserting a script *contains* a string, and I made it while writing a
task that forbade exactly that.

Cost: two runs. One tick and one interactive run, three model calls, and a
test-author that spent its turn budget on `fakeroot` and `unshare -r` trying to
fake root in order to reach a prompt that is unreachable by design —
`extract-debian.sh:21` requires root before the prompt is ever evaluated.

## What was salvageable

The `test` stage wrote `testing/test-noninteractive-prompts.sh` (355 lines) on
branch `work/code-task_file-.orchestrator/tasks/build-noninteractive-prom`. As a
REGRESSION guard it has value — nothing currently proves the guards keep working
— but it is green-to-green work, so the `code` pipeline cannot drive it:
`verify_red` would find the suite already passing and refuse. It needs a pipeline
that adds coverage to working code, which is the gap reported to the hub.

## Before writing another task from a grep

Read the surrounding lines. If the claim is "this script does X", run it, or at
minimum read the branch that reaches X.
