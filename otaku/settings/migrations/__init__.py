"""Config migrations: the one way the app edits the settings files.

This module holds the shape-change tables themselves and `migrate`, the
whole launch step; `surgery` is the toolkit every edit is built from,
`providers_file` the moves over providers.toml, and `state_file` the
moves over state.toml; prompts.toml's are the prompts package's own
(`prompts.migrations`). Everything here is idempotent and
convergent: it all simply reruns at every launch — no version stamp to
trust, no one-shot step whose half-state could stick — so a crash
between writes, a hand edit, or a launch that could not finish heals on
the next one. A file is written only when something actually changed.
"""

import contextlib
from collections.abc import Callable

from otaku.settings import Secrets, SettingsFiles, row, write_atomic
from otaku.settings.integrations import IntegrationConfig
from otaku.settings.integrations import render as render_integrations
from otaku.settings.migrations.config_file import hash_plain_password
from otaku.settings.migrations.integrations_file import ensure_integrations
from otaku.settings.migrations.providers_file import (
    ensure_providers,
    move_providers,
    seal_api_keys,
)
from otaku.settings.migrations.state_file import move_model_pins, move_think
from otaku.settings.migrations.surgery import (
    Migration,
    apply_migrations,
    drop_key_everywhere,
    ensure_key,
    ensure_section,
    rename_key,
    rename_section,
    set_key,
    update_config,
    update_providers,
    update_settings_file,
)
from otaku.settings.providers import ProviderConfig

__all__ = [
    "PROMPT_CACHE_ROW",
    "Migration",
    "apply_migrations",
    "ensure_key",
    "ensure_section",
    "migrate",
    "set_key",
    "update_providers",
]

# config.toml's shape-change table, oldest first: one factory call per
# change across app versions, each safe to re-run on any config the app
# ever wrote.
_CONFIG_MIGRATIONS: list[Migration] = [
    # 0.4.0 — [ui] becomes [terminal], which is what it always held: one
    # frontend's looks. It ran FIRST so every step below names the new
    # section and finds it — including the one that would otherwise add
    # a second copy beside the old one.
    rename_section("ui", "terminal"),
    # 0.2.2 — dialogue coloring arrives with the section, under the name
    # it has now: a config old enough to lack it never had the old one
    # either, so there is nothing for the rename above to have caught.
    ensure_section(
        "terminal",
        "[terminal]\n"
        + row(
            'dialogue_color = "auto"',
            'spoken lines: "auto" fits the background; a color name ("cyan") or #rrggbb',
        )
        + "\n"
        + row("dialogue_bold = false", "also bold the spoken lines"),
        after="settings",
    ),
    # 0.4.0 — the web frontend arrives with the address it listens on.
    ensure_section(
        "web",
        "[web]\n"
        + row(
            'host = "localhost"',
            '"localhost": reachable from this machine only; "0.0.0.0": from the whole '
            "network — set https and a password first",
        )
        + "\n"
        + row("port = 9600", "the port `otaku serve` listens on"),
        after="terminal",
    ),
    # 0.4.0 — the background stops being guessed in silence. The ask
    # cannot work everywhere (Windows has no terminal to interrogate),
    # so the reader gets the say, at the head of [terminal] where the rendered
    # file puts it.
    ensure_key(
        "terminal",
        "theme",
        row(
            'theme = "auto"',
            '"auto" asks the terminal and takes dark when it will not say; or "light"/"dark"',
        ),
        # No `after`: it heads [terminal] in the rendered file.
    ),
    # 0.4.0 — /set notification arrives, and names the sound it plays.
    ensure_key(
        "settings",
        "notification_sound",
        row(
            'notification_sound = "default"',
            'what /set notification plays: "default" is the platform\'s own, else a path',
        ),
        after="smooth_streaming",
    ),
    # 0.4.0 — the context budget arrives. Founded at 0: the window a
    # model advertises is the one it can use, and a reader who wants the
    # prompt kept smaller than that says so.
    ensure_key(
        "context",
        "max_context",
        row(
            "max_context = 0",
            "the prompt may use at most this many tokens; 0 = the model's own max context",
        ),
        after="min_tail_messages",
    ),
    # 0.4.0 — tail_messages says what it always meant: a MINIMUM. The
    # value the user set carries over under the new name.
    rename_key(
        "context",
        "tail_messages",
        "min_tail_messages",
        lambda value: row(
            f"min_tail_messages = {value}", "at least this many recent messages kept verbatim"
        ),
    ),
    # 0.5.0 — the web frontend learns TLS and a password, both off. A
    # config written before them was written for a loopback server,
    # where neither buys anything; the keys land so an upgrader SEES
    # that the choice exists once their host stops being loopback.
    ensure_key(
        "web",
        "https",
        row(
            "https = false",
            "RECOMMENDED to turn on when the host is not local; the certificate lives in "
            "cert/: drop in your own, or one is generated",
        ),
        after="port",
    ),
    ensure_key(
        "web",
        "password",
        row(
            'password = ""',
            "RECOMMENDED to set when the host is not local; typed in plain text, it is "
            "replaced by its hash at the next launch",
        ),
        after="https",
    ),
    # 0.9.0 — the chat learns to print a reply's thinking, and to serve
    # the web interface beside it, both off until asked (`/set
    # show_thinking`, `/set serve`).
    ensure_key(
        "terminal",
        "show_thinking",
        row(
            "show_thinking = false",
            "print the model's thinking as it streams (/set show_thinking)",
        ),
        after="dialogue_bold",
    ),
    ensure_key(
        "terminal",
        "serve",
        row(
            "serve = false",
            "the terminal UI also serves the web interface while it runs (/set serve)",
        ),
        after="show_thinking",
    ),
    # 0.9.0 — the update check, on until turned off.
    ensure_key(
        "settings",
        "check_updates",
        row(
            "check_updates = true",
            "once a day, check GitHub for a new release",
        ),
        after="show_banner",
    ),
    # 0.10.0 — the logs are pruned by age, a week unless set.
    ensure_section(
        "logs",
        "[logs]\n"
        + row("days = 7", "days of logs kept in logs/ (0 disables logging except for error logs)"),
        after="database",
    ),
    # 0.11.0 — the dossier's States tab, hidden until asked.
    ensure_key(
        "terminal",
        "show_states_tab",
        row("show_states_tab = false", "show the States tab in a story's dossier"),
        after="show_thinking",
    ),
    # 0.12.2 — where a row breaks is the reader's to say: as ever, off,
    # until asked (`/set wrap`).
    ensure_key(
        "terminal",
        "wrap_mode",
        row(
            'wrap_mode = "off"',
            'a word reaching the edge: "off" cuts it, "words" moves it to the next row, '
            '"hyphens" divides it (/set wrap)',
        ),
        after="dialogue_bold",
    ),
]

