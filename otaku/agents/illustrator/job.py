"""What the illustrator agent's runs take and give: its jobs, both of one
kind (`IllustratorBaseJob`) — the prompt job, what to draw of a moment
(`IllustratorPromptJob`) and one drawing (`IllustratorDrawJob`), of one
subject (`IllustratorSubject`) — and the result (`IllustratorResult`)
with its status."""

from __future__ import annotations

import enum
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from otaku.agents.base.job import AgentJob, AgentJobResult
from otaku.agents.completion import AgentContextMode, AgentStoryCompletionJob
from otaku.agents.illustrator.prompt import IllustratorStructuredPrompt
from otaku.logging import LogLevel
from otaku.providers import (
    DrawingAspect,
    DrawingProgress,
    DrawingRequest,
    DrawingResult,
    ProviderClient,
)


@dataclass(frozen=True, kw_only=True)
class IllustratorBaseJob(AgentJob):
    """The base of the illustrator's two jobs, the one type its agent takes
    (`Illustrator.job_type`): one at a time per story, a newer one
    replacing the one waiting."""

    @property
    def key(self) -> tuple[Hashable, ...]:
        return (self.story_id,)


@dataclass(frozen=True, kw_only=True)
class IllustratorPromptJob(IllustratorBaseJob, AgentStoryCompletionJob):
    """The prompt job, a story completion: what to draw of the moment at
    the newest of `messages`, asked of the model — the one that wrote the
    reply, or the story's own — the whole story falling back to its last
    messages (`IllustratorPromptRun.run`); the names the story knows
    are the supervisor's. The shape its picture is drawn in (`aspect`) is
    settled when it is asked, so the drawing that follows keeps it."""

    aspect: DrawingAspect

    @property
    def message_id(self) -> int:
        """The message the moment ends at: the one to picture."""
        return self.messages[-1].id

    @property
    def label(self) -> str:
        return f"story {self.story_id}, message {self.message_id}"


@dataclass(frozen=True, kw_only=True)
class IllustratorDrawJob(IllustratorBaseJob):
    """One drawing of `subject`, by a provider's client (`drawing_client`),
    its drawing half set, with the drawing model it lists as
    `drawing_model`: what is sent to it (`drawing_request`), its
    pictures read from the files named (`reference_files`, in order) —
    as many sent as the model takes, the first, and the positive prompt,
    where `compose_prompt` is given, written for those by their labels
    (`reference_labels`, `compose_request`) — and what the prompt job
    returned for it (`prompt_response`), which the illustration keeps.
    Told its progress (`on_progress`). It asks no provider's engine — its
    provider and model are "" — so a reader's turn never stops it."""

    subject: IllustratorSubject
    drawing_client: ProviderClient
    drawing_model: str
    drawing_request: DrawingRequest
    reference_files: tuple[str, ...] = ()
    reference_labels: tuple[str, ...] = ()
    compose_prompt: Callable[[Sequence[str]], str] | None = None
    prompt_response: Mapping[str, Any]
    on_progress: Callable[[DrawingProgress], None]

    @property
    def label(self) -> str:
        return f"story {self.story_id}, {self.subject.label}"

    def compose_request(self, references: int) -> DrawingRequest:
        """What is sent to a model taking `references` pictures: the first
        of them, and the positive prompt written for those where
        `compose_prompt` writes it."""
        request = self.drawing_request
        if self.compose_prompt is None:
            return request
        return replace(
            request,
            positive_prompt=self.compose_prompt(self.reference_labels[:references]),
            references=request.references[:references],
        )

    def describe_request(self, request: DrawingRequest, references: int) -> dict[str, Any]:
        """`request`, as sent with its first `references` pictures, as the
        illustration keeps it: every text as sent — a redraw sends it
        again with a new seed — its pictures by file name."""
        return {
            "positive_prompt": request.positive_prompt,
            "negative_prompt": request.negative_prompt,
            "aspect": request.aspect.value,
            "seed": request.seed,
            "references": list(self.reference_files[:references]),
        }


@dataclass(frozen=True)
class IllustratorSubject:
    """What a drawing is of: one of a message, a character or a place."""

    message_id: int | None = None
    character_id: int | None = None
    place_name: str | None = None

    @property
    def label(self) -> str:
        """The subject as the agents log names it: ids, never a name."""
        if self.message_id is not None:
            return f"message {self.message_id}"
        if self.character_id is not None:
            return f"character {self.character_id}"
        return "a place"


class IllustratorStatus(enum.Enum):
    """How an illustrator run ended."""

    WRITTEN = "prompt written"
    DRAWN = "picture drawn"
    NOTHING_PLAYED = "nothing played to picture"
    NO_ROOM = "no room for the request"
    NOT_LOADED = "the model is not loaded"  # a local engine's, never loaded for a prompt job
    NOT_FOUND = "the model is not found"  # a story's own, whose provider is gone
    CANCELLED = "cancelled"
    FAILED = "illustrator failed"


@dataclass(frozen=True)
class IllustratorResult(AgentJobResult):
    """What an illustrator run returns: how it ended (`status`), and what
    it made — the structured prompt, or the picture drawn and what was
    sent to draw it (`drawing_request`); the story a
    prompt job's request carried, or tried to (`mode`) — one of the whole
    story that fell back to its last messages says so — None for a
    drawing, and for a job that never ran; where it failed, the error
    says why: the engine's refusal, or what the response lacked. A prompt
    job that found no room, or its model not loaded or not found, counts as
    failed."""

    status: IllustratorStatus
    structured_prompt: IllustratorStructuredPrompt | None = None
    drawing_result: DrawingResult | None = None
    drawing_request: DrawingRequest | None = None
    mode: AgentContextMode | None = None

    @property
    def failed(self) -> bool:
        return self.status in (
            IllustratorStatus.FAILED,
            IllustratorStatus.NO_ROOM,
            IllustratorStatus.NOT_LOADED,
            IllustratorStatus.NOT_FOUND,
        )

    @property
    def cancelled(self) -> bool:
        return self.status is IllustratorStatus.CANCELLED

    @property
    def level(self) -> LogLevel:
        """A prompt job skipped for want of room, or of its model, is
        handled."""
        if self.status in (
            IllustratorStatus.NO_ROOM,
            IllustratorStatus.NOT_LOADED,
            IllustratorStatus.NOT_FOUND,
        ):
            return LogLevel.WARNING
        return super().level

    @property
    def summary(self) -> str:
        """The status — never the error, which may be the engine's words."""
        return self.status.value


def read_request_aspect(described: Mapping[str, Any]) -> DrawingAspect:
    """The shape a request kept as `IllustratorDrawJob.describe_request`
    keeps it was drawn in; wide for one that says none."""
    return DrawingAspect.from_value(described.get("aspect")) or DrawingAspect.LANDSCAPE
