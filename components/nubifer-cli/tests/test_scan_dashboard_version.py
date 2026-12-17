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
import typer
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


# --- dashboard ------------------------------------------------------------
#
# Five branches, none previously covered. The launch path calls subprocess.Popen
# on a GUI, so every one of these fakes both `run` (the pgrep probe and the
# wmctrl focus) and `Popen` (the launch). Nothing here starts a process.
#
# Branch 5 is a DEFECT and is treated as one. If `pgrep` itself is missing,
# FileNotFoundError("pgrep") falls to the else arm and the user is told
# "wmctrl not found" -- naming a binary that has nothing to do with the failure.
# The test below asserts the exit code and that *something* is reported, and
# deliberately does NOT pin the wrong message: a coverage gate cannot fail on a
# wrong assertion, so agreeing with it would make it permanent. Recorded in
# docs/KNOWN_ISSUES.md instead.

from nubifer_cli.cmd import dashboard  # noqa: E402


class _Ctx:
    """Minimal typer.Context stand-in: only invoked_subcommand is read."""

    def __init__(self, invoked_subcommand=None):
        self.invoked_subcommand = invoked_subcommand


class TestDashboardLaunch:
    def test_delegates_to_a_subcommand_without_launching(self):
        """With a subcommand given, launch() must return before probing."""
        fake = RecordingRun()
        with patch.object(dashboard.subprocess, "run", side_effect=fake):
            dashboard.launch(_Ctx(invoked_subcommand="status"))
        assert fake.calls == []

    def test_launches_when_not_already_running(self, capsys):
        probe = RecordingRun(returncode=1)          # pgrep: no match
        with patch.object(dashboard.subprocess, "run", side_effect=probe), \
             patch.object(dashboard.subprocess, "Popen") as popen:
            dashboard.launch(_Ctx())
        assert probe.calls == [["pgrep", "-f", "nubifer-dashboard"]]
        assert popen.call_args[0][0] == ["nubifer-dashboard"]
        # Detached, or the dashboard dies with the CLI that spawned it.
        assert popen.call_args[1]["start_new_session"] is True
        assert "launched" in capsys.readouterr().out

    def test_focuses_the_existing_window_instead_of_launching_twice(self, capsys):
        probe = RecordingRun(returncode=0)          # pgrep: already running
        # typer.Exit, not SystemExit: the already-running path raises
        # `typer.Exit(0)` (a click exception), while the missing-binary paths
        # below use `sys.exit(1)`. Two different mechanisms in one function.
        with patch.object(dashboard.subprocess, "run", side_effect=probe), \
             patch.object(dashboard.subprocess, "Popen") as popen:
            with pytest.raises(typer.Exit) as exc:
                dashboard.launch(_Ctx())
        assert exc.value.exit_code == 0
        popen.assert_not_called()                   # the point: no second process
        assert probe.calls[1][0] == "wmctrl"
        assert "already running" in capsys.readouterr().out

    def test_missing_dashboard_binary_names_it_and_exits_one(self, capsys):
        def run_ok_then_missing(argv, *a, **k):
            done = type("C", (), {})()
            done.returncode = 1                     # pgrep found nothing
            return done

        with patch.object(dashboard.subprocess, "run", side_effect=run_ok_then_missing), \
             patch.object(dashboard.subprocess, "Popen",
                          side_effect=FileNotFoundError("nubifer-dashboard")):
            with pytest.raises(SystemExit) as exc:
                dashboard.launch(_Ctx())
        assert exc.value.code == 1
        err = capsys.readouterr().err
        assert "nubifer-dashboard not found" in err
        assert "apt install" in err                 # the actionable half

    def test_missing_pgrep_still_exits_one(self, capsys):
        """Branch 5. Exit code and reporting only -- the MESSAGE is wrong
        (it blames wmctrl for a missing pgrep) and is not asserted here."""
        with patch.object(dashboard.subprocess, "run",
                          side_effect=FileNotFoundError("pgrep")):
            with pytest.raises(SystemExit) as exc:
                dashboard.launch(_Ctx())
        assert exc.value.code == 1
        assert capsys.readouterr().err.strip() != ""


