"""The supervisor's question to the author, and the author's answer.

The job that last stored each story's track is kept as it ends
(`AgentOrchestrator.last_supervisor_job`): the input an answer asks
again with.

A call may ask the author ONE question beside the state it reports
(`agents.supervisor`). The question stays open while the story stands
where it was asked — the head the track is at, in this launch — and an
answer asks the supervisor again over the same input: the same request,
the same messages, plus every answer given so far, so the track at that
message is replaced. The story moving on drops the question unanswered;
after `_ROUNDS` answers the supervisor is not asked again.
"""

from otaku.agents.base.job import AgentJobStatus, status_of
from otaku.agents.runner import SUPERVISOR
from otaku.agents.supervisor.job import (
    SupervisorClarification,
    SupervisorResult,
    SupervisorStatus,
)
from otaku.backend.app.core.services import App
from otaku.backend.errors import NO_SUCH_STORY, Conflict, Invalid, NotFound
from otaku.backend.story.agents import AgentOrchestrator

# How many times the supervisor may ask over the same messages.
_ROUNDS = 3
# What a call asked again says once it ends, by how it ended.
_REPORTS = {
    SupervisorStatus.STORED: "The story's state is tracked with your answer.",
    SupervisorStatus.CURRENT: "Nothing was played since the state was last tracked.",
    SupervisorStatus.NO_ROOM: "The question no longer fits the context; nothing was stored.",
    SupervisorStatus.CANCELLED: "The supervisor gave way; nothing was stored.",
    SupervisorStatus.FAILED: "The supervisor's call failed; nothing was stored.",
}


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
    track = app._store.tracks.get(at)
    question = track.answer.get("question") if track is not None and track.answer else None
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
    newest = app._agents.future(SUPERVISOR, story_id)
    if newest is not None and not newest.done():
        raise Conflict("The supervisor is already at work on this story.")
    job = AgentOrchestrator(app).last_supervisor_job(story_id)
    assert job is not None  # an open question has its job
    future = AgentOrchestrator(app).on_question_answered(
        job, SupervisorClarification(question, answer.strip())
    )
    return status_of(
        future, _report
    ), "The supervisor is tracking the story again with your answer\u2026"


def get_job_status(app: App, story_id: int) -> AgentJobStatus:
    """A story's newest supervisor job as it stands — waiting, running, or
    the last one. Safe from any thread: a future is read without the
    app's. Raises NotFound where the story had none this launch."""
    future = app._agents.future(SUPERVISOR, story_id)
    if future is None:
        raise NotFound("No answer was given for this story.")
    return status_of(future, _report)


def _report(result: SupervisorResult) -> str:
    """How a supervisor job ended, as one sentence."""
    return _REPORTS[result.status]
