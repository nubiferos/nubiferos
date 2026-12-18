#!/bin/bash
# The `code` pipeline's gate, as ONE command — because `test_command` in
# .orchestrator/project.yaml is one string, and this repo's verification is not.
#
# WHAT A GATE IS FOR. The hub runs this twice: at `verify_red` (it MUST fail) and
# at `verify_green` (it must pass). That only means something if the command can
# actually go red on the files under change. `testing/run-component-tests.sh`
# alone runs `components/*/tests` and nothing else, so for work anywhere else in
# the tree verify_red has nothing to go red on and verify_green proves only that
# nothing else broke. A planner caught exactly that mid-run and refused to
# repoint the gate itself, which was right — the gate is this project's to choose.
#
# WHAT IT RUNS, and why each one earns its place:
#
#   * components/*/tests, via testing/run-component-tests.sh — the behavioural
#     suite. 4 suites, 167 tests. Proven to discriminate: a Version 1 -> 2
#     mutation in the credential_process helper turns it red.
#
#   * testing/verify-installed-disk.py --selftest — verdicts over synthetic disk
#     layouts. The authoritative case list is the `cases` list in that file's
#     selftest(), and the count is derived at runtime by the
#     'SELFTEST PASSED: N/N verdicts correct' grep below. Neither is restated
#     here, deliberately: this said "six" while the suite was reporting 8/8 —
#     the same class of stale claim the file exists to catch, found by the
#     pr-reviewer persona — and was then corrected to "nine" while the suite
#     reported 11/11. A count maintained by hand in a comment beside the check
#     that already prints it is a claim nothing verifies, so it is gone rather
#     than corrected a third time.
#     It is in the gate because the disk verifier is itself a subject of
#     .orchestrator/task.md, and a gate that cannot see the file under change is
#     the defect this task exists to close.
#
# WHAT IT STILL DOES NOT RUN, stated rather than implied:
#
#   * testing/test-install-bootloader.sh — needs root, loop devices, cryptsetup
#     and both grub-install platforms. It cannot run unprivileged, so it cannot
#     be a gate; it is not a pipeline stage either, because a stage that always
#     fails for want of root teaches nothing. Run it by hand under sudo.
#   * testing/test-iso-boot.sh and testing/verify-iso-contents.sh — need a built
#     ISO. Declared as stages in .orchestrator/pipelines/verify_iso.yaml, where
#     `requires` makes an absent ISO FAIL the stage instead of skipping it.
#   * the py_compile sweep — proves files parse. Any logic error still compiles,
#     so red would stay green for the defects the pipeline exists to catch.
#   * tests/security/*.sh — most of those assert that a script CONTAINS a string
#     rather than that it behaves. They are task.md's subject, not a trustworthy
#     gate; putting them here would be adding checks that cannot fail.
#
# THE PREREQUISITE TRADE, made deliberately. The disk selftest needs mtools and
# dosfstools (`mkfs.fat`, for the two FAT32 cases, which need a controlled
# geometry mformat will not produce). It does NOT need qemu-img, which this said
# for months: qemu-img is used only by to_raw() when a qcow2 is passed on the
# command line, a path --selftest never takes.
#
# Absent either, the selftest exits 2 — a setup error, not a verdict. This script
# turns that into exit 1 with COULD NOT RUN printed, never exit 0. Reporting an
# environment problem as a red gate is a visible, fixable annoyance; reporting it
# as green is the "could not determine rendered as a verdict" mistake that
# .orchestrator/task.md is about. Both are present on this host and CI installs
# `mtools dosfstools` in the same step that runs the selftest
# (.github/workflows/component-tests.yml).
#
# NO `|| true` ANYWHERE, and no `tee` without `pipefail`. A wrapper that swallows
# its child's status reports success over a red suite; the hub's gate detects that
# shape from the output, and this script must not be the thing it catches. The one
# `tee` below runs with `set -o pipefail` and reads ${PIPESTATUS[0]} explicitly.
#
# Exit: 0 every check ran and passed, 1 anything failed or could not run.

set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT" || { echo "ERROR: cannot enter repo root $REPO_ROOT" >&2; exit 1; }

status=0

echo "── components/*/tests ──────────────────────────────────────────────────"
if bash testing/run-component-tests.sh; then
    echo "   component suites: PASS"
else
    echo "   component suites: FAILED"
    status=1
fi

echo ""
echo "── verify-installed-disk.py --selftest ─────────────────────────────────"
selftest_log="$(mktemp)"
trap 'rm -f "$selftest_log"' EXIT
python3 testing/verify-installed-disk.py --selftest 2>&1 | tee "$selftest_log"
rc="${PIPESTATUS[0]}"

