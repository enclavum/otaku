"""What `story.state.resources` answers: a story's state as it
stands, and its newest review."""

from collections.abc import Mapping
from typing import Any

from otaku.backend.base import Schema


class StoryState(Schema):
    """A story's state as it stands: the message it stands at, and its
    record — the JSON the supervisor made there, every key of its schema
    (`agents.supervisor.format`)."""

    message_id: int
    record: Mapping[str, Any]


class Review(Schema):
    """A story's newest review as it stands: its `status` —
    "running", "done", "cancelled" or "failed" — and, once it is not
    running, its one-line `report`."""

    story_id: int
    status: str
    report: str | None
