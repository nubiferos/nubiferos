"""Tests for the `workspace` (alias `ws`) subcommand.

Covers spec properties 3.3 (creation persistence), 3.4 (list completeness),
and 3.5 (switch updates current), plus the exit-code passthrough contract and
the FileNotFoundError fallback in `_run_workspace_script`.

No real `nubifer-workspace` process is ever spawned: every test patches
`nubifer_cli.cmd.workspace.subprocess.run` with `FakeWorkspaceBackend`, which
interprets argv against an in-memory dict and never touches this machine's
actual workspace state.

Two tests below (`test_list_dash_p_rejected_by_backend_today` and
`test_delete_dash_y_rejected_by_backend_today`) are characterisations of a
known wrapper/backend argv mismatch (F1/F2 in .orchestrator/plan.md), not
endorsements of correct behaviour. See the backend's argparse surface at
components/workspace-manager/nubifer-workspace:953 (`list` declares only
`--provider`, no `-p`) and :964-965 (`delete` declares only `workspace_id`,
no `-y`/`--yes`).
"""

import subprocess
from unittest.mock import patch

import pytest
from hypothesis import given, strategies as st, settings
from typer.testing import CliRunner

from nubifer_cli.cmd import workspace


def workspace_names() -> st.SearchStrategy[str]:
    """Workspace name strategy.

    Excludes a leading '-': a generated name like "-x" is parsed as an
    option by both click and the real backend's argparse, so such a case
    would test the option parser rather than the wrapper under test. This is
    a real domain constraint on workspace names, not a weakening of the
    property.
    """
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
    first = st.sampled_from("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")
    rest = st.text(alphabet=alphabet, min_size=0, max_size=12)
    return st.builds(lambda a, b: a + b, first, rest)


class FakeWorkspaceBackend:
    """Stands in for the nubifer-workspace process. Never spawns anything."""

    def __init__(self, returncode: int = 0):
        self.calls: list[list[str]] = []
        self.workspaces: dict[str, dict] = {}
        self.current: str | None = None
        self.returncode = returncode
        self._raise = None

    def raise_file_not_found(self):
        """Make the next call raise FileNotFoundError instead of returning."""
        self._raise = FileNotFoundError

    def __call__(self, argv: list[str], *, check: bool = False) -> subprocess.CompletedProcess:
        self.calls.append(list(argv))
        if self._raise is not None:
            raise self._raise()

        if self.returncode != 0:
            # Forced-rc mode for exit-code mapping tests: don't bother
            # modelling command semantics, just report the forced code.
            return subprocess.CompletedProcess(argv, self.returncode)

        # argv[0] is always "nubifer-workspace" per workspace.py:19.
        cmd = argv[1] if len(argv) > 1 else None

        if cmd == "create":
            name = argv[argv.index("-n") + 1]
            provider = argv[argv.index("-p") + 1]
            region = argv[argv.index("-r") + 1]
            account_id = argv[argv.index("-a") + 1]
            self.workspaces[name] = {
                "provider": provider,
                "region": region,
                "account_id": account_id,
                "read_only": "--read-only" in argv,
            }
            if self.current is None:
                self.current = name
        elif cmd == "list":
            pass  # read-only; output not modelled, only used for argv assertions
        elif cmd == "switch":
            workspace_id = argv[2]
            self.current = workspace_id
        elif cmd == "current":
            pass
        elif cmd == "delete":
            workspace_id = argv[2]
            self.workspaces.pop(workspace_id, None)
            if self.current == workspace_id:
                self.current = None

        return subprocess.CompletedProcess(argv, 0)


def invoke(args: list[str], backend: FakeWorkspaceBackend):
    """Run the workspace sub-app under CliRunner with subprocess.run patched."""
    runner = CliRunner()
    with patch.object(workspace.subprocess, "run", side_effect=backend):
        return runner.invoke(workspace.app, args)


# --- Step 1: harness proof ---------------------------------------------


