"""What one run is handed by the runner (`AgentRunContext`), the agents
log as a run writes to it (`AgentLog`), and the log that writes nothing
(`no_log`)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from otaku.logging import LogLevel
from otaku.providers import Registry
from otaku.store import Store


@dataclass(frozen=True)
class AgentRunContext:
    """What one run gets from the runner: the agents' own store connection
    and the providers; `cancelled`, set when the run must stop — a
    cancel, the shutdown, a user call preempting it; the agent's progress
    line (`say`) and its error (`fail`), held until its next run; and the
    agents log (`log`, a line and its level, INFO unless said), which
    stays content-free."""

    store: Store
    providers: Registry
    cancelled: threading.Event
    say: Callable[[str], None]
    fail: Callable[[str], None]
    log: AgentLog


class AgentLog(Protocol):
    """An agent's line in the agents log, at `level` — the runner puts
    the agent's name beside it."""

    def __call__(self, message: str, level: LogLevel = LogLevel.INFO) -> None: ...


def no_log(message: str, level: LogLevel = LogLevel.INFO) -> None:
    """A log that writes nothing: a run's own when it is given none."""
    return None
