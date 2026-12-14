#!/bin/bash
# The behavioural test suite for this repo, as one command.
#
# This exists to be `test_command` in .orchestrator/project.yaml, where it is the
# gate the `code` pipeline's verify_red and verify_green stages run. A gate is
# only worth anything if it goes red for a broken tree and green for a clean one,
# so this deliberately runs the one mechanism in this repo that does both.
#
# WHAT IT RUNS: every stdlib unittest suite under components/*/tests, each from
# inside its own component directory. That last part is not a style choice — the
# suites do sys.path.insert(0, <component>/src) relative to the test file and
# import sibling modules as top level, and several components each contain a
# package literally named `tests`. Run from the repo root, pytest collects them
# all into one import namespace and dies with
# "ModuleNotFoundError: No module named 'tests.test_indexer'" before executing a
# single assertion. `python3 -m pytest -q` at the root therefore exits 2 on a
# perfectly clean tree, which as a gate would mean verify_green could never be
# reached. Hence the per-component cd.
#
# WHAT IT DELIBERATELY DOES NOT RUN, and why. CI (.github/workflows/
# component-tests.yml) covers testing with four mechanisms; a gate should prove
# behaviour, and only one of the four does:
#
#   * the py_compile sweep — proves files parse, nothing more. Any logic error
#     you could write still compiles, so a red gate would stay green for exactly
#     the defects the pipeline exists to catch.
#   * testing/verify-installed-disk.py --selftest — needs mtools, and tests a
#     disk-forensics tool rather than the components under change. A gate that
#     fails because mtools is absent reports an environment problem as a code
#     problem, which is the "could not determine rendered as a verdict" mistake.
#   * the nubifer-cli pytest+hypothesis job — real tests, but they need
#     typer/rich/pyyaml/hypothesis from pip. PEP 668 blocks installing those into
#     system Python on a Debian-family host and python3-venv is not always
#     present, so on many machines this gate would fail for reasons that have
#     nothing to do with the diff. CI installs the deps explicitly and runs them
#     there; that is the right place for them.
#
# Note: .github/workflows/component-tests.yml currently carries its own copy of
# this loop. Two copies of a test selection drift, and drift in a gate is how a
# suite quietly stops covering something. Pointing that job at this script is
# worth doing and is not done here.
#
# Lives in testing/ rather than scripts/ on purpose: publish-packages.yml triggers
# on scripts/**, so a CI-only helper there would ship a no-op package upgrade to
# every installed machine via the six-hourly updater on each edit. testing/ is not
# a trigger path, and this sits with the other harnesses anyway.
#
# Exit: 0 all suites passed, 1 a suite failed or nothing was discovered.

set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT" || { echo "ERROR: cannot enter repo root $REPO_ROOT" >&2; exit 1; }

# Components whose suites are not stdlib-runnable. Keep in step with the SKIP
# list in .github/workflows/component-tests.yml.
SKIP="components/nubifer-cli"

FAIL=0
RAN=0

for tests_dir in components/*/tests; do
    [ -d "$tests_dir" ] || continue
    comp="${tests_dir%/tests}"

    skipped=0
    for s in $SKIP; do
        [ "$comp" = "$s" ] && skipped=1
    done
    if [ "$skipped" = "1" ]; then
        echo "SKIP: $comp (needs third-party test deps; covered by CI's own job)"
        continue
    fi

    echo "--- $comp ---"
    if (cd "$comp" && python3 -m unittest discover -s tests); then
        echo "PASS: $comp"
    else
        echo "FAIL: $comp"
        FAIL=1
    fi
    RAN=$((RAN + 1))
done

# A glob or layout change that discovers nothing must not read as success. This
# is the difference between "every suite passed" and "there were no suites",
# which look identical from an exit code alone.
if [ "$RAN" -eq 0 ]; then
    echo "ERROR: no component test suites were discovered under components/*/tests" >&2
    echo "       (a gate reporting success here would be testing nothing)" >&2
    exit 1
fi

echo ""
echo "component suites run: $RAN"
if [ "$FAIL" -ne 0 ]; then
    echo "RESULT: FAIL"
    exit 1
fi
echo "RESULT: PASS"
exit 0
