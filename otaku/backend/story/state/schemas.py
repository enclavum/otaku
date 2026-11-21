"""What `story.state.resources` answers: a story's state as it
stands, and its newest review."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from otaku.backend.base import Schema


class StoryState(Schema):
    """A story's state as it stands: the message it stands at, the update
    the review there reported — the changes it asked for and what came
    in full, None where no model made the state — the record it made: the
    JSON the supervisor holds there, every key of its schema
    (`agents.supervisor.format`) — and when it was made, for display
    alone."""

    message_id: int
    update: Mapping[str, Any] | None
    record: Mapping[str, Any]
    updated_at: datetime


class Review(Schema):
    """A story's newest review as it stands: its `status` —
    "running", "done", "cancelled" or "failed" — and, once it is not
    running, its one-line `report`."""

    story_id: int
    status: str
    report: str | None
