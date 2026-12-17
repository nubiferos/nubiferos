"""Tests for the `creds` (alias `c`) subcommand.

Covers spec properties 5.3 (no credentials in env vars), 5.4 (credentials
bound to workspace path), and 5.5 (no credentials in error messages), plus
the exit-code passthrough contract and the FileNotFoundError fallback in
`_run_creds_script`.

No real `nubifer-creds` process is ever spawned: every test patches
`nubifer_cli.cmd.creds.subprocess.run` with `FakeCredsBackend`, which
interprets argv against an in-memory dict and never touches pass/GPG or any
real credential state.

Two tests below (`test_show_is_not_a_real_backend_subcommand` and
`test_remove_dash_y_rejected_by_backend_today`) are characterisations of a
known wrapper/backend argv mismatch, not endorsements of correct behaviour,
mirroring test_workspace.py's `test_list_dash_p_rejected_by_backend_today`.
See the backend's argparse surface at
components/credential-manager/nubifer-creds:953 (`get`, not `show`) and
:959-961 (`remove` declares only `path`, no `-y`/`--yes`).
"""

import os
import string
import subprocess
from unittest.mock import patch

import pytest
from hypothesis import given, assume, strategies as st, settings
from typer.main import get_command
from typer.testing import CliRunner

from nubifer_cli.cmd import creds


# --- Strategies -------------------------------------------------------


def secret_values() -> st.SearchStrategy[str]:
    """Secret-SHAPED strings, each long and distinctive enough that a
    substring search for it cannot match by chance.

    Mirrors the four patterns lib/common.py:safe_error() redacts:
      - AWS access key ids:  "AKIA" + 16 upper-alnum
      - AWS secret keys:     40 chars of [A-Za-z0-9/+=]
      - bearer/API tokens:   32-64 chars of [A-Za-z0-9_-]
      - GUID-shaped client secrets
    """
    upper_alnum = string.ascii_uppercase + string.digits
    aws_access_key = st.builds(
        lambda tail: "AKIA" + tail,
        st.text(alphabet=upper_alnum, min_size=16, max_size=16),
    )
    aws_secret_key = st.text(
        alphabet=string.ascii_letters + string.digits + "/+=", min_size=40, max_size=40
    )
    bearer_token = st.text(
        alphabet=string.ascii_letters + string.digits + "_-", min_size=32, max_size=64
    )
    hexd = "0123456789abcdef"

    def _guid(a, b, c, d, e):
        return f"{a}-{b}-{c}-{d}-{e}"

    guid = st.builds(
        _guid,
        st.text(alphabet=hexd, min_size=8, max_size=8),
        st.text(alphabet=hexd, min_size=4, max_size=4),
        st.text(alphabet=hexd, min_size=4, max_size=4),
        st.text(alphabet=hexd, min_size=4, max_size=4),
        st.text(alphabet=hexd, min_size=12, max_size=12),
    )
    return st.one_of(aws_access_key, aws_secret_key, bearer_token, guid)


def _id_like() -> st.SearchStrategy[str]:
    """Non-empty, no leading '-': a generated "-x" is parsed as an option by
    click AND by the backend's argparse, so such a case would test the
    option parser rather than the wrapper. Same real domain constraint
    test_workspace.py:31-43 documents for workspace names.
    """
    alphabet = string.ascii_letters + string.digits + "_-"
    first = st.sampled_from(string.ascii_letters + string.digits)
    rest = st.text(alphabet=alphabet, min_size=0, max_size=12)
    return st.builds(lambda a, b: a + b, first, rest)


def workspace_ids() -> st.SearchStrategy[str]:
    return _id_like()


def credential_names() -> st.SearchStrategy[str]:
    return _id_like()


# --- Fake backend -------------------------------------------------------


class FakeCredsBackend:
    """Stands in for the nubifer-creds process. Never spawns anything."""

    def __init__(self, returncode: int = 0) -> None:
        self.returncode = returncode
        self.calls: list[list[str]] = []
        self.call_kwargs: list[dict] = []
        self.store: dict[str, dict[str, str]] = {}
        self.env_seen: list[dict[str, str]] = []
        self.resolved_prefixes: list[str] = []
        self._raise = None

    def put(self, workspace: str, name: str, secret: str) -> None:
        self.store.setdefault(f"nubifer/{workspace}", {})[name] = secret

    def raise_file_not_found(self) -> None:
        self._raise = FileNotFoundError

    def __call__(
        self, argv: list[str], *, check: bool = False, **kwargs
    ) -> subprocess.CompletedProcess:
        self.calls.append(list(argv))
        self.call_kwargs.append({"check": check, **kwargs})
        # No env= means the real child inherits os.environ; record what the
        # child would actually see, not merely whether env= was passed.
        self.env_seen.append(dict(kwargs.get("env", os.environ)))

        # Mirror nubifer-creds:32,42: workspace = -w value, else
        # NUBIFER_WORKSPACE_ID, else "default". Lookups read only that one
        # prefix.
        if "-w" in argv:
            workspace = argv[argv.index("-w") + 1]
        else:
            workspace = os.environ.get("NUBIFER_WORKSPACE_ID", "default")
        prefix = f"nubifer/{workspace}"
        self.resolved_prefixes.append(prefix)

        if self._raise is not None:
            raise self._raise()

        if self.returncode != 0:
            # Forced-rc mode for exit-code mapping tests: don't bother
            # modelling command semantics, just report the forced code.
            return subprocess.CompletedProcess(argv, self.returncode)

        return subprocess.CompletedProcess(argv, 0)