# The prompt_cache row as the file spells it — ONE rendering, shared by
# the migration below and the picker's section founding
# (`backend.app.providers.services.update_provider`), so an upgraded file and a
# freshly founded section carry the same line.
PROMPT_CACHE_ROW = row(
    'prompt_cache = "5m"', 'prompt caching: "off" | "5m" | "1h" — 1h suits slow-paced play'
)


def _provider_migrations(
    seal: Callable[[str], str], is_sealed: Callable[[str], bool]
) -> list[Migration]:
    """providers.toml's shape-change table — a function, unlike the
    config table above, because its entries need the launch's sealer.
    Its sections carry the user's own names, so an entry here sweeps all
    of them — and runs after the move from an old config, so it cleans a
    section the same way wherever the section came from."""
    return [
        # 0.2.2 — thinking support became class knowledge of the provider.
        drop_key_everywhere("supports_thinking"),
        # 0.2.2 — api keys live sealed; a plain one (hand-typed, or left
        # by a launch that could not seal) is sealed as soon as possible.
        seal_api_keys(seal, is_sealed),
        # 0.4.0 — prompt caching arrives, on where the provider honours
        # cache breakpoints: the key lands in the file so an upgrader
        # SEES the setting exists; what a user already set stays. Named
        # sections only — the section's name is what picks the marking
        # client, so [openrouter] is exactly the section the key governs.
        # After keep_alive, which is the last key a provider section
        # renders before this one — and optional, so a section without it
        # falls through to the section's end, which is the same place.
        ensure_key("openrouter", "prompt_cache", PROMPT_CACHE_ROW, after="keep_alive"),
    ]


def migrate(
    files: SettingsFiles,
    secrets: Secrets,
    provider_defaults: dict[str, ProviderConfig],
    integration_defaults: dict[str, IntegrationConfig] | None = None,
) -> None:
    """The whole launch step over the settings files, in order: the
    config table (a typed web password replaced by its hash last), the
    provider move, the given providers' sections ensured, the providers
    table (plain api keys sealed; an unsealable line stays for the next
    launch — and a section founded just above gaining what the table
    adds, in the same launch), and the models and the thinking level an
    older state.toml still holds moved where they now live.
    providers.toml itself converges too: missing beside an existing
    config — a crash between the first-run writes, a hand deletion — it
    is founded empty here, for the ensured sections to fill. A missing
    config is bootstrap's business, and failures are swallowed — a
    migration is never worth a launch."""
    # The password is hashed after the shape moves, so a config that is
    # still gaining its [web] rows has them before this looks for one.
    update_config(
        files.config,
        files.backups_dir,
        [*_CONFIG_MIGRATIONS, hash_plain_password(secrets.hash, secrets.is_hashed)],
    )
    move_providers(files.config, files.providers, files.backups_dir)
    if files.config.exists() and not files.providers.exists():
        with contextlib.suppress(OSError):
            write_atomic(files.providers, "")
    ensure_providers(files.providers, files.backups_dir, provider_defaults)
    update_providers(
        files.providers,
        files.backups_dir,
        _provider_migrations(secrets.seal, secrets.is_sealed),
    )
    # integrations.toml the same way: written WHOLE where missing (a
    # config from before it, or a deleted file — no backup of nothing),
    # every known integration's section ensured, plain api keys sealed.
    if files.config.exists() and not files.integrations.exists():
        with contextlib.suppress(OSError):
            write_atomic(files.integrations, render_integrations(integration_defaults or {}))
    ensure_integrations(files.integrations, files.backups_dir, integration_defaults or {})
    update_settings_file(
        files.integrations, files.backups_dir, [seal_api_keys(secrets.seal, secrets.is_sealed)]
    )
    # Each rewrites state.toml whole and carries the other's keys along
    # (`state_file`), so the order is free.
    move_model_pins(files.state)
    move_think(files.state, files.models)
