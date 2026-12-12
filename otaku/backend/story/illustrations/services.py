"""A story's illustrations as a frontend reaches them: whether the story
can draw at all (`can_draw`), whether it can be illustrated now
(`can_illustrate`) and why not (`find_illustrate_issue`), and the refusal where it cannot
(`validate_illustrator`); the illustrator asked for a picture of a
message (`illustrate`), its work read as it stands — its progress and
the picture so far among it (`get_illustrator_work`, `get_preview`) —
and stopped (`stop_illustrator`); and the illustrations: each
message's (`list_message_illustrations`), one (`get_illustration`),
drawn again (`redraw`), selected (`select_illustration`) and deleted
(`delete_illustration`). The work is the illustrator's, through the
orchestrator (`backend.story.agents`)."""

from collections import defaultdict
from dataclasses import dataclass

from otaku.agents.base.job import AgentJobFuture, AgentJobState, AgentJobStatus, status_of
from otaku.agents.illustrator.job import (
    IllustratorDrawJob,
    IllustratorPromptJob,
    IllustratorResult,
    IllustratorStatus,
)
from otaku.agents.runner import ILLUSTRATOR
from otaku.backend.app.core.services import App
from otaku.backend.errors import (
    NO_MODEL_HINT,
    NO_SUCH_MESSAGE,
    NO_SUCH_STORY,
    Conflict,
    Invalid,
    NotFound,
)
from otaku.backend.story.agents.illustrator import find_drawing_issue
from otaku.backend.story.agents.orchestrator import AgentOrchestrator
from otaku.backend.story.settings.services import settings_of
from otaku.providers import DrawingAspect, DrawingProgress
from otaku.settings.state import ModelRole
from otaku.store.schema import Illustration, Message

NO_SUCH_ILLUSTRATION = "No such illustration in this story."
_OFF = "The illustrator is off for this story."
# Why the picture button waits: what it pictures is the newest reply, and
# a model in use writes what to draw.
_AFTER_A_REPLY = "Nothing to illustrate."
_NO_MODEL = "No model selected."
_DOES_NOT_FIT = (
    "The story does not fit the model's context, even summarized, "
    "so the illustrator cannot read it."
)
# A redraw built of nothing once it was checked: the illustration or the
# engine gone meanwhile.
_CANNOT_REDRAW = "The illustrator cannot draw this picture again."
_NOT_AT_WORK = "The illustrator is not at work on this story."
_NOTHING_TO_RETRY = "The illustrator has nothing to try again."
_TRYING_AGAIN = "The illustrator is trying again…"
_NOTHING_DRAWN = "Nothing is drawn: the story's drawing engine cannot draw."
# What a run says once it ends, by how it ended; a failure says why.
_REPORTS = {
    IllustratorStatus.DRAWN: "The picture is drawn.",
    IllustratorStatus.NOTHING_PLAYED: "Nothing was played to picture.",
    IllustratorStatus.NO_ROOM: (
        "The story does not fit the model's window with the illustrator's prompt."
    ),
    IllustratorStatus.NOT_LOADED: "The model is not loaded.",
    IllustratorStatus.NOT_FOUND: "The illustrator's model is not found.",
    IllustratorStatus.CANCELLED: "The illustrator was stopped.",
}


@dataclass(frozen=True)
class IllustratorWork:
    """The story's illustrator at work, or the work it last did: how it
    stands (`status`), the message it pictures, whether it is writing
    what to draw or drawing it (`is_drawing`), what the picture shows in
    a few words once the prompt job wrote it (`caption`, "" before, and
    for a `/draw` line's), how far the drawing is — None before it
    reports, and once it is over — and the shape the picture is drawn in."""

    status: AgentJobStatus
    message_id: int
    is_drawing: bool
    caption: str
    progress: DrawingProgress | None
    aspect: DrawingAspect


# ---------- whether the story can be illustrated ----------


def can_draw(app: App, story_id: int) -> bool:
    """Whether the story's illustrator can draw a picture at all: on, and
    the engine it draws by able to draw — all a `/draw` line asks, which no
    model writes."""
    settings = settings_of(app, story_id)
    return settings.illustrator.enabled and not find_drawing_issue(app, settings)


def can_illustrate(app: App, story_id: int, newest: Message | None) -> bool:
    """Whether the story's newest message — `newest`, the head — can be
    pictured now (`find_illustrate_issue`)."""
    return not find_illustrate_issue(app, story_id, newest)


