# Task: the container image needs a credential nobody ever gave it

Pipeline: none — this needs a decision from Jesse, then one secret.

## The evidence

`build-container` has failed on every release. The error names no cause:

    ERROR: failed to solve: process "/bin/sh -c git clone --branch trunk
    --depth 1 https://github.com/nubiferos/nubiferai.git /src"
    did not complete successfully: exit code: 128

`gh repo view nubiferos/nubiferai` reports **visibility=PRIVATE**. The clone is
unauthenticated, so it 404s and git exits 128. The container workflow passes
`secrets.GITHUB_TOKEN` only to the registry login, and that token is scoped to
this repository — it cannot read another private repo even if it were passed.

## Why it stayed invisible

The release job and build-container are separate jobs. The release went green
and published an ISO while the container job failed beside it, and nothing in
the summary connected "exit code 128" to "that repo is private". A failure
that cannot explain itself gets ignored.

## What has been done

`docker/Dockerfile` now takes a BuildKit secret `gh_token`. Without it the
build fails immediately with the cause stated, instead of a bare 128.
`build-container.yml` passes `secrets.NUBIFERAI_TOKEN`.

## What is left — Jesse's call

One of:

1. **Create a PAT** with read access to `nubiferos/nubiferai` and add it as
   repository secret `NUBIFERAI_TOKEN`. Fine-grained, contents:read, that repo
   only. This keeps the repo private.
2. **Make `nubiferos/nubiferai` public.** It is intended to be a standalone
   add-on, so this may already be the plan. Then drop the secret entirely and
   restore the plain clone.
3. **Drop NubiferAI from the container image** and say so in the image
   description, if the tools image does not actually need it.

Until one is chosen the job keeps failing, but now it fails with a sentence
that says what to do.

## Done when

`build-container` either succeeds, or has been deliberately removed from the
release workflow.
