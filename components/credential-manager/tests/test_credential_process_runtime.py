#!/usr/bin/env python3
"""
Runtime tests for the AWS credential_process path (spec task 4.2).

The existing suite proves the GENERATED config names the helper
(test_modern_auth.py asserts the `credential_process = ...` line). Nothing
proved the helper, when AWS actually invokes it, emits credentials AWS can
use. That was the open half of task 4.2 in
.kiro/specs/modern-cloud-auth/tasks.md: "the credential_process/STS runtime
path itself was not re-tested".

These tests execute the real `nubifer-aws-credential-helper` as a subprocess
and assert the credential_process contract:

    success -> JSON on stdout, exit 0
    failure -> {"Version":1,"Code":"CredentialRetrievalError",...} on stderr,
               exit 1

The helper reads secrets by shelling out to `pass`, so a stub `pass` on PATH
exercises the genuine code path with no GPG keyring, no pass store and no AWS
account. HOME is redirected to a temp dir so nothing touches the developer's
real config or token cache.

Credential values here are obviously-fake strings, deliberately not in AWS
credential format, so no secret scanner mistakes them for real keys.
"""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

COMPONENT_DIR = Path(__file__).resolve().parent.parent
HELPER = COMPONENT_DIR / "nubifer-aws-credential-helper"

# Deliberately NOT in AWS credential format.
#
# These were AWS's own published documentation placeholders. They are not live
# credentials and never were — but they match the AWS access-key shape exactly,
# so secret scanners flag them, and GitGuardian did on the commit that
# introduced this file. A scanner cannot tell a famous fake from a real key,
# and an alert that has to be explained away every time trains people to
# dismiss alerts. (The literal values are deliberately not repeated here: a
# comment naming them would trip the same scanners it is explaining.)
#
# The helper only passes these strings through `pass` and back out as JSON, so
# the format is irrelevant to what is being tested. Values that cannot be
# mistaken for credentials cost nothing and keep the signal clean.
EXAMPLE_KEY_ID = "test-access-key-id-not-a-real-key"
EXAMPLE_SECRET = "test-secret-access-key-not-a-real-secret"
EXAMPLE_TOKEN = "test-session-token-not-a-real-token"
OTHER_KEY_ID = "other-workspace-access-key-id"
OTHER_SECRET = "other-workspace-secret-access-key"


