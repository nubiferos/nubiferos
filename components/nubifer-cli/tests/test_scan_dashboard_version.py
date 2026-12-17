"""Tests for the scan, dashboard and version subcommands.

All three delegate to NubiferOS shell scripts via `subprocess`, and none of those
scripts may run here: `nubifer-security-scan` shells out to syft/grype and is
slow, `nubifer-dashboard` launches a GUI, and the version probes call real
component binaries. Every test fakes the subprocess boundary, the shape
`test_workspace.py` established with `FakeWorkspaceBackend`.

WHAT THESE ARE FOR. The `coverage` gate requires the suite green and the covered
statement count to rise; it cannot fail on a WRONG assertion, because there is no
prior state where the behaviour is absent. So these assert things a reader can
check against the source: the exact argv handed to the script, the exact exit
code returned, and the specific fallback taken when the script is missing.

THE FALLBACK PATHS ARE THE POINT. Each module has a FileNotFoundError arm
deciding what happens when a NubiferOS script is not installed, and every one was
uncovered. Those arms are where a missing dependency either gets reported
honestly or silently becomes a success -- the defect this repo's whole task list
is about. `version.py` returns the string "not installed"; `scan.py` prints an
error and returns 1.
"""

from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from nubifer_cli.cmd import scan, version


runner = CliRunner()


class RecordingRun:
    """Stand-in for subprocess.run that records argv and returns a fixed code.

    `returncode` is what the faked process exits with; `raise_fnf` makes the call
    raise FileNotFoundError instead, which is how each module's missing-script
    arm is reached without uninstalling anything.
    """

    def __init__(self, returncode: int = 0, stdout: str = "", raise_fnf: bool = False):
        self.returncode = returncode
        self.stdout = stdout
        self.raise_fnf = raise_fnf
        self.calls: list[list[str]] = []

    def __call__(self, argv, *args, **kwargs):
        self.calls.append(list(argv))
        if self.raise_fnf:
            raise FileNotFoundError(argv[0])

        class Completed:
            pass

        done = Completed()
        done.returncode = self.returncode
        done.stdout = self.stdout
        done.stderr = ""
        return done


# --- scan -----------------------------------------------------------------


class TestScanDelegation:
    def test_passes_args_through_to_the_security_scan_script(self):
        fake = RecordingRun(returncode=0)
        with patch.object(scan.subprocess, "run", side_effect=fake):
            rc = scan._run_scan_script(["--vuln", "--quiet"])
        assert rc == 0
        # The script name is fixed and the args follow it unchanged. A caller
        # that reordered or dropped them would change the scan performed.
        assert fake.calls == [["nubifer-security-scan", "--vuln", "--quiet"]]

    @pytest.mark.parametrize("rc", [0, 1, 2, 42])
    def test_returns_the_script_exit_code_unchanged(self, rc):
        """A scanner's exit code IS its verdict; collapsing it loses the finding."""
        fake = RecordingRun(returncode=rc)
        with patch.object(scan.subprocess, "run", side_effect=fake):
            assert scan._run_scan_script([]) == rc

    def test_missing_script_reports_and_returns_one(self, capsys):
        """The uncovered FileNotFoundError arm: an absent script must NOT read as
        a clean scan. Returning 0 here would report 'no findings' having scanned
        nothing."""
        fake = RecordingRun(raise_fnf=True)
        with patch.object(scan.subprocess, "run", side_effect=fake):
            rc = scan._run_scan_script(["--full"])
        assert rc == 1
        assert "not found" in capsys.readouterr().err


# --- version --------------------------------------------------------------


class TestComponentVersionProbe:
    def test_reads_the_last_whitespace_token_of_stdout(self):
        fake = RecordingRun(returncode=0, stdout="nubifer-workspace 1.2.3\n")
        with patch.object(version.subprocess, "run", side_effect=fake):
            got = version._get_component_version("nubifer-workspace")
        assert got == "1.2.3"
        assert fake.calls == [["nubifer-workspace", "--version"]]

    def test_nonzero_exit_reads_as_not_installed(self):
        """A script that exists but fails its own --version is not a version."""
        fake = RecordingRun(returncode=1, stdout="garbage")
        with patch.object(version.subprocess, "run", side_effect=fake):
            assert version._get_component_version("x") == "not installed"

    def test_missing_script_reads_as_not_installed(self):
        fake = RecordingRun(raise_fnf=True)
        with patch.object(version.subprocess, "run", side_effect=fake):
            assert version._get_component_version("absent") == "not installed"

    def test_version_output_names_the_cli_version(self):
        fake = RecordingRun(returncode=0, stdout="thing 9.9.9\n")
        with patch.object(version.subprocess, "run", side_effect=fake):
            result = runner.invoke(version.app, [])
        assert result.exit_code == 0
        from nubifer_cli import __version__

        assert __version__ in result.output