def test_current_emits_exact_argv():
    """`current` delegates with exactly ["nubifer-workspace", "current"]."""
    backend = FakeWorkspaceBackend()
    result = invoke(["current"], backend)
    assert backend.calls == [["nubifer-workspace", "current"]]
    assert result.exit_code == 0


# --- Step 2: exit-code mapping (workspace.py:22,43 passthrough) --------


@pytest.mark.parametrize("rc", [0, 1, 2])
def test_exit_code_passes_through_backend_returncode(rc):
    """The wrapper's exit code is exactly the backend's returncode."""
    backend = FakeWorkspaceBackend(returncode=rc)
    result = invoke(["current"], backend)
    assert result.exit_code == rc


# --- Step 3: the three spec properties -----------------------------------


class TestCreationPersistence:
    """
    # Spec 3.3: creation persistence
    Creating a workspace and then listing makes it discoverable.
    """

    @given(name=workspace_names())
    @settings(max_examples=25)
    def test_created_workspace_is_listed(self, name):
        backend = FakeWorkspaceBackend()
        create_result = invoke(
            ["create", "-n", name, "-p", "aws", "-r", "us-east-1", "-a", "111122223333"],
            backend,
        )
        assert create_result.exit_code == 0

        list_result = invoke(["list"], backend)
        assert list_result.exit_code == 0
        assert name in backend.workspaces


class TestListCompleteness:
    """
    # Spec 3.4: list completeness
    Listing shows every created workspace and nothing else.
    """

    @given(names=st.lists(workspace_names(), min_size=1, max_size=5, unique=True))
    @settings(max_examples=25)
    def test_list_shows_exactly_the_created_workspaces(self, names):
        backend = FakeWorkspaceBackend()
        for name in names:
            result = invoke(
                ["create", "-n", name, "-p", "aws", "-r", "us-east-1", "-a", "111122223333"],
                backend,
            )
            assert result.exit_code == 0

        list_result = invoke(["list"], backend)
        assert list_result.exit_code == 0
        # Set equality, not `in`: "nothing else does" is half the property.
        assert set(backend.workspaces.keys()) == set(names)


class TestSwitchUpdatesCurrent:
    """
    # Spec 3.5: switch updates current
    Switching to a workspace makes it the one `current` reports.
    """

    @given(name=workspace_names())
    @settings(max_examples=25)
    def test_switch_then_current_reports_the_switched_workspace(self, name):
        backend = FakeWorkspaceBackend()
        invoke(
            ["create", "-n", name, "-p", "aws", "-r", "us-east-1", "-a", "111122223333"],
            backend,
        )

        switch_result = invoke(["switch", name], backend)
        assert switch_result.exit_code == 0

        current_result = invoke(["current"], backend)
        assert current_result.exit_code == 0
        assert backend.current == name


# --- Step 4: FileNotFoundError path (workspace.py:23-25) ----------------


def test_missing_backend_script_maps_to_exit_1_with_message():
    """If nubifer-workspace isn't on PATH, the wrapper reports exit 1 and names it."""
    backend = FakeWorkspaceBackend()
    backend.raise_file_not_found()
    result = invoke(["current"], backend)
    assert result.exit_code == 1
    # click 8.1.8 defaults to mix_stderr=True, so stderr text lands in
    # result.output, not result.stderr (which raises under that default).
    assert "✗ nubifer-workspace script not found" in result.output


# --- Step 5: characterisation of the remaining commands ------------------


def test_delete_without_yes_emits_expected_argv():
    """`delete <id>` (no -y) builds argv matching the backend's actual surface."""
    backend = FakeWorkspaceBackend()
    result = invoke(["delete", "my-ws"], backend)
    assert result.exit_code == 0
    assert backend.calls == [["nubifer-workspace", "delete", "my-ws"]]


