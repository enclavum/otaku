"""The background agents' runner, tested from its contract.

Every agent's jobs run on one thread, one at a time. A job waits as
pending under its agent and its key, a newer job of the same key
replacing it — its future finished as dropped, what its agent keeps of
it kept (`Agent.merged`), and due at once where it was. A pending job is
due at once, or deferred until `release`, which makes every deferred job
due — one agent's alone where it names one; whoever releases them is
told, by the agent's name, when a deferred one is deferred again, put
back after a user call (`on_put_back`). Of the jobs due, a prioritized
one — what the reader asked for — runs before any other, then the
highest priority (the smallest number), prioritized ones by it too, and
an agent's own in the order of their keys; a job replacing a prioritized
one, or put back after a user call, stays prioritized, and none stops a
job already running. While a user call holds an engine (`give_way`) —
as long as the longest of the calls on it lasts — no job starts on it,
and a preemptible one running there stops at its next piece, is waited
for while someone waits, and is put back as it was submitted — due at
once, or deferred —
unless a newer job of its key waits, which keeps what its agent keeps of
it, or its agent's jobs are not resumable, and then it ends cancelled; a
job on another engine, or a hosted model's, is left alone. A future's
`cancel` drops a pending job and stops a running one for good.
`drop_pending` drops a story's waiting jobs and says how many;
`drop_story` stops its running one too. A crash becomes the agent's
error and a failed result, its traceback in the error log. Each agent
stands idle, running with its progress line, or in error until its next
run starts; `running_story_id` names the story of an agent's run while
it writes. Every job's life goes to the agents log under its agent's
name; `note` writes a line under any source. `shutdown` drops what
waits and stops what runs.
"""

import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from typing import Any

import pytest

from otaku.agents.base.agent import Agent, AgentPolicy
from otaku.agents.base.job import AgentJobResult
from otaku.agents.base.run import AgentRunContext
from otaku.agents.runner import AgentRunner, AgentState, AgentStatus
from otaku.logging import LogLevel
from otaku.providers import Registry
from otaku.settings.providers import ProviderConfig

# How long a test waits on the runner's thread before calling it stuck.
PATIENCE = 5.0


@dataclass(frozen=True)
class Job:
    story_id: int = 1
    order: int = 0  # the key's second part: orders an agent's jobs
    provider: str = "omlx"
    model: str = "m"
    tag: str = ""

    @property
    def key(self) -> tuple[int, int]:
        return (self.story_id, self.order)

    @property
    def label(self) -> str:
        return f"story {self.story_id}"


@dataclass(frozen=True)
class OtherJob:
    """Another agent's job: no kin of `Job`, so no agent mistakes it."""

    story_id: int = 1
    order: int = 0
    provider: str = "omlx"
    model: str = "m"
    tag: str = ""

    @property
    def key(self) -> tuple[int, int]:
        return (self.story_id, self.order)

    @property
    def label(self) -> str:
        return f"story {self.story_id}"


@dataclass(frozen=True)
class Result(AgentJobResult):
    tag: str = ""
    stopped: bool = False
    broke: bool = False

    @property
    def failed(self) -> bool:
        return self.broke

    @property
    def cancelled(self) -> bool:
        return self.stopped

    @property
    def summary(self) -> str:
        return "stopped" if self.stopped else "done"


@dataclass
class Gate:
    """Holds a run until it is let go, and says when it has begun."""

    began: threading.Event = field(default_factory=threading.Event)
    go: threading.Event = field(default_factory=threading.Event)


