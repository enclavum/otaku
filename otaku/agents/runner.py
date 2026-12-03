"""The background agents' runner (`AgentRunner`).

Every agent's jobs run on one daemon thread, over the agents' own store
connection (WAL makes the concurrent write safe), one at a time — a
machine serves one request at a time. Each agent declares its policy
(`agents.base.agent.AgentPolicy`), and the runner names none:

- a job waits as pending under its agent and its `key`, a newer job of
  the same key replacing it — its future finished as dropped, what its
  agent keeps of it kept (`Agent.merged`), and due at once where it was;
- a pending job is due at once, or deferred until `release` — whoever
  defers it decides when, and is told when one is deferred again, put
  back after a user call (`on_put_back`, by its agent's name);
- of the jobs due, a prioritized one runs first — submitted so, for the
  reader asked for it — then the highest priority, and an agent's own in
  the order of their keys;
- the user's own calls — the reader's turn, a card from pictures,
  dictation — come first (`give_way`): while one lasts, no agent job
  starts on its engine, and a preemptible one running there stops at its
  next piece and is put back — unless a newer job of its key is waiting,
  or its agent's jobs are not resumable, and then it ends cancelled; a
  job on another engine, or a hosted one, is left alone;
- a run's end sets its result on the job's future, and whatever follows
  it is its done callbacks' (`backend.story.agents.orchestrator.AgentOrchestrator`).

`shutdown` stops them all, never joining the thread, so exit is
immediate. Never on the exit path, so an agent never blocks the reader
and a goodbye never triggers a cold model load. A run's last progress
line is held on screen ≥ `min_dwell` seconds after it went up, worked
out when the status is read — cosmetic, never holding up a model call.
A crash is logged and becomes the agent's error and a failed result,
never a traceback under the live prompt. Every job's life goes to the
agents log (`logging.AgentsLog`), written here alike for every agent —
submitted, replaced, released, started, preempted, put back, finished
with its result's summary, crashed — and each agent's own details
beside, under its name.
"""

from __future__ import annotations

import contextlib
import enum
import functools
import threading
import time
from collections.abc import Callable, Hashable, Iterator, Sequence
from dataclasses import dataclass, field

from otaku.agents.base.agent import Agent
from otaku.agents.base.job import AgentJob, AgentJobFuture, AgentJobResult
from otaku.agents.base.run import AgentRunContext
from otaku.agents.extractor.agent import Extractor
from otaku.agents.illustrator.agent import Illustrator
from otaku.agents.supervisor.agent import Supervisor
from otaku.agents.warm_up.agent import WarmUp
from otaku.formatting import format_duration
from otaku.logging import AgentsLog, ErrorLog, LogLevel
from otaku.providers import Locality, Registry
from otaku.store import Store

# How long a run's last progress line stays on screen at least, so a step
# a fast server blows through is still readable.
_MIN_STATUS_DWELL = 5.0
# How long a user call waits at most for a preempted job to let go of the
# engine — it lets go at its next piece, never while the engine still
# reads its prompt — and how often the wait looks up to see who still
# waits.
_PREEMPT_WAIT = 120.0
_PREEMPT_TICK = 0.05
# The agents, by the names their state is kept and answered under.
EXTRACTOR = Extractor.name
ILLUSTRATOR = Illustrator.name
SUPERVISOR = Supervisor.name
WARM_UP = WarmUp.name


