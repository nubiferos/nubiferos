---
status: open
verdict: AMEND
---

# PR review — `work/code-run` @ `27f60cb` (base `6b9ed58`)

Reviewed as `pr-reviewer`, stage `review` of pipeline `code`, on 2026-12-14.
Scope under review: `.orchestrator/plan.md` — task.md **item 6 only**, giving
every exit path of `inspect()` in `testing/verify-installed-disk.py` a verdict
banner, and making the selftest able to detect a case that prints nothing.

Central claim tested: *"all four early returns now print both verdict lines;
the selftest asserts exactly one of each per case, 11/11."* I tried to falsify
it by re-running every number, replaying the pre-fix and pre-implement trees,
and injecting four mutations of my own. **The central claim holds.** The
findings below are about an explanation that is wrong and a count that is now
stale — neither makes the fix incorrect.

---

## Findings

### MEDIUM — `unknown_encryption_line()` prints a reason that is false at 2 of its 4 call sites

**File:** `testing/verify-installed-disk.py:130-141` (definition), called at
`:392`, `:401`, `:428`, `:465`.

The line reads:

```
ENCRYPTION UNKNOWN: the disk was unreadable before the LUKS scan ran, so this is
                    not a finding of "not encrypted" — nothing scanned it
```

"the disk was unreadable" is accurate at `:392` (no MBR signature) and `:401`
(no usable GPT). It is **false** at `:428` (no ESP-type partition) and `:465`
(LUKS wearing the ESP type GUID): at both sites the disk was read successfully,
the GPT parsed, and every partition was enumerated before the early return.

Concrete failure scenario — input: the `luks-as-esp.img` fixture (an ESP-GUID
partition holding a LUKS container, with a real LUKS1 root at partition 2);
wrong outcome: the tool prints positive evidence that it read the disk and
identified a LUKS container, then four lines later asserts the disk was
unreadable:

```
2 partition(s):
  1. EFI System          128.0MiB  name=root
  2. Linux LUKS           64.0MiB  name=root
  note: partition 1 is marked EFI System Partition but holds a LUKS container, not FAT
✗ no usable EFI System Partition — every partition carrying the ESP type GUID failed to parse as FAT, so firmware will find no bootloader

============================================================
NOT BOOTABLE — 1 problem(s) on the boot path
ENCRYPTION UNKNOWN: the disk was unreadable before the LUKS scan ran, so this is
                    not a finding of "not encrypted" — nothing scanned it
```

Evidence:

```
python3 testing/verify-installed-disk.py --selftest > st.txt 2>&1
grep -n -A14 "selftest: LUKS carrying the ESP type GUID" st.txt   # lines 41-57 above
```

The UNKNOWN *verdict* is right, and the plan's recorded decision not to hoist
the LUKS scan above the early returns is sound and well argued. It is only the
stated justification that is wrong. This matters because it is the exact defect
class `.orchestrator/task.md` item 3 records — "a wrong explanation next to
right code is how the next person reintroduces the bug" — reintroduced by the
commit that closes item 6, and here the contradicting evidence is printed
directly above the claim. A reader debugging the July-2026 LUKS-as-ESP shape is
told the disk could not be read, when the tool in fact read it and found LUKS.

Suggested fix: make the reason site-accurate rather than asserting
unreadability, e.g. "the LUKS scan never ran — the boot path failed first". The
docstring's own rationale ("a reader who has just been told the ESP GUID sits on
a LUKS volume needs to know the UNKNOWN below it is about the scan, not about
the disk") describes the correct wording; the emitted string does not implement
it.

### LOW — `testing/run-gate.sh:19-24` now understates the suite it gates, in the same comment that documents this staleness

**File:** `testing/run-gate.sh:19` — "nine verdicts over synthetic disk layouts",
followed by an enumeration of exactly the nine pre-PR cases. The suite now
reports 11. The same comment block, at `:23-25`, says:

> This said "six" while the suite was reporting 8/8 — the same class of stale
> claim the file exists to catch, found by the pr-reviewer persona.

So this PR reintroduces the precise defect that comment exists to record, one
line above it. Evidence: `grep -n "nine verdicts" testing/run-gate.sh` against
`grep -cE "^BOOTABLE:|^NOT BOOTABLE"` over the selftest output → 11.

The plan lists `testing/run-gate.sh` under *Will NOT do*, but its stated reason
is that the `SELFTEST PASSED: N/N verdicts correct` grep contract "is a
constraint on this work, not a thing to relax". Correcting a count in a comment
does not touch that contract — the grep at `:97` is unaffected. Two words and
two fixture names.

### LOW — `_verdict()` discards all captured diagnostics if `inspect()` raises

**File:** `testing/verify-installed-disk.py:717-722`. Output is captured into an
`io.StringIO` under `contextlib.redirect_stdout` and re-printed only *after*
`inspect()` returns:

