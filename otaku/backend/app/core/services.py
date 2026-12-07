"""The app: otaku opened over one home folder — what one launch is made of
(the paths, the store, the providers, the integrations, the agents),
the channels a frontend holds (the agents', the crash log, the idle
hook), the backend's own reads of the settings files and the model in
use, and what the launch that opened it had to say (`LaunchFacts`). It
holds no story, no setting and no fact of its own: those are the
domain's reads and writes, every one taking the app first; what a
feature remembers this launch the app keeps for it by the feature's own
class, naming none (`_slot`).

The boundary is the DOMAIN: its modules use the underscore names, and
nothing above it does but the launch that composes the app (the
architecture test holds it: no `app._` outside the services and their machinery).

Concurrency: from the end of the launch the app has a thread of its own
(`backend.app.thread`), and every verb of the interface runs on it, one
at a time, whichever thread calls — `run` makes several calls one unit,
`stream` hands a reply's events across. The exceptions run on their
caller's thread: the channels below, the verbs marked `any_thread`
(`backend.base`), and the agents' futures (`agents.base.job.AgentJobFuture`),
which are thread-safe of their own.
"""

import contextlib
import datetime
import os
import threading
import time
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Self, TypeVar, cast

from otaku import prompts as prompts_file
from otaku.agents.runner import AgentRunner, AgentStatus
from otaku.backend.app import passwords
from otaku.backend.app.models import services as models
from otaku.backend.app.models.services import SavedModelSettings
from otaku.backend.app.paths import Paths
from otaku.backend.app.thread import AppThread
from otaku.backend.errors import Conflict, Refused, StoppingError, Unavailable
from otaku.formatting import pretty_path
from otaku.integrations import Integrations
from otaku.logging import ErrorLog
from otaku.prompts import Prompts
from otaku.providers import (
    Locality,
    OpenAIClient,
    ProviderError,
    Registry,
    find_thinking_off_level,
    templates,
)
from otaku.settings import config as config_file
from otaku.settings import models as models_file
from otaku.settings import state as state_file
from otaku.settings.config import Config, ConfigError
from otaku.settings.state import ModelRef, ModelRole, StateConfig
from otaku.store import Store

# How long the update check leaves between two asks.
_UPDATE_CHECK_INTERVAL = datetime.timedelta(hours=24)
# Any value turns the update check off, as `check_updates = false` does.
_DISABLE_UPDATE_CHECK_VAR = "OTAKU_DISABLE_UPDATE_CHECK"
# What dictation answers while no model is saved for it.
_NO_DICTATION_MODEL = "Choose a dictation model in /model first."

T = TypeVar("T")
E = TypeVar("E")
S = TypeVar("S")


