#!/usr/bin/env python3
"""
Offline unit tests for PassBackend in nubifer-creds (lines 27-162).

PassBackend is the pass/GPG storage layer: every credential this component
stores or reads goes through its command builders. Before these tests the
whole class was uncovered, so nothing proved the argv handed to `pass` --
and a pass command run with the wrong flags does a different thing and
still exits 0 (`insert` vs `insert -m`, `generate -n` vs `generate`,
`rm -f` on the wrong path).

SAFETY: no test here may touch a real password store.
  - HOME is redirected to a fresh temp dir, so `~/.password-store`,
    `~/.config/nubifer/audit.log` and the workspace JSON files all resolve
    inside that temp dir. PassBackend reaches the filesystem only through
    os.path.expanduser (nubifer-creds:41,43) and Path.home()
    (nubifer-creds:57), all three HOME-derived, and the patch is started
    before anything constructs a backend. The `.password-store` we create is
    an empty directory; __init__ only os.path.exists() it.
  - Every process-spawning entry point of the `subprocess` module is
    replaced for the whole of every test: `run` and `Popen` (the two
    boundaries PassBackend actually uses, nubifer-creds:69,84) get recording
    fakes that never spawn, and `call`, `check_call`, `check_output`,
    `getoutput`, `getstatusoutput` plus `os.system` get tripwires that fail
    the test loudly. So `pass`, `gpg` and `aws` can never be executed, not
    even by a future code path that bypasses _run_pass.
  - Note on scope: `nc.subprocess` IS the stdlib subprocess module object,
    not a module-local alias, so these patches are process-global for the
    duration of each test. That is broader than patching the module under
    test, i.e. strictly more conservative, and it is undone by addCleanup.
  - Importing nubifer-creds has no side effect beyond a sys.path.insert;
    main() is guarded by `if __name__ == "__main__"`.

Credential values are deliberately not in AWS key format so no secret
scanner mistakes them for real credentials (see the note in
test_credential_process_runtime.py).

TWO ASSERTIONS ARE DELIBERATELY LOOSER THAN THE HOUSE EXACT-ARGV RULE, and
both say so at the point of use: the `insert` flag set (defect: the single-
line and multiline inserts are missing `-f`, so overwriting an existing
credential aborts and is still audited as ADD) and the None-on-failure
return of _run_pass (defect: a failed read is swallowed silently). Pinning
either exactly would make the gate block the fix for a defect reported
alongside these tests.
"""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from datetime import datetime
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

# nubifer-creds has no .py extension - load it explicitly (same shape as
# tests/test_modern_auth.py and tests/test_credential_process_runtime.py).
_NC_PATH = str(Path(__file__).resolve().parent.parent / 'nubifer-creds')
_loader = SourceFileLoader('nubifer_creds', _NC_PATH)
_spec = importlib.util.spec_from_loader('nubifer_creds', _loader)
nc = importlib.util.module_from_spec(_spec)
_loader.exec_module(nc)

WS_ID = 'cred0123456789ab'          # >8 chars, so truncation is observable
FAKE_SECRET = 'not-a-real-secret-value-for-tests'

# `pass insert` is missing -f (see defects). A fix adds it; these are the
# argv shapes that remain correct either way. Anything else -- a dropped
# echo/multiline flag, a swapped subcommand, a stray argument -- fails.
INSERT_SINGLE_OK = (['insert', '-e'], ['insert', '-e', '-f'],
                    ['insert', '-f', '-e'])
INSERT_MULTI_OK = (['insert', '-m'], ['insert', '-m', '-f'],
                   ['insert', '-f', '-m'])


class _Recorder:
    """Collects the subprocess calls PassBackend makes, and answers them."""

    def __init__(self):
        self.calls = []            # list of SimpleNamespace(cmd, kwargs, stdin)
        self.stdout = ''
        self.stderr = ''
        self.returncode = 0
        self.missing_binary = False

    # -- the two boundaries PassBackend uses -----------------------------
    def fake_run(self, cmd, **kwargs):
        call = SimpleNamespace(cmd=[str(c) for c in cmd], kwargs=kwargs,
                               stdin=None, via='run')
        self.calls.append(call)
        if self.missing_binary:
            raise FileNotFoundError(2, 'No such file or directory', 'pass')
        if self.returncode != 0 and kwargs.get('check'):
            raise subprocess.CalledProcessError(
                self.returncode, call.cmd, output=self.stdout,
                stderr=self.stderr)
        return SimpleNamespace(returncode=self.returncode, stdout=self.stdout,
                               stderr=self.stderr)

    def fake_popen(self, cmd, **kwargs):
        call = SimpleNamespace(cmd=[str(c) for c in cmd], kwargs=kwargs,
                               stdin=None, via='popen')
        self.calls.append(call)
        if self.missing_binary:
            raise FileNotFoundError(2, 'No such file or directory', 'pass')
        return _FakeProc(self, call)

    # -- convenience ------------------------------------------------------
    @property
    def only_call(self):
        assert len(self.calls) == 1, f'expected 1 subprocess call, got {self.calls}'
        return self.calls[0]


