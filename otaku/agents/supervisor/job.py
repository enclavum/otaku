"""What the supervisor agent's runs take and give: the job
(`SupervisorJob`), what a story has it read (`SupervisorMode`) and what
a run runs under (`SupervisorSettings`), the author's answers a job
carries (`SupervisorClarification`), and the result
(`SupervisorResult`) with its status.
"""

from __future__ import annotations

import enum
from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from typing import Self

from otaku.agents.base.job import AgentJobResult
from otaku.agents.supervisor.state import StoryStateConfig
from otaku.context.prompt import (
    AssembledPrompt,
)
from otaku.logging import LogLevel
from otaku.store.schema import Message


@dataclass(frozen=True, kw_only=True)
class SupervisorJob:
    """One landing for the supervisor: the model that wrote the reply —
    the one asked — and the thinking level the play sent it at, the
    story, its chain as it stood, its newest row the one the state will
    stand at, and the request to go on from: the play's own as sent, and
    the context it was cut to (None while unknown). A call asked again
    with the author's answers carries them (`clarifications`), every one
    asked over the same messages. The names the story knows by then, for
    the review to choose from with whoever is on stage (`known_names`):
    its cards' characters and the player each was brought in for. Last,
    what the review runs under."""

    provider: str
    model: str
    thinking_level: str | None
    story_id: int
    messages: Sequence[Message]
    past_prompt: AssembledPrompt
    known_names: tuple[str, ...] = ()
    context_in_force: int | None
    clarifications: tuple[SupervisorClarification, ...] = ()
    settings: SupervisorSettings

    @property
    def key(self) -> tuple[Hashable, ...]:
        """One call per story and message the state will stand at: a call
        asked again with the author's answers replaces the one waiting for
        the same message, and a story's calls run in its messages' order."""
        return (self.story_id, self.messages[-1].id)

    @property
    def label(self) -> str:
        return f"story {self.story_id}, message {self.messages[-1].id}"


class SupervisorMode(enum.Enum):
    """What the supervisor reads of a story to follow its state after a
    reply: nothing — OFF, the story has no supervisor — the whole story as
    the play sends it (FULL), or its last messages (TAIL). `value` is the
    plain form a story's settings and the wire hold, and `from_value`
    reads one back."""

    OFF = "off"
    FULL = "full"
    TAIL = "tail"

    @classmethod
    def from_value(cls, value: object) -> Self | None:
        """One of the three names; else None."""
        return next((each for each in cls if each.value == value), None)


@dataclass(frozen=True)
class SupervisorSettings:
    """What one call runs under — what the supervisor reads of the story,
    what of its state it follows (`StoryStateConfig`), and its templates —
    bundled so they travel together (a job's field, a `Supervisor`'s
    argument)."""

    mode: SupervisorMode
    config: StoryStateConfig
    full_template: str
    rules_template: str


@dataclass(frozen=True)
class SupervisorClarification:
    """A question the supervisor asked the author, and the author's
    answer — a fact of the story from then on."""

    question: str
    answer: str


class SupervisorStatus(enum.Enum):
    """How a supervisor run ended."""

    STORED = "state stored"
    CURRENT = "nothing played since the record"
    NO_ROOM = "no room for the question"
    CANCELLED = "cancelled"
    FAILED = "supervisor failed"  # the request errored, or the answer did not parse


@dataclass(frozen=True)
class SupervisorResult(AgentJobResult):
    """What a supervisor run returns: how it ended (`status`), and where it
    stored a state, the question it asked the author beside it
    ("" for none); where it failed, the error says why — the engine's
    refusal, or what the answer lacked. A run that found no room counts
    as failed."""

    status: SupervisorStatus
    question: str = ""

    @property
    def failed(self) -> bool:
        return self.status in (SupervisorStatus.FAILED, SupervisorStatus.NO_ROOM)

    @property
    def cancelled(self) -> bool:
        return self.status is SupervisorStatus.CANCELLED

    @property
    def level(self) -> LogLevel:
        """A call skipped for want of room is handled — the next may fit."""
        if self.status is SupervisorStatus.NO_ROOM:
            return LogLevel.WARNING
        return super().level

    @property
    def summary(self) -> str:
        """The status, and whether the author was asked a question — never
        the error, which may be the engine's own words."""
        asked = ", a question for the author" if self.question else ""
        return f"{self.status.value}{asked}"
