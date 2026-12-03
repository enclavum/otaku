"""The launch: one home folder becomes a live App — as functions, not a
class; the app itself is the product.

`open_app` is the whole composition — paths, config (first-run write
+ convergent migrations), the key ceremony (the content plane's cipher,
shared by the store and the request log), providers (sealed keys opened,
values injected into the registry), store, agents, the samples seeded
(`backend._samples`) — and
it never prints: what a frontend should say rides on the app, its
`LaunchFacts`, read as `api.app.get().launch_facts`.
The module also carries the launch pieces cli needs alone (`otaku logs
requests` unlocks the way the app does; `otaku uninstall` purges).
"""

import contextlib
import re
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, TypeVar

from otaku import __version__, encryption
from otaku import prompts as prompts_file
from otaku.agents.extractor.agent import Extractor
from otaku.agents.illustrator.agent import Illustrator
from otaku.agents.runner import AgentRunner
from otaku.agents.supervisor.agent import Supervisor
from otaku.agents.warm_up.agent import WarmUp
from otaku.backend import _samples
from otaku.backend.api import Api
from otaku.backend.app import passwords
from otaku.backend.app.core.services import App, LaunchFacts
from otaku.backend.app.paths import Paths
from otaku.backend.app.settings import services as domain_settings
from otaku.backend.errors import NO_MODEL_HINT
from otaku.encryption import AskSecret, Cipher, SealedError

# What `open_app` raises when a piece refuses, for the caller to catch.
from otaku.encryption import EncryptionError as EncryptionError
from otaku.formatting import pretty_path
from otaku.integrations import Integrations, default_sections
from otaku.logging import AgentsLog, ErrorLog, IntegrationsLog, LogLevel, RequestLog, SystemLog
from otaku.prompts import migrations as prompt_migrations
from otaku.providers import ProviderConfig, Registry, autoconfigure
from otaku.settings import Secrets, migrations, write_atomic
from otaku.settings import config as config_file
from otaku.settings import integrations as integrations_file
from otaku.settings import providers as providers_file
from otaku.settings import state as state_file
from otaku.settings.config import Config
from otaku.settings.config import ConfigError as ConfigError
from otaku.settings.integrations import IntegrationConfig, IntegrationSettings
from otaku.settings.state import ModelRole
from otaku.store import DatabaseError as DatabaseError
from otaku.store import Store, is_encrypted

# The error log's days while `[logs] days = 0` has the other logs off.
_ERROR_LOG_DAYS = 7

# A version as PEP 440 spells a release or a pre-release of one:
# 0.11.0, 0.11.0a1, 0.11.0b2, 0.11.0rc1.
_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:(a|b|rc)(\d+))?")
_PRE_RELEASES = ("a", "b", "rc")

# What a launch says of a model pinned for a role whose provider is no
# longer configured, the pin dropped.
_STALE_MODEL_PIN = {
    ModelRole.WRITING: "The remembered model ({spec}) names no configured provider.",
    ModelRole.EXTRACTION: (
        "The remembered extraction model ({spec}) names no configured provider; "
        "lore extraction uses the model you play with."
    ),
    ModelRole.DICTATION: (
        "The remembered dictation model ({spec}) names no configured provider; "
        "dictation has no model."
    ),
    ModelRole.DECISION: (
        "The remembered decision model ({spec}) names no configured provider; "
        "decisions have no model."
    ),
}


