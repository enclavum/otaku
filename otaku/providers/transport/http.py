"""The one HTTP transport: `Http`, one per provider, asking a server
three ways — a GET (its JSON, or a file's bytes), a POST (a JSON body,
or a form with a file), a stream — with every failure mapped onto
`errors` and filed with the sink. httpx lives here and nowhere else in
the package, so no caller ever sees a transport type; the other
transport, a websocket a drawing is followed over, is `websocket`.

The object carries what every call would otherwise repeat: the
provider's name, for a failure's sentence, and the headers every
request carries, composed once by the auth — the key in force is fixed
for a client's life, a changed section rebuilding the client. It holds
no state and is shared: the picker's fan-out
and the app's turn use one at the same time. What a SEQUENCE of
calls needs — one budget over llama.cpp's two reads or KoboldCpp's
five, rather than the full timeout for each, and one purpose to file a
failure under — is a `within` view: a copy under one deadline and one
purpose, a local of the method that runs the sequence, handed to what
it calls and never stored, so no method inherits another's clock.

A GET or a POST that fails is filed with the sink before it raises: the
provider, the purpose the request served and the exception, cause and
all, so a traceback can land in a log and the sentence in the request
log's status. A `quiet` failure is answered with None and filed nowhere
— best-effort reads are asked often, of servers that are often down. A
view that skips errors (`skip_errors`) raises as ever and files
nothing — a listing, whose every caller tells its failure to the
reader. A stream's failure is the caller's to file, past its own retry: a 400 the
completion half sends again without the reasoning knobs was no failure.
`record` is the one door for that, and for any sentence a caller makes
itself — a load that did not take, a key the engine's own check
rejected.

The handshake has a cap of its own: a dead but routable host — a
mistyped LAN address, a firewalled port — hangs it, and a flat timeout
would let it hold the whole read budget, while a host that listens at
all completes it in milliseconds.

A server on this machine is dialled apart (`_Backend`): `localhost` as
IPv4 first, where the engines listen by default, and every loopback
handshake under a short cap of its own. Windows answers a closed port
only after retrying it, and tries `localhost` as IPv6 first — so an
engine that is not installed, or one listening on IPv4 alone, would cost
every request seconds there, where macOS and Linux refuse at once.
"""

from __future__ import annotations

import contextlib
import datetime
import email.utils
import ipaddress
import socket
import ssl
import sys
import threading
import time
from collections.abc import Callable, Generator, Iterable
from typing import Any, TypeVar

import httpcore
import httpx

from otaku.formatting import format_seconds, printable
from otaku.providers.errors import ProviderError, StatusError, UnauthorizedError, UnreachableError
from otaku.providers.logging import ErrorSink

ASK_TIMEOUT = 10.0  # one question, one answer: a listing, a count, a balance
PROBE_TIMEOUT = 1.5  # a best-effort native read, never worth a turn's wait
LISTING_TIMEOUT = 5.0  # the picker's fan-out: one dead provider costs at most this
REPLY_TIMEOUT = 600.0  # a reply, read chunk by chunk for as long as a model takes
LOAD_TIMEOUT = 600.0  # a load or unload, start to finish: weights read from disk, or fetched
DICTATION_TIMEOUT = 120.0  # a recording written down, the model loaded first where it was not
DECISION_TIMEOUT = 30.0  # a request's typed questions, answered by a model that is loaded
DRAWING_TIMEOUT = 900.0  # a picture, start to finish: a big model loads for minutes first
# How often a thread waiting on another's call asks its caller whether
# anybody still waits (`ticking`).
_IDLE_TICK = 0.05
# How often a read on Windows looks at its cut (`_Sliced`).
_CUT_LOOK = 0.1

# The handshake's own cap, see the module docstring.
_CONNECT_TIMEOUT = 2.0  # a request that has to get through
_STREAM_CONNECT_TIMEOUT = 5.0  # a stream
_QUIET_CONNECT_TIMEOUT = 1.0  # a best-effort probe, which must not wait
# A loopback handshake's own cap, every request alike: a server on this
# machine answers in milliseconds, so what has not by then is not
# listening — and Windows says so only after retrying (`_Backend`).
_LOOPBACK_CONNECT_TIMEOUT = 0.5
# The addresses a loopback name is dialled at, in order: IPv4 first,
# where the engines listen by default.
_LOOPBACK_ADDRESSES = {"localhost": ("127.0.0.1", "::1")}

