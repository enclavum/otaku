"""What the warm-up agent's runs take and give: the job (`WarmUpJob`),
the next turn's request as the backend assembled it, and the result
(`WarmUpResult`) with its status."""

import enum
from collections.abc import Hashable
from dataclasses import dataclass

from otaku.agents.base.job import AgentJobResult
from otaku.context.prompt import AssembledPrompt


@dataclass(frozen=True)
class WarmUpJob:
    """One warm-up to run: the turns' model — the provider and the model
    the next request goes to — the thinking level the turns are sent at,
    the story, and its next request as the turn assembles it, cut to the
    window the turns last ran at (`context_window`; None where the engine
    states none)."""

    provider: str
    model: str
    # The chat template renders it into the prompt: sent at another, the
    # warm-up would warm a prefix the turn does not send.
    thinking_level: str | None
    story_id: int
    prompt: AssembledPrompt
    context_window: int | None

    @property
    def key(self) -> tuple[Hashable, ...]:
        """One warm-up per story: the newest request is the one to hold."""
        return (self.story_id,)

    @property
    def label(self) -> str:
        return f"story {self.story_id}"


class WarmUpStatus(enum.Enum):
    """How a warm-up run ended."""

    WARMED = "warmed"
    SKIPPED = "skipped"  # not a local engine, or the model loaded with another window
    CANCELLED = "cancelled"
    FAILED = "warm-up failed"


@dataclass(frozen=True)
class WarmUpResult(AgentJobResult):
    """What a warm-up run returns: how it ended (`status`); where it
    failed, the error says why."""

    status: WarmUpStatus

    @property
    def failed(self) -> bool:
        return self.status is WarmUpStatus.FAILED

    @property
    def cancelled(self) -> bool:
        return self.status is WarmUpStatus.CANCELLED

    @property
    def summary(self) -> str:
        return self.status.value
