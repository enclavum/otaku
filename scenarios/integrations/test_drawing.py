"""The drawing providers against the real engines, each skipped where it
is not there: a ComfyUI on this machine, at either port it listens on
locally — a workflow saved in it for the test, Klein in the API format,
draws a picture of the shape asked, at its exact size, a reference sent
along, its progress told, and a drawing stopped midway is stopped,
ComfyUI told; a Stable Diffusion WebUI server at its port — a checkpoint
it lists draws the shape asked, its progress told, and a drawing stopped
midway is stopped; the same server's OpenAI-compatible images API, where
it has one, drawing the size asked; and OpenRouter, with
OPENROUTER_API_KEY set — Nano Banana draws the shape asked with a
reference."""

import json
import os
import struct
import threading
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest

from otaku.providers import (
    Drawing,
    DrawingAspect,
    DrawingProgress,
    DrawingReference,
    DrawingRequest,
    DrawingStoppedError,
    ProviderConfig,
)
from otaku.providers.clients.comfyui import ComfyUIClient
from otaku.providers.clients.generic import GenericClient
from otaku.providers.clients.openrouter import OpenRouterClient
from otaku.providers.clients.sdwebui import SDWebUIClient

pytestmark = [pytest.mark.live, pytest.mark.integration]

LOCAL = ("http://127.0.0.1:8188", "http://127.0.0.1:8000")
SDWEBUI = "http://127.0.0.1:7860"
NANO_BANANA = "google/gemini-2.5-flash-image"
FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
CARD = (FIXTURES / "seraphina.png").read_bytes()
# The workflow saved in ComfyUI for the test, and taken out after it.
WORKFLOW = "otaku-scenario-klein.json"


@pytest.fixture
def comfyui() -> Iterator[Drawing]:
    """ComfyUI's drawing half as first run founds it — looked for locally —
    where a ComfyUI answers, Klein saved in it while the test runs."""
    url = next((each for each in LOCAL if _answers(f"{each}/system_stats")), None)
    if url is None:
        pytest.skip("no ComfyUI answers on this machine")
    saved = f"{url}/userdata/{quote(f'workflows/{WORKFLOW}', safe='')}"
    klein = json.loads((FIXTURES / "comfyui" / "klein.json").read_text(encoding="utf-8"))
    httpx.post(f"{saved}?overwrite=true", json=klein, timeout=10.0).raise_for_status()
    try:
        drawing = ComfyUIClient(ComfyUIClient.autoconfigure()).drawing
        assert drawing is not None
        yield drawing
    finally:
        httpx.delete(saved, timeout=10.0)


@pytest.fixture
def sdwebui() -> tuple[Drawing, str]:
    """SD WebUI's drawing half at its port, and the first checkpoint the
    server lists — where a WebUI server answers there."""
    if not _answers(f"{SDWEBUI}/sdapi/v1/options"):
        pytest.skip(f"no Stable Diffusion WebUI server answers at {SDWEBUI}")
    client = SDWebUIClient(ProviderConfig(name="sdwebui", url=SDWEBUI))
    assert client.drawing is not None
    return client.drawing, client.models.list()[0].name


@pytest.fixture
def openai_compatible() -> tuple[Drawing, str]:
    """The generic provider's drawing half at the WebUI server's port, and
    the first model the server lists — where the server has the API."""
    try:
        listed = httpx.get(f"{SDWEBUI}/v1/models", timeout=2.0).json()["data"][0]["id"]
    except (httpx.HTTPError, ValueError, LookupError, TypeError):
        pytest.skip(f"no OpenAI-compatible images API answers at {SDWEBUI}")
    drawing = GenericClient(ProviderConfig(name="generic", url=f"{SDWEBUI}/v1")).drawing
    assert drawing is not None
    return drawing, listed


@pytest.fixture
def openrouter() -> Drawing:
    """OpenRouter's drawing half on OPENROUTER_API_KEY, where it is set."""
    if not os.environ.get("OPENROUTER_API_KEY", ""):
        pytest.skip("OPENROUTER_API_KEY is not set")
    drawing = OpenRouterClient(OpenRouterClient.autoconfigure()).drawing
    assert drawing is not None
    return drawing