def open_app(root: str | Path | None = None, *, ask_secret: AskSecret | None = None) -> App:
    """The launch over `root` (default otaku's home folder,
    `otaku.home_folder`, which the env vars move).
    `ask_secret` answers the passphrase provider — a frontend passes its
    own prompt; None refuses a passphrase-encrypted store rather than
    block headless. Order: config before cipher before store (the key
    ceremony must precede any content); the agents are built but not
    started — the frontend starts them once it can repaint. A fresh
    database is seeded with the shipped sample stories (`backend._samples`;
    the first by name remembered as the one to land in), the hint
    landing in `LaunchFacts.hint` (the one bold post-scene line); EVERY
    settings-file warning (state, prompts, providers, keys) joins
    `LaunchFacts.notices`, and the store's admin facts go to the system
    log — the ones it marks `show` (a migration that ran, a failed
    backup) joining the notices too: below backend nothing prints
    conversation. The one sanctioned stderr voice below cli is the
    append-only logs' own last-resort write-failure warning; everything
    else on stderr is cli's `otaku:` diagnostics. Raises ConfigError,
    EncryptionError, or DatabaseError when a piece refuses; the caller ends
    with `app.close()`."""
    paths = Paths.resolve(root)
    config, providers, integration_settings, notices = _load_config(paths)
    prompts_file.write_stub(paths.prompts_file)
    _, prompt_warnings = prompts_file.load(paths.prompts_file)
    notices += prompt_warnings
    cipher = _unlock_cipher(config, paths, ask_secret=ask_secret)
    state, state_warnings = state_file.load(paths.state_file)
    notices += state_warnings
    # `[logs] days = 0` turns every log off but the error log, which is
    # always written, and keeps its own days then.
    request_log = RequestLog(paths.logs_dir, cipher, keep_days=config.log_days)
    integrations_log = IntegrationsLog(paths.logs_dir, cipher, keep_days=config.log_days)
    system_log = SystemLog(paths.logs_dir, keep_days=config.log_days)
    agents_log = AgentsLog(paths.logs_dir, keep_days=config.log_days)
    error_log = ErrorLog(paths.logs_dir, keep_days=config.log_days or _ERROR_LOG_DAYS)
    # ONE providers dict for the whole app: the registry the panel
    # updates is what every resolution reads, so a provider added or
    # edited there is visible everywhere at once. The invariant: names
    # are the stable handle — a config may swap under a running pass,
    # which resolves its client by name.
    registry = Registry(
        providers,
        request_sink=request_log,
        error_sink=error_log,
        smooth=config.smooth_streaming,
    )
    # A section named for no supported provider is not served, and the
    # file is the user's: it stays, and the launch says it is passed over.
    notices += [
        f"Ignoring provider section [{name}]: no supported provider is named so."
        for name in registry.ignored
    ]
    integrations = Integrations.bind(integration_settings, integration_sink=integrations_log)
    # A model remembered for a role whose provider is still configured
    # stands; a stale one is reported and dropped — the writing one leaves the
    # app modelless, every model-facing door saying so until a pick;
    # extraction then follows the writing one, dictation and decisions
    # have none.
    stale: dict[str, Any] = {}
    kept = dict(state.models)
    for role, spec in state.models.items():
        model = state.model(role)
        if model is None or model.provider not in providers:
            notices.append(_STALE_MODEL_PIN[role].format(spec=spec))
            if role is ModelRole.WRITING:
                notices.append(NO_MODEL_HINT)
            del kept[role]

    fresh = not paths.database_file.exists()
    store = Store.open(
        paths.database_file, cipher, backups_dir=paths.backups_dir, keep=config.backups
    )
    # After the day's backup, before the agents' connection.
    store.cleanup()
    # The store's admin facts are the system log's — except the ones it
    # marks `show`: a ladder that ran, a backup that failed, a vacuum.
    # Those the user is told, before the banner, with the launch's other
    # reports.
    for note in store.notes:
        system_log.record(note.text, LogLevel[note.level])
        if note.show:
            notices.append(note.show)
    pruned = sum(
        log.prune() for log in (request_log, integrations_log, system_log, agents_log, error_log)
    )
    if pruned:
        system_log.record(f"logs pruned: {pruned} old file(s) removed")
    # The agents' own store connection (WAL makes the concurrent write
    # safe), opened lazily on its thread, with no `keep` — the store's
    # open above owns the snapshots. The extractor agent runs whatever
    # [lore_extraction] says: `enabled` only gates the idle scheduling, so
    # a forced pass always has its one path. Which runs first is each
    # agent's priority (`AgentPolicy`); what the agents do, the story's
    # orchestrator (`story.agents.orchestrator.AgentOrchestrator`).
    agent_runner = AgentRunner(
        lambda: Store.open(paths.database_file, cipher, backups_dir=paths.backups_dir),
        registry,
        agents_log,
        (Illustrator(), Supervisor(), WarmUp(), Extractor()),
        errors=error_log,
    )
    try:
        app = App.start(
            config=config,
            paths=paths,
            store=store,
            providers=registry,
            integrations=integrations,
            agent_runner=agent_runner,
        )
    except BaseException:
        store.close()
        raise
    if kept != state.models:
        stale["models"] = kept
    if stale:
        app._update_state_config(best_effort=True, **stale)
    notices += app._make_current()
    notices += domain_settings.unusable_variables()
    hint = ""
    if fresh and config.seed_sample:
        notices += _samples.seed(app)
        hint = _samples.HINT if Api(app).settings.get().last_story is not None else ""
    app._launch_facts = LaunchFacts(
        tuple(notices), hint, _newer_version(state.update_latest_version)
    )
    # Everything above ran on the caller's thread; from here every call
    # runs on the app's own (`backend.app.thread`).
    app._thread.start()
    return app


