#!/bin/bash
# Integration test for the complete security pipeline
# Tests all security scripts work together end-to-end

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
SECURITY_SCRIPTS="${PROJECT_ROOT}/scripts/security"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

TESTS_PASSED=0
TESTS_FAILED=0
TESTS_SKIPPED=0

log_pass() {
    echo -e "${GREEN}✓ PASS${NC}: $1"
    TESTS_PASSED=$((TESTS_PASSED + 1))
}

log_fail() {
    echo -e "${RED}✗ FAIL${NC}: $1"
    TESTS_FAILED=$((TESTS_FAILED + 1))
}

log_skip() {
    echo -e "${YELLOW}○ SKIP${NC}: $1"
    TESTS_SKIPPED=$((TESTS_SKIPPED + 1))
}

log_info() {
    echo -e "  ℹ $1"
}

# Create temp directory for test artifacts
TEMP_DIR=$(mktemp -d)
trap "rm -rf ${TEMP_DIR}" EXIT

echo "========================================"
echo "Security Pipeline Integration Test"
echo "========================================"
echo ""
echo "Project root: ${PROJECT_ROOT}"
echo "Temp dir: ${TEMP_DIR}"
echo ""

# =============================================================================
# Test 1: All security scripts exist and are executable
# =============================================================================
echo "--- Test 1: Script Existence ---"

SCRIPTS=(
    "generate-sbom.sh"
    "vuln-scan.sh"
    "sign-iso.sh"
    "verify-iso.sh"
    "compliance-check.sh"
    "secret-scan.sh"
    "code-scan.sh"
)

for script in "${SCRIPTS[@]}"; do
    if [ -x "${SECURITY_SCRIPTS}/${script}" ]; then
        log_pass "Script exists and executable: ${script}"
    elif [ -f "${SECURITY_SCRIPTS}/${script}" ]; then
        log_fail "Script exists but not executable: ${script}"
    else
        log_fail "Script missing: ${script}"
    fi
done

# =============================================================================
# Test 2: Configuration files exist
# =============================================================================
echo ""
echo "--- Test 2: Configuration Files ---"

CONFIG_FILES=(
    "security/vuln-allowlist.yaml"
    "security/compliance-baseline.yaml"
    "security/gitleaks.toml"
)

for config in "${CONFIG_FILES[@]}"; do
    if [ -f "${PROJECT_ROOT}/${config}" ]; then
        log_pass "Config exists: ${config}"
    else
        log_fail "Config missing: ${config}"
    fi
done

# =============================================================================
# Test 3: SBOM generation (mock test)
# =============================================================================
echo ""
echo "--- Test 3: SBOM Generation ---"

# Create a mock directory structure to scan
mkdir -p "${TEMP_DIR}/mock-system/var/lib/dpkg"
cat > "${TEMP_DIR}/mock-system/var/lib/dpkg/status" << 'EOF'
Package: bash
Status: install ok installed
Priority: required
Section: shells
Installed-Size: 1234
Maintainer: Test
Architecture: amd64
Version: 5.1-6

Package: coreutils
Status: install ok installed
Priority: required
Section: utils
Installed-Size: 5678
Maintainer: Test
Architecture: amd64
Version: 8.32-4
EOF

# generate-sbom.sh takes flags, not positional arguments: a positional argument
# falls through to its `*)` case and exits 1 with "Unknown option: ...", which is
# how this check failed every time it ran. It also hard-depends on jq (it exits
# when jq is absent), so the guard checks jq too -- otherwise a host without jq
# reports a defect in the script instead of skipping.
#
# --version pins the output filename. Without it the prefix comes from
# brand/brand.conf's BRAND_VERSION, so the asserted name would drift every
# release cycle. The name asserted below is the one the script actually writes
# ("$OUTPUT_DIR/${output_prefix}.sbom.json"), not a guess at one.
#
# No 2>/dev/null on the call: suppressing its diagnostics is what let a script
# that rejected its arguments outright look like a scan that merely failed.
if command -v syft >/dev/null 2>&1 && command -v jq >/dev/null 2>&1; then
    if "${SECURITY_SCRIPTS}/generate-sbom.sh" \
            --chroot "${TEMP_DIR}/mock-system" \
            --output "${TEMP_DIR}/sbom" \
            --version "test" \
            --quiet; then
        if [ -f "${TEMP_DIR}/sbom/nubiferos-test.sbom.json" ]; then
            log_pass "SBOM generation produces CycloneDX output"
        else
            log_fail "SBOM generation did not produce CycloneDX output"
        fi
    else
        log_fail "SBOM generation script failed"
    fi
