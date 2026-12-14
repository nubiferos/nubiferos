#!/bin/bash
# Run one of the ISO-dependent checks against the ISO this repo actually built.
#
# WHY A WRAPPER EXISTS AT ALL. Both underlying checks take arguments:
#
#   testing/test-iso-boot.sh       <path-to-iso> [artifacts-dir]
#   testing/verify-iso-contents.sh <iso> <built-commit> [trunk-ref]
#
# Called with no argument, test-iso-boot.sh exits 2 as a setup error having
# tested nothing. And an orchestrator stage cannot supply the path itself: the
# hub runs a deterministic `command` through `shlex.split` with NO shell
# (orchestrator/run.py free_command -> run_supervised), so a glob or a `$(...)`
# in a stage command is passed through as a literal argument and never expands.
# The glob has to be resolved by something that runs under a shell. That is this.
#
# WHERE THE ISO IS. `output/`, not `build/`. build/ holds the build SCRIPTS;
# build/config.sh sets OUTPUT_DIR="${PROJECT_ROOT}/output", and the Makefile's
# `clean` target removes `work/ output/ iso/` — output/ is the one with the ISO
# in it. CI agrees (.github/workflows/build-iso.yml writes output/*.iso).
#
# The local build names it "${BRAND_NAME}-<ver>-<date>-<sha>-amd64.iso"
# (NubiferOS-...) and CI names it "nubiferos-<ver>-<ts>-<sha>-amd64.iso", so the
# glob keys on the suffix both agree on rather than on the brand's letter case.
#
# Usage: run-iso-checks.sh <contents|boot>
# Exit:  0 the check passed, 1 it failed, 2 it could not run (no ISO, no
#        resolvable build commit, missing tool). 2 is never dressed up as 0.

set -uo pipefail

MODE="${1:-}"
case "$MODE" in
    contents|boot) ;;
    *) echo "usage: run-iso-checks.sh <contents|boot>" >&2; exit 2 ;;
esac

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT" || { echo "ERROR: cannot enter repo root $REPO_ROOT" >&2; exit 2; }

# Newest first, so a stale ISO from a previous build is never the one tested.
mapfile -t ISOS < <(ls -t output/*-amd64.iso 2>/dev/null)
if [ "${#ISOS[@]}" -eq 0 ] || [ -z "${ISOS[0]:-}" ]; then
    echo "ERROR: no built ISO in output/ (looked for output/*-amd64.iso)" >&2
    echo "       Build one with \`make iso\`. This check is reporting that it" >&2
    echo "       did NOT run, which is the only honest answer with no ISO." >&2
    exit 2
fi
ISO="${ISOS[0]}"
echo "ISO under test: $ISO"
if [ "${#ISOS[@]}" -gt 1 ]; then
    echo "note: ${#ISOS[@]} ISOs present; testing the most recently modified."
fi

case "$MODE" in
    boot)
        # Artifacts (serial log, screenshots, QMP events) go under output/,
        # which .gitignore already covers — a boot test writes ~100MB of disk
        # image and OVMF vars, and none of it belongs in a commit.
        exec bash testing/test-iso-boot.sh "$ISO" "output/boot-test-artifacts"
        ;;
    contents)
        # verify-iso-contents.sh compares files inside the ISO against the source
        # AT THE COMMIT THE ISO WAS BUILT FROM. That sha is in the filename, as
        # the field before -amd64: <name>-<version>-<date>-<sha>-amd64.iso.
        base="$(basename "$ISO" -amd64.iso)"
        commit="${base##*-}"
        if ! printf '%s' "$commit" | grep -qE '^[0-9a-f]{7,40}$'; then
            echo "ERROR: no build commit in the ISO filename (read '$commit')" >&2
            echo "       Expected <name>-<version>-<date>-<sha>-amd64.iso." >&2
            echo "       Without the build commit there is nothing to compare" >&2
            echo "       against, so this reports that it did not run." >&2
            exit 2
        fi
        if ! git cat-file -e "${commit}^{commit}" 2>/dev/null; then
            echo "ERROR: build commit $commit is not in this git history" >&2
            echo "       (a shallow clone, or an ISO built elsewhere)." >&2
            exit 2
        fi
        exec bash testing/verify-iso-contents.sh "$ISO" "$commit"
        ;;
esac