class Holding(Agent):
    """An agent whose run waits at its gate — stopping at once where it is
    cancelled — then answers its job's tag."""

    name = "holding"
    job_type = Job

    def __init__(self, policy: AgentPolicy | None = None, *, crash: bool = False) -> None:
        self.policy = policy or AgentPolicy(priority=2)
        self.gates: dict[str, Gate] = {}
        self.ran: list[str] = []
        self.crash = crash

    def gate(self, tag: str) -> Gate:
        return self.gates.setdefault(tag, Gate())

    def run(self, job: Any, context: AgentRunContext) -> Result:
        self.ran.append(job.tag)
        if self.crash:
            raise RuntimeError("boom")
        gate = self.gate(job.tag)
        gate.began.set()
        context.say(f"working on {job.tag}")
        while not gate.go.wait(0.01):
            if context.cancelled.is_set():
                return Result(tag=job.tag, stopped=True)
        return Result(tag=job.tag)

    def crashed(self, job: Any, error: str) -> Result:
        return Result(tag=job.tag, broke=True, error=error)

    def dropped(self, job: Any) -> Result:
        return Result(tag=job.tag, stopped=True)


class Other(Holding):
    name = "other"
    job_type = OtherJob


class Merging(Holding):
    """An agent that keeps something of a job a newer one replaces: the
    older's tag before the newer's."""

    def merged(self, older: Any, newer: Any) -> Any:
        return replace(newer, tag=f"{older.tag}+{newer.tag}")


class Stubborn(Merging):
    """An agent whose run hears a stop only once its gate opens — an engine
    still reading the prompt: it then answers stopped where it was
    cancelled."""

    def run(self, job: Any, context: AgentRunContext) -> Result:
        self.ran.append(job.tag)
        gate = self.gate(job.tag)
        gate.began.set()
        gate.go.wait(PATIENCE)
        return Result(tag=job.tag, stopped=context.cancelled.is_set())


class Log:
    """The agents log as the runner writes it: each line's source, text
    and level."""

    def __init__(self) -> None:
        self.lines: list[tuple[str, str, LogLevel]] = []

    def record(self, source: str, message: str, level: LogLevel = LogLevel.INFO) -> None:
        self.lines.append((source, message, level))

    def said(self, source: str) -> list[str]:
        return [message for who, message, _ in self.lines if who == source]


class Errors:
    def __init__(self) -> None:
        self.filed: list[tuple[str, BaseException]] = []

    def record(self, context: str, exc: BaseException) -> None:
        self.filed.append((context, exc))


@pytest.fixture
def log() -> Log:
    return Log()


def runner_of(
    *agents: Agent, log: Log, registry: Registry | None = None, errors: Errors | None = None
) -> AgentRunner:
    store = _Store()
    return AgentRunner(
        lambda: store,  # type: ignore[arg-type,return-value]
        registry or Registry({}),
        log,  # type: ignore[arg-type]
        agents,
        errors=errors,  # type: ignore[arg-type]
        min_dwell=0.0,
    )


@pytest.fixture
def started() -> Iterator[list[AgentRunner]]:
    """Runners a test starts, shut down after it."""
    runners: list[AgentRunner] = []
    yield runners
    for runner in runners:
        runner.shutdown()


class TestRunning:
    def test_a_job_runs_and_its_future_ends_with_the_result(self, log, started) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))
        future = runner.submit(Job(tag="a"))
        agent.gate("a").go.set()
        assert future.result(PATIENCE) == Result(tag="a")
        assert log.said("holding")[:2] == ["submitted (story 1): due at once", "started (story 1)"]
        assert log.said("holding")[-1].startswith("finished (story 1): done")

    def test_jobs_run_one_at_a_time(self, log, started) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))
        first = runner.submit(Job(tag="a", order=1))
        runner.submit(Job(tag="b", order=2))
        assert agent.gate("a").began.wait(PATIENCE)
        time.sleep(0.1)
        assert not agent.gate("b").began.is_set()  # waits for the first to end
        agent.gate("a").go.set()
        first.result(PATIENCE)
        assert agent.gate("b").began.wait(PATIENCE)
        agent.gate("b").go.set()

    def test_a_job_no_agent_takes_is_refused(self, log) -> None:
        runner = runner_of(Holding(), log=log)
        with pytest.raises(TypeError):
            runner.submit(OtherJob())
        with pytest.raises(TypeError):
            runner.name_of(OtherJob())
        assert runner.name_of(Job()) == "holding"


