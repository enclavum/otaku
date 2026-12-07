"""The drawing halves against a scripted engine, over real connections:
what each sends for a picture and what it reads back.

SD WebUI lists the checkpoints its server lists as drawing models — what
llama-swap serves where it stands in front — and draws one picture with
one POST naming the checkpoint, its prompts, size and seed, and the
pictures sent along as base64; its progress and the picture so far are
read while it runs, and a stop cuts it and interrupts the drawing.
OpenRouter says what a model takes off its drawing list — reference
pictures where it takes them, a seed where it does, its display name —
refuses to draw without a key, and sends the shape as a ratio, the seed
and as many pictures as the model takes, each a data URI, which the
request log keeps elided. The generic provider sends OpenAI's
generations call, the size in pixels, and reads the base64 back.
"""

import base64
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from otaku.providers import (
    DrawingAspect,
    DrawingProgress,
    DrawingReference,
    DrawingRequest,
    DrawingStoppedError,
    ModelKind,
    ProviderConfig,
    UnauthorizedError,
)
from otaku.providers.clients.generic import GenericClient
from otaku.providers.clients.openrouter import OpenRouterClient
from otaku.providers.clients.sdwebui import SDWebUIClient

PNG = b"\x89PNG\r\n\x1a\nscripted picture"
PREVIEW = b"\xff\xd8 the picture so far"
REFERENCES = tuple(DrawingReference(f"picture {n}".encode(), "image/png") for n in range(1, 6))


class TestSDWebUI:
    def test_the_checkpoints_the_server_lists_are_its_drawing_models(
        self, engine: "ImageServer"
    ) -> None:
        rows = SDWebUIClient(_config(engine, "sdwebui")).models.list()
        assert [(row.name, row.kinds) for row in rows] == [
            ("flux [abc123]", {ModelKind.DRAWING}),
            ("sdxl", {ModelKind.DRAWING}),
        ]

    def test_behind_llama_swap_the_models_it_serves_are(self, engine: "ImageServer") -> None:
        engine.has_checkpoints = False
        rows = SDWebUIClient(_config(engine, "sdwebui")).models.list()
        assert [row.name for row in rows] == ["flux-swap"]

    def test_one_post_draws_naming_the_checkpoint_the_prompts_and_the_pictures(
        self, engine: "ImageServer"
    ) -> None:
        drawing = SDWebUIClient(_config(engine, "sdwebui")).drawing
        assert drawing is not None
        request = DrawingRequest(
            positive_prompt="Mara on the stairs.",
            negative_prompt="blurry",
            aspect=DrawingAspect.PORTRAIT,
            seed=42,
            references=REFERENCES,
        )
        drawn = drawing.draw("sdxl", request, cancelled=threading.Event(), on_progress=_ignore)
        assert (drawn.data, drawn.media_type, drawn.references) == (PNG, "image/png", 4)
        (body,) = engine.bodies("/sdapi/v1/txt2img")
        assert (body["prompt"], body["negative_prompt"], body["seed"]) == (
            "Mara on the stairs.",
            "blurry",
            42,
        )
        assert (body["width"], body["height"]) == (864, 1152)
        assert body["override_settings"] == {"sd_model_checkpoint": "sdxl"}
        assert body["model"] == "sdxl"
        assert [base64.b64decode(each) for each in body["extra_images"]] == [
            each.data for each in REFERENCES[:4]
        ]

    def test_its_progress_and_the_picture_so_far_are_read_while_it_draws(
        self, engine: "ImageServer"
    ) -> None:
        engine.hold.set()
        drawing = SDWebUIClient(_config(engine, "sdwebui")).drawing
        assert drawing is not None
        told: list[DrawingProgress] = []

        def progress(step: DrawingProgress) -> None:
            told.append(step)
            engine.release.set()  # heard once: the picture may come

        drawing.draw(
            "sdxl", DrawingRequest("a cat"), cancelled=threading.Event(), on_progress=progress
        )
        assert told[0] == DrawingProgress(1, 4, PREVIEW)

    def test_a_stop_cuts_the_drawing_and_interrupts_it(self, engine: "ImageServer") -> None:
        engine.hold.set()
        drawing = SDWebUIClient(_config(engine, "sdwebui")).drawing
        assert drawing is not None
        cancelled = threading.Event()
        with pytest.raises(DrawingStoppedError):
            drawing.draw(
                "sdxl",
                DrawingRequest("a cat"),
                cancelled=cancelled,
                on_progress=lambda step: cancelled.set(),
            )
        assert "/sdapi/v1/interrupt" in engine.paths


