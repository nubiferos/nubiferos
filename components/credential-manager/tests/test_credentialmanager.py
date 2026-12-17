#!/usr/bin/env python3
"""
Offline unit tests for CredentialManager in nubifer-creds (lines 163-330):
the orchestration layer above PassBackend.

What these tests are for: every method here turns a (workspace, provider,
name) triple into a `pass` path. A wrong path is not a crash - it silently
reads or writes a *different workspace's* credential and still exits 0. So
the assertions here are on the EXACT argv handed to `pass`, on the EXACT
keyword arguments of the two subprocess calls (dropping `capture_output`
makes every read crash on `None.strip()`; dropping `stdin=PIPE` means the
secret is never delivered at all), and on the value fed to each insert (a
swapped access-key/secret pair stores two valid-looking secrets in the
wrong slots and nothing ever reports it).

Store FAILURE is modelled too, not just "the entry is not there": a missing
`pass` binary must never read as "no credentials found". That is the one
unreadable-store case nubifer-creds already handles correctly (SystemExit
from _run_pass's FileNotFoundError branch), so asserting it pins correct
behaviour rather than a defect. The cases it handles WRONGLY - a failed
`pass insert` still printing the success banner, a non-zero `pass show`
being indistinguishable from a missing entry - are deliberately NOT
asserted here; they are reported as defects instead.

SAFETY
------
Nothing here may touch a real credential store:
  * HOME is a temp dir for the whole test case, so PassBackend's
    ~/.password-store and ~/.config/nubifer/audit.log (os.path.expanduser),
    _load_workspace_name's workspace JSON and TokenCache's
    ~/.config/nubiferos (Path.home()) all resolve inside it. The
    .password-store directory is created empty only so PassBackend's init
    check passes; no .gpg file is ever written.
  * nc.subprocess.run and nc.subprocess.Popen are both replaced on the real
    subprocess module object, so `pass`, `gpg` and `aws` are never
    executed - and the double RAISES AssertionError on any argv whose
    program is not `pass`, so a mutation that shelled out to gpg/aws fails
    the test instead of running. TestIsolation proves the guard fires.
  * the token_cache module is a fake in sys.modules for every STS test but
    one. The exception
    (test_sts_branch_imports_the_real_token_cache_from_src) imports the
    component's real src/token_cache.py, which touches only SQLite under
    the temp HOME - no boto3, no STS, no network, no credential store.

Credential values are obviously-fake strings, deliberately not in AWS key
format, so no secret scanner mistakes them for real keys (same reasoning as
tests/test_credential_process_runtime.py).
"""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import types
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest import mock

# nubifer-creds has no .py extension - load it explicitly (same shape as
# tests/test_modern_auth.py and tests/test_credential_process_runtime.py).
_NC_PATH = str(Path(__file__).resolve().parent.parent / 'nubifer-creds')
_loader = SourceFileLoader('nubifer_creds', _NC_PATH)
_spec = importlib.util.spec_from_loader('nubifer_creds', _loader)
nc = importlib.util.module_from_spec(_spec)
_loader.exec_module(nc)

COMPONENT_DIR = Path(_NC_PATH).resolve().parent

# Workspace ids are opaque hex in production; two distinct ones are needed to
# prove scoping actually selects between them.
WS = 'cred0123456789ab'
OTHER_WS = 'beef0123456789ab'

# Deliberately NOT in AWS credential format.
FAKE_KEY_ID = 'test-access-key-id-not-a-real-key'
FAKE_SECRET = 'test-secret-access-key-not-a-real-secret'
FAKE_TENANT = 'test-tenant-id-not-a-real-tenant'
FAKE_CLIENT_ID = 'test-client-id-not-a-real-client'
FAKE_CLIENT_SECRET = 'test-client-secret-not-a-real-secret'
FAKE_TOKEN = 'test-api-token-not-a-real-token'

# The exact keyword arguments PassBackend._run_pass passes. These are not
# cosmetic:
#   capture_output=True -> without it CompletedProcess.stdout is None and
#       `result.stdout.strip()` raises AttributeError on every read.
#   text=True           -> without it everything is bytes.
#   check=True          -> without it a failed `pass show` returns '' instead
#       of raising, so "missing entry" and "GPG failed" collapse.
#   stdin=PIPE          -> without it communicate(input=...) delivers nothing
#       and `pass insert` reads the inherited terminal.
EXPECTED_RUN_KWARGS = {'capture_output': True, 'text': True, 'check': True}
EXPECTED_POPEN_KWARGS = {'stdin': subprocess.PIPE, 'stdout': subprocess.PIPE,
                         'stderr': subprocess.PIPE, 'text': True}


def pass_path(*parts, workspace=WS):
    """The pass path PassBackend builds: nubifer/<workspace>/<parts...>."""
    return '/'.join(('nubifer', workspace) + parts)


class _FakeProc:
    """Stand-in for subprocess.Popen as _run_pass uses it."""

    def __init__(self, store, argv, returncode=0, stdout=''):
        self._store = store
        self._argv = argv
        self.returncode = returncode
        self._stdout = stdout

    def communicate(self, input=None):
        self._store.record(self._argv, input)
        return self._stdout, ''


