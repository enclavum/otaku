"""A supervisor job and how its run ended, tested from their contracts.

One call per story and message the state will stand at: a call asked
again with the author's answers replaces the one waiting for the same
message, and a story's calls run in its messages' order (`key`). A run that
failed — the call errored or its answer did not parse — found no room,
or found its model not loaded counts as failed, the last two handled
(the next may run) and so logged as a warning, a failure as an error,
the rest as the normal course; a run that gave way is cancelled; and its
summary is its status and whether it asked the author a question, never
the error, which may be the engine's own words."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from otaku.agents.completion import AgentContextMode
from otaku.agents.supervisor.job import (
    SupervisorClarification,
    SupervisorJob,
    SupervisorResult,
    SupervisorStatus,
)
from otaku.agents.supervisor.state import StoryStateConfig
from otaku.logging import LogLevel


class TestSupervisorJobKey:
    def test_a_call_asked_again_with_answers_has_the_same_key(self) -> None:
        job = _job(story=3, message=9)
        answered = replace(
            job, clarifications=(SupervisorClarification(question="Who?", answer="Bren."),)
        )
        assert answered.key == job.key

    def test_another_message_or_story_has_another_key(self) -> None:
        assert _job(3, 9).key != _job(3, 11).key
        assert _job(3, 9).key != _job(4, 9).key

    def test_a_storys_calls_order_by_their_messages(self) -> None:
        keys = [_job(3, message).key for message in (11, 4, 9)]
        assert sorted(keys) == [_job(3, 4).key, _job(3, 9).key, _job(3, 11).key]

    def test_the_premise_is_empty_unless_given(self) -> None:
        assert _job(3, 9).premise == ""


class TestSupervisorResult:
    @pytest.mark.parametrize(
        ("status", "failed", "level"),
        [
            (SupervisorStatus.DONE, False, LogLevel.INFO),
            (SupervisorStatus.NOTHING_PLAYED, False, LogLevel.INFO),
            (SupervisorStatus.CANCELLED, False, LogLevel.INFO),
            (SupervisorStatus.FAILED, True, LogLevel.ERROR),
            (SupervisorStatus.NO_ROOM, True, LogLevel.WARNING),
            (SupervisorStatus.NOT_LOADED, True, LogLevel.WARNING),
            (SupervisorStatus.NOT_FOUND, True, LogLevel.WARNING),
        ],
    )
    def test_what_counts_as_failed_and_how_it_is_logged(
        self, status: SupervisorStatus, failed: bool, level: LogLevel
    ) -> None:
        result = SupervisorResult(status)
        assert (result.failed, result.level) == (failed, level)

    def test_only_a_run_that_gave_way_is_cancelled(self) -> None:
        assert [status for status in SupervisorStatus if SupervisorResult(status).cancelled] == [
            SupervisorStatus.CANCELLED
        ]

    def test_the_summary_says_a_question_was_asked_never_the_error(self) -> None:
        asked = SupervisorResult(SupervisorStatus.DONE, "Who holds the key?")
        quiet = SupervisorResult(SupervisorStatus.DONE)
        assert asked.summary != quiet.summary and "Who holds the key?" not in asked.summary
        broke = SupervisorResult(SupervisorStatus.FAILED, error="engine said: rate limited")
        assert "rate limited" not in broke.summary


def _job(story: int, message: int) -> SupervisorJob:
    """A review of `story` standing at `message`, its chain ending there."""
    rows = [SimpleNamespace(id=at) for at in range(1, message + 1)]
    return SupervisorJob(
        provider="generic",
        model="m",
        thinking_level=None,
        story_id=story,
        messages=rows,  # type: ignore[arg-type]
        mode=AgentContextMode.SHORT,
        full_template="",
        short_template="",
        past_prompt=None,
        context_in_force=None,
        config=StoryStateConfig(),
    )