class _FakeProc:
    """Stand-in for the Popen object; communicate() never spawns anything."""

    def __init__(self, recorder, call):
        self._recorder = recorder
        self._call = call
        self.returncode = recorder.returncode

    def communicate(self, input=None):
        self._call.stdin = input
        self.returncode = self._recorder.returncode
        return (self._recorder.stdout, self._recorder.stderr)


class PassBackendTestCase(unittest.TestCase):
    """Isolated HOME + fully faked/tripwired process boundary."""

    def setUp(self):
        self.tmp_home = tempfile.mkdtemp(prefix='nubifer-passbackend-')
        self.addCleanup(shutil.rmtree, self.tmp_home, True)

        self._env = mock.patch.dict(os.environ, {
            'HOME': self.tmp_home,
            'USER': 'testuser',
        })
        self._env.start()
        self.addCleanup(self._env.stop)
        for var in ('NUBIFER_WORKSPACE_ID', 'NUBIFER_WORKSPACE_NAME',
                    'PASSWORD_STORE_DIR', 'PASSWORD_STORE_GPG_OPTS'):
            os.environ.pop(var, None)

        self.home = Path(self.tmp_home)
        self.store = self.home / '.password-store'
        self.store.mkdir()                      # empty dir; pass never runs
        self.audit_log = self.home / '.config' / 'nubifer' / 'audit.log'
        self.workspaces = self.home / '.config' / 'nubifer' / 'workspaces'

        self.rec = _Recorder()
        for name, fn in (('run', self.rec.fake_run),
                         ('Popen', self.rec.fake_popen)):
            patcher = mock.patch.object(nc.subprocess, name, side_effect=fn)
            patcher.start()
            self.addCleanup(patcher.stop)

        # Tripwires: any OTHER way of starting a process fails the test
        # instead of running `pass`/`gpg`/`aws` for real.
        def _tripwire(name):
            def _boom(*args, **kwargs):
                raise AssertionError(
                    f'test tried to spawn a real process via {name}: '
                    f'{args!r} {kwargs!r}')
            return _boom

        for mod, name in ((nc.subprocess, 'call'),
                          (nc.subprocess, 'check_call'),
                          (nc.subprocess, 'check_output'),
                          (nc.subprocess, 'getoutput'),
                          (nc.subprocess, 'getstatusoutput'),
                          (nc.os, 'system')):
            patcher = mock.patch.object(mod, name,
                                        side_effect=_tripwire(name))
            patcher.start()
            self.addCleanup(patcher.stop)

    # -- helpers ----------------------------------------------------------
    def make_backend(self, workspace=None):
        """Construct PassBackend with stdout swallowed."""
        with contextlib.redirect_stdout(io.StringIO()):
            return nc.PassBackend(workspace)

    def write_workspace_file(self, workspace_id, data):
        self.workspaces.mkdir(parents=True, exist_ok=True)
        path = self.workspaces / f'{workspace_id}.json'
        path.write_text(json.dumps(data) if isinstance(data, (dict, list))
                        else data)
        return path

    def read_audit(self):
        if not self.audit_log.exists():
            return []
        return [l for l in self.audit_log.read_text().split('\n') if l]

    def audit_fields(self, index=0):
        """One audit record split into its six fields, each stripped."""
        entries = self.read_audit()
        self.assertGreater(len(entries), index,
                           f'no audit entry #{index} in {entries}')
        return [f.strip() for f in entries[index].split('|')]

    def assert_failure_is_not_reported_as_a_value(self, call, forbidden):
        """Run `call`; a failure must not come back as usable data.

        Returning None and raising are both acceptable reports of failure
        (the source currently returns None -- see the swallowed
        CalledProcessError defect -- and a fix that raises instead is an
        improvement, so this must not pin either one). Returning the
        process's partial output as though it were the credential is not
        acceptable, and that is what this asserts against.
        """
        try:
            result = call()
        except Exception:
            return None
        self.assertNotEqual(result, forbidden,
                            'failed pass command returned its partial output')
        self.assertFalse(result, f'failed pass command returned {result!r}')
        return result