case "$rc" in
    0)
        # Exit 0 is not enough. A selftest that stopped printing verdicts — a
        # refactor that drops cases, an early return — exits 0 having proven
        # nothing, which is the shape this whole task is about. Require it to
        # say how many verdicts it checked, and require that number to be > 0.
        if grep -qE 'SELFTEST PASSED: [1-9][0-9]*/[1-9][0-9]* verdicts correct' "$selftest_log"; then
            echo "   disk verifier selftest: PASS"
        else
            echo "   disk verifier selftest: EXITED 0 WITHOUT REPORTING A VERDICT COUNT" >&2
            echo "          Exit 0 over no verdicts is not a pass. Expected a line" >&2
            echo "          'SELFTEST PASSED: N/N verdicts correct' with N > 0." >&2
            status=1
        fi
        ;;
    2)
        echo "   disk verifier selftest: COULD NOT RUN (setup error, exit 2)" >&2
        # No parenthetical list here. verify-installed-disk.py already names its
        # own missing prerequisite exactly, with a path -- "selftest needs mtools
        # (mformat/mmd/mcopy)" (:780) and "selftest needs dosfstools (mkfs.fat)
        # ... no executable at <path>" (:795) -- and that text is printed
        # directly above this message. A second, hand-maintained copy of the list
        # beside the thing that already prints it accurately is how this came to
        # say "(mtools, qemu-img)" for months, naming a tool :52-55 of this file
        # states the selftest never uses, while omitting the one it does.
        echo "          A missing prerequisite is not a verdict. Install what it" >&2
        echo "          named above and run the gate again." >&2
        status=1
        ;;
    *)
        echo "   disk verifier selftest: FAILED (exit $rc)" >&2
        status=1
        ;;
esac

echo ""
echo "── tests/security/test_pipeline_integration.sh ─────────────────────────"
# ADDED 2026-12-15, reversing an earlier decision in this file. It was excluded
# because most of tests/security/ asserts that a script CONTAINS a string rather
# than that it behaves. That is still true of the other suites and they stay out.
#
# This one earns its place: it genuinely invokes scripts/security/*.sh, and the
# first time its syft/grype-guarded blocks ever ran — 2026-12-15, once those
# tools were installed by hand — both failed, because the test calls each
# wrapper positionally while each declares only flags. That is a real
# behavioural defect the gate could not previously see (task.md item 9).
#
# Its scanner blocks SKIP when syft/grype/gitleaks are absent, so this does not
# make the gate fail on a machine without them — it tests less there, the same
# trade already made for mtools above.
if bash tests/security/test_pipeline_integration.sh; then
    echo "   security pipeline integration: PASS"
else
    echo "   security pipeline integration: FAILED"
    status=1
fi

echo ""
echo "── components/nubifer-cli (pytest + hypothesis) ────────────────────────"
# ADDED 2026-12-15, reversing the exclusion recorded at :44-46 of this file and
# in .orchestrator/project.yaml. That exclusion said the suite needs
# typer/rich/pyyaml/hypothesis "from pip, which PEP 668 blocks on this host".
# Both halves are now false:
#   - typer, rich and pyyaml were already present; hypothesis was installed by
#     hand on 2026-12-15, so nothing needs installing.
#   - the package is a src/ layout, so it never needed installing at all.
#     PYTHONPATH=src is enough, where CI uses `pip install -e '.[dev]'`.
# The suite's size is deliberately not restated here. This said "29 passed in
# 1.64s" while the suite was reporting 182 — the same stale-claim shape this
# file already removed from the selftest tier two paragraphs up, and the reason
# the exclusions list above still named this tier long after it was added. A
# number maintained by hand beside a command that prints its own is a claim
# nothing verifies.
#
# This matters beyond tidiness. components/nubifer-cli is where this project's
# remaining FEATURE work lives (.kiro/specs/nubifer-unified-cli, 24 open tasks),
# and until now the gate could not see any of it, so the `code` pipeline could
# only ever be pointed at verification work.
if (cd components/nubifer-cli && PYTHONPATH=src python3 -m pytest -q); then
    echo "   nubifer-cli suite: PASS"
else
    echo "   nubifer-cli suite: FAILED"
    status=1
fi

echo ""
if [ "$status" -ne 0 ]; then
    echo "GATE: FAIL"
    exit 1
fi
echo "GATE: PASS"
exit 0