```python
with contextlib.redirect_stdout(buf):
    rc = inspect(fh, bootloader_id)
output = buf.getvalue()
print(output, end="")
```

If `inspect()` raises (e.g. an `EOFError` from `read_at` on a truncated
fixture), `print(output, end="")` never runs and every per-case diagnostic line
is swallowed, leaving a bare traceback. The gate still fails loudly, so this is
diagnostics-only, not a correctness hole. A `try/finally` around the re-print
would preserve it.

---

## What I verified as correct

**Every number in the PR's claim reproduces.** Measured by me, not taken on trust:

| Claim | Command | Result |
|---|---|---|
| gate passes | `bash testing/run-gate.sh` | exit **0**, `GATE: PASS` |
| 11/11 verdicts | `python3 testing/verify-installed-disk.py --selftest` | exit 0, `SELFTEST PASSED: 11/11 verdicts correct` |
| 11 boot banners | `grep -cE "^BOOTABLE:\|^NOT BOOTABLE"` | **11** |
| 11 encryption banners | `grep -cE "^ENCRYPTED:\|^NOT ENCRYPTED:\|^ENCRYPTION UNKNOWN:"` | **11** |
| 11 cases | `grep -c -- "--- selftest:"` | **11** |
| component suites | gate output | 4 suites, 25+61+19+62 = **167** tests, all PASS |

**The plan's correction of the previous reviewer is itself correct.** The prior
review reported 6 banners over 9 cases and "three disks produce no verdict line".
Replaying the base commit:

```
git show 6b9ed58:testing/verify-installed-disk.py > base.py
python3 base.py --selftest    -> exit 0
  boot banners: 7    cases: 9    enc banners: 7
```

It was **7 of 9**, two silent cases, as the plan states — and the base selftest
**exits 0** while two cases print nothing, confirming the defect was real and
that exit-code-only assertions could not see it.

**The test genuinely preceded the fix and is capable of failing.** Replaying the
`test` checkpoint (`a53aff6`, assertions widened, fix not yet applied):

```
git show a53aff6:testing/verify-installed-disk.py > teststage.py
python3 teststage.py --selftest   -> exit 1
SELFTEST FAILED: 4/11 case(s) disagreed
```

Red on exactly the four predicted cases — the two originally silent ones plus
the two new fixtures — and red for the *right reason* in every case
(`expected exactly one boot verdict line, found 0: []`), not on an exit-code
mismatch. This is the strongest evidence here, and it matches
`.orchestrator/tests-written.md:123` exactly.

**Mutation testing — I ran these myself against copies, rather than accepting
the author's record.** All four went red; none passed silently:

| Mutation | Result |
|---|---|
| delete one `print_verdict()` from the `:392` early return | exit 1, `SELFTEST FAILED: 1/11`, `found 0` for the unpartitioned case |
| swap one site's `unknown_encryption_line()` for `NOT ENCRYPTED: no LUKS container found` | exit 1, `expected encryption verdict to start with 'ENCRYPTION UNKNOWN:', got 'NOT ENCRYPTED: ...'` — the wrong answer task.md explicitly forbids is caught |
| make `print_verdict()` emit the banner twice | exit 1, `SELFTEST FAILED: 11/11` — the "exactly one" bound is load-bearing, not decorative |
| invert the final-path boot verdict (`if boot_failures` → `if not boot_failures`) | exit 1, `SELFTEST FAILED: 7/11` (the 7 non-early-return cases) |

**Structural completeness.** Enumerated every `return` inside `inspect()`
(lines 383-577): 7 returns, each preceded by exactly one `print_verdict()` call
at `:392, :401, :428, :465, :554`. No exit path from `inspect()` is now silent.
The remaining non-banner exit is `main()`'s
`except (EOFError, ValueError, OSError) → return 2`, and exit 2 is documented at
`:41` as "setup error ... **never a verdict**" — correct, not a gap.

**No check that passes for the wrong reason, as far as I could construct one.**
The prefix set is unambiguous: `"NOT ENCRYPTED:"` does not `startswith`
`"ENCRYPTED:"`, and the indented continuation line of the UNKNOWN banner begins
lowercase (`not a finding of "not encrypted"`), so `_banner_lines()`'s
`lstrip().startswith()` does not double-count it — verified empirically by the
encryption-banner count being exactly 11 for 11 cases, not 14.

**Blast radius is nil.** `publish-packages.yml:6-13` triggers on
`components/**`, `scripts/**`, `configs/**`, `brand/**`, `packaging/**`,
`build/build-debs.sh`, `build/publish-repo.sh`. `testing/**` and `docs/**` are
absent, so this cannot republish a package to installed machines via the
six-hourly updater. `git diff --name-only 6b9ed58..HEAD` outside
`testing/|docs/|.orchestrator/` → empty. Scope matches the plan's declared file
list exactly; nothing in `configs/` or `packaging/` was touched.

