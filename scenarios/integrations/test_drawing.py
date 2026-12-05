"""The drawing hub (`integrations.DrawingHub`) against a ComfyUI on this
machine — at either port it listens on locally — skipping where none
answers: a shipped workflow's preset draws a picture of the shape asked,
at its exact size, a reference sent along, its progress told; and a
drawing stopped midway is stopped, ComfyUI told."""

import struct
import threading
from pathlib import Path

import httpx
import pytest

from otaku.integrations import (
    DrawingAspect,
    DrawingHub,
    DrawingProgress,
    DrawingReference,
    DrawingRequest,
    DrawingStoppedError,
)

pytestmark = [pytest.mark.live, pytest.mark.integration]

LOCAL = ("http://127.0.0.1:8188", "http://127.0.0.1:8000")
CARD = (Path(__file__).resolve().parent.parent / "fixtures" / "seraphina.png").read_bytes()


@pytest.fixture
def drawing() -> DrawingHub:
    """The drawing hub as first run founds it — the shipped workflows,
    ComfyUI looked for locally — where a ComfyUI answers."""
    if not any(_answers(url) for url in LOCAL):
        pytest.skip("no ComfyUI answers on this machine")
    return DrawingHub(DrawingHub.default_section())


class TestComfyUI:
    def test_the_shipped_workflow_draws_the_shape_asked_with_a_reference(
        self, drawing: DrawingHub
    ) -> None:
        told: list[DrawingProgress] = []
        request = DrawingRequest(
            positive_prompt="A woman with silver hair in a green cloak, standing in a forest.",
            aspect=DrawingAspect.PORTRAIT,
            seed=7,
            references=(DrawingReference(CARD, "image/png"),),
        )
        result = drawing.draw(
            "comfyui/klein", request, cancelled=threading.Event(), on_progress=told.append
        )
        assert result.media_type == "image/png" and result.references == 1
        size = struct.unpack(">II", result.data[16:24])  # the PNG's header
        assert size == (864, 1152)  # a portrait, 3:4
        assert told and told[-1].step == told[-1].total > 0

    def test_a_drawing_stopped_midway_is_stopped(self, drawing: DrawingHub) -> None:
        cancelled = threading.Event()

        def stop_at_the_first_step(progress: DrawingProgress) -> None:
            if progress.total:
                cancelled.set()

        with pytest.raises(DrawingStoppedError):
            drawing.draw(
                "comfyui/klein",
                DrawingRequest(positive_prompt="A lighthouse at dusk.", seed=8),
                cancelled=cancelled,
                on_progress=stop_at_the_first_step,
            )


def _answers(url: str) -> bool:
    try:
        return httpx.get(f"{url}/system_stats", timeout=2.0).is_success
    except httpx.HTTPError:
        return False
