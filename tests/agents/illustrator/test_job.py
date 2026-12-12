"""The illustrator's jobs and how a run ended, tested from their contracts.

Both jobs are of one kind, one at a time per story: a newer one of the
story — a prompt job or a drawing — replaces the one waiting (`key`).
The prompt job pictures the newest of its messages; a drawing is of one
subject — a message, a character or a place — named in the agents log
by ids, never by a name, and asks no provider's engine. What a drawing
sent is kept as the illustration keeps it, its texts as sent and the
pictures it sent by file name (`describe_request`), and the shape it was
drawn in read back from it, wide where it names none (`read_request_aspect`).
A prompt job carries the shape its picture is to be drawn in. A run that failed, or a
prompt job that found no room or its model, counts as failed — the last
handled, so logged as a warning, a failure as an error — one stopped as
cancelled, and its summary is its status, never the error.
"""

from types import SimpleNamespace
from typing import Any, cast

import pytest

from otaku.agents.completion import AgentContextMode
from otaku.agents.illustrator.job import (
    IllustratorDrawJob,
    IllustratorPromptJob,
    IllustratorResult,
    IllustratorStatus,
    IllustratorSubject,
    read_request_aspect,
)
from otaku.logging import LogLevel
from otaku.providers import DrawingAspect, DrawingReference, DrawingRequest, ProviderClient


class TestKey:
    def test_a_storys_prompt_job_and_drawing_share_one_key(self) -> None:
        assert prompt_job(story=3, message=9).key == draw_job(story=3).key
        assert prompt_job(story=3, message=9).key == prompt_job(story=3, message=11).key

    def test_another_storys_has_another(self) -> None:
        assert prompt_job(story=3, message=9).key != prompt_job(story=4, message=9).key
        assert draw_job(story=3).key != draw_job(story=4).key


class TestPromptJob:
    def test_it_pictures_its_newest_message(self) -> None:
        assert prompt_job(story=3, message=9).message_id == 9

    def test_the_log_names_it_by_ids(self) -> None:
        assert prompt_job(story=3, message=9).label == "story 3, message 9"


class TestDrawJob:
    def test_it_asks_no_providers_engine(self) -> None:
        job = draw_job(story=3)
        assert (job.provider, job.model) == ("", "")

    def test_what_it_sends_is_kept_its_texts_as_sent_its_pictures_by_name(self) -> None:
        request = DrawingRequest(
            positive_prompt="Mara on the stairs. oil",
            negative_prompt="blurry",
            aspect=DrawingAspect.LANDSCAPE,
            seed=42,
            references=(DrawingReference(b"jpeg", "image/jpeg"),),
        )
        job = draw_job(story=3, request=request, files=("crd-0001-a.jpg", "crd-0002-b.jpg"))
        assert job.describe_request(request, 1) == {
            "positive_prompt": "Mara on the stairs. oil",
            "negative_prompt": "blurry",
            "aspect": "landscape",
            "seed": 42,
            "references": ["crd-0001-a.jpg"],
        }
        assert job.describe_request(request, 0)["references"] == []

    def test_the_shape_it_was_drawn_in_is_read_back_from_what_is_kept(self) -> None:
        for aspect in DrawingAspect:
            request = DrawingRequest(positive_prompt="Mara.", aspect=aspect)
            kept = draw_job(story=3, request=request).describe_request(request, 0)
            assert read_request_aspect(kept) is aspect

    def test_a_request_kept_naming_no_shape_reads_as_wide(self) -> None:
        assert read_request_aspect({}) is DrawingAspect.LANDSCAPE
        assert read_request_aspect({"aspect": "round"}) is DrawingAspect.LANDSCAPE


class TestSubject:
    @pytest.mark.parametrize(
        ("subject", "label"),
        [
            (IllustratorSubject(message_id=9), "message 9"),
            (IllustratorSubject(character_id=4), "character 4"),
            (IllustratorSubject(place_name="The Weir"), "a place"),
        ],
    )
    def test_the_log_names_it_by_ids_never_by_a_name(
        self, subject: IllustratorSubject, label: str
    ) -> None:
        assert subject.label == label
        assert "Weir" not in subject.label


class TestResult:
    @pytest.mark.parametrize(
        ("status", "failed", "level"),
        [
            (IllustratorStatus.WRITTEN, False, LogLevel.INFO),
            (IllustratorStatus.DRAWN, False, LogLevel.INFO),
            (IllustratorStatus.NOTHING_PLAYED, False, LogLevel.INFO),
            (IllustratorStatus.CANCELLED, False, LogLevel.INFO),
            (IllustratorStatus.FAILED, True, LogLevel.ERROR),
            (IllustratorStatus.NO_ROOM, True, LogLevel.WARNING),
            (IllustratorStatus.NOT_LOADED, True, LogLevel.WARNING),
            (IllustratorStatus.NOT_FOUND, True, LogLevel.WARNING),
        ],
    )
    def test_how_it_ended_and_how_the_log_tells_it(
        self, status: IllustratorStatus, failed: bool, level: LogLevel
    ) -> None:
        result = IllustratorResult(status)
        assert result.failed is failed
        assert result.level is level

    def test_only_a_stopped_run_is_cancelled(self) -> None:
        assert IllustratorResult(IllustratorStatus.CANCELLED).cancelled
        assert not IllustratorResult(IllustratorStatus.FAILED).cancelled

    def test_the_summary_is_the_status_never_the_error(self) -> None:
        result = IllustratorResult(IllustratorStatus.FAILED, error="the engine's own words")
        assert "engine's own words" not in result.summary
        assert result.summary == IllustratorResult(IllustratorStatus.FAILED).summary

    def test_a_result_says_how_its_story_was_read_none_for_a_drawing(self) -> None:
        read = IllustratorResult(IllustratorStatus.WRITTEN, mode=AgentContextMode.SHORT)
        assert read.mode is AgentContextMode.SHORT
        assert IllustratorResult(IllustratorStatus.DRAWN).mode is None


def prompt_job(*, story: int, message: int) -> IllustratorPromptJob:
    """A prompt job of `story` picturing `message`, its chain ending there."""
    rows = [SimpleNamespace(id=at) for at in range(1, message + 1)]
    return IllustratorPromptJob(
        provider="generic",
        model="m",
        thinking_level=None,
        story_id=story,
        messages=cast(Any, rows),
        mode=AgentContextMode.FULL,
        full_template="",
        short_template="",
        past_prompt=None,
        context_in_force=None,
        aspect=DrawingAspect.LANDSCAPE,
    )


def draw_job(
    *, story: int, request: DrawingRequest | None = None, files: tuple[str, ...] = ()
) -> IllustratorDrawJob:
    """A drawing of a message of `story`."""
    return IllustratorDrawJob(
        story_id=story,
        provider="",
        model="",
        subject=IllustratorSubject(message_id=9),
        drawing_client=cast(ProviderClient, None),
        drawing_model="klein.json",
        drawing_request=request or DrawingRequest(positive_prompt="Mara."),
        reference_files=files,
        prompt_response={},
        on_progress=lambda progress: None,
    )