def find_illustrate_issue(app: App, story_id: int, newest: Message | None) -> str:
    """Why the story's illustrator cannot picture its newest message —
    `newest`, the head — now, the first that holds: it is off, its engine
    cannot draw, no model is in use to write what to draw, or the message
    is no reply. "" where it can."""
    settings = settings_of(app, story_id)
    if not settings.illustrator.enabled:
        return _OFF
    issue = find_drawing_issue(app, settings)
    if issue:
        return issue
    if app._model(ModelRole.WRITING) is None:
        return _NO_MODEL
    if newest is None or newest.role != "assistant":
        return _AFTER_A_REPLY
    return ""


def validate_illustrator(app: App, story_id: int) -> None:
    """Refuse — Conflict — where the story's illustrator is off, or its
    engine cannot draw, saying why: a picture asked, drawn again, or a
    `/draw` line played (`play.submit_line`)."""
    settings = settings_of(app, story_id)
    if not settings.illustrator.enabled:
        raise Conflict(_OFF)
    issue = find_drawing_issue(app, settings)
    if issue:
        raise Conflict(f"The story's drawing engine cannot draw: {issue}")


# ---------- the illustrator at work ----------


def illustrate(app: App, story_id: int, message_id: int) -> tuple[IllustratorWork, str]:
    """Ask the illustrator for a picture of a message on the story's chain,
    now — what is at work stopped first (`AgentOrchestrator.illustrate`) —
    the work as it stands, and the sentence, naming the message by its
    number along the chain. Raises NotFound for a story that is not there
    and a message not on its chain; Conflict where the story's illustrator
    is off or its engine cannot draw, where no model is in use to write
    what to draw, and where the story does not fit that model's context
    even summarized."""
    if not app._store.stories.exists(story_id):
        raise NotFound(NO_SUCH_STORY)
    chain = app._store.stories.get_messages_ids(story_id)
    if message_id not in chain:
        raise NotFound(NO_SUCH_MESSAGE)
    validate_illustrator(app, story_id)
    if app._model(ModelRole.WRITING) is None:
        raise Conflict(NO_MODEL_HINT)
    future = AgentOrchestrator(app).illustrate(story_id, message_id)
    if future is None:
        raise Conflict(_DOES_NOT_FIT)
    number = chain.index(message_id) + 1
    return _read_work(app, future), f"The illustrator is picturing message {number}…"


def retry_illustrator(app: App, story_id: int) -> tuple[IllustratorWork, str]:
    """Ask the illustrator for its last job on the story this launch, which
    failed or was stopped, again — the prompt job or the drawing
    (`AgentOrchestrator.retry_illustrator`) — the work as it stands, and
    the sentence. Raises NotFound for a story that is not there; Conflict
    where the story's illustrator is off or its engine cannot draw, where
    its last job neither failed nor was stopped, where a prompt job finds
    no model in use to write what to draw, and where the story does not
    fit that model's context even summarized."""
    if not app._store.stories.exists(story_id):
        raise NotFound(NO_SUCH_STORY)
    validate_illustrator(app, story_id)
    last = app._agents_runner.future(ILLUSTRATOR, story_id)
    ended = (AgentJobState.FAILED, AgentJobState.CANCELLED)
    if last is None or _read_work(app, last).status.state not in ended:
        raise Conflict(_NOTHING_TO_RETRY)
    is_prompt_job = isinstance(last.job, IllustratorPromptJob)
    if is_prompt_job and app._model(ModelRole.WRITING) is None:
        raise Conflict(NO_MODEL_HINT)
    future = AgentOrchestrator(app).retry_illustrator(story_id)
    if future is None:
        raise Conflict(_DOES_NOT_FIT if is_prompt_job else _NOTHING_TO_RETRY)
    return _read_work(app, future), _TRYING_AGAIN


def get_illustrator_work(app: App, story_id: int) -> IllustratorWork:
    """The story's illustrator at work, or the work it last did this
    launch. Raises NotFound where it did none."""
    future = app._agents_runner.future(ILLUSTRATOR, story_id)
    if future is None:
        raise NotFound("The illustrator has not been asked for a picture of this story.")
    return _read_work(app, future)


def get_preview(app: App, story_id: int) -> tuple[bytes, str]:
    """The picture so far of the story's drawing at work, and its media
    type. Raises NotFound where there is none yet."""
    progress = AgentOrchestrator(app).drawing_progress(story_id)
    if progress is None or progress.preview is None:
        raise NotFound("The drawing has no picture to show yet.")
    preview = progress.preview
    return preview, "image/png" if preview.startswith(b"\x89PNG") else "image/jpeg"


def stop_illustrator(app: App, story_id: int) -> str:
    """Stop the story's illustrator — what it writes or draws, and the
    drawing that would have followed — nothing kept; the sentence that
    says so. Refused where nothing is at work: a drawing can end between
    the asking and this."""
    future = app._agents_runner.future(ILLUSTRATOR, story_id)
    if future is None or _read_work(app, future).status.state is not AgentJobState.RUNNING:
        raise Conflict(_NOT_AT_WORK)
    if not AgentOrchestrator(app).stop_illustrator(story_id):
        raise Conflict(_NOT_AT_WORK)
    return "The illustrator is stopped."