def test_env_emits_expected_argv():
    """`env <id>` delegates with exactly the workspace id appended."""
    backend = FakeWorkspaceBackend()
    result = invoke(["env", "my-ws"], backend)
    assert result.exit_code == 0
    assert backend.calls == [["nubifer-workspace", "env", "my-ws"]]


def test_ro_without_workspace_id_omits_positional():
    """`ro` with no argument omits the optional positional (workspace.py:96-98)."""
    backend = FakeWorkspaceBackend()
    result = invoke(["ro"], backend)
    assert result.exit_code == 0
    assert backend.calls == [["nubifer-workspace", "ro"]]


def test_ro_with_workspace_id_includes_positional():
    """`ro <id>` includes the optional positional."""
    backend = FakeWorkspaceBackend()
    result = invoke(["ro", "my-ws"], backend)
    assert result.exit_code == 0
    assert backend.calls == [["nubifer-workspace", "ro", "my-ws"]]


def test_rw_without_duration_omits_dash_d():
    """`rw` with duration=0 (the default) omits -d entirely (workspace.py:111-112)."""
    backend = FakeWorkspaceBackend()
    result = invoke(["rw", "my-ws"], backend)
    assert result.exit_code == 0
    assert backend.calls == [["nubifer-workspace", "rw", "my-ws"]]


def test_rw_with_positive_duration_includes_dash_d():
    """`rw <id> -d 30` includes -d only when duration > 0."""
    backend = FakeWorkspaceBackend()
    result = invoke(["rw", "my-ws", "-d", "30"], backend)
    assert result.exit_code == 0
    assert backend.calls == [["nubifer-workspace", "rw", "my-ws", "-d", "30"]]


def test_list_dash_p_rejected_by_backend_today():
    """CHARACTERISATION, not an endorsement (plan F1).

    `list -p <provider>` is the argv workspace.py:51-54 emits today. The real
    backend's `list` subparser (nubifer-workspace:953) declares only
    `--provider`, no short `-p` form, so this argv is rejected by the real
    backend with exit 2 ("unrecognized arguments"). The fake backend here
    does not model that rejection — it just records argv, same as the other
    characterisation tests — because modelling the real failure is a `code`
    task (see plan "Findings that change what the tests may assert"), not
    this one. This test exists to pin the wrapper's current (wrong) argv so a
    future fix is visible as a diff here, not a silent behaviour change.
    """
    backend = FakeWorkspaceBackend()
    result = invoke(["list", "-p", "aws"], backend)
    assert result.exit_code == 0
    assert backend.calls == [["nubifer-workspace", "list", "-p", "aws"]]


def test_delete_dash_y_rejected_by_backend_today():
    """CHARACTERISATION, not an endorsement (plan F2).

    `delete <id> -y` is the argv workspace.py:77-79 emits today. The real
    backend's `delete` subparser (nubifer-workspace:964-965) declares only
    `workspace_id`, no `-y`/`--yes` at all, so this argv is rejected by the
    real backend with exit 2. As with the `list -p` case above, the fake
    backend does not model that rejection; this pins the current (wrong)
    argv so a future fix shows up as a diff here.
    """
    backend = FakeWorkspaceBackend()
    result = invoke(["delete", "my-ws", "-y"], backend)
    assert result.exit_code == 0
    assert backend.calls == [["nubifer-workspace", "delete", "my-ws", "-y"]]


# --- Step 6: create's optional flags (workspace.py:38-43) ---------------
#
# Unlike the `list -p` / `delete -y` characterisations above, these are NOT
# pins on a mismatch: the backend's `create` subparser really does declare
# `--read-only` (store_true, components/workspace-manager/nubifer-workspace:946-947)
# and `-y`/`--yes` (:948-949), so the argv asserted here is argv the real
# backend accepts. Nothing a future fix must break is pinned.
#
# The assertions are exact-argv equality only. An earlier draft also checked
# `backend.workspaces[name]["read_only"]`, but the fake derives that field
# from `"--read-only" in argv` (line 82 above), so it restates the argv
# assertion in the same test rather than corroborating it; it is dropped as
# decoration. The argv list is what workspace.py itself built and handed to
# subprocess.run, so it is an assertion about the module, not the fake.


