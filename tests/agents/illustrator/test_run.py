"""One drawing run, tested from its contract: the picture the job asks
for, drawn by the preset it names with the request it carries, the
job's progress told as the drawing hub gives it; cancelled where the job
was stopped — the run's stop handed to the hub — and failed, with the
hub's reason, where it could not draw. The hub is a stand-in: nothing is
drawn."""

import threading
from dataclasses import dataclass, field
from typing import cast

from otaku.agents.illustrator.job import (
    IllustratorDrawJob,
    IllustratorResult,
    IllustratorStatus,
    IllustratorSubject,
)
from otaku.agents.illustrator.run import IllustratorDrawRun
from otaku.integrations import (
    DrawingHub,
    DrawingProgress,
    DrawingRequest,
    DrawingResult,
    DrawingStoppedError,
    IntegrationError,
)

REQUEST = DrawingRequest(positive_prompt="Mara on the stairs.", seed=7)
PICTURE = DrawingResult(data=b"png", media_type="image/png", references=1)


class TestDrawRun:
    def test_the_preset_named_draws_the_request_carried(self) -> None:
        engine = Engine()
        result = IllustratorDrawRun(job_of(engine)).run()
        assert result == IllustratorResult(IllustratorStatus.DRAWN, drawing_result=PICTURE)
        assert engine.asked == [("comfyui/klein", REQUEST)]

    def test_the_jobs_progress_is_told_as_the_engine_gives_it(self) -> None:
        steps = [DrawingProgress(1, 4), DrawingProgress(2, 4, preview=b"jpeg")]
        told: list[DrawingProgress] = []
        IllustratorDrawRun(job_of(Engine(progress=steps), told.append)).run()
        assert told == steps

    def test_the_runs_stop_is_the_engines(self) -> None:
        engine = Engine()
        cancel = threading.Event()
        IllustratorDrawRun(job_of(engine), cancel=cancel).run()
        assert engine.cancelled is cancel

    def test_a_drawing_stopped_is_cancelled_never_failed(self) -> None:
        result = IllustratorDrawRun(job_of(Engine(raises=DrawingStoppedError()))).run()
        assert result.status is IllustratorStatus.CANCELLED
        assert not result.failed

    def test_an_engine_that_could_not_draw_fails_the_run_with_its_reason(self) -> None:
        refused = IntegrationError("ComfyUI refused the workflow")
        result = IllustratorDrawRun(job_of(Engine(raises=refused))).run()
        assert result.status is IllustratorStatus.FAILED
        assert result.error == "ComfyUI refused the workflow"

    def test_a_reason_the_engine_left_unsaid_is_its_kind(self) -> None:
        result = IllustratorDrawRun(job_of(Engine(raises=IntegrationError()))).run()
        assert result.error == "IntegrationError"


@dataclass
class Engine:
    """The drawing hub as the run asks it: each preset and request
    recorded, `progress` told, then `raises` raised or the picture handed
    back."""

    progress: list[DrawingProgress] = field(default_factory=list)
    raises: Exception | None = None
    asked: list[tuple[str, DrawingRequest]] = field(default_factory=list)
    cancelled: threading.Event | None = None

    def draw(
        self,
        preset: str,
        request: DrawingRequest,
        *,
        cancelled: threading.Event,
        on_progress: object,
    ) -> DrawingResult:
        self.asked.append((preset, request))
        self.cancelled = cancelled
        for step in self.progress:
            on_progress(step)  # type: ignore[operator]
        if self.raises is not None:
            raise self.raises
        return PICTURE


def job_of(engine: Engine, on_progress: object = None) -> IllustratorDrawJob:
    """A drawing by the preset "comfyui/klein" through `engine`, its
    progress told to `on_progress`."""
    return IllustratorDrawJob(
        story_id=3,
        provider="",
        model="",
        subject=IllustratorSubject(message_id=9),
        drawing_integration=cast(DrawingHub, engine),
        drawing_preset="comfyui/klein",
        drawing_request=REQUEST,
        prompt_response={},
        on_progress=on_progress or (lambda progress: None),  # type: ignore[arg-type]
    )
