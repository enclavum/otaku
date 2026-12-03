"""How an integration records what it sends, tested from the module's
contract.

A request is sent inside a `RequestRecorder`, which writes it to the
integrations log (`IntegrationSink`) on entry, before it goes — under
its integration and, for a drawing, its engine — and once it is back,
its response (`record_response`), filed under the request's id with the
seconds it took: "ok" for a success, else "failed: <its status>"; its
HTTP status and its JSON as it came, or a file's type and size; the url
it came from where a redirect moved it. An exception leaving the block
before a response is recorded is written as the failure and passed on.
Nothing is written without a sink, and a sink that fails never fails the
request.
"""

import json
from typing import Any

import pytest

from otaku.integrations.base import RequestRecorder

REQUEST = {"method": "POST", "url": "https://search.test/q", "json": {"query": "river"}}


class TestRequestRecorder:
    def test_the_request_is_written_before_it_goes(self) -> None:
        sink = Sink()
        with RequestRecorder("web_search", REQUEST, integration_sink=sink):
            assert sink.requests == [("web_search", REQUEST, "")]
            assert sink.responses == []

    def test_a_drawing_is_written_under_its_engine(self) -> None:
        sink = Sink()
        with RequestRecorder(
            "drawing", REQUEST, drawing_engine="comfyui", integration_sink=sink
        ) as recorder:
            recorder.record_response(200, "application/json", b"{}")
        assert sink.requests[0][2] == "comfyui"
        assert sink.responses[0]["drawing_engine"] == "comfyui"

    def test_a_json_response_is_filed_under_its_request_as_it_came(self) -> None:
        sink = Sink()
        with RequestRecorder("web_search", REQUEST, integration_sink=sink) as recorder:
            recorder.record_response(200, "application/json", json.dumps({"results": []}).encode())
        [response] = sink.responses
        assert response["request_id"] == "r1" and response["integration"] == "web_search"
        assert response["status"] == "ok"
        assert response["response"] == {"status_code": 200, "json": {"results": []}}
        assert response["seconds"] >= 0

    def test_a_file_is_written_as_its_type_and_size(self) -> None:
        sink = Sink()
        with RequestRecorder("drawing", REQUEST, integration_sink=sink) as recorder:
            recorder.record_response(200, "image/png", b"\x89PNG....")
        assert sink.responses[0]["response"] == {
            "status_code": 200,
            "media_type": "image/png",
            "size": 8,
        }

    def test_json_that_does_not_parse_is_written_as_a_file(self) -> None:
        sink = Sink()
        with RequestRecorder("web_search", REQUEST, integration_sink=sink) as recorder:
            recorder.record_response(502, "application/json", b"<html>")
        assert sink.responses[0]["response"]["size"] == 6

    @pytest.mark.parametrize(("code", "status"), [(200, "ok"), (204, "ok"), (404, "failed: 404")])
    def test_a_success_is_ok_anything_else_failed_with_its_status(
        self, code: int, status: str
    ) -> None:
        sink = Sink()
        with RequestRecorder("web_search", REQUEST, integration_sink=sink) as recorder:
            recorder.record_response(code, "application/json", b"{}")
        assert sink.responses[0]["status"] == status

    def test_a_redirect_says_where_the_response_came_from(self) -> None:
        sink = Sink()
        with RequestRecorder("cards", REQUEST, integration_sink=sink) as recorder:
            recorder.record_response(200, "image/png", b"png", url="https://cdn.test/a.png")
        assert sink.responses[0]["response"]["url"] == "https://cdn.test/a.png"

    def test_a_failure_before_any_response_is_written_and_passed_on(self) -> None:
        sink = Sink()
        with (
            pytest.raises(ConnectionError),
            RequestRecorder("web_search", REQUEST, integration_sink=sink),
        ):
            raise ConnectionError("refused")
        [response] = sink.responses
        assert response["status"] == "failed: refused" and response["response"] == {}

    def test_a_failure_after_the_response_writes_nothing_more(self) -> None:
        sink = Sink()
        with (
            pytest.raises(ValueError),
            RequestRecorder("web_search", REQUEST, integration_sink=sink) as recorder,
        ):
            recorder.record_response(200, "application/json", b"{}")
            raise ValueError("the integration's own reading")
        assert [r["status"] for r in sink.responses] == ["ok"]

    def test_without_a_sink_nothing_is_written_and_the_request_goes(self) -> None:
        with RequestRecorder("web_search", REQUEST, integration_sink=None) as recorder:
            recorder.record_response(200, "application/json", b"{}")

    def test_a_sink_that_fails_never_fails_the_request(self) -> None:
        with RequestRecorder("web_search", REQUEST, integration_sink=Broken()) as recorder:
            recorder.record_response(200, "application/json", b"{}")


class Sink:
    """The integrations log as a recorder writes it: each request, and each
    response by what it was told."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, object], str]] = []
        self.responses: list[dict[str, Any]] = []

    def record_request(
        self, integration: str, request: dict[str, object], *, drawing_engine: str = ""
    ) -> str:
        self.requests.append((integration, request, drawing_engine))
        return f"r{len(self.requests)}"

    def record_response(self, integration: str, request_id: str, **told: Any) -> None:
        self.responses.append({"integration": integration, "request_id": request_id, **told})


class Broken:
    """A sink whose every write fails."""

    def record_request(self, *args: object, **kwargs: object) -> str:
        raise OSError("disk full")

    def record_response(self, *args: object, **kwargs: object) -> None:
        raise OSError("disk full")
