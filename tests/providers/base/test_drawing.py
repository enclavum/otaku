"""The drawing half's base and its values, tested from the module's
contract.

A picture's shape gives its size in its exact ratio — a landscape 16:9,
a portrait 3:4, a square 1:1 — each side a multiple of 16, the size of
those nearest the area asked (`DrawingAspect.size`); a shape is read
back from its word, no other word naming one (`from_value`). A picture sent
along is a data URI, which the request log keeps as a note of its size.
A picture's bytes are read from base64, a data URI's included, nothing
else read as one (`decode`); its type from its first bytes, PNG where
they say none (`sniff_media_type`). The base half finds no issue and
gives nothing back; a drawing it records is written to the request sink
before it goes, under its provider and the drawing's purpose, and how it
ended once it has: drawn with the picture's type and size, cancelled, or
failed with the provider's sentence — a bug by its type's name.
"""

import base64
from typing import Any

import pytest

from otaku.providers import ProviderConfig, ProviderError
from otaku.providers.base.auth import ProviderAuth
from otaku.providers.base.drawing import (
    Drawing,
    DrawingAspect,
    DrawingReference,
    DrawingStoppedError,
    decode,
    sniff_media_type,
)
from otaku.providers.transport.http import Http

CONFIG = ProviderConfig(name="engine", url="http://127.0.0.1:9")
PNG = b"\x89PNG\r\n\x1a\nrest"


class TestSize:
    @pytest.mark.parametrize("area", [1024 * 1024, 1_000_000, 512 * 512, 1_500_000, 10])
    def test_each_shape_keeps_its_exact_ratio_on_sides_of_16(self, area: int) -> None:
        for aspect, (across, up) in [
            (DrawingAspect.LANDSCAPE, (16, 9)),
            (DrawingAspect.PORTRAIT, (3, 4)),
            (DrawingAspect.SQUARE, (1, 1)),
        ]:
            assert aspect.ratio == (across, up)
            width, height = aspect.size(area)
            assert width % 16 == 0 and height % 16 == 0
            assert width * up == height * across

    def test_at_a_megapixel(self) -> None:
        sizes = [aspect.size(1024 * 1024) for aspect in DrawingAspect]
        assert sizes == [(1024, 1024), (864, 1152), (1280, 720)]

    def test_the_size_is_the_one_nearest_the_area(self) -> None:
        assert DrawingAspect.LANDSCAPE.size(1536 * 1536) == (2048, 1152)
        assert DrawingAspect.PORTRAIT.size(1536 * 1536) == (1344, 1792)

    def test_a_tiny_area_is_the_smallest_size_of_the_ratio(self) -> None:
        assert DrawingAspect.LANDSCAPE.size(10) == (256, 144)
        assert DrawingAspect.PORTRAIT.size(10) == (48, 64)


class TestAspectWord:
    def test_each_shape_is_read_back_from_its_word(self) -> None:
        for aspect in DrawingAspect:
            assert DrawingAspect.from_value(aspect.value) is aspect

    def test_any_other_word_names_none(self) -> None:
        for value in ("round", "", None, 16, "LANDSCAPE"):
            assert DrawingAspect.from_value(value) is None


class TestReference:
    def test_a_picture_sent_along_is_a_data_uri(self) -> None:
        reference = DrawingReference(PNG, "image/png")
        assert reference.data_uri == "data:image/png;base64," + base64.b64encode(PNG).decode()

    def test_the_log_keeps_it_as_a_note_of_its_size(self) -> None:
        reference = DrawingReference(b"x" * 3000, "image/jpeg")
        assert reference.elided_data_uri == "data:image/jpeg;base64,<4,000 chars elided>"


class TestDecode:
    def test_base64_and_a_data_uri_are_read_alike(self) -> None:
        encoded = base64.b64encode(PNG).decode()
        assert decode(encoded) == PNG
        assert decode(f"data:image/png;base64,{encoded}") == PNG

    @pytest.mark.parametrize("value", [None, "", 42, b"bytes", "not base64!", "===="])
    def test_anything_else_is_none(self, value: object) -> None:
        assert decode(value) is None


class TestSniff:
    @pytest.mark.parametrize(
        ("data", "media_type"),
        [
            (PNG, "image/png"),
            (b"\xff\xd8\xff\xe0jpeg", "image/jpeg"),
            (b"RIFF\x00\x00\x00\x00WEBP", "image/webp"),
            (b"GIF89a", "image/png"),
            (b"", "image/png"),
        ],
    )
    def test_the_first_bytes_say_the_type_png_where_they_say_none(
        self, data: bytes, media_type: str
    ) -> None:
        assert sniff_media_type(data) == media_type


class TestTheBaseHalf:
    def test_finds_no_issue_and_gives_nothing_back(self) -> None:
        half = _half()
        assert half.find_issue("any") == ""
        assert half.release() is None


class TestRecorded:
    def test_the_request_is_written_before_it_goes_and_the_picture_once_drawn(self) -> None:
        sink = Sink()
        with _half(sink)._recorded({"prompt": "a cat"}) as drawn:
            assert sink.requests == [("engine", "drawing", {"prompt": "a cat"})]
            assert sink.responses == []
            drawn.note(PNG, "image/png")
        [response] = sink.responses
        assert response["request_id"] == "r1" and response["status"] == "ok"
        assert response["text"] == f"image/png, {len(PNG):,} bytes"
        assert response["stats"].total_seconds >= 0

    def test_a_drawing_stopped_is_cancelled_and_passed_on(self) -> None:
        sink = Sink()
        with pytest.raises(DrawingStoppedError), _half(sink)._recorded({}):
            raise DrawingStoppedError("stopped")
        assert sink.responses[0]["status"] == "cancelled"

    def test_a_failure_is_the_providers_sentence_a_bug_its_type(self) -> None:
        sink = Sink()
        with pytest.raises(ProviderError), _half(sink)._recorded({}):
            raise ProviderError("The engine is out of memory.")
        with pytest.raises(KeyError), _half(sink)._recorded({}):
            raise KeyError("images")
        assert [r["status"] for r in sink.responses] == [
            "failed: The engine is out of memory.",
            "failed: KeyError",
        ]

    def test_without_a_sink_nothing_is_written(self) -> None:
        with _half()._recorded({}) as drawn:
            drawn.note(PNG, "image/png")


class Sink:
    """The request log as a drawing writes it."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, Any]] = []
        self.responses: list[dict[str, Any]] = []

    def record_request(self, provider: str, purpose: str, body: Any) -> str:
        self.requests.append((provider, purpose, body))
        return f"r{len(self.requests)}"

    def record_response(self, provider: str, purpose: str, request_id: str, **told: Any) -> None:
        self.responses.append({"request_id": request_id, **told})


def _half(sink: Sink | None = None) -> Drawing:
    """The base half over a section nothing listens at."""
    return Drawing(CONFIG, ProviderAuth(CONFIG, ""), Http("engine", {}), request_sink=sink)
