# Task: move the base from bookworm (oldstable) to trixie

Pipeline: `code`, then a dispatched ISO build and the full install test. This
one cannot be closed by a green gate alone — it ends with a VM install.

## The evidence

Queried 2026-12-18 against `deb.debian.org/debian/dists/*/Release`:

    base in this repo: bookworm (12.8.0)
    debian stable:     trixie (13.8)
    debian oldstable:  bookworm

`build/download-debian.sh` has been fetching `12.8.0` from `cdimage/archive/`.
The archive path was the tell, and nothing read it — which is why
`testing/check-base-currency.sh` now exists and reports this on every push.

**The package list is not a blocker.** The 32 packages in
`installer/calamares/modules/packages.conf` resolve cleanly on trixie as well
as bookworm (`check-base-currency.sh --check-migration`, verified). This is the
single biggest unknown and it came back green.

**Trixie removes a dependency rather than adding one.** Verified in
`debian:trixie`:

| package | bookworm (ours) | trixie |
|---|---|---|
| calamares | 3.3.8 *via bookworm-backports* | **3.3.14 in main** |
| python3 | 3.11 | 3.13.5 |
| cryptsetup | 2.6.x | 2.7.5 |
| grub-efi-amd64 | 2.06 | 2.12-9+deb13u4 |

`build/install-calamares.sh` exists largely to add `bookworm-backports` for a
Calamares new enough to work. On trixie that apt-source stanza can go away, and
with it a class of "backports moved under us" failure.

## Why it matters

Oldstable security updates come from the Debian LTS team, not Debian Security:
narrower package coverage, narrower architecture coverage, volunteer-paced. For
a distro whose entire pitch is security posture, shipping on the suite with the
thinner security guarantee is the wrong side of our own argument.

GRUB 2.06 → 2.12 also matters here specifically. This project has already lost
five months to a GRUB option (`efi_uga`) that a newer GRUB had removed.

## Scope

- `build/config.sh` `BASE_CODENAME`, `build/download-debian.sh`
  `DEBIAN_VERSION` (and the `cdimage/archive/` vs `cdimage/release/` path — a
  current release is NOT under archive/)
- `build/install-calamares.sh` — drop the backports stanza; take Calamares from
  main. Re-check `installer/calamares/` configs against 3.3.14; the `args`-key
  trap was a 3.3.x behaviour change and there may be others.
- The three `python-version: "3.11"` pins in `.github/workflows/` —
  `component-tests.yml` (x2) and `security-scan.yml`. `check-base-currency.sh`
  FAILS the build when the base moves and these do not follow, so this is
  enforced, not remembered.
- 42 hardcoded `bookworm` references across 23 tracked files. Most are docs and
  apt sources; `docker/Dockerfile`, `build/publish-repo.sh`,
  `packaging/nubifer-core/DEBIAN/postinst`, `configs/system/kernel-switch.sh`
  and `components/security-dashboard/nubifer-dashboard` are the ones that
  change behaviour. Prefer sourcing `BASE_CODENAME` over substituting a new
  literal — a literal is how this drifted unnoticed in the first place.
- Python 3.11 → 3.13: check the components for anything removed in 3.12/3.13
  (`distutils` is gone; `imp`, `asyncore` are gone).

## Out of scope

- LUKS2. Trixie's GRUB 2.12 still wants PBKDF2, so the LUKS1 decision stands on
  its own evidence and should not be relitigated inside a base migration.
- Shipping it. The migration lands on a branch and produces an ISO; whether
  that becomes a release is Jesse's call.

## Done when

1. `testing/check-base-currency.sh` reports trixie as current with no warning,
   and every pin matches 3.13.
2. The package list resolves on trixie — already true, keep it true.
3. A dispatched ISO build passes Test ISO.
4. `testing/test-iso-install.sh` passes end to end, or a manual VM install
   reaches a booted desktop. A base migration that is only proven by unit tests
   is exactly the gap that shipped an un-installable 0.1.7.