else
    log_skip "SBOM generation (syft or jq not installed)"
fi

# =============================================================================
# Test 4: Vulnerability scanning (mock test)
# =============================================================================
echo ""
echo "--- Test 4: Vulnerability Scanning ---"

# Same positional-argument defect as Test 3: vuln-scan.sh exits 2 on a positional
# argument. The guard requires more than the binary, because `command -v grype`
# being true says nothing about whether grype can actually scan:
#
#   * jq -- vuln-scan.sh exits when jq is absent.
#   * `grype db status` -- grype with no vulnerability database exits non-zero
#     ("database does not exist", "Status: invalid"), so the scan either stalls
#     on a multi-hundred-MB download or dies, and the check would report a
#     defect that does not exist. A grype that cannot reach a database IS an
#     absent scanner for this test's purpose, so it skips -- naming the missing
#     prerequisite, so the skip can never be misread as a pass.
#
# The fixture is named test.sbom.json, not test-sbom.json, because vuln-scan.sh
# derives its output prefix with `basename "$SBOM_PATH" .sbom.json`; the strip
# only fires on a .sbom.json suffix, so test-sbom.json would have produced
# test-sbom.json.vulns.json.
#
# Only .vulns.json is asserted. .vulns.raw.json is an intermediate that the
# script deletes before it exits, so asserting it would fail on a good scan.
if command -v grype >/dev/null 2>&1 && command -v jq >/dev/null 2>&1 \
        && grype db status >/dev/null 2>&1; then
    # Create a minimal SBOM for testing
    cat > "${TEMP_DIR}/test.sbom.json" << 'EOF'
{
  "bomFormat": "CycloneDX",
  "specVersion": "1.4",
  "version": 1,
  "components": [
    {
      "type": "library",
      "name": "test-package",
      "version": "1.0.0"
    }
  ]
}
EOF
    
    if "${SECURITY_SCRIPTS}/vuln-scan.sh" \
            --sbom "${TEMP_DIR}/test.sbom.json" \
            --output "${TEMP_DIR}/vuln-report" \
            --quiet; then
        if [ -f "${TEMP_DIR}/vuln-report/test.vulns.json" ]; then
            log_pass "Vulnerability scan produces JSON output"
        else
            log_fail "Vulnerability scan did not produce output"
        fi
    else
        # Script exits 1 when findings are above threshold, which is not a
        # failure of the scan -- but the output file must exist either way,
        # otherwise the scan did not run.
        if [ -f "${TEMP_DIR}/vuln-report/test.vulns.json" ]; then
            log_pass "Vulnerability scan produces JSON output (with findings)"
        else
            log_fail "Vulnerability scan script failed"
        fi
    fi
else
    log_skip "Vulnerability scanning (grype, jq, or grype vulnerability DB unavailable)"
fi

# =============================================================================
# Test 5: ISO signing and verification
# =============================================================================
echo ""
echo "--- Test 5: ISO Signing & Verification ---"

# Create a test "ISO" file
echo "This is a test ISO file for signing" > "${TEMP_DIR}/test.iso"

# Generate a test GPG key
export GNUPGHOME="${TEMP_DIR}/gpg"
mkdir -p "${GNUPGHOME}"
chmod 700 "${GNUPGHOME}"

# Create key without passphrase for testing
cat > "${TEMP_DIR}/key-params" << EOF
%no-protection
Key-Type: RSA
Key-Length: 2048
Name-Real: Test Signing Key
Name-Email: test@example.com
Expire-Date: 0
%commit
EOF

