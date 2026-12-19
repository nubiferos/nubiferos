#!/bin/bash
# Is the Debian base we build on still current, and is everything pinned to it
# still in step?
#
# WHY THIS EXISTS. The base is pinned in build/config.sh and
# build/download-debian.sh and nothing watched it. It drifted to oldstable
# unnoticed: on 2026-12-18 the build was still on 12.8.0 bookworm while Debian
# stable was 13.8 trixie, and download-debian.sh had been quietly fetching from
# cdimage/archive/ — the tell was in the URL and nobody read it. For a distro
# whose pitch is security posture that matters: oldstable is served by the LTS
# team, with narrower package and architecture coverage than Debian Security.
#
# WHERE IT RUNS, and why not on a timer alone. It is a step in Security Scan,
# which fires on push AND on schedule. A check living only on a cron is one
# GitHub inactivity-disable away from never running again — exactly what
# happened to nubiferos/website's deploy workflow, which sat disabled for three
# months while a release dispatched to it, got HTTP 204, and rebuilt nothing.
# Hanging this off a workflow that also runs on push means ordinary work keeps
# it alive.
#
# WHAT IT WILL NOT DO. It does not migrate anything, and being one release
# behind is a warning, not a failure: that is a planning decision with real
# cost, not a defect. It fails when the base is older than oldstable, when the
# installer's package list cannot be satisfied on our own base, or when a
# version pinned "to match the base" no longer does.
#
# Exit: 0 current, or one behind (annotated)   1 a real problem   2 could not
# determine (network, parse) — never dressed up as 0.
#
# Usage: check-base-currency.sh [--check-migration]

set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || { echo "ERROR: cannot enter repo root" >&2; exit 2; }

CHECK_MIGRATION=0
[ "${1:-}" = "--check-migration" ] && CHECK_MIGRATION=1
STATUS=0

# ---- what we build on ------------------------------------------------------
OURS=$(grep -oP '^BASE_CODENAME="\K[^"]+' build/config.sh 2>/dev/null)
OUR_VER=$(grep -oP '^DEBIAN_VERSION="\K[^"]+' build/download-debian.sh 2>/dev/null)
[ -n "$OURS" ] || { echo "ERROR: no BASE_CODENAME in build/config.sh" >&2; exit 2; }
echo "base in this repo: ${OURS} (${OUR_VER:-version unknown})"

# ---- what Debian ships now -------------------------------------------------
# A failed fetch is "could not determine", never "current".
suite_field() {
    curl -sS --max-time 30 "https://deb.debian.org/debian/dists/$1/Release" 2>/dev/null \
      | grep -m1 "^$2:" | awk '{print $2}'
}
STABLE=$(suite_field stable Codename)
STABLE_VER=$(suite_field stable Version)
OLDSTABLE=$(suite_field oldstable Codename)

if [ -z "$STABLE" ]; then
    echo "::warning title=Base currency NOT checked::Could not read Debian's stable Release file. Nothing was determined this run — this is not a clean result."
    exit 2
fi
echo "debian stable:     ${STABLE} (${STABLE_VER:-?})"
echo "debian oldstable:  ${OLDSTABLE:-unknown}"
echo ""

# ---- where we sit ----------------------------------------------------------
if [ "$OURS" = "$STABLE" ]; then
    echo "✓ ${OURS} IS current Debian stable."
elif [ "$OURS" = "$OLDSTABLE" ]; then
    echo "::warning title=Base is one Debian release behind::Building on ${OURS} (oldstable); stable is ${STABLE} ${STABLE_VER:-}. Oldstable security updates come from the LTS team, narrower than Debian Security. Plan the move — not yet a build failure."
    echo "⚠ ${OURS} is OLDSTABLE; stable is ${STABLE}."
else
    echo "::error title=Base is older than oldstable::Building on ${OURS}, which is neither stable (${STABLE}) nor oldstable (${OLDSTABLE:-unknown}). Out of mainstream security support."
    echo "✗ ${OURS} is older than oldstable."
    STATUS=1
fi

# ---- things pinned "to match the base" must actually match ------------------
# Three workflow steps pin python-version, two of them commented "matches
# Debian <codename> target". A base move silently invalidates all three, and a
# comment claiming a match that no longer holds is worse than no comment.
echo ""
echo "--- versions pinned to the base ---"
if command -v docker > /dev/null; then
    # apt-get update first: a bare image has no package lists, so apt-cache
    # returns nothing and the check degrades to "not verified" — which looks
    # like a pass and is not one.
    BASE_PY=$(docker run --rm "debian:${OURS}" bash -c \
        "apt-get update -qq > /dev/null 2>&1; apt-cache policy python3 2>/dev/null | awk '/Candidate:/{print \$2}'" 2>/dev/null \
        | grep -oE '^[0-9]+\.[0-9]+' | head -1)
else
    BASE_PY=""
fi

if [ -z "$BASE_PY" ]; then
    echo "note: could not read python3 from debian:${OURS} — pin not verified this run."
else
    echo "python3 in ${OURS}: ${BASE_PY}"
    BAD=0
    while IFS=: read -r f ln pin; do
        [ -n "$pin" ] || continue
        if [ "$pin" != "$BASE_PY" ]; then
            echo "::error title=Python pin does not match the base::${f}:${ln} pins python-version ${pin}, but ${OURS} ships ${BASE_PY}."
            BAD=1
        fi
    done < <(grep -nE 'python-version:[[:space:]]*"[0-9]+\.[0-9]+"' .github/workflows/*.yml \
             | sed -E 's/^([^:]+):([0-9]+):.*"([0-9]+\.[0-9]+)".*/\1:\2:\3/')
    [ "$BAD" = 0 ] && echo "✓ every python-version pin matches ${OURS}" || STATUS=1
fi

# ---- the installer's package list must still be satisfiable ----------------
# The grub-pc/grub-efi-amd64 conflict that made 0.1.7 un-installable was found
# by a human in VirtualBox after release. Resolving the list takes seconds.
command -v docker > /dev/null || { echo ""; echo "note: docker unavailable — package list not resolved."; exit "$STATUS"; }

LIST=$(python3 -c "
import yaml
d = yaml.safe_load(open('installer/calamares/modules/packages.conf'))
print(' '.join(d['operations'][0]['install']))" 2>/dev/null)
[ -n "$LIST" ] || { echo "::error title=Package list unreadable::packages.conf did not parse."; exit 2; }

resolve_on() {
    docker run --rm "debian:$1" bash -c "
        apt-get update -qq > /dev/null 2>&1
        apt-get install -s -qq ${LIST} > /tmp/sim.log 2>&1 || {
            grep -iE 'Conflicts|^E:' /tmp/sim.log | head -6; exit 1; }" 2>&1
}

echo ""
echo "--- package list on our base (${OURS}) ---"
if resolve_on "$OURS"; then
    echo "✓ resolves on ${OURS}"
else
    echo "::error title=Package list broken on our own base::packages.conf cannot be installed on ${OURS}. Every install would fail at the packages module."
    STATUS=1
fi

if [ "$CHECK_MIGRATION" = 1 ] && [ "$OURS" != "$STABLE" ]; then
    echo ""
    echo "--- same list on ${STABLE}, to size the migration ---"
    if resolve_on "$STABLE"; then
        echo "✓ resolves on ${STABLE} too — the package list is not a blocker for moving."
    else
        echo "note: does NOT resolve on ${STABLE} as written. Migration work to scope,"
        echo "      not a defect in the current build."
    fi
fi

exit "$STATUS"
