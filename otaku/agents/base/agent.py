"""An agent to the runner: an `Agent` declares its name, the job it takes
and how the runner treats its jobs (`AgentPolicy`), runs a job with
what the runner hands it (`AgentRunContext`), and returns an
`AgentJobResult`."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, ClassVar

from otaku.agents.base.job import AgentJobResult
from otaku.agents.base.run import AgentRunContext


class Agent(ABC):
    """One background agent: its `name` — what its status and its futures
    are kept under — the job it takes (`job_type`), and how the runner
    treats its jobs (`policy`)."""

    name: ClassVar[str]
    job_type: ClassVar[type]
    policy: AgentPolicy

    @abstractmethod
    def run(self, job: Any, context: AgentRunContext) -> AgentJobResult:
        """The job, run once: its result."""

    @abstractmethod
    def crashed(self, job: Any, error: str) -> AgentJobResult:
        """The result of a run that raised `error` (the exception's type)."""

    @abstractmethod
    def dropped(self, job: Any) -> AgentJobResult:
        """The result of a job dropped before it ran."""

    def merged(self, older: Any, newer: Any) -> Any:
        """The job that runs where `newer` replaces `older`, of its key, not
        run yet: `newer`, unless the agent keeps something of `older`."""
        return newer


@dataclass(frozen=True)
class AgentPolicy:
    """How the runner treats an agent's jobs: which go first where
    several are due (`priority`, 1 the highest: the smaller first); how
    long a pending job waits for the reader to go quiet, 0 for at once —
    typing pushes it back (`idle_seconds`); whether a user call on the
    job's engine stops it at its next piece (`preemptible`) — a job that
    is not is left to finish beside the call; and whether a job so
    stopped is put back to run again (`resumable`) or goes, finished as
    cancelled."""

    priority: int
    idle_seconds: float = 0.0
    preemptible: bool = True
    resumable: bool = True
