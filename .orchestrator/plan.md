# Plan — close the gateable "checks that cannot fail" (task.md item 5)

Scope is **item 5 only**: the two residual defects in
`testing/verify-installed-disk.py`. task.md is explicit that items 1–4 are "Out
of the gate's reach" and "Nothing below is work for a `code` run" — they are
recorded in `docs/KNOWN_ISSUES.md`, not fixed here. See **Will NOT do**.

## Confirmed against the repo before planning

| Claim | Status |
|---|---|
| Gate is `bash testing/run-gate.sh` | CONFIRMED (`.orchestrator/project.yaml:34`) |
| Gate runs component suites + `--selftest` | CONFIRMED (`run-gate.sh:70-110`) |
| Selftest passes 6/6 today | CONFIRMED (ran it; 6 `✓`, `SELFTEST PASSED: 6/6`) |
| FAT bits inferred from cluster count | CONFIRMED (`verify-installed-disk.py:158-159`) |
| Verdict conflates boot + encryption | CONFIRMED (`:391-392` `bad()` → one `failures` list → `:407-411`) |
| `partition.conf` declares a 512MB FAT32 ESP | CONFIRMED (comment line 21) |
| Only automated caller is `--selftest` | CONFIRMED (grep: `run-gate.sh`, `component-tests.yml:135`; real-disk use is manual, per `docs/KNOWN_ISSUES.md:38`) |
| `mformat`/`mmd`/`mcopy`/`qemu-img`/`mkfs.fat` present | CONFIRMED (`mkfs.fat` is at **`/usr/sbin/mkfs.fat`**) |
| CI selftest step installs **only** `mtools` | CONFIRMED (`component-tests.yml:133-135`; `dosfstools` arrives at `:139`, a **later** step) |

Why the defect is latent today: `mformat -F` on the 128 MiB selftest image
yields enough clusters that the cluster-count guess lands on 32 by luck — the
selftest prints `FAT32 ESP` correctly. The inference is still wrong; it just
isn't exercised.

## Files to touch

| Path | Change |
|---|---|
| `testing/verify-installed-disk.py` | The whole of the work: BPB-driven FAT type; split boot verdict from encryption verdict; new exit code; prerequisite check; two new selftest cases + helper params; docstring exit-code block |
| `.github/workflows/component-tests.yml` | Add `dosfstools` to the **selftest** step's apt install (line ~134) — only if the `mkfs.fat` route is taken; today that step installs `mtools` alone and would exit 2 |
| `docs/KNOWN_ISSUES.md` | Record items 1–4 as still open with their evidence (definition of done); update the verifier blurb (~line 35-38) for the new boot-vs-encryption exit semantics |

Not touched: `testing/run-gate.sh` (its `SELFTEST PASSED: [1-9][0-9]*/[1-9][0-9]*`
regex already matches `8/8`), `.orchestrator/project.yaml`.

## Interfaces added or changed

```python
# Fat.__init__ — replace the cluster-count guess at lines 158-160.
# FAT32 is a STRUCTURAL fact in the BPB, not a function of cluster count:
# only FAT32 has BPB_FATSz16 == 0 and BPB_RootEntCnt == 0.
is_fat32 = (fat_size_16 == 0 and root_entries == 0)
if is_fat32:
    self.bits = 32
elif fat_size_16 == 0 or root_entries == 0:
    # Contradictory BPB: refuse rather than guess. "Could not determine"
    # must not be returned as a verdict.
    raise ValueError("BPB contradicts itself about FAT width "
                     f"(FATSz16={fat_size_16}, RootEntCnt={root_entries})")
else:
    self.bits = 12 if clusters < 4085 else 16   # correct for FAT12/16 only
```

```python
# Verdict split. Replace the single module-level `failures` list.
boot_failures: list[str]        # MBR/GPT/ESP/bootloader/LUKS2-root
policy_failures: list[str]      # encryption policy only

def bad(msg): ...               # unchanged: boot failure
def unencrypted(msg): ...       # new: appends to policy_failures, prints ✗

def inspect(fh, bootloader_id) -> int   # signature unchanged, codes widen

# _build_esp_image gains a formatter selector
def _build_esp_image(path, with_bootloader, branded_only=False,
                     fat32_small_clusters=False): ...

# _make_disk must be able to build an HONEST unencrypted disk
def _make_disk(path, esp_payload, root_is_luks1, luks_as_esp=False,
               root_type_guid=LINUX_LUKS_GUID): ...
```

Exit codes (`inspect` and the CLI), docstring line 32 updated to match:

| Code | Meaning |
|---|---|
| 0 | bootable **and** encrypted |
| 1 | NOT bootable |
| 2 | setup error (unchanged) |
| **3** | **bootable but NOT encrypted** — new; a true answer to each question |

`2` is already "setup error", so `3` is the free code. `selftest()` itself still
returns only 0/1/2, so `run-gate.sh`'s `case` needs no change.

Verdict block prints **two lines, never one standing for both**:

```
BOOTABLE: ESP carries a bootloader
ENCRYPTED: root is LUKS1 — GRUB can read it
```
```
BOOTABLE: ESP carries a bootloader
NOT ENCRYPTED: no LUKS container found (violates NubiferOS policy, but this
               disk does boot)
```

Classification decision, stated so it is not re-litigated silently:
- **no LUKS at all → `policy_failures`.** An unencrypted disk boots fine;
  calling it NOT BOOTABLE is the wrong answer to the question the tool's own
  docstring says it answers.
- **LUKS2 root → stays `boot_failures`.** GRUB cannot read LUKS2, so with
  `/boot` inside it the disk genuinely does not boot. Not a policy nicety.

## Order of work

1. **Add the two selftest cases first, against unmodified logic** — they must be
   genuinely red at `verify_red`. Confirm each fails for the *right reason*
   (read the output, don't just trust the exit code):
   - `a FAT32 ESP with few clusters is BOOTABLE` → expect 0. Build the ESP with
     `mkfs.fat -F 32 -s 8` (128 MiB / 4 KiB clusters ≈ 32768 < 65525), then the
     usual `mmd`/`mcopy`. Pre-fix it misreads as FAT16, the root-dir walk finds
     nothing, and the verdict is NOT BOOTABLE (1).
   - `a bootable but unencrypted disk is BOOTABLE, not NOT BOOTABLE` → expect 3.
     Needs `root_is_luks1=None` **and** `root_type_guid=LINUX_FS_GUID`; the
     existing helper stamps `LINUX_LUKS_GUID` unconditionally, which would be a
     dishonest fixture. Pre-fix this returns 1.
2. **Fix `Fat.__init__`** (BPB inference). Case 1 goes green.
3. **Split the verdict** (`boot_failures` / `policy_failures`, two verdict lines,
   exit 3) and relabel the existing case 1 to assert both axes explicitly. Case 2
   goes green.
4. **Prerequisites and CI**, before claiming green. `selftest()` currently only
   checks `shutil.which("mformat")` and returns 2. Extend it to also require the
   FAT32 formatter, resolving it as
   `shutil.which("mkfs.fat") or "/usr/sbin/mkfs.fat"` — it lives in `/usr/sbin`,
   which is not on every non-root `PATH`. Absent ⇒ **return 2**, never skip the
   case: a silently dropped case is this task's defect. Then add `dosfstools` to
   the selftest step in `component-tests.yml`.
   *Alternative worth one experiment:* if `mformat -F -c 8` demonstrably writes a
   FAT32 BPB with < 65525 clusters, use it and skip both the new dependency and
   the CI edit. task.md names `mkfs.fat -F32 -s 8`, so that is the default; a
   hook here blocked me from probing `mformat -c 8`, so **verify, don't assume**.
5. **Prove each touched check can fail**, per definition of done — mutate a
   **copy**, confirm non-zero, restore:
   - revert `bits` to the cluster-count guess → FAT32 case red;
   - move "no LUKS" back into `boot_failures` → unencrypted case red (expected 3,
     got 1);
   - confirm the other six cases still discriminate (don't let a refactor quietly
     neuter them).
6. **`bash testing/run-gate.sh`** → expect `SELFTEST PASSED: 8/8` and `GATE: PASS`.
7. **Document**: `docs/KNOWN_ISSUES.md` — items 1–4 with evidence, plus exit 3.

## Will NOT do

- **Items 1–4.** task.md: "Nothing below is work for a `code` run." No edits to
  `testing/test-install-bootloader.sh` (assertion-3 grep, `read_opts` empty-array
  guard), `configs/security/security-monitor.sh` (the wrong comment),
  `tests/security/*`, `testing/verify-iso-contents.sh` (`CHECKED` guard),
  `build-iso.yml` (`VULN_*`), or `scripts/security/` wrappers — even where the
  fix is one line. They get recorded, not fixed.
- **Widening the gate.** Considered and rejected in task.md and at the top of
  `run-gate.sh`; adding `tests/security/*.sh` would add more checks that cannot
  fail.
- **`packaging/`** or anything triggering `publish-packages.yml` — pushing
  `components/**`, `scripts/**`, `configs/**`, `packaging/**` ships `-build.<run>`
  packages to installed machines via the six-hourly updater.
- **Anything needing the GPG passphrase or org GitHub secrets** — unavailable here.
- **Wiring `build/setup-calamares-minimal.sh` into any workflow** — a CI guard
  (`component-tests.yml`, "No config-clobbering scaffolding in CI") enforces this.
- **Weakening or deleting any of the six existing selftest cases**, or adding
  `|| true` / an unguarded `tee` anywhere. The failing cases from step 1 get fixed
  by changing the verifier, never by relaxing the assertion.
- **Mounting, loop devices, or root** in the verifier — it is raw-byte, read-only
  by design, which is why it can be a gate at all.

## Note on CLAUDE.md

`CLAUDE.md` names `.kiro/specs/modern-cloud-auth/` twice (Project State, Current
Focus) as the Phase 2 spec. **That directory does not exist**; `.kiro/specs/`
contains only `custom-linux-distro`. Nothing in this plan depends on it. Every
other path, command and convention CLAUDE.md names was confirmed present.