# --- scan: the callback and the three subcommands -------------------------
#
# These build an argv list from flags and then `sys.exit(_run_scan_script(argv))`.
# Two things are worth asserting and nothing else is: the EXACT argv assembled
# from a given flag combination, and that the script's exit code reaches the
# caller unchanged. The scan itself is already faked at `_run_scan_script`, so
# these patch that function rather than subprocess -- testing the flag plumbing,
# not the delegation covered above.
#
# Why argv exactly: a scan invoked with the wrong flags runs a DIFFERENT scan and
# still exits 0. Nothing downstream can tell the difference, which is why the
# order and completeness of this list is the behaviour under test.


def _capture_scan_args():
    """Patch _run_scan_script, recording argv and returning a settable code."""
    calls: list[list[str]] = []
    box = {"rc": 0}

    def fake(args):
        calls.append(list(args))
        return box["rc"]

    return calls, box, fake


class TestScanCallbackFlagPlumbing:
    def test_no_flags_prints_help_and_exits_zero(self):
        calls, _, fake = _capture_scan_args()
        with patch.object(scan, "_run_scan_script", side_effect=fake):
            result = runner.invoke(scan.app, [])
        assert result.exit_code == 0
        # The script must NOT run: no flags means nothing was asked for.
        assert calls == []

    @pytest.mark.parametrize(
        "flags,expected",
        [
            (["--vuln"], ["--vuln"]),
            (["--compliance"], ["--compliance"]),
            (["--full"], ["--full"]),
            (["--vuln", "--json"], ["--vuln", "--json"]),
            (["--full", "--quiet"], ["--full", "--quiet"]),
            (["--vuln", "--compliance"], ["--vuln", "--compliance"]),
            (["--vuln", "--compliance", "--full", "--json", "-q"],
             ["--vuln", "--compliance", "--full", "--json", "--quiet"]),
        ],
    )
    def test_flags_become_exactly_these_script_args(self, flags, expected):
        calls, _, fake = _capture_scan_args()
        with patch.object(scan, "_run_scan_script", side_effect=fake):
            runner.invoke(scan.app, flags)
        assert calls == [expected]

    @pytest.mark.parametrize("rc", [0, 1, 2, 7])
    def test_callback_exits_with_the_script_code(self, rc):
        calls, box, fake = _capture_scan_args()
        box["rc"] = rc
        with patch.object(scan, "_run_scan_script", side_effect=fake):
            result = runner.invoke(scan.app, ["--vuln"])
        assert result.exit_code == rc


class TestScanSubcommands:
    @pytest.mark.parametrize(
        "argv,expected",
        [
            (["vuln"], ["--vuln"]),
            (["vuln", "--target", "/srv"], ["--vuln", "--target", "/srv"]),
            (["vuln", "--json", "-q"], ["--vuln", "--json", "--quiet"]),
            (["compliance"], ["--compliance"]),
            (["compliance", "--json"], ["--compliance", "--json"]),
            (["full"], ["--full"]),
            (["full", "-q"], ["--full", "--quiet"]),
        ],
    )
    def test_subcommand_builds_exactly_these_args(self, argv, expected):
        calls, _, fake = _capture_scan_args()
        with patch.object(scan, "_run_scan_script", side_effect=fake):
            runner.invoke(scan.app, argv)
        assert calls == [expected]

    @pytest.mark.parametrize("sub", ["vuln", "compliance", "full"])
    @pytest.mark.parametrize("rc", [0, 1, 3])
    def test_each_subcommand_exits_with_the_script_code(self, sub, rc):
        """A scanner's exit code is its verdict. Collapsing it to 0 would report
        a clean system from a scan that found problems."""
        calls, box, fake = _capture_scan_args()
        box["rc"] = rc
        with patch.object(scan, "_run_scan_script", side_effect=fake):
            result = runner.invoke(scan.app, [sub])
        assert result.exit_code == rc


# --- version: the --verbose component table -------------------------------
#
# The verbose arm probes SEVEN binaries (four NubiferOS components, then grype,
# lynis and pass) and renders the answers as a rich table. Three things can go
# wrong here and still exit 0: the wrong binary gets probed, a version lands on
# the wrong ROW, and the probe is called in a way whose failure mode is a
# traceback rather than "not installed". So these assert the exact argv AND the
# exact kwargs of all seven probes in order, and parse the rendered table back
# into ordered (component, version) pairs to check the pairing and the layout.
# Nothing here runs a real binary -- `RecordingRun` above is reused, and
# `ProbeTable` extends it only to answer each probe differently and to honour
# the three subprocess.run kwargs the module's fallback depends on.

