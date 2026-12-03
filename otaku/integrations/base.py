"""What an integration is: something otaku asks for other than a
completion — web search, the support desk, the sky's facts — its
endpoint fixed by its class, bound to its section's url and key;
and how each records what it sends. Which integrations there are is the
package's own registry (`ALL_INTEGRATIONS`).

Every integration sends its requests on its own and records each to the
integrations log, sending it inside a `RequestRecorder`
(`IntegrationSink`): before it goes, its method, url and body as sent —
never its headers, which carry the key — and once it is back, the
response, or the failure that ended it. Best-effort: a write that fails
never fails the request."""

from __future__ import annotations

import contextlib
import json
import time
from types import TracebackType
from typing import ClassVar, Protocol

from otaku.formatting import Money
from otaku.settings.integrations import IntegrationConfig

TIMEOUT = 15.0  # the longest a service is waited on


class IntegrationError(Exception):
    """The service could not be asked, or answered nothing readable."""


class Integration:
    """One integration, declared by its class — its `id` (its section's
    name), its `label` (what a frontend calls it) and its fixed
    `endpoint` — and bound, as an instance, to its section: the `url` in
    force and the `api_key` — and to the log its requests are written to
    (`integration_sink`)."""

    id: ClassVar[str] = ""
    label: ClassVar[str] = ""
    endpoint: ClassVar[str] = ""  # the service's fixed url, what a section is founded with
    # Whether integrations.toml gets a section for it.
    configurable: ClassVar[bool] = True

    url: str
    api_key: str

    def __init__(
        self, config: IntegrationConfig, *, integration_sink: IntegrationSink | None = None
    ) -> None:
        self.url = config.url or self.endpoint
        self.api_key = config.api_key
        self._integration_sink = integration_sink  # where its requests are written

    @classmethod
    def default_section(cls) -> IntegrationConfig:
        """The integration's section as founded: its endpoint, no key —
        what first run writes, and what a later launch founds where
        missing, so the file shows where a key goes. Nothing is detected:
        an external service has no port or key on this machine to find."""
        return IntegrationConfig(name=cls.id, url=cls.endpoint)

    def balance(self) -> Money | None:
        """What the account behind the integration has left — None where
        there is no account, or it does not say. Declared for a report to
        come: no integration answers one yet."""
        return None


class IntegrationSink(Protocol):
    """Where an integration's requests and the responses to them are
    written — the seam the app's integrations log satisfies
    (`logging.IntegrationsLog`). `record_request` returns the id the
    response is filed under."""

    def record_request(
        self, integration: str, request: dict[str, object], *, drawing_engine: str = ""
    ) -> str: ...

    def record_response(
        self,
        integration: str,
        request_id: str,
        *,
        status: str,
        seconds: float,
        response: dict[str, object],
        drawing_engine: str = "",
    ) -> None: ...


class RequestRecorder:
    """Records one request the integration named `integration` sends —
    `request` its method, url and body as sent; for a drawing, under its
    `drawing_engine` too — as a context manager around sending it: the
    request on entry, before it goes; its response once it is back
    (`record_response`), filed under the request's id with the seconds it
    took; and, where an exception leaves the block before a response is
    recorded, the failure — the exception passed on, for the integration
    to say what it means. Written to `integration_sink`; nothing is
    written without one."""

    def __init__(
        self,
        integration: str,
        request: dict[str, object],
        *,
        drawing_engine: str = "",
        integration_sink: IntegrationSink | None,
    ) -> None:
        self._integration_sink = integration_sink
        self._integration = integration
        self._request = request
        self._drawing_engine = drawing_engine
        self._started = 0.0
        self._request_id = ""
        self._response_recorded = False

    def __enter__(self) -> RequestRecorder:
        self._started = time.monotonic()
        if self._integration_sink is not None:
            with contextlib.suppress(Exception):
                self._request_id = self._integration_sink.record_request(
                    self._integration, self._request, drawing_engine=self._drawing_engine
                )
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if exc is not None and not self._response_recorded:
            self._record(f"failed: {exc}", {})

    def record_response(
        self, status_code: int, media_type: str, data: bytes, *, url: str = ""
    ) -> None:
        """Record what came back: "ok" for a success, else "failed: <its
        status>", and the response as the log keeps it — its HTTP status
        and its JSON as it came, or a file's type and size — with the url
        it came from where a redirect moved it (`url`)."""
        response = _response_of(status_code, media_type, data)
        if url:
            response["url"] = url
        self._record("ok" if 200 <= status_code < 300 else f"failed: {status_code}", response)

    def _record(self, status: str, response: dict[str, object]) -> None:
        """The response line, under the request's id."""
        self._response_recorded = True
        if self._integration_sink is None or not self._request_id:
            return
        with contextlib.suppress(Exception):
            self._integration_sink.record_response(
                self._integration,
                self._request_id,
                status=status,
                seconds=time.monotonic() - self._started,
                response=response,
                drawing_engine=self._drawing_engine,
            )


def _response_of(status_code: int, media_type: str, data: bytes) -> dict[str, object]:
    """A response as the integrations log keeps it: its HTTP status, and
    its JSON as it came — or, for anything else, a file, its type and
    size."""
    if "json" in media_type:
        try:
            return {"status_code": status_code, "json": json.loads(data)}
        except ValueError:
            pass
    return {"status_code": status_code, "media_type": media_type, "size": len(data)}