_DETAIL_WIDTH = 300  # how much of a server's explanation a sentence carries

# The sentences for what never reached the server, or never came back.
_UNSENDABLE = "A request to {name} could not be encoded: {detail}"
_SILENT = "{name} took the request but did not answer within {seconds}."
_T = TypeVar("_T")

_STALLED = "{name} went quiet mid-reply: nothing for {seconds}."
_SPENT = "{name} did not answer in time."


class Http:
    """One provider's transport, or a `within` view of it (see the
    module docstring). Every request has a purpose, the word a failure
    is filed under: the call's own, else the view's."""

    def __init__(
        self,
        name: str,
        headers: dict[str, str],
        error_sink: ErrorSink | None = None,
        *,
        purpose: str = "",
        deadline: float | None = None,
    ) -> None:
        self._name = name
        self._headers = headers
        self._error_sink = error_sink
        # A view's own: the purpose its calls serve, and the monotonic
        # instant its budget runs out; "" and None outside one.
        self._purpose = purpose
        self._deadline = deadline

    def within(self, timeout: float, purpose: str = "") -> Http:
        """A view for one sequence: this transport under one budget of
        `timeout` seconds from now, its calls filed under `purpose`
        unless they say otherwise. The remaining budget caps every call
        made through it — or the call's own cap, where that is shorter —
        and a call once it is spent fails as unreachable, unsent. Inside a
        view, the tighter of the two deadlines holds."""
        deadline = time.monotonic() + timeout
        if self._deadline is not None:
            deadline = min(deadline, self._deadline)
        return Http(
            self._name,
            self._headers,
            self._error_sink,
            purpose=purpose or self._purpose,
            deadline=deadline,
        )

    def skip_errors(self) -> Http:
        """This transport, or view, with nothing filed: its failures raise
        as ever, and none is written to the sink — `record` included. A
        view within it skips them too."""
        return Http(
            self._name,
            self._headers,
            None,
            purpose=self._purpose,
            deadline=self._deadline,
        )

    def get(
        self, url: str, *, purpose: str = "", timeout: float | None = None, quiet: bool = False
    ) -> Any:
        """GET `url`, parsed. `timeout` caps this one call — None leaves
        it to the budget, or to nothing outside one; `quiet` answers
        None to any failure instead of raising, for a best-effort read."""
        return self._request("GET", url, None, None, purpose, timeout, quiet)

    def post(
        self,
        url: str,
        body: dict[str, Any],
        *,
        cut: Cut | None = None,
        purpose: str = "",
        timeout: float | None = None,
        quiet: bool = False,
        is_raw: bool = False,
    ) -> Any:
        """POST `body`, parsed — its answer's bytes as they came where
        `is_raw`, for a server that answers with no JSON — as `get`. With no
        cap and no budget it waits as long as a model load takes."""
        return self._request("POST", url, body, None, purpose, timeout, quiet, cut, is_raw=is_raw)

    def upload(
        self,
        url: str,
        fields: dict[str, str],
        file: tuple[str, bytes, str],
        *,
        field: str = "file",
        purpose: str = "",
        timeout: float | None = None,
    ) -> Any:
        """POST `fields` and `file` — its name, its bytes, its media type
        — as a form, the file under `field`, parsed, as `post`."""
        return self._request("POST", url, None, (fields, field, file), purpose, timeout, False)

    def get_bytes(self, url: str, *, purpose: str = "", timeout: float | None = None) -> bytes:
        """GET `url`, its body as it came — a file, not JSON — as `get`
        in every other respect."""
        answer = self._request("GET", url, None, None, purpose, timeout, False, is_raw=True)
        assert isinstance(answer, bytes)  # what a raw request answers
        return answer

    def stream(
        self, url: str, body: dict[str, Any], *, timeout: float, cut: Cut | None = None
    ) -> Generator[str, None, None]:
        """POST `body` and yield the answer's non-blank lines. `timeout`
        is the longest silence the read waits out, never a budget: a
        reply runs for as long as the model writes (a view's remaining
        budget bounds the silence too). An error status is raised
        before the first line; a transport failure is "could not reach"
        before the first line and "lost the connection" after; closing
        the generator closes the connection, which stops the server's
        generation. `cut`, when given, is armed with the connection: cut
        from another thread, the read ends as `StreamCut`, the reader's
        own doing. What the lines mean is the protocol's, and a failure
        is the caller's to file."""
        name = self._name
        started = False
        capped = self._cap(timeout) or timeout
        try:
            with (
                self._client(cut) as client,
                client.stream(
                    "POST",
                    url,
                    json=body,
                    headers=self._headers,
                    timeout=_timeout(capped, _STREAM_CONNECT_TIMEOUT),
                    follow_redirects=True,
                ) as response,
            ):
                if response.status_code >= 300:
                    # Read now, while the stream is open: the explanation
                    # must still be there once the connection closes.
                    with contextlib.suppress(httpx.HTTPError):
                        response.read()
                    _raise_for_status(response, name)
                # Split on newlines alone: httpx's own line splitting
                # follows str.splitlines and would cut a frame at a U+2028
                # or U+0085 an engine serialized raw, losing it.
                rest = ""
                for text in response.iter_text():
                    rest += text
                    while (at := rest.find("\n")) != -1:
                        line, rest = rest[:at], rest[at + 1 :]
                        if line := line.strip():
                            started = True
                            yield line
                if line := rest.strip():
                    started = True
                    yield line
                if cut is not None and cut.asked:
                    # A body that ends right after the cut ended by it —
                    # whatever the framing made of the closed socket: a
                    # chunked answer breaks off, one read to the close ends.
                    raise StreamCut
        except httpx.ReadTimeout as e:
            if cut is not None and cut.asked:
                raise StreamCut from e
            sentence = _STALLED if started else _SILENT
            raise UnreachableError(
                sentence.format(name=name, seconds=format_seconds(capped))
            ) from e
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            if cut is not None and cut.asked:
                raise StreamCut from e
            if started:
                raise UnreachableError(f"Lost the connection to {name}.") from e
            raise UnreachableError(_unreached(name, e)) from e
        except UnicodeEncodeError as e:
            raise ProviderError(_UNSENDABLE.format(name=name, detail=e)) from e

    def record(self, exc: ProviderError, purpose: str = "") -> None:
        """File `exc` with the error sink under `purpose` — the call's
        own, else the view's — the way the transport files its own;
        nothing where errors are skipped (`skip_errors`)."""
        purpose = purpose or self._purpose
        if not purpose:
            raise ValueError("a failure needs a purpose to be filed under")
        if self._error_sink is not None:
            self._error_sink.record(f"{self._name} [{purpose}]", exc)

    def _request(
        self,
        method: str,
        url: str,
        body: dict[str, Any] | None,
        form: tuple[dict[str, str], str, tuple[str, bytes, str]] | None,
        purpose: str,
        timeout: float | None,
        quiet: bool,
        cut: Cut | None = None,
        *,
        is_raw: bool = False,
    ) -> Any:
        """One request, parsed — its bytes as they came where `is_raw` —
        its failure filed under `purpose`, the call's own, else the
        view's. Its payload is `body`, as JSON, or `form`: its fields, the
        field its one file goes under, and the file. `quiet` answers None
        to any failure instead, with the handshake capped at a second: a
        best-effort probe must not wait on a dead host — and files
        nothing, so it needs no purpose. `cut`, when given, is armed with
        the connection as a stream's is: cut from another thread, the
        request ends as `StreamCut`, the caller's own doing — a load
        nobody waits for any more, above all."""
        if not (purpose or self._purpose) and not quiet:
            raise ValueError("a request needs a purpose")  # nothing to file a failure under
        name = self._name
        try:
            try:
                capped = self._cap(timeout)
                with self._client(cut) as client:
                    response = client.request(
                        method,
                        url,
                        json=body,
                        data=form[0] if form is not None else None,
                        files={form[1]: form[2]} if form is not None else None,
                        headers=self._headers,
                        timeout=_timeout(
                            capped, _QUIET_CONNECT_TIMEOUT if quiet else _CONNECT_TIMEOUT
                        ),
                        follow_redirects=True,
                    )
                _raise_for_status(response, name)
                return response.content if is_raw else response.json()
            except httpx.ReadTimeout as e:
                assert capped is not None  # a read without a timeout never times out
                raise UnreachableError(
                    _SILENT.format(name=name, seconds=format_seconds(capped))
                ) from e
            except (httpx.HTTPError, httpx.InvalidURL) as e:
                if cut is not None and cut.asked:
                    raise StreamCut from e
                # InvalidURL is httpx's own for a url that cannot be spelled
                # (a port with a letter in it) — a section's mistake, and a
                # sentence, never a traceback.
                raise UnreachableError(_unreached(name, e)) from e
            except UnicodeEncodeError as e:
                # Raised before anything is sent: a header carries ASCII only.
                raise ProviderError(_UNSENDABLE.format(name=name, detail=e)) from e
            except ValueError as e:
                # The call returned, so `response` is bound: the body would
                # not parse. Not a status error — the status was fine.
                head = _excerpt(response.text, 20)
                raise ProviderError(f"The answer from {name} is not JSON: {head!r}") from e
        except ProviderError as e:
            if quiet:
                return None
            self.record(e, purpose)
            raise

    def _client(self, cut: Cut | None) -> httpx.Client:
        """A client for one request or stream, its connections opened by
        `_Backend` — a loopback server dialled apart, and every connection
        handed to the cut where there is one. httpx takes no network
        backend of its own, so the pool is swapped under its transport,
        the attribute it keeps it under; the pool is built as httpx builds
        it, the backend added."""
        transport = httpx.HTTPTransport()
        transport._pool = httpcore.ConnectionPool(
            ssl_context=httpx.create_ssl_context(), network_backend=_Backend(cut)
        )
        return httpx.Client(transport=transport)

    def check_budget(self) -> None:
        """Raises as unreachable once the view's budget is spent — for a
        sequence that waits between requests (a poll), whose quiet
        probes would swallow the spent budget as any other miss."""
        self._cap(None)

    def _cap(self, timeout: float | None) -> float | None:
        """`timeout` under the budget: the shorter of the two, or the one
        there is. Raises UnreachableError once the budget is spent."""
        if self._deadline is None:
            return timeout
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise UnreachableError(_SPENT.format(name=self._name))
        return remaining if timeout is None else min(timeout, remaining)


