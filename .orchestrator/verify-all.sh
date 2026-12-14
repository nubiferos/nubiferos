#!/bin/bash
# The gate for this repo, as ONE command, because `test_command` is one string.
#
# Written by the nubifer hub into .orchestrator/, which is the only directory the hub may
# write here. It deliberately does NOT live in testing/: that is this project's own code,
# and the hub does not author project code.
#
# WHY THIS EXISTS. `testing/run-component-tests.sh` runs only `components/*/tests`. The
# work in .orchestrator/task.md is in testing/, tests/security/ and .github/workflows/ —
# none of which that suite executes. The planner caught this and refused to repoint the
# gate mid-run, correctly: "verify_red has nothing to go red on and verify_green proves
# only that nothing was broken elsewhere."
#
# WHAT IT ADDS, and what it still cannot cover:
#   * components/*/tests          — the behavioural suite (run-component-tests.sh)
#   * verify-installed-disk.py --selftest — 6 verdicts over synthetic disk layouts, which
#     IS task item 5's subject, and runs anywhere
#   * NOT the bootloader assertions in testing/test-install-bootloader.sh (items 1 and 2):
#     they need a real disk and grub-install. They belong in `nubifer run verify`, as a
#     stage with `requires`, so an absent ISO FAILS rather than silently not counting.
#   * NOT item 3, a comment correction in configs/security/security-monitor.sh. No test
#     can prove a comment is accurate.
#
# NO `|| true` ANYWHERE, and no `tee` without `pipefail`. A wrapper that swallows its
# child's status reports success over a red suite; the hub's gate now detects that from
# the output, and this script must not be the thing it catches.
set -u
set -o pipefail

cd "$(dirname "$0")/.." || exit 1

status=0

echo "── components/*/tests ───────────────────────────────────────────────"
if bash testing/run-component-tests.sh; then
    echo "   component suites: PASS"
else
    echo "   component suites: FAIL"
    status=1
fi

echo
echo "── testing/verify-installed-disk.py --selftest ──────────────────────"
if python3 testing/verify-installed-disk.py --selftest; then
    echo "   disk verdict selftest: PASS"
else
    echo "   disk verdict selftest: FAIL"
    status=1
fi

echo
if [ "$status" -eq 0 ]; then
    echo "gate: PASS (both suites ran and passed)"
else
    echo "gate: FAIL"
fi
exit "$status"
