#!/bin/bash
# `coverage_command` for the hub's `coverage` pipeline.
#
# CONTRACT (orchestrator/expect.py --measure / --increased): print ONE bare
# number on the LAST line and exit 0. Everything else goes above it.
#
# WHICH NUMBER, AND WHY NOT A TEST COUNT. The hub ships the comparator; the
# project picks the measurement, and coverage.yaml's own header is blunt about
# the trade: "a measurement that counts TESTS can be satisfied by one worthless
# `def test_x(): pass`. A measurement that reports COVERAGE mostly cannot,
# because a no-op test covers nothing." We have 15+ queued tasks of this shape,
# so a count would hand the real decision to `review`, and a reviewer's opinion
# is not a gate. This reports covered STATEMENTS.
#
# Covered statements rather than percentage, deliberately. The `coverage`
# pipeline's `test` stage authors tests ONLY, so the denominator -- total
# statements in the package -- does not move during a run. With a fixed
# denominator the two are equivalent, and an integer count cannot round a small
# genuine gain down to an unchanged percentage. The percentage is printed above
# the bare number for a human reading the log.
#
# SCOPE: components/nubifer-cli only. That is the component whose suite the gate
# runs (testing/run-gate.sh) and where the queued coverage work lives. Widening
# this to other components means widening the gate to run their suites first, or
# the number moves for reasons no stage caused.
#
# Needs python3-coverage (apt; PEP 668 blocks pip here). Absent, this exits 2
# rather than printing a number -- a measurement that cannot be taken must not be
# reported as a measurement, which is the same rule the rest of this repo's
# checks follow.

set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPONENT="$REPO_ROOT/components/nubifer-cli"

if ! python3 -c "import coverage" 2>/dev/null; then
    echo "ERROR: python3-coverage is not installed." >&2
    echo "       sudo apt-get install -y python3-coverage" >&2
    echo "       Refusing to print a number for a measurement that did not run." >&2
    exit 2
fi

cd "$COMPONENT" || { echo "ERROR: no $COMPONENT" >&2; exit 2; }

datafile="$(mktemp)"
trap 'rm -f "$datafile"' EXIT

# The suite must be able to run at all. A coverage number from a suite that
# failed to collect is not a coverage number.
if ! COVERAGE_FILE="$datafile" PYTHONPATH=src python3 -m coverage run \
        --source=src/nubifer_cli -m pytest -q > /dev/null 2>&1; then
    echo "ERROR: the nubifer-cli suite did not pass under coverage." >&2
    echo "       Measuring coverage of a red suite would report a number that" >&2
    echo "       means nothing. Run: bash testing/run-gate.sh" >&2
    exit 2
fi

# `coverage json` gives exact totals; parsing the human table is how a measure
# starts disagreeing with itself after a formatting change upstream.
read -r covered percent < <(
    COVERAGE_FILE="$datafile" python3 -m coverage json -o - 2>/dev/null |
    python3 -c "
import json, sys
t = json.load(sys.stdin)['totals']
print(t['covered_lines'], round(t['percent_covered'], 2))
"
) || { echo "ERROR: could not read coverage totals" >&2; exit 2; }

if [ -z "${covered:-}" ]; then
    echo "ERROR: coverage reported no totals" >&2
    exit 2
fi

echo "components/nubifer-cli: ${percent}% of statements covered"
echo "$covered"