class TestPending:
    def test_a_newer_job_of_the_same_key_replaces_the_pending_one(self, log) -> None:
        agent = Holding()
        runner = runner_of(agent, log=log)  # not started: both wait
        older = runner.submit(Job(tag="old"))
        newer = runner.submit(Job(tag="new"))
        assert older.result(0) == Result(tag="old", stopped=True)  # dropped
        assert not newer.done()
        assert "replaced (story 1)" in log.said("holding")
        assert runner.future("holding", 1) is newer

    def test_a_replacing_job_keeps_what_its_agent_keeps_of_the_one_it_replaces(self, log) -> None:
        runner = runner_of(Merging(), log=log)
        runner.submit(Job(tag="old"))
        newer = runner.submit(Job(tag="new"))
        assert newer.job == Job(tag="old+new")
        assert runner.submit(Job(story_id=2, tag="alone")).job == Job(story_id=2, tag="alone")

    def test_a_job_replacing_one_due_at_once_is_due_at_once(self, log, started) -> None:
        agent = Holding()
        agent.gate("new").go.set()
        runner = runner_of(agent, log=log)
        runner.submit(Job(tag="old"))
        newer = runner.submit(Job(tag="new"), deferred=True)  # would wait on its own
        start(started, runner)
        assert newer.result(PATIENCE) == Result(tag="new")

    def test_a_deferred_job_replacing_a_deferred_one_stays_deferred(self, log, started) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))
        runner.submit(Job(tag="old"), deferred=True)
        runner.submit(Job(tag="new"), deferred=True)
        time.sleep(0.1)
        assert agent.ran == []

    def test_a_job_due_at_once_replacing_a_deferred_one_is_due_at_once(self, log, started) -> None:
        agent = Holding()
        agent.gate("new").go.set()
        runner = start(started, runner_of(agent, log=log))
        runner.submit(Job(tag="old"), deferred=True)
        assert runner.submit(Job(tag="new")).result(PATIENCE) == Result(tag="new")

    def test_the_smallest_priority_runs_first_then_an_agents_own_by_key(self, log, started) -> None:
        first, second = Holding(AgentPolicy(priority=1)), Other(AgentPolicy(priority=2))
        runner = runner_of(first, second, log=log)
        second.gate("o").go.set()
        for tag in ("x", "w"):
            first.gate(tag).go.set()
        runner.submit(OtherJob(tag="o"))
        runner.submit(Job(tag="x", order=9))
        runner.submit(Job(tag="w", order=2))
        start(started, runner)
        wait_until(lambda: len(first.ran) + len(second.ran) == 3)
        assert first.ran == ["w", "x"]
        order = [who for who, message, _ in log.lines if message.startswith("started")]
        assert order == ["holding", "holding", "other"]

    def test_a_prioritized_job_runs_before_any_agents_own_priority(self, log, started) -> None:
        first, second = Holding(AgentPolicy(priority=1)), Other(AgentPolicy(priority=2))
        runner = runner_of(first, second, log=log)
        first.gate("x").go.set()
        second.gate("o").go.set()
        runner.submit(Job(tag="x"))
        runner.submit(OtherJob(tag="o"), prioritized=True)
        start(started, runner)
        wait_until(lambda: len(first.ran) + len(second.ran) == 2)
        order = [who for who, message, _ in log.lines if message.startswith("started")]
        assert order == ["other", "holding"]
        assert "submitted (story 1): due at once, prioritized" in log.said("other")

    def test_prioritized_jobs_run_by_their_agents_priority_then_by_key(self, log, started) -> None:
        first, second = Holding(AgentPolicy(priority=1)), Other(AgentPolicy(priority=2))
        runner = runner_of(first, second, log=log)
        for agent, tag in ((first, "x"), (first, "w"), (second, "o")):
            agent.gate(tag).go.set()
        # the other agent's key is the smallest: its priority still comes after
        runner.submit(OtherJob(tag="o", order=0), prioritized=True)
        runner.submit(Job(tag="x", order=9), prioritized=True)
        runner.submit(Job(tag="w", order=2), prioritized=True)
        start(started, runner)
        wait_until(lambda: len(first.ran) + len(second.ran) == 3)
        assert first.ran == ["w", "x"]
        order = [who for who, message, _ in log.lines if message.startswith("started")]
        assert order == ["holding", "holding", "other"]

    def test_a_prioritized_job_never_stops_one_already_running(self, log, started) -> None:
        first, second = Holding(AgentPolicy(priority=2)), Other(AgentPolicy(priority=1))
        runner = start(started, runner_of(first, second, log=log))
        running = runner.submit(Job(tag="a"))
        assert first.gate("a").began.wait(PATIENCE)
        asked = runner.submit(OtherJob(tag="o"), prioritized=True)
        time.sleep(0.1)
        assert second.ran == [] and not running.done()
        first.gate("a").go.set()
        assert running.result(PATIENCE) == Result(tag="a")
        second.gate("o").go.set()
        assert asked.result(PATIENCE) == Result(tag="o")

    def test_a_job_replacing_a_prioritized_one_is_prioritized(self, log) -> None:
        runner = runner_of(Holding(), log=log)
        assert runner.submit(Job(tag="old"), prioritized=True).prioritized
        assert runner.submit(Job(tag="new")).prioritized
        assert not runner.submit(Job(story_id=2, tag="alone")).prioritized

    def test_a_deferred_job_waits_until_released(self, log, started) -> None:
        agent = Holding()
        agent.gate("a").go.set()
        runner = start(started, runner_of(agent, log=log))
        future = runner.submit(Job(tag="a"), deferred=True)
        assert "submitted (story 1): deferred" in log.said("holding")
        time.sleep(0.15)
        assert not agent.ran
        assert runner.release() == 1
        assert future.result(PATIENCE) == Result(tag="a")
        assert "released (story 1)" in log.said("holding")

    def test_release_makes_every_deferred_job_due_and_counts_them(self, log, started) -> None:
        agent = Holding()
        for tag in ("a", "b"):
            agent.gate(tag).go.set()
        runner = start(started, runner_of(agent, log=log))
        futures = [
            runner.submit(Job(tag="a", order=1), deferred=True),
            runner.submit(Job(story_id=2, tag="b"), deferred=True),
        ]
        assert runner.release() == 2
        assert [future.result(PATIENCE).tag for future in futures] == ["a", "b"]
        assert runner.release() == 0

    def test_release_naming_an_agent_makes_its_deferred_jobs_due_alone(self, log, started) -> None:
        agent, other = Holding(), Other()
        agent.gate("a").go.set()
        other.gate("b").go.set()
        runner = start(started, runner_of(agent, other, log=log))
        mine = runner.submit(Job(tag="a"), deferred=True)
        theirs = runner.submit(OtherJob(tag="b"), deferred=True)
        assert runner.release("other") == 1
        assert theirs.result(PATIENCE) == Result(tag="b")
        time.sleep(0.1)
        assert not mine.done() and agent.ran == []
        assert runner.release("other") == 0
        assert runner.release("holding") == 1
        assert mine.result(PATIENCE) == Result(tag="a")

    def test_a_submission_deferred_or_not_tells_whoever_releases_nothing(self, log) -> None:
        # whoever defers a job at its submission knows it already
        runner = runner_of(Holding(), log=log)
        told: list[str] = []
        runner.on_put_back = told.append
        runner.submit(Job(tag="a"))
        runner.submit(Job(story_id=2, tag="b"), deferred=True)
        assert told == []

    def test_drop_pending_drops_a_storys_waiting_jobs_and_counts_them(self, log) -> None:
        runner = runner_of(Holding(), Other(), log=log)
        mine = [runner.submit(Job(tag="a", order=1)), runner.submit(OtherJob(tag="b"))]
        theirs = runner.submit(Job(story_id=2, tag="c"))
        assert runner.drop_pending(1) == 2
        assert all(future.result(0).cancelled for future in mine)
        assert not theirs.done()
        assert runner.drop_pending(1) == 0

    def test_drop_story_drops_what_waits_and_stops_what_runs_for_the_story(
        self, log, started
    ) -> None:
        agent = Holding()
        agent.gate("c").go.set()
        runner = start(started, runner_of(agent, log=log))
        running = runner.submit(Job(tag="a", order=1))
        assert agent.gate("a").began.wait(PATIENCE)
        waiting = runner.submit(Job(tag="b", order=2))
        theirs = runner.submit(Job(story_id=2, tag="c"))
        assert runner.drop_story(1) == 2
        assert running.result(PATIENCE).cancelled and waiting.result(0).cancelled
        assert theirs.result(PATIENCE) == Result(tag="c")
        assert agent.ran == ["a", "c"]  # the stopped one never put back
        assert runner.drop_story(1) == 0

    def test_drop_story_leaves_another_storys_run_alone(self, log, started) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))
        running = runner.submit(Job(story_id=2, tag="a"))
        assert agent.gate("a").began.wait(PATIENCE)
        assert runner.drop_story(1) == 0
        agent.gate("a").go.set()
        assert running.result(PATIENCE) == Result(tag="a")

    def test_unfinished_answers_an_agents_futures_not_ended(self, log) -> None:
        runner = runner_of(Holding(), log=log)
        one, two = runner.submit(Job(tag="a")), runner.submit(Job(story_id=2, tag="b"))
        assert set(runner.unfinished("holding")) == {one, two}
        one.cancel()
        assert runner.unfinished("holding") == [two]


