# Task: ISOs are signed with the credentials key, not the release key

Pipeline: `code` for the workflow changes. The key handling itself needs Jesse —
see Out of scope.

## The evidence

The 2026-12-18 build (`5b760e7`) was downloaded from staging and its detached
signature verified locally:

    gpg --verify NubiferOS-0.1.7-20261218-5b760e7-amd64.iso.asc <iso>
    gpg:                using RSA key 89AEA1F95827A1F1CE72D0D43F42F87F51BF0103
    gpg: Good signature from "Jesse Toporowski (NubiferOS credentials)
                              <jessetoporowski@gmail.com>" [ultimate]

That is key `3F42F87F51BF0103`. This machine's keyring also holds
`5C879DC2AE30ACB7` — **"NubiferOS Release Signing (ISO signing key - January
2026)"**, valid to 2028-01-30 — which exists expressly for this and is not the
one being used. So `secrets.GPG_PRIVATE_KEY` holds the credentials key.

## Why it matters

**Two trust domains collapsed into one key.** `3F42F87F51BF0103` is titled
"NubiferOS credentials" and is the key for the `pass` store. It now also asserts
ISO authenticity to the public. Rotate or lose it and both the credential store
and every published release signature are affected at once, and a compromise of
either path compromises the other.

**It hides itself.** `build-iso.yml` exports the public half of whatever key
signed, as `nubiferos-signing-key.pub`, and uploads it alongside the ISO. A user
following the release body's `gpg --verify` instruction therefore gets "Good
signature" regardless of which key was used. Nothing in the pipeline compares the
signer against an expected identity, so this was invisible until someone read the
fingerprint.

**A likely cause worth confirming, not assuming.** `gpg-agent keyinfo --list`
reports protection `C` (no passphrase) for the release key's keygrip and `P`
(passphrase-protected) for the credentials key. `build-iso.yml` passes both
`GPG_PRIVATE_KEY` and `GPG_PASSPHRASE`, which fits a passphrase-protected key
having been loaded. That is circumstantial; check it rather than repeat it.

**And the step cannot fail.** `build-iso.yml:199` is `continue-on-error: true`,
and line ~212 is `echo "$GPG_PRIVATE_KEY" | gpg --batch --import 2>&1 || exit 0`
— a failed import exits 0 inside an already-non-failing step. So an unsigned ISO
ships with a green build, while `release.yml` still tells users to verify. It
happened to work this time (the `.asc` is present and good); nothing guarantees
the next one.

## Scope

### 1. Decide which identity signs releases

A one-line decision that everything else follows from: the dedicated release key,
or the credentials key. The dedicated key is the obvious answer — that is what it
was made for — but switching signer identity has a published-key consequence
(item 4), so it is a decision, not a cleanup.

### 2. Make the signing step unable to lie

Independent of which key wins:

- Drop `continue-on-error: true` from the Sign ISO step, or keep it and make the
  release summary stop claiming the ISO was signed when it was not — the same
  defect this repo already fixed for the website dispatch.
- Replace `gpg --import ... || exit 0` with a real failure path.
- Add an assertion AFTER signing: verify the `.asc` against the ISO and check the
  signer's fingerprint equals an expected value held in the workflow (or a repo
  file). A signature from the wrong key must fail the build. This is the check
  whose absence let the mismatch run unnoticed, so it is the part that must not
  be skipped.

### 3. Verify, do not assume, what the secret contains

`secrets.GPG_PRIVATE_KEY` cannot be read back. Infer it from a build instead: the
fingerprint assertion in item 2 will state it on the next run. Do not edit the
secret before that run confirms what is there, or the evidence is destroyed.

### 4. Handle the published key if the identity changes

`nubiferos-signing-key.pub` is already in staging and in prior GitHub releases,
and users may have imported it. If releases start being signed by
`5C879DC2AE30ACB7`, old instructions verify old ISOs and new instructions verify
new ones. Decide whether to publish both, sign the new key with the old one, or
document the transition in the release body — and make sure
`docs/GPG_KEY_SETUP.md` matches whatever is chosen.

## How to run the tests here — use this exact command

    bash testing/run-gate.sh      # must stay GATE: PASS

The signing path itself is only exercised by a real build:

    gh workflow run "Build NubiferOS ISO"   # ~21 min
    # then, against the staging artifacts:
    gpg --verify <iso>.asc <iso>            # read the "using RSA key" line

## Definition of done

- A build signed with the wrong key FAILS, demonstrated — not argued. The
  cheapest demonstration is to point the fingerprint assertion at the other key
  and show the step go red.
- The signer of the current release line is stated somewhere a user reads, and
  matches reality.
- `bash testing/run-gate.sh` reports `GATE: PASS`.

## Out of scope

- Loading or rotating `GPG_PRIVATE_KEY`/`GPG_PASSPHRASE`. Those are org-level
  secrets, unreadable from here, and the release key's passphrase is not on this
  machine. Anything requiring them is Jesse's to do.
- Giving `5C879DC2AE30ACB7` a passphrase. It currently has none, which is its own
  finding (a signing key usable by anyone with filesystem access), but doing it
  requires the keyring interactively.
- The website dispatch defects — `release-01-iso-to-website.md`.
- Re-signing historical releases.
