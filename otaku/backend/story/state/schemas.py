"""What `story.state.resources` answers: a story's state as it
stands, its newest review, and the state schema a state is laid
out by."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from otaku.backend.base import Schema
from otaku.store.pictures import CardPicture


class StoryState(Schema):
    """A story's state at a message: the message it stands at, the update
    the review there reported — the changes it asked for and what came
    in full, None where no model made the state — the record: the JSON
    the supervisor holds there, every key of its schema
    (`agents.supervisor.format`), with the author's edits laid on — the
    edits themselves (`overrides`, none where the author made none), who
    is on its stage with the portrait of the card each is linked to
    (`portraits`, None for none) and when it was last written, for
    display alone."""

    message_id: int
    update: Mapping[str, Any] | None
    record: Mapping[str, Any]
    overrides: Mapping[str, Any]
    portraits: Mapping[str, CardPicture | None]
    updated_at: datetime


class Review(Schema):
    """A story's newest review as it stands: its `status` —
    "running", "done", "cancelled" or "failed" — and, once it is not
    running, its one-line `report`."""

    story_id: int
    status: str
    report: str | None


class StateSchema(Schema):
    """The state schema as a reader lays a state out by it
    (`agents.supervisor.state.outline`): its top-level keys in its order,
    a section with its own keys in theirs — none for a tracker, whose keys
    are the author's items — and None for a key that is no section."""

    outline: Mapping[str, tuple[str, ...] | None]