class App:
    """otaku opened over one home folder: the handles every backend call
    reads through, and the channels a frontend holds. A plain class on
    purpose: `start` is the ONE constructor, and it owns the invariants a
    generated `__init__` would skip. Ends with `close()`."""

    # What one launch is made of (package-internal).
    _paths: Paths
    _store: Store
    _providers: Registry
    _integrations: Integrations  # as bound
    # The background agents' runner: the app's one handle on them — what
    # they do is the story's orchestrator's (`story.agents`).
    _agents_runner: AgentRunner
    # The app's own thread, and the queue every call goes through.
    _thread: AppThread
    # What its launch had to say — set by `open_app` once it is said.
    _launch_facts: "LaunchFacts"
    # What the features remember this launch, one value each, by its
    # class: each feature declares its own and reads it (`_slot`), and
    # the app names none. Memory only — a launch forgets them.
    _slots: dict[type, object]
    # Each settings file as last read, by its stat (`_read_file`).
    _file_cache: dict[Path, tuple[tuple[int, int, int] | None, Any]]
    # What a wait on the model does with the app's thread: the reads
    # queued answered, and False once the caller gave up (`AppThread.idle`).
    _on_idle: Callable[[], bool]
    # When the user last typed (`time.monotonic()`), 0.0 before any
    # keystroke: what waits for them to go quiet reads it.
    _typed_at: float
    _closed: bool

    @classmethod
    def start(
        cls,
        *,
        config: Config,
        paths: Paths,
        store: Store,
        providers: Registry,
        integrations: Integrations,
        agent_runner: AgentRunner,
    ) -> Self:
        """The app over one home folder. `config` is config.toml as the
        launch read it — a web password hashed where the file could not
        take the hash — standing until the file changes. Nothing is asked
        of a provider here: the launch makes the remembered model current
        (`_make_current`)."""
        app = cls.__new__(cls)
        app._paths = paths
        app._store = store
        app._providers = providers
        app._integrations = integrations
        app._agents_runner = agent_runner
        app._thread = AppThread()
        app._launch_facts = LaunchFacts()
        app._slots = {}
        app._file_cache = {paths.config_file: (_file_key(paths.config_file), config)}
        app._on_idle = app._thread.idle
        app._typed_at = 0.0
        app._closed = False
        return app

    def close(self) -> None:
        """Stop the app's thread — the job in hand given up on and waited
        out, every call still queued answered StoppingError — stop the
        agents (non-blocking) and close the store. Idempotent."""
        if self._closed:
            return
        self._closed = True
        self._thread.close()
        self._agents_runner.shutdown()
        self._store.close()

    # ---------- the channels a frontend holds ----------

    def start_agents(self, *, on_status: Callable[[], None] | None = None) -> None:
        """Start the background agents, the moment the frontend can draw
        (`open_app` builds it unstarted so no status line races the first
        draw) — `on_status` repainting where what they are doing shows
        (`api.app.status`), thread-safe on the caller's side. A second
        call starts nothing, and keeps the repaint hook it was given
        before."""
        if on_status is not None:
            self._agents_runner.on_status = on_status
        self._agents_runner.start()

    def note_typing(self) -> None:
        """The reader is typing: the time noted, for what waits for the user
        to go quiet. Called per keystroke; stays cheap. Any thread."""
        self._typed_at = time.monotonic()

    def record_crash(self, context: str, exc: BaseException) -> str:
        """A contained crash into the error log; the day-file's pretty
        path, for the one line the frontend prints. Never raises."""
        try:
            return pretty_path(ErrorLog(self._paths.logs_dir).record(context, exc))
        except Exception:
            return ""

    def check_for_update(self, fetch_latest_version: Callable[[], str | None]) -> None:
        """Ask for the version announced as current — `fetch_latest_version`,
        the cli's, as the backend reaches no network of its own — on a thread
        of its own, once more than 24 hours have passed since the last ask,
        unless config.toml or `OTAKU_DISABLE_UPDATE_CHECK` turns it off. The
        time is written before asking, so a failed ask waits its 24 hours too;
        the answer is kept for the next launch's banner
        (`LaunchFacts.newer_version`). Any thread."""
        now = datetime.datetime.now(datetime.UTC)

        def claim_check() -> bool:
            if (
                not self._config().check_updates
                or os.environ.get(_DISABLE_UPDATE_CHECK_VAR, "").strip()
            ):
                return False
            try:
                last = datetime.datetime.fromisoformat(self._state_config().update_checked_at)
                if now - last < _UPDATE_CHECK_INTERVAL:
                    return False
            except (ValueError, TypeError):  # never checked, or a time otaku did not write
                pass
            self._update_state_config(
                best_effort=True, update_checked_at=now.isoformat(timespec="seconds")
            )
            return True

        def query() -> None:
            if latest := fetch_latest_version():
                with contextlib.suppress(StoppingError):  # the app closed meanwhile
                    self.run(
                        lambda: self._update_state_config(
                            best_effort=True, update_latest_version=latest
                        )
                    )

        if self.run(claim_check):
            threading.Thread(target=query, daemon=True).start()

    def run(self, work: Callable[[], T], *, reading: bool = False) -> T:
        """`work` as ONE unit on the app's thread, nothing else running
        beside it — several calls that must see one state — the caller
        waiting for its answer or what it raised. `reading` promises it
        only reads, so it may run between a reply's events. Any thread;
        where it is on the app's own."""
        return self._thread.run(work, reading=reading)

    def stream(self, start: Callable[[], Iterator[E]]) -> Iterator[E]:
        """A reply on the app's thread, its events handed to the caller
        as they come: `start` refuses before the first, and closing the
        answer cancels the reply, what arrived kept. Any thread."""
        return self._thread.stream(start)

    def _run_nowait(self, work: Callable[[], object], context: str) -> None:
        """`run` without the wait (`AppThread.run_nowait`): `work` queued for
        the app's thread, the caller gone at once — a background thread's
        way onto the app (an agent's end). What it raises is filed in the
        error log under `context`; nothing runs once the app is closing."""

        def guarded() -> None:
            try:
                work()
            except Exception as e:
                self.record_crash(context, e)

        with contextlib.suppress(StoppingError):
            self._thread.run_nowait(guarded)

    def _slot(self, kind: type[S]) -> S:
        """What a feature remembers this launch: the app's one `kind`,
        made empty — `kind()` — the first time it is asked for. The
        feature declares the class and reads it here; the app names none.
        Any thread: two first asks at once still get one value."""
        value = self._slots.get(kind)
        if value is None:
            value = self._slots.setdefault(kind, kind())
        assert isinstance(value, kind)
        return value

    # ---------- primitives (backend package internal): the settings files ----------

    def _config(self) -> Config:
        """config.toml as it stands — the last good read where a hand
        edit left it unreadable: a broken line mid-run is never worth a
        failed turn, and the next launch says what is wrong with it."""
        return self._read_file(self._paths.config_file, self._load_config)

    def _state_config(self) -> StateConfig:
        """state.toml as it stands: the settings otaku writes itself."""
        return self._read_file(self._paths.state_file, lambda path: state_file.load(path)[0])

    def _prompts(self) -> Prompts:
        """The prompts, as prompts.toml stands — an override it cannot
        read passed over (and said at the launch)."""
        return self._read_file(self._paths.prompts_file, lambda path: prompts_file.load(path)[0])

    def _model_entries(self) -> dict[str, dict[str, object]]:
        """models.toml as it stands: each model's entry, by bare name."""
        return self._read_file(self._paths.models_file, models_file.load)

    def _update_state_config(self, *, best_effort: bool = False, **fields: Any) -> None:
        """Change what state.toml holds — `fields` are `StateConfig`'s own —
        over the file as it stands, the ONE door, so no setter can change
        a value and forget to persist it. Raises Unavailable where the
        file could not be written: nothing changed. `best_effort` is for
        what is never worth failing the call it rides: the story landed
        in."""
        try:
            state_file.save(self._paths.state_file, replace(self._state_config(), **fields))
        except OSError as e:
            if not best_effort:
                raise Unavailable(f"Not saved — state.toml could not be written: {e}") from e

    def _read_file(self, path: Path, load: Callable[[Path], T]) -> T:
        """A settings file as it stands now: read again whenever its stat
        changed — a write here, a hand edit, another process — and from
        memory otherwise. The inode is in the key because every write
        replaces the file whole (`write_atomic`): two writes within one
        tick of the clock, of one size, still differ there."""
        key = _file_key(path)
        held = self._file_cache.get(path)
        if key is not None and held is not None and held[0] == key:
            return cast(T, held[1])
        value = load(path)
        self._file_cache[path] = (key, value)
        return value

    def _load_config(self, path: Path) -> Config:
        """config.toml read for `_config`: the last good read kept where it
        will not parse, a web password the file still holds typed hashed
        in memory, as the launch hashes it."""
        try:
            config = config_file.load(path)
        except ConfigError:
            held = self._file_cache.get(path)
            if held is None:
                raise
            return cast(Config, held[1])
        if config.web_password and not passwords.is_hashed(config.web_password):
            config = replace(config, web_password=passwords.hash(config.web_password))
        return config

    # ---------- primitives: the models in use ----------

    def _model(self, role: ModelRole) -> ModelRef | None:
        """The model `role` asks: the one saved for it — the writing one is
        the model in use — extraction asking the writing one where none
        is. None for none; a saved one naming a provider that is not
        configured is passed over (the launch says so)."""
        model = self._state_config().model(role)
        if model is not None and model.provider in self._providers.list():
            return model
        return self._model(ModelRole.WRITING) if role is ModelRole.EXTRACTION else None

    def _client(self, model: ModelRef | None) -> OpenAIClient | None:
        """The client that serves `model`; None for none."""
        return self._providers.get_openai_client(model.provider) if model is not None else None

    def _model_facts(self) -> "models.ModelFacts":
        """The model in use as it stands (`ModelFacts`) — read off what is
        cached, nothing asked of an engine."""
        model = self._model(ModelRole.WRITING)
        client = self._client(model)
        row = client.models.cached(model.name) if client is not None and model is not None else None
        caps = row.capabilities if row is not None else None
        template = (
            templates.resolve(
                self._model_settings(model.name).text_template,
                row.text_template if row is not None else None,
                model.name,
            )
            if model is not None
            else None
        )
        return models.ModelFacts(
            model=model,
            client=client,
            row=row,
            vision=caps is not None and caps.vision is True,
            text_completion=caps is not None and caps.text_completion is True,
            text_template=template,
            on_cloud=self._is_on_cloud(),
        )

    def _is_on_cloud(self) -> bool:
        """Whether what is typed or said leaves this machine: the model a
        role asks is on a hosted catalog — the story's, dictation's, the
        one decisions ask, or lore extraction's while it runs on idle
        (with idle extraction off the story leaves only when a pass is
        asked for, so its model says nothing here). The generic provider
        is not a catalog: its url could name one, but the marker says
        what is known, not what might be. Off the cache, nothing asked
        of an engine."""
        roles = [ModelRole.WRITING, ModelRole.DICTATION, ModelRole.DECISION]
        if self._config().lore_enabled:
            roles.append(ModelRole.EXTRACTION)
        for role in roles:
            model = self._model(role)
            client = self._client(model)
            if model is None or client is None:
                continue
            if client.locality_of(model.name) is Locality.REMOTE:
                return True
        return False

    def _make_current(self) -> list[str]:
        """The model in use made current — at launch and on a switch —
        and what its saved settings have to be told, as sentences.

        Its row is read first, so what the menus read off the cache, how
        its thinking is set above all, is there before the first turn's
        ask would fill it in. A LOCAL engine is asked at once, over its
        own socket: a /set think menu must not change under the reader
        between the first keystroke and the first reply. A REMOTE
        catalog's row lives across the internet and a launch does not
        wait for that, so it is asked on a thread of its own and lands
        moments later — until then the menus offer everything, as they do
        for an engine that does not answer. The generic provider is not
        asked: its cache fills on the first listing.

        Then each saved value the vocabulary no longer makes sense of is
        said (`models.entry_notes`). And an entry with no think
        key reads as OFF where the provider says the model thinks — the
        level that turns its thinking off (`find_thinking_off_level`),
        written as `/set think off` would write it, so from then on the
        model has a row and every word means what it always did — and as
        nothing where the provider cannot describe the model or says it
        does not think: no row, unset until the provider can say."""
        model = self._model(ModelRole.WRITING)
        client = self._client(model)
        if model is None or client is None:
            return []
        if client.locality is Locality.LOCAL:
            with contextlib.suppress(Exception):
                client.models.get(model.name)
        elif client.locality is Locality.REMOTE:

            def read() -> None:
                with contextlib.suppress(Exception):
                    client.models.get(model.name)

            threading.Thread(target=read, name="otaku-model-read", daemon=True).start()
        notes = models.entry_notes(self._model_entries().get(model.name, {}), model.name)
        if self._model_settings(model.name).think is None:
            found = client.models.cached(model.name)
            word = find_thinking_off_level(found.capabilities if found is not None else None)
            if word is not None:
                try:
                    self._write_model_settings(model.name, {models_file.THINK_KEY: word})
                except Refused as e:
                    notes.append(f"Think for {model.name} stays unset. {e}")
        return notes

    def _model_settings(self, name: str) -> SavedModelSettings:
        """A model's saved settings — its entry in models.toml, saved under
        its bare name — as the vocabulary reads them."""
        return models.read_entry(self._model_entries().get(name, {}) if name else {})

    def _write_model_settings(
        self, name: str, changes: Mapping[str, object], *, drop: Collection[str] = ()
    ) -> None:
        """Write a model's entry: the file read as it stands, `changes`
        laid over it and `drop` taken out — the rest as written, so a hand
        edit or another process's write is never lost. Raises Unavailable
        where the file could not be written: nothing changed."""
        entry = {
            key: value
            for key, value in {**self._model_entries().get(name, {}), **changes}.items()
            if key not in drop
        }
        try:
            models_file.save(self._paths.models_file, name, entry)
        except (OSError, ValueError) as e:
            raise Unavailable(f"Not saved — models.toml could not be written: {e}") from e