if gpg --batch --gen-key "${TEMP_DIR}/key-params" 2>/dev/null; then
    KEY_ID=$(gpg --list-secret-keys --keyid-format LONG 2>/dev/null | grep sec | head -1 | awk '{print $2}' | cut -d'/' -f2)
    
    if [ -n "${KEY_ID}" ]; then
        # Test signing
        if gpg --batch --yes --detach-sign --armor -u "${KEY_ID}" "${TEMP_DIR}/test.iso" 2>/dev/null; then
            log_pass "ISO signing works"
            
            # Test verification
            if gpg --verify "${TEMP_DIR}/test.iso.asc" "${TEMP_DIR}/test.iso" 2>/dev/null; then
                log_pass "ISO verification works"
            else
                log_fail "ISO verification failed"
            fi
            
            # Test tampered file detection
            echo "tampered" >> "${TEMP_DIR}/test.iso"
            if ! gpg --verify "${TEMP_DIR}/test.iso.asc" "${TEMP_DIR}/test.iso" 2>/dev/null; then
                log_pass "Tampered ISO correctly rejected"
            else
                log_fail "Tampered ISO was not detected"
            fi
        else
            log_fail "ISO signing failed"
        fi
    else
        log_fail "Could not get GPG key ID"
    fi
else
    log_fail "GPG key generation failed"
fi

# =============================================================================
# Test 6: Secret scanning
# =============================================================================
echo ""
echo "--- Test 6: Secret Scanning ---"

if command -v gitleaks &>/dev/null; then
    # Two fixture repos: one clean, one carrying a planted secret. task.md
    # item 10: the clean-repo case alone proves secret-scan.sh exits 0 on a
    # repo with nothing to find, which is true whether or not gitleaks ever
    # reads a byte off disk. It does not prove detection works at all. The
    # second repo below exists to prove the positive direction: a real
    # finding, against the project's own gitleaks.toml, is reported and
    # causes the documented exit 1 -- not a default-ruleset coincidence, not
    # an allowlist swallow, and not a setup error being mistaken for either
    # verdict.
    #
    # Direction 1 -- clean repo, no secret anywhere.
    mkdir -p "${TEMP_DIR}/test-repo"
    echo "normal code here" > "${TEMP_DIR}/test-repo/clean.py"

    # Direction 2 -- dirty repo, one planted secret matching NubiferOS's own
    # "aws-credential-export" rule in security/gitleaks.toml
    # (regex: export\s+(AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN)\s*=).
    # Asserting on that specific RuleID -- not just "some finding" -- proves
    # the repo's own config was loaded rather than gitleaks' bundled default
    # rules (useDefault = true is also set, so a default-rule hit alone would
    # prove nothing about the project's config).
    #
    # The path and the secret value are both chosen to walk around
    # gitleaks.toml's own [allowlist], not luck:
    #   - [allowlist].paths has unanchored 'test.*', 'example.*', 'mock.*',
    #     'fixture.*', '.*\.md$', '.*\.txt$', 'docs/.*' -- so the directory
    #     and filename below contain none of those words and the file is
    #     neither .md nor .txt. (The clean fixture above is deliberately left
    #     named "test-repo" -- it is allowed to be allowlisted, since all it
    #     needs to prove is "no finding", and that is also what it already
    #     tested before this change.)
    #   - [allowlist].regexes has 'EXAMPLE_.*', 'YOUR_.*_HERE', '<.*>',
    #     '\$\{.*\}' and 'echo.*export\s+AWS' -- so the planted value is an
    #     opaque literal with no EXAMPLE/PLACEHOLDER/YOUR_..._HERE/angle-
    #     bracket/brace-interpolation token in it, and the line is a bare
    #     `export ...=...`, never `echo "export ..."`.
    mkdir -p "${TEMP_DIR}/dirty-repo"
    cat > "${TEMP_DIR}/dirty-repo/leaked-creds.sh" << 'EOF'