# ---------------------------------------------------------------------------
# __init__: workspace scoping, paths, and the uninitialised-store guard
# ---------------------------------------------------------------------------
class InitTest(PassBackendTestCase):

    def test_defaults_to_the_default_workspace(self):
        """No override and no env: workspace is literally 'default'."""
        backend = self.make_backend()

        self.assertEqual(backend.workspace, 'default')
        self.assertEqual(backend.prefix, 'nubifer/default')
        self.assertEqual(backend.workspace_name, 'default')

    def test_workspace_comes_from_NUBIFER_WORKSPACE_ID(self):
        os.environ['NUBIFER_WORKSPACE_ID'] = WS_ID

        backend = self.make_backend()

        self.assertEqual(backend.workspace, WS_ID)
        # The prefix must key on the ID, never the display name: this is the
        # per-workspace isolation every credential path depends on.
        self.assertEqual(backend.prefix, f'nubifer/{WS_ID}')

    def test_explicit_workspace_overrides_the_environment(self):
        os.environ['NUBIFER_WORKSPACE_ID'] = 'env-workspace-id'

        backend = self.make_backend('arg-workspace-id')

        self.assertEqual(backend.workspace, 'arg-workspace-id')
        self.assertEqual(backend.prefix, 'nubifer/arg-workspace-id')

    def test_workspace_name_from_environment_when_not_overridden(self):
        os.environ['NUBIFER_WORKSPACE_ID'] = WS_ID
        os.environ['NUBIFER_WORKSPACE_NAME'] = 'Production'

        backend = self.make_backend()

        self.assertEqual(backend.workspace_name, 'Production')
        self.assertEqual(backend.prefix, f'nubifer/{WS_ID}')

    def test_explicit_workspace_ignores_the_environments_display_name(self):
        """NUBIFER_WORKSPACE_NAME describes the ACTIVE workspace.

        When the caller names a different workspace, that name is the wrong
        label for it: the name must come from that workspace's own file (or
        the truncated ID), or `creds list --workspace other` would print the
        active workspace's name over another workspace's credentials.
        """
        os.environ['NUBIFER_WORKSPACE_ID'] = 'env-workspace-id'
        os.environ['NUBIFER_WORKSPACE_NAME'] = 'Production'
        self.write_workspace_file(WS_ID, {'id': WS_ID, 'name': 'Staging'})

        backend = self.make_backend(WS_ID)

        self.assertEqual(backend.workspace_name, 'Staging')

    def test_explicit_workspace_without_a_file_does_not_borrow_the_env_name(self):
        os.environ['NUBIFER_WORKSPACE_NAME'] = 'Production'

        backend = self.make_backend(WS_ID)

        self.assertEqual(backend.workspace_name, WS_ID[:8])

    def test_workspace_name_falls_back_to_the_first_8_id_characters(self):
        os.environ['NUBIFER_WORKSPACE_ID'] = WS_ID

        backend = self.make_backend()

        self.assertEqual(backend.workspace_name, WS_ID[:8])
        self.assertEqual(backend.workspace_name, 'cred0123')

    def test_short_workspace_id_is_used_as_the_name_unshortened(self):
        os.environ['NUBIFER_WORKSPACE_ID'] = 'dev'

        backend = self.make_backend()

        self.assertEqual(backend.workspace_name, 'dev')

    def test_paths_are_rooted_in_the_users_home(self):
        backend = self.make_backend()

        self.assertEqual(backend.pass_dir, str(self.store))
        self.assertEqual(backend.audit_log, str(self.audit_log))

    def test_audit_directory_is_created_and_not_group_or_world_accessible(self):
        """It records which credentials were read; other users must not see it."""
        self.assertFalse(self.audit_log.parent.exists())

        self.make_backend()

        self.assertTrue(self.audit_log.parent.is_dir())
        mode = stat.S_IMODE(self.audit_log.parent.stat().st_mode)
        self.assertEqual(mode & 0o077, 0, f'audit dir mode {oct(mode)}')

    def test_uninitialised_store_exits_instead_of_continuing(self):
        """A missing store must stop the program, not read as 'no credentials'."""
        shutil.rmtree(self.store)

        with contextlib.redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(SystemExit) as ctx:
                nc.PassBackend()

        self.assertEqual(ctx.exception.code, 1)
        self.assertIn('pass init', out.getvalue())
        # Nothing was handed to pass before bailing out.
        self.assertEqual(self.rec.calls, [])


