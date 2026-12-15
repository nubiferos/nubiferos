---
status: open
verdict: APPROVE
---

# Security review — stage `review`, pipeline `code`

**Date:** 2026-12-14
**Reviewer:** security-reviewer
**Diff reviewed:** `git diff origin/trunk...HEAD` (branch `work/code-run` vs. the
resolved default branch `origin/trunk`, via `git symbolic-ref --short
refs/remotes/origin/HEAD`). Working tree is clean; all changes are already
committed on this branch (commits through `27f60cb`).

## Scope of the diff

4 files, 649 insertions / 285 deletions:

| File | Nature |
|---|---|
| `testing/verify-installed-disk.py` | Product-adjacent: a local, offline, read-only disk-image verifier used by `testing/run-gate.sh --selftest` and CI. The only file with behavioral/runtime code changes. |
| `docs/KNOWN_ISSUES.md` | Documentation only — new entry recording task.md items 1–4 as open, plus a measurement correction. |
| `.orchestrator/plan.md` | Orchestrator process artifact (this pipeline's own plan document), not shipped code. |
| `.orchestrator/tests-written.md` | Orchestrator process artifact (test report for the `test` stage), not shipped code. |

This matches the plan's "Files to touch" table exactly — no file outside that
table was changed. I independently confirmed via `.github/workflows/
publish-packages.yml:6-13` that its trigger paths (`components/**`,
`scripts/**`, `configs/**`, `brand/**`, `packaging/**`, two `build/` scripts)
do not include `testing/**`, `docs/**`, or `.orchestrator/**`, so this diff
cannot cause a package to be republished to installed machines via the
six-hourly updater.

I also ran the unmodified result of this diff directly:
`python3 testing/verify-installed-disk.py --selftest` → exit 0,
`SELFTEST PASSED: 11/11 verdicts correct`, matching the plan's target exactly
(11 cases, up from 9; the two previously-silent early-return cases and two
newly-added fixtures all now print both verdict banners). I did not run
`bash testing/run-gate.sh` itself (component-suite side effects were out of
scope for a security pass) but the selftest is the half of the gate this diff
touches.

## Per-file findings

### `testing/verify-installed-disk.py`

**Secrets:** none. No new string literals resemble AWS/GitHub tokens or key
material; the only new constants are banner-prefix labels (`BOOTABLE:`,
`NOT BOOTABLE`, `ENCRYPTED:`, `NOT ENCRYPTED:`, `ENCRYPTION UNKNOWN:`).

**Supply chain:** the only new imports are `contextlib` and `io` (stdlib, used
for `redirect_stdout`/`StringIO` to capture the self-test's own output for
assertion purposes). No new third-party dependency, no `pip install`, no
container/base-image change.

**Outbound network & execution:** none added. The script still only opens a
local file handle (`fh`) passed in by its caller and does raw-byte parsing
(MBR/GPT/FAT/LUKS header bytes); no `subprocess`, `socket`, `urllib`, or
`os.system` call was touched by this diff. The pre-existing helper functions
that do shell out to `mformat`/`mkfs.fat` (`_build_esp_image`, `_make_disk`)
are explicitly noted in the plan as UNCHANGED and the diff confirms it — only
a new `include_esp` keyword and a few lines of GPT-entry-list construction
were added to `_make_disk`, no new subprocess invocation.

**Language smells:** no `eval`, `exec`, `pickle.loads`, `yaml.load`, or
`shell=True`. `contextlib.redirect_stdout`/`io.StringIO` are safe, standard
uses for capturing a subprocess-free function's own `print()` output inside
the same process — there's no code-generation or deserialization risk here.

**Behavioral correctness of the security-relevant logic:** this file's job is
literally to answer "is this disk encrypted?" for NubiferOS's installed-disk
verification, so I checked the one subtle point that could turn into a false
assurance: the four early-return sites now each print `unknown_encryption_line()`
rather than `NOT ENCRYPTED:` or (worse) `ENCRYPTED:`. This matters because a
disk that fails before the LUKS scan has not been shown to be unencrypted —
reporting `NOT ENCRYPTED:` would be a false negative (claims a real finding
that was never made), and reporting `ENCRYPTED:` would be a false positive
(claims a security property that was never checked) on a disk that might
genuinely be unencrypted. The diff's `unknown_encryption_line()` text is
explicit that encryption was never scanned ("the disk was unreadable before
the LUKS scan ran ... nothing scanned it"), and the plan's "Will NOT do"
explicitly rejects hoisting the LUKS scan above the early returns (which would
have been a bigger, riskier restructuring) in favor of this honest UNKNOWN —
a reasonable, conservative choice for a verification tool whose whole purpose
is not reporting findings it didn't make. I verified by reading the code at
the four call sites (`:343`, `:351`, `:377`, `:411` in the pre-change
numbering) that `unknown_encryption_line()` is what's actually wired in, not
`NOT ENCRYPTED:` or a hardcoded `ENCRYPTED:`, and the live selftest run above
confirms each of the affected cases reports `ENCRYPTION UNKNOWN:`, not a wrong
answer.

The one check I could not independently verify without modifying the
reviewed file (which I avoid, per my scope) is the mutation-evidence claim in
`.orchestrator/tests-written.md`/the plan — that deleting a `print_verdict()`
call or swapping in `NOT ENCRYPTED:` wording turns the selftest red. I did
not perform that mutation myself since it would require editing the file
under review; I instead confirmed the weaker but sufficient property directly:
running the unmodified selftest shows each of the four early-return cases
emitting *exactly one* boot-banner line and *exactly one* encryption-banner
line with the expected prefix, and the assertion logic (`_banner_lines`,
exact-match-of-one check in the per-case loop) reads as attached to real
`inspect()` stdout via `_verdict()`'s `contextlib.redirect_stdout`, not to a
pre-computed/stubbed value. I find no evidence of a stub or an assertion that
can't fail.

### `docs/KNOWN_ISSUES.md`

Documentation-only addition. It records four already-existing, unfixed gaps
in this repo's *other* verification tooling (the privileged bootloader test,
a security-monitor.sh comment, and six unverified findings about the security
test suites and vuln-scan wiring, including that `build-iso.yml` computes
`VULN_CRITICAL`/`VULN_HIGH` with nothing reading them, and that
`scripts/security/` gating wrappers have zero callers because `build-iso.yml`
calls `syft`/`grype` directly with `|| true`). These are real, pre-existing
gaps the entry neither fixes nor worsens — it makes them visible instead of
leaving a green gate imply they're covered, which is precisely what's wanted.
I flag only that these are **substantive open security-tooling gaps** (vuln
scan results discarded, test suites that may assert nothing) worth escalating
to a human owner for prioritization — not because this diff should have fixed
them (the plan explicitly and correctly scopes them out: no root, no GPG/org
secrets, no new pip dependency available here, and `configs/**` is itself a
publish-trigger path that shouldn't be touched casually), but because a
report that sits in `KNOWN_ISSUES.md` only has effect if someone reads it.

### `.orchestrator/plan.md`, `.orchestrator/tests-written.md`

Process/report documents for this pipeline run. No executable content, no
secrets, no agent-surface or permission changes. Out of scope for the
per-file checklist beyond confirming they match what's in the repo (spot
checked: the plan's claimed `publish-packages.yml:6-13` trigger list and the
`run-gate.sh:97` grep regex match the actual files).

## Agent surfaces / MCP / hooks

No changes to `.claude/agents`, `.claude/settings*.json`, `.mcp.json`, hooks,
or `.kiro/hooks` in this diff (confirmed: none of those paths appear in the
file list above). `.claude/settings.json` exists in the tree but is untouched
by this diff.

## Threat model

No `docs/threat-model.md` exists in this repo, and `CLAUDE.md`'s only
dedicated security section ("Security Design") concerns the installer-only
ISO and LUKS1 design choices, neither of which this diff touches (confirmed:
`installer/calamares/`, `scripts/calamares-*.sh`, and the GRUB/LUKS
bootloader logic are all absent from this diff's file list).

## Verdict rationale

Nothing in this diff introduces a secret, a new dependency, a new network or
subprocess call, an unsafe deserialization/eval pattern, or a permission/
agent-surface change. The one security-relevant behavior change (what gets
reported when the disk-encryption scan never ran) moves from "says nothing"
to "says UNKNOWN, with a stated reason," which is the more honest answer and
matches the plan's explicit, reasoned rejection of the alternative (hoisting
the LUKS scan, which would have been riskier). The `docs/KNOWN_ISSUES.md`
addition documents, rather than hides, four pre-existing and real security-
tooling gaps. I found no Critical or must-fix issues.

verdict: APPROVE

## Critical

None.

## Should fix before merge

None. (No findings in this diff rise to this level.)

## Notes / nits

- The four items newly logged in `docs/KNOWN_ISSUES.md` (bootloader-test
  assertion specificity, an empty-array parsing guard, a misleading comment,
  and — most security-relevant — `build-iso.yml`'s `VULN_CRITICAL`/`VULN_HIGH`
  being computed and never read, plus zero-caller `scripts/security/`
  wrappers meaning `grype`/`syft` run unwrapped with `|| true`) are real and,
  per the entry's own text, not gateable by this pipeline. They are not a
  defect in this diff, but I'd flag them to a human for prioritization since
  they represent an actual vulnerability-scanning blind spot in the release
  pipeline, independent of this change.
- I deliberately did not perform the mutation-test experiments (deleting a
  `print_verdict()` call, swapping in wrong wording) myself, since doing so
  would require editing the file under review; I relied on running the
  unmodified selftest instead, which is sufficient to confirm the checked-in
  behavior is correct and not stubbed. If stronger proof of discriminating
  power is wanted, re-run the mutation steps described in
  `.orchestrator/plan.md` step 5 against a disposable copy.
- `read full file: testing/verify-installed-disk.py` if a future reviewer
  wants to re-verify the four early-return call sites directly rather than
  relying on the diff hunks and the live selftest run reproduced above.