#!/bin/bash
export AWS_SECRET_ACCESS_KEY=zK9mQ2vLpN7hT4wXsRfBdC6eYaJ3oGu8iEtMnHqW
EOF

    # Third instance of the positional-argument defect: secret-scan.sh exits 2
    # on a positional argument. This one did not show up in the failure count,
    # because log_pass was called on BOTH branches -- the script printed
    # "Unknown option: .../test-repo", exited 2, and the check reported PASS.
    # The failure branch is a real log_fail now: secret-scan.sh documents exit
    # 0 = no secrets, 1 = secrets found, 2 = script error, and this fixture is
    # a deliberately clean repo, so anything but 0 is a genuine failure.
    #
    # --output takes a DIRECTORY, not a report filename; the script writes
    # secrets.json and secrets.sarif into it. Asserting secrets.json proves the
    # scan actually ran, rather than that a script merely exited 0.
    if "${SECURITY_SCRIPTS}/secret-scan.sh" \
            --path "${TEMP_DIR}/test-repo" \
            --output "${TEMP_DIR}/secret-output" \
            --quiet; then
        if [ -f "${TEMP_DIR}/secret-output/secrets.json" ]; then
            log_pass "Secret scanning completes on clean repo"
        else
            log_fail "Secret scanning produced no JSON report"
        fi
    else
        log_fail "Secret scanning script failed on a clean repo"
    fi

    # Direction 2's assertion needs the exact exit code (0 = undetected,
    # 1 = found, 2 = script error are three different verdicts, not two), so
    # it cannot use the if/else-on-truthiness idiom above -- that idiom can
    # only tell zero from nonzero. set +e/-e brackets the one call that is
    # allowed to return nonzero without tripping this script's own `set -e`.
    set +e
    "${SECURITY_SCRIPTS}/secret-scan.sh" \
            --path "${TEMP_DIR}/dirty-repo" \
            --output "${TEMP_DIR}/secret-output-dirty" \
            --quiet
    dirty_exit=$?
    set -e

    if [ "${dirty_exit}" -eq 1 ]; then
        if [ -f "${TEMP_DIR}/secret-output-dirty/secrets.json" ] && \
           jq -e 'any(.[]; .RuleID == "aws-credential-export")' \
                "${TEMP_DIR}/secret-output-dirty/secrets.json" >/dev/null 2>&1; then
            log_pass "Secret scanning detects planted AWS credential export (RuleID aws-credential-export)"
        else
            log_fail "Secret scanning exited 1 on the dirty repo but secrets.json carries no aws-credential-export finding"
        fi
    elif [ "${dirty_exit}" -eq 0 ]; then
        log_fail "Secret scanning did not detect the planted AWS credential export (exit 0 on a repo with a secret in it)"
    else
        log_fail "Secret scanning script errored (exit ${dirty_exit}) setting up the dirty-repo case -- not a detection verdict either way"
    fi

    # task.md item 11a: secret-scan.sh captures gitleaks' exit status into
    # `exit_code` and never reads it (SC2034), discards stderr
    # unconditionally, and falls back to a finding count of 0 whenever the
    # JSON report is missing or fails to parse. The net effect, measured by
    # the reviewer and reproduced in the plan: a gitleaks run that could not
    # even load its config still prints "No secrets found!" and exits 0.
    #
    # The fixture is a TOML file that cannot be parsed by any config loader
    # -- an unterminated table header -- passed as --config over the SAME
    # dirty-repo fixture direction 2 already proved gitleaks detects when its
    # config loads cleanly. If secret-scan.sh read gitleaks' real exit
    # status here, a config load failure is a scanner error (exit 2), not a
    # clean scan (exit 0). Asserting the exit code alone would not be enough:
    # a script that prints the success banner and then exits nonzero for an
    # unrelated reason would also satisfy "exit code is not 0", so the
    # success banner's absence is asserted too.
    cat > "${TEMP_DIR}/invalid-gitleaks.toml" << 'EOF'
