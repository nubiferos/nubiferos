"""Tests for shell completion (spec 11.1 / 11.2 — nubifer-unified-cli).

Covers two things the plan identifies as independent defects:

1. `generate_completion_script()` must exist and produce a valid, per-shell
   completion script (bash/zsh/fish) via Click/Typer's own generator — no
   hand-rolled script text.
2. The completion *candidates* offered by the app's root group must include
   the six hidden aliases (`ws`, `c`, `s`, `d`, `v`, `cfg`) as well as the six
   primary command names — today they do not, because Click's default
   `Group.shell_complete` filters out `hidden=True` commands.
"""

import shutil
import subprocess

import pytest
from hypothesis import given, strategies as st, settings

from nubifer_cli.completion import SUPPORTED_SHELLS, generate_completion_script

# The task names workspace/ws, creds, scan, config as required; the defect is
# uniform across all twelve registered names (six primary + six aliases), so
# every test in this module asserts against the full set.
ALL_COMMANDS = frozenset(
    {
        "workspace",
        "creds",
        "scan",
        "dashboard",
        "version",
        "config",
        "ws",
        "c",
        "s",
        "d",
        "v",
        "cfg",
    }
)


def _completion_candidates(shell: str, incomplete: str = "") -> set[str]:
    """Build the real ShellComplete object for `shell` and return the
    command-name candidates it offers for `incomplete`.

    This talks to the actual app (`nubifer_cli.main.app`) through Click's
    completion machinery, not to a hand-rolled list, per plan Finding 3: the
    generated script text never contains command names, so the only place
    this can be asserted is against the completion candidates themselves.
    """
    import click
    import typer

    from nubifer_cli.main import app

    cmd = typer.main.get_command(app)
    complete_cls = click.shell_completion.get_completion_class(shell)
    ctx = cmd.make_context("nubifer", [], resilient_parsing=True)
    comp = complete_cls(cmd, {}, "nubifer", "_NUBIFER_COMPLETE")
    items = comp.get_completions(["nubifer"], incomplete)
    return {item.value for item in items}


class TestGenerateCompletionScript:
    """
    # Feature: nubifer-unified-cli, Property: Per-shell completion generation
    For every shell in SUPPORTED_SHELLS, generate_completion_script SHALL
    return a non-empty script produced by Click/Typer's own generator.
    **Validates: Requirements 11.1**
    """

    @pytest.mark.parametrize("shell", SUPPORTED_SHELLS)
    def test_generates_non_empty_script_per_shell(self, shell):
        script = generate_completion_script(shell)
        assert isinstance(script, str)
        assert len(script) > 0

    def test_bash_script_is_syntactically_valid(self, tmp_path):
        """
        # Feature: nubifer-unified-cli, Property: Generated bash completion is valid
        The bash completion script SHALL parse cleanly under `bash -n`.
        **Validates: Requirements 11.1**
        """
        if shutil.which("bash") is None:
            pytest.skip("bash not present on this host")

        script = generate_completion_script("bash")
        script_path = tmp_path / "nubifer-completion.bash"
        script_path.write_text(script)

        result = subprocess.run(
            ["bash", "-n", str(script_path)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, (
            f"bash -n rejected generated completion script: {result.stderr}"
        )

    def test_unknown_shell_raises_value_error(self):
        """
        # Feature: nubifer-unified-cli, Property: Unsupported shell is rejected
        generate_completion_script SHALL raise ValueError, naming
        SUPPORTED_SHELLS, for any shell not in SUPPORTED_SHELLS.
        **Validates: Requirements 11.1**
        """
        with pytest.raises(ValueError):
            generate_completion_script("tcsh")


class TestAllCommandsCompletable:
    """
    # Feature: nubifer-unified-cli, Property 11.2: Aliases are completable
    For every supported shell, the completion candidates for an empty
    prefix SHALL be a superset of all twelve registered command names,
    including the six hidden aliases.
    **Validates: Requirements 11.2**

    This is the assertion that is red on the real defect today: Click's
    default Group.shell_complete filters out hidden=True commands, so the
    six aliases (ws, c, s, d, v, cfg) are absent from the candidate set even
    once nubifer_cli.completion exists and generate_completion_script works.
    """

    @pytest.mark.parametrize("shell", SUPPORTED_SHELLS)
    def test_all_twelve_commands_are_completable(self, shell):
        candidates = _completion_candidates(shell, "")
        missing = ALL_COMMANDS - candidates
        assert not missing, (
            f"shell={shell}: completion candidates missing {sorted(missing)}; "
            f"got {sorted(candidates)}"
        )


class TestPrefixFilteringProperty:
    """
    # Feature: nubifer-unified-cli, Property 11.2: Prefix filtering is exact
    For any prefix drawn from the alphabet of registered command names, the
    completion candidate set for that prefix SHALL equal exactly the subset
    of ALL_COMMANDS whose names start with that same prefix.
    **Validates: Requirements 11.2**

    The drawn `prefix` is used both to build the candidate set under test and
    to build the expected set — it appears on both sides of the assertion, as
    the plan requires (contrasting with the discouraged shape in
    tests/security/test_vuln_properties.py:167-188 where the body re-derives
    its own input).
    """

    @given(prefix=st.sampled_from(["", "w", "c", "s", "co", "d", "v", "ws"]))
    @settings(max_examples=20)
    def test_candidates_match_prefix_filter_exactly(self, prefix):
        expected = {name for name in ALL_COMMANDS if name.startswith(prefix)}
        candidates = _completion_candidates("bash", prefix)
        got = candidates & ALL_COMMANDS
        assert got == expected, (
            f"prefix={prefix!r}: expected {sorted(expected)}, got {sorted(got)}"
        )