class Cut:
    """The door to cut a stream from another thread — the consumer's,
    while a pump thread reads it. `cut()` shuts the connection's socket
    down, which wakes a read blocked anywhere, the wait for the first
    byte included: llama.cpp and Ollama send their headers with the
    first token, so during a prefill there is no response to close. The
    stream then ends as the reader's own doing (`StreamCut`), never as
    the transport's failure. Armed by the transport at connect time, and
    again once TLS wraps the socket; a cut asked before the connection
    exists lands the moment it does.
    Windows wakes no read on a shutdown: there the read looks (`_Sliced`)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._socket: socket.socket | None = None
        self.asked = False

    def cut(self) -> None:
        with self._lock:
            self.asked = True
            self._shutdown()

    def _arm(self, sock: socket.socket) -> None:
        with self._lock:
            self._socket = sock
            if self.asked:
                self._shutdown()

    def _shutdown(self) -> None:
        if self._socket is not None:
            with contextlib.suppress(OSError):
                self._socket.shutdown(socket.SHUT_RDWR)


class StreamCut(Exception):  # noqa: N818 — the reader's own doing, not an error
    """What `stream` (and a request handed a cut) raises in place of the
    transport's failure when the cut it was handed had been asked for."""


def ticking(call: Callable[[], _T], on_idle: Callable[[], bool | None], cut: Cut) -> _T:
    """`call()`, run on a thread of its own while this one ticks
    `on_idle` — the one moment a caller's thread is demonstrably free
    while a sequence it waits on is in flight (a load, above all). The
    hook may answer False to say nobody waits any more: the sequence
    is cut then, through `cut`, and ends as the call's cut ends it. A
    hook must never be the thing that breaks the sequence, so what it
    raises stops with it. The call's answer, or what it raised."""
    answer: list[_T] = []
    trouble: list[BaseException] = []

    def run() -> None:
        try:
            answer.append(call())
        except BaseException as e:  # relayed to the caller, whatever it is
            trouble.append(e)

    worker = threading.Thread(target=run, name="otaku-ticking", daemon=True)
    worker.start()
    while worker.is_alive():
        worker.join(_IDLE_TICK)
        if not worker.is_alive():
            break
        with contextlib.suppress(Exception):
            if on_idle() is False:
                cut.cut()
                worker.join()
    if trouble:
        raise trouble[0]
    return answer[0]


