"""Shell completion support for the nubifer CLI (spec 11.1 / 11.2).

This module owns every completion concern:

* `SUPPORTED_SHELLS` — the shells we generate completion for.
* `NubiferTyperGroup` — root group that offers hidden command aliases to shell
  completion while keeping them out of `--help`.
* `generate_completion_script` — thin wiring around Click/Typer's own
  completion-script generators. Nothing here emits shell syntax by hand.
"""

import click
import click.shell_completion
import typer.core

SUPPORTED_SHELLS: tuple[str, ...] = ("bash", "zsh", "fish")


class NubiferTyperGroup(typer.core.TyperGroup):
    """Typer root group whose shell completion includes hidden commands.

    Click's `Group.shell_complete` builds its command candidates from
    `click._complete_visible_commands`, which skips any command with
    `hidden=True`. The six nubifer aliases (`ws`, `c`, `s`, `d`, `v`, `cfg`)
    are registered hidden so they stay out of the `--help` Commands panel —
    which is correct for help, but means Tab-completion offered only half the
    commands. Hiding from help and hiding from completion are different
    concerns; this group separates them.
    """

    def shell_complete(
        self, ctx: click.Context, incomplete: str
    ) -> list["click.shell_completion.CompletionItem"]:
        """Complete every registered command name, hidden ones included."""
        results: list[click.shell_completion.CompletionItem] = []

        for name in self.list_commands(ctx):
            if not name.startswith(incomplete):
                continue
            command = self.get_command(ctx, name)
            if command is None:
                continue
            results.append(
                click.shell_completion.CompletionItem(
                    name, help=command.get_short_help_str()
                )
            )

        # Deliberately `click.Command.shell_complete`, not `super()`:
        # `Group.shell_complete` is the method being replaced here, and calling
        # it would re-add the visible-only command list on top of the complete
        # one built above. `Command.shell_complete` contributes the options.
        results.extend(click.Command.shell_complete(self, ctx, incomplete))
        return results


def generate_completion_script(shell: str, prog_name: str = "nubifer") -> str:
    """Return the completion script for `shell`.

    The script itself comes from Click's completion class registry. Typer
    registers its own Bash/Zsh/Fish completion classes into that registry, so
    `get_completion_class` hands back Typer's implementations — this function
    is wiring, not a generator.

    Raises:
        ValueError: if `shell` is not one of `SUPPORTED_SHELLS`.
    """
    if shell not in SUPPORTED_SHELLS:
        raise ValueError(
            f"Unsupported shell {shell!r}; supported shells are: "
            f"{', '.join(SUPPORTED_SHELLS)}"
        )

    import typer.main

    # Imported lazily: nubifer_cli.main imports NubiferTyperGroup from this
    # module, so a module-level import of `app` would be a cycle and would
    # make nubifer_cli.main unimportable.
    from nubifer_cli.main import app

    cmd = typer.main.get_command(app)
    complete_var = f"_{prog_name.replace('-', '_').upper()}_COMPLETE"
    completion_cls = click.shell_completion.get_completion_class(shell)
    return completion_cls(cmd, {}, prog_name, complete_var).source()
