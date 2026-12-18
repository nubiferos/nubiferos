# Task: make build → validate → publish provable end to end

Pipeline: `code` for the workflow repairs. The validation half runs under
`verify_iso`, which already exists.

## Where the chain stands

**Build and validate are built and sound.**

- `Build NubiferOS ISO` (manual dispatch, or nightly when commits landed in 25h)
  produces the ISO and uploads it to `s3://nubiferos-iso/staging/builds/<commit>/`,
  recording an entry in `staging/builds.json`.
- `Test ISO` boot-tests it under UEFI/OVMF and writes `.status` — `tested` or
  `test-failed`.
- `.orchestrator/pipelines/verify_iso.yaml` declares `iso_contents` then
  `iso_boot` (`requires_green: [iso_contents]`), both gated on
  `requires: ["output/*-amd64.iso"]` so an absent ISO FAILS the stage rather than
  skipping it. Runner: `testing/run-iso-checks.sh`.
- `Release to Production` refuses to release unless the manifest entry for the
  version reports `status: tested` (added 2026-12-13, d4fa256), and no longer
  rewrites every build's status to `tested`.

**Publishing to the website is the weak link, and it misreports.** All three
below are in `.github/workflows/release.yml`:

1. **A failed dispatch reports success.** Lines ~358-365 run `curl -X POST` to
   `api.github.com/repos/nubiferos/website/dispatches` with **no `-f`** and no
   status check, then unconditionally `echo "✓ Website rebuild triggered"`. A
   401 (bad token), 404 (repo/permission) or 422 (bad event_type) all print the
   tick.
2. **A missing token degrades to a warning.** With no `WEBSITE_DISPATCH_TOKEN`
   the step prints `⚠️ No WEBSITE_DISPATCH_TOKEN configured` and the job
   continues. Defensible, but see (3).
3. **The release summary claims it happened regardless.** Line ~385 prints
   `4. ✅ Triggered website rebuild` with no condition — so the release report
   asserts the website was rebuilt even when the token was absent or the POST
   failed. That is "did not happen" rendered as a verdict, which is the same
   defect class this repo has been clearing all week.

Token visibility, checked: `repos/nubiferos/nubiferos/actions/secrets` reports
`total_count: 0`, so it is not a repo secret. Org-level secrets return 403
without `admin:org`, so whether it exists there is **unknown from here** — do not
assume either way, and do not report "not configured" as established.

## Scope

### 1. Make the website dispatch honest

- Capture the HTTP status (`curl -sS -o /tmp/resp -w '%{http_code}'` or `-f`) and
  fail the step on anything other than 204, printing the response body.
- Distinguish three outcomes in the step's own output and in the summary:
  dispatched / no token configured / dispatch failed. Never one tick for all three.
- Make the summary line conditional on the step's actual result rather than
  printing `✅` unconditionally.
- If the token turns out to be absent, decide deliberately whether that should
  fail the release or warn — and say which in the workflow. A release that
  silently does not update the website is a worse outcome than a loud one, but
  this is a policy choice, not a bug fix.

### 2. Verify the dispatch actually lands

**The contract is confirmed — checked 2026-12-17, no work needed here.**
`nubiferos/website/.github/workflows/hugo.yml` declares

    on:
      repository_dispatch:
        types: [new-release]

which matches the `event_type: new-release` that `release.yml` sends. So the
dispatch is not a no-op by contract: if the token is valid and the POST returns
204, the site rebuilds.

That narrows this task to the sender. The remaining unknown is solely whether
`WEBSITE_DISPATCH_TOKEN` exists and is authorised — which cannot be read from
here, and which (1) makes visible instead of guessing at.

A 204 still means GitHub ACCEPTED the dispatch, not that the rebuild succeeded.
After a real release, confirm the run actually appeared:
`gh run list -R nubiferos/website --limit 3`.

CLAUDE.md's Release Procedure step 5 already names the manual fallback —
`gh workflow run hugo.yml -R nubiferos/website` — which suggests this link has
failed before.

### 3. Exercise the chain once, deliberately

Order matters; each step gates the next:

1. `gh workflow run "Build NubiferOS ISO"` — ~21 min.
2. Let `Test ISO` run; confirm `builds.json` shows `status: tested` for that commit.
3. Pull that ISO into `output/` and run the `verify_iso` pipeline against it
   (`nubifer plan verify_iso --check` first — it is free and will refuse if
   `requires` resolves nothing).
4. Only then consider `Release to Production`, which promotes to `prod/`, tags,
   creates the GitHub Release, and dispatches the website.

**Step 4 publishes to the public.** It needs Jesse's explicit go-ahead at that
point, separately from starting this task. Steps 1-3 are safe and reversible.

## How to run the tests here — use this exact command

    bash testing/run-gate.sh          # the gate; must stay GATE: PASS

For the ISO stages:

    nubifer plan verify_iso --check   # free; refuses if no ISO is present
    bash testing/run-iso-checks.sh contents
    bash testing/run-iso-checks.sh boot

Note: `output/` currently holds `NubiferOS-0.1.6-20260719-68638d8-amd64.iso`,
a **stale 0.1.6 release artifact**, while the current tested build is 0.1.7
(`22a6ec8`). Validating the stale one proves nothing about the current tree —
fetch the tested ISO from `staging/builds/<commit>/` first, or the whole exercise
repeats the mistake of testing an artifact nobody is shipping.

## Definition of done

- A dispatch failure, a missing token and a successful dispatch each produce a
  different, accurate line in both the step output and the release summary —
  demonstrated by forcing at least the failure case (a deliberately wrong
  `event_type` or an unauthenticated POST against a scratch repo).
- The receiving workflow's `repository_dispatch` contract is confirmed or
  recorded as mismatched.
- `bash testing/run-gate.sh` reports `GATE: PASS`.
- Whatever could not be exercised from here is recorded in
  `docs/KNOWN_ISSUES.md` with its evidence, not left implied.

## Out of scope

- Editing anything in `nubiferos/website`. Read its workflow; do not change
  another repo from here.
- Running `Release to Production` without explicit go-ahead.
- The GPG signing path. `build-iso.yml`'s Sign ISO step is
  `continue-on-error: true` with `gpg --import ... || exit 0`, and the release
  body still tells users to `gpg --verify`; the signing key on this host also has
  no passphrase. All of that is real, all of it is a separate task.
- `.orchestrator/project.yaml` and `testing/run-gate.sh`.
