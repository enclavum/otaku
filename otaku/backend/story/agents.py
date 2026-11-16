"""The story's background agents orchestrated (`AgentOrchestrator`):
which agents act on each of a story's events, the jobs it builds for
them, and what follows each job's end."""

from collections.abc import Sequence
from concurrent.futures import Future
from dataclasses import dataclass, replace

from otaku.agents.base.job import AgentJob, AgentJobFuture, AgentJobResult
from otaku.agents.extractor.job import (
    ExtractionSettings,
    ExtractorJob,
    ExtractorResult,
    ExtractorStatus,
)
from otaku.agents.runner import WARM_UP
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
from otaku.backend.story.request import assemble
from otaku.backend.story.settings.services import StorySettings, settings_of
from otaku.context import assembler
from otaku.context.assembler import summarized_scenes
from otaku.context.prompt import AssembledPrompt, Provenance, estimate_tokens
from otaku.settings.state import ModelRef, ModelRole
from otaku.store.schema import Message

# The orchestrator's own column in the agents log.
_SOURCE = "orchestrator"
# Where a job's end that failed to be followed is filed in the error log.
_FOLLOW_UP = "agents follow-up"
# The reader's longest lines the next turn's layout is weighed against
# (`_is_next_prompt_different`): a line about as long as the longest of these.
_RECENT_LINES = 20