**No caller breaks.** The new `ENCRYPTION UNKNOWN:` string has zero consumers
outside the script (`grep` across `*.sh *.yml *.yaml *.py`).
`.github/workflows/component-tests.yml:142` reads the exit code only;
`testing/run-gate.sh:88-97` greps only `SELFTEST PASSED: [1-9][0-9]*/...`, which
the summary line still satisfies verbatim. `_verdict()` has exactly one caller
(`:884`), so widening its return from `int` to `(int, str)` is safe. Exit codes
0/1/2/3 are unchanged, as task.md requires.

**`docs/KNOWN_ISSUES.md` spot-checks.** The new entry's factual claims hold where
I could check them statically: `VULN_CRITICAL`/`VULN_HIGH` appear on exactly two
lines, both writes (`build-iso.yml:194-195`); the over-broad grep is at
`test-install-bootloader.sh:275`; the root guard is at `:78` and the
`[ "${#EFI_OPTS[@]}" -gt 0 ]` guard at `:120`, so the ordering claim is right;
`read_opts` does end in `print("\n".join(out))`; `scripts/security/` does hold
exactly seven scripts.

One inherited imprecision, not introduced here: "Seven gating scripts in
`scripts/security/` have zero callers" is true of *pipeline* callers, but
`tests/security/*.sh` reference all seven (`test_secret_code_scan.sh:9-10`,
`test_vuln_scan.sh:9`, `test_compliance_check.sh:9`, `test_sbom_generation.sh:9`,
`test_iso_signing.sh:9-10`). Wording is copied verbatim from `task.md`; flagging
for accuracy, not as a defect in this PR.

---

## What I could NOT check, and why

- **`testing/test-install-bootloader.sh` (KNOWN_ISSUES items 1 and 2) was never
  executed.** It needs root, loop devices, `cryptsetup` and both the
  `x86_64-efi` and `i386-pc` grub-install platforms; unprivileged it exits 2. I
  verified the claims by reading the source, so the narrowed-grep and
  "parsed nothing" findings rest on reading alone. I attempted to demonstrate
  the `mapfile`-of-an-empty-list behaviour empirically and the sandbox's
  command-approval policy blocked the script execution, so **that specific claim
  is unproven by me** — though the code path is unambiguous on inspection.
  Correctly recorded as unfixed rather than ticked.
- **The six findings in KNOWN_ISSUES item 4 were not reproduced.** I confirmed
  two static ones by grep (the `VULN_*` writes and the `scripts/security/`
  inventory). The `tests/security/` property-suite claims need pytest+hypothesis,
  which PEP 668 blocks on this host; `verify-iso-contents.sh`'s zero-file PASS
  needs an ISO. These remain *reports*, which is exactly how the entry labels
  them.
- **No real disk was inspected.** All 11 cases are synthetic images from
  `_build_esp_image`/`_make_disk`. I did not run the tool against an actual
  installed NubiferOS disk or qcow2 — none exists in this worktree — so I cannot
  confirm the banners behave correctly on a genuine Calamares install. The
  fixtures look honest (the `include_esp=False` addition builds a GPT whose only
  entry is the LUKS root, rather than faking the symptom), and I confirmed each
  new fixture reaches its intended early return by its printed diagnostic
  (`✗ no usable GPT: no GPT header at LBA 1` and `✗ no EFI System Partition`),
  but a fixture is not a disk.
- **No CI run was triggered or inspected.** I read
  `component-tests.yml:142` but did not execute the workflow, so I cannot speak
  to runner-environment differences (`mtools`/`dosfstools` availability there).
  This change is also outside every ISO-build trigger, so no ISO evidence exists
  or is expected.
- **`.kiro/specs/modern-cloud-auth/` is still absent** (`.kiro/specs/` holds only
  `custom-linux-distro`), as the plan flagged. CLAUDE.md names it twice. Nothing
  in this PR depends on it; the pointer is simply dead.

---

## Verdict rationale

The fix is real, correctly ordered (test red before implement), structurally
complete across all seven exit paths, and survives four mutations I wrote
myself — including the specific wrong answer task.md forbids. The gate passes at
the number claimed. Nothing here is broken or unsafe, so this is not a BLOCK.

It is not a clean approval because the commit that closes a
"report the truth, never report a finding you did not make" task ships a verdict
line asserting the disk was unreadable at two sites where it demonstrably was
read — printed directly beneath the evidence that contradicts it — and leaves
the gate's own comment understating the suite by two cases, in the very
paragraph that documents that staleness as a recurring defect. Both are small,
localized text fixes that do not disturb any assertion, exit code or grep
contract.