class CredentialProcessRuntimeTest(unittest.TestCase):
    """Execute the helper the way the AWS CLI does."""

    def setUp(self):
        self.assertTrue(HELPER.is_file(), f"helper not found: {HELPER}")
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

        self.bindir = self.tmp / "bin"
        self.bindir.mkdir()
        self.secrets_file = self.tmp / "secrets.json"

    def _install_pass_stub(self, secrets):
        """Put a fake `pass` on PATH that answers from a JSON mapping.

        Keys are pass paths such as
        nubifer/<workspace>/cloud/aws/<name>/access-key-id. A path that is
        absent exits non-zero, exactly as `pass show` does for a missing
        entry, so the helper's real error handling runs.
        """
        self.secrets_file.write_text(json.dumps(secrets))
        stub = self.bindir / "pass"
        stub.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            "secrets = json.load(open(os.environ['STUB_PASS_SECRETS']))\n"
            "# `pass show <path>` is the only form the helper uses.\n"
            "if len(sys.argv) < 3 or sys.argv[1] != 'show':\n"
            "    sys.exit(2)\n"
            "value = secrets.get(sys.argv[2])\n"
            "if value is None:\n"
            "    print('Error: not in the password store.', file=sys.stderr)\n"
            "    sys.exit(1)\n"
            "print(value)\n"
        )
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def _run_helper(self, args=(), workspace="testws", cred_env=None):
        env = dict(os.environ)
        # A temp HOME keeps the real token cache and workspace config out of
        # reach; otherwise token mode could read developer state.
        env["HOME"] = str(self.tmp)
        env["PATH"] = f"{self.bindir}:{env.get('PATH', '')}"
        env["STUB_PASS_SECRETS"] = str(self.secrets_file)
        env["NUBIFER_WORKSPACE"] = workspace
        env.pop("NUBIFER_AWS_CREDENTIAL", None)
        if cred_env is not None:
            env["NUBIFER_AWS_CREDENTIAL"] = cred_env
        return subprocess.run(
            [sys.executable, str(HELPER), *args],
            capture_output=True, text=True, env=env, timeout=30,
        )

    @staticmethod
    def _base(workspace, cred_name):
        return f"nubifer/{workspace}/cloud/aws/{cred_name}"

    def _stub_for(self, workspace, cred_name, token=None, extra=None):
        base = self._base(workspace, cred_name)
        secrets = {
            f"{base}/access-key-id": EXAMPLE_KEY_ID,
            f"{base}/secret-access-key": EXAMPLE_SECRET,
        }
        if token is not None:
            secrets[f"{base}/session-token"] = token
        if extra:
            secrets.update(extra)
        self._install_pass_stub(secrets)

    # ---- the contract AWS relies on ---------------------------------------

    def test_static_credentials_emit_valid_credential_process_json(self):
        self._stub_for("testws", "default")

        result = self._run_helper()

        self.assertEqual(result.returncode, 0, f"stderr: {result.stderr}")
        payload = json.loads(result.stdout)
        # Version must be the integer 1; the AWS CLI rejects other values.
        self.assertEqual(payload["Version"], 1)
        self.assertEqual(payload["AccessKeyId"], EXAMPLE_KEY_ID)
        self.assertEqual(payload["SecretAccessKey"], EXAMPLE_SECRET)
        # No stored session token means the key must be absent, not empty —
        # an empty SessionToken makes the AWS CLI sign requests that fail.
        self.assertNotIn("SessionToken", payload)

    def test_session_token_included_when_stored(self):
        self._stub_for("testws", "default", token=EXAMPLE_TOKEN)

        result = self._run_helper()

        self.assertEqual(result.returncode, 0, f"stderr: {result.stderr}")
        self.assertEqual(json.loads(result.stdout)["SessionToken"], EXAMPLE_TOKEN)

    def test_missing_credentials_fail_loudly_and_emit_nothing_on_stdout(self):
        self._install_pass_stub({})

        result = self._run_helper()

        self.assertEqual(result.returncode, 1)
        # Anything on stdout risks the AWS CLI parsing a partial credential set.
        self.assertEqual(result.stdout.strip(), "")
        error = json.loads(result.stderr.strip().splitlines()[-1])
        self.assertEqual(error["Code"], "CredentialRetrievalError")

    def test_secret_without_access_key_is_not_a_partial_success(self):
        """Half a credential pair must fail, never emit an incomplete set."""
        base = self._base("testws", "default")
        self._install_pass_stub({f"{base}/secret-access-key": EXAMPLE_SECRET})

        result = self._run_helper()

        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.strip(), "")

    # ---- workspace scoping, the core Phase 2 guarantee --------------------

    def test_credentials_are_read_from_the_active_workspace_path(self):
        """Workspace scoping must hold at runtime, not just in config."""
        theirs = self._base("beta", "default")
        self._stub_for("alpha", "default", extra={
            f"{theirs}/access-key-id": OTHER_KEY_ID,
            f"{theirs}/secret-access-key": OTHER_SECRET,
        })

        result = self._run_helper(workspace="alpha")

        self.assertEqual(result.returncode, 0, f"stderr: {result.stderr}")
        self.assertEqual(json.loads(result.stdout)["AccessKeyId"], EXAMPLE_KEY_ID)

    def test_other_workspaces_credentials_are_not_reachable(self):
        """Only beta has credentials; a run scoped to alpha must still fail."""
        self._stub_for("beta", "default")

        result = self._run_helper(workspace="alpha")

        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.strip(), "")

    # ---- credential selection ---------------------------------------------

    def test_credential_name_from_argv(self):
        self._stub_for("testws", "prod")

        result = self._run_helper(args=("prod",))

        self.assertEqual(result.returncode, 0, f"stderr: {result.stderr}")
        self.assertEqual(json.loads(result.stdout)["AccessKeyId"], EXAMPLE_KEY_ID)

    def test_argv_credential_name_wins_over_environment(self):
        env_base = self._base("testws", "staging")
        self._stub_for("testws", "prod", extra={
            f"{env_base}/access-key-id": OTHER_KEY_ID,
            f"{env_base}/secret-access-key": OTHER_SECRET,
        })

        result = self._run_helper(args=("prod",), cred_env="staging")

        self.assertEqual(result.returncode, 0, f"stderr: {result.stderr}")
        self.assertEqual(json.loads(result.stdout)["AccessKeyId"], EXAMPLE_KEY_ID)

    # ---- STS fallback ------------------------------------------------------

    def test_falls_back_to_static_when_token_mode_is_not_enabled(self):
        """With no token config, the STS path must yield to static silently.

        This is the documented precedence from task 4.1. A regression here
        would break every static-credential workspace, so it is asserted at
        runtime rather than inferred from the generated config.
        """
        self._stub_for("testws", "default")

        result = self._run_helper()

        self.assertEqual(result.returncode, 0, f"stderr: {result.stderr}")
        payload = json.loads(result.stdout)
        self.assertEqual(payload["AccessKeyId"], EXAMPLE_KEY_ID)
        # Static mode must not invent a session token.
        self.assertNotIn("SessionToken", payload)

    def test_no_secret_material_reaches_stderr_on_success(self):
        """Diagnostics must never leak the secret they just handled."""
        self._stub_for("testws", "default")

        result = self._run_helper()

        self.assertEqual(result.returncode, 0)
        self.assertNotIn(EXAMPLE_SECRET, result.stderr)


if __name__ == "__main__":
    unittest.main()
