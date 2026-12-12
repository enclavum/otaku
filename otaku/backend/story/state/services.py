"""The supervisor's question to the author, and the author's answer;
the story's state as it stood at a message (`get_state`), its record as
read, the author's edits laid on (`get_record`), the faces of who is on
its stage (`get_portraits`), and the author's edits of it
(`update_overrides`); the state schema as a reader lays a state
out by it (`get_outline`); and a review the reader asks for at a
message (`create_review`), watched and given up as the newest review is
(`get_review`, `delete_review`).

The job that last stored each story's state is kept as it ends
(`AgentOrchestrator.last_supervisor_job`): the input an answer asks
again with.

A call may ask the author ONE question beside the state it reports
(`agents.supervisor`). The question stays open while the story stands
where it was asked — the head the state is at, in this launch — and an
answer asks the supervisor again over the same input: the same request,
the same messages, plus every answer given so far, so the state at that
message is replaced. The story moving on drops the question unanswered;
after `_ROUNDS` answers the supervisor is not asked again.
"""

from collections.abc import Callable, Mapping
from typing import Any

from otaku.agents.base.job import AgentJob, AgentJobStatus, status_of
from otaku.agents.completion import AgentContextMode
from otaku.agents.runner import SUPERVISOR
from otaku.agents.supervisor.job import (
    SupervisorClarification,
    SupervisorJob,
    SupervisorResult,
    SupervisorStatus,
)
from otaku.agents.supervisor.schema import outline
from otaku.agents.supervisor.state import (
    QUESTION,
    apply_overrides,
    in_scene,
    merge_overrides,
)
from otaku.backend.app.core.services import App
from otaku.backend.errors import NO_SUCH_MESSAGE, NO_SUCH_STORY, Conflict, Invalid, NotFound
from otaku.backend.story.agents.orchestrator import AgentOrchestrator
from otaku.store.pictures import CardPicture
from otaku.store.schema import State

# A message the supervisor has made no state at.
NO_STATE = "The supervisor has made no state here yet."

# How many times the supervisor may ask over the same messages.
_ROUNDS = 3
# What a call says once it ends, by how it ended: one asked again with the
# author's answers, and any other.
_ANSWERED_REPORTS = {
    SupervisorStatus.DONE: "The story's state is tracked with your answer.",
    SupervisorStatus.NOTHING_PLAYED: "Nothing was played since the state was last tracked.",
    SupervisorStatus.NO_ROOM: "The question no longer fits the context; nothing was stored.",
    SupervisorStatus.NOT_LOADED: "The supervisor's model is not loaded; nothing was stored.",
    SupervisorStatus.NOT_FOUND: "The supervisor's model is not found; nothing was stored.",
    SupervisorStatus.CANCELLED: "The supervisor gave way; nothing was stored.",
    SupervisorStatus.FAILED: "The supervisor's call failed; nothing was stored.",
}
_REPORTS = {
    SupervisorStatus.DONE: "The story's state is stored.",
    SupervisorStatus.NOTHING_PLAYED: "Nothing was played since the state was last tracked.",
    SupervisorStatus.NO_ROOM: "The question does not fit the context; nothing was stored.",
    SupervisorStatus.NOT_LOADED: "The supervisor's model is not loaded; nothing was stored.",
    SupervisorStatus.NOT_FOUND: "The supervisor's model is not found; nothing was stored.",
    SupervisorStatus.CANCELLED: "Cancelled; nothing was stored.",
    SupervisorStatus.FAILED: "The supervisor's call failed; nothing was stored.",
}
# Why a call the reader asks for cannot run, whichever of its causes.
_CANNOT_RUN = (
    "The supervisor cannot run here: it is off for this story, there is no model, "
    "or the story does not fit."
)


def get_open_question(app: App, story_id: int) -> str:
    """The question waiting for the author's answer — "" for none: none
    was asked, the story moved on since, it was asked in an earlier
    launch, or the supervisor has been answered `_ROUNDS` times over the
    same messages. Raises NotFound for a story that is not there."""
    if not app._store.stories.exists(story_id):
        raise NotFound(NO_SUCH_STORY)
    job = AgentOrchestrator(app).last_supervisor_job(story_id)
    if job is None or len(job.clarifications) >= _ROUNDS:
        return ""
    at = next((row.id for row in reversed(job.messages) if row.id), None)
    if at is None or at != app._store.stories.get_head(story_id):
        return ""
    state = app._store.states.get(at)
    question = state.update.get(QUESTION) if state is not None and state.update else None
    return question.strip() if isinstance(question, str) else ""


def answer_question(app: App, story_id: int, answer: str) -> tuple[AgentJobStatus, str]:
    """Answer the supervisor's open question: the supervisor asked again
    over the same input, with this answer beside the ones before — the
    job as it stands, and the sentence that says so. Raises NotFound for
    a story that is not there, Invalid for an empty answer, Conflict
    where no question is open or the supervisor is at work on the story
    already."""
    question = get_open_question(app, story_id)
    if not answer.strip():
        raise Invalid("An answer cannot be empty.")
    if not question:
        raise Conflict("The supervisor has no question open.")
    newest = app._agents_runner.future(SUPERVISOR, story_id)
    if newest is not None and not newest.done():
        raise Conflict("The supervisor is already at work on this story.")
    job = AgentOrchestrator(app).last_supervisor_job(story_id)
    assert job is not None  # an open question has its job
    future = AgentOrchestrator(app).answer_review_question(
        job, SupervisorClarification(question, answer.strip())
    )
    return status_of(
        future, _review_report(future.job)
    ), "The supervisor is tracking the story again with your answer\u2026"