class TestOpenRouter:
    def test_a_model_says_what_it_takes_off_the_drawing_list(
        self, engine: "ImageServer", monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        drawing = OpenRouterClient(_config(engine, "openrouter", api_key="k")).drawing
        assert drawing is not None
        nano = drawing.describe("google/nano")
        assert (nano.title, nano.references, nano.can_set_seed, nano.issue) == (
            "Google: Nano",
            3,
            True,
            "",
        )
        plain = drawing.describe("plain/model")
        assert (plain.references, plain.can_set_seed) == (0, False)

    def test_without_a_key_it_cannot_draw(
        self, engine: "ImageServer", monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        drawing = OpenRouterClient(_config(engine, "openrouter")).drawing
        assert drawing is not None
        assert drawing.find_issue("google/nano") != ""
        with pytest.raises(UnauthorizedError):
            drawing.draw(
                "google/nano",
                DrawingRequest("a cat"),
                cancelled=threading.Event(),
                on_progress=_ignore,
            )
        assert engine.bodies("/v1/images") == []

    def test_it_sends_the_ratio_the_seed_and_the_pictures_the_model_takes(
        self, engine: "ImageServer", monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        sink = Sink()
        client = OpenRouterClient(_config(engine, "openrouter", api_key="k"), request_sink=sink)
        assert client.drawing is not None
        request = DrawingRequest(
            "a cat", aspect=DrawingAspect.LANDSCAPE, seed=7, references=REFERENCES
        )
        drawn = client.drawing.draw(
            "google/nano", request, cancelled=threading.Event(), on_progress=_ignore
        )
        assert (drawn.data, drawn.media_type, drawn.references) == (PNG, "image/png", 3)
        (body,) = engine.bodies("/v1/images")
        assert (body["model"], body["aspect_ratio"], body["seed"]) == ("google/nano", "16:9", 7)
        sent = [each["image_url"]["url"] for each in body["input_references"]]
        assert sent == [each.data_uri for each in REFERENCES[:3]]
        # the request log keeps each picture as a note of its size
        (logged,) = sink.requests
        assert [each["image_url"]["url"] for each in logged["input_references"]] == [
            each.elided_data_uri for each in REFERENCES[:3]
        ]


class TestGeneric:
    def test_it_sends_openais_generations_call_and_reads_the_base64_back(
        self, engine: "ImageServer"
    ) -> None:
        drawing = GenericClient(_config(engine, "generic")).drawing
        assert drawing is not None
        request = DrawingRequest("a cat", aspect=DrawingAspect.LANDSCAPE, references=REFERENCES)
        drawn = drawing.draw("flux", request, cancelled=threading.Event(), on_progress=_ignore)
        assert (drawn.data, drawn.references) == (PNG, 0)
        (body,) = engine.bodies("/v1/images/generations")
        assert body == {
            "model": "flux",
            "prompt": "a cat",
            "n": 1,
            "size": "1280x720",
            "response_format": "b64_json",
        }


class ImageServer:
    """A scripted engine that draws at once: SD WebUI's calls, OpenRouter's
    images call and its drawing list, and OpenAI's generations call, on a
    free localhost port. A txt2img waits while `hold` is set and nothing
    has set `release`, its progress read meanwhile. Every path asked is
    kept (`paths`), every POST's body by its path (`bodies`)."""

    def __init__(self) -> None:
        self.has_checkpoints = True
        self.hold = threading.Event()
        self.release = threading.Event()
        self.paths: list[str] = []
        self._posts: list[tuple[str, Any]] = []
        self._closed = threading.Event()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                path = self.path.partition("?")[0]
                outer.paths.append(path)
                if path == "/sdapi/v1/sd-models" and outer.has_checkpoints:
                    self._json([{"title": "flux [abc123]"}, {"title": "sdxl"}])
                elif path == "/v1/models" and not outer.has_checkpoints:
                    self._json({"data": [{"id": "flux-swap"}]})
                elif path == "/sdapi/v1/progress":
                    state = {"sampling_step": 1, "sampling_steps": 4}
                    preview = base64.b64encode(PREVIEW).decode()
                    self._json({"state": state, "current_image": preview})
                elif path == "/v1/images/models":
                    nano = {
                        "id": "google/nano",
                        "name": "Google: Nano",
                        "supported_parameters": ["seed", "input_references"],
                    }
                    self._json({"data": [nano, {"id": "plain/model"}]})
                else:
                    self._json({}, status=404)

            def do_POST(self) -> None:
                path = self.path.partition("?")[0]
                outer.paths.append(path)
                raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                outer._posts.append((path, json.loads(raw or b"{}")))
                picture = base64.b64encode(PNG).decode()
                if path == "/sdapi/v1/txt2img":
                    if outer.hold.is_set():
                        while not outer.release.wait(0.02):
                            if outer._closed.is_set() or "/sdapi/v1/interrupt" in outer.paths:
                                return
                    self._json({"images": [picture]})
                elif path in ("/v1/images", "/v1/images/generations"):
                    self._json({"data": [{"b64_json": picture}]})
                else:
                    self._json({})

            def _json(self, payload: object, status: int = 200) -> None:
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        serve = self._httpd.serve_forever
        threading.Thread(target=lambda: serve(poll_interval=0.01), daemon=True).start()

    def bodies(self, path: str) -> list[Any]:
        """The bodies POSTed to `path`, in order."""
        return [body for posted, body in self._posts if posted == path]

    def close(self) -> None:
        self._closed.set()
        self.release.set()
        self._httpd.shutdown()
        self._httpd.server_close()


class Sink:
    """The request log as a drawing writes it: each request's body."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []

    def record_request(self, provider: str, purpose: str, body: dict[str, Any]) -> str:
        self.requests.append(body)
        return "r1"

    def record_response(self, *args: object, **kwargs: object) -> None:
        pass


@pytest.fixture
def engine() -> Iterator[ImageServer]:
    """A scripted image engine, fresh per test."""
    fresh = ImageServer()
    yield fresh
    fresh.close()


def _config(engine: ImageServer, name: str, **fields: str) -> ProviderConfig:
    """`name`'s section at the scripted engine: OpenAI's protocol at /v1,
    SD WebUI's at the root."""
    url = engine.url if name == "sdwebui" else f"{engine.url}/v1"
    return ProviderConfig(name=name, url=url, **fields)  # type: ignore[arg-type]


def _ignore(progress: DrawingProgress) -> None:
    pass
