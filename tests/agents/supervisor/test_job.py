"""How a supervisor run ended, tested from its contract: a run that
failed — the call errored or its answer did not parse — found no room,
or found its model not loaded counts as failed, the last two handled
(the next may run) and so logged as a warning, a failure as an error,
the rest as the normal course; a run that gave way is cancelled; and its
summary is its status and whether it asked the author a question, never
the error, which may be the engine's own words."""

import pytest

from otaku.agents.supervisor.job import SupervisorResult, SupervisorStatus
from otaku.logging import LogLevel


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