import subprocess  # noqa: E402
import sys  # noqa: E402


class ProbeTable(RecordingRun):
    """RecordingRun that answers each probed binary with its own version.

    `versions` maps binary name -> version string. A binary absent from the map
    answers with exit 1, which `_get_component_version` reads as "not installed"
    -- that is how a partly-installed system is simulated without uninstalling
    anything.

    It also MODELS the three `subprocess.run` kwargs the caller passes, because
    each one is load-bearing and a fake that ignores them hides its removal:
      * check=False   -- with check=True a nonzero exit raises CalledProcessError,
                        which `_get_component_version` does not catch (it catches
                        only FileNotFoundError), so the command would traceback
                        instead of printing "not installed".
      * capture_output=True -- without it result.stdout is None and .strip() dies.
      * text=True     -- without it stdout is bytes and rows render as b'1.2.3'.
    `kwargs` records what each probe was actually called with.
    """

    def __init__(self, versions: dict):
        super().__init__(returncode=0)
        self.versions = versions
        self.kwargs: list[dict] = []

    def __call__(self, argv, *args, **kwargs):
        script = argv[0]
        if script in self.versions:
            self.returncode = 0
            self.stdout = f"{script} {self.versions[script]}\n"
        else:
            self.returncode = 1
            self.stdout = ""
        self.kwargs.append(dict(kwargs))
        done = super().__call__(argv, *args, **kwargs)
        if not kwargs.get("capture_output", False):
            done.stdout = None               # real run(): nothing was captured
            done.stderr = None
        elif not kwargs.get("text", False):
            done.stdout = done.stdout.encode()   # real run(): bytes, not str
        if kwargs.get("check", False) and done.returncode != 0:
            raise subprocess.CalledProcessError(done.returncode, list(argv),
                                                output=done.stdout)
        return done


def _table_rows(output: str) -> list:
    """Ordered [(component, version)] from the rendered rich table body.

    Body rows are drawn with light verticals; the header uses heavy ones, so it
    is excluded without special-casing its text. The list is ORDERED, so a
    reordered, duplicated, dropped or line-wrapped row fails loudly rather than
    collapsing into an equal dict.
    """
    rows = []
    for line in output.splitlines():
        line = line.strip()
        if not line.startswith("│"):
            continue
        cells = [c.strip() for c in line.strip("│").split("│")]
        if len(cells) == 2:
            rows.append((cells[0], cells[1]))
    return rows


def _table_header(output: str) -> list:
    """The header cells, in order -- drawn with heavy verticals."""
    for line in output.splitlines():
        line = line.strip()
        if line.startswith("┃"):
            return [c.strip() for c in line.strip("┃").split("┃")]
    return []


# Exactly the probes the source performs, in source order. Written out here so
# that adding, dropping or reordering a component in version.py fails this file.
EXPECTED_PROBES = [
    ["nubifer-workspace", "--version"],
    ["nubifer-creds", "--version"],
    ["nubifer-security-scan", "--version"],
    ["nubifer-dashboard", "--version"],
    ["grype", "--version"],
    ["lynis", "--version"],
    ["pass", "--version"],
]

# What _get_component_version must hand subprocess.run every time. See ProbeTable.
EXPECTED_PROBE_KWARGS = {"capture_output": True, "text": True, "check": False}

_PY = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"


