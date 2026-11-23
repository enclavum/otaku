"""The story's background agents orchestrated (`AgentOrchestrator`):
which agents act on each of a story's events, the jobs it builds for
them, and what follows each job's end."""

import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from dataclasses import dataclass, replace

from otaku.agents.base.job import AgentJob, AgentJobFuture, AgentJobResult
from otaku.agents.extractor.job import (
    ExtractionSettings,
    ExtractorJob,
    ExtractorResult,
    ExtractorStatus,
)
from otaku.agents.runner import EXTRACTOR, SUPERVISOR, WARM_UP
from otaku.agents.supervisor.job import (
    SupervisorClarification,
    SupervisorJob,
    SupervisorMode,
    SupervisorResult,
    SupervisorSettings,
    SupervisorStatus,
)
from otaku.agents.warmup.job import WarmUpJob
from otaku.backend.app.core.services import App
from otaku.backend.app.models.services import CompletionType
from otaku.backend.library.cards import services as library_cards
from otaku.backend.story.request import assemble
from otaku.backend.story.settings.services import StorySettings, settings_of
from otaku.context import assembler
from otaku.context.assembler import summarized_scenes
from otaku.context.prompt import AssembledPrompt, Provenance, estimate_tokens
from otaku.providers import Locality
from otaku.settings.state import ModelRef, ModelRole
from otaku.store.schema import Message

# The orchestrator's own column in the agents log.
_SOURCE = "orchestrator"
# Where a job's end that failed to be followed is filed in the error log.
_FOLLOW_UP = "agents follow-up"
# How long a turn's review waits before it may run, in seconds: a line
# sent meanwhile cancels it, and the next turn's review covers both.
_SUPERVISOR_DELAY = 3.0
# The reader's longest lines the next turn's layout is weighed against
# (`_is_next_prompt_different`): a line about as long as the longest of these.
_RECENT_LINES = 20