@dataclass(frozen=True)
class LaunchFacts:
    """What the launch that opened the app had to say before anything
    else could: `notices`, its REPORTS — created files, stale settings,
    keys that would not open — shown before the banner; and `hint`, the
    one BOLD line shown after the resumed scene (the sample-story hint),
    where a hint belongs and a warning does not; "" for none; and
    `newer_version`, the version the last update check found announced,
    where it is later than this otaku — for the banner; "" for none."""

    notices: tuple[str, ...] = ()
    hint: str = ""
    newer_version: str = ""


# ---------- the app's own facts, for the interface ----------


def launch_facts(app: App) -> LaunchFacts:
    """What the launch that opened the app had to say."""
    return app._launch_facts


def dictation_check(app: App) -> tuple[ModelRef, tuple[str, ...]]:
    """The model saved for dictation, and the recordings its engine takes,
    by extension, WAV first. Raises Conflict while none is saved. Safe
    from any thread."""
    model, client = _dictation_client(app)
    return model, tuple(sorted(client.dictation.formats, key=lambda name: (name != "wav", name)))


def dictate(app: App, audio: bytes, audio_format: str) -> str:
    """What is said in `audio`, a recording in `audio_format`, written
    down by the model saved for dictation. Raises Conflict while none
    is, Unavailable for what the engine refuses. Safe from any thread:
    it reads the files and asks the provider, never the store."""
    model, client = _dictation_client(app)
    try:
        # A user call: the agents give way on its engine while it lasts.
        with app._agents_runner.give_way(model.provider):
            return client.dictation.transcribe(model.name, audio, audio_format)
    except ProviderError as e:
        raise Unavailable(str(e)) from e
    finally:
        app._slot(models.LastPlayRequests).forget(model.provider)


def _dictation_client(app: App) -> tuple[ModelRef, OpenAIClient]:
    """The model saved for dictation and the client that serves it.
    Raises Conflict while none is saved."""
    model = app._model(ModelRole.DICTATION)
    client = app._client(model)
    if model is None or client is None:
        raise Conflict(_NO_DICTATION_MODEL)
    return model, client


def get_agent_statuses(app: App) -> dict[str, AgentStatus]:
    """Each background agent as it stands, by its name (`extractor`,
    `supervisor`, `warm-up`): at work while a job of its runs, its line
    the run's progress or a failure held until its next run. One
    snapshot; safe from any thread."""
    return app._agents_runner.statuses()


def _file_key(path: Path) -> tuple[int, int, int] | None:
    """A file's identity as `App._read_file` keys it; None where it is
    not there."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_ino, stat.st_mtime_ns, stat.st_size)