class FakePassStore:
    """Records `pass` invocations; answers reads from an in-memory map.

    Mirrors the two call shapes in PassBackend._run_pass:
      * subprocess.run([...], capture_output=True, text=True, check=True)
        -> show / ls / rm / generate (and any insert with empty input)
      * subprocess.Popen([...], stdin=PIPE, ...) + communicate(input=...)
        -> insert
    Both doubles assert the keyword arguments, so a call-shape mutation
    fails here rather than shipping.

    Failure modes modelled:
      * `missing_binary` -> FileNotFoundError, as when `pass` is not
        installed (this is the unreadable-store case the source handles).
      * a `show`/`ls` of an unknown path -> CalledProcessError, exactly as
        `pass` exits non-zero for an entry that is not in the store.
    """

    def __init__(self):
        self.calls = []        # [(argv, stdin_or_None)]
        self.entries = {}      # pass path -> value
        self.ls_output = {}    # pass path -> `pass ls` tree text
        self.missing_binary = False
        self.observers = []    # fn(argv, stdin) called at each invocation

    # -- recording ---------------------------------------------------------

    def record(self, argv, stdin):
        self.calls.append((list(argv), stdin))
        for observer in self.observers:
            observer(list(argv), stdin)

    @property
    def argvs(self):
        return [argv for argv, _ in self.calls]

    def stdin_for(self, argv):
        """The raw stdin of the call with exactly this argv."""
        for recorded, stdin in self.calls:
            if recorded == argv:
                return stdin
        raise AssertionError(f'no pass call matching {argv}; got {self.argvs}')

    def value_for(self, argv):
        """The credential value an echo-mode insert delivered.

        `pass insert -e` consumes ONE line, so the value is the first line of
        stdin. Reading it this way - rather than asserting the whole buffer
        everywhere - is what catches a transposed key/secret pair without
        also freezing the vestigial second copy that add_credential writes.
        One test (test_echo_insert_stdin_is_the_value_twice) owns that
        doubling, so fixing it breaks one test, not every test.
        """
        stdin = self.stdin_for(argv)
        if stdin is None:
            raise AssertionError(f'pass call {argv} received no stdin at all')
        return stdin.split('\n')[0]

    # -- subprocess doubles ------------------------------------------------

    def _guard(self, cmd, kwargs, expected):
        argv = [str(c) for c in cmd]
        if not argv or argv[0] != 'pass':
            # Nothing in CredentialManager may shell out to gpg/aws/anything
            # else. Fail loudly rather than let a real binary run.
            raise AssertionError(f'unexpected subprocess in test: {argv}')
        for key, want in expected.items():
            if kwargs.get(key) != want:
                raise AssertionError(
                    f'`pass` invoked without {key}={want!r} '
                    f'(got {kwargs.get(key)!r}) for {argv}')
        if self.missing_binary:
            raise FileNotFoundError(2, 'No such file or directory', 'pass')
        return argv

    def run(self, cmd, **kwargs):
        argv = self._guard(cmd, kwargs, EXPECTED_RUN_KWARGS)
        self.record(argv, None)
        verb = argv[1] if len(argv) > 1 else ''
        if verb == 'show':
            path = argv[2]
            if path not in self.entries:
                raise subprocess.CalledProcessError(1, argv)
            return mock.Mock(returncode=0, stdout=self.entries[path] + '\n',
                             stderr='')
        if verb == 'ls':
            path = argv[2]
            if path not in self.ls_output:
                raise subprocess.CalledProcessError(1, argv)
            return mock.Mock(returncode=0, stdout=self.ls_output[path],
                             stderr='')
        if verb == 'rm':
            path = argv[-1]
            if path not in self.entries:
                raise subprocess.CalledProcessError(1, argv)
            del self.entries[path]
            return mock.Mock(returncode=0, stdout='', stderr='')
        return mock.Mock(returncode=0, stdout='', stderr='')

    def popen(self, cmd, **kwargs):
        argv = self._guard(cmd, kwargs, EXPECTED_POPEN_KWARGS)
        return _FakeProc(self, argv)


class CredentialManagerTestCase(unittest.TestCase):
    """Base: temp HOME, faked `pass`, no token cache, no real store."""

    def setUp(self):
        self.tmp_home = tempfile.mkdtemp(prefix='nubifer-creds-test-home-')
        self.addCleanup(shutil.rmtree, self.tmp_home, ignore_errors=True)

        self._env = mock.patch.dict(os.environ, {'HOME': self.tmp_home,
                                                 'USER': 'testuser'},
                                    clear=False)
        self._env.start()
        self.addCleanup(self._env.stop)
        for stale in ('NUBIFER_WORKSPACE_ID', 'NUBIFER_WORKSPACE_NAME',
                      'PASSWORD_STORE_DIR'):
            os.environ.pop(stale, None)

        # PassBackend.__init__ exits unless ~/.password-store exists. An empty
        # directory is enough; no credential material is ever written to it.
        self.fake_store_dir = Path(self.tmp_home) / '.password-store'
        self.fake_store_dir.mkdir()

        self.workspace_dir = Path(self.tmp_home) / '.config' / 'nubifer' / 'workspaces'
        self.audit_log = Path(self.tmp_home) / '.config' / 'nubifer' / 'audit.log'

        self.store = FakePassStore()
        for name, double in (('run', self.store.run),
                             ('Popen', self.store.popen)):
            patcher = mock.patch.object(nc.subprocess, name, side_effect=double)
            patcher.start()
            self.addCleanup(patcher.stop)

    # -- helpers ----------------------------------------------------------

    def manager(self, workspace=None, active=WS):
        """Build a CredentialManager.

        `active` is exported as NUBIFER_WORKSPACE_ID (what a workspace shell
        does); `workspace` is the explicit -w override.
        """
        if active is None:
            os.environ.pop('NUBIFER_WORKSPACE_ID', None)
        else:
            os.environ['NUBIFER_WORKSPACE_ID'] = active
        with contextlib.redirect_stdout(io.StringIO()):
            return nc.CredentialManager(workspace=workspace)

    @staticmethod
    def quiet(fn, *args, **kwargs):
        """Run fn, capturing its stdout; returns (result, printed_text)."""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            result = fn(*args, **kwargs)
        return result, buf.getvalue()

    @staticmethod
    def quiet_raises(exc, fn, *args, **kwargs):
        """Run fn expecting `exc`; returns the printed text."""
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                fn(*args, **kwargs)
        except exc:
            return buf.getvalue()
        raise AssertionError(f'{fn} did not raise {exc.__name__}; '
                             f'printed {buf.getvalue()!r}')

    def write_workspace(self, workspace_id=WS, name='prod-account'):
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        (self.workspace_dir / f'{workspace_id}.json').write_text(
            json.dumps({'workspace_id': workspace_id, 'name': name}))

    def audit_fields(self):
        """Audit lines split into their pipe-separated fields.

        Format (PassBackend._audit_log_entry):
            <timestamp> | <user> | <workspace> | <action> | <path> | <details>
        """
        if not self.audit_log.exists():
            return []
        return [line.split(' | ')
                for line in self.audit_log.read_text().splitlines() if line]

    def fake_token_cache(self, enabled=True):
        """A token_cache module double that records enable_token_mode args."""
        calls = []
        module = types.ModuleType('token_cache')

        class TokenCache:
            def __init__(self, *a, **kw):
                pass

            def enable_token_mode(self, workspace, provider, credential_name,
                                  duration_seconds=3600):
                calls.append((workspace, provider, credential_name,
                              duration_seconds))
                return enabled

        module.TokenCache = TokenCache
        return module, calls