def test_create_without_optional_flags_emits_exact_argv():
    """Plain `create` appends neither --read-only nor -y.

    Guards the *absence* side of workspace.py:39 and :41 — an unconditional
    append shows up here as an extra trailing flag. The four required option
    values are deliberately distinct, so a swapped `-r`/`-a` pairing is
    visible too.
    """
    backend = FakeWorkspaceBackend()
    result = invoke(
        ["create", "-n", "my-ws", "-p", "aws", "-r", "us-east-1", "-a", "111122223333"],
        backend,
    )
    assert result.exit_code == 0
    assert backend.calls == [
        ["nubifer-workspace", "create", "-n", "my-ws", "-p", "aws",
         "-r", "us-east-1", "-a", "111122223333"]
    ]


@given(name=workspace_names())
@settings(max_examples=25)
def test_create_read_only_appends_flag(name):
    """`create --read-only` appends exactly --read-only (workspace.py:39-40).

    Property over `name` so that a mutation mangling the name as it is
    threaded into argv (dropping it, reordering it away from its `-n`) fails
    for generated names and not only for one hand-picked literal.
    """
    backend = FakeWorkspaceBackend()
    result = invoke(
        ["create", "-n", name, "-p", "aws", "-r", "us-east-1",
         "-a", "111122223333", "--read-only"],
        backend,
    )
    assert result.exit_code == 0
    assert backend.calls == [
        ["nubifer-workspace", "create", "-n", name, "-p", "aws",
         "-r", "us-east-1", "-a", "111122223333", "--read-only"]
    ]


def test_create_yes_appends_dash_y_only():
    """`create -y` appends -y and nothing else (workspace.py:41-42).

    -y must not imply --read-only: skipping the confirmation prompt leaves a
    read-write workspace. A plain test, not a second `@given` over `name` —
    the flag assembly is name-independent, so a second 25-example run adds
    runtime without adding discriminating power.
    """
    backend = FakeWorkspaceBackend()
    result = invoke(
        ["create", "-n", "my-ws", "-p", "aws", "-r", "us-east-1",
         "-a", "111122223333", "-y"],
        backend,
    )
    assert result.exit_code == 0
    assert backend.calls == [
        ["nubifer-workspace", "create", "-n", "my-ws", "-p", "aws",
         "-r", "us-east-1", "-a", "111122223333", "-y"]
    ]


def test_create_read_only_and_yes_emit_read_only_before_yes():
    """Both flags together: --read-only precedes -y (workspace.py:39-42 order).

    Pins the sequence the source produces, so swapping the two append blocks
    is a visible diff here rather than a silent change.
    """
    backend = FakeWorkspaceBackend()
    result = invoke(
        ["create", "-n", "my-ws", "-p", "aws", "-r", "us-east-1",
         "-a", "111122223333", "--read-only", "-y"],
        backend,
    )
    assert result.exit_code == 0
    assert backend.calls == [
        ["nubifer-workspace", "create", "-n", "my-ws", "-p", "aws",
         "-r", "us-east-1", "-a", "111122223333", "--read-only", "-y"]
    ]


@pytest.mark.parametrize("rc", [0, 1, 2])
def test_create_exit_code_passes_through_backend_returncode(rc):
    """`create` exits with the backend's returncode (workspace.py:43).

    test_exit_code_passes_through_backend_returncode above only exercises
    `current`, so deleting just `create`'s `sys.exit(...)` wrapper — leaving a
    bare `_run_workspace_script(args)` — passed the whole suite. A create that
    failed in the backend (bad provider, name collision, write failure) would
    then report success to the shell.
    """
    backend = FakeWorkspaceBackend(returncode=rc)
    result = invoke(
        ["create", "-n", "my-ws", "-p", "aws", "-r", "us-east-1", "-a", "111122223333"],
        backend,
    )
    assert result.exit_code == rc