def invoke(args: list[str], backend: FakeCredsBackend):
    """Run the creds sub-app under CliRunner with subprocess.run patched."""
    runner = CliRunner()
    with patch.object(creds.subprocess, "run", side_effect=backend):
        return runner.invoke(creds.app, args)


# --- Step 1: harness proof -----------------------------------------------


def test_list_emits_exact_argv():
    """`list` (no -t) delegates with exactly ["nubifer-creds", "list"]."""
    backend = FakeCredsBackend()
    result = invoke(["list"], backend)
    assert backend.calls == [["nubifer-creds", "list"]]
    assert result.exit_code == 0


# --- Step 2: exit-code mapping + call-kwarg capture (creds.py:17,18,22) --


@pytest.mark.parametrize("rc", [0, 1, 2])
def test_exit_code_passes_through_backend_returncode(rc):
    """The wrapper's exit code is exactly the backend's returncode."""
    backend = FakeCredsBackend(returncode=rc)
    result = invoke(["list"], backend)
    assert result.exit_code == rc


def test_run_creds_script_passes_only_check_false():
    """subprocess.run is invoked with no kwargs beyond check=False.

    Pins creds.py:18-21: `subprocess.run(["nubifer-creds"] + args,
    check=False)` — no env=, no capture_output, nothing else.
    """
    backend = FakeCredsBackend()
    invoke(["list"], backend)
    assert backend.call_kwargs == [{"check": False}]


# --- Step 3: Spec 5.3 -- no credentials in env vars or argv ---------------


class TestNoCredentialsInEnv:
    """
    # Spec 5.3: no credentials in environment variables
    Invoking any creds subcommand must never expose a secret through the
    environment the child process would see, through argv (world-readable
    via /proc/<pid>/cmdline), or by mutating the CLI's own os.environ.
    """

    @given(secret=secret_values(), decoy_key=_id_like())
    @settings(max_examples=25)
    def test_no_secret_leaks_via_env_argv_or_self_mutation(self, secret, decoy_key):
        backend = FakeCredsBackend()
        backend.put("default", "profile", secret)
        decoy_env = {decoy_key: "not-a-secret-value"}

        before = dict(os.environ)
        with patch.dict(os.environ, decoy_env, clear=False):
            result = invoke(["list"], backend)
            # No value the child would see equals or contains the secret.
            assert all(
                secret not in value for value in backend.env_seen[-1].values()
            )
            # argv is the same leak class as env (readable via /proc).
            assert all(secret not in arg for arg in backend.calls[-1])
            assert secret not in result.output
        after = dict(os.environ)
        # The wrapper must not poison its own environment either --
        # snapshot-compare the whole mapping, not a key count.
        assert before == after

    def test_add_list_remove_show_expose_no_secret_bearing_options(self):
        """Structural proof, not a behavioural sample.

        creds.py's `add` exposes NO --access-key-id / --secret-access-key /
        --client-secret / --token options, though the real backend declares
        all four (nubifer-creds:927-945). The wrapper therefore has no
        surface through which a secret can reach argv or the env at all.
        Enumerate the registered parameter names/flags of every creds.app
        command and assert none matches a secret-bearing option name, so a
        future regression that adds one is caught here.
        """
        forbidden_flags = {
            "--access-key-id",
            "--secret-access-key",
            "--client-secret",
            "--token",
            "--key-file",
        }
        forbidden_names = {
            "access_key_id",
            "secret_access_key",
            "client_secret",
            "token",
            "key_file",
        }
        click_group = get_command(creds.app)
        assert set(click_group.commands.keys()) == {"add", "list", "remove", "show"}
        for cmd in click_group.commands.values():
            for param in cmd.params:
                assert param.name not in forbidden_names
                assert not (set(getattr(param, "opts", [])) & forbidden_flags)


# --- Step 4: Spec 5.4 -- credentials bound to workspace path --------------