class _Backend(httpcore.SyncBackend):
    """httpcore's network backend, opening a connection to a server on
    this machine at its addresses in order (`_LOOPBACK_ADDRESSES`), each
    under the loopback's own cap, and handing every socket it opens to
    the cut where there is one — the one place a connection is reachable
    before its response."""

    def __init__(self, cut: Cut | None) -> None:
        self._cut = cut

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.NetworkStream:
        addresses: tuple[str, ...] = (host,)
        if _is_loopback(host):
            addresses = _LOOPBACK_ADDRESSES.get(host.lower(), addresses)
            timeout = min(timeout or _LOOPBACK_CONNECT_TIMEOUT, _LOOPBACK_CONNECT_TIMEOUT)
        *earlier, last = addresses
        options: dict[str, Any] = {
            "timeout": timeout,
            "local_address": local_address,
            "socket_options": socket_options,
        }
        for address in earlier:
            # nothing listening there: the next address may have it
            with contextlib.suppress(httpcore.ConnectError, httpcore.ConnectTimeout):
                return self._armed(super().connect_tcp(address, port, **options))
        return self._armed(super().connect_tcp(last, port, **options))

    def _armed(self, stream: httpcore.NetworkStream) -> httpcore.NetworkStream:
        if self._cut is None:
            return stream
        self._cut._arm(stream.get_extra_info("socket"))
        if sys.platform == "win32":
            return _Sliced(stream, self._cut)
        return _Rearmed(stream, self._cut)