class TestComfyUI:
    def test_a_saved_workflow_draws_the_shape_asked_with_a_reference(
        self, comfyui: Drawing
    ) -> None:
        told: list[DrawingProgress] = []
        request = DrawingRequest(
            positive_prompt="A woman with silver hair in a green cloak, standing in a forest.",
            aspect=DrawingAspect.PORTRAIT,
            seed=7,
            references=(DrawingReference(CARD, "image/png"),),
        )
        result = comfyui.draw(
            WORKFLOW, request, cancelled=threading.Event(), on_progress=told.append
        )
        assert result.media_type == "image/png" and result.references == 1
        assert _size_of(result.data) == (864, 1152)  # a portrait, 3:4
        assert told and told[-1].step == told[-1].total > 0

    def test_a_drawing_stopped_midway_is_stopped(self, comfyui: Drawing) -> None:
        with pytest.raises(DrawingStoppedError):
            _stop_at_the_first_step(comfyui, WORKFLOW)


class TestSDWebUI:
    def test_a_listed_checkpoint_draws_the_shape_asked_its_progress_told(
        self, sdwebui: tuple[Drawing, str]
    ) -> None:
        drawing, checkpoint = sdwebui
        told: list[DrawingProgress] = []
        request = DrawingRequest(
            positive_prompt="A lighthouse on a cliff at dusk.",
            negative_prompt="people",
            aspect=DrawingAspect.LANDSCAPE,
            seed=7,
        )
        result = drawing.draw(
            checkpoint, request, cancelled=threading.Event(), on_progress=told.append
        )
        assert result.media_type == "image/png"
        assert _size_of(result.data) == (1280, 720)  # a landscape, 16:9
        assert told and told[-1].total > 0

    def test_a_drawing_stopped_midway_is_stopped(self, sdwebui: tuple[Drawing, str]) -> None:
        drawing, checkpoint = sdwebui
        with pytest.raises(DrawingStoppedError):
            _stop_at_the_first_step(drawing, checkpoint)


class TestOpenAICompatible:
    def test_a_listed_model_draws_the_size_asked(
        self, openai_compatible: tuple[Drawing, str]
    ) -> None:
        drawing, model = openai_compatible
        request = DrawingRequest(positive_prompt="A red apple on a table.")
        result = drawing.draw(model, request, cancelled=threading.Event(), on_progress=print)
        assert result.media_type == "image/png"
        assert _size_of(result.data) == (1024, 1024)  # a square


class TestOpenRouter:
    def test_nano_banana_draws_the_shape_asked_with_a_reference(self, openrouter: Drawing) -> None:
        request = DrawingRequest(
            positive_prompt="The woman in the picture, reading a book by a window.",
            aspect=DrawingAspect.LANDSCAPE,
            seed=7,
            references=(DrawingReference(CARD, "image/png"),),
        )
        result = openrouter.draw(
            NANO_BANANA, request, cancelled=threading.Event(), on_progress=print
        )
        assert result.media_type.startswith("image/") and result.references == 1
        width, height = _size_of(result.data)
        assert width > height  # a landscape, at the model's own size


def _answers(url: str) -> bool:
    try:
        return httpx.get(url, timeout=2.0).is_success
    except httpx.HTTPError:
        return False


def _size_of(picture: bytes) -> tuple[int, int]:
    """A PNG's width and height, from its header."""
    width, height = struct.unpack(">II", picture[16:24])
    return width, height


def _stop_at_the_first_step(drawing: Drawing, model: str) -> None:
    """Draw with `model`, stopped as soon as the engine tells a step."""
    cancelled = threading.Event()

    def stop_at_the_first_step(progress: DrawingProgress) -> None:
        if progress.total:
            cancelled.set()

    drawing.draw(
        model,
        DrawingRequest(positive_prompt="A lighthouse at dusk.", seed=8),
        cancelled=cancelled,
        on_progress=stop_at_the_first_step,
    )