class AgentOrchestrator:
    """Decides what the story's background agents do, and has the app's
    runner (`App._agents`) do it — every job submitted with the reason it
    is asked for, every decision written to the agents log under the
    orchestrator's name: ids, counts and reasons, never story text.

    - A turn begins — a line, a continue, a regenerate: every warm-up
      not ended is cancelled (`on_turn_started`).
    - A turn ends (`on_turn_ended`): clean, the supervisor where the
      story has one, and the warm-up where the next prompt differs from
      this one before its end; with a reply landed, the extractor, once
      the reader goes quiet.
    - The reader forces a pass: the extractor, at once (`on_pass_forced`).
    - The author answers the supervisor's question: the supervisor again,
      with the answers (`on_question_answered`).
    - The story moves back — an undo, a revert: its waiting jobs are
      dropped (`on_story_moved_back`).
    - The story is deleted: its jobs are dropped, waiting or running
      (`on_story_deleted`).
    - A job ends, its end handed to the app's thread, never waited on by
      the agents': a pass that closed a scene, or asked a model other
      than the turns', is followed by the warm-up, cut to the window the
      last turn ran at; a supervisor call that stored a track has its job
      kept for the author's answer.

    What it remembers this launch the app holds for it (`_Memory`,
    `App._state`), so it is made where it is used, over the app."""

    def __init__(self, app: App) -> None:
        self._app = app

    # ---------- a story's events ----------

    def on_turn_started(self, story_id: int) -> None:
        """A turn is submitted: every warm-up not ended is cancelled,
        waiting or running. The turn's own request is what the engine
        reads next, and a warm-up sent after it would push it out for an
        older prefix."""
        runner = self._app._agents
        cancelled = sum(future.cancel() for future in runner.unfinished(WARM_UP))
        if cancelled:
            self._record(f"cancels {cancelled} {WARM_UP} job(s): a turn began (story {story_id})")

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
    ) -> None:
        """Every agent job a turn calls for, submitted at its end — which
        of them runs first is the runner's. On a clean end, the
        supervisor's, over the request the turn ended on (`sent`) and the
        story's rows as they stand — a reply cut or failed is covered by
        the next turn's call — and the warm-up's where the next prompt
        differs from this one before its end (`_is_next_prompt_different`).
        Wherever a reply landed, the extractor's: what landed is story.
        The window the turn was cut to is kept for a warm-up after a pass."""
        app = self._app
        self._memory.turn_windows[model] = context_window
        if clean:
            supervisor_job = self._build_supervisor_job(
                story_id, model, sent, chain, context_window
            )
            if supervisor_job is not None:
                self._submit(supervisor_job, reason="a turn ended clean")
            if self._is_next_prompt_different(story_id, sent, chain):
                warm_up = self._build_warm_up_job(story_id, context_window, chain)
                if warm_up is not None:
                    self._submit(
                        warm_up,
                        reason="the next request summarizes a scene the last one sent verbatim",
                    )
        if landed and app._config().lore_enabled:
            self._submit(self._build_extractor_job(story_id), reason="a reply landed")

    def on_pass_forced(self, story_id: int) -> AgentJobFuture:
        """The reader forces a pass: the extractor, at once, its gate and
        settle margin dropped — its future answered."""
        job = self._build_extractor_job(story_id, force=True)
        return self._submit(job, reason="the reader forced a pass", now=True)

    def on_question_answered(
        self, job: SupervisorJob, clarification: SupervisorClarification
    ) -> AgentJobFuture:
        """The author answers the supervisor's question: the supervisor
        asked again over `job`'s input, the answer beside the ones before
        — its future answered."""
        pairs = (*job.clarifications, clarification)
        return self._submit(
            replace(job, clarifications=pairs), reason="the author answered its question"
        )

    def on_story_moved_back(self, story_id: int, *, reason: str) -> None:
        """The story moves back — `reason` says how: its waiting jobs are
        dropped, what they would cover gone; one running finishes."""
        dropped = self._app._agents.drop_pending(story_id)
        if dropped:
            self._record(f"drops {dropped} pending job(s) (story {story_id}): {reason}")

    def on_story_deleted(self, story_id: int) -> None:
        """The story is deleted: its jobs are dropped, waiting or running —
        what they would write has no story to go to."""
        dropped = self._app._agents.drop_story(story_id)
        if dropped:
            self._record(f"drops {dropped} job(s) (story {story_id}): the story was deleted")

    # ---------- what it remembers ----------

    def last_supervisor_job(self, story_id: int) -> SupervisorJob | None:
        """The supervisor job that last stored the story's track this
        launch — the input an answer asks again with; None for none."""
        return self._memory.supervisor_jobs.get(story_id)

    # ---------- a job's end ----------

    def _submit(self, job: AgentJob, *, reason: str, now: bool = False) -> AgentJobFuture:
        """`job` handed to the runner — due at once with `now`, else as its
        agent's policy says — `reason` written beside it, and its end
        followed on the app's thread."""
        runner = self._app._agents
        self._record(f"submits {runner.name_of(job)} ({job.label}): {reason}")
        future = runner.submit(job, now=now)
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
        runner = self._app._agents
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

    def _on_extractor_ended(self, job: ExtractorJob, result: ExtractorResult) -> "_Decision | None":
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
        closed = result.status is ExtractorStatus.CLOSED
        if not (closed or result.asked):
            return None
        writing = app._model(ModelRole.WRITING)
        if writing is None:
            return _Decision(None, "the turns have no model")
        if not closed and (job.provider, job.model) == (writing.provider, writing.name):
            return _Decision(None, "the pass closed no scene and asked the turns' model")
        if not app._store.stories.exists(job.story_id):
            return _Decision(None, "the story is gone")
        windows = self._memory.turn_windows
        if writing not in windows:
            return _Decision(None, "the turns' window is unknown: no turn was played on it")
        warm_up = self._build_warm_up_job(job.story_id, windows[writing])
        if warm_up is None:
            return _Decision(None, "the next request cannot be built")
        reason = "the pass closed a scene" if closed else "the pass asked another model"
        return _Decision(warm_up, reason)

    def _on_supervisor_ended(
        self, job: SupervisorJob, result: SupervisorResult
    ) -> "_Decision | None":
        """A call that stored a track has its job kept as the story's last
        — the input an answer asks again with; nothing follows it yet."""
        if result.status is SupervisorStatus.STORED:
            self._memory.supervisor_jobs[job.story_id] = job
        return None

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

    # ---------- the jobs it builds ----------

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
        model: ModelRef,
        sent: AssembledPrompt,
        chain: Sequence[Message],
        context_window: int | None,
    ) -> SupervisorJob | None:
        """The supervisor's job for a turn that just ended on `model`:
        `sent` the last request it sent, `chain` the story's rows as they
        stand, and the thinking level the request went out at. None where
        the story has no supervisor that way: the setting off, or the story
        on the text wire, whose one text has no message for a question."""
        app = self._app
        settings = settings_of(app, story_id)
        if settings.supervisor_mode is not SupervisorMode.FULL:
            return None
        if (
            settings.layout.completion_type(app._model_facts().can_complete_text)
            is not CompletionType.CHAT
        ):
            return None
        limit = app._config().context_limit
        return SupervisorJob(
            provider=model.provider,
            model=model.name,
            thinking_level=app._model_settings(model.name).level,
            story_id=story_id,
            messages=tuple(chain),
            past_prompt=sent,
            context_in_force=(
                assembler.context_in_force(context_window, limit) if context_window else None
            ),
            settings=self._supervisor_settings(settings),
        )

    def _supervisor_settings(self, settings: StorySettings) -> SupervisorSettings:
        """What the supervisor's call runs under for a story: what the story
        has it read, and its templates as prompts.toml stands."""
        prompts = self._app._prompts()
        return SupervisorSettings(
            mode=settings.supervisor_mode,
            task=settings.supervisor.task,
            rules_template=prompts.supervisor_rules_prompt,
            full_template=prompts.supervisor_full_prompt,
            clarifications_template=prompts.supervisor_clarifications_prompt,
            task_template=prompts.supervisor_task_prompt,
        )

    @property
    def _memory(self) -> "_Memory":
        """What the orchestrator remembers this launch."""
        return self._app._state(_Memory)

    def _record(self, message: str) -> None:
        """One line of the agents log under the orchestrator's name."""
        self._app._agents.note(_SOURCE, message)


@dataclass(frozen=True)
class _Decision:
    """What a job's agent's rule decides at its end: the job to submit
    next — None where nothing follows — and why, as the agents log says
    it."""

    job: AgentJob | None
    reason: str


class _Memory:
    """What the orchestrator remembers this launch (`App._state`): by story
    id, the supervisor job that last stored the story's track — the input
    an answer asks again with; and by the turns' model, the window its
    last turn was cut to (None where the engine stated none) — what a
    warm-up after a pass is cut to, the model perhaps unloaded by then."""

    def __init__(self) -> None:
        self.supervisor_jobs: dict[int, SupervisorJob] = {}
        self.turn_windows: dict[ModelRef, int | None] = {}