# ---------------------------------------------------------------------------
# _load_workspace_name
# ---------------------------------------------------------------------------
class LoadWorkspaceNameTest(PassBackendTestCase):

    def test_name_is_read_from_the_workspaces_json_file(self):
        self.write_workspace_file(WS_ID, {'id': WS_ID, 'name': 'Staging'})

        backend = self.make_backend(WS_ID)

        self.assertEqual(backend.workspace_name, 'Staging')

    def test_only_the_requested_workspaces_file_is_read(self):
        """A name must never be picked up from another workspace's file."""
        self.write_workspace_file('other-workspace-id', {'name': 'Other'})

        backend = self.make_backend(WS_ID)

        self.assertEqual(backend.workspace_name, WS_ID[:8])

    def test_file_without_a_name_key_falls_back_to_the_truncated_id(self):
        self.write_workspace_file(WS_ID, {'id': WS_ID, 'region': 'us-east-1'})

        backend = self.make_backend(WS_ID)

        self.assertEqual(backend.workspace_name, WS_ID[:8])

    def test_corrupt_json_falls_back_without_raising(self):
        self.write_workspace_file(WS_ID, '{ this is not json')

        backend = self.make_backend(WS_ID)

        self.assertEqual(backend.workspace_name, WS_ID[:8])

    def test_missing_file_falls_back_to_the_truncated_id(self):
        backend = self.make_backend(WS_ID)

        self.assertEqual(backend.workspace_name, WS_ID[:8])

    def test_reading_the_workspace_file_never_runs_a_subprocess(self):
        self.write_workspace_file(WS_ID, {'name': 'Staging'})

        self.make_backend(WS_ID)

        self.assertEqual(self.rec.calls, [])


# ---------------------------------------------------------------------------
# _run_pass: the single place a pass command line is executed
# ---------------------------------------------------------------------------
class RunPassTest(PassBackendTestCase):

    def test_command_is_pass_plus_the_given_args_and_output_is_stripped(self):
        backend = self.make_backend()
        self.rec.stdout = 'value-with-trailing-newline\n'

        result = backend._run_pass(['show', 'nubifer/default/thing'])

        self.assertEqual(self.rec.only_call.cmd,
                         ['pass', 'show', 'nubifer/default/thing'])
        self.assertEqual(result, 'value-with-trailing-newline')

    def test_read_path_captures_output_and_checks_the_exit_status(self):
        """Without capture_output a secret would land on the terminal;
        without check=True a failed read would return '' as if it succeeded."""
        backend = self.make_backend()

        backend._run_pass(['show', 'nubifer/default/thing'])

        call = self.rec.only_call
        self.assertEqual(call.via, 'run')
        self.assertIs(call.kwargs.get('capture_output'), True)
        self.assertIs(call.kwargs.get('text'), True)
        self.assertIs(call.kwargs.get('check'), True)
        # argv form, not a shell string: no shell=True anywhere.
        self.assertIsInstance(call.cmd, list)
        self.assertNotIn('shell', call.kwargs)

    def test_nonzero_exit_does_not_return_the_partial_output(self):
        backend = self.make_backend()
        self.rec.returncode = 1
        self.rec.stdout = 'partial'

        self.assert_failure_is_not_reported_as_a_value(
            lambda: backend._run_pass(['show', 'nubifer/default/missing']),
            'partial')

    def test_input_data_is_written_to_stdin_over_a_pipe(self):
        backend = self.make_backend()
        self.rec.stdout = 'ok'

        result = backend._run_pass(['insert', '-m', 'nubifer/default/thing'],
                                   input_data=FAKE_SECRET)

        call = self.rec.only_call
        self.assertEqual(call.via, 'popen')
        self.assertEqual(call.cmd, ['pass', 'insert', '-m',
                                    'nubifer/default/thing'])
        self.assertEqual(call.stdin, FAKE_SECRET)
        self.assertIs(call.kwargs.get('stdin'), subprocess.PIPE)
        self.assertIs(call.kwargs.get('stdout'), subprocess.PIPE)
        self.assertIs(call.kwargs.get('stderr'), subprocess.PIPE)
        self.assertIs(call.kwargs.get('text'), True)
        # The write path returns raw stdout (it is not a value to be read).
        self.assertEqual(result, 'ok')

    def test_failed_write_reports_on_stderr_without_echoing_the_secret(self):
        backend = self.make_backend()
        self.rec.returncode = 1
        self.rec.stderr = 'gpg: decryption failed'
        self.rec.stdout = 'partial'

        buf = io.StringIO()
        out = io.StringIO()
        with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(out):
            self.assert_failure_is_not_reported_as_a_value(
                lambda: backend._run_pass(['insert', '-e', 'nubifer/default/x'],
                                          input_data=FAKE_SECRET),
                'partial')

        # A failed write must be visible, and on stderr: stdout is where the
        # CLI prints results, and a diagnostic there can be parsed as one.
        self.assertIn('gpg: decryption failed', buf.getvalue())
        self.assertNotIn('gpg: decryption failed', out.getvalue())
        # The diagnostic must not echo the secret being stored.
        self.assertNotIn(FAKE_SECRET, buf.getvalue())

    def test_missing_pass_binary_exits_on_the_read_path(self):
        """'pass is not installed' must never be reported as a result."""
        backend = self.make_backend()
        self.rec.missing_binary = True

        with contextlib.redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(SystemExit) as ctx:
                backend._run_pass(['show', 'nubifer/default/thing'])

        self.assertEqual(ctx.exception.code, 1)
        self.assertIn('not found', out.getvalue())

    def test_missing_pass_binary_exits_on_the_write_path(self):
        backend = self.make_backend()
        self.rec.missing_binary = True

        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                backend._run_pass(['insert', '-e', 'nubifer/default/thing'],
                                  input_data=FAKE_SECRET)

        self.assertEqual(ctx.exception.code, 1)


