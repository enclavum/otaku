"""The story's background agents orchestrated (`AgentOrchestrator`):
which agents act on each of a story's events, and what follows each
job's end — the jobs themselves built by each agent's module beside it
(`extractor`, `warm_up`, `supervisor`, `illustrator`)."""

import sqlite3
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from dataclasses import dataclass, replace

from otaku.agents.base.job import AgentJob, AgentJobFuture, AgentJobResult
from otaku.agents.completion import AgentContextMode
from otaku.agents.extractor.job import ExtractorJob, ExtractorResult
from otaku.agents.illustrator.job import (
    IllustratorBaseJob,
    IllustratorDrawJob,
    IllustratorPromptJob,
    IllustratorResult,
    IllustratorStatus,
)
from otaku.agents.illustrator.prompt import IllustratorStructuredPrompt
from otaku.agents.runner import EXTRACTOR, ILLUSTRATOR, SUPERVISOR, WARM_UP
from otaku.agents.supervisor.job import (
    SupervisorClarification,
    SupervisorJob,
    SupervisorResult,
    SupervisorStatus,
)
from otaku.agents.warm_up.job import WarmUpJob, WarmUpResult, WarmUpStatus
from otaku.backend.app.core.services import App
from otaku.backend.app.models.services import CompletionType, LastPlayRequest, LastPlayRequests
from otaku.backend.errors import Refused
from otaku.backend.story.agents.completion import (
    StoryPacked,
    choose_context_mode,
    pack_story,
)
from otaku.backend.story.agents.extractor import build_extractor_job
from otaku.backend.story.agents.illustrator import (
    build_draw_job,
    build_prompt_job,
    build_redraw_job,
    build_retry_job,
    choose_aspect,
    find_drawing_issue,
    save_illustration,
)
from otaku.backend.story.agents.supervisor import build_supervisor_job
from otaku.backend.story.agents.warm_up import build_warm_up_job
from otaku.backend.story.settings.services import StorySettings, settings_of
from otaku.context.prompt import AssembledPrompt, WireTurn, estimate_tokens
from otaku.providers import DrawingAspect, DrawingProgress, Locality
from otaku.settings.state import ModelRef, ModelRole
from otaku.store.schema import Message

