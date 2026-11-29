"""What the supervisor agent's runs take and give: the job
(`SupervisorJob`), what a review reads of the story (`SupervisorMode`) and
what a run runs under (`SupervisorSettings`), the author's answers a job
carries (`SupervisorClarification`), and the result
(`SupervisorResult`) with its status.
"""

from __future__ import annotations

import enum
from collections.abc import Hashable, Sequence
from dataclasses import dataclass

from otaku.agents.base.job import AgentJobResult
from otaku.agents.supervisor.state import StoryStateConfig
from otaku.context.prompt import (
    AssembledPrompt,
)
from otaku.logging import LogLevel
from otaku.store.schema import Message


@dataclass(frozen=True, kw_only=True)
class SupervisorJob:
    """One landing for the supervisor: the model asked — the one that
    wrote the reply, or the story's own — and the thinking level it is
    asked at, the story, its chain as it stood, its newest row the one
    the state will stand at, and the request to go on from: the play's
    own as sent, for a review reading it (`SupervisorMode.FULL`) — and the
    context a call must fit (None while unknown). A call asked again
    with the author's answers carries them (`clarifications`), every one
    asked over the same messages. The names the story knows by then, for
    the review to choose from with whoever is on stage (`known_names`):
    its cards' characters, the player each was brought in for, and the
    characters its lore follows. The story's premise, for a review reading
    its last messages (`SupervisorMode.TAIL`), which carries no request of
    the play's — one of the whole story's own, or one falling back to them
    (`run`). Last, what the review runs under."""

    provider: str
    model: str
    thinking_level: str | None
    story_id: int
    messages: Sequence[Message]
    past_prompt: AssembledPrompt | None
    known_names: tuple[str, ...] = ()
    premise: str = ""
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
    """What a review reads of the story, decided for each job
    (`backend.story.agents`): the whole story as the play sent it (FULL),
    or its last messages, in a request of its own (TAIL)."""

    FULL = "full"
    TAIL = "tail"


@dataclass(frozen=True)
class SupervisorSettings:
    """What one call runs under — what the supervisor reads of the story,
    what of its state it follows (`StoryStateConfig`), and its templates,
    the rules included in each (`templating.include`) — bundled so they
    travel together (a job's field, a `Supervisor`'s argument)."""

    mode: SupervisorMode
    config: StoryStateConfig
    full_template: str
    tail_template: str


@dataclass(frozen=True)
class SupervisorClarification:
    """A question the supervisor asked the author, and the author's
    answer — a fact of the story from then on."""

    question: str
    answer: str


class SupervisorStatus(enum.Enum):
    """How a supervisor run ended."""

    DONE = "state stored"
    NOTHING_PLAYED = "nothing played since the record"
    NO_ROOM = "no room for the question"
    NOT_LOADED = "the model is not loaded"  # a local engine's, never loaded for a review
    NOT_FOUND = "the model is not found"  # a story's own, whose provider is gone
    CANCELLED = "cancelled"
    FAILED = "supervisor failed"  # the request errored, or the answer did not parse


@dataclass(frozen=True)
class SupervisorResult(AgentJobResult):
    """What a supervisor run returns: how it ended (`status`), and where it
    stored a state, the question it asked the author beside it
    ("" for none); the way it read the story, or tried to (`mode`) — a
    review of the whole story that fell back to its last messages says so
    — None for a job that never ran; where it failed, the error says why — the
    engine's refusal, or what the answer lacked. A run that found no
    room, or its model not loaded or not found, counts as failed."""

    status: SupervisorStatus
    question: str = ""
    mode: SupervisorMode | None = None

    @property
    def failed(self) -> bool:
        return self.status in (
            SupervisorStatus.FAILED,
            SupervisorStatus.NO_ROOM,
            SupervisorStatus.NOT_LOADED,
            SupervisorStatus.NOT_FOUND,
        )

    @property
    def cancelled(self) -> bool:
        return self.status is SupervisorStatus.CANCELLED

    @property
    def level(self) -> LogLevel:
        """A call skipped for want of room, or of its model, is handled —
        the next may run."""
        if self.status in (
            SupervisorStatus.NO_ROOM,
            SupervisorStatus.NOT_LOADED,
            SupervisorStatus.NOT_FOUND,
        ):
            return LogLevel.WARNING
        return super().level

    @property
    def summary(self) -> str:
        """The status, and whether the author was asked a question — never
        the error, which may be the engine's own words."""
        asked = ", a question for the author" if self.question else ""
        return f"{self.status.value}{asked}"