# ---------------------------------------------------------------------------
# add_credential
# ---------------------------------------------------------------------------
class AddCredentialTest(PassBackendTestCase):

    def test_single_line_insert_argv(self):
        os.environ['NUBIFER_WORKSPACE_ID'] = WS_ID
        backend = self.make_backend()

        backend.add_credential('cloud/aws/prod/access-key-id', FAKE_SECRET)

        call = self.rec.only_call
        self.assertEqual(call.cmd[0], 'pass')
        self.assertEqual(call.cmd[-1],
                         f'nubifer/{WS_ID}/cloud/aws/prod/access-key-id')
        # Flags asserted against the small set that is correct with or
        # without the missing -f (see the defect note in the module
        # docstring); -m here would store the doubled value as the secret.
        self.assertIn(call.cmd[1:-1], INSERT_SINGLE_OK, call.cmd)

    def test_multiline_insert_uses_m_and_sends_the_value_verbatim(self):
        os.environ['NUBIFER_WORKSPACE_ID'] = WS_ID
        backend = self.make_backend()
        blob = 'line one\nline two\nline three'

        backend.add_credential('cloud/gcp/prod/key-file', blob, multiline=True)

        call = self.rec.only_call
        self.assertEqual(call.cmd[0], 'pass')
        self.assertEqual(call.cmd[-1],
                         f'nubifer/{WS_ID}/cloud/gcp/prod/key-file')
        self.assertIn(call.cmd[1:-1], INSERT_MULTI_OK, call.cmd)
        # -m reads until EOF: a multi-line blob must arrive unaltered, or the
        # stored service-account key is truncated.
        self.assertEqual(call.stdin, blob)

    def test_multiline_and_single_line_use_different_flags(self):
        """The two modes must not collapse into one another."""
        backend = self.make_backend('alpha')

        backend.add_credential('api/one', FAKE_SECRET)
        backend.add_credential('api/two', FAKE_SECRET, multiline=True)

        single, multi = self.rec.calls[0].cmd, self.rec.calls[1].cmd
        self.assertIn('-e', single)
        self.assertNotIn('-m', single)
        self.assertIn('-m', multi)
        self.assertNotIn('-e', multi)

    def test_secret_is_sent_on_stdin_and_never_on_the_command_line(self):
        """argv is world-readable via /proc; the secret must stay off it."""
        backend = self.make_backend()

        backend.add_credential('cloud/aws/prod/secret-access-key', FAKE_SECRET)

        call = self.rec.only_call
        for arg in call.cmd:
            self.assertNotIn(FAKE_SECRET, arg)
        self.assertIsNotNone(call.stdin)
        self.assertEqual(call.stdin.split('\n')[0], FAKE_SECRET)

    def test_path_is_scoped_to_the_workspace_prefix(self):
        backend = self.make_backend('alpha')

        backend.add_credential('api/github', FAKE_SECRET)

        self.assertEqual(self.rec.only_call.cmd[-1], 'nubifer/alpha/api/github')

    def test_successful_add_is_audited_without_the_secret(self):
        os.environ['NUBIFER_WORKSPACE_ID'] = WS_ID
        backend = self.make_backend()

        backend.add_credential('api/github', FAKE_SECRET)

        entries = self.read_audit()
        self.assertEqual(len(entries), 1)
        fields = self.audit_fields()
        # timestamp | user | workspace | action | path | details
        self.assertEqual(fields[1], 'testuser')
        self.assertEqual(fields[2], WS_ID)
        self.assertEqual(fields[3], 'ADD')
        self.assertEqual(fields[4], f'nubifer/{WS_ID}/api/github')
        self.assertNotIn(FAKE_SECRET, entries[0])