class TestCredentialsBoundToWorkspace:
    """
    # Spec 5.4: credentials bound to workspace path
    A credential operation scoped to workspace A must never surface a
    credential that lives under workspace B, whether scope comes from -w
    or from NUBIFER_WORKSPACE_ID. creds.py never calls
    lib.common.get_current_workspace_id (unused by every src/ module) and
    imports only subprocess/sys/typer, so scoping is entirely the backend's;
    what these tests prove is that the wrapper forwards that scope
    faithfully and never substitutes another.
    """

    @given(
        workspace_a=workspace_ids(),
        workspace_b=workspace_ids(),
        name=credential_names(),
        secret_a=secret_values(),
        secret_b=secret_values(),
    )
    @settings(max_examples=25)
    def test_dash_w_scopes_to_the_named_workspace_only(
        self, workspace_a, workspace_b, name, secret_a, secret_b
    ):
        assume(workspace_a != workspace_b)
        assume(secret_a != secret_b)
        backend = FakeCredsBackend()
        backend.put(workspace_a, name, secret_a)
        backend.put(workspace_b, name, secret_b)

        result = invoke(["add", "-t", "aws", "-n", name, "-w", workspace_a], backend)

        assert result.exit_code == 0
        assert backend.resolved_prefixes[-1] == f"nubifer/{workspace_a}"
        assert secret_b not in result.output
        assert all(secret_b not in v for v in backend.env_seen[-1].values())
        assert all(secret_b not in arg for arg in backend.calls[-1])

    @given(
        workspace_a=workspace_ids(),
        workspace_b=workspace_ids(),
        name=credential_names(),
        secret_a=secret_values(),
        secret_b=secret_values(),
    )
    @settings(max_examples=25)
    def test_env_var_workspace_scopes_when_no_dash_w_given(
        self, workspace_a, workspace_b, name, secret_a, secret_b
    ):
        assume(workspace_a != workspace_b)
        assume(secret_a != secret_b)
        backend = FakeCredsBackend()
        backend.put(workspace_a, name, secret_a)
        backend.put(workspace_b, name, secret_b)

        with patch.dict(os.environ, {"NUBIFER_WORKSPACE_ID": workspace_a}, clear=False):
            result = invoke(["add", "-t", "aws", "-n", name], backend)

        # The wrapper neither injects nor defaults a workspace of its own --
        # no -w token appears in the argv the backend received.
        assert "-w" not in backend.calls[-1]
        assert result.exit_code == 0
        assert backend.resolved_prefixes[-1] == f"nubifer/{workspace_a}"
        assert secret_b not in result.output
        assert all(secret_b not in v for v in backend.env_seen[-1].values())
        assert all(secret_b not in arg for arg in backend.calls[-1])


# --- Step 5: Spec 5.5 -- no credentials in error messages ------------------


class TestNoCredentialsInErrorMessages:
    """
    # Spec 5.5: no credentials in error messages
    Every failure path (nonzero backend exit, FileNotFoundError, a click
    usage error) must never echo a live secret in its output or in
    repr(exception).

    click 8.1.8 defaults to mix_stderr=True, so stderr text lands in
    result.output and touching result.stderr raises (test_workspace.py:
    210-211); assertions here use result.output accordingly.

    creds.py passes no capture_output/stdout/stderr to subprocess.run, so
    the real child writes straight to the terminal and its text never
    enters a Python string the wrapper could re-emit. Step 2's
    call_kwargs == [{"check": False}] pins that absence of redirection,
    which is *why* the backend's own output cannot leak through this
    wrapper -- these tests bound their claim to this layer, deliberately.
    """

    @pytest.mark.parametrize("rc", [1, 2])
    @given(secret=secret_values())
    @settings(max_examples=25)
    def test_nonzero_exit_leaks_no_secret(self, rc, secret):
        backend = FakeCredsBackend(returncode=rc)
        backend.put("default", "profile", secret)
        result = invoke(["list"], backend)
        assert result.exit_code == rc
        assert secret not in result.output
        assert secret not in repr(result.exception)

    @given(secret=secret_values())
    @settings(max_examples=25)
    def test_missing_backend_script_emits_fixed_message_with_no_interpolation(
        self, secret
    ):
        """Covers creds.py:23-25. The message is a fixed literal with no
        interpolated argument at all -- not just "no secret", but no
        credential name and no workspace id either.
        """
        backend = FakeCredsBackend()
        backend.put("default", "myprofile", secret)
        backend.raise_file_not_found()
        result = invoke(["add", "-t", "aws", "-n", "myprofile", "-w", "myworkspace"], backend)
        assert result.exit_code == 1
        assert "✗ nubifer-creds script not found" in result.output
        assert secret not in result.output
        assert "myprofile" not in result.output
        assert "myworkspace" not in result.output
        assert secret not in repr(result.exception)

    @given(secret=secret_values())
    @settings(max_examples=25)
    def test_click_usage_error_leaks_no_secret(self, secret):
        """`add -t <secret>` with the required -n missing: the usage/error
        path must not echo the provided option's value.
        """
        backend = FakeCredsBackend()
        result = invoke(["add", "-t", secret], backend)
        assert result.exit_code != 0
        assert secret not in result.output
        assert secret not in repr(result.exception)
        # The backend must never have been reached: this is click's own
        # usage-error short-circuit before _run_creds_script runs.
        assert backend.calls == []


