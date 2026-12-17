"""Tests for the `config` (alias `cfg`) subcommand.

Covers spec 10.3 per `.orchestrator/tasks/cli-10-config-coverage.md` and
`.orchestrator/plan.md`: the set/show/reset round trip, unknown-key
rejection, and the overwrite-not-append behaviour of `_save_config`.

No test touches the real `~/.config/nubifer`: every test uses the `cfg`
fixture below, which patches `config.CONFIG_DIR` and `config.CONFIG_FILE` at
a `tmp_path`. `config.py` reads those two globals *inside* its function
bodies (`_load_config` lines 31/35, `_save_config` lines 47/48), so patching
them redirects both read and write -- see plan.md "The seam" section.

Findings recorded here, per the plan, rather than fixed (this is a
`coverage` stage; `config.py` is untouched):

- **F1** -- a corrupt/unreadable config file makes `_load_config` (lines
  39-41) print to stderr and silently fall back to `DEFAULT_CONFIG.copy()`,
  and `show` then exits 0 over a config it could not parse.
  `test_corrupt_config_file_falls_back_to_defaults_f1` characterises this
  WITHOUT asserting it is correct behaviour.
- **F2** -- `_save_config` (line 51-53) returns `False` on a write error, and
  `set_config` (line 112) just skips its success message on `False`, falling
  off the end of the function -> exit 0. A failed `nubifer config set` on a
  read-only config dir reports success to the shell. Not written up as a
  test here: per the plan it's adjacent to 10.3, and chmod-based permission
  tests are flaky under containers/root, so it is recorded as a finding only.
- **F3** -- `show` renders through `rich.Console`, which eats `[...]`
  markup and hard-wraps long values at console width, so some values that
  `set` accepts verbatim cannot be read back through `show`'s stdout. For
  that reason every round-trip assertion below reads `config._load_config()`
  (the store) rather than parsing `show`'s rendered table; `show` is tested
  only for its own display behaviour (key found / not found, exit codes).
  No test for F3 itself is written: per the plan, F2/F3 are adjacent to
  10.3, not in it, and are only written if they stay green incidentally.
"""

from pathlib import Path

import pytest
import yaml
from hypothesis import given, strategies as st, settings
from typer.testing import CliRunner

from nubifer_cli.cmd import config