def config_path(root: str | Path | None = None) -> Path:
    """config.toml, in the home folder `root` names or the one resolved."""
    return Paths.resolve(root).config_file


def request_log(
    root: str | Path | None = None, *, ask_secret: AskSecret | None = None
) -> RequestLog:
    """The request log, unlocked the way the app unlocks — cli's one door
    to the sealed bodies, over config.toml as it stands: no first run, no
    migration. `ask_secret` answers the passphrase provider, exactly as
    at launch: a sealed log stays readable to whoever can open the store.
    Raises ConfigError/EncryptionError."""
    paths = Paths.resolve(root)
    cipher = _unlock_cipher(_read_config(paths), paths, ask_secret=ask_secret)
    return RequestLog(paths.logs_dir, cipher)


def integrations_log(
    root: str | Path | None = None, *, ask_secret: AskSecret | None = None
) -> IntegrationsLog:
    """The integrations log, unlocked as the request log is
    (`request_log`): its bodies are sealed alike. Raises
    ConfigError/EncryptionError."""
    paths = Paths.resolve(root)
    cipher = _unlock_cipher(_read_config(paths), paths, ask_secret=ask_secret)
    return IntegrationsLog(paths.logs_dir, cipher)


def system_log(root: str | Path | None = None) -> SystemLog:
    """The system log for `otaku update` to write: off by `[logs] days`
    where config.toml can be read."""
    paths = Paths.resolve(root)
    return SystemLog(paths.logs_dir, keep_days=_log_days(paths))


def _read_config(paths: Paths) -> Config:
    """config.toml as it stands, for what reads it outside a launch — the
    defaults where there is none. Raises ConfigError when it does not
    parse."""
    if not paths.config_file.exists():
        return Config()
    return config_file.load(paths.config_file)


def _log_days(paths: Paths) -> int | None:
    """`[logs] days` as config.toml says it; None where it cannot be read."""
    try:
        return _read_config(paths).log_days
    except ConfigError:
        return None


# ---------- launch internals ----------


def purge(root: str | Path | None = None) -> Path:
    """Delete the home folder — every story, picture, backup, setting and log
    in it — and its keys in the OS keychain; the dir purged. Only otaku's
    own folders go, and the dir itself only where they were all it held:
    one an env var points at keeps whatever else is in it."""
    paths = Paths.resolve(root)
    encryption.purge_keychain_items(paths.keychain_service)
    for folder in (
        paths.configs_dir,
        paths.database_dir,
        paths.logs_dir,
        paths.custom_web_dir,
        paths.cert_dir,
    ):
        if folder.exists():
            shutil.rmtree(folder)
    with contextlib.suppress(OSError):  # something else is in it
        paths.root.rmdir()
    return paths.root


def _newer_version(latest_version: str) -> str:
    """`latest_version` where it is a later version than this otaku's,
    compared number by number — 0.10.0 is later than 0.9.0, and a release
    later than its pre-releases: 0.11.0 than 0.11.0rc1; "" otherwise, and
    where either is spelled otherwise (`_VERSION`)."""
    theirs, ours = _version_key(latest_version), _version_key(__version__)
    return latest_version if theirs and ours and theirs > ours else ""


def _version_key(version: str) -> tuple[int, ...]:
    """`version` as what orders it: its three numbers, then a pre-release
    below the release — alpha, beta, rc, each by its number; () for one
    spelled otherwise."""
    found = _VERSION.fullmatch(version)
    if found is None:
        return ()
    major, minor, patch, phase, number = found.groups()
    pre = (0, _PRE_RELEASES.index(phase), int(number)) if phase else (1, 0, 0)
    return (int(major), int(minor), int(patch), *pre)