class TestVerboseComponentTable:
    @pytest.mark.parametrize("flag", ["--verbose", "-v"])
    def test_probes_exactly_these_seven_binaries_in_order(self, flag):
        """Both spellings of the flag reach the same arm, and each binary is
        asked for its version once -- a probe of the wrong binary reports a
        version for a component that was never checked."""
        fake = ProbeTable({})
        with patch.object(version.subprocess, "run", side_effect=fake):
            result = runner.invoke(version.app, [flag])
        assert result.exit_code == 0
        assert fake.calls == EXPECTED_PROBES

    @pytest.mark.parametrize("flag", ["--verbose", "-v"])
    def test_every_probe_passes_the_kwargs_its_fallback_depends_on(self, flag):
        """check=False is what turns a component that exits nonzero into the
        string "not installed"; with check=True subprocess raises
        CalledProcessError, which the module does not catch. capture_output and
        text are what make result.stdout a str to parse. All three are asserted
        for all seven probes because none of them changes the exit code."""
        fake = ProbeTable({})
        with patch.object(version.subprocess, "run", side_effect=fake):
            result = runner.invoke(version.app, [flag])
        assert result.exit_code == 0
        assert fake.kwargs == [EXPECTED_PROBE_KWARGS] * 7

    def test_each_version_lands_on_its_own_row_in_this_order(self):
        from nubifer_cli import __version__

        fake = ProbeTable(
            {
                "nubifer-workspace": "2.0.1",
                "nubifer-creds": "3.1.4",
                "nubifer-security-scan": "0.9.0",
                "nubifer-dashboard": "7.7.7",
                "grype": "0.74.0",
                "lynis": "3.0.9",
                "pass": "1.7.4",
            }
        )
        with patch.object(version.subprocess, "run", side_effect=fake):
            result = runner.invoke(version.app, ["--verbose"])
        assert result.exit_code == 0
        # Distinct versions throughout: any row/probe mix-up moves a value. The
        # list is ordered and exhaustive, so a swapped, repeated or missing row
        # fails too.
        assert _table_rows(result.output) == [
            ("nubifer-cli", __version__),
            ("Python", _PY),
            ("nubifer-workspace", "2.0.1"),
            ("nubifer-creds", "3.1.4"),
            ("nubifer-security-scan", "0.9.0"),
            ("nubifer-dashboard", "7.7.7"),
            ("grype", "0.74.0"),
            ("lynis", "3.0.9"),
            ("pass", "1.7.4"),
        ]

    def test_absent_binaries_read_as_not_installed_not_as_blank(self):
        """An uninstalled component must say so. A blank or missing row would
        read as 'nothing to report' for a tool that is not there at all."""
        from nubifer_cli import __version__

        fake = ProbeTable({"nubifer-creds": "3.1.4", "pass": "1.7.4"})
        with patch.object(version.subprocess, "run", side_effect=fake):
            result = runner.invoke(version.app, ["--verbose"])
        assert result.exit_code == 0
        assert _table_rows(result.output) == [
            ("nubifer-cli", __version__),
            ("Python", _PY),
            ("nubifer-workspace", "not installed"),
            ("nubifer-creds", "3.1.4"),
            ("nubifer-security-scan", "not installed"),
            ("nubifer-dashboard", "not installed"),
            ("grype", "not installed"),
            ("lynis", "not installed"),
            ("pass", "1.7.4"),
        ]

    def test_a_binary_that_cannot_be_executed_at_all_is_reported(self):
        """FileNotFoundError from every probe -- the nothing-installed machine.
        It is still an exit 0 report, not a crash."""
        from nubifer_cli import __version__

        fake = RecordingRun(raise_fnf=True)
        with patch.object(version.subprocess, "run", side_effect=fake):
            result = runner.invoke(version.app, ["--verbose"])
        assert result.exit_code == 0
        assert fake.calls == EXPECTED_PROBES
        assert _table_rows(result.output) == [
            ("nubifer-cli", __version__),
            ("Python", _PY),
        ] + [(name, "not installed") for name, _flag in EXPECTED_PROBES]

    def test_verbose_renders_the_titled_table_and_plain_mode_does_not(self):
        """The two arms are distinguishable: non-verbose prints exactly one line
        and no table, verbose prints the titled table under the right headers. A
        verbose run that fell through to the plain branch would still exit 0 and
        still name a version."""
        from nubifer_cli import __version__

        fake = ProbeTable({"pass": "1.7.4"})
        with patch.object(version.subprocess, "run", side_effect=fake):
            verbose = runner.invoke(version.app, ["--verbose"])
            plain = runner.invoke(version.app, [])
        assert "NubiferOS Component Versions" in verbose.output
        # Header cells, in order: swapping the two add_column calls labels the
        # name column "Version" and the version column "Component".
        assert _table_header(verbose.output) == ["Component", "Version"]
        assert "NubiferOS Component Versions" not in plain.output
        assert _table_rows(plain.output) == []
        # The plain arm prints the tool's name beside the number and nothing
        # else -- a bare version string does not say what it is the version of.
        assert plain.output.strip() == f"nubifer {__version__}"
        # The plain arm must not probe anything; only the verbose run did.
        assert fake.calls == EXPECTED_PROBES
