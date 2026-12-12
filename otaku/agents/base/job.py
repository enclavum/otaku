"""Any agent's job to the runner (`AgentJob`), the job's future
(`AgentJobFuture`), how a job ended, read alike for every agent
(`AgentJobResult`), and a job as it stands, read from its future
(`AgentJobStatus`, `status_of`) — the report beside it composed by
whoever reads it."""

from __future__ import annotations

import contextlib
import enum
from abc import ABC, abstractmethod
from collections.abc import Callable, Hashable
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any

from otaku.logging import LogLevel


@dataclass(frozen=True, kw_only=True)
class AgentJob(ABC):
    """The base of every agent's job, what the runner reads of it: the
    story it is about; the engine it asks — the provider and the model,
    both "" for a job that asks none — which a user call on the same
    engine preempts it on; its `key`, which a newer job of the same agent
    replaces an older one by and which orders an agent's jobs where
    several are due, the smaller first; and its `label`, what the agents
    log calls it ("story 3", "story 3, message 41")."""

    story_id: int
    provider: str
    model: str

    @property
    @abstractmethod
    def key(self) -> tuple[Hashable, ...]:
        """What a newer job of the same agent replaces an older one by."""

    @property
    @abstractmethod
    def label(self) -> str:
        """The job as the agents log names it: ids, never story text."""


@dataclass(frozen=True)
class AgentJobResult(ABC):
    """How a job ended, read alike for every agent — what its run
    returned, or what its agent says for a run that crashed or a job
    dropped before it ran: why it failed — "" where it did not — and
    whether it failed or was stopped (`failed`, `cancelled`), each
    agent's subclass saying which of its statuses count."""

    error: str = field(default="", kw_only=True)

    @property
    @abstractmethod
    def failed(self) -> bool:
        """Whether the run failed: its error is the reason."""

    @property
    @abstractmethod
    def cancelled(self) -> bool:
        """Whether the run was stopped, or its job dropped before it ran."""

    @property
    @abstractmethod
    def summary(self) -> str:
        """How the job ended, as the agents log says it: its status and
        its counts — ids and counts, never story text."""

    @property
    def level(self) -> LogLevel:
        """The level the agents log gives how the job ended: ERROR where it
        failed, INFO otherwise — a subclass says WARNING for a failure it
        handled."""
        return LogLevel.ERROR if self.failed else LogLevel.INFO


class AgentJobFuture(Future[AgentJobResult]):
    """A job's future (`concurrent.futures.Future`): made when the job is
    submitted, running once its agent has it, finished with the run's
    result — a job dropped before it ran included, with its agent's
    "dropped" result, so `result()` never raises. A job preempted by a
    user call and put back keeps its future, running still. Whether it
    runs prioritized (`prioritized`) — submitted so, or covering a job
    that was — the runner orders it by. The runner
    sets it; any thread may read it. One thing differs from Python's:
    `cancel` stops a job that is running too — its run then returns a
    cancelled result. A done callback that raises is ignored: never a
    traceback under the live prompt."""

    def __init__(
        self,
        job: AgentJob,
        *,
        prioritized: bool = False,
        cancel: Callable[[AgentJobFuture], bool],
    ) -> None:
        super().__init__()
        self.job = job
        self.prioritized = prioritized
        self._cancel = cancel

    def cancel(self) -> bool:
        """Drop the job where it is pending, stop it where it runs; False
        where it had finished, and nothing was stopped."""
        return self._cancel(self)

    def add_done_callback(self, fn: Callable[[Future[AgentJobResult]], object]) -> None:
        def called(future: Future[AgentJobResult]) -> None:
            with contextlib.suppress(Exception):
                fn(future)

        super().add_done_callback(called)


class AgentJobState(enum.Enum):
    """Where a job stands as a frontend reads it; `value` is the word the
    wire holds. A pending job reads as running: a frontend waits on both
    alike."""

    DONE = "done"
    RUNNING = "running"
    CANCELLED = "cancelled"  # stopped mid-way, or dropped before it ran
    FAILED = "failed"  # the report is a refusal, shown as any other


@dataclass(frozen=True)
class AgentJobStatus:
    """A job as it stands: its `state` and, once it has ended, its
    one-line `report`."""

    state: AgentJobState
    report: str | None


def status_of(future: AgentJobFuture, report: Callable[[Any], str]) -> AgentJobStatus:
    """The job of `future` as it stands, an ended one's `report` composed
    from its result — whoever reads it composes what it says. Safe from
    any thread: a future is read without the app's."""
    if not future.done():
        return AgentJobStatus(AgentJobState.RUNNING, None)
    result = future.result()
    if result.cancelled:
        state = AgentJobState.CANCELLED
    elif result.failed:
        state = AgentJobState.FAILED
    else:
        state = AgentJobState.DONE
    return AgentJobStatus(state, report(result))