class _Rearmed(httpcore.NetworkStream):
    """A stream that hands the cut its socket again once TLS wraps it:
    the wrap takes over the plain socket's descriptor, so a shutdown of
    the one armed at connect time would reach nothing — every HTTPS
    server's request uncut."""

    def __init__(self, stream: httpcore.NetworkStream, cut: Cut) -> None:
        self._stream = stream
        self._cut = cut

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self._stream.read(max_bytes, timeout)

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self._stream.write(buffer, timeout)

    def close(self) -> None:
        self._stream.close()

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        wrapped = self._stream.start_tls(ssl_context, server_hostname, timeout)
        self._cut._arm(wrapped.get_extra_info("socket"))
        return _Rearmed(wrapped, self._cut)

    def get_extra_info(self, info: str) -> Any:
        return self._stream.get_extra_info(info)


class _Sliced(httpcore.NetworkStream):
    """A stream whose reads wait in short slices and look at the cut
    between them, where a shut-down socket leaves a blocked read waiting
    out its timeout (Windows). A cut read ends as a shut-down one does."""

    def __init__(self, stream: httpcore.NetworkStream, cut: Cut) -> None:
        self._stream = stream
        self._cut = cut

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self._cut.asked:
            look = _CUT_LOOK
            if deadline is not None:
                look = min(look, deadline - time.monotonic())
                if look <= 0:
                    raise httpcore.ReadTimeout("timed out")
            with contextlib.suppress(httpcore.ReadTimeout):
                return self._stream.read(max_bytes, look)
        return b""

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self._stream.write(buffer, timeout)

    def close(self) -> None:
        self._stream.close()

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        return _Sliced(self._stream.start_tls(ssl_context, server_hostname, timeout), self._cut)

    def get_extra_info(self, info: str) -> Any:
        return self._stream.get_extra_info(info)