def _read_work(app: App, future: AgentJobFuture) -> IllustratorWork:
    """The work of `future`, the story's newest illustrator job: a prompt
    job that wrote what to draw reads as running, the drawing following
    it — but where the story's engine can draw it no more — its caption
    known from then on."""
    job = future.job
    status = status_of(future, _report)
    if isinstance(job, IllustratorDrawJob):
        message_id = job.subject.message_id or 0
        caption = str(job.prompt_response.get("caption", ""))
        progress = AgentOrchestrator(app).drawing_progress(job.story_id)
        return IllustratorWork(
            status,
            message_id,
            True,
            caption,
            progress if not future.done() else None,
            job.drawing_request.aspect,
        )
    assert isinstance(job, IllustratorPromptJob)  # the agent's two kinds of job
    caption = ""
    if future.done():
        result = future.result()
        assert isinstance(result, IllustratorResult)
        if result.status is IllustratorStatus.WRITTEN:
            if result.structured_prompt is not None:
                caption = result.structured_prompt.caption
            if not find_drawing_issue(app, settings_of(app, job.story_id)):
                status = AgentJobStatus(AgentJobState.RUNNING, None)
            else:
                status = AgentJobStatus(AgentJobState.FAILED, _NOTHING_DRAWN)
    return IllustratorWork(status, job.message_id, False, caption, None, job.aspect)


def _report(result: IllustratorResult) -> str:
    """How a run ended, as the work's report says it: a failure with why."""
    if result.status is IllustratorStatus.FAILED:
        return f"The illustrator failed: {result.error}"
    return _REPORTS.get(result.status, "")


# ---------- the illustrations ----------


def list_message_illustrations(app: App, story_id: int) -> dict[int, list[Illustration]]:
    """The story's illustrations of its messages, by message, each
    message's in the order they were drawn."""
    found: dict[int, list[Illustration]] = defaultdict(list)
    for each in app._store.illustrations.list(story_id):
        if each.message_id is not None:
            found[each.message_id].append(each)
    return dict(found)


def get_illustration(app: App, story_id: int, illustration_id: int) -> Illustration:
    """One illustration of the story. Raises NotFound for one not the
    story's."""
    return _find(app, story_id, illustration_id)


def redraw(
    app: App,
    story_id: int,
    illustration_id: int,
    prompt: str | None,
    negative_prompt: str | None = None,
) -> tuple[IllustratorWork, str]:
    """Draw an illustration of the story again — what was sent sent again
    with a new seed, `prompt` in place of its positive prompt and
    `negative_prompt` of its negative one where given
    (`AgentOrchestrator.redraw`) — the work as it stands, and the sentence.
    Raises NotFound for an illustration not the story's, Conflict where
    the story's illustrator is off or its engine cannot draw."""
    _find(app, story_id, illustration_id)
    validate_illustrator(app, story_id)
    future = AgentOrchestrator(app).redraw(story_id, illustration_id, prompt, negative_prompt)
    if future is None:
        raise Conflict(_CANNOT_REDRAW)
    return _read_work(app, future), "The illustrator is drawing the picture again…"


def select_illustration(
    app: App, story_id: int, illustration_id: int, selected: bool
) -> tuple[Illustration, str]:
    """Select an illustration — what its subject shows from now on, the
    one selected before it no longer — and the sentence. Raises NotFound
    for one not the story's, Invalid for `selected` false: another is
    selected in its place."""
    _find(app, story_id, illustration_id)
    if not selected:
        raise Invalid("An illustration is deselected by selecting another.")
    app._store.illustrations.set_selected(illustration_id)
    return _find(app, story_id, illustration_id), "The picture is shown."


def delete_illustration(app: App, story_id: int, illustration_id: int) -> str:
    """Delete an illustration of the story, its file with it — its
    neighbour selected where it was the one selected — and the sentence.
    Raises NotFound for one not the story's."""
    _find(app, story_id, illustration_id)
    app._store.illustrations.delete(illustration_id)
    app._store.sweep_files()
    return "The picture is deleted."


def _find(app: App, story_id: int, illustration_id: int) -> Illustration:
    """The story's illustration `illustration_id`. Raises NotFound."""
    if not app._store.stories.exists(story_id):
        raise NotFound(NO_SUCH_STORY)
    listed = app._store.illustrations.list(story_id)
    found = next((each for each in listed if each.id == illustration_id), None)
    if found is None:
        raise NotFound(NO_SUCH_ILLUSTRATION)
    return found
