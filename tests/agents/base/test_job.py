"""Any agent's job to the runner, tested from the module's contract.

`AgentJobResult` is how a job ended, read alike for every agent: its
error, whether it failed or was stopped, and the level the agents log
gives its end — ERROR where it failed, INFO otherwise. `AgentJobFuture`
is a job's future: its `cancel` is the runner's (it stops a running job
too), it says whether its job runs prioritized, a done callback that
raises is ignored, and every future ends with a result. `status_of`
reads a job as it stands: running until it ends — a pending one
included — then cancelled, failed or done, with the report the reader
composes from its result.
"""

from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any

from otaku.agents.base.job import (
    AgentJob,
    AgentJobFuture,
    AgentJobResult,
    AgentJobState,
    AgentJobStatus,
    status_of,
)
from otaku.logging import LogLevel


@dataclass(frozen=True, kw_only=True)
class Job(AgentJob):
    story_id: int = 3
    provider: str = "omlx"
    model: str = "m"

    @property
    def key(self) -> tuple[int]:
        return (self.story_id,)

    @property
    def label(self) -> str:
        return f"story {self.story_id}"


@dataclass(frozen=True)
class Result(AgentJobResult):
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
        return "ended"


class TestResult:
    def test_a_result_has_no_error_unless_it_says_one(self) -> None:
        assert Result().error == ""
        assert Result(broke=True, error="the engine refused").error == "the engine refused"

    def test_the_level_is_error_where_the_job_failed_and_info_otherwise(self) -> None:
        assert Result(broke=True).level is LogLevel.ERROR
        assert Result().level is LogLevel.INFO
        assert Result(stopped=True).level is LogLevel.INFO


class TestFuture:
    def test_the_future_carries_its_job(self) -> None:
        job = Job()
        assert future(job).job is job

    def test_cancel_is_the_runners_and_answers_what_it_says(self) -> None:
        asked: list[AgentJobFuture] = []

        def cancel(of: AgentJobFuture) -> bool:
            asked.append(of)
            return True

        made = AgentJobFuture(Job(), cancel=cancel)
        assert made.cancel() is True
        assert asked == [made]
        # a runner that had nothing to stop says so
        assert AgentJobFuture(Job(), cancel=lambda of: False).cancel() is False

    def test_a_job_runs_prioritized_only_where_its_future_says_so(self) -> None:
        assert future().prioritized is False
        made = AgentJobFuture(Job(), prioritized=True, cancel=lambda of: False)
        assert made.prioritized is True

    def test_a_done_callback_that_raises_is_ignored(self) -> None:
        made = future()
        called: list[str] = []

        def raising(_: Future[AgentJobResult]) -> None:
            called.append("raising")
            raise RuntimeError("a callback's own fault")

        made.add_done_callback(raising)
        made.add_done_callback(lambda _: called.append("after"))
        made.set_result(Result())  # nothing raised here
        assert called == ["raising", "after"]

    def test_a_callback_added_once_done_runs_at_once(self) -> None:
        made = future()
        made.set_result(Result())
        called: list[Any] = []
        made.add_done_callback(called.append)
        assert called == [made]


class TestStatusOf:
    def test_a_job_not_ended_is_running_with_no_report(self) -> None:
        pending = future()
        assert status_of(pending, report) == AgentJobStatus(AgentJobState.RUNNING, None)
        pending.set_running_or_notify_cancel()
        assert status_of(pending, report) == AgentJobStatus(AgentJobState.RUNNING, None)

    def test_an_ended_job_is_done_failed_or_cancelled_with_its_report(self) -> None:
        for result, state in (
            (Result(), AgentJobState.DONE),
            (Result(broke=True, error="no"), AgentJobState.FAILED),
            (Result(stopped=True), AgentJobState.CANCELLED),
        ):
            ended = future()
            ended.set_result(result)
            assert status_of(ended, report) == AgentJobStatus(state, "it ended"), state

    def test_a_job_stopped_as_it_failed_reads_as_cancelled(self) -> None:
        ended = future()
        ended.set_result(Result(stopped=True, broke=True))
        assert status_of(ended, report).state is AgentJobState.CANCELLED

    def test_the_states_are_the_words_the_wire_holds(self) -> None:
        assert {state.value for state in AgentJobState} == {
            "running",
            "done",
            "cancelled",
            "failed",
        }


def future(job: Job | None = None) -> AgentJobFuture:
    return AgentJobFuture(job or Job(), cancel=lambda of: False)


def report(result: Result) -> str:
    return "it ended"