class AgentOrchestrator:
    """Decides what the story's background agents do, and has the app's
    runner (`App._agents_runner`) do it — every job submitted with the reason it
    is asked for, every decision written to the agents log under the
    orchestrator's name: ids, counts and reasons, never story text.

    A hook is called from a point in the code once something has happened
    there, and is named for what happened (`on_…`): the orchestrator
    decides what follows, and the caller waits for nothing. A direct
    agent call is a service asking an agent to act now: it answers the
    job's future, for the reader to watch.

    Story hooks:

    - A turn begins — a line, a continue, a regenerate: every warm-up
      not ended is cancelled, and the story's review not ended, waiting
      or running (`on_turn_started`).
    - A turn ends (`on_turn_ended`): clean and no regenerate, the
      supervisor where the story has one, reading the whole story or its
      last messages (`_supervisor_mode`), deferred until its delay is
      over; clean, the warm-up where the next prompt differs from this
      one before its end and the story's warm-up is on; with a reply
      landed, the extractor where extraction and the story's extractor
      are on, deferred until the user is idle.
    - The story moves back — an undo, a revert: its waiting jobs are
      dropped (`on_story_moved_back`).
    - The story is deleted: its jobs are dropped, waiting or running
      (`on_story_deleted`).

    Agent timers — each agent that defers has its timer (`_AgentTimer`),
    started whenever one of its jobs is deferred — submitted so, or put
    back so by the runner after a user call — and releasing that agent's
    alone:

    - The user goes idle — quiet for `[lore_extraction] idle_seconds`
      since a pass was last deferred: the extractor's deferred passes are
      released (`on_extractor_due`).
    - A review's delay is over — `_SUPERVISOR_DELAY` since one was last
      deferred: the supervisor's deferred reviews are released
      (`on_supervisor_due`).

    Direct agent calls:

    - The reader forces an extraction pass: the extractor, at once,
      whatever its switches say (`force_extraction`).
    - The reader forces a review at a message: the supervisor there, at
      once (`force_review`).
    - The author answers a review's question: the review again, with the
      answers (`answer_review_question`).

    Agent hooks — a job's end, handed to the app's thread, never waited
    on by the agents':

    - A pass that closed a scene, or asked a model other than the turns',
      is followed by the warm-up where the story's is on, cut to the
      window the last turn ran at (`_on_extractor_ended`).
    - A review that stored a state has its job kept for the author's
      answer (`_on_supervisor_ended`).

    It keeps nothing itself, so it is made where it is used, over the
    app; what must outlast a call this launch — the review that last
    stored each story's state, the window each model's last turn was cut
    to — the app holds for it (`_OrchestratorMemory`, `App._slot`)."""

    def __init__(self, app: App) -> None:
        self._app = app

    # ---------- story hooks ----------

    def on_turn_started(self, story_id: int) -> None:
        """A turn is submitted: every warm-up not ended is cancelled,
        waiting or running — the turn's own request is what the engine
        reads next, and a warm-up sent after it would push it out for an
        older prefix — and so is the story's review: the turn's own review
        covers its messages."""
        runner = self._app._agents_runner
        cancelled = sum(future.cancel() for future in runner.unfinished(WARM_UP))
        if cancelled:
            self._record(f"cancels {cancelled} {WARM_UP} job(s): a turn began (story {story_id})")
        review = runner.future(SUPERVISOR, story_id)
        if review is not None and review.cancel():
            self._record(f"cancels {SUPERVISOR} ({review.job.label}): a turn began")

    def on_turn_ended(
        self,
        story_id: int,
        model: ModelRef,
        sent: AssembledPrompt,
        chain: Sequence[Message],
        context_window: int | None,
        *,
        clean: bool,
        landed: bool,
        is_regen: bool,
    ) -> None:
        """Every agent job a turn calls for, submitted at its end — which
        of them runs first is the runner's. On a clean end but a
        regenerate's, the supervisor's, over the request the turn ended on
        (`sent`) and the story's rows as they stand, waiting
        `_SUPERVISOR_DELAY` — a reply cut, failed or taken again is covered
        by the next turn's review. On a clean end, where the story's
        warm-up is on, the warm-up's where the next prompt differs from
        this one before its end (`_is_next_prompt_different`). Wherever a
        reply landed, the extractor's, where extraction and the story's
        extractor are on: what landed is story. The window the turn was
        cut to is kept for a warm-up after a pass."""
        app = self._app
        settings = settings_of(app, story_id)
        self._memory.turn_windows[model] = context_window
        if clean and not is_regen:
            supervisor_job = self._build_supervisor_job(
                story_id, model, sent, chain, context_window
            )
            if supervisor_job is not None:
                self._submit(supervisor_job, reason="a turn ended clean", deferred=True)
        if (
            clean
            and settings.warm_up.enabled
            and self._is_next_prompt_different(story_id, sent, chain)
        ):
            warm_up = self._build_warm_up_job(story_id, context_window, chain)
            if warm_up is not None:
                self._submit(
                    warm_up, reason="the next request summarizes a scene the last one sent verbatim"
                )
        if landed and app._config().lore_enabled and settings.extractor.enabled:
            self._submit(
                self._build_extractor_job(story_id), reason="a reply landed", deferred=True
            )

    def on_story_moved_back(self, story_id: int, *, reason: str) -> None:
        """The story moves back — `reason` says how: its waiting jobs are
        dropped, what they would cover gone; one running finishes."""
        dropped = self._app._agents_runner.drop_pending(story_id)
        if dropped:
            self._record(f"drops {dropped} pending job(s) (story {story_id}): {reason}")

    def on_story_deleted(self, story_id: int) -> None:
        """The story is deleted: its jobs are dropped, waiting or running —
        what they would write has no story to go to."""
        dropped = self._app._agents_runner.drop_story(story_id)
        if dropped:
            self._record(f"drops {dropped} job(s) (story {story_id}): the story was deleted")

    # ---------- agent timers ----------

    def _timers(self) -> dict[str, "_AgentTimer"]:
        """The timer of each agent that defers, by its name, made at the
        first job deferred; an agent's is started as one of its jobs is
        submitted deferred (`_submit`), and as the runner puts one back
        after a user call (`on_put_back`)."""
        memory = self._memory
        if not memory.timers:
            app = self._app
            extractor_delay = app._config().idle_seconds
            # fmt: off
            timers = {
                EXTRACTOR: _AgentTimer(app, EXTRACTOR, extractor_delay, self.on_extractor_due, reset_on_typing=True),
                SUPERVISOR: _AgentTimer(app, SUPERVISOR, _SUPERVISOR_DELAY, self.on_supervisor_due, reset_on_typing=False),
            }
            # fmt: on
            memory.timers = timers
            app._agents_runner.on_put_back = lambda agent: timers[agent].start()
        return memory.timers

    def on_extractor_due(self) -> None:
        """The user has been quiet for the idle time (`App.note_typing`,
        `[lore_extraction] idle_seconds`): the extractor's deferred passes
        are released — the ones landed replies asked for."""
        released = self._app._agents_runner.release(EXTRACTOR)
        if released:
            self._record(f"releases {released} {EXTRACTOR} job(s): the user is idle")

    def on_supervisor_due(self) -> None:
        """A review's delay is over (`_SUPERVISOR_DELAY`): the supervisor's
        deferred reviews are released."""
        released = self._app._agents_runner.release(SUPERVISOR)
        if released:
            self._record(f"releases {released} {SUPERVISOR} job(s): the delay is over")

    # ---------- direct agent calls ----------

    def force_extraction(self, story_id: int) -> AgentJobFuture:
        """The reader forces an extraction pass: the extractor, at once, its gate and
        settle margin dropped, and whatever its switches say — its future
        answered."""
        job = self._build_extractor_job(story_id, force=True)
        return self._submit(job, reason="the reader forced a pass")

    def force_review(
        self, story_id: int, message_id: int, mode: SupervisorMode | None = None
    ) -> AgentJobFuture | None:
        """The reader forces a review at a message on the story's chain: the
        supervisor over the story up to there, at once, the state there
        replaced — its future; None where the message is not on the chain,
        the story has no supervisor, the turns no model, or the play's
        request there does not fit. It reads the story as `mode` says,
        else as the story's reviews do (`_supervisor_mode`). One of the whole
        story goes on from the request the play sends for the message: the
        story up to the one before it, as it stands now."""
        app = self._app
        chain = app._store.stories.get_messages(story_id)
        at = next((i for i, row in enumerate(chain) if row.id == message_id), None)
        writing = app._model(ModelRole.WRITING)
        if at is None or writing is None:
            return None
        up_to = chain[: at + 1]
        window = self._memory.turn_windows.get(writing)
        mode = mode or self._supervisor_mode(settings_of(app, story_id), writing)
        sent: AssembledPrompt | None = None
        if mode is SupervisorMode.FULL:
            try:
                # A story's first message had no request of the play's.
                sent = assemble(app, story_id, window, chain[:at] or up_to)
            except assembler.ContextOverflowError:
                return None
        job = self._build_supervisor_job(story_id, writing, sent, up_to, window, mode=mode)
        reason = f"the reader asked for it, reading {mode.value}"
        return None if job is None else self._submit(job, reason=reason)

    def answer_review_question(
        self, job: SupervisorJob, clarification: SupervisorClarification
    ) -> AgentJobFuture:
        """The author answers a review's question: the review asked again
        over `job`'s input, the answer beside the ones before — its future
        answered."""
        pairs = (*job.clarifications, clarification)
        return self._submit(
            replace(job, clarifications=pairs), reason="the author answered its question"
        )

    # ---------- what it remembers ----------

    def last_supervisor_job(self, story_id: int) -> SupervisorJob | None:
        """The supervisor job that last stored the story's state this
        launch — the input an answer asks again with; None for none."""
        return self._memory.supervisor_jobs.get(story_id)

    # ---------- a job's end ----------

    def _submit(self, job: AgentJob, *, reason: str, deferred: bool = False) -> AgentJobFuture:
        """`job` handed to the runner — due at once, or, `deferred`, until
        its agent's timer releases it (`_timers`) — `reason` written beside
        it, and its end followed on the app's thread."""
        runner = self._app._agents_runner
        self._record(f"submits {runner.name_of(job)} ({job.label}): {reason}")
        future = runner.submit(job, deferred=deferred)
        if deferred:
            self._timers()[runner.name_of(job)].start()
        future.add_done_callback(self._ended)
        return future

    def _ended(self, future: Future[AgentJobResult]) -> None:
        """A job's end, on the thread that finished it: what follows it
        decided on the app's thread, this one never waiting for it."""
        assert isinstance(future, AgentJobFuture)
        job, result = future.job, future.result()
        self._app._run_nowait(lambda: self._follow(job, result), _FOLLOW_UP)

    def _follow(self, job: AgentJob, result: AgentJobResult) -> None:
        """On the app's thread: the job's agent's rule, written down, and
        the job it names submitted."""
        if isinstance(job, ExtractorJob) and isinstance(result, ExtractorResult):
            decision = self._on_extractor_ended(job, result)
        elif isinstance(job, SupervisorJob) and isinstance(result, SupervisorResult):
            decision = self._on_supervisor_ended(job, result)
        else:
            decision = None
        if decision is None:
            return
        runner = self._app._agents_runner
        after = f"after {runner.name_of(job)} ({job.label})"
        following = decision.job
        if following is None:
            self._record(f"{after}: nothing follows — {decision.reason}")
            return
        self._record(
            f"{after}: submits {runner.name_of(following)} ({following.label}) — {decision.reason}"
        )
        future = runner.submit(following)
        future.add_done_callback(self._ended)

    # ---------- agent hooks ----------

    def _on_extractor_ended(
        self, job: ExtractorJob, result: ExtractorResult
    ) -> "_OrchestratorDecision | None":
        """The warm-up of the story as it stands now, cut to the window the
        turns last ran at, where the pass left the next turn's prompt
        stale — it closed a scene — or may have pushed the turns' model
        out of an engine's memory — it asked another model. Nothing
        follows one that asked the turns' own model and closed none, nor
        where the story is gone, the turns have no model or no window
        this launch — no turn was played on it, and the first one warms
        the engine itself — or the next request cannot be built; a pass
        that asked no model has nothing to weigh."""
        app = self._app
        closed = result.status is ExtractorStatus.DONE
        if not (closed or result.asked):
            return None
        writing = app._model(ModelRole.WRITING)
        if writing is None:
            return _OrchestratorDecision(None, "the turns have no model")
        if not closed and (job.provider, job.model) == (writing.provider, writing.name):
            return _OrchestratorDecision(
                None, "the pass closed no scene and asked the turns' model"
            )
        if not app._store.stories.exists(job.story_id):
            return _OrchestratorDecision(None, "the story is gone")
        if not settings_of(app, job.story_id).warm_up.enabled:
            return _OrchestratorDecision(None, "the story's warm-up is off")
        windows = self._memory.turn_windows
        if writing not in windows:
            return _OrchestratorDecision(
                None, "the turns' window is unknown: no turn was played on it"
            )
        warm_up = self._build_warm_up_job(job.story_id, windows[writing])
        if warm_up is None:
            return _OrchestratorDecision(None, "the next request cannot be built")
        reason = "the pass closed a scene" if closed else "the pass asked another model"
        return _OrchestratorDecision(warm_up, reason)

    def _on_supervisor_ended(
        self, job: SupervisorJob, result: SupervisorResult
    ) -> "_OrchestratorDecision | None":
        """A review that stored a state has its job kept as the story's last
        — the input an answer asks again with; nothing follows it yet."""
        if result.status is SupervisorStatus.DONE:
            self._memory.supervisor_jobs[job.story_id] = job
        return None

    # ---------- the jobs it builds ----------

    def _is_next_prompt_different(
        self, story_id: int, sent: AssembledPrompt, chain: Sequence[Message]
    ) -> bool:
        """Whether the next prompt differs from the one just sent before its
        end: it summarizes a scene this one sent verbatim, its text from
        that scene on another, which the engine holds nothing of. Which
        scenes a request summarizes is decided by count
        (`summarized_scenes`): the next one holds the rows as they stand
        plus the reader's line, whatever its length. Only where the
        request just sent left room for the reply and a line as long as
        the reader's longest lately: one nearer its limit is laid out by
        tokens too, and the next line's length decides — left alone."""
        if any(piece.metadata.provenance is Provenance.HISTORY for piece in sent.pieces):
            return False  # laid out by tokens already
        config = self._app._config()
        ids = [row.id for row in chain if row.id]
        scenes = self._app._store.scenes.get_current(story_id, ids)
        head, tail = config.head_messages, config.min_tail_messages
        before = summarized_scenes(ids[:-1], scenes, head_messages=head, tail_target=tail)
        # The reader's line, not stored yet: id 0.
        after = summarized_scenes([*ids, 0], scenes, head_messages=head, tail_target=tail)
        if [scene.id for scene in after] == [scene.id for scene in before]:
            return False
        lines = [row.body for row in chain[-_RECENT_LINES:] if row.role == "user"]
        needed = estimate_tokens(chain[-1].body) + max(map(estimate_tokens, lines), default=0)
        return sent.limit - sent.total_tokens >= needed

    def _build_extractor_job(self, story_id: int, *, force: bool = False) -> ExtractorJob:
        """The extractor agent's job for a story as it stands: the story,
        the model extraction asks, and the extraction settings — the one
        composer, so a turn's pass and a forced one never disagree on it."""
        app = self._app
        config, prompts = app._config(), app._prompts()
        extraction = app._model(ModelRole.EXTRACTION)
        return ExtractorJob(
            provider=extraction.provider if extraction is not None else "",
            model=extraction.name if extraction is not None else "",
            force=force,
            story_id=story_id,
            settings=ExtractionSettings(
                extract_template=prompts.extract_prompt,
                scene_history_template=prompts.scene_history_prompt,
                journal_history_template=prompts.journal_history_prompt,
                settle=config.settle_messages,
                min_chars=config.scene_min_chars,
                min_messages=config.scene_min_messages,
            ),
        )

    def _build_warm_up_job(
        self, story_id: int, context_window: int | None, chain: Sequence[Message] | None = None
    ) -> WarmUpJob | None:
        """The warm-up agent's job for a story as it stands — `chain` its
        rows where the caller holds them: the turns' model, the thinking
        level they are sent at, and the next request as the turn assembles
        it (`request.assemble`) up to the reader's line, cut to
        `context_window`. None without a model for the turns, for a story
        with no message, or one that does not fit the window."""
        app = self._app
        model = app._model(ModelRole.WRITING)
        if model is None:
            return None
        rows = app._store.stories.get_messages(story_id) if chain is None else chain
        if not rows:
            return None
        # The reader's line, empty: it counts where the layout is decided by
        # count, and never reaches the wire, a piece with no words.
        rows = [*rows, Message(role="user", body="")]
        try:
            prompt = assemble(app, story_id, context_window, rows)
        except assembler.ContextOverflowError:
            return None
        return WarmUpJob(
            provider=model.provider,
            model=model.name,
            thinking_level=app._model_settings(model.name).level,
            story_id=story_id,
            prompt=prompt,
            context_window=context_window,
        )

    def _build_supervisor_job(
        self,
        story_id: int,
        turn_model: ModelRef,
        play_request: AssembledPrompt | None,
        chain: Sequence[Message],
        context_window: int | None,
        *,
        mode: SupervisorMode | None = None,
    ) -> SupervisorJob | None:
        """The supervisor's job for a turn that just ended on `turn_model`:
        `play_request` the last request it sent, `chain` the story's rows as
        they stand. The review reads the story as `mode` says, else as
        `_supervisor_mode` decides: the whole of it over `play_request`, on
        `turn_model`; its last messages on the story's own model where it
        has one, else on `turn_model` — each at its model's thinking level,
        and held to the turn's window on `turn_model`. None where the
        story's supervisor is off, and for a review of the whole story with
        no request to go on from."""
        app = self._app
        settings = settings_of(app, story_id)
        if not settings.supervisor.enabled:
            return None
        mode = mode or self._supervisor_mode(settings, turn_model)
        is_full_mode = mode is SupervisorMode.FULL
        if is_full_mode and play_request is None:
            return None
        supervisor_model = turn_model if is_full_mode else settings.supervisor.model or turn_model
        context_limit = app._config().context_limit
        return SupervisorJob(
            provider=supervisor_model.provider,
            model=supervisor_model.name,
            thinking_level=app._model_settings(supervisor_model.name).level,
            story_id=story_id,
            messages=tuple(chain),
            past_prompt=play_request if is_full_mode else None,
            known_names=self._known_names(story_id, chain),
            context_in_force=(
                assembler.context_in_force(context_window, context_limit)
                if context_window and supervisor_model == turn_model
                else None
            ),
            settings=self._supervisor_settings(settings, mode),
        )

    def _supervisor_mode(self, settings: StorySettings, turn_model: ModelRef) -> SupervisorMode:
        """How a review of a story played on `turn_model` reads it: its
        last messages (TAIL) where the story's supervisor has a model of
        its own; where `turn_model` is not served on this machine, since
        the whole story sent again is billed again or waits on the network,
        and a server that cannot say counts as remote; and on the text
        wire, whose one text has no message to put the prompt in. The whole
        story as the play sent it (FULL) otherwise."""
        app = self._app
        if settings.supervisor.model is not None:
            return SupervisorMode.TAIL
        client = app._providers.get(turn_model.provider)
        if client is None or client.locality_of(turn_model.name) is not Locality.LOCAL:
            return SupervisorMode.TAIL
        completion_type = settings.layout.completion_type(app._model_facts().can_complete_text)
        return (
            SupervisorMode.FULL if completion_type is CompletionType.CHAT else SupervisorMode.TAIL
        )

    def _supervisor_settings(
        self, settings: StorySettings, mode: SupervisorMode
    ) -> SupervisorSettings:
        """What the supervisor's call runs under for a story: what the
        review reads of it (`mode`), what of its state it follows, and its
        templates as prompts.toml stands, the rules included."""
        prompts = self._app._prompts()
        return SupervisorSettings(
            mode=mode,
            config=settings.supervisor.config,
            full_template=prompts.supervisor_full_prompt,
            tail_template=prompts.supervisor_tail_prompt,
        )

    def _known_names(self, story_id: int, chain: Sequence[Message]) -> tuple[str, ...]:
        """The names a story knows by the end of `chain`, for a review to
        choose from: each card's character brought in on it, and
        the player the card was brought in for."""
        brought = {row.speaker_id for row in chain if row.kind == "card"}
        names: list[str] = []
        for character in self._app._store.characters.list(story_id):
            if character.id in brought:
                profile = library_cards.story_profile(character)
                names += [character.name, profile.user if profile is not None else ""]
        return tuple(dict.fromkeys(name for name in names if name))

    @property
    def _memory(self) -> "_OrchestratorMemory":
        """What the orchestrator remembers this launch."""
        return self._app._slot(_OrchestratorMemory)

    def _record(self, message: str) -> None:
        """One line of the agents log under the orchestrator's name."""
        self._app._agents_runner.note(_SOURCE, message)


