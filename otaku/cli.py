"""The process entry: argv routing and nothing else. Bare `otaku` opens
the terminal over the app and `otaku serve` opens the page over
it — each frontend's own `run` is its whole life, and this file only
opens the app for it and answers for what escapes. `otaku update`
self-updates (`update.py` is its machinery); `otaku logs …` shows a
day-rotated log as one, its newest entries, or follows it (the sealed
bodies of the request and integrations logs unlocked through
`backend.launch`). A command imports
what it uses, where it uses it: the
backend, a frontend and the updater load only for the commands that run
them, so `otaku logs agents` loads none.
"""

import contextlib
import getpass
import io
import os
import sys
from collections.abc import Callable, Iterator
from itertools import chain
from typing import Any, TypeVar

import click

from otaku import __version__, envvars, logging
from otaku.formatting import pretty_path

_F = TypeVar("_F", bound=Callable[..., Any])


class _EnrichHelpText(click.Command):
    """A command whose help names otaku's files where they actually are —
    its `{config_file}` and `{logs_dir}` filled in when the help is shown."""

    def format_help_text(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        text = self.help or ""
        if "{config_file}" in text:
            from otaku.backend import launch

            text = text.replace("{config_file}", pretty_path(launch.config_path()))
        if "{logs_dir}" in text:
            text = text.replace("{logs_dir}", pretty_path(logging.logs_dir()))
        self.help = text
        super().format_help_text(ctx, formatter)


class _DeclaredOrderGroup(_EnrichHelpText, click.Group):
    """Subcommands listed in declaration order, not alphabetically."""

    def list_commands(self, ctx: click.Context) -> list[str]:
        return list(self.commands)


@click.group(
    cls=_DeclaredOrderGroup,
    invoke_without_command=True,
    # Wide help: every command's description prints in full, on one line,
    # instead of click's wrapped-and-truncated defaults.
    context_settings={"help_option_names": ["-h", "--help"], "max_content_width": 160},
)
@click.version_option(
    __version__, "-v", "--version", prog_name="otaku", message="%(prog)s %(version)s"
)
@click.pass_context
def main(ctx: click.Context) -> None:
    """AI roleplay app."""
    if sys.platform == "win32":
        # A pipe or a file there takes the ANSI codepage, which has no `→`
        # or `…`; a console is UTF-8 already. Python 3.15 does this itself.
        for stream in (sys.stdout, sys.stderr):
            if isinstance(stream, io.TextIOWrapper):
                stream.reconfigure(encoding="utf-8")
    if ctx.invoked_subcommand is not None:
        return
    from otaku import update as updater
    from otaku.backend import launch
    from otaku.terminal import run as terminal_frontend

    with _launch_refusals():
        app = launch.open_app(ask_secret=getpass.getpass)
    try:
        app.check_for_update(updater.fetch_latest_version)
        terminal_frontend.run(app)
    except Exception as e:
        _crashed(e)
        ctx.exit(1)
    finally:
        app.close()


@main.command(cls=_EnrichHelpText, short_help="Serve the web interface")
@click.option(
    "--any-host",
    "is_any_host",
    is_flag=True,
    help="Make otaku reachable from other devices (same as --host 0.0.0.0).",
)
@click.option("--host", metavar="HOST", help="Override host from settings.")
@click.option(
    "--port",
    metavar="PORT",
    type=click.IntRange(1, 65535),
    help="Override port from settings.",
)
def serve(host: str | None, is_any_host: bool, port: int | None) -> None:
    """Serve otaku's web interface; settings are configured in
    {config_file}."""
    from otaku import update as updater
    from otaku import web as web_frontend
    from otaku.backend import launch

    ctx = click.get_current_context()
    if is_any_host:
        if host is not None:
            raise click.UsageError("--any-host and --host cannot be used together.")
        host = "0.0.0.0"
    # Typed for this run: over the environment's and config.toml's.
    if host is not None:
        os.environ[envvars.WEB_HOST] = host
    if port is not None:
        os.environ[envvars.WEB_PORT] = str(port)
    with _launch_refusals():
        app = launch.open_app(ask_secret=getpass.getpass)
    restart = False
    try:
        app.check_for_update(updater.fetch_latest_version)
        restart = web_frontend.run(app)
    except web_frontend.ServeError as e:
        # An address that cannot be listened on: another otaku already
        # has it, the host does not name this machine, the port is the
        # system's. All of them are one line to fix in config.toml.
        click.echo(f"otaku: {e}", err=True)
        ctx.exit(1)
    except Exception as e:
        _crashed(e)
        ctx.exit(1)
    finally:
        app.close()
    if restart:
        # Ctrl+R: served again on fresh sources. The process is REPLACED
        # rather than a child spawned — the PID, the terminal and the
        # shell's job stay — over the same command line, and the app
        # closed above leaves the database clean for the next.
        os.execv(sys.executable, [sys.executable, "-m", "otaku", *sys.argv[1:]])


# The command's name before 0.9.0, kept so a script or a habit still works;
# hidden from --help.
main.add_command(
    _EnrichHelpText(
        "web", callback=serve.callback, params=serve.params, help=serve.help, hidden=True
    )
)


def _lines(default: int | None = None) -> Callable[[_F], _F]:
    """A `logs` subcommand's `-n`: how many of the newest entries it
    shows — `default` where none is given, every kept day's for None."""
    return click.option(
        "-n",
        "count",
        type=int,
        metavar="N",
        default=default,
        show_default=default is not None,
        help="How many items to show.",
    )


# Following a `logs` subcommand's log: new entries as they are written.
_follow = click.option(
    "-f",
    "--follow",
    "following",
    is_flag=True,
    help="Keep printing new entries as they are written (Ctrl+C stops).",
)


@main.group(
    cls=_DeclaredOrderGroup,
    short_help="Show the logs: requests, integrations, agents, system, and error",
)
def logs() -> None:
    """Show otaku's logs, kept in {logs_dir}."""


@logs.command("requests", short_help="Show the requests to the models and their answers")
@_lines(1)
@_follow
def logs_requests(count: int, following: bool) -> None:
    """Print the requests to the models."""
    from otaku.backend import launch

    with _launch_refusals():
        request_log = launch.request_log(ask_secret=getpass.getpass)
    _show_log(request_log, count, following)


@logs.command(
    "integrations", short_help="Show the requests to the integrations and their responses"
)
@_lines(1)
@_follow
def logs_integrations(count: int, following: bool) -> None:
    """Print the requests otaku sent to its integrations."""
    from otaku.backend import launch

    with _launch_refusals():
        integrations_log = launch.integrations_log(ask_secret=getpass.getpass)
    _show_log(integrations_log, count, following)


@logs.command("agents", short_help="Show the background agents' work")
@click.argument("agent", required=False)
@_lines()
@_follow
def logs_agents(agent: str | None, count: int | None, following: bool) -> None:
    """Print the agents log — every background job and what it did."""
    _show_log(logging.AgentsLog(agent=agent), count, following)


@logs.command("system", short_help="Show the app's background work")
@_lines()
@_follow
def logs_system(count: int | None, following: bool) -> None:
    """Print the system log — the app's background work."""
    _show_log(logging.SystemLog(), count, following)


@logs.command("error", short_help="Show crash tracebacks")
@_lines()
@_follow
def logs_error(count: int | None, following: bool) -> None:
    """Print the error log — its crash tracebacks."""
    _show_log(logging.ErrorLog(), count, following)


@main.command(short_help="Update otaku to the latest release")
def update() -> None:
    """Update otaku in place, using the tool that it was installed with.
    The new version runs at the next launch."""
    from otaku import update as updater

    command = updater.upgrade_command()
    if command is None:
        click.echo("This otaku runs from a source checkout — update it with git:")
        click.echo("  git pull")
        return
    # Imported before the update replaces the files it would load from.
    from otaku.backend import launch

    system_log = launch.system_log()
    click.echo("Updating via: " + " ".join(command))
    code = updater.run(command)
    if code == 0:
        system_log.record(f"app update finished ({' '.join(command)})")
        click.echo("Done — the new version runs at the next otaku.")
        return
    system_log.record(
        f"app update failed ({' '.join(command)}, exit {code})", logging.LogLevel.ERROR
    )
    click.echo("The update did not finish — run the one matching your install:", err=True)
    for manual in updater.MANUAL_COMMANDS:
        click.echo(f"  {manual}", err=True)
    click.get_current_context().exit(1)


@main.command(short_help="Uninstall otaku and, optionally, all its data")
def uninstall() -> None:
    """Uninstall otaku, using the tool that it was installed with, and,
    optionally, all its data."""
    from otaku import update as updater

    ctx = click.get_current_context()
    if not sys.stdin.isatty():
        click.echo(
            "otaku uninstall asks before it deletes anything: run it in a terminal.", err=True
        )
        ctx.exit(1)
    command = updater.uninstall_command()
    if command is None:
        # A checkout's data is a home folder like any other's: the purge stands.
        click.echo("otaku runs from a git checkout — remove the checked-out repo manually.")
    elif not click.confirm("Uninstall otaku?", default=True, prompt_suffix=" "):
        return
    purging = False
    if click.confirm("Purge all data?", default=False, prompt_suffix=" "):
        click.echo(
            "WARNING: purging will delete all your stories, characters library, uploaded "
            "pictures, backups and otaku's keys in your keychain (if any)."
        )
        purging = click.confirm("Are you sure you want to purge?", default=False, prompt_suffix=" ")
    if purging:
        from otaku.backend import launch

        purged = pretty_path(launch.purge())
        click.echo(f"Purged {purged} and otaku's keys in your keychain (if any).")
    if command is None:
        return
    if sys.platform == "win32":
        # A running otaku.exe cannot remove itself.
        click.echo("Run this once otaku has exited: " + " ".join(command))
        return
    if updater.run(command) != 0:
        click.echo("The uninstall did not finish — run it yourself: " + " ".join(command), err=True)
        ctx.exit(1)
    click.echo("Uninstalled otaku.")


@contextlib.contextmanager
def _launch_refusals() -> Iterator[None]:
    """A launch piece refusing — config.toml, the key, the database — said
    on stderr, the run ended: exit 2 for config.toml, 1 for the rest."""
    from otaku.backend import launch

    try:
        yield
    except launch.ConfigError as e:
        click.echo(f"Config error: {e}", err=True)
        click.get_current_context().exit(2)
    except (launch.EncryptionError, launch.DatabaseError) as e:
        click.echo(str(e), err=True)
        click.get_current_context().exit(1)


def _crashed(e: Exception) -> None:
    """The last resort, wherever a frontend was running: whatever
    escaped every inner containment. The story is safe — every store
    write is transactional — so say so, record the traceback, and leave
    quietly."""
    path = logging.ErrorLog().record("unhandled", e)
    click.echo(
        f"otaku crashed — your story is safe in the database. The crash is "
        f"recorded in {pretty_path(path)}; please attach it to an issue.",
        err=True,
    )


def _show_log(log: logging.DailyLog, count: int | None, following: bool) -> None:
    """Every `logs` subcommand's body once its log is in hand — the
    rendering is the log's own; only the echoing, the paging and the exit
    codes live here: its newest `count` entries paged, opening at the end,
    where the newest are, or, while `following`, printed and then every
    new line after them until Ctrl+C."""
    lines = log.render(count)
    if not following:
        if not lines:
            click.echo(f"no {log.name} logs yet", err=True)
            click.get_current_context().exit(1)
        # `less` opens on the newest entries (`+G`) whatever command line
        # PAGER starts it with; any other pager does not read LESS. `-R`
        # stands in for an unset LESS, as Click's own default.
        os.environ["LESS"] = f"{os.environ.get('LESS', '-R')} +G"
        click.echo_via_pager(f"{line}\n" for line in lines)
        return
    with contextlib.suppress(KeyboardInterrupt):
        for line in chain(lines, log.follow()):
            click.echo(line)