class TestCancel:
    def test_a_pending_job_is_dropped(self, log) -> None:
        runner = runner_of(Holding(), log=log)
        future = runner.submit(Job(tag="a"))
        assert future.cancel() is True
        assert future.result(0) == Result(tag="a", stopped=True)
        assert "cancelled (story 1)" in log.said("holding")

    def test_a_running_job_is_stopped_for_good(self, log, started) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))
        future = runner.submit(Job(tag="a"))
        assert agent.gate("a").began.wait(PATIENCE)
        assert future.cancel() is True
        assert future.result(PATIENCE) == Result(tag="a", stopped=True)
        assert agent.ran == ["a"]  # never put back

    def test_a_job_that_ended_cannot_be(self, log, started) -> None:
        agent = Holding()
        agent.gate("a").go.set()
        runner = start(started, runner_of(agent, log=log))
        future = runner.submit(Job(tag="a"))
        future.result(PATIENCE)
        assert future.cancel() is False


class TestGiveWay:
    def test_a_job_running_on_the_engine_stops_and_is_put_back(self, log, started) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))
        future = runner.submit(Job(tag="a"))
        assert agent.gate("a").began.wait(PATIENCE)
        with runner.give_way("omlx"):
            # stopped and waited for: the engine is the user's now
            assert agent.ran == ["a"]
            assert not future.done() and future.running()
            time.sleep(0.1)
            assert agent.ran == ["a"]  # and nothing starts there meanwhile
        assert "preempted (story 1): a user call" in log.said("holding")
        assert any(line.startswith("put back (story 1)") for line in log.said("holding"))
        wait_until(lambda: agent.ran == ["a", "a"])
        agent.gate("a").go.set()
        assert future.result(PATIENCE) == Result(tag="a")

    def test_a_job_whose_agent_is_not_resumable_ends_cancelled(self, log, started) -> None:
        agent = Holding(AgentPolicy(priority=1, resumable=False))
        runner = start(started, runner_of(agent, log=log))
        future = runner.submit(Job(tag="a"))
        assert agent.gate("a").began.wait(PATIENCE)
        with runner.give_way("omlx"):
            pass
        assert future.result(PATIENCE) == Result(tag="a", stopped=True)
        assert agent.ran == ["a"]

    def test_a_job_put_back_gives_way_to_a_newer_one_of_its_key(self, log, started) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))
        older = runner.submit(Job(tag="old"))
        assert agent.gate("old").began.wait(PATIENCE)
        with runner.give_way("omlx"):
            newer = runner.submit(Job(tag="new"))
        agent.gate("new").go.set()
        assert newer.result(PATIENCE) == Result(tag="new")
        assert older.result(PATIENCE).cancelled
        assert agent.ran == ["old", "new"]

    def test_a_job_on_another_engine_is_left_alone(self, log, started) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))
        future = runner.submit(Job(tag="a", provider="llamacpp"))
        assert agent.gate("a").began.wait(PATIENCE)
        with runner.give_way("omlx"):
            time.sleep(0.05)
            assert not future.done()
        agent.gate("a").go.set()
        assert future.result(PATIENCE) == Result(tag="a")
        assert agent.ran == ["a"]

    def test_a_hosted_models_job_is_left_alone(self, log, started) -> None:
        hosted = Registry({"openrouter": ProviderConfig(name="openrouter", url="http://x")})
        agent = Holding()
        runner = start(started, runner_of(agent, log=log, registry=hosted))
        future = runner.submit(Job(tag="a", provider="openrouter"))
        assert agent.gate("a").began.wait(PATIENCE)
        with runner.give_way("openrouter"):
            time.sleep(0.05)
        agent.gate("a").go.set()
        assert future.result(PATIENCE) == Result(tag="a")
        assert agent.ran == ["a"]

    def test_a_job_pending_for_the_engine_starts_once_the_call_ends(self, log, started) -> None:
        agent = Holding()
        agent.gate("a").go.set()
        runner = start(started, runner_of(agent, log=log))
        with runner.give_way("omlx"):
            future = runner.submit(Job(tag="a"))
            time.sleep(0.1)
            assert not agent.ran
        assert future.result(PATIENCE) == Result(tag="a")

    def test_a_job_cancelled_before_the_call_is_never_put_back(self, log, started) -> None:
        agent = Holding()  # resumable: only the cancel keeps it from coming back
        runner = start(started, runner_of(agent, log=log))
        future = runner.submit(Job(tag="a"))
        assert agent.gate("a").began.wait(PATIENCE)
        future.cancel()
        with runner.give_way("omlx"):
            pass
        assert future.result(PATIENCE).cancelled
        time.sleep(0.1)
        assert agent.ran == ["a"]
        assert not any(line.startswith("put back") for line in log.said("holding"))

    def test_a_deferred_job_put_back_is_deferred_again_and_says_so(self, log, started) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))
        told: list[str] = []
        runner.on_put_back = told.append
        future = runner.submit(Job(tag="a"), deferred=True)
        runner.release()
        assert agent.gate("a").began.wait(PATIENCE)
        with runner.give_way("omlx"):
            pass
        time.sleep(0.15)
        assert agent.ran == ["a"]  # deferred again, until the next release
        assert told == ["holding"]
        agent.gate("a").go.set()
        runner.release()
        assert future.result(PATIENCE) == Result(tag="a")
        assert agent.ran == ["a", "a"]

    def test_a_prioritized_job_is_put_back_prioritized(self, log, started) -> None:
        first, second = Holding(AgentPolicy(priority=2)), Other(AgentPolicy(priority=1))
        runner = start(started, runner_of(first, second, log=log))
        future = runner.submit(Job(tag="a"), prioritized=True)
        assert first.gate("a").began.wait(PATIENCE)
        with runner.give_way("omlx"):
            # the other agent's own job, waiting meanwhile, comes after it
            runner.submit(OtherJob(tag="o"))
        wait_until(lambda: first.ran == ["a", "a"])
        assert future.prioritized and second.ran == []
        first.gate("a").go.set()
        second.gate("o").go.set()
        assert future.result(PATIENCE) == Result(tag="a")

    def test_a_job_due_at_once_is_put_back_due_at_once(self, log, started) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))
        told: list[str] = []
        runner.on_put_back = told.append
        future = runner.submit(Job(tag="a"))
        assert agent.gate("a").began.wait(PATIENCE)
        with runner.give_way("omlx"):
            agent.gate("a").go.set()
        assert future.result(PATIENCE) == Result(tag="a")
        assert agent.ran == ["a", "a"]
        assert told == []  # nothing waits to be released

    def test_whoever_releases_failing_to_hear_of_a_put_back_stops_nothing(
        self, log, started
    ) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))

        def deaf(name: str) -> None:
            raise RuntimeError("not listening")

        runner.on_put_back = deaf
        future = runner.submit(Job(tag="a"), deferred=True)
        runner.release()
        assert agent.gate("a").began.wait(PATIENCE)
        with runner.give_way("omlx"):
            pass
        agent.gate("a").go.set()
        wait_until(lambda: any(line.startswith("put back") for line in log.said("holding")))
        runner.release()
        assert future.result(PATIENCE) == Result(tag="a")

    def test_a_job_put_back_can_be_cancelled_before_it_runs_again(self, log, started) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))
        future = runner.submit(Job(tag="a"))
        assert agent.gate("a").began.wait(PATIENCE)
        with runner.give_way("omlx"):
            assert future.cancel() is True
        assert future.result(PATIENCE).cancelled
        time.sleep(0.1)
        assert agent.ran == ["a"]

    def test_the_engine_is_held_until_the_last_call_on_it_ends(self, log, started) -> None:
        agent = Holding()
        agent.gate("a").go.set()
        runner = start(started, runner_of(agent, log=log))
        with runner.give_way("omlx"):
            with runner.give_way("omlx"):
                pass
            future = runner.submit(Job(tag="a"))
            time.sleep(0.1)
            assert agent.ran == []  # the outer call still holds it
        assert future.result(PATIENCE) == Result(tag="a")

    def test_the_call_stops_waiting_once_nobody_waits_for_it(self, log, started) -> None:
        agent = Stubborn()
        runner = start(started, runner_of(agent, log=log))
        future = runner.submit(Job(tag="a"))
        assert agent.gate("a").began.wait(PATIENCE)
        with runner.give_way("omlx", on_idle=lambda: False):
            assert not future.done()  # still reading its prompt
        agent.gate("a").go.set()
        assert future.result(PATIENCE) == Result(tag="a")
        assert agent.ran == ["a", "a"]

    def test_a_newer_job_waiting_keeps_what_its_agent_keeps_of_the_one_stopped(
        self, log, started
    ) -> None:
        agent = Stubborn()
        runner = start(started, runner_of(agent, log=log))
        older = runner.submit(Job(tag="old"))
        assert agent.gate("old").began.wait(PATIENCE)
        with runner.give_way("omlx", on_idle=lambda: False):
            newer = runner.submit(Job(tag="new"))
            agent.gate("old").go.set()
            assert older.result(PATIENCE).cancelled
        agent.gate("old+new").go.set()
        assert newer.result(PATIENCE) == Result(tag="old+new")
        assert agent.ran == ["old", "old+new"]


