"""One drawing run, tested from its contract: the picture the job asks
for, drawn by its client's drawing half with the model it names and the
request it carries — where the prompt is written for the pictures sent,
what the model takes asked first, and the request sent with as many as
it takes, its prompt written for those — the job's progress told as the
half gives it; cancelled where the job was stopped — the run's stop
handed to the half — and failed, with the provider's reason, where it
could not draw. The half is a stand-in: nothing is drawn."""

import threading
from collections.abc import Sequence
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import cast

from otaku.agents.illustrator.job import (
    IllustratorDrawJob,
    IllustratorResult,
    IllustratorStatus,
    IllustratorSubject,
)
from otaku.agents.illustrator.run import IllustratorDrawRun
from otaku.providers import (
    DrawingModelInfo,
    DrawingProgress,
    DrawingReference,
    DrawingRequest,
    DrawingResult,
    DrawingStoppedError,
    ProviderClient,
    ProviderError,
)

REQUEST = DrawingRequest(positive_prompt="Mara on the stairs.", seed=7)
PICTURE = DrawingResult(data=b"png", media_type="image/png", references=1)
MARA, IVO = DrawingReference(b"mara", "image/png"), DrawingReference(b"ivo", "image/png")


class TestDrawRun:
    def test_the_model_named_draws_the_request_carried(self) -> None:
        half = Half()
        result = IllustratorDrawRun(job_of(half)).run()
        assert result == IllustratorResult(
            IllustratorStatus.DRAWN, drawing_result=PICTURE, drawing_request=REQUEST
        )
        assert half.asked == [("klein.json", REQUEST)]
        assert half.described == []  # nothing to write for the pictures sent

    def test_a_prompt_written_for_the_pictures_is_written_for_those_the_model_takes(
        self,
    ) -> None:
        half = Half(references=1)
        request = DrawingRequest(positive_prompt="unwritten", references=(MARA, IVO))
        job = job_of(half, request=request, compose=_compose, labels=("Mara", "Ivo"))
        result = IllustratorDrawRun(job).run()
        sent = DrawingRequest(positive_prompt="Mara on the stairs. [1: Mara]", references=(MARA,))
        assert half.described == ["klein.json"]
        assert half.asked == [("klein.json", sent)]
        assert result.drawing_request == sent

    def test_the_jobs_progress_is_told_as_the_half_gives_it(self) -> None:
        steps = [DrawingProgress(1, 4), DrawingProgress(2, 4, preview=b"jpeg")]
        told: list[DrawingProgress] = []
        IllustratorDrawRun(job_of(Half(progress=steps), on_progress=told.append)).run()
        assert told == steps

    def test_the_runs_stop_is_the_halfs(self) -> None:
        half = Half()
        cancel = threading.Event()
        IllustratorDrawRun(job_of(half), cancel=cancel).run()
        assert half.cancelled is cancel

    def test_a_drawing_stopped_is_cancelled_never_failed(self) -> None:
        result = IllustratorDrawRun(job_of(Half(raises=DrawingStoppedError()))).run()
        assert result.status is IllustratorStatus.CANCELLED
        assert not result.failed

    def test_a_provider_that_could_not_draw_fails_the_run_with_its_reason(self) -> None:
        refused = ProviderError("ComfyUI refused the workflow")
        result = IllustratorDrawRun(job_of(Half(raises=refused))).run()
        assert result.status is IllustratorStatus.FAILED
        assert result.error == "ComfyUI refused the workflow"

    def test_a_reason_the_provider_left_unsaid_is_its_kind(self) -> None:
        result = IllustratorDrawRun(job_of(Half(raises=ProviderError()))).run()
        assert result.error == "ProviderError"

    def test_what_the_model_takes_asked_and_refused_fails_the_run_too(self) -> None:
        half = Half(describe_raises=ProviderError("ComfyUI has no saved workflow 'klein'."))
        job = job_of(half, compose=_compose, labels=("Mara",))
        result = IllustratorDrawRun(job).run()
        assert result.status is IllustratorStatus.FAILED
        assert half.asked == []


@dataclass
class Half:
    """The client's drawing half as the run asks it: what a model takes
    answered with `references` — or `describe_raises` raised — each model
    and request drawn recorded, `progress` told, then `raises` raised or the
    picture handed back."""

    references: int = 4
    describe_raises: Exception | None = None
    progress: list[DrawingProgress] = field(default_factory=list)
    raises: Exception | None = None
    described: list[str] = field(default_factory=list)
    asked: list[tuple[str, DrawingRequest]] = field(default_factory=list)
    cancelled: threading.Event | None = None

    def describe(self, name: str) -> DrawingModelInfo:
        self.described.append(name)
        if self.describe_raises is not None:
            raise self.describe_raises
        return DrawingModelInfo(name, name, self.references, True, True, True)

    def draw(
        self,
        name: str,
        request: DrawingRequest,
        *,
        cancelled: threading.Event,
        on_progress: object,
    ) -> DrawingResult:
        self.asked.append((name, request))
        self.cancelled = cancelled
        for step in self.progress:
            on_progress(step)  # type: ignore[operator]
        if self.raises is not None:
            raise self.raises
        return PICTURE


def job_of(
    half: Half,
    *,
    request: DrawingRequest = REQUEST,
    compose: object = None,
    labels: tuple[str, ...] = (),
    on_progress: object = None,
) -> IllustratorDrawJob:
    """A drawing with ComfyUI's model "klein.json", by a client whose
    drawing half is `half`, its progress told to `on_progress`."""
    client = SimpleNamespace(drawing=half, config=SimpleNamespace(name="comfyui"))
    return IllustratorDrawJob(
        story_id=3,
        provider="",
        model="",
        subject=IllustratorSubject(message_id=9),
        drawing_client=cast(ProviderClient, client),
        drawing_model="klein.json",
        drawing_request=request,
        reference_files=tuple(f"crd-{label}.png" for label in labels),
        reference_labels=labels,
        compose_prompt=compose,  # type: ignore[arg-type]
        prompt_response={},
        on_progress=on_progress or (lambda progress: None),  # type: ignore[arg-type]
    )


def _compose(labels: Sequence[str]) -> str:
    """The positive prompt written for the pictures sent, by their labels."""
    named = " ".join(f"[{n}: {label}]" for n, label in enumerate(labels, start=1))
    return f"Mara on the stairs. {named}".strip()
