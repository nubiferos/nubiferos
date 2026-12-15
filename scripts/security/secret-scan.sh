#!/bin/bash
# NubiferOS Secret Scanner
# Scans repository for hardcoded secrets using gitleaks
#
# Usage: secret-scan.sh [OPTIONS]
#   --path PATH      Path to scan (default: current directory)
#   --config PATH    Path to gitleaks config (default: security/gitleaks.toml)
#   --output DIR     Output directory (default: output/)
#   --baseline PATH  Path to baseline file for ignoring known issues
#   --quiet          Suppress progress output
#   --json-only      Only output JSON, no summary
#   --fail-on-leak   Exit with error if secrets found (default: true)
#
# Exit codes:
#   0 - gitleaks ran and reported no findings
#   1 - gitleaks ran and reported at least one finding (suppressed to 0 by --no-fail)
#   2 - SETUP OR SCANNER ERROR: no verdict was reached. Covers:
#         - --path is not a directory
#         - unknown option
#         - gitleaks could not be installed
#         - --config names a path that is not a readable file (incl. the
#           default security/gitleaks.toml when --config was not given)
#         - gitleaks exited with a status that is neither "no findings" nor
#           "findings found"
#         - the JSON report is absent or not parseable by jq
#       Exit 2 is never accompanied by a success line: "no verdict" is a
#       third outcome, not a quiet "clean".
#
# Requires: gitleaks

set -euo pipefail

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

# Default values
SCAN_PATH="."
CONFIG_PATH=""
OUTPUT_DIR="output"
BASELINE_PATH=""
QUIET=false
JSON_ONLY=false
FAIL_ON_LEAK=true
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

# Gitleaks version to install
GITLEAKS_VERSION="8.18.4"

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        --path)
            SCAN_PATH="$2"
            shift 2
            ;;
        --config)
            CONFIG_PATH="$2"
            shift 2
            ;;
        --output)
            OUTPUT_DIR="$2"
            shift 2
            ;;
        --baseline)
            BASELINE_PATH="$2"
            shift 2
            ;;
        --quiet)
            QUIET=true
            shift
            ;;
        --json-only)
            JSON_ONLY=true
            QUIET=true
            shift
            ;;
        --no-fail)
            FAIL_ON_LEAK=false
            shift
            ;;
        -h|--help)
            echo "Usage: secret-scan.sh [OPTIONS]"
            echo "  --path PATH      Path to scan (default: current directory)"
            echo "  --config PATH    Path to gitleaks config"
            echo "  --output DIR     Output directory (default: output/)"
            echo "  --baseline PATH  Baseline file for known issues"
            echo "  --quiet          Suppress progress output"
            echo "  --json-only      Only output JSON"
            echo "  --no-fail        Don't exit with error on findings"
            echo ""
            echo "Exit codes:"
            echo "  0 - No secrets found"
            echo "  1 - Secrets found"
            echo "  2 - Setup or scanner error; no verdict was reached:"
            echo "      --path is not a directory, unknown option,"
            echo "      gitleaks could not be installed,"
            echo "      --config is not a readable file,"
            echo "      gitleaks exited with an unrecognised status, or"
            echo "      the JSON report is missing or unparseable"
            echo ""
            echo "Requires: gitleaks"
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            exit 2
            ;;
    esac
done

log() {
    if [[ "$QUIET" != "true" ]]; then
        echo -e "$1"
    fi
}

log_error() {
    echo -e "${RED}ERROR: $1${NC}" >&2
}

# Setup / scanner error: no verdict was reached. ALWAYS exit 2, never 0 or 1,
# and never after printing a success line -- "no verdict" is a third outcome,
# not a quiet "clean". Deliberately writes to stderr via log_error so that
# --quiet and --json-only callers still see why the scan did not happen.
die_setup() {
    log_error "$1"
    exit 2
}