class TestStatuses:
    def test_an_agent_is_idle_running_with_its_line_then_idle(self, log, started) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))
        assert runner.statuses() == {"holding": AgentStatus(AgentState.IDLE, "")}
        future = runner.submit(Job(tag="a"))
        assert agent.gate("a").began.wait(PATIENCE)
        wait_until(lambda: runner.statuses()["holding"].message == "working on a")
        assert runner.statuses()["holding"].state is AgentState.RUNNING
        agent.gate("a").go.set()
        future.result(PATIENCE)
        wait_until(lambda: runner.statuses()["holding"] == AgentStatus(AgentState.IDLE, ""))

    def test_the_last_line_is_held_on_screen_for_its_dwell(self, log, started) -> None:
        agent = Holding()
        agent.gate("a").go.set()
        runner = AgentRunner(
            lambda: _Store(),  # type: ignore[arg-type,return-value]
            Registry({}),
            log,  # type: ignore[arg-type]
            (agent,),
            min_dwell=0.5,
        )
        start(started, runner)
        runner.submit(Job(tag="a")).result(PATIENCE)
        assert runner.statuses()["holding"] == AgentStatus(AgentState.IDLE, "working on a")
        wait_until(lambda: runner.statuses()["holding"].message == "")

    def test_a_crash_is_the_agents_error_a_failed_result_and_a_traceback(
        self, log, started
    ) -> None:
        errors = Errors()
        agent = Holding(crash=True)
        runner = start(started, runner_of(agent, log=log, errors=errors))
        result = runner.submit(Job(tag="a")).result(PATIENCE)
        assert result == Result(tag="a", broke=True, error="RuntimeError")
        wait_until(lambda: runner.statuses()["holding"].state is AgentState.ERROR)
        assert runner.statuses()["holding"].message == "holding failed (RuntimeError)"
        crashed = [line for line in log.lines if line[1].startswith("crashed")]
        assert crashed == [("holding", "crashed (story 1): RuntimeError", LogLevel.ERROR)]
        assert [context for context, _ in errors.filed] == ["holding (story 1)"]
        assert isinstance(errors.filed[0][1], RuntimeError)
        # held until its next run starts
        agent.crash = False
        agent.gate("b").go.set()
        runner.submit(Job(tag="b")).result(PATIENCE)
        assert runner.statuses()["holding"].state is AgentState.IDLE

    def test_running_story_id_is_the_story_of_the_run_in_flight(self, log, started) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))
        assert runner.running_story_id("holding") is None
        future = runner.submit(Job(story_id=7, tag="a"))
        assert agent.gate("a").began.wait(PATIENCE)
        assert runner.running_story_id("holding") == 7
        assert runner.running_story_id("other") is None
        agent.gate("a").go.set()
        future.result(PATIENCE)
        assert runner.running_story_id("holding") is None

    def test_a_repaint_is_asked_for_as_an_agent_moves(self, log, started) -> None:
        agent = Holding()
        agent.gate("a").go.set()
        runner = runner_of(agent, log=log)
        repaints: list[int] = []
        runner.on_status = lambda: repaints.append(1)
        start(started, runner)
        runner.submit(Job(tag="a")).result(PATIENCE)
        assert repaints