class AgentRunner:
    """The agents' one daemon thread. `agents` are the agents it runs;
    `min_dwell` how long a run's last progress line stays on screen at
    least."""

    def __init__(
        self,
        store_factory: Callable[[], Store],
        providers_registry: Registry,
        log: AgentsLog,
        agents: Sequence[Agent],
        *,
        errors: ErrorLog | None = None,
        min_dwell: float = _MIN_STATUS_DWELL,
    ) -> None:
        self._store_factory = store_factory
        self._providers = providers_registry
        self._log = log
        self._errors = errors
        self._min_dwell = min_dwell
        self._agents = {agent.name: agent for agent in agents}
        self.on_status: Callable[[], None] | None = None
        # Told, by its agent's name, whenever a deferred job stopped by a
        # user call is put back, deferred again: whoever releases deferred
        # jobs (`release`) starts waiting again.
        self.on_put_back: Callable[[str], None] | None = None
        self._cond = threading.Condition()
        # The newest future of each agent's jobs, by the agent's name and the
        # job's story id; the pending jobs, by the agent's name and the job's
        # key; the job in flight; the engines user calls hold, by provider.
        self._futures: dict[tuple[str, int], AgentJobFuture] = {}
        self._pending: dict[tuple[str, tuple[Hashable, ...]], _Pending] = {}
        self._flight: _Flight | None = None
        self._user_engines: dict[str, int] = {}
        self._lines = {name: _Line() for name in self._agents}
        self._store: Store | None = None  # the agents' own, opened on their thread
        self._stopped = False
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Start the agents' thread — once. A second call is the same actor
        asking again (a frontend attaching to an app that already has
        one), and a second thread would run every agent twice over one
        story."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="otaku-agents", daemon=True)
            self._thread.start()

    def submit(
        self, job: AgentJob, *, deferred: bool = False, prioritized: bool = False
    ) -> AgentJobFuture:
        """Hold `job` as pending under its agent and its key — due at once,
        or, `deferred`, until `release` — and answer its future; where
        `prioritized`, ahead of every agent's own priority. A job
        replacing a pending one keeps what its agent keeps of it
        (`Agent.merged`), and is due at once, and prioritized, where that
        one was. Never preempts a job in flight. Raises TypeError for a
        job no agent takes."""
        agent = self._agent_of(job)
        with self._cond:
            how = "dropped" if self._stopped else "replaced"
            if self._stopped:
                future = AgentJobFuture(job, prioritized=prioritized, cancel=self._cancel)
                dropped = [future]
                deferred = False
            else:
                key = (agent.name, job.key)
                replaced = self._pending.get(key)
                dropped = [replaced.future] if replaced is not None else []
                if replaced is not None:
                    job = agent.merged(replaced.future.job, job)
                    deferred = deferred and replaced.deferred
                    prioritized = prioritized or replaced.future.prioritized
                future = AgentJobFuture(job, prioritized=prioritized, cancel=self._cancel)
                self._futures[(agent.name, job.story_id)] = future
                self._pending[key] = _Pending(future, deferred, due=not deferred)
                self._cond.notify_all()
        due = "deferred" if deferred else "due at once"
        if prioritized:
            due += ", prioritized"
        self._record(agent.name, f"submitted ({job.label}): {due}")
        self._finish_dropped(dropped, how)
        return future

    def future(self, agent: str, story_id: int) -> AgentJobFuture | None:
        """The newest future of the jobs the agent named `agent` was given
        for the story; None where it was given none this launch. Readable
        from any thread."""
        with self._cond:
            return self._futures.get((agent, story_id))

    def unfinished(self, agent: str) -> list[AgentJobFuture]:
        """The futures of the jobs the agent named `agent` was given that
        have not ended — pending or in flight, a story's newest each.
        Readable from any thread."""
        with self._cond:
            return [
                future
                for (name, _), future in self._futures.items()
                if name == agent and not future.done()
            ]

    def release(self, agent: str | None = None) -> int:
        """Make every deferred job due — the agent named `agent`'s alone,
        where given; how many there were."""
        with self._cond:
            waiting = [
                (name, p)
                for (name, _), p in self._pending.items()
                if not p.due and agent in (None, name)
            ]
            for _, pending in waiting:
                pending.due = True
            released = [(name, pending.future.job) for name, pending in waiting]
            if released:
                self._cond.notify_all()
        for name, job in released:
            self._record(name, f"released ({job.label})")
        return len(released)

    @contextlib.contextmanager
    def give_way(
        self, provider: str, *, on_idle: Callable[[], bool | None] | None = None
    ) -> Iterator[None]:
        """The agents give way on `provider`'s engine for as long as a call
        of the user's own lasts — the reader's turn, a card from pictures,
        dictation: no agent job starts on that engine, and a preemptible
        one running there is stopped at its next piece and waited for —
        `on_idle` ticked meanwhile, False when nobody waits any more — then
        put back. A job on another engine, or a hosted one, is left alone.
        Any thread."""
        with self._cond:
            self._user_engines[provider] = self._user_engines.get(provider, 0) + 1
            flight = self._flight
            in_the_way = (
                flight is not None
                and self._agents[flight.agent].policy.preemptible
                and self._shares_engine(flight.future.job, provider)
            )
            # A job cancelled already is stopped for good: waited for, never
            # marked preempted, so never put back.
            preempted = in_the_way and flight is not None and not flight.cancelled.is_set()
            if flight is not None and preempted:
                flight.preempted = True
                flight.cancelled.set()
        if flight is not None and preempted:
            self._record(flight.agent, f"preempted ({flight.future.job.label}): a user call")
        try:
            if flight is not None and in_the_way:
                self._wait_ended(flight, on_idle)
            yield
        finally:
            with self._cond:
                left = self._user_engines[provider] - 1
                if left:
                    self._user_engines[provider] = left
                else:
                    del self._user_engines[provider]
                self._cond.notify_all()

    def drop_pending(self, story_id: int) -> int:
        """Drop every pending job about the story — it moved back, and what
        they would cover is gone — and answer how many. A job in flight
        finishes."""
        with self._cond:
            keys = [
                key
                for key, pending in self._pending.items()
                if pending.future.job.story_id == story_id
            ]
            dropped = [self._pending.pop(key).future for key in keys]
        self._finish_dropped(dropped, "dropped")
        return len(dropped)

    def drop_story(self, story_id: int) -> int:
        """Drop every pending job about the story and stop the one in flight
        about it for good — the story is gone — and answer how many."""
        dropped = self.drop_pending(story_id)
        with self._cond:
            flight = self._flight
            running = flight.future if flight is not None else None
        if running is not None and running.job.story_id == story_id and running.cancel():
            dropped += 1
        return dropped

    def shutdown(self) -> None:
        """Stop the agents. Non-blocking — never joins the thread, so exit
        is immediate; an unfinished job simply never commits."""
        with self._cond:
            self._stopped = True
            dropped = [pending.future for pending in self._pending.values()]
            self._pending.clear()
            if self._flight is not None:
                self._flight.cancelled.set()
            self._cond.notify_all()
        self._finish_dropped(dropped, "dropped")

    def statuses(self) -> dict[str, AgentStatus]:
        """Every agent as it stands right now, by its name — one snapshot,
        taken under the lock its changes are made under, so an agent's
        state and its message never come from two moments. Readable from
        any thread."""
        with self._cond:
            now = time.monotonic()
            return {name: self._status_of(name, now) for name in self._agents}

    def name_of(self, job: AgentJob) -> str:
        """The name of the agent that takes `job`. Raises TypeError for a
        job none does."""
        return self._agent_of(job).name

    def note(self, source: str, message: str, level: LogLevel = LogLevel.INFO) -> None:
        """One line of the agents log under `source` — what decides the
        agents' work beside them writes its decisions here. Never
        raises."""
        self._record(source, message, level)

    def running_story_id(self, agent: str) -> int | None:
        """The story the job in flight of the agent named `agent` is about,
        until its run has written its last; None when it runs none.
        Readable from any thread."""
        with self._cond:
            flight = self._flight
            if flight is None or flight.agent != agent or not flight.writing:
                return None
            return flight.future.job.story_id

    # ---------- the job loop ----------

    def _loop(self) -> None:
        try:
            while (claimed := self._wait_for_job()) is not None:
                self._run_job(*claimed)
        finally:
            if self._store is not None:
                self._store.close()

    def _wait_for_job(self) -> tuple[Agent, AgentJobFuture] | None:
        """Block until a pending job is due on an engine no user call
        holds, and claim it — clearing each held line whose time is up
        meanwhile, and repainting. None when the agents are stopping."""
        while True:
            with self._cond:
                if self._stopped:
                    return None
                now = time.monotonic()
                if not self._clear_held(now):
                    ready = self._ready()
                    if ready is not None:
                        return self._claim(ready)
                    waits = [line.shown_at + self._min_dwell - now for line in self._held()]
                    self._cond.wait(timeout=min(waits) if waits else None)
                    continue
            self._repaint()

    def _ready(self) -> tuple[str, tuple[Hashable, ...]] | None:
        """The pending job to run now: due, on an engine no user call
        holds, a prioritized one first, then the highest priority — among
        prioritized ones too — and an agent's own by their keys. Under the
        lock."""
        due = [
            (key, pending)
            for key, pending in self._pending.items()
            if pending.due and not self._held_by_user(pending.future.job)
        ]
        if not due:
            return None
        key, _ = min(due, key=lambda item: (*self._rank(item[0][0], item[1]), item[0][1]))
        return key

    def _rank(self, agent: str, pending: _Pending) -> tuple[int, int]:
        """Where a due job stands in the order: a prioritized one ahead of
        every other, then by its agent's priority (1 the highest)."""
        return (0 if pending.future.prioritized else 1, self._agents[agent].policy.priority)

    def _claim(self, key: tuple[str, tuple[Hashable, ...]]) -> tuple[Agent, AgentJobFuture]:
        """Make the pending job under `key` the one in flight, its stop
        fresh and its agent's line cleared. Under the lock."""
        agent = self._agents[key[0]]
        pending = self._pending.pop(key)
        self._flight = _Flight(agent.name, pending.future, deferred=pending.deferred)
        self._lines[agent.name] = _Line()  # a new run supersedes a failure
        return agent, pending.future

    def _run_job(self, agent: Agent, future: AgentJobFuture) -> None:
        """One claimed job, start to end: its future running, the run, and
        the result set on the future — or, for a run a user call
        preempted, the job put back where its agent's are resumable. A
        crash is logged — the type alone in
        the agents log, which stays content-free, the whole traceback in
        the error log — and becomes the agent's error and its failed
        result."""
        name, job = agent.name, future.job
        if not future.running():  # a job put back is running already
            future.set_running_or_notify_cancel()
        self._record(name, f"started ({job.label})")
        started = time.monotonic()
        self._repaint()
        try:
            result: AgentJobResult
            try:
                if self._store is None:
                    self._store = self._store_factory()
                result = agent.run(job, self._context(agent))
            except Exception as e:
                result = agent.crashed(job, type(e).__name__)
                self._fail(name, f"{name} failed ({type(e).__name__})")
                self._record(name, f"crashed ({job.label}): {type(e).__name__}", LogLevel.ERROR)
                with contextlib.suppress(Exception):
                    if self._errors is not None:
                        self._errors.record(f"{name} ({job.label})", e)
            with self._cond:
                flight = self._flight
                assert flight is not None
                flight.writing = False
                put_back = (
                    flight.preempted
                    and result.cancelled
                    and agent.policy.resumable
                    and self._put_back(agent, flight)
                )
            took = format_duration(time.monotonic() - started)
            if put_back:
                self._record(name, f"put back ({job.label}) ({took})")
                callback = self.on_put_back
                if flight.deferred and callback is not None:
                    # A failure there must never take down the runner.
                    with contextlib.suppress(Exception):
                        callback(name)
            else:
                self._record(
                    name, f"finished ({job.label}): {result.summary} ({took})", result.level
                )
                future.set_result(result)
        finally:
            with self._cond:
                flight, self._flight = self._flight, None
                self._cond.notify_all()  # the line it leaves is held from now
            if flight is not None:
                flight.ended.set()
            self._repaint()

    def _put_back(self, agent: Agent, flight: _Flight) -> bool:
        """Hold the preempted job in flight as pending again, as it was
        submitted — due at once, or deferred until `release` — unless a
        newer job of its key is waiting, which covers it, keeping what its
        agent keeps of the one in flight, and its being due and
        prioritized, as `submit` does. Under the lock."""
        key = (agent.name, flight.future.job.key)
        waiting = self._pending.get(key)
        if waiting is not None:
            # Not running yet, so its job may still change.
            waiting.future.job = agent.merged(flight.future.job, waiting.future.job)
            waiting.future.prioritized = waiting.future.prioritized or flight.future.prioritized
            if not flight.deferred:
                waiting.deferred, waiting.due = False, True
            return False
        self._pending[key] = _Pending(flight.future, flight.deferred, due=not flight.deferred)
        return True

    def _wait_ended(self, flight: _Flight, on_idle: Callable[[], bool | None] | None) -> None:
        """Wait for the preempted job in flight to let go of the engine, up
        to `_PREEMPT_WAIT`, `on_idle` ticked meanwhile."""
        deadline = time.monotonic() + _PREEMPT_WAIT
        while not flight.ended.wait(_PREEMPT_TICK):
            if on_idle is not None and on_idle() is False:
                return
            if time.monotonic() >= deadline:
                return

    def _context(self, agent: Agent) -> AgentRunContext:
        """What the job in flight runs with (`AgentRunContext`)."""
        assert self._store is not None and self._flight is not None
        name = agent.name
        return AgentRunContext(
            store=self._store,
            providers=self._providers,
            cancelled=self._flight.cancelled,
            say=lambda line: self._say(name, line),
            fail=lambda error: self._fail(name, error),
            log=functools.partial(self._record, name),
        )

    def _cancel(self, future: AgentJobFuture) -> bool:
        """A future's `cancel`: its job dropped where it is pending, its run
        stopped where it is in flight. False where it had finished."""
        name = self._agent_of(future.job).name
        with self._cond:
            key = (name, future.job.key)
            pending = self._pending.get(key)
            flight = self._flight
            if pending is not None and pending.future is future:
                del self._pending[key]
            elif flight is not None and flight.future is future and not future.done():
                flight.preempted = False  # stopped for good, never put back
                flight.cancelled.set()
                pending = None
            else:
                return False
        if pending is not None:
            self._finish_dropped([future], "cancelled")
        else:
            self._record(name, f"cancelled ({future.job.label})")
        return True

    def _agent_of(self, job: AgentJob) -> Agent:
        """The agent that takes `job`. Raises TypeError for a job none does."""
        for agent in self._agents.values():
            if isinstance(job, agent.job_type):
                return agent
        raise TypeError(f"no agent takes a {type(job).__name__}")

    def _shares_engine(self, job: AgentJob, provider: str) -> bool:
        """Whether `job` asks the engine a user call on `provider` asks: the
        same provider, its model not hosted elsewhere — a server that
        cannot say where it runs counts as local."""
        if job.provider != provider:
            return False
        client = self._providers.get(job.provider)
        return client is None or client.locality_of(job.model) is not Locality.REMOTE

    def _held_by_user(self, job: AgentJob) -> bool:
        """Whether a user call holds the engine `job` asks. Under the lock."""
        return any(self._shares_engine(job, provider) for provider in self._user_engines)

    def _finish_dropped(self, dropped: Sequence[AgentJobFuture], how: str) -> None:
        """Finish each future whose job was dropped before it ran — `how`:
        replaced, cancelled, dropped — with its agent's "dropped" result:
        whoever waits on it must not wait forever."""
        for future in dropped:
            agent = self._agent_of(future.job)
            self._record(agent.name, f"{how} ({future.job.label})")
            future.set_result(agent.dropped(future.job))

    def _record(self, agent: str, message: str, level: LogLevel = LogLevel.INFO) -> None:
        """One line of the agents log, under the agent named `agent`. Never
        raises."""
        with contextlib.suppress(Exception):
            self._log.record(agent, message, level)

    # ---------- the status ----------

    def _status_of(self, name: str, now: float) -> AgentStatus:
        """The agent named `name` as it stands at `now`. Under the lock."""
        line = self._lines[name]
        if self._flight is not None and self._flight.agent == name:
            return AgentStatus(AgentState.RUNNING, line.progress)
        if line.error:
            return AgentStatus(AgentState.ERROR, line.error)
        held = line.progress if now - line.shown_at < self._min_dwell else ""
        return AgentStatus(AgentState.IDLE, held)

    def _held(self) -> list[_Line]:
        """The lines of idle agents still held on screen. Under the lock."""
        running = self._flight.agent if self._flight is not None else None
        return [line for name, line in self._lines.items() if name != running and line.progress]

    def _clear_held(self, now: float) -> bool:
        """Clear each held line whose time is up; True where one was.
        Under the lock."""
        expired = [line for line in self._held() if now - line.shown_at >= self._min_dwell]
        for line in expired:
            line.progress = ""
        return bool(expired)

    def _say(self, agent: str, text: str) -> None:
        """Show `text` as what the run of the agent named `agent` is doing."""
        with self._cond:
            line = self._lines[agent]
            line.progress, line.shown_at = text, time.monotonic()
        self._repaint()

    def _fail(self, agent: str, error: str) -> None:
        """Say why the run of the agent named `agent` failed."""
        with self._cond:
            self._lines[agent].error = error
        self._repaint()

    def _repaint(self) -> None:
        """Have the frontend draw again where what the agents do shows."""
        callback = self.on_status
        if callback is not None:
            # A repaint failure must never take down the agents' thread.
            with contextlib.suppress(Exception):
                callback()