def get_state(app: App, story_id: int, message_id: int | None = None) -> State | None:
    """The story's state as it stood at `message_id` — the newest on its
    chain up to that message, the message's own where it has one — or,
    for none, as it stands; None where the supervisor had made none by
    then. Raises NotFound for a story that is not there, and for a
    message not on its chain."""
    if not app._store.stories.exists(story_id):
        raise NotFound(NO_SUCH_STORY)
    chain = app._store.stories.get_messages_ids(story_id)
    if message_id is not None:
        if message_id not in chain:
            raise NotFound(NO_SUCH_MESSAGE)
        chain = chain[: chain.index(message_id) + 1]
    return app._store.states.get_latest(story_id, chain)


def get_record(state: State) -> dict[str, Any]:
    """The record of `state` as every reader reads it: the author's edits
    laid on (`apply_overrides`)."""
    return apply_overrides(state.record, state.overrides)


def get_outline() -> dict[str, tuple[str, ...] | None]:
    """The state schema as a reader lays a state out by it
    (`outline`): the same for every story and every state."""
    return outline()


def get_portraits(
    app: App, story_id: int, record: Mapping[str, Any]
) -> dict[str, CardPicture | None]:
    """Who is on the record's stage, each with the main portrait of the
    library card its character in the story is linked to — matched by
    name or alias, whatever the case — None where there is none."""
    linked: dict[str, CardPicture | None] = {}
    for character in app._store.characters.list(story_id):
        card = app._store.cards.get(character.card_id) if character.card_id is not None else None
        portrait = card.portraits[0] if card is not None and card.portraits else None
        for name in (character.name, *character.aliases):
            linked.setdefault(name.casefold(), portrait)
    return {name: linked.get(name.casefold()) for name in in_scene(record)}


def update_overrides(
    app: App, story_id: int, message_id: int, patch: Mapping[str, Any] | None
) -> tuple[State, str]:
    """The author's edits of the state at `message_id` — the one
    `get_state` finds there — `patch` laid on the ones it had
    (`agents.supervisor.state.merge_overrides`: a merge patch, `null` taking one
    back; no patch takes them all back), and the sentence that says so.
    Laid on the record wherever it is read
    (`agents.supervisor.state.apply_overrides`); a review there later keeps
    them. Raises NotFound as `get_state` does and where it finds no state;
    Invalid for a patch that is no JSON object."""
    if patch is not None and not isinstance(patch, Mapping):
        raise Invalid("The edits are not an object.")
    found = get_state(app, story_id, message_id)
    if found is None:
        raise NotFound(NO_STATE)
    overrides = merge_overrides(found.overrides, patch)
    app._store.states.set_overrides(found.message_id, overrides)
    state = app._store.states.get(found.message_id)
    assert state is not None  # just written
    return (
        state,
        "The state's edits are kept." if overrides else "The state's edits are taken back.",
    )


def create_review(
    app: App, story_id: int, message_id: int, mode: AgentContextMode | None = None
) -> tuple[AgentJobStatus, str]:
    """Run the supervisor at a message on the story's chain right now, its
    state there replaced (`AgentOrchestrator.force_review`) — reading the
    story as `mode` says, else as the story's reviews do — the review as
    it stands, and the sentence, naming the message by its number along
    the chain. Raises NotFound for a story that is not there and a message
    not on its chain, Conflict where the supervisor is at work on the
    story already or cannot run there."""
    if not app._store.stories.exists(story_id):
        raise NotFound(NO_SUCH_STORY)
    newest = app._agents_runner.future(SUPERVISOR, story_id)
    if newest is not None and not newest.done():
        raise Conflict("The supervisor is already at work on this story.")
    chain = app._store.stories.get_messages_ids(story_id)
    if message_id not in chain:
        raise NotFound(NO_SUCH_MESSAGE)
    future = AgentOrchestrator(app).force_review(story_id, message_id, mode)
    if future is None:
        raise Conflict(_CANNOT_RUN)
    number = chain.index(message_id) + 1
    said = f"The supervisor is in progress ({number})\u2026"
    return status_of(future, _review_report(future.job)), said


def get_review(app: App, story_id: int) -> AgentJobStatus:
    """A story's newest review as it stands — waiting, running, or
    the last one. Safe from any thread: a future is read without the
    app's. Raises NotFound where the story had none this launch."""
    future = app._agents_runner.future(SUPERVISOR, story_id)
    if future is None:
        raise NotFound("The supervisor has made no call on this story.")
    return status_of(future, _review_report(future.job))


def delete_review(app: App, story_id: int) -> str:
    """Give up the story's newest review — nothing is stored —
    and the sentence that says so. Refused where none is waiting or
    running: a review can end between the asking and this."""
    future = app._agents_runner.future(SUPERVISOR, story_id)
    if future is None or future.done():
        raise Conflict("The supervisor is not at work on this story.")
    if not future.cancel():
        result = future.result()
        assert isinstance(result, SupervisorResult)
        return _review_report(future.job)(result)
    return _REPORTS[SupervisorStatus.CANCELLED]


def _review_report(job: AgentJob) -> Callable[[SupervisorResult], str]:
    """How a review ended, as one sentence — one asked again with
    the author's answers said as such."""
    answered = isinstance(job, SupervisorJob) and bool(job.clarifications)
    reports = _ANSWERED_REPORTS if answered else _REPORTS
    return lambda result: reports[result.status]