def _load_config(
    paths: Paths,
) -> tuple[Config, dict[str, ProviderConfig], IntegrationSettings, list[str]]:
    """The config, the providers and the integrations (typed by
    `settings.providers` and `settings.integrations` — no conversion
    anywhere), and the notices to show: the files written at first run,
    migrated to the current shape always — first run included, so an
    autoconfigured plain api key (omlx's, say) is sealed by the very
    launch that wrote it, and a typed web password replaced by its hash
    — and sealed api keys resolved for the app, the providers' and
    the integrations' alike (one that will not open is warned about and
    its section runs keyless). Raises ConfigError when a file does not
    parse."""
    paths.ensure_tree()
    notices: list[str] = []
    if not paths.config_file.exists():
        write_atomic(paths.config_file, Config().to_toml())
        if not paths.providers_file.exists():
            write_atomic(paths.providers_file, providers_file.render(autoconfigure()))
        if not paths.integrations_file.exists():
            write_atomic(
                paths.integrations_file,
                integrations_file.render(default_sections()),
            )
        notices.append(f"Created {pretty_path(paths.config_file)}")
    secrets = Secrets(
        seal=_sealer(paths),
        is_sealed=encryption.is_sealed,
        hash=passwords.hash,
        is_hashed=passwords.is_hashed,
    )
    migrations.migrate(paths.settings_files, secrets, autoconfigure(), default_sections())
    prompt_migrations.migrate(paths.prompts_file, paths.config_backups_dir)
    config = config_file.load(paths.config_file)
    if config.web_password and not passwords.is_hashed(config.web_password):
        # The migration left it plain — the file could not be written, or
        # the value is not a string: hashed in memory for this run, and
        # in the file by the next launch that can. Nothing past this line
        # sees it typed.
        config = replace(config, web_password=passwords.hash(config.web_password))
    providers, key_warnings = _resolve_api_keys(paths, providers_file.load(paths.providers_file))
    integration_settings = integrations_file.load(paths.integrations_file)
    integrations, more_warnings = _resolve_api_keys(paths, integration_settings.integrations)
    for name, section in integrations.items():
        if section.subsections:  # an engine's key sits in its subsection
            subsections, sub_warnings = _resolve_api_keys(paths, dict(section.subsections))
            integrations[name] = replace(section, subsections=subsections)
            more_warnings += sub_warnings
    integration_settings = replace(integration_settings, integrations=integrations)
    return config, providers, integration_settings, notices + key_warnings + more_warnings


def _unlock_cipher(config: Config, paths: Paths, *, ask_secret: AskSecret | None = None) -> Cipher:
    """The content-plane cipher over the configured encryption. Refuses
    an encrypted database whose keystore is missing BEFORE the ceremony
    could mint a fresh key over it — unlock would otherwise make every
    sealed row permanently unreadable. Raises EncryptionError."""
    # `section`, not `encryption`: that name is the package's here.
    section = config.encryption
    if (
        section.provider != "none"
        and is_encrypted(paths.database_file) is True
        and not paths.keys_file.exists()
    ):
        raise EncryptionError(
            f"{pretty_path(paths.keys_file)} is missing, but "
            f"{pretty_path(paths.database_file)} is encrypted. Its content can only "
            "be read with the key that keystore holds — restore it from backup "
            "(together with its KEK), or move the database aside."
        )
    try:
        return encryption.unlock(
            section.provider,
            keys_file=paths.keys_file,
            kek_file=paths.kek_file,
            service=paths.keychain_service,
            retrieve_command=section.retrieve_command,
            ask=ask_secret,
        )
    except EncryptionError as e:
        raise EncryptionError(f"Could not unlock encryption: {e}") from e


def _sealer(paths: Paths) -> Callable[[str], str]:
    """The seal function migrations run under: best-effort, per their
    contract — a value that cannot seal comes back unchanged and stays
    plain in the file for the next launch to retry."""

    def best_effort(value: str) -> str:
        try:
            return encryption.seal(
                value, key_file=paths.config_key_file, service=paths.keychain_service
            )
        except SealedError:
            return value

    return best_effort


# The two settings types that carry a sealed api key, resolved alike.
_Keyed = TypeVar("_Keyed", ProviderConfig, IntegrationConfig)


def _resolve_api_keys(
    paths: Paths, providers: dict[str, _Keyed]
) -> tuple[dict[str, _Keyed], list[str]]:
    """The providers with sealed api keys opened for the app, plus a
    warning line per key that would not open — its provider keeps an
    empty key, so requests go out unauthenticated rather than with a
    dead token. The sealing key is fetched once for the whole pass — a
    launch never asks the OS keychain per provider."""
    resolved: dict[str, _Keyed] = {}
    warnings: list[str] = []
    unseal = encryption.opener(key_file=paths.config_key_file, service=paths.keychain_service)
    for name, config in providers.items():
        if encryption.is_sealed(config.api_key):
            try:
                config = replace(config, api_key=unseal(config.api_key))
            except SealedError as e:
                warnings.append(
                    f"The api key for {name!r} cannot be unsealed ({e}); "
                    "enter it again in the model picker."
                )
                config = replace(config, api_key="")
        resolved[name] = config
    return resolved, warnings