# ---------------------------------------------------------------------------
# get_credential
# ---------------------------------------------------------------------------
class GetCredentialTest(PassBackendTestCase):

    def test_show_argv_is_exact_and_value_is_returned(self):
        os.environ['NUBIFER_WORKSPACE_ID'] = WS_ID
        backend = self.make_backend()
        self.rec.stdout = f'{FAKE_SECRET}\n'

        value = backend.get_credential('cloud/aws/prod/access-key-id')

        self.assertEqual(
            self.rec.only_call.cmd,
            ['pass', 'show',
             f'nubifer/{WS_ID}/cloud/aws/prod/access-key-id'])
        self.assertEqual(value, FAKE_SECRET)

    def test_another_workspaces_credential_is_not_reachable(self):
        """Two backends must build two different pass paths for one name."""
        alpha = self.make_backend('alpha')
        beta = self.make_backend('beta')
        self.rec.stdout = FAKE_SECRET

        alpha.get_credential('api/github')
        beta.get_credential('api/github')

        self.assertEqual(self.rec.calls[0].cmd[-1], 'nubifer/alpha/api/github')
        self.assertEqual(self.rec.calls[1].cmd[-1], 'nubifer/beta/api/github')

    def test_successful_read_is_audited_as_ACCESS(self):
        backend = self.make_backend('alpha')
        self.rec.stdout = FAKE_SECRET

        backend.get_credential('api/github')

        entries = self.read_audit()
        self.assertEqual(len(entries), 1)
        fields = self.audit_fields()
        self.assertEqual(fields[3], 'ACCESS')
        self.assertEqual(fields[4], 'nubifer/alpha/api/github')
        self.assertNotIn(FAKE_SECRET, entries[0])

    def test_missing_credential_is_not_audited_as_a_read(self):
        """No read happened, so the audit trail must not claim one did."""
        backend = self.make_backend('alpha')
        self.rec.returncode = 1
        self.rec.stdout = 'partial'

        self.assert_failure_is_not_reported_as_a_value(
            lambda: backend.get_credential('api/absent'), 'partial')

        self.assertEqual(self.read_audit(), [])


# ---------------------------------------------------------------------------
# list_credentials
# ---------------------------------------------------------------------------
class ListCredentialsTest(PassBackendTestCase):

    def test_ls_argv_without_subpath_is_the_workspace_prefix(self):
        os.environ['NUBIFER_WORKSPACE_ID'] = WS_ID
        backend = self.make_backend()
        self.rec.stdout = ''

        backend.list_credentials()

        self.assertEqual(self.rec.only_call.cmd,
                         ['pass', 'ls', f'nubifer/{WS_ID}'])

    def test_ls_argv_with_subpath_is_appended_to_the_prefix(self):
        backend = self.make_backend('alpha')
        self.rec.stdout = ''

        backend.list_credentials('cloud/aws')

        self.assertEqual(self.rec.only_call.cmd,
                         ['pass', 'ls', 'nubifer/alpha/cloud/aws'])

    def test_tree_entries_are_parsed_into_names(self):
        backend = self.make_backend('alpha')
        self.rec.stdout = (
            'nubifer/alpha/cloud/aws/prod\n'
            '├── access-key-id\n'
            '└── secret-access-key\n'
        )

        self.assertEqual(backend.list_credentials('cloud/aws/prod'),
                         ['access-key-id', 'secret-access-key'])

    def test_header_line_without_tree_glyphs_is_not_a_credential(self):
        backend = self.make_backend('alpha')
        self.rec.stdout = 'nubifer/alpha/api\n├── github\n'

        self.assertEqual(backend.list_credentials('api'), ['github'])

    def test_names_ending_in_a_slash_are_excluded(self):
        backend = self.make_backend('alpha')
        self.rec.stdout = (
            'nubifer/alpha\n'
            '├── cloud/\n'
            '└── github\n'
        )

        self.assertEqual(backend.list_credentials(), ['github'])

    def test_empty_store_listing_returns_an_empty_list(self):
        backend = self.make_backend('alpha')
        self.rec.stdout = ''

        self.assertEqual(backend.list_credentials(), [])

    def test_missing_pass_binary_during_list_exits_rather_than_returning_empty(self):
        """'pass is not installed' must not be answered with [].

        This covers ONLY the missing-binary case, which _run_pass does
        distinguish by exiting. The other unreadable-store cases -- a locked
        gpg-agent, a store encrypted to another key -- come back as a
        nonzero exit and ARE silently turned into [] today; that is reported
        as a defect rather than pinned here, so do not read this test as
        proving them.
        """
        backend = self.make_backend('alpha')
        self.rec.missing_binary = True

        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                backend.list_credentials()

        self.assertEqual(ctx.exception.code, 1)