# --- Step 6: characterisation of two real argv mismatches -----------------


def test_show_is_not_a_real_backend_subcommand():
    """CHARACTERISATION, not an endorsement.

    `show` is the argv creds.py:74 emits today. nubifer-creds:953 declares
    **`get`**, and the dispatcher at :1133 tests `args.command == "get"`.
    No `show` parser exists on the real backend, so this argv is rejected
    there with exit 2 ("invalid choice"). The fake backend here does not
    model that rejection -- it just records argv -- because modelling the
    real failure is a `code` task, not this one. This pins the wrapper's
    current (wrong) argv so a future fix is visible as a diff here, not a
    silent behaviour change.
    """
    backend = FakeCredsBackend()
    result = invoke(["show", "-t", "aws", "-n", "myprofile"], backend)
    assert result.exit_code == 0
    assert backend.calls == [["nubifer-creds", "show", "-t", "aws", "-n", "myprofile"]]


def test_remove_dash_y_rejected_by_backend_today():
    """CHARACTERISATION, not an endorsement.

    `remove <path> -y` is the argv creds.py:62-63 emits today.
    nubifer-creds:959-961 declares only the positional `path` for `remove`,
    with no `-y`/`--yes` at all, so this argv is rejected by the real
    backend with exit 2. As with `show` above, the fake backend does not
    model that rejection; this pins the current (wrong) argv.
    """
    backend = FakeCredsBackend()
    result = invoke(["remove", "cloud/aws/myprofile", "-y"], backend)
    assert result.exit_code == 0
    assert backend.calls == [
        ["nubifer-creds", "remove", "cloud/aws/myprofile", "-y"]
    ]


# --- optional-flag plumbing: the last uncovered branches ------------------
#
# creds.py:40, 51, 62->64 and 76 are the `if <option>:` arms that append an
# optional flag. Each one decides whether a user's intent reaches
# `nubifer-creds` at all. A dropped `-w` sends a credential to the WRONG
# workspace; a dropped `-y` turns an unattended command into one that waits on a
# prompt nobody answers; a dropped `--json` silently gives a machine consumer
# prose. All four fail the same way: exit 0, wrong effect.
#
# Patches _run_creds_script rather than subprocess: the delegation itself is
# covered above, and what is under test here is argv assembly.


def _capture_creds_args():
    calls: list[list[str]] = []
    box = {"rc": 0}

    def fake(args):
        calls.append(list(args))
        return box["rc"]

    return calls, box, fake


class TestOptionalFlagsReachTheScript:
    @pytest.mark.parametrize(
        "argv,expected",
        [
            # add: -w and -y are the two optional arms
            (["add", "-t", "aws", "-n", "p"], ["add", "-t", "aws", "-n", "p"]),
            (["add", "-t", "aws", "-n", "p", "-w", "/ws"],
             ["add", "-t", "aws", "-n", "p", "-w", "/ws"]),
            (["add", "-t", "aws", "-n", "p", "-y"],
             ["add", "-t", "aws", "-n", "p", "-y"]),
            (["add", "-t", "aws", "-n", "p", "-w", "/ws", "-y"],
             ["add", "-t", "aws", "-n", "p", "-w", "/ws", "-y"]),
            # list: optional -t filter
            (["list"], ["list"]),
            (["list", "-t", "aws"], ["list", "-t", "aws"]),
            # show: optional --json
            (["show", "-t", "aws", "-n", "p"], ["show", "-t", "aws", "-n", "p"]),
            (["show", "-t", "aws", "-n", "p", "--json"],
             ["show", "-t", "aws", "-n", "p", "--json"]),
        ],
    )
    def test_argv_is_exactly_this(self, argv, expected):
        calls, _, fake = _capture_creds_args()
        with patch.object(creds, "_run_creds_script", side_effect=fake):
            CliRunner().invoke(creds.app, argv)
        assert calls == [expected]

    @pytest.mark.parametrize("sub", [
        ["add", "-t", "aws", "-n", "p"], ["list"], ["show", "-t", "aws", "-n", "p"],
    ])
    @pytest.mark.parametrize("rc", [0, 1, 2])
    def test_exit_code_passes_through(self, sub, rc):
        calls, box, fake = _capture_creds_args()
        box["rc"] = rc
        with patch.object(creds, "_run_creds_script", side_effect=fake):
            result = CliRunner().invoke(creds.app, sub)
        assert result.exit_code == rc