class AgentState(enum.Enum):
    """Where a background agent stands; `value` is the word the wire holds."""

    IDLE = "idle"  # no job, no failure held
    RUNNING = "running"  # a job in flight
    ERROR = "error"  # idle, its last run failed — held until its next run starts


@dataclass(frozen=True)
class AgentStatus:
    """One background agent as it stands (`state`), and its message:
    what the run is doing while it runs, why its last run failed in
    error, and otherwise "" — or a finished run's last line, still held
    on screen."""

    state: AgentState
    message: str


@dataclass
class _Pending:
    """A pending job: its future, whether it was deferred — what a put-back
    keeps — and whether it may run now: at once, or once released."""

    future: AgentJobFuture
    deferred: bool
    due: bool


@dataclass
class _Flight:
    """The job in flight: its agent's name, its future, whether it was
    deferred until `release`, its stop, whether a user call preempted
    it, whether its run still writes, and `ended`, set once it no longer
    holds the engine."""

    agent: str
    future: AgentJobFuture
    deferred: bool
    cancelled: threading.Event = field(default_factory=threading.Event)
    ended: threading.Event = field(default_factory=threading.Event)
    preempted: bool = False
    writing: bool = True


@dataclass
class _Line:
    """What an agent shows: its run's progress and when it went up, and
    why its last run failed."""

    progress: str = ""
    shown_at: float = 0.0
    error: str = ""