@dataclass(frozen=True)
class _OrchestratorDecision:
    """What a job's agent's rule decides at its end: the job to submit
    next — None where nothing follows — and why, as the agents log says
    it."""

    job: AgentJob | None
    reason: str


class _OrchestratorMemory:
    """What the orchestrator remembers this launch (`App._slot`): by story
    id, the supervisor job that last stored the story's state — the input
    an answer asks again with; by the turns' model, the window its last
    turn was cut to (None where the engine stated none) — what a warm-up
    after a pass is cut to, the model perhaps unloaded by then; and by an
    agent's name, the timer that releases its deferred jobs (`_AgentTimer`),
    once a job is deferred."""

    def __init__(self) -> None:
        self.supervisor_jobs: dict[int, SupervisorJob] = {}
        self.turn_windows: dict[ModelRef, int | None] = {}
        self.timers: dict[str, _AgentTimer] = {}


class _AgentTimer:
    """The deferred jobs of the agent named `agent` released in time, for
    the orchestrator: `start` — one of them deferred — counts from now,
    started over by each keystroke of the user's (`App.note_typing`) where
    `reset_on_typing`, and once `seconds` have passed, `hook` runs on the
    app's thread (filed as "<agent> due" in the error log where it
    fails), once until the next start. A `threading.Timer` counts while it
    waits, never a thread standing beside the app."""

    def __init__(
        self,
        app: App,
        agent: str,
        seconds: float,
        hook: Callable[[], None],
        *,
        reset_on_typing: bool,
    ) -> None:
        self._app = app
        self._seconds = seconds
        self._hook = hook
        self._context = f"{agent} due"
        self._reset_on_typing = reset_on_typing
        self._lock = threading.Lock()
        self._started_at: float | None = None  # None: nothing waits
        self._timer: threading.Timer | None = None

    def start(self) -> None:
        """A job is deferred: count from now. Any thread."""
        with self._lock:
            self._started_at = time.monotonic()
            if self._timer is None:
                self._count(self._seconds)

    def _count(self, seconds: float) -> None:
        """Look again in `seconds`. Under the lock."""
        self._timer = threading.Timer(seconds, self._on_timer)
        self._timer.daemon = True
        self._timer.start()

    def _on_timer(self) -> None:
        """On the timer's thread: the time is up — the hook posted to the
        app's thread — or, started again or typed meanwhile, counted on for
        what is left."""
        with self._lock:
            self._timer = None
            if self._started_at is None:
                return
            since = self._started_at
            if self._reset_on_typing:
                since = max(since, self._app._typed_at)
            left = since + self._seconds - time.monotonic()
            if left > 0:
                self._count(left)
                return
            self._started_at = None
        self._app._run_nowait(self._hook, self._context)