[[rules
id = "unterminated table header, not valid TOML"
EOF

    set +e
    invalid_config_output=$("${SECURITY_SCRIPTS}/secret-scan.sh" \
            --path "${TEMP_DIR}/dirty-repo" \
            --config "${TEMP_DIR}/invalid-gitleaks.toml" \
            --output "${TEMP_DIR}/secret-output-invalid-config" 2>&1)
    invalid_config_exit=$?
    set -e

    if [ "${invalid_config_exit}" -eq 0 ]; then
        log_fail "Secret scanning exited 0 with an unparseable --config file (gitleaks' failure to load its config was silently reported as a clean scan)"
    elif echo "${invalid_config_output}" | grep -q "No secrets found"; then
        log_fail "Secret scanning printed the clean-scan success banner even though it exited ${invalid_config_exit} on an unparseable --config file"
    else
        log_pass "Secret scanning reports an error (not a clean scan) when --config names an unparseable TOML file"
    fi

    # task.md item 11b: --config is appended to gitleaks' argv only
    # `if [[ -f "$CONFIG_PATH" ]]`, with no else branch -- a typo in the
    # path is swallowed and gitleaks silently falls back to its bundled
    # default ruleset, which does not include any of NubiferOS's five custom
    # rules (aws-credential-export among them). A --config that names a path
    # that does not exist at all must be a setup error (exit 2), distinct
    # from both "no findings" (0) and "findings found" (1) -- conflating it
    # with either verdict means a typo'd path reports a verdict about rules
    # that were never loaded.
    set +e
    "${SECURITY_SCRIPTS}/secret-scan.sh" \
            --path "${TEMP_DIR}/dirty-repo" \
            --config "${TEMP_DIR}/does-not-exist/gitleaks.toml" \
            --output "${TEMP_DIR}/secret-output-missing-config" \
            --quiet
    missing_config_exit=$?
    set -e

    if [ "${missing_config_exit}" -eq 2 ]; then
        log_pass "Secret scanning exits 2 (setup error) when --config names a file that does not exist"
    else
        log_fail "Secret scanning exited ${missing_config_exit} (expected 2) when --config named a nonexistent file -- a missing custom-rules file must not silently fall back to gitleaks' bundled defaults"
    fi

    # task.md item 11c: secret-scan.sh passes $SCAN_PATH straight through to
    # `gitleaks dir`, so the `File` field gitleaks records -- and therefore
    # [allowlist].paths matching in security/gitleaks.toml -- reflects the
    # path AS GITLEAKS WALKED IT. security/gitleaks.toml's allowlist entries
    # are unanchored regexes ('''mock.*''' among them), so when the caller
    # passes an absolute --path whose parent directory happens to contain
    # "mock", the allowlist matches on that parent segment and the finding
    # is dropped -- even though the finding is in a file the caller never
    # asked to have allowlisted. The reviewer measured this exact case:
    # identical leaked-creds.sh content scanned under a "mock-parent" parent
    # vs. a neutral parent gave 0 findings and 2 findings respectively.
    #
    # The fixture below plants the identical secret from direction 2 inside
    # "mock-parent/scan-root" and scans with an ABSOLUTE --path (the
    # integration suite's own convention -- TEMP_DIR is itself absolute),
    # exactly as the reviewer's reproduction did. Fixed behaviour (per the
    # plan's step 4: scan as `cd "$SCAN_PATH" && gitleaks dir .`, which
    # makes the File field relative to --path) must find it; the parent
    # directory name is incidental to the scanned path once the wrapper cds
    # into it, so it can no longer match an allowlist path entry.
    mkdir -p "${TEMP_DIR}/mock-parent/scan-root"
    cat > "${TEMP_DIR}/mock-parent/scan-root/leaked-creds.sh" << 'EOF'
#!/bin/bash
export AWS_SECRET_ACCESS_KEY=zK9mQ2vLpN7hT4wXsRfBdC6eYaJ3oGu8iEtMnHqW
EOF

    set +e
    "${SECURITY_SCRIPTS}/secret-scan.sh" \
            --path "${TEMP_DIR}/mock-parent/scan-root" \
            --output "${TEMP_DIR}/secret-output-mock-parent" \
            --quiet
    mock_parent_exit=$?
    set -e

    if [ "${mock_parent_exit}" -eq 1 ]; then
        if [ -f "${TEMP_DIR}/secret-output-mock-parent/secrets.json" ] && \
           jq -e 'any(.[]; .RuleID == "aws-credential-export")' \
                "${TEMP_DIR}/secret-output-mock-parent/secrets.json" >/dev/null 2>&1; then
            log_pass "Secret scanning detects a planted secret even when --path's parent directory name matches an unanchored allowlist entry (e.g. mock-parent)"
        else
            log_fail "Secret scanning exited 1 under a mock-parent --path but secrets.json carries no aws-credential-export finding"
        fi
    elif [ "${mock_parent_exit}" -eq 0 ]; then
        log_fail "Secret scanning did not detect the planted AWS credential export when --path's parent directory name matches an unanchored allowlist entry (exit 0 under .../mock-parent/scan-root, where the same content scanned without a 'mock' ancestor is detected) -- the wrapper's path form disagrees with CI's"
    else
        log_fail "Secret scanning script errored (exit ${mock_parent_exit}) setting up the mock-parent case -- not a detection verdict either way"
    fi
else
    log_skip "Secret scanning (gitleaks not installed)"
fi

# =============================================================================
# Test 7: Code scanning (shellcheck)
# =============================================================================
echo ""
echo "--- Test 7: Code Scanning ---"

if command -v shellcheck &>/dev/null; then
    # Create a test script
    mkdir -p "${TEMP_DIR}/test-scripts"
    cat > "${TEMP_DIR}/test-scripts/good.sh" << 'EOF'
#!/bin/bash
set -e
echo "Hello"
EOF
    chmod +x "${TEMP_DIR}/test-scripts/good.sh"
    
    if "${SECURITY_SCRIPTS}/code-scan.sh" --path "${TEMP_DIR}/test-scripts" --output "${TEMP_DIR}/code-output" --quiet 2>/dev/null; then
        log_pass "Code scanning completes successfully"
    else
        # May fail if issues found, check if output exists
        if [ -f "${TEMP_DIR}/code-output/shellcheck-report.json" ]; then
            log_pass "Code scanning completes (with findings)"
        else
            log_fail "Code scanning failed"
        fi
    fi
else
    log_skip "Code scanning (shellcheck not installed)"
fi

# =============================================================================
# Test 8: Local security scanner integration
# =============================================================================
echo ""
echo "--- Test 8: Local Security Scanner ---"

if [ -x "${PROJECT_ROOT}/scripts/nubifer-security-scan" ]; then
    # Test help output
    if "${PROJECT_ROOT}/scripts/nubifer-security-scan" --help 2>&1 | grep -q "NubiferOS Security Scanner"; then
        log_pass "nubifer-security-scan --help works"
    else
        log_fail "nubifer-security-scan --help output unexpected"
    fi
else
    log_fail "nubifer-security-scan not found or not executable"
fi

# =============================================================================
# Test 9: GitHub workflow syntax
# =============================================================================
echo ""
echo "--- Test 9: Workflow Syntax ---"

WORKFLOWS=(
    ".github/workflows/build-iso.yml"
    ".github/workflows/security-scan.yml"
)

for workflow in "${WORKFLOWS[@]}"; do
    if [ -f "${PROJECT_ROOT}/${workflow}" ]; then
        # Basic YAML syntax check.
        #
        # This used to be a bare `python3 -c "import yaml; ..." 2>/dev/null`,
        # which swallows ModuleNotFoundError exactly like a parse error and
        # reported "syntax invalid" on any machine without PyYAML. Observed in
        # CI on 2026-12-13: both workflows reported invalid on a clean
        # actions/setup-python runner while parsing fine everywhere else.
        # "No parser available" is not a verdict about the file — and the
        # false-failure direction is the worse one, because it spends attention
        # on a problem that does not exist.
        if ! python3 -c "import yaml" 2>/dev/null; then
            log_skip "Workflow syntax unchecked (PyYAML not installed): ${workflow}"
        elif python3 -c "import yaml, sys; yaml.safe_load(open(sys.argv[1]))" \
                "${PROJECT_ROOT}/${workflow}" 2>/dev/null; then
            log_pass "Workflow syntax valid: ${workflow}"
        else
            log_fail "Workflow syntax invalid: ${workflow}"
        fi
    else
        log_fail "Workflow missing: ${workflow}"
    fi
done

# =============================================================================
# Test 10: Documentation completeness
# =============================================================================
echo ""
echo "--- Test 10: Documentation ---"

DOCS=(
    "docs/SECURITY_SCANNING.md"
    "docs/GPG_KEY_SETUP.md"
    "docs/man/nubifer-security-scan.1"
)

for doc in "${DOCS[@]}"; do
    if [ -f "${PROJECT_ROOT}/${doc}" ]; then
        # Check file is not empty
        if [ -s "${PROJECT_ROOT}/${doc}" ]; then
            log_pass "Documentation exists: ${doc}"
        else
            log_fail "Documentation empty: ${doc}"
        fi
    else
        log_fail "Documentation missing: ${doc}"
    fi
done

# =============================================================================
# Summary
# =============================================================================
echo ""
echo "========================================"
echo "Integration Test Summary"
echo "========================================"
echo -e "Passed:  ${GREEN}${TESTS_PASSED}${NC}"
echo -e "Failed:  ${RED}${TESTS_FAILED}${NC}"
echo -e "Skipped: ${YELLOW}${TESTS_SKIPPED}${NC}"
echo ""

if [ ${TESTS_FAILED} -eq 0 ]; then
    echo -e "${GREEN}All tests passed!${NC}"
    exit 0
else
    echo -e "${RED}Some tests failed.${NC}"
    exit 1
fi
