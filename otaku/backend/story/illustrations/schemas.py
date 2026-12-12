"""What `story.illustrations.resources` answers: its schemas, and the
builders that make them from the services' values."""

from __future__ import annotations

from otaku.agents.illustrator.job import read_request_aspect
from otaku.backend.base import Schema
from otaku.backend.story.illustrations.services import IllustratorWork
from otaku.providers import DrawingAspect
from otaku.store import schema
from otaku.store.pictures import Attachment


class Illustration(Schema):
    """An illustration of a message as a client draws it: its id, the
    message it pictures, the positive prompt it was drawn from as sent —
    the story's addition in it — and the negative prompt, "" for none,
    which a redraw sends again or as the reader edits them, what it shows
    in a few words (`caption`), the picture, the shape it was drawn in —
    every picture of a message the same — and whether it is the one its
    message shows (`selected`)."""

    id: int
    message_id: int | None
    prompt: str
    negative_prompt: str
    caption: str
    picture: Attachment
    aspect: DrawingAspect
    selected: bool


class Illustrator(Schema):
    """A story's illustrator at work, or the work it last did this launch:
    the message it pictures, its `status` — "running", "done",
    "cancelled" or "failed" — whether it is drawing yet, not still
    writing what to draw (`is_drawing`); what the picture shows in a few
    words once that is written (`caption`, "" before, and for a `/draw`
    line's); the shape the picture is drawn in, settled when it was asked
    (`aspect`); the drawing's step of how many (0 of 0 until the engine
    says), whether its picture so far may be read (`can_preview`), and,
    once it is not running, its one-line `report`."""

    story_id: int
    message_id: int
    status: str
    is_drawing: bool
    caption: str
    aspect: DrawingAspect
    step: int
    total: int
    can_preview: bool
    report: str | None


def as_illustration(row: schema.Illustration) -> Illustration:
    """A stored illustration as a client draws it: the prompts it was
    drawn from as sent, the story's addition in the positive one, and what
    it shows in words (`caption`, what the prompt job named it)."""
    return Illustration(
        id=row.id,
        message_id=row.message_id,
        prompt=str(row.drawing_request.get("positive_prompt", "")),
        negative_prompt=str(row.drawing_request.get("negative_prompt", "")),
        caption=str(row.prompt_response.get("caption", "")),
        picture=row.picture,
        aspect=read_request_aspect(row.drawing_request),
        selected=row.selected,
    )


def as_illustrator(story_id: int, work: IllustratorWork) -> Illustrator:
    """The story's illustrator at work as a client follows it."""
    progress = work.progress
    return Illustrator(
        story_id=story_id,
        message_id=work.message_id,
        status=work.status.state.value,
        is_drawing=work.is_drawing,
        caption=work.caption,
        aspect=work.aspect,
        step=progress.step if progress is not None else 0,
        total=progress.total if progress is not None else 0,
        can_preview=progress is not None and progress.preview is not None,
        report=work.status.report,
    )