# ---------------------------------------------------------------------------
# remove_credential / generate_credential
# ---------------------------------------------------------------------------
class RemoveAndGenerateTest(PassBackendTestCase):

    def test_remove_argv_is_exact_and_scoped(self):
        os.environ['NUBIFER_WORKSPACE_ID'] = WS_ID
        backend = self.make_backend()

        backend.remove_credential('cloud/aws/prod/access-key-id')

        # -f suppresses the interactive prompt; without the exact path this
        # deletes the wrong entry and still exits 0.
        self.assertEqual(
            self.rec.only_call.cmd,
            ['pass', 'rm', '-f',
             f'nubifer/{WS_ID}/cloud/aws/prod/access-key-id'])

    def test_remove_is_audited(self):
        backend = self.make_backend('alpha')

        backend.remove_credential('api/github')

        fields = self.audit_fields()
        self.assertEqual(fields[3], 'REMOVE')
        self.assertEqual(fields[4], 'nubifer/alpha/api/github')

    def test_generate_argv_uses_no_symbols_and_the_default_length(self):
        os.environ['NUBIFER_WORKSPACE_ID'] = WS_ID
        backend = self.make_backend()

        backend.generate_credential('api/service-token')

        # -n = no symbols; the length must be the last argument, as a string.
        call = self.rec.only_call
        self.assertEqual(
            call.cmd,
            ['pass', 'generate', '-n',
             f'nubifer/{WS_ID}/api/service-token', '32'])
        # pass generates the value itself: nothing is piped in, so this must
        # go through subprocess.run and not the Popen/stdin branch.
        self.assertEqual(call.via, 'run')
        self.assertIsNone(call.stdin)

    def test_generate_passes_the_requested_length(self):
        backend = self.make_backend('alpha')

        backend.generate_credential('api/service-token', 64)

        self.assertEqual(self.rec.only_call.cmd,
                         ['pass', 'generate', '-n',
                          'nubifer/alpha/api/service-token', '64'])

    def test_generate_is_audited(self):
        backend = self.make_backend('alpha')

        backend.generate_credential('api/service-token')

        fields = self.audit_fields()
        self.assertEqual(fields[3], 'GENERATE')
        self.assertEqual(fields[4], 'nubifer/alpha/api/service-token')


# ---------------------------------------------------------------------------
# Audit log format (shared by every mutating operation)
# ---------------------------------------------------------------------------
class AuditLogTest(PassBackendTestCase):

    def test_entries_are_appended_not_overwritten(self):
        backend = self.make_backend('alpha')
        self.rec.stdout = FAKE_SECRET

        backend.get_credential('api/one')
        backend.get_credential('api/two')

        entries = self.read_audit()
        self.assertEqual(len(entries), 2)
        self.assertIn('nubifer/alpha/api/one', entries[0])
        self.assertIn('nubifer/alpha/api/two', entries[1])

    def test_entry_has_six_pipe_separated_fields(self):
        backend = self.make_backend('alpha')

        backend.remove_credential('api/github')

        self.assertEqual(len(self.read_audit()[0].split('|')), 6)

    def test_entry_starts_with_a_parseable_timestamp_of_now(self):
        """Without a usable time the log is forensically worthless, and an
        empty or constant field 0 still leaves six fields behind."""
        backend = self.make_backend('alpha')
        before = datetime.now().replace(microsecond=0)

        backend.remove_credential('api/github')

        stamp = datetime.fromisoformat(self.audit_fields()[0])
        after = datetime.now()
        self.assertGreaterEqual(stamp, before)
        self.assertLessEqual(stamp, after)

    def test_unknown_user_is_recorded_rather_than_omitted(self):
        os.environ.pop('USER', None)
        backend = self.make_backend('alpha')

        backend.remove_credential('api/github')

        self.assertEqual(self.audit_fields()[1], 'unknown')

    def test_audit_records_the_workspace_id_not_the_display_name(self):
        """The ID is what scopes the pass path, so it is what must be logged."""
        self.write_workspace_file(WS_ID, {'name': 'Production'})
        backend = self.make_backend(WS_ID)
        self.assertEqual(backend.workspace_name, 'Production')

        backend.remove_credential('api/github')

        self.assertEqual(self.audit_fields()[2], WS_ID)

    def test_details_are_recorded_in_the_last_field(self):
        backend = self.make_backend('alpha')

        backend._audit_log_entry('ACCESS', 'nubifer/alpha/api/github',
                                 'via credential_process')

        fields = self.audit_fields()
        self.assertEqual(fields[4], 'nubifer/alpha/api/github')
        self.assertEqual(fields[5], 'via credential_process')

    def test_audit_file_is_written_under_the_users_config_dir(self):
        backend = self.make_backend('alpha')

        backend.remove_credential('api/github')

        self.assertTrue(self.audit_log.is_file())
        self.assertEqual(Path(backend.audit_log), self.audit_log)