# The orchestrator's own column in the agents log.
_SOURCE = "orchestrator"
# Where a job's end that failed to be followed is filed in the error log.
_FOLLOW_UP = "agents follow-up"
# How long a turn's review waits before it may run, in seconds: a line
# sent meanwhile cancels it, and the next turn's review covers both.
_SUPERVISOR_DELAY = 3.0
# How far back from its end the next request must differ from what its
# engine last read for a warm-up, in chat turns: a nearer change the next
# turn reads again itself, at little cost.
_WARM_UP_DEPTH = 20
# The reader's lines the next request is weighed against (`_warm_up_has_room`): a
# line about as long as the longest of these.
_RECENT_LINES = 20
# How a review ended where it sent its request: the engine read it.
_REVIEW_SENT = (SupervisorStatus.DONE, SupervisorStatus.FAILED, SupervisorStatus.CANCELLED)
# How an illustrator's prompt job ended where it sent its request: the
# engine read it.
_PROMPT_SENT = (
    IllustratorStatus.WRITTEN,
    IllustratorStatus.FAILED,
    IllustratorStatus.CANCELLED,
)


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
    - A turn ends (`on_turn_ended`): its request is what its engine holds
      now (`LastPlayRequests`). Clean, a regenerate's too, the supervisor where
      the story has one, reading the whole story or its last messages
      (`completion.choose_context_mode`), deferred until its delay is over; clean and
      no review following, the warm-up where the next request differs far
      back (`_warm_up_decision`) — a review following decides at its end,
      for its call reads on the same engine; with a reply landed, the
      extractor where extraction and the story's extractor are on,
      deferred until the user is idle.
    - Something the next request reads is changed — a premise, a
      setting, a prompt, an earlier message, a scene, a character's
      card: the warm-up where the request now differs far back, for the
      story the turns' engine last served (`on_request_changed`).
    - The story moves back — an undo, a revert: its waiting jobs are
      dropped, and its review running is cancelled (`on_story_moved_back`).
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

    Direct agent calls — the reader asked, so each is submitted
    prioritized, ahead of every agent's own priority, and so is what its
    job is followed by of its own agent:

    - The reader forces an extraction pass: the extractor, at once,
      whatever its switches say (`force_extraction`).
    - The reader forces a review at a message: the supervisor there, at
      once (`force_review`).
    - The author answers a review's question: the review again, with the
      answers (`answer_review_question`).
    - The reader asks for a picture of a message: the illustrator's
      prompt job, what to draw there, at once, anything of its still at
      work stopped (`illustrate`); for an illustration drawn again: one
      drawing, at once, with what it was drawn with and a new seed
      (`redraw`); for a `/draw` line played: one drawing of its words, at
      once, no prompt job (`draw_manual`); for the illustrator's last
      job, which failed or was stopped: that job again — a prompt job
      asked again for its message, a drawing with a new seed with the
      story's drawing model as it is now (`retry_illustrator`); and stops the
      illustrator (`stop_illustrator`).

    Agent hooks — a job's end, handed to the app's thread, never waited
    on by the agents':

    - A pass that asked a model leaves its engine holding something else,
      and is followed by the warm-up where the next request differs far
      back (`_on_extractor_ended`).
    - A review that stored a state has its job kept for the author's
      answer; one that read the story's last messages leaves its engine
      holding something else — one reading the whole story, the turn's
      own request up to its cut, a difference near its end; and the
      warm-up follows where the next request differs far back
      (`_on_supervisor_ended`).
    - A warm-up that warmed leaves its engine holding the next request
      (`_on_warm_up_ended`).
    - An illustrator's prompt job that sent the story's last messages
      leaves its engine holding something else, as a review does; one
      that wrote its structured prompt is followed by the message's
      picture, one drawing, saved as an illustration of the message
      (`_on_illustrator_ended`).

    The warm-up's one rule (`_warm_up_decision`): the next request as a
    turn would send it, first differing from what its engine last read
    more than `_WARM_UP_DEPTH` turns before its end — a change to the
    system message, an old message, the recap, another model or level,
    something else read meanwhile; a nearer one the next turn reads
    again itself.

    It keeps nothing itself, so it is made where it is used, over the
    app; what must outlast a call this launch — the review that last
    stored each story's state, the window each model's last turn was cut
    to, what each engine last read — the app holds for it
    (`_OrchestratorMemory`, `LastPlayRequests`, `App._slot`)."""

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
    ) -> None:
        """Every agent job a turn calls for, submitted at its end — which
        of them runs first is the runner's. The request the turn ended on
        (`sent`) is what its engine holds now, whatever the end. On a
        clean end, a regenerate's too, the supervisor's, over that request
        and the story's rows as they stand, waiting `_SUPERVISOR_DELAY` — a
        reply cut or failed is covered by the next turn's review. On a
        clean end no review follows, the warm-up's where the next request
        differs far back (`_warm_up_decision`); a review that follows
        decides at its end. Wherever a reply landed, the
        extractor's, where extraction and the story's extractor are on:
        what landed is story. The window the turn was cut to is kept for
        the warm-ups after it."""
        app = self._app
        settings = settings_of(app, story_id)
        self._memory.turn_windows[model] = context_window
        is_chat = self._wire(settings) is CompletionType.CHAT
        level = app._model_settings(model.name).level
        # the text wire's one text has no turns to weigh: held unknown
        turns = tuple(sent.as_chat()) if is_chat else None
        app._slot(LastPlayRequests).set(
            model.provider, LastPlayRequest(story_id, model.name, level, turns)
        )
        supervisor_job = None
        if clean:
            story_packed = StoryPacked(
                chain=chain,
                model=model,
                context_window=context_window,
                mode=choose_context_mode(app, settings, settings.supervisor.model, model),
            )
            supervisor_job = build_supervisor_job(app, story_id, story_packed, sent)
            if supervisor_job is not None:
                self._submit(supervisor_job, reason="a turn ended clean", deferred=True)
        if clean and supervisor_job is None:
            decision = self._warm_up_decision(story_id, chain)
            if decision.job is not None:
                self._submit(decision.job, reason=decision.reason)
        if landed and app._config().lore_enabled and settings.extractor.enabled:
            self._submit(build_extractor_job(app, story_id), reason="a reply landed", deferred=True)

    def on_story_moved_back(self, story_id: int, *, reason: str) -> None:
        """The story moves back — `reason` says how: its waiting jobs are
        dropped, what they would cover gone, and so is its review running,
        whose state would stand at a message taken back; a pass running
        finishes."""
        runner = self._app._agents_runner
        dropped = runner.drop_pending(story_id)
        if dropped:
            self._record(f"drops {dropped} pending job(s) (story {story_id}): {reason}")
        review = runner.future(SUPERVISOR, story_id)
        if review is not None and review.cancel():
            self._record(f"cancels {SUPERVISOR} ({review.job.label}): {reason}")

    def on_story_deleted(self, story_id: int) -> None:
        """The story is deleted: its jobs are dropped, waiting or running —
        what they would write has no story to go to."""
        dropped = self._app._agents_runner.drop_story(story_id)
        if dropped:
            self._record(f"drops {dropped} job(s) (story {story_id}): the story was deleted")

    def on_request_changed(self, reason: str, *, story_id: int | None = None) -> None:
        """Something the next request reads was changed — `reason` says
        what — of the story `story_id`, or of every story where None (a
        prompt, the shared reminder): the warm-up of
        the story the turns' engine last served, where its next request
        now differs far back (`_warm_up_decision`) — none for another
        story, which that engine does not hold."""
        writing = self._app._model(ModelRole.WRITING)
        if writing is None:
            return
        last = self._app._slot(LastPlayRequests).get(writing.provider)
        if last is None or story_id not in (None, last.story_id):
            return
        decision = self._warm_up_decision(last.story_id)
        if decision.job is not None:
            self._submit(decision.job, reason=f"{reason}: {decision.reason}")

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
        job = build_extractor_job(self._app, story_id, force=True)
        return self._submit(job, reason="the reader forced a pass", prioritized=True)

    def force_review(
        self, story_id: int, message_id: int, mode: AgentContextMode | None = None
    ) -> AgentJobFuture | None:
        """The reader forces a review at a message on the story's chain: the
        supervisor over the story up to there, at once, the state there
        replaced — its future. It reads the story as `mode` says, else as
        the story's reviews do, from where `completion.pack_story`
        says. None where
        the message is not on the chain, the story has no supervisor, the
        turns no model, or the play's request there does not fit."""
        app = self._app
        settings = settings_of(app, story_id)
        story_packed = pack_story(
            app,
            story_id,
            message_id,
            settings,
            settings.supervisor.model,
            self._memory.turn_windows,
            mode,
        )
        if story_packed is None:
            return None
        job = build_supervisor_job(app, story_id, story_packed)
        reason = f"the reader asked for it, reading {story_packed.mode.value}"
        return None if job is None else self._submit(job, reason=reason, prioritized=True)

    def answer_review_question(
        self, job: SupervisorJob, clarification: SupervisorClarification
    ) -> AgentJobFuture:
        """The author answers a review's question: the review asked again
        over `job`'s input, the answer beside the ones before — its future
        answered."""
        pairs = (*job.clarifications, clarification)
        return self._submit(
            replace(job, clarifications=pairs),
            reason="the author answered its question",
            prioritized=True,
        )

    def illustrate(
        self, story_id: int, message_id: int, *, aspect: DrawingAspect | None = None
    ) -> AgentJobFuture | None:
        """The reader asks for a picture of a message on the story's chain:
        the illustrator's prompt job, what to draw of the moment there, at
        once — its future; the drawing follows its structured prompt
        (`_on_illustrator_ended`), in `aspect`, else in the shape the
        message's pictures have, else the story's (`choose_aspect`).
        Anything of the story's illustrator still at work is stopped first. It reads the story as the story's agents
        do, from where `completion.pack_story` says. None where the message is not on
        the chain, the story's illustrator is off or its engine cannot
        draw, the turns have no model, or the play's request there does
        not fit."""
        app = self._app
        settings = settings_of(app, story_id)
        if not settings.illustrator.enabled or find_drawing_issue(app, settings):
            return None
        story_packed = pack_story(
            app,
            story_id,
            message_id,
            settings,
            settings.illustrator.prompt_model,
            self._memory.turn_windows,
        )
        if story_packed is None:
            return None
        if aspect is None:
            aspect = choose_aspect(app, story_id, message_id, settings)
        job = build_prompt_job(app, story_id, story_packed, aspect=aspect)
        if job is None:
            return None
        self.stop_illustrator(story_id, reason="the reader asked for another picture")
        reason = f"the reader asked for a picture, reading {story_packed.mode.value}"
        return self._submit(job, reason=reason, prioritized=True)

    def redraw(
        self,
        story_id: int,
        illustration_id: int,
        prompt: str | None = None,
        negative_prompt: str | None = None,
    ) -> AgentJobFuture | None:
        """The reader asks for an illustration of the story drawn again: what
        was sent to draw it sent again as it was — `prompt` in place of its
        positive prompt and `negative_prompt` of its negative one where
        given — with a new seed, by the story's engine, at once; its future. The new illustration lands beside it,
        selected, with the same prompt response. Anything of the story's
        illustrator still at work is stopped first. None where the story
        has no such illustration, or its engine cannot draw."""
        built = build_redraw_job(
            self._app,
            story_id,
            illustration_id,
            prompt,
            negative_prompt,
            on_progress=self._make_progress_hook(story_id),
        )
        if built is None:
            return None
        job, missing = built
        if missing:
            self._record(
                f"{ILLUSTRATOR} (illustration {illustration_id}): {missing} picture(s) gone"
            )
        self.stop_illustrator(story_id, reason="the reader asked for a picture drawn again")
        return self._submit(job, reason="the reader asked for it drawn again", prioritized=True)

    def draw_manual(self, story_id: int, message_id: int, prompt: str) -> AgentJobFuture | None:
        """The reader's own words drawn, now — a `/draw` line's, the picture
        attached to its row (`message_id`): no prompt job, `prompt` the
        picture in words, the story's addition after it, its negative
        prompt, in the story's shape — never a message's — by its engine;
        its future. Anything of the story's illustrator still at work is
        stopped first. None where its engine cannot draw."""
        structured_prompt = IllustratorStructuredPrompt(caption="", prompt=prompt, characters=())
        job = build_draw_job(
            self._app,
            story_id,
            message_id,
            structured_prompt,
            aspect=settings_of(self._app, story_id).illustrator.aspect,
            on_progress=self._make_progress_hook(story_id),
        )
        if job is None:
            return None
        self.stop_illustrator(story_id, reason="the reader typed /draw")
        return self._submit(job, reason="the reader typed /draw", prioritized=True)

    def retry_illustrator(self, story_id: int) -> AgentJobFuture | None:
        """The reader asks for the story's illustrator's last job this
        launch, which failed or was stopped, again, at once: a prompt job
        asked again for its message, the story read as it stands now, its
        picture in the shape first asked (`illustrate`); a drawing sent again
        as it was asked, its shape too, with a new seed, with the story's
        drawing model as it is now (`illustrator.build_retry_job`) — its
        future. None where that job
        neither failed nor was stopped, or cannot be asked again."""
        future = self._app._agents_runner.future(ILLUSTRATOR, story_id)
        if future is None or not future.done():
            return None
        result = future.result()
        if not (result.failed or result.cancelled):
            return None
        job = future.job
        if isinstance(job, IllustratorPromptJob):
            return self.illustrate(story_id, job.message_id, aspect=job.aspect)
        assert isinstance(job, IllustratorDrawJob)  # the agent's two kinds of job
        again = build_retry_job(self._app, job, on_progress=self._make_progress_hook(story_id))
        if again is None:
            return None
        self.stop_illustrator(story_id, reason="the reader asked for it again")
        return self._submit(again, reason="the reader asked for it again", prioritized=True)

    def stop_illustrator(self, story_id: int, *, reason: str = "the reader stopped it") -> bool:
        """The story's illustrator stopped — its prompt job or its drawing,
        waiting or running — and the drawing that would have followed:
        `reason` says why. False where nothing was at work."""
        future = self._app._agents_runner.future(ILLUSTRATOR, story_id)
        if future is None or not future.cancel():
            return False
        self._record(f"cancels {ILLUSTRATOR} ({future.job.label}): {reason}")
        return True

    # ---------- what it remembers ----------

    def last_supervisor_job(self, story_id: int) -> SupervisorJob | None:
        """The supervisor job that last stored the story's state this
        launch — the input an answer asks again with; None for none."""
        return self._memory.supervisor_jobs.get(story_id)

    def drawing_progress(self, story_id: int) -> DrawingProgress | None:
        """How far the story's drawing at work is — its step, and the
        picture so far where its engine sends one; None where none is."""
        return self._memory.drawing_progress.get(story_id)

    # ---------- a job's end ----------

    def _submit(
        self, job: AgentJob, *, reason: str, deferred: bool = False, prioritized: bool = False
    ) -> AgentJobFuture:
        """`job` handed to the runner — due at once, or, `deferred`, until
        its agent's timer releases it (`_timers`); `prioritized` where the
        reader asked for it, ahead of every agent's own priority — `reason`
        written beside it, and its end followed on the app's thread."""
        runner = self._app._agents_runner
        self._record(f"submits {runner.name_of(job)} ({job.label}): {reason}")
        future = runner.submit(job, deferred=deferred, prioritized=prioritized)
        if deferred:
            self._timers()[runner.name_of(job)].start()
        future.add_done_callback(self._ended)
        return future

    def _ended(self, future: Future[AgentJobResult]) -> None:
        """A job's end, on the thread that finished it: what follows it
        decided on the app's thread, this one never waiting for it."""
        assert isinstance(future, AgentJobFuture)
        job, result, prioritized = future.job, future.result(), future.prioritized
        self._app._run_nowait(lambda: self._follow(job, result, prioritized), _FOLLOW_UP)

    def _follow(self, job: AgentJob, result: AgentJobResult, prioritized: bool) -> None:
        """On the app's thread: the job's agent's rule, written down, and
        the job it names submitted — a job that follows one of its own
        agent's prioritized where that one was."""
        if isinstance(job, ExtractorJob) and isinstance(result, ExtractorResult):
            decision = self._on_extractor_ended(job, result)
        elif isinstance(job, SupervisorJob) and isinstance(result, SupervisorResult):
            decision = self._on_supervisor_ended(job, result)
        elif isinstance(job, WarmUpJob) and isinstance(result, WarmUpResult):
            self._on_warm_up_ended(job, result)
            decision = None
        elif isinstance(job, IllustratorBaseJob) and isinstance(result, IllustratorResult):
            self._on_illustrator_ended(job, result, prioritized)
            decision = None
        else:
            decision = None
        if decision is None:
            return
        runner = self._app._agents_runner
        after = f"after {runner.name_of(job)} ({job.label})"
        following = decision.job
        if following is None:
            self._record(f"{after}: {WARM_UP} isn't triggered — {decision.reason}")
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
        """A pass that asked a model leaves its engine holding something
        else, and the story's next request may read otherwise — it closed
        a scene: the warm-up where that request now differs far back
        (`_warm_up_decision`). A pass that asked no model has nothing to
        weigh; one stopped, a turn's to follow."""
        if not result.asked:
            return None
        self._app._slot(LastPlayRequests).forget(job.provider)
        if result.cancelled:
            return _OrchestratorDecision(None, "the pass was stopped")
        return self._warm_up_decision(job.story_id)

    def _on_supervisor_ended(
        self, job: SupervisorJob, result: SupervisorResult
    ) -> "_OrchestratorDecision | None":
        """A review that stored a state has its job kept as the story's last
        — the input an answer asks again with. One that sent its request
        reading the story's last messages — its own way, or the whole
        story's fallen back — leaves its engine holding something else; one
        reading the whole story sent the turn's own request up to its cut,
        which differs near its end alone. Then the
        warm-up where the story's next request differs far back
        (`_warm_up_decision`) — the decision a turn's end leaves to the
        review that follows it; none after a review given up, or cut by a
        turn beginning."""
        if result.status is SupervisorStatus.DONE:
            self._memory.supervisor_jobs[job.story_id] = job
        read = result.mode or job.mode
        if result.status in _REVIEW_SENT and read is AgentContextMode.SHORT:
            self._app._slot(LastPlayRequests).forget(job.provider)
        if result.cancelled:
            return _OrchestratorDecision(None, "the review was stopped")
        return self._warm_up_decision(job.story_id)

    def _on_warm_up_ended(self, job: WarmUpJob, result: WarmUpResult) -> None:
        """A warm-up that warmed leaves its engine holding the request it
        sent; nothing follows it."""
        if result.status is WarmUpStatus.DONE:
            last = LastPlayRequest(
                job.story_id, job.model, job.thinking_level, tuple(job.prompt.as_chat())
            )
            self._app._slot(LastPlayRequests).set(job.provider, last)

    def _on_illustrator_ended(
        self, job: IllustratorBaseJob, result: IllustratorResult, prioritized: bool
    ) -> None:
        """A prompt job that sent the story's last messages leaves its engine
        holding something else, as a review does; one that wrote its
        structured prompt is followed by the message's picture
        (`illustrator.build_draw_job`), prioritized where the prompt job was. A
        drawing done is saved as an illustration of its subject. A job
        stopped or failed is followed by nothing."""
        self._memory.drawing_progress.pop(job.story_id, None)
        if isinstance(job, IllustratorPromptJob):
            read = result.mode or job.mode
            if result.status in _PROMPT_SENT and read is AgentContextMode.SHORT:
                self._app._slot(LastPlayRequests).forget(job.provider)
            if result.structured_prompt is None:
                return
            draw_job = build_draw_job(
                self._app,
                job.story_id,
                job.message_id,
                result.structured_prompt,
                aspect=job.aspect,
                on_progress=self._make_progress_hook(job.story_id),
            )
            after = f"after {ILLUSTRATOR} ({job.label})"
            if draw_job is None:
                self._record(f"{after}: nothing to draw — no drawing model can")
            else:
                self._submit(draw_job, reason=after, prioritized=prioritized)
            return
        assert isinstance(job, IllustratorDrawJob)  # the agent's two kinds of job
        if result.drawing_result is None or result.drawing_request is None:
            return
        try:
            save_illustration(self._app, job, result.drawing_result, result.drawing_request)
        except (Refused, sqlite3.IntegrityError) as e:
            # a picture the intake refuses, or a subject gone meanwhile
            self._record(f"{ILLUSTRATOR} ({job.label}): not kept — {type(e).__name__}")

    # ---------- the warm-up's rule ----------

    def _warm_up_decision(
        self, story_id: int, chain: Sequence[Message] | None = None
    ) -> "_OrchestratorDecision":
        """The warm-up of the story's next request — `chain` its rows where
        the caller holds them — where its engine would read it otherwise
        far back: the request first differing from what that engine last
        read (`LastPlayRequests`, `_warm_up_divergence`) more than `_WARM_UP_DEPTH`
        turns before its end. None where the story is gone or its warm-up
        is off, where the turns have no model, one not on this machine or
        no window this launch — no turn was played on it, and the first
        warms the engine itself — where the story goes as one text, which
        the warm-up never sends, and where the request cannot be built or
        nears its limit, so the reader's next line may lay it out
        otherwise (`_warm_up_has_room`)."""
        app = self._app
        if not app._store.stories.exists(story_id):
            return _OrchestratorDecision(None, "the story is gone")
        settings = settings_of(app, story_id)
        if not settings.warm_up.enabled:
            return _OrchestratorDecision(None, "the story's warm-up is off")
        writing = app._model(ModelRole.WRITING)
        if writing is None:
            return _OrchestratorDecision(None, "the turns have no model")
        client = app._providers.get(writing.provider)
        if client is None or client.locality_of(writing.name) is not Locality.LOCAL:
            return _OrchestratorDecision(None, "the turns' model is not on this machine")
        if self._wire(settings) is not CompletionType.CHAT:
            return _OrchestratorDecision(None, "the story goes as one text")
        windows = self._memory.turn_windows
        if writing not in windows:
            return _OrchestratorDecision(
                None, "the turns' window is unknown: no turn was played on it"
            )
        rows = app._store.stories.get_messages(story_id) if chain is None else chain
        warm_up = build_warm_up_job(app, story_id, windows[writing], rows)
        if warm_up is None:
            return _OrchestratorDecision(None, "the next request cannot be built")
        if not self._warm_up_has_room(warm_up.prompt, rows):
            return _OrchestratorDecision(None, "the next request nears its limit")
        turns = warm_up.prompt.as_chat()
        last = app._slot(LastPlayRequests).get(writing.provider)
        reading = (story_id, writing.name, warm_up.thinking_level)
        depth = len(turns) - self._warm_up_divergence(last, reading, turns)
        if depth <= _WARM_UP_DEPTH:
            return _OrchestratorDecision(
                None, f"the next request differs {depth} turn(s) before its end"
            )
        return _OrchestratorDecision(
            warm_up, f"the next request differs {depth} turns before its end"
        )

    @staticmethod
    def _warm_up_divergence(
        last: LastPlayRequest | None,
        reading: tuple[int, str, str | None],
        turns: Sequence[WireTurn],
    ) -> int:
        """Where `turns` — a request of the story, model and level `reading`
        names — first differ from what the engine last read (`last`): the
        index of the first turn they do not share, each its role, its text
        and its pictures; 0 where it read another story, model or level, or
        something else since."""
        if last is None or last.turns is None:
            return 0
        if (last.story_id, last.model, last.thinking_level) != reading:
            return 0
        for at, (ours, theirs) in enumerate(zip(turns, last.turns, strict=False)):
            if (ours.role, ours.body, ours.images) != (theirs.role, theirs.body, theirs.images):
                return at
        return min(len(turns), len(last.turns))

    @staticmethod
    def _warm_up_has_room(prompt: AssembledPrompt, rows: Sequence[Message]) -> bool:
        """Whether `prompt`, the next request up to the reader's line, leaves
        room for a line about as long as the reader's longest lately: one
        nearer its limit is laid out by the line it is sent with."""
        lines = [row.body for row in rows[-_RECENT_LINES:] if row.role == "user"]
        needed = max(map(estimate_tokens, lines), default=0)
        return prompt.limit - prompt.total_tokens >= needed

    def _wire(self, settings: StorySettings) -> CompletionType:
        """The wire the story goes over on the model in use."""
        return settings.layout.completion_type(self._app._model_facts().can_complete_text)

    def _make_progress_hook(self, story_id: int) -> Callable[[DrawingProgress], None]:
        """What a drawing of the story tells its progress to: kept for
        `drawing_progress` until the drawing ends."""
        memory = self._memory
        return lambda progress: memory.drawing_progress.__setitem__(story_id, progress)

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
    turn was cut to (None where the engine stated none) — what the
    warm-ups after it are cut to, the model perhaps unloaded by then; by an
    agent's name, the timer that releases its deferred jobs (`_AgentTimer`),
    once a job is deferred; and by story id, how far its drawing at work
    is, until it ends."""

    def __init__(self) -> None:
        self.supervisor_jobs: dict[int, SupervisorJob] = {}
        self.turn_windows: dict[ModelRef, int | None] = {}
        self.timers: dict[str, _AgentTimer] = {}
        self.drawing_progress: dict[int, DrawingProgress] = {}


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