class TestLog:
    def test_a_line_under_any_source_is_written_as_it_is(self, log) -> None:
        runner = runner_of(Holding(), log=log)
        runner.note("orchestrator", "submits holding (story 1): a test")
        assert log.lines == [("orchestrator", "submits holding (story 1): a test", LogLevel.INFO)]

    def test_an_end_takes_its_results_level(self, log, started) -> None:
        agent = Holding(crash=False)
        runner = start(started, runner_of(agent, log=log))
        future = runner.submit(Job(tag="a"))
        assert agent.gate("a").began.wait(PATIENCE)
        future.cancel()
        future.result(PATIENCE)
        ends = [line for line in log.lines if line[1].startswith("finished")]
        assert ends == [("holding", ends[0][1], LogLevel.INFO)]


class TestShutdown:
    def test_it_drops_what_waits_and_stops_what_runs(self, log, started) -> None:
        agent = Holding()
        runner = start(started, runner_of(agent, log=log))
        running = runner.submit(Job(tag="a"))
        assert agent.gate("a").began.wait(PATIENCE)
        waiting = runner.submit(Job(story_id=2, tag="b"), deferred=True)
        runner.shutdown()
        assert waiting.result(PATIENCE).cancelled
        assert running.result(PATIENCE).cancelled

    def test_a_job_submitted_after_it_is_dropped_at_once(self, log) -> None:
        runner = runner_of(Holding(), log=log)
        runner.shutdown()
        assert runner.submit(Job(tag="a")).result(0).cancelled


class _Store:
    def close(self) -> None:
        pass


def start(started: list[AgentRunner], runner: AgentRunner) -> AgentRunner:
    started.append(runner)
    runner.start()
    return runner


def wait_until(condition: Callable[[], bool], timeout: float = PATIENCE) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "the runner never got there"
        time.sleep(0.01)