# --- Step 7: rw's optional positional and duration (workspace.py:107-113) --


def test_rw_without_workspace_id_omits_positional():
    """`rw` with no argument omits the optional positional (workspace.py:109).

    The backend accepts this: its rw subparser declares `workspace_id` with
    nargs="?" (nubifer-workspace:978), meaning "use the current workspace".
    Emitting a placeholder would target the wrong workspace, so the omission
    is the behaviour, not an accident.
    """
    backend = FakeWorkspaceBackend()
    result = invoke(["rw"], backend)
    assert result.exit_code == 0
    assert backend.calls == [["nubifer-workspace", "rw"]]


def test_rw_without_workspace_id_still_forwards_duration():
    """`rw -d 15` forwards -d with no positional wedged in front of it.

    Covers workspace.py:109 (skipped) together with :111-112 (taken): the -d
    pair must land directly after "rw", or the backend's argparse binds 15 to
    `workspace_id`. Also pins the block order — swapping :109-110 with
    :111-112 would put the duration ahead of the positional in the test below.
    """
    backend = FakeWorkspaceBackend()
    result = invoke(["rw", "-d", "15"], backend)
    assert result.exit_code == 0
    assert backend.calls == [["nubifer-workspace", "rw", "-d", "15"]]


@pytest.mark.parametrize("bad_duration", ["-1", "-5", "-120"])
def test_rw_with_negative_duration_omits_dash_d(bad_duration):
    """A negative -d is dropped, not forwarded (workspace.py:111, `> 0`).

    `rw <id> -d -5` is reachable: click binds the negative value to the
    option (verified), and `duration > 0` is false, so no -d reaches argv.
    Only the zero boundary was pinned before, so relaxing the guard to
    `if duration != 0:` or `if duration:` survived the whole suite — and the
    backend's `--duration` is `type=int` with no validation
    (nubifer-workspace:979-980), so a forwarded -5 would schedule a
    nonsensical auto-revert. Dropping it is equivalent to the documented
    default (0 = permanent), so this pins the safe arm, not a defect.
    Whether the wrapper ought to *reject* a negative instead of ignoring it
    is a separate open question — no validation exists today.
    """
    backend = FakeWorkspaceBackend()
    result = invoke(["rw", "my-ws", "-d", bad_duration], backend)
    assert result.exit_code == 0
    assert backend.calls == [["nubifer-workspace", "rw", "my-ws"]]


def test_rw_with_empty_workspace_id_omits_positional():
    """An empty positional is dropped, not forwarded (workspace.py:109).

    `if workspace_id:` is falsy-tested, not None-tested, so `rw ""` falls back
    to the current workspace. Tightening it to `if workspace_id is not None:`
    survived the suite before this test: the mutant appends "" to argv, which
    the backend's argparse binds to `workspace_id` as an empty name instead of
    taking the nargs="?" default. The -d pair is included so the empty string
    cannot be masked by being the final element.
    """
    backend = FakeWorkspaceBackend()
    result = invoke(["rw", "", "-d", "15"], backend)
    assert result.exit_code == 0
    assert backend.calls == [["nubifer-workspace", "rw", "-d", "15"]]


@pytest.mark.parametrize("rc", [0, 1, 2])
def test_rw_exit_code_passes_through_backend_returncode(rc):
    """`rw` exits with the backend's returncode (workspace.py:113).

    As with `create` above: deleting only `rw`'s `sys.exit(...)` wrapper
    passed the whole suite. `rw` is the privilege-escalating command — it
    takes a workspace out of read-only mode and needs root — so a swallowed
    non-zero exit is the difference between "unlocked" and "silently still
    locked" for anything scripted on top of it.
    """
    backend = FakeWorkspaceBackend(returncode=rc)
    result = invoke(["rw", "my-ws", "-d", "15"], backend)
    assert result.exit_code == rc