def _point_config_at(monkeypatch, tmp_path: Path) -> Path:
    """Redirect config.CONFIG_DIR / config.CONFIG_FILE at a temp path.

    Returns the config file path. Every test in this module needs this --
    patching only CONFIG_FILE would let `_save_config`'s `CONFIG_DIR.mkdir`
    call create the real `~/.config/nubifer`.
    """
    config_dir = tmp_path / "nubifer-config"
    config_file = config_dir / "cli.yaml"
    monkeypatch.setattr(config, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(config, "CONFIG_FILE", config_file)
    return config_file


@pytest.fixture
def cfg(monkeypatch, tmp_path) -> Path:
    return _point_config_at(monkeypatch, tmp_path)


def invoke(args: list[str], *, input: str | None = None):
    """CliRunner().invoke(config.app, args, input=input)."""
    runner = CliRunner()
    return runner.invoke(config.app, args, input=input)


def string_config_keys() -> st.SearchStrategy[str]:
    """The three str-typed DEFAULT_CONFIG keys.

    color_enabled is bool-typed and is excluded: set_config's bool branch
    (line 103) maps anything outside ("true","1","yes","on") to False, so a
    generated non-canonical string is *supposed* to collapse to False and is
    not a round-trip violation -- see plan.md "Scope notes". Its coercion is
    covered example-based instead, below.
    """
    return st.sampled_from(["default_provider", "default_region", "output_format"])


def config_values() -> st.SearchStrategy[str]:
    """Round-trip value strategy for string-typed keys.

    Three carve-outs, each a real domain constraint rather than a way to
    dodge a failure:

    * **No leading '-'.** A generated value like "-0" or "--help" is consumed
      by click as an *option*, not as the `value` argument: `set <key> -0`
      exits 2 ("No such option: -0"), and `set <key> --help` exits 0 having
      printed help and written nothing. Either way the property would be
      falsified by argument parsing rather than by storage, which is not what
      spec 10.3 is about -- `nubifer config set default_region -0` is
      genuinely a parse error at a real shell too. Same reasoning and same
      `st.builds` shape as `test_workspace.py:31-43`'s `workspace_names()`.
      Only the FIRST character is constrained, so interior dashes ('a-b')
      are still generated. Verified by direct probe that every other value
      class the task names survives unharmed -- 'a\\nb', ' lead',
      '[bold]x[/bold]', accented letters, '0', 'no', '-', 'a-b' all store and
      read back byte-identical -- so this carve-out costs the property no
      real reach.
    * **No '\\r', no trailing whitespace.** plan.md flags these as the
      plausible place a real YAML round-trip loses data (an F4 candidate),
      kept out of the main property so a genuine finding there is not
      mistaken for strategy-shrinking to dodge a failure.
    * **No surrogates** ("Cs") -- they are not encodable text.
    """
    body_chars = st.characters(blacklist_categories=("Cs",), blacklist_characters="\r")
    first_char = st.characters(
        blacklist_categories=("Cs",), blacklist_characters="\r-"
    )
    rest = st.text(alphabet=body_chars, min_size=0, max_size=199)
    return st.builds(lambda a, b: a + b, first_char, rest).filter(
        lambda s: s == s.rstrip()
    )


# --- Step 1: fixture + harness proof -------------------------------------


def test_cfg_fixture_writes_only_to_temp_path_not_real_home(cfg, monkeypatch, tmp_path):
    """`set` under the `cfg` fixture writes only inside tmp_path.

    This is the one check that would catch a typo'd setattr target silently
    writing to the real $HOME/.config/nubifer -- everything downstream in
    this module is worthless if this leaks.
    """
    real_config_file = Path.home() / ".config" / "nubifer" / "cli.yaml"
    existed_before = real_config_file.exists()
    bytes_before = real_config_file.read_bytes() if existed_before else None

    result = invoke(["set", "default_region", "eu-west-1"])

    assert result.exit_code == 0
    assert cfg.exists()
    assert str(tmp_path) in str(cfg)

    # The user's real config FILE must be untouched: either it still does not
    # exist, or (if this machine already had one) its bytes are unchanged.
    # Asserting on the file rather than on its parent directory's mtime is
    # deliberate: overwriting an existing cli.yaml does NOT move the
    # directory's mtime, so a directory-level check would pass in exactly the
    # case where the user's config got clobbered.
    if existed_before:
        assert real_config_file.read_bytes() == bytes_before
    else:
        assert not real_config_file.exists()


# --- Step 2: happy-path round trip, example-based -------------------------


def test_set_then_load_config_returns_the_stored_value(cfg):
    """`set default_region eu-west-1` is visible in `_load_config()`."""
    result = invoke(["set", "default_region", "eu-west-1"])
    assert result.exit_code == 0
    assert config._load_config()["default_region"] == "eu-west-1"


# --- Step 3: Hypothesis round trip over string-typed keys (spec 10.3) -----


@given(key=string_config_keys(), value=config_values())
@settings(max_examples=100)
def test_set_then_load_config_round_trips_string_keys(key, value):
    """Any value set on a string-typed key reads back byte-for-byte.

    Takes no pytest fixture at all: hypothesis's health check refuses ANY
    function-scoped fixture in a `@given` test (`cfg`, then `monkeypatch`,
    then even `tmp_path` were each flagged in turn when tried here -- none
    of them are reset between examples of the same invocation). So this
    manages its own temp directory via `tempfile.mkdtemp()` and its own
    patch/restore via `pytest.MonkeyPatch.context()`, both created fresh
    inside the test body for every generated example, and cleans the
    directory up itself afterwards.
    """
    import shutil
    import tempfile

    case_dir = Path(tempfile.mkdtemp(prefix="nubifer-config-test-"))
    try:
        with pytest.MonkeyPatch.context() as mp:
            _point_config_at(mp, case_dir)
            result = invoke(["set", key, value])
            assert result.exit_code == 0
            assert config._load_config()[key] == value
    finally:
        shutil.rmtree(case_dir, ignore_errors=True)


# --- Step 4: overwrite, not append -----------------------------------------


def test_setting_a_key_twice_overwrites_not_appends(cfg):
    """The second `set` replaces the first value; the file holds one entry."""
    first = invoke(["set", "default_region", "eu-west-1"])
    second = invoke(["set", "default_region", "ap-southeast-2"])
    assert first.exit_code == 0
    assert second.exit_code == 0

    loaded = config._load_config()
    assert loaded["default_region"] == "ap-southeast-2"

    with open(cfg) as f:
        on_disk = yaml.safe_load(f)
    assert on_disk["default_region"] == "ap-southeast-2"
    # Exactly one entry for this key on disk -- a naive append bug would
    # produce duplicate mapping keys, which yaml.safe_load collapses to the
    # last one, so also check the raw text has the key exactly once.
    with open(cfg) as f:
        raw_lines = f.readlines()
    region_lines = [line for line in raw_lines if line.startswith("default_region:")]
    assert len(region_lines) == 1


# --- Step 5: absent / unknown keys ------------------------------------------


def test_show_unknown_key_exits_1_with_message(cfg):
    """`show bogus_key` exits 1 and names the key as unknown."""
    result = invoke(["show", "bogus_key"])
    assert result.exit_code == 1
    assert "Unknown config key: bogus_key" in result.output


def test_set_unknown_key_exits_1_and_never_writes(cfg):
    """`set bogus_key v` exits 1 and leaves no config file behind."""
    result = invoke(["set", "bogus_key", "v"])
    assert result.exit_code == 1
    assert "Unknown config key: bogus_key" in result.output
    assert not cfg.exists()


def test_reset_unknown_key_exits_1_and_never_writes(cfg):
    """`reset bogus_key` exits 1 and leaves no config file behind.

    `show` and `set` both reject unknown keys; `reset` carries the same guard
    (config.py:123-125) and is covered here for the same reason.
    """
    result = invoke(["reset", "bogus_key"])
    assert result.exit_code == 1
    assert "Unknown config key: bogus_key" in result.output
    assert not cfg.exists()


def test_show_of_never_set_key_reads_back_as_its_default(cfg):
    """A known key that was never `set` reads back as DEFAULT_CONFIG's value.

    Not empty, not absent -- config.py has no arbitrary key/value store
    (plan.md "Scope notes"): `show` falls back to DEFAULT_CONFIG.get for any
    key not present in the (possibly nonexistent) file.
    """
    assert not cfg.exists()
    result = invoke(["show", "default_provider"])
    assert result.exit_code == 0
    assert f"default_provider: {config.DEFAULT_CONFIG['default_provider']}" in result.output


# --- Step 5b: the bool-typed key's documented coercion ----------------------


@pytest.mark.parametrize("value", ["true", "1", "yes", "on", "TRUE", "On"])
def test_set_color_enabled_truthy_strings_store_true(cfg, value):
    """set_config's bool branch (config.py:103) maps the canonical set to True.

    Case-insensitively, per the `.lower()` on that line. Example-based rather
    than generative: the accepted set is a closed enumeration, and the
    generative round-trip property deliberately excludes this key (see
    `string_config_keys`).
    """
    result = invoke(["set", "color_enabled", value])
    assert result.exit_code == 0
    assert config._load_config()["color_enabled"] is True


@pytest.mark.parametrize("value", ["false", "0", "no", "off", "maybe", ""])
def test_set_color_enabled_anything_else_stores_false(cfg, value):
    """Anything outside ("true","1","yes","on") collapses to False.

    Note that "off" and "no" are NOT special-cased by config.py:103 even
    though they read as negations -- they land in the same bucket as
    "maybe" and as the empty string. That is the current behaviour of the
    closed tuple on that line, asserted here so a change to it shows up as a
    diff rather than silently.
    """
    result = invoke(["set", "color_enabled", value])
    assert result.exit_code == 0
    assert config._load_config()["color_enabled"] is False


# --- Step 6: reset, both forms -----------------------------------------------


def test_reset_single_key_restores_its_default(cfg):
    """`reset <key>` restores exactly that key to DEFAULT_CONFIG, others untouched."""
    invoke(["set", "default_region", "eu-west-1"])
    invoke(["set", "output_format", "json"])

    result = invoke(["reset", "default_region"])
    assert result.exit_code == 0

    loaded = config._load_config()
    assert loaded["default_region"] == config.DEFAULT_CONFIG["default_region"]
    # The other key set earlier is not touched by a single-key reset.
    assert loaded["output_format"] == "json"


def test_bare_reset_with_dash_y_skips_confirmation_and_resets_all(cfg):
    """`reset -y` (no key) restores every key to its default without a prompt."""
    invoke(["set", "default_region", "eu-west-1"])
    invoke(["set", "output_format", "json"])

    result = invoke(["reset", "-y"])
    assert result.exit_code == 0
    assert "Reset all configuration to defaults" in result.output

    loaded = config._load_config()
    assert loaded == config.DEFAULT_CONFIG


def test_bare_reset_without_dash_y_prompts_and_n_aborts(cfg):
    """`reset` with no key and stdin 'n' aborts, leaving the config unchanged."""
    invoke(["set", "default_region", "eu-west-1"])

    result = invoke(["reset"], input="n\n")

    # Exit 1 specifically (typer.Abort) rather than merely "nonzero": a
    # nonzero check would also be satisfied by an unrelated crash.
    assert result.exit_code == 1
    # The prompt really was issued, i.e. the abort came from answering it.
    assert "Reset all configuration to defaults?" in result.output
    assert "Aborted" in result.output

    loaded = config._load_config()
    # Aborted: the value set before the reset attempt survives.
    assert loaded["default_region"] == "eu-west-1"


# --- Step 7: load-failure characterisation (F1) -----------------------------


def test_corrupt_config_file_falls_back_to_defaults_f1(cfg):
    """CHARACTERISATION, not an endorsement (plan F1).

    `_load_config` (config.py:39-41) catches any exception from parsing the
    file and silently returns DEFAULT_CONFIG.copy(), and `show` exits 0 over
    a config file it could not read. This pins that current behaviour --
    exit 0, defaults substituted, an error line on stderr -- so a future fix
    (e.g. failing loudly on a corrupt file) shows up as a diff here rather
    than a silent, untested behaviour change.
    """
    cfg.parent.mkdir(parents=True, exist_ok=True)
    # Not valid YAML: an unclosed flow mapping.
    cfg.write_text("default_provider: [unterminated\n")

    result = invoke(["show"])

    assert result.exit_code == 0
    assert "Failed to load config" in result.output
    # Defaults were substituted -- config.py:41.
    assert config._load_config() == config.DEFAULT_CONFIG


# --- Save failure: the last uncovered reachable branch -------------------
#
# config.py:51-53 is `_save_config`'s `except Exception` arm. Reached by
# pointing CONFIG_DIR beneath a regular FILE, so `CONFIG_DIR.mkdir(parents=True)`
# raises NotADirectoryError. No mocking of open() or yaml: the failure is real.
#
# WHAT THESE ASSERT. The error reaches the user, no success line is printed, and
# the command EXITS NON-ZERO. That last assertion was deliberately absent when
# these tests were first written: every caller did `if _save_config(...):
# echo("✓ ...")` and fell off the end, so a failed write exited 0, and
# `nubifer config set k v && echo ok` printed ok having persisted nothing.
# Asserting exit 0 would have pinned the defect -- a coverage gate cannot fail on
# a wrong assertion. It was recorded in docs/KNOWN_ISSUES.md, then fixed in
# config.py with `raise typer.Exit(1)` at all three sites, and the assertion
# added here in the same change.
#
# config.py:105 and 108-110 (the int-coercion branch and its ValueError arm) are
# NOT covered and cannot be: every key in DEFAULT_CONFIG is str or bool, so
# `default_type == int` is unreachable with the current schema. Covering them
# would require faking the schema, which would test the fake. Also recorded.


class TestSaveFailureIsReportedToTheUser:
    def _break_config_dir(self, monkeypatch, tmp_path: Path) -> None:
        blocker = tmp_path / "a-file-not-a-dir"
        blocker.write_text("regular file")
        monkeypatch.setattr(config, "CONFIG_DIR", blocker / "cfg")
        monkeypatch.setattr(config, "CONFIG_FILE", blocker / "cfg" / "cli.yaml")

    def test_set_reports_the_save_failure(self, monkeypatch, tmp_path):
        self._break_config_dir(monkeypatch, tmp_path)
        result = invoke(["set", "default_region", "eu-west-1"])
        assert "Failed to save config" in result.output
        assert "✓ Set" not in result.output
        assert result.exit_code != 0

    def test_reset_one_key_reports_the_save_failure(self, monkeypatch, tmp_path):
        self._break_config_dir(monkeypatch, tmp_path)
        result = invoke(["reset", "default_region", "--yes"])
        assert "Failed to save config" in result.output
        assert "✓ Reset" not in result.output
        assert result.exit_code != 0

    def test_reset_all_reports_the_save_failure(self, monkeypatch, tmp_path):
        self._break_config_dir(monkeypatch, tmp_path)
        result = invoke(["reset", "--yes"])
        assert "Failed to save config" in result.output
        assert "✓ Reset all" not in result.output
        assert result.exit_code != 0


def test_bare_reset_without_dash_y_prompts_and_y_resets_all(cfg):
    """`reset` with no key and stdin 'y' confirms and resets every key.

    The third arm of the bare-reset prompt, alongside `-y` (which skips the
    prompt entirely, config.py:139) and 'n' (which aborts, config.py:141-142):
    the prompt is *answered yes*, so control falls through 141 to the
    `_save_config(DEFAULT_CONFIG.copy())` at config.py:144. That fall-through
    is the module's last uncovered reachable branch (141->144).

    Asserted against the FILE as well as `_load_config()`, because
    `_load_config` merges over DEFAULT_CONFIG (config.py:38) and so would
    report defaults for a reset that printed its success line without
    actually writing anything.

    ALL FOUR keys are moved off their defaults first, `default_provider`
    included: with only three moved, a `reset` that restored everything
    *except* default_provider would still satisfy
    `on_disk == config.DEFAULT_CONFIG`, because default_provider would never
    have left "aws". (`set` validates the key, not the value, so "gcp" is
    stored verbatim -- config.py:92-107.)
    """
    invoke(["set", "default_provider", "gcp"])
    invoke(["set", "default_region", "eu-west-1"])
    invoke(["set", "output_format", "json"])
    invoke(["set", "color_enabled", "false"])
    # Precondition: the store really is away from its defaults on EVERY key,
    # so none of the post-reset assertions below can pass vacuously.
    before = config._load_config()
    assert all(before[k] != v for k, v in config.DEFAULT_CONFIG.items()), before

    result = invoke(["reset"], input="y\n")

    assert result.exit_code == 0
    # The prompt really was issued -- i.e. this went through the confirm
    # branch (config.py:140) and not the `-y` shortcut.
    assert "Reset all configuration to defaults?" in result.output
    # ...and it defaults to NO: typer.confirm renders its default into the
    # same line as "[y/N]" (capital letter = the default). Pinned because
    # `typer.confirm(..., default=True)` would render "[Y/n]" and make a bare
    # Enter -- the likeliest keystroke at an unread prompt -- wipe the whole
    # config. Nothing else in this module constrains that default; see the
    # bare-Enter sibling test below, which pins the behaviour itself.
    assert "[y/N]" in result.output
    # Answering it 'y' did NOT abort (config.py:142).
    assert "Aborted" not in result.output
    assert "✓ Reset all configuration to defaults" in result.output

    with open(cfg) as f:
        on_disk = yaml.safe_load(f)
    # Every key back to its default, written to disk -- not merely reported.
    assert on_disk == config.DEFAULT_CONFIG
    # Spelled out for the bool key: `set color_enabled false` stored False
    # above, and the reset must have put the True default back. Checked
    # separately from the dict equality because `False == 0` would let a
    # sloppier comparison through.
    assert on_disk["color_enabled"] is True
    assert config._load_config() == config.DEFAULT_CONFIG


def test_bare_reset_bare_enter_takes_the_safe_default_and_aborts(cfg):
    """A bare Enter at the bare-reset prompt aborts; nothing is written.

    The companion to the 'y' test above, and the one that pins
    `typer.confirm`'s default at config.py:140 as *behaviour* rather than as
    rendered text: with `default=True` an empty answer would confirm, and
    `nubifer config reset` + Enter would silently wipe every setting instead
    of aborting. Both the 'y' and 'n' tests send an explicit answer, so
    neither of them notices that change.

    Asserts the file is still the one `set` wrote, not just that
    `_load_config()` reports the old value: `_load_config` merges over
    DEFAULT_CONFIG (config.py:38), so reading the bytes back is what proves
    no reset-write happened.
    """
    invoke(["set", "default_region", "eu-west-1"])
    bytes_before = cfg.read_bytes()

    result = invoke(["reset"], input="\n")

    # Exit 1 specifically (typer.Abort), not merely nonzero, which an
    # unrelated crash would also satisfy.
    assert result.exit_code == 1
    assert "Reset all configuration to defaults?" in result.output
    assert "Aborted" in result.output
    assert "✓ Reset all configuration to defaults" not in result.output
    # The file was not rewritten at all.
    assert cfg.read_bytes() == bytes_before
    assert config._load_config()["default_region"] == "eu-west-1"