# ---------------------------------------------------------------------------
# Safety invariants - these are tripwires, not behaviour claims
# ---------------------------------------------------------------------------

class TestIsolation(CredentialManagerTestCase):

    def test_every_path_the_code_builds_resolves_inside_the_temp_home(self):
        """If HOME redirection ever stops working, fail here, loudly."""
        manager = self.manager()

        self.assertEqual(manager.backend.pass_dir, str(self.fake_store_dir))
        self.assertTrue(manager.backend.pass_dir.startswith(self.tmp_home))
        self.assertTrue(manager.backend.audit_log.startswith(self.tmp_home))
        # os.path.expanduser (PassBackend) and Path.home()
        # (_load_workspace_name, TokenCache) must agree on the temp HOME.
        self.assertEqual(os.path.expanduser('~'), self.tmp_home)
        self.assertEqual(str(Path.home()), self.tmp_home)

    def test_the_subprocess_guard_rejects_any_program_other_than_pass(self):
        """The guard is what stops a mutation shelling out to gpg/aws."""
        with self.assertRaises(AssertionError):
            nc.subprocess.run(['gpg', '--version'], capture_output=True,
                              text=True, check=True)
        with self.assertRaises(AssertionError):
            nc.subprocess.Popen(['aws', 'sts', 'get-caller-identity'],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        self.assertEqual(self.store.calls, [])

    def test_a_full_add_read_remove_cycle_writes_nothing_into_the_store_dir(self):
        manager = self.manager()
        self.quiet(manager.add_aws_credentials, 'default', FAKE_KEY_ID,
                   FAKE_SECRET, enable_sts=False)
        self.store.entries[pass_path('cloud', 'aws', 'default', 'access-key-id')] = FAKE_KEY_ID
        self.quiet(manager.get_aws_credentials, 'default')
        self.quiet(manager.remove_credential, 'cloud/aws/default/access-key-id')

        self.assertEqual(list(self.fake_store_dir.rglob('*')), [],
                         'a test wrote into the password store directory')
        # The only file the cycle may create is the audit log, under HOME.
        self.assertTrue(self.audit_log.exists())


# ---------------------------------------------------------------------------
# Workspace scoping - which credential path gets used
# ---------------------------------------------------------------------------

class TestWorkspaceScoping(CredentialManagerTestCase):

    def test_writes_land_under_the_active_workspace_id(self):
        manager = self.manager(active=WS)

        self.quiet(manager.add_aws_credentials, 'prod', FAKE_KEY_ID,
                   FAKE_SECRET, enable_sts=False)

        self.assertEqual(self.store.argvs, [
            ['pass', 'insert', '-e', '-f',
             pass_path('cloud', 'aws', 'prod', 'access-key-id')],
            ['pass', 'insert', '-e', '-f',
             pass_path('cloud', 'aws', 'prod', 'secret-access-key')],
        ])

    def test_explicit_workspace_overrides_the_environment(self):
        """`add -w <other>` must write to <other>, never the active workspace."""
        manager = self.manager(workspace=OTHER_WS, active=WS)

        self.quiet(manager.add_aws_credentials, 'prod', FAKE_KEY_ID,
                   FAKE_SECRET, enable_sts=False)

        self.assertEqual(manager.backend.workspace, OTHER_WS)
        for argv in self.store.argvs:
            self.assertIn(f'nubifer/{OTHER_WS}/', argv[-1])
            self.assertNotIn(WS, argv[-1])

    def test_reads_are_scoped_and_another_workspace_is_unreachable(self):
        """Credentials exist only in OTHER_WS; a WS-scoped read must miss."""
        for leaf, value in (('access-key-id', FAKE_KEY_ID),
                            ('secret-access-key', FAKE_SECRET)):
            self.store.entries[
                pass_path('cloud', 'aws', 'default', leaf, workspace=OTHER_WS)
            ] = value
        manager = self.manager(active=WS)

        creds, _ = self.quiet(manager.get_aws_credentials, 'default')

        self.assertIsNone(creds)
        self.assertEqual(self.store.argvs, [
            ['pass', 'show',
             pass_path('cloud', 'aws', 'default', 'access-key-id')],
            ['pass', 'show',
             pass_path('cloud', 'aws', 'default', 'secret-access-key')],
        ])

    def test_workspace_name_for_display_comes_from_the_workspace_file(self):
        self.write_workspace(OTHER_WS, name='prod-account')

        manager = self.manager(workspace=OTHER_WS, active=WS)

        self.assertEqual(manager.backend.workspace_name, 'prod-account')
        # The id, not the display name, is what scopes the path.
        self.assertEqual(manager.backend.prefix, f'nubifer/{OTHER_WS}')

    def test_unparseable_workspace_file_does_not_abort_the_command(self):
        """A short id is used verbatim, so no truncation is asserted here."""
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        (self.workspace_dir / 'ws1.json').write_text('{not json')

        manager = self.manager(workspace='ws1', active=WS)

        self.assertEqual(manager.backend.workspace_name, 'ws1')
        self.assertEqual(manager.backend.prefix, 'nubifer/ws1')


# ---------------------------------------------------------------------------
# AWS
# ---------------------------------------------------------------------------

class TestAwsCredentials(CredentialManagerTestCase):

    def test_add_stores_key_and_secret_in_their_own_entries(self):
        manager = self.manager()

        _, out = self.quiet(manager.add_aws_credentials, 'prod', FAKE_KEY_ID,
                            FAKE_SECRET, enable_sts=False)

        key_argv = ['pass', 'insert', '-e', '-f',
                    pass_path('cloud', 'aws', 'prod', 'access-key-id')]
        secret_argv = ['pass', 'insert', '-e', '-f',
                       pass_path('cloud', 'aws', 'prod', 'secret-access-key')]
        # Per-path value assertions are what catch a swapped pair: both
        # values are plausible secrets, so only the pairing can be wrong.
        self.assertEqual(self.store.value_for(key_argv), FAKE_KEY_ID)
        self.assertEqual(self.store.value_for(secret_argv), FAKE_SECRET)
        self.assertIn('prod', out)

    def test_echo_insert_stdin_is_the_value_twice(self):
        """add_credential writes f"{value}\\n{value}\\n" for `insert -e`.

        This single test owns that exact buffer. `pass insert -e` reads one
        line, so the second copy is vestigial; keeping the claim in one place
        means de-duplicating it later breaks this test alone, not every
        per-value assertion in the module.
        """
        manager = self.manager()

        self.quiet(manager.add_aws_credentials, 'prod', FAKE_KEY_ID,
                   FAKE_SECRET, enable_sts=False)

        self.assertEqual(
            self.store.stdin_for(['pass', 'insert', '-e', '-f',
                                  pass_path('cloud', 'aws', 'prod',
                                            'secret-access-key')]),
            f'{FAKE_SECRET}\n{FAKE_SECRET}\n')

    def test_add_does_not_print_the_secret(self):
        manager = self.manager()

        _, out = self.quiet(manager.add_aws_credentials, 'prod', FAKE_KEY_ID,
                            FAKE_SECRET, enable_sts=False)

        self.assertNotIn(FAKE_SECRET, out)

    def test_add_sends_the_secret_on_stdin_and_never_on_the_command_line(self):
        manager = self.manager()

        self.quiet(manager.add_aws_credentials, 'prod', FAKE_KEY_ID,
                   FAKE_SECRET, enable_sts=False)

        for argv in self.store.argvs:
            self.assertNotIn(FAKE_SECRET, argv)
            self.assertNotIn(FAKE_KEY_ID, argv)

    def test_get_maps_each_entry_to_its_own_field(self):
        base = pass_path('cloud', 'aws', 'prod')
        self.store.entries[f'{base}/access-key-id'] = FAKE_KEY_ID
        self.store.entries[f'{base}/secret-access-key'] = FAKE_SECRET
        manager = self.manager()

        creds, _ = self.quiet(manager.get_aws_credentials, 'prod')

        # Exact dict: region must not reappear here (it lives on the
        # workspace), and the two values must not be transposed.
        self.assertEqual(creds, {'access_key_id': FAKE_KEY_ID,
                                 'secret_access_key': FAKE_SECRET})

    def test_get_returns_none_when_only_the_secret_is_stored(self):
        """Half a pair is not a credential; returning it would sign nothing."""
        base = pass_path('cloud', 'aws', 'prod')
        self.store.entries[f'{base}/secret-access-key'] = FAKE_SECRET
        manager = self.manager()

        creds, _ = self.quiet(manager.get_aws_credentials, 'prod')

        self.assertIsNone(creds)

    def test_get_returns_none_when_only_the_access_key_is_stored(self):
        base = pass_path('cloud', 'aws', 'prod')
        self.store.entries[f'{base}/access-key-id'] = FAKE_KEY_ID
        manager = self.manager()

        creds, _ = self.quiet(manager.get_aws_credentials, 'prod')

        self.assertIsNone(creds)

    def test_successful_read_is_audited_with_the_scoped_path(self):
        base = pass_path('cloud', 'aws', 'prod')
        self.store.entries[f'{base}/access-key-id'] = FAKE_KEY_ID
        self.store.entries[f'{base}/secret-access-key'] = FAKE_SECRET
        manager = self.manager()

        self.quiet(manager.get_aws_credentials, 'prod')

        access = [f for f in self.audit_fields() if f[3] == 'ACCESS']
        self.assertEqual([f[4] for f in access],
                         [f'{base}/access-key-id', f'{base}/secret-access-key'])
        self.assertEqual({f[2] for f in access}, {WS})
        self.assertEqual({f[1] for f in access}, {'testuser'})

    def test_add_is_audited_with_the_scoped_path_and_no_secret(self):
        manager = self.manager()

        self.quiet(manager.add_aws_credentials, 'prod', FAKE_KEY_ID,
                   FAKE_SECRET, enable_sts=False)

        adds = [f for f in self.audit_fields() if f[3] == 'ADD']
        base = pass_path('cloud', 'aws', 'prod')
        self.assertEqual([f[4] for f in adds],
                         [f'{base}/access-key-id', f'{base}/secret-access-key'])
        self.assertNotIn(FAKE_SECRET, self.audit_log.read_text())


# ---------------------------------------------------------------------------
# STS token mode (the enable_sts branch of add_aws_credentials)
# ---------------------------------------------------------------------------

class TestStsTokenMode(CredentialManagerTestCase):

    def test_token_mode_is_enabled_for_this_workspace_and_profile(self):
        module, calls = self.fake_token_cache(enabled=True)
        manager = self.manager(workspace=OTHER_WS, active=WS)

        with mock.patch.dict(sys.modules, {'token_cache': module}):
            _, out = self.quiet(manager.add_aws_credentials, 'prod',
                                FAKE_KEY_ID, FAKE_SECRET, sts_duration=900)

        # Workspace ID, provider, credential name and duration, in that order
        # (CredentialManager.add_aws_credentials). Enabling token mode against
        # the wrong workspace or profile silently arms the wrong credential.
        self.assertEqual(calls, [(OTHER_WS, 'aws', 'prod', 900)])
        self.assertIn('900', out)

    def test_token_mode_is_on_by_default(self):
        module, calls = self.fake_token_cache(enabled=True)
        manager = self.manager()

        with mock.patch.dict(sys.modules, {'token_cache': module}):
            self.quiet(manager.add_aws_credentials, 'prod', FAKE_KEY_ID,
                       FAKE_SECRET)

        self.assertEqual(calls, [(WS, 'aws', 'prod', 3600)])

    def test_no_sts_leaves_the_token_cache_untouched(self):
        module, calls = self.fake_token_cache(enabled=True)
        manager = self.manager()

        with mock.patch.dict(sys.modules, {'token_cache': module}):
            _, out = self.quiet(manager.add_aws_credentials, 'prod',
                                FAKE_KEY_ID, FAKE_SECRET, enable_sts=False)

        self.assertEqual(calls, [])
        self.assertIn('disabled', out)

    def test_credentials_are_still_stored_when_token_cache_is_unavailable(self):
        """Missing dependencies must degrade, not lose the credential."""
        manager = self.manager()

        # None in sys.modules makes `from token_cache import ...` raise
        # ImportError - the branch add_aws_credentials handles.
        with mock.patch.dict(sys.modules, {'token_cache': None}):
            _, out = self.quiet(manager.add_aws_credentials, 'prod',
                                FAKE_KEY_ID, FAKE_SECRET)

        self.assertEqual(self.store.argvs, [
            ['pass', 'insert', '-e', '-f',
             pass_path('cloud', 'aws', 'prod', 'access-key-id')],
            ['pass', 'insert', '-e', '-f',
             pass_path('cloud', 'aws', 'prod', 'secret-access-key')],
        ])
        self.assertIn('not available', out)

    def test_failure_to_enable_token_mode_is_reported(self):
        module, calls = self.fake_token_cache(enabled=False)
        manager = self.manager()

        with mock.patch.dict(sys.modules, {'token_cache': module}):
            _, out = self.quiet(manager.add_aws_credentials, 'prod',
                                FAKE_KEY_ID, FAKE_SECRET)

        self.assertEqual(calls, [(WS, 'aws', 'prod', 3600)])
        self.assertIn('failed to enable', out)
        # Must not claim token mode is on when it is not.
        self.assertNotIn('STS token mode enabled', out)

    def test_sts_branch_imports_the_real_token_cache_from_src(self):
        """No sys.modules injection: prove the import path itself works.

        Every other STS test injects a fake `token_cache`, so the
        `sys.path.insert(..., 'src')` immediately above the import is never
        exercised - break it and "STS token mode: not available (missing
        dependencies)" is printed while long-lived static credentials are
        stored anyway, with the suite still green.

        Here src/ is REMOVED from sys.path and `token_cache` is dropped from
        sys.modules, so the import can only succeed via the path the source
        installs itself. The real TokenCache touches SQLite under the temp
        HOME only - no boto3, no STS call, no credential store - and the row
        it writes is checked, which also proves the workspace id, provider,
        profile and duration reach real storage unswapped.
        """
        src_dir = COMPONENT_DIR / 'src'
        self.assertTrue((src_dir / 'token_cache.py').is_file(),
                        f'token_cache.py missing from {src_dir}')

        pruned = [p for p in sys.path
                  if not p or Path(p).resolve() != src_dir]
        manager = self.manager(active=WS)

        with mock.patch.object(sys, 'path', pruned), \
                mock.patch.dict(sys.modules):
            sys.modules.pop('token_cache', None)
            _, out = self.quiet(manager.add_aws_credentials, 'prod',
                                FAKE_KEY_ID, FAKE_SECRET, sts_duration=1800)

        self.assertIn('STS token mode enabled', out)
        self.assertNotIn('not available', out)

        db_path = Path(self.tmp_home) / '.config' / 'nubiferos' / 'token_cache.db'
        self.assertTrue(db_path.is_file(),
                        'the real TokenCache did not write under the temp HOME')
        conn = sqlite3.connect(db_path)
        try:
            rows = conn.execute(
                'SELECT workspace, provider, credential_name, enabled, '
                'duration_seconds FROM token_settings').fetchall()
        finally:
            conn.close()
        self.assertEqual(rows, [(WS, 'aws', 'prod', 1, 1800)])


# ---------------------------------------------------------------------------
# Azure / GCP / API tokens - naming of the per-provider paths
# ---------------------------------------------------------------------------

class TestAzureCredentials(CredentialManagerTestCase):

    def test_add_stores_the_three_service_principal_components(self):
        manager = self.manager()

        self.quiet(manager.add_azure_credentials, 'sp1', FAKE_TENANT,
                   FAKE_CLIENT_ID, FAKE_CLIENT_SECRET)

        base = pass_path('cloud', 'azure', 'sp1')
        self.assertEqual(self.store.argvs, [
            ['pass', 'insert', '-e', '-f', f'{base}/tenant-id'],
            ['pass', 'insert', '-e', '-f', f'{base}/client-id'],
            ['pass', 'insert', '-e', '-f', f'{base}/client-secret'],
        ])
        # Three same-shaped opaque strings: only the pairing can be wrong.
        self.assertEqual(
            self.store.value_for(['pass', 'insert', '-e', '-f', f'{base}/tenant-id']),
            FAKE_TENANT)
        self.assertEqual(
            self.store.value_for(['pass', 'insert', '-e', '-f', f'{base}/client-id']),
            FAKE_CLIENT_ID)
        self.assertEqual(
            self.store.value_for(['pass', 'insert', '-e', '-f',
                                  f'{base}/client-secret']),
            FAKE_CLIENT_SECRET)

    def test_add_does_not_print_the_client_secret(self):
        manager = self.manager()

        _, out = self.quiet(manager.add_azure_credentials, 'sp1', FAKE_TENANT,
                            FAKE_CLIENT_ID, FAKE_CLIENT_SECRET)

        self.assertNotIn(FAKE_CLIENT_SECRET, out)
        self.assertIn('sp1', out)

    def test_get_returns_all_three_fields(self):
        base = pass_path('cloud', 'azure', 'sp1')
        self.store.entries.update({
            f'{base}/tenant-id': FAKE_TENANT,
            f'{base}/client-id': FAKE_CLIENT_ID,
            f'{base}/client-secret': FAKE_CLIENT_SECRET,
        })
        manager = self.manager()

        creds, _ = self.quiet(manager.get_azure_credentials, 'sp1')

        self.assertEqual(creds, {'tenant_id': FAKE_TENANT,
                                 'client_id': FAKE_CLIENT_ID,
                                 'client_secret': FAKE_CLIENT_SECRET})

    def test_get_returns_none_when_the_client_secret_is_missing(self):
        base = pass_path('cloud', 'azure', 'sp1')
        self.store.entries.update({
            f'{base}/tenant-id': FAKE_TENANT,
            f'{base}/client-id': FAKE_CLIENT_ID,
        })
        manager = self.manager()

        creds, _ = self.quiet(manager.get_azure_credentials, 'sp1')

        self.assertIsNone(creds)


class TestGcpCredentials(CredentialManagerTestCase):

    def _key_file(self, body):
        path = Path(self.tmp_home) / 'sa-key.json'
        path.write_text(body)
        return path

    def test_add_stores_the_key_multiline_and_byte_for_byte(self):
        # Leading indentation and a trailing newline on purpose: a service
        # account key is parsed as JSON by the provider SDK, and stripping
        # whitespace on the way in is the kind of "harmless" edit that
        # corrupts a PEM private_key block inside it.
        body = '  ' + json.dumps({'type': 'service_account',
                                  'private_key': 'not-a-real-key'},
                                 indent=2) + '\n'
        key_file = self._key_file(body)
        manager = self.manager()

        self.quiet(manager.add_gcp_credentials, 'sa1', 'my-project',
                   str(key_file))

        base = pass_path('cloud', 'gcp', 'sa1')
        self.assertEqual(self.store.argvs, [
            ['pass', 'insert', '-m', '-f', f'{base}/service-account-key'],
            ['pass', 'insert', '-e', '-f', f'{base}/project-id'],
        ])
        # Multiline insert takes the file verbatim; doubling or stripping it
        # the way the echo-mode path does would corrupt the stored JSON.
        self.assertEqual(
            self.store.stdin_for(['pass', 'insert', '-m', '-f',
                                  f'{base}/service-account-key']), body)
        self.assertEqual(
            self.store.value_for(['pass', 'insert', '-e', '-f',
                                  f'{base}/project-id']), 'my-project')

    def test_the_plaintext_key_file_still_exists_while_the_key_is_stored(self):
        """Order matters: destroy the file first and a failed insert loses
        the only copy of the key. `os.remove` must come AFTER both writes."""
        key_file = self._key_file('{"type": "service_account"}')
        seen = []
        self.store.observers.append(
            lambda argv, stdin: seen.append((argv[-1], key_file.exists())))
        manager = self.manager()

        self.quiet(manager.add_gcp_credentials, 'sa1', 'my-project',
                   str(key_file))

        base = pass_path('cloud', 'gcp', 'sa1')
        self.assertEqual(seen, [(f'{base}/service-account-key', True),
                                (f'{base}/project-id', True)])
        self.assertFalse(key_file.exists(),
                         'plaintext service-account key left on disk')

    def test_an_empty_key_file_is_also_deleted(self):
        """A truncated download is still plaintext on disk; the removal is
        unconditional, so an empty file must not be left behind."""
        key_file = self._key_file('')
        manager = self.manager()

        self.quiet(manager.add_gcp_credentials, 'sa1', 'my-project',
                   str(key_file))

        self.assertFalse(key_file.exists())

    def test_get_returns_project_and_key(self):
        base = pass_path('cloud', 'gcp', 'sa1')
        self.store.entries.update({
            f'{base}/project-id': 'my-project',
            f'{base}/service-account-key': '{"type": "service_account"}',
        })
        manager = self.manager()

        creds, _ = self.quiet(manager.get_gcp_credentials, 'sa1')

        self.assertEqual(creds, {'project_id': 'my-project',
                                 'service_account_key':
                                     '{"type": "service_account"}'})

    def test_get_returns_none_when_the_key_is_missing(self):
        base = pass_path('cloud', 'gcp', 'sa1')
        self.store.entries[f'{base}/project-id'] = 'my-project'
        manager = self.manager()

        creds, _ = self.quiet(manager.get_gcp_credentials, 'sa1')

        self.assertIsNone(creds)


class TestApiTokens(CredentialManagerTestCase):

    def test_add_without_scopes_writes_only_the_token(self):
        manager = self.manager()

        self.quiet(manager.add_api_token, 'github', FAKE_TOKEN)

        token_argv = ['pass', 'insert', '-e', '-f', pass_path('api', 'github', 'token')]
        self.assertEqual(self.store.argvs, [token_argv])
        self.assertEqual(self.store.value_for(token_argv), FAKE_TOKEN)

    def test_add_with_scopes_writes_a_second_entry(self):
        manager = self.manager()

        self.quiet(manager.add_api_token, 'github', FAKE_TOKEN,
                   scopes='repo,read:org')

        self.assertEqual(self.store.argvs, [
            ['pass', 'insert', '-e', '-f', pass_path('api', 'github', 'token')],
            ['pass', 'insert', '-e', '-f', pass_path('api', 'github', 'scopes')],
        ])
        self.assertEqual(
            self.store.value_for(['pass', 'insert', '-e', '-f',
                                  pass_path('api', 'github', 'scopes')]),
            'repo,read:org')

    def test_add_does_not_print_the_token(self):
        manager = self.manager()

        _, out = self.quiet(manager.add_api_token, 'github', FAKE_TOKEN)

        self.assertNotIn(FAKE_TOKEN, out)
        self.assertIn('github', out)

    def test_get_includes_scopes_only_when_stored(self):
        self.store.entries[pass_path('api', 'github', 'token')] = FAKE_TOKEN
        manager = self.manager()

        creds, _ = self.quiet(manager.get_api_token, 'github')

        self.assertEqual(creds, {'token': FAKE_TOKEN})

    def test_get_returns_token_and_scopes(self):
        self.store.entries[pass_path('api', 'github', 'token')] = FAKE_TOKEN
        self.store.entries[pass_path('api', 'github', 'scopes')] = 'repo'
        manager = self.manager()

        creds, _ = self.quiet(manager.get_api_token, 'github')

        self.assertEqual(creds, {'token': FAKE_TOKEN, 'scopes': 'repo'})

    def test_get_without_a_stored_token_returns_none_and_skips_scopes(self):
        manager = self.manager()

        creds, _ = self.quiet(manager.get_api_token, 'github')

        self.assertIsNone(creds)
        self.assertEqual(self.store.argvs,
                         [['pass', 'show', pass_path('api', 'github', 'token')]])


# ---------------------------------------------------------------------------
# list / remove
# ---------------------------------------------------------------------------

class TestListAndRemove(CredentialManagerTestCase):

    def test_list_without_a_type_lists_the_whole_workspace_subtree(self):
        self.store.ls_output[pass_path()] = (
            f'nubifer/{WS}\n'
            '├── access-key-id\n'
            '└── secret-access-key\n'
        )
        manager = self.manager()

        _, out = self.quiet(manager.list_credentials)

        self.assertEqual(self.store.argvs, [['pass', 'ls', pass_path()]])
        self.assertIn('access-key-id', out)
        self.assertIn('secret-access-key', out)
        # The header line is a path, not a credential.
        self.assertNotIn(f'  nubifer/{WS}\n', out)
        self.assertIn(WS, out)

    def test_list_with_a_type_scopes_to_that_provider_subtree(self):
        path = pass_path('cloud', 'aws')
        self.store.ls_output[path] = (
            f'{path}\n'
            '└── access-key-id\n'
        )
        manager = self.manager()

        _, out = self.quiet(manager.list_credentials, 'aws')

        self.assertEqual(self.store.argvs, [['pass', 'ls', path]])
        self.assertIn('access-key-id', out)

    def test_list_does_not_print_subdirectories_as_credentials(self):
        """`pass ls` prints directory nodes too; a directory is not a
        credential and must not be offered as one."""
        self.store.ls_output[pass_path()] = (
            f'nubifer/{WS}\n'
            '├── cloud/\n'
            '└── access-key-id\n'
        )
        manager = self.manager()

        _, out = self.quiet(manager.list_credentials)

        self.assertIn('access-key-id', out)
        self.assertNotIn('cloud/', out)

    def test_list_reports_an_empty_subtree_as_no_credentials(self):
        self.store.ls_output[pass_path()] = f'nubifer/{WS}\n'
        manager = self.manager()

        _, out = self.quiet(manager.list_credentials)

        self.assertIn('No credentials found', out)

    def test_list_shows_the_workspace_display_name(self):
        self.write_workspace(OTHER_WS, name='prod-account')
        self.store.ls_output[pass_path(workspace=OTHER_WS)] = (
            f'nubifer/{OTHER_WS}\n'
            '└── access-key-id\n'
        )
        manager = self.manager(workspace=OTHER_WS, active=WS)

        _, out = self.quiet(manager.list_credentials)

        self.assertIn('prod-account', out)
        self.assertIn(OTHER_WS, out)

    def test_remove_targets_the_scoped_path_exactly(self):
        path = pass_path('cloud', 'aws', 'prod', 'access-key-id')
        self.store.entries[path] = FAKE_KEY_ID
        manager = self.manager()

        _, out = self.quiet(manager.remove_credential,
                            'cloud/aws/prod/access-key-id')

        # `-f` matters: without it pass prompts and the command hangs.
        self.assertEqual(self.store.argvs, [['pass', 'rm', '-f', path]])
        self.assertIn('cloud/aws/prod/access-key-id', out)
        self.assertNotIn(path, self.store.entries)

    def test_remove_is_audited_with_the_full_scoped_path(self):
        path = pass_path('cloud', 'aws', 'prod', 'access-key-id')
        self.store.entries[path] = FAKE_KEY_ID
        manager = self.manager()

        self.quiet(manager.remove_credential, 'cloud/aws/prod/access-key-id')

        removes = [f for f in self.audit_fields() if f[3] == 'REMOVE']
        self.assertEqual([f[4] for f in removes], [path])
        self.assertEqual([f[2] for f in removes], [WS])

    def test_remove_does_not_reach_into_another_workspace(self):
        theirs = pass_path('cloud', 'aws', 'prod', 'access-key-id',
                           workspace=OTHER_WS)
        self.store.entries[theirs] = FAKE_KEY_ID
        mine = pass_path('cloud', 'aws', 'prod', 'access-key-id')
        self.store.entries[mine] = FAKE_KEY_ID
        manager = self.manager(active=WS)

        self.quiet(manager.remove_credential, 'cloud/aws/prod/access-key-id')

        self.assertEqual(self.store.argvs, [['pass', 'rm', '-f', mine]])
        self.assertIn(theirs, self.store.entries)
        self.assertNotIn(mine, self.store.entries)


# ---------------------------------------------------------------------------
# Store failure, as opposed to "the entry is not there"
#
# These assert the ONE unreadable-store case nubifer-creds gets right: a
# missing `pass` binary aborts (_run_pass's FileNotFoundError branch calls
# sys.exit(1)). "Could not read the store" must never surface as a verdict
# about credentials. The cases the source gets wrong are in defects_found,
# not asserted here.
# ---------------------------------------------------------------------------

class TestStoreFailureIsNotAnAnswer(CredentialManagerTestCase):

    def setUp(self):
        super().setUp()
        manager = self.manager()
        self.store.missing_binary = True
        self.mgr = manager

    def test_list_with_no_pass_binary_aborts_instead_of_saying_none(self):
        out = self.quiet_raises(SystemExit, self.mgr.list_credentials)

        self.assertNotIn('No credentials found', out)
        self.assertIn('not found', out)

    def test_get_with_no_pass_binary_aborts_instead_of_returning_none(self):
        """A missing store must not look like an absent credential: the
        caller would fall through to the next auth method."""
        out = self.quiet_raises(SystemExit, self.mgr.get_aws_credentials,
                                'prod')

        self.assertIn('not found', out)

    def test_add_with_no_pass_binary_aborts_instead_of_claiming_success(self):
        out = self.quiet_raises(SystemExit, self.mgr.add_aws_credentials,
                                'prod', FAKE_KEY_ID, FAKE_SECRET,
                                enable_sts=False)

        self.assertNotIn('AWS credentials added', out)
        self.assertEqual(self.audit_fields(), [],
                         'a credential that was never written was audited')

    def test_remove_with_no_pass_binary_aborts_instead_of_claiming_removal(self):
        out = self.quiet_raises(SystemExit, self.mgr.remove_credential,
                                'cloud/aws/prod/access-key-id')

        self.assertNotIn('Credential removed', out)


if __name__ == '__main__':
    unittest.main()


class GcpStoreBeforeDeleteTestCase(CredentialManagerTestCase):
    """The ordering that prevents data loss.

    add_gcp_credentials destroys the original key file at the end. Before the
    fix, add_credential's result was discarded, so a FAILED store printed success
    and then deleted the only copy of the key. Mutation testing showed no test
    could catch that, so these exist.

    Failure is injected through FakePassStore.observers, the seam the fixture
    already provides: an observer that raises CalledProcessError on an `insert`
    makes _run_pass return None exactly as a real pass rejection would.
    """

    def _fail_inserts(self):
        def observer(argv, stdin):
            if len(argv) > 1 and argv[1] == 'insert':
                raise subprocess.CalledProcessError(1, argv)
        self.store.observers.append(observer)

    def test_key_file_survives_when_the_store_fails(self):
        key_file = Path(self.tmp_home) / 'sa-key.json'
        key_file.write_text('{"private_key": "test-not-a-real-key"}')
        self._fail_inserts()
        mgr = nc.CredentialManager()
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            result = mgr.add_gcp_credentials('proj', 'my-project', str(key_file))
        self.assertFalse(result, 'a failed store must not report success')
        self.assertTrue(key_file.exists(),
                        'the ONLY copy of the key must survive a failed store')
        self.assertIn('left in place', err.getvalue())

    def test_key_file_is_removed_only_after_both_writes_succeed(self):
        key_file = Path(self.tmp_home) / 'sa-key2.json'
        key_file.write_text('{"private_key": "test-not-a-real-key"}')
        mgr = nc.CredentialManager()
        with contextlib.redirect_stdout(io.StringIO()):
            result = mgr.add_gcp_credentials('proj', 'my-project', str(key_file))
        self.assertTrue(result)
        self.assertFalse(key_file.exists(),
                         'a successful store should remove the plaintext')