if __name__ == '__main__':
    unittest.main()


class ShredAndFailureReportingTestCase(PassBackendTestCase):
    """Written AFTER the fixes, because mutation testing showed the fixes had no
    test that could fail. Three mutants stayed green: add_credential always
    returning True, add_gcp_credentials shredding the key when the store failed,
    and _shred_file degrading to a plain unlink. A fix nothing can catch is the
    defect this repo exists to remove."""

    def test_add_credential_returns_false_and_says_so_when_pass_fails(self):
        self.rec.returncode = 1          # pass rejected the write
        backend = nc.PassBackend()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            ok = backend.add_credential('cloud/aws/p/access-key-id', FAKE_SECRET)
        self.assertFalse(ok, 'a failed pass write must not report success')
        self.assertIn('Failed to store credential', err.getvalue())

    def test_a_failed_write_is_not_audited_as_added(self):
        """The audit log must not record a credential that does not exist."""
        self.rec.returncode = 1
        backend = nc.PassBackend()
        with contextlib.redirect_stderr(io.StringIO()):
            backend.add_credential('cloud/aws/p/access-key-id', FAKE_SECRET)
        logged = self.audit_log.read_text() if self.audit_log.exists() else ''
        self.assertNotIn('ADD', logged)

    def test_successful_write_returns_true_and_is_audited(self):
        self.rec.returncode = 0
        backend = nc.PassBackend()
        self.assertTrue(backend.add_credential('cloud/aws/p/access-key-id', FAKE_SECRET))
        self.assertIn('ADD', self.audit_log.read_text())

    def test_shred_overwrites_the_bytes_before_unlinking(self):
        """A plain unlink leaves the plaintext recoverable.

        This captures the file's CONTENT at the moment of unlink and asserts it
        no longer matches the original. An earlier version of this test only
        asserted the file was opened for binary rewrite, which stayed green when
        the overwrite loop was mutated to zero passes -- the `with open(...)`
        still runs. Asserting the open is asserting a mechanism; asserting the
        bytes is asserting the behaviour.
        """
        victim = self.home / 'key.json'
        original = b'{"private_key": "' + b'A' * 512 + b'"}'
        victim.write_bytes(original)
        at_unlink = {}
        real_remove = os.remove

        def spy_remove(path):
            if str(path) == str(victim):
                at_unlink['bytes'] = pathlib_read(path)
            return real_remove(path)

        def pathlib_read(p):
            with open(p, 'rb') as fh:
                return fh.read()

        with mock.patch.object(nc.os, 'remove', spy_remove):
            self.assertTrue(nc._shred_file(str(victim)))
        self.assertFalse(victim.exists(), 'file must still be removed')
        self.assertIn('bytes', at_unlink, 'os.remove was never reached')
        self.assertNotEqual(at_unlink['bytes'], original,
                            'the plaintext was still on disk when it was unlinked')
        self.assertEqual(len(at_unlink['bytes']), len(original),
                         'overwrite must cover the whole file')
        # The distinctive payload must be GONE, not merely perturbed. Asserting
        # only inequality stayed green when the overwrite was mutated to write a
        # single byte: byte 0 changed, 512 bytes of key did not.
        self.assertNotIn(b'A' * 512, at_unlink['bytes'],
                         'the key body survived the overwrite')

    def test_shred_reports_failure_rather_than_claiming_success(self):
        """An unwritable path must return False so the caller cannot print
        'overwritten and removed' for something still on disk."""
        self.assertFalse(nc._shred_file(str(self.home / 'does-not-exist.json')))