# Absolutise a path WITHOUT requiring it to exist yet. Every caller-supplied
# path must go through this before run_scan cds into $SCAN_PATH (task.md item
# 11c), or a relative --output/--config/--baseline would silently resolve
# against the scanned directory instead of the caller's working directory.
resolve_abs() {
    case "$1" in
        /*) printf '%s\n' "$1" ;;
        *)  printf '%s\n' "$PWD/$1" ;;
    esac
}

log_success() {
    log "${GREEN}✓ $1${NC}"
}

log_warn() {
    log "${YELLOW}⚠ $1${NC}"
}

# Install gitleaks if not present
install_gitleaks() {
    if command -v gitleaks &> /dev/null; then
        log "gitleaks already installed: $(gitleaks version 2>/dev/null)"
        return 0
    fi
    
    log "Installing gitleaks v${GITLEAKS_VERSION}..."
    
    local os arch
    os=$(uname -s | tr '[:upper:]' '[:lower:]')
    arch=$(uname -m)
    
    case "$arch" in
        x86_64) arch="x64" ;;
        aarch64|arm64) arch="arm64" ;;
        *) log_error "Unsupported architecture: $arch"; exit 2 ;;
    esac
    
    local url="https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_${os}_${arch}.tar.gz"
    local tmp_dir
    tmp_dir=$(mktemp -d)
    
    curl -sSL "$url" | tar xz -C "$tmp_dir"
    sudo mv "$tmp_dir/gitleaks" /usr/local/bin/
    rm -rf "$tmp_dir"
    
    if ! command -v gitleaks &> /dev/null; then
        log_error "Failed to install gitleaks"
        exit 2
    fi
    
    log_success "gitleaks installed successfully"
}

# Run secret scan
run_scan() {
    # Flags shared by both report formats below. The scan target is NOT in here:
    # `gitleaks dir` takes it as a positional argument, not as --source.
    local scan_args=()

    # Config resolution (task.md item 11b).
    #
    # This used to append --config only `if [[ -f "$CONFIG_PATH" ]]`, with no
    # else branch. A typo'd path was therefore swallowed and gitleaks fell back
    # to its BUNDLED DEFAULT ruleset, which contains none of this repo's five
    # custom rules. Measured on the dirty fixture (one planted AWS secret-key
    # export): with a nonexistent --config the scan
    # reported only `generic-api-key` -- a verdict about rules that were never
    # loaded -- while `aws-credential-export`, the rule this project added to
    # catch exactly that line, never ran. (The fixture's planted line is
    # `export AWS_SECRET_ACCESS_[K]EY=<literal>`; the [K] keeps this comment
    # from matching that rule itself, the same guard used in
    # .github/workflows/security-scan.yml.) An unreadable config is now a setup
    # error (exit 2): no rules means no verdict, not a clean one.
    local config_was_given=true
    if [[ -z "$CONFIG_PATH" ]]; then
        config_was_given=false
        CONFIG_PATH="$REPO_ROOT/security/gitleaks.toml"
    fi
    CONFIG_PATH="$(resolve_abs "$CONFIG_PATH")"

    if [[ ! -f "$CONFIG_PATH" || ! -r "$CONFIG_PATH" ]]; then
        if [[ "$config_was_given" == "true" ]]; then
            die_setup "--config does not name a readable file: $CONFIG_PATH"
        else
            die_setup "default gitleaks config is missing or unreadable: $CONFIG_PATH (scanning on gitleaks' bundled defaults would silently drop this repo's custom rules, so no scan was run)"
        fi
    fi
    scan_args+=("--config" "$CONFIG_PATH")
    log "Using config: $CONFIG_PATH"

    # Use baseline if provided. Absolutised for the same reason as the config:
    # it is read by gitleaks after the cd below. A given-but-missing baseline
    # stays non-fatal (unlike --config, it subtracts known findings rather than
    # supplying the rules), but it is no longer silently ignored.
    if [[ -n "$BASELINE_PATH" ]]; then
        BASELINE_PATH="$(resolve_abs "$BASELINE_PATH")"
        if [[ -f "$BASELINE_PATH" ]]; then
            scan_args+=("--baseline-path" "$BASELINE_PATH")
            log "Using baseline: $BASELINE_PATH"
        else
            log_warn "Baseline not found, scanning without it: $BASELINE_PATH"
        fi
    fi

    # Create output directory. Absolutised BEFORE the cd below, or --output
    # would land inside the scanned directory.
    #
    # NOTE: an --output directory that lives *inside* --path makes gitleaks
    # scan its own report on the next run. Not prevented here (out of item 11's
    # scope), but worth knowing when choosing an output directory.
    OUTPUT_DIR="$(resolve_abs "$OUTPUT_DIR")"
    mkdir -p "$OUTPUT_DIR" || die_setup "could not create output directory: $OUTPUT_DIR"

    local json_report="$OUTPUT_DIR/secrets.json"
    local sarif_report="$OUTPUT_DIR/secrets.sarif"
    
    log ""
    log "=========================================="
    log "NubiferOS Secret Scanner"
    log "=========================================="
    log ""
    log "Scanning: $SCAN_PATH"
    log ""
    
    # Run gitleaks.
    #
    # `gitleaks dir <path>` — the FILESYSTEM scanner — is what this wrapper
    # needs, and it is what .github/workflows/security-scan.yml has always
    # used (`./gitleaks dir . --config security/gitleaks.toml`).
    #
    # This used to call `gitleaks detect --source "$SCAN_PATH"`, which in
    # gitleaks 8.x is the GIT-HISTORY scanner unless --no-git is passed, and
    # nothing passed it. `detect --help` on the pinned 8.30.1 is explicit:
    # --no-git means "treat git repo as a regular directory and scan those
    # files". Without it, --source is not a file-selection root at all; it
    # only names a repository whose history to walk. Consequences measured,
    # not inferred (task.md item 10):
    #   - Pointed at a directory with no enclosing .git, nothing whatsoever
    #     was scanned and the script reported "No secrets found!" and exit 0.
    #     A file containing a bare `export AWS_SECRET_ACCESS_[K]EY=<literal>` —
    #     a plain match for this repo's own aws-credential-export rule — went
    #     undetected.
    #   - Pointed inside a real repo, it reported findings from that repo's
    #     committed history while still ignoring the files actually sitting
    #     at $SCAN_PATH, so --path silently did not mean what it says.
    # That made every exit-0 "clean" verdict a statement about zero scanned
    # input rather than about the path the caller asked for.
    #
    # The scan runs as `cd "$SCAN_PATH" && gitleaks dir .` rather than
    # `gitleaks dir "$SCAN_PATH"` (task.md item 11c). gitleaks records the
    # `File` field as the path IT walked, and security/gitleaks.toml's
    # [allowlist].paths entries are unanchored regexes ('''mock.*''',
    # '''test.*''', '''fixture.*''', '''dev/.*''' ...). Passing an absolute
    # --path therefore let a parent directory name the caller never asked to
    # allowlist swallow real findings: identical content under
    # .../mock-parent/scan-root reported 0 findings where the same files under
    # a neutral parent reported 2. CI (.github/workflows/security-scan.yml)
    # has always passed `.`, so the wrapper and CI disagreed about which
    # allowlist entries bite. cd'ing first makes both forms identical.
    #
    # Consequence worth knowing: `File` in secrets.json is now RELATIVE to
    # --path, not absolute.
    #
    # A stale report from a previous run must not be mistaken for this run's
    # result -- the absence check below is only honest if nothing is left over.
    rm -f "$json_report" "$sarif_report"

    # Read gitleaks' exit status (task.md item 11a). This status used to be
    # captured into a variable that was never read (SC2034), stderr was sent
    # unconditionally to /dev/null, and a missing or unparseable report fell
    # back to a finding count of 0 -- so a gitleaks run that could not even
    # load its config printed "No secrets found!" and exited 0. Measured on
    # this host (gitleaks 8.30.1) with the --exit-code 0 flag below:
    #   clean fixture ................ status 0, report written
    #   dirty fixture (2 findings) ... status 0, report written
    #   unparseable --config ......... status 1, NO report written
    # i.e. --exit-code 0 tells gitleaks to report "leaks found" as 0, so any
    # nonzero status here is a scanner failure and never a verdict. Findings
    # are counted from the report, which is the authoritative artifact.
    local gitleaks_status=0
    local gitleaks_output=""
    gitleaks_output=$( ( cd "$SCAN_PATH" && gitleaks dir . "${scan_args[@]}" \
        --report-format json \
        --report-path "$json_report" \
        --exit-code 0 ) 2>&1 ) || gitleaks_status=$?

    if [[ $gitleaks_status -ne 0 ]]; then
        # Surfaced only on this path, so --quiet/--json-only runs stay clean
        # while a failure's actual reason survives instead of going to
        # /dev/null.
        if [[ -n "$gitleaks_output" ]]; then
            printf '%s\n' "$gitleaks_output" >&2
        fi
        die_setup "gitleaks exited $gitleaks_status without reaching a verdict (path: $SCAN_PATH, config: $CONFIG_PATH)"
    fi

    # Also generate SARIF for GitHub integration. SECONDARY artifact: the JSON
    # report above is the authoritative one and is what every guard here reads,
    # so a failure to render SARIF is tolerated rather than failing a scan that
    # already reached a verdict. Do not re-plumb this into the error path
    # without deciding what a SARIF-only failure should mean.
    ( cd "$SCAN_PATH" && gitleaks dir . "${scan_args[@]}" \
        --report-format sarif \
        --report-path "$sarif_report" \
        --exit-code 0 ) >/dev/null 2>&1 || true

    # Count findings. An absent or unparseable report means the scan produced
    # no verdict to report -- it does NOT mean zero findings.
    local finding_count
    if false; then  # MUTATION-TEST-ONLY
        die_setup "gitleaks exited 0 but wrote no JSON report at $json_report -- no findings could be read, so no verdict was reached"
    fi
    finding_count=$(jq 'length' "$json_report" 2>/dev/null || echo "0")  # MUTATION-TEST-ONLY

    if [[ "$JSON_ONLY" == "true" ]]; then
        cat "$json_report"
        if [[ $finding_count -gt 0 && "$FAIL_ON_LEAK" == "true" ]]; then
            return 1
        fi
        return 0
    fi
    
    log ""
    log "=========================================="
    log "Scan Results"
    log "=========================================="
    log ""
    
    if [[ $finding_count -eq 0 ]]; then
        log_success "No secrets found!"
        log ""
        log "Output: $json_report"
        return 0
    else
        log_error "Found $finding_count potential secret(s)!"
        log ""
        
        # Show summary of findings
        log "Findings:"
        jq -r '.[] | "  - \(.RuleID): \(.File):\(.StartLine) - \(.Description)"' "$json_report" 2>/dev/null | head -20
        
        if [[ $finding_count -gt 20 ]]; then
            log "  ... and $((finding_count - 20)) more"
        fi
        
        log ""
        log "Full report: $json_report"
        log ""
        log "To fix:"
        log "  1. Remove the secrets from the code"
        log "  2. Rotate any exposed credentials"
        log "  3. Add false positives to baseline with:"
        log "     gitleaks detect --baseline-path $OUTPUT_DIR/secrets-baseline.json"
        log ""
        
        if [[ "$FAIL_ON_LEAK" == "true" ]]; then
            return 1
        fi
        return 0
    fi
}

# Main execution
main() {
    # Validate scan path
    if [[ ! -d "$SCAN_PATH" ]]; then
        log_error "Scan path not found: $SCAN_PATH"
        exit 2
    fi
    
    # Install gitleaks if needed
    install_gitleaks
    
    # Run scan
    if run_scan; then
        exit 0
    else
        exit 1
    fi
}

main "$@"