def _is_loopback(host: str) -> bool:
    """Whether `host` names this machine: `localhost`, or a loopback
    address however it is bracketed."""
    if host.lower() in _LOOPBACK_ADDRESSES:
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def positive_int(value: object) -> int | None:
    """`value` when it is a positive int — how a count or a context size is
    taken off the untyped JSON a server answers with — else None. A bool
    is an int to Python and never a count."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _raise_for_status(response: httpx.Response, name: str) -> None:
    """Anything but a 2xx is a refusal — a redirect included, when one
    is still here after following: it named nowhere to go. Only a 401
    is the key's fault: a 403 is the request refused — a gated model, a
    policy — on the catalogs, and every engine answers a wrong key
    with 401."""
    status = response.status_code
    if status < 300:
        return
    if status == 401:
        raise UnauthorizedError(f"The api key was rejected by {name}.")
    detail = ""
    data: object = None
    with contextlib.suppress(httpx.StreamError):
        # A body that could not be read (the connection dropped mid-body)
        # is no explanation, and no reason to leave the error family.
        with contextlib.suppress(ValueError):
            data = response.json()
        detail = explanation(data, response.text)
    wait = retry_after(response.headers.get("Retry-After"))
    detail_excerpt = _excerpt(detail, _DETAIL_WIDTH)
    raise StatusError(
        f"Refused by {name} with HTTP {status}"
        + (f": {detail_excerpt}" if detail_excerpt else ".")
        + (f" Try again in {format_seconds(wait)}." if wait else ""),
        status,
        detail=detail,
        retry_after=wait,
        answer=data,
    )


def explanation(data: object, text: str = "") -> str:
    """A server's explanation of a refusal, whole and out of its
    envelope: the `error` object's message with what OpenRouter files
    under its `metadata` — the upstream's own words (`raw`) and which
    provider they came from, a moderation's reasons and the passage it
    flagged — or the string it answers in place of one; KoboldCpp's
    `detail`, an object with a `msg` or a string. `text` as it came
    where no envelope is recognised; "" where there is nothing."""
    if not isinstance(data, dict):
        return text
    failure = data.get("error")
    if isinstance(failure, str) and failure:
        return failure
    if isinstance(failure, dict):
        said = _said(failure.get("message"))
        meta = failure.get("metadata")
        if isinstance(meta, dict):
            raw = _said(meta.get("raw"))
            if raw and raw not in said:
                said = f"{said}: {raw}" if said else raw
            provider = _said(meta.get("provider_name"))
            if provider and provider not in said:
                said = f"{said} ({provider})" if said else provider
            reasons = meta.get("reasons")
            named = (
                ", ".join(r for r in reasons if isinstance(r, str))
                if isinstance(reasons, list)
                else ""
            )
            if named:
                said = f"{said} — {named}" if said else named
            flagged = _said(meta.get("flagged_input"))
            if flagged:
                said = f"{said}: {flagged!r}" if said else repr(flagged)
        if said:
            return said
    detail = data.get("detail")
    if isinstance(detail, dict):
        msg = _said(detail.get("msg"))
        if msg:
            return msg
    if isinstance(detail, str) and detail:
        return detail
    return text


def _said(value: object) -> str:
    """A field's words: a non-empty string, else nothing."""
    return value if isinstance(value, str) else ""


def retry_after(header: str | None) -> float | None:
    """The seconds a `Retry-After` header asks for: a count, or an HTTP
    date read as the seconds until it (0 for one that passed); None
    for no header, or one that says neither."""
    if not header:
        return None
    text = header.strip()
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        when = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.UTC)
    return max(0.0, (when - datetime.datetime.now(datetime.UTC)).total_seconds())


def _tls_reason(exc: BaseException) -> str:
    """Why TLS failed, where a transport failure is one — the certificate
    was not accepted, the versions did not meet — as the ssl module
    names it in the cause chain; "" where TLS was not the failure."""
    seen: BaseException | None = exc
    while seen is not None:
        if isinstance(seen, ssl.SSLError):
            return str(getattr(seen, "reason", "") or seen)
        seen = seen.__cause__ or seen.__context__
    return ""


def _unreached(name: str, exc: BaseException) -> str:
    """The sentence for a server that could not be reached — and why,
    where the why is TLS: a certificate of the server's own (KoboldCpp's
    `--ssl`, a fronted omlx) is refused by default, and "could not
    reach" would send a reader to check the port."""
    reason = _tls_reason(exc)
    if reason:
        return f"Could not reach {name}: its TLS certificate was not accepted ({reason})."
    return f"Could not reach {name}."


def _excerpt(text: str, width: int) -> str:
    """The start of a server's text as a sentence can carry it: one line,
    printable, at most `width` characters."""
    return printable(" ".join(text.split()))[:width]


def _timeout(total: float | None, connect: float) -> httpx.Timeout:
    if total is None:
        return httpx.Timeout(None, connect=connect)
    return httpx.Timeout(total, connect=min(connect, total))
