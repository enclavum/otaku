"""ComfyUI, an engine that only draws, too big for one module. Its
listing is the workflows its reader saved in it (`/userdata`, its
`workflows` folder), each a drawing model by its path there; a picture
is drawn by one as it stands then (`workflow`) — what ComfyUI's editor
saves, turned into the API format as the editor turns it (`editor`), or
one saved in that format already — its slots found by structure, filled
and the reference branches not sent pruned (`graph`). How it draws, its
models included, is the workflow's: otaku fills the prompts, the size,
the seed and the reference pictures. While its section keeps the url it
is founded with, ComfyUI is looked for on both ports it listens on
locally — its own and its desktop app's — before every call; a url the
reader wrote is asked as written.

One picture is: the references uploaded (`/upload/image`), the workflow
filled, the prompt queued (`/prompt`, previews asked for this prompt
alone), its progress and previews followed over a websocket
(`transport.websocket`) — the history polled where none can be opened —
and the picture fetched (`/history`, `/view`), the whole of it one
drawing in the request log, its request the prompt queued. A stop
interrupts it (`/interrupt`) or takes it off the queue (`/queue`); the
memory ComfyUI holds is given back on its own call (`/free`).
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import mimetypes
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any
from urllib.parse import quote, urlencode

from otaku.providers.base.auth import ProviderAuth
from otaku.providers.base.client import ProviderClient
from otaku.providers.base.drawing import (
    Drawing,
    DrawingModelInfo,
    DrawingProgress,
    DrawingReference,
    DrawingRequest,
    DrawingResult,
    DrawingStoppedError,
)
from otaku.providers.base.models import Listing, Locality, ModelInfo, ModelKind, ProviderModels
from otaku.providers.clients import local_engines_host
from otaku.providers.clients.comfyui.graph import WorkflowError, area_of, fill, prune
from otaku.providers.clients.comfyui.workflow import EXTENSION, Workflow, label_of
from otaku.providers.errors import ProviderError, StatusError, UnreachableError
from otaku.providers.logging import RequestSink
from otaku.providers.transport.http import DRAWING_TIMEOUT, Http
from otaku.providers.transport.websocket import WebSocket, WebSocketError, WebSocketMessage
from otaku.settings.providers import ProviderConfig

_WORKFLOWS = "workflows"  # the folder of ComfyUI's user data its editor saves workflows in
# How long a read of the node definitions serves, in seconds, before it is
# read again.
_DEFINITIONS_MAX_AGE = 60.0
_TIMEOUT = 30.0  # the longest one HTTP call is waited on
_IDLE = 15 * 60.0  # the longest a drawing may go without a word: a big model loads for minutes
_TICK = 0.5  # how often a wait looks at the stop
_PREVIEW_EVENT = 1  # a binary message's event: a preview picture
_PREVIEW_METHOD = "auto"  # asked of every prompt: ComfyUI's own default is none
_PURPOSE = "drawing"  # what a drawing's calls are filed under
# The ports ComfyUI is looked for on, on the local engines' host, while its
# section keeps the url it is founded with: the source checkout's and the
# portable build's, then the desktop app's.
_LOCAL_PORTS = (8188, 8000)
_PROBE_TIMEOUT = 2.0  # a local server answers at once or is not there


class ComfyUIWorkflows(ProviderModels):
    """ComfyUI's model half: the workflows its reader saved in it, each
    treated as a model — a row of the listing, a drawing model named by
    its path — since a workflow is what ComfyUI draws with, the models it
    loads being the workflow's own."""

    def _list(self, http: Http) -> Listing:
        server = _find_server(self._config.url, http)
        query = urlencode({"dir": _WORKFLOWS, "recurse": "true"})
        try:
            listed = http.get(f"{server}/userdata?{query}")
        except StatusError as e:
            if e.status != 404:  # no workflows folder yet: none saved
                raise
            listed = []
        drawing = frozenset({ModelKind.DRAWING})
        return [
            ModelInfo(path, kinds=drawing)
            for path in (listed if isinstance(listed, list) else ())
            if isinstance(path, str) and path.endswith(EXTENSION)
        ]


class ComfyUIDrawing(Drawing):
    """ComfyUI's queue: a saved workflow, by its path, read as it stands,
    filled and run."""

    def __init__(
        self,
        config: ProviderConfig,
        auth: ProviderAuth,
        http: Http,
        *,
        request_sink: RequestSink | None = None,
    ) -> None:
        super().__init__(config, auth, http, request_sink=request_sink)
        self._optional: dict[str, frozenset[str]] = {}  # a class's optional inputs, as asked
        # the node definitions as last read, and when: a conversion's, for a while
        self._definitions: tuple[float, dict[str, Any]] | None = None

    def describe(self, name: str) -> DrawingModelInfo:
        http = self._http.within(_TIMEOUT, "drawing model")
        server = _find_server(self._config.url, http)
        return self._read_workflow(name, server, http).describe()

    def draw(
        self,
        name: str,
        request: DrawingRequest,
        *,
        cancelled: threading.Event,
        on_progress: Callable[[DrawingProgress], None],
    ) -> DrawingResult:
        http = self._http.within(DRAWING_TIMEOUT, _PURPOSE)
        server = _find_server(self._config.url, http)
        workflow = self._read_workflow(name, server, http)
        graph, slots = workflow.graph, workflow.slots
        if slots is None:
            raise ProviderError(workflow.issue)
        sent = request.references[: len(slots.references)]
        client_id = uuid.uuid4().hex
        socket: WebSocket | None = None
        with contextlib.suppress(WebSocketError):  # none: the history is polled instead
            socket = WebSocket(
                f"{server}/ws?clientId={client_id}", headers=self._auth.headers, timeout=_TIMEOUT
            )
        prompt_id = ""
        try:
            names = tuple(self._upload(reference, server, http) for reference in sent)
            _stop_if(cancelled)
            area = area_of(graph, slots)
            flow = fill(
                graph,
                slots,
                positive_prompt=request.positive_prompt,
                negative_prompt=request.negative_prompt,
                seed=request.seed,
                size=request.aspect.size(area) if area else None,
                references=names,
            )
            unused = slots.references[len(names) :]
            if unused:
                try:
                    flow = prune(
                        flow,
                        slots,
                        unused,
                        lambda kind, input_name: self._is_optional(kind, input_name, server, http),
                    )
                except WorkflowError as e:
                    raise ProviderError(f"The workflow cannot draw this picture: {e}") from e
            body: dict[str, Any] = {
                "prompt": flow,
                "client_id": client_id,
                "extra_data": {"preview_method": _PREVIEW_METHOD},
            }
            with self._recorded(body) as drawn:
                prompt_id = self._queue(body, server, http)
                if socket is not None:
                    self._follow(socket, prompt_id, cancelled, on_progress)
                else:
                    self._poll(prompt_id, cancelled, server, http)
                data, media_type = self._fetch_picture(prompt_id, slots.output, server, http)
                drawn.note(data, media_type)
        except DrawingStoppedError:
            if prompt_id:
                self._stop(prompt_id, server)
            raise
        finally:
            if socket is not None:
                socket.close()
        return DrawingResult(data, media_type, references=len(sent))

    def release(self) -> None:
        http = self._http.within(_TIMEOUT, "release")
        server = _find_server(self._config.url, http)
        # answered with no body
        http.post(f"{server}/free", {"unload_models": True, "free_memory": True}, is_raw=True)

    # ---------- the workflow ----------

    def _read_workflow(self, path: str, server: str, http: Http) -> Workflow:
        """The workflow saved at `path` in ComfyUI's workflows folder, as it
        stands now. Raises the error family where ComfyUI has none there,
        or cannot be asked."""
        try:
            saved = http.get(f"{server}/userdata/{quote(f'{_WORKFLOWS}/{path}', safe='')}")
        except StatusError as e:
            if e.status == 404:
                raise ProviderError(f"ComfyUI has no saved workflow {label_of(path)!r}.") from e
            return Workflow.unusable(path, str(e))
        except ProviderError as e:
            if isinstance(e, UnreachableError):
                raise
            return Workflow.unusable(path, str(e))
        return Workflow.read(path, saved, functools.partial(self._read_definitions, server, http))

    def _read_definitions(self, server: str, http: Http, *, fresh: bool = False) -> dict[str, Any]:
        """ComfyUI's node definitions (`/object_info`), as read within
        `_DEFINITIONS_MAX_AGE` — else, or `fresh`, now."""
        if self._definitions is not None and not fresh:
            read_at, held = self._definitions
            if time.monotonic() - read_at < _DEFINITIONS_MAX_AGE:
                return held
        answer = http.get(f"{server}/object_info", timeout=_TIMEOUT)
        definitions = answer if isinstance(answer, dict) else {}
        self._definitions = (time.monotonic(), definitions)
        return definitions

    def _is_optional(self, class_type: str, name: str, server: str, http: Http) -> bool:
        """Whether a node of `class_type` takes the input `name` as
        optional — asked of ComfyUI once per class."""
        if class_type not in self._optional:
            answer = http.get(
                f"{server}/object_info/{quote(class_type, safe='')}", timeout=_TIMEOUT
            )
            info = answer.get(class_type) if isinstance(answer, dict) else None
            inputs = info.get("input") if isinstance(info, dict) else None
            optional = inputs.get("optional") if isinstance(inputs, dict) else None
            self._optional[class_type] = frozenset(optional or ())
        return name in self._optional[class_type]

    # ---------- one picture ----------

    def _upload(self, reference: DrawingReference, server: str, http: Http) -> str:
        """The reference uploaded to ComfyUI's input folder, named by its
        bytes — the same picture is one file — and the name ComfyUI keeps
        it under."""
        extension = mimetypes.guess_extension(reference.media_type) or ".png"
        name = f"otaku-{hashlib.sha256(reference.data).hexdigest()[:24]}{extension}"
        answer = http.upload(
            f"{server}/upload/image",
            {"overwrite": "true", "type": "input"},
            (name, reference.data, reference.media_type),
            field="image",
            timeout=_TIMEOUT,
        )
        stored = answer.get("name") if isinstance(answer, dict) else None
        if not isinstance(answer, dict) or not isinstance(stored, str):
            raise ProviderError("ComfyUI did not say where it kept a picture.")
        subfolder = answer.get("subfolder")
        return f"{subfolder}/{stored}" if isinstance(subfolder, str) and subfolder else stored

    def _queue(self, body: dict[str, Any], server: str, http: Http) -> str:
        """Queue the prompt; its id. Raises the error family, with what
        ComfyUI found wrong where it refused it."""
        try:
            answer = http.post(f"{server}/prompt", body, timeout=_TIMEOUT)
        except StatusError as e:
            if e.status == 400 and isinstance(e.answer, dict):
                raise ProviderError(f"ComfyUI refused the workflow: {_refusal(e.answer)}") from e
            raise
        prompt_id = answer.get("prompt_id") if isinstance(answer, dict) else None
        if not isinstance(prompt_id, str):
            raise ProviderError("ComfyUI did not queue the workflow.")
        return prompt_id

    def _follow(
        self,
        socket: WebSocket,
        prompt_id: str,
        cancelled: threading.Event,
        on_progress: Callable[[DrawingProgress], None],
    ) -> None:
        """Follow the prompt on the websocket until it ends, telling
        `on_progress` each step and each preview. Raises
        DrawingStoppedError, and the error family."""
        step, total = 0, 0
        heard = time.monotonic()
        while True:
            _stop_if(cancelled)
            try:
                message = socket.receive(_TICK)
            except WebSocketError as e:
                raise ProviderError(f"ComfyUI's connection broke ({e}).") from e
            if message is None:
                if time.monotonic() - heard > _IDLE:
                    raise UnreachableError("ComfyUI stopped answering.")
                continue
            heard = time.monotonic()
            if not message.is_text:
                # a preview: the picture after its event and its format, four bytes each
                frame = message.data
                if len(frame) > 8 and int.from_bytes(frame[:4], "big") == _PREVIEW_EVENT:
                    on_progress(DrawingProgress(step, total, frame[8:]))
                continue
            event = _read_event(message)
            if event is None or event[1].get("prompt_id") not in (None, prompt_id):
                continue
            kind, data = event
            if kind == "progress":
                step, total = int(data.get("value", 0)), int(data.get("max", 0))
                on_progress(DrawingProgress(step, total))
            elif kind == "execution_success" or (
                kind == "executing" and data.get("node") is None and "prompt_id" in data
            ):
                return
            elif kind == "execution_error":
                # the failing node's class and its first line
                lines = str(data.get("exception_message", "")).strip().splitlines()
                node = data.get("node_type") or data.get("node_id") or "a node"
                raise ProviderError(
                    f"ComfyUI failed in {node}: {lines[0] if lines else 'no reason given'}"
                )
            elif kind == "execution_interrupted":
                _stop_if(cancelled)
                raise ProviderError("ComfyUI interrupted the drawing.")

    def _poll(self, prompt_id: str, cancelled: threading.Event, server: str, http: Http) -> None:
        """Wait for the prompt in ComfyUI's history, where the websocket
        could not be opened: no progress, no preview. Raises
        DrawingStoppedError, and the error family."""
        started = time.monotonic()
        while time.monotonic() - started < _IDLE:
            _stop_if(cancelled)
            entry = self._read_history(prompt_id, server, http)
            if entry is not None:
                status = entry.get("status")
                if isinstance(status, dict) and status.get("status_str") == "error":
                    raise ProviderError("ComfyUI failed to draw the picture.")
                return
            cancelled.wait(1.0)
        raise UnreachableError("ComfyUI stopped answering.")

    def _fetch_picture(
        self, prompt_id: str, output: str, server: str, http: Http
    ) -> tuple[bytes, str]:
        """The picture the prompt saved — its output node's first, else
        any node's — and its media type."""
        entry = self._read_history(prompt_id, server, http)
        outputs = entry.get("outputs") if entry is not None else None
        if not isinstance(outputs, dict):
            raise ProviderError("ComfyUI answered without a picture.")
        ordered = [outputs.get(output), *(v for k, v in outputs.items() if k != output)]
        for node in ordered:
            images = node.get("images") if isinstance(node, dict) else None
            for image in images if isinstance(images, list) else ():
                if isinstance(image, dict) and isinstance(image.get("filename"), str):
                    query = urlencode(
                        {
                            "filename": image["filename"],
                            "subfolder": str(image.get("subfolder", "")),
                            "type": str(image.get("type", "output")),
                        }
                    )
                    data = http.get_bytes(f"{server}/view?{query}", timeout=_TIMEOUT)
                    if not data:
                        raise ProviderError("ComfyUI answered with an empty picture.")
                    media_type = mimetypes.guess_type(image["filename"])[0] or "image/png"
                    return data, media_type
        raise ProviderError("ComfyUI answered without a picture.")

    def _read_history(self, prompt_id: str, server: str, http: Http) -> dict[str, Any] | None:
        """The prompt's entry in ComfyUI's history; None until it has one."""
        answer = http.get(f"{server}/history/{quote(prompt_id, safe='')}", timeout=_TIMEOUT)
        entry = answer.get(prompt_id) if isinstance(answer, dict) else None
        return entry if isinstance(entry, dict) else None

    def _stop(self, prompt_id: str, server: str) -> None:
        """Interrupt the prompt where it runs and take it off the queue
        where it waits — best-effort: the stop stands whatever ComfyUI
        answers."""
        self._http.post(
            f"{server}/interrupt", {"prompt_id": prompt_id}, quiet=True, timeout=_TIMEOUT
        )
        self._http.post(f"{server}/queue", {"delete": [prompt_id]}, quiet=True, timeout=_TIMEOUT)


class ComfyUIClient(ProviderClient):
    id = "comfyui"
    label = "ComfyUI"
    locality = Locality.LOCAL
    models_class = ComfyUIWorkflows
    drawing_class = ComfyUIDrawing

    @classmethod
    def autoconfigure(cls) -> ProviderConfig:
        # The port of ComfyUI's source checkout and its portable build; the
        # desktop app's is looked for beside it while this one is kept.
        return ProviderConfig(name=cls.id, url=_local_urls()[0])


def _find_server(url: str, http: Http) -> str:
    """The url ComfyUI is asked at: its section's own; while it keeps the
    one it is founded with, the first local port a ComfyUI answers on — the
    desktop app listens on another than the rest — looked for anew at
    every call, so one restarted on the other is found. Raises
    UnreachableError where none answers."""
    local = _local_urls()
    if url != local[0]:
        return url
    for each in local:
        # ComfyUI's system report, read as ComfyUI writes it
        report = http.get(f"{each}/system_stats", quiet=True, timeout=_PROBE_TIMEOUT)
        if isinstance(report, dict) and isinstance(report.get("system"), dict):
            return each
    # named by the desktop app's port alone: the one most readers run
    raise UnreachableError(f"ComfyUI doesn't answer at {local[-1]}. Start it, or set its url.")


def _local_urls() -> tuple[str, ...]:
    """Where ComfyUI is looked for on the local engines' host, in order."""
    host = local_engines_host()
    return tuple(f"http://{host}:{port}" for port in _LOCAL_PORTS)


def _stop_if(cancelled: threading.Event) -> None:
    if cancelled.is_set():
        raise DrawingStoppedError("The drawing was stopped.")


def _read_event(message: WebSocketMessage) -> tuple[str, dict[str, Any]] | None:
    """A text message as ComfyUI's event: its type and data; None where it
    is not one."""
    try:
        event = json.loads(message.data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(event, dict) or not isinstance(event.get("type"), str):
        return None
    data = event.get("data")
    return event["type"], data if isinstance(data, dict) else {}


def _refusal(answer: dict[str, Any]) -> str:
    """What ComfyUI found wrong with a workflow it refused: each node's
    first error, its details cut before the long list of what it holds."""
    found: list[str] = []
    node_errors = answer.get("node_errors")
    for node in node_errors.values() if isinstance(node_errors, dict) else ():
        errors = node.get("errors") if isinstance(node, dict) else None
        for error in errors[:1] if isinstance(errors, list) else ():
            if isinstance(error, dict):
                details = str(error.get("details", "")).split(" not in ", 1)[0]
                message = str(error.get("message", "")).rstrip(".")
                found.append(f"{message} ({details})" if details else message)
    if not found:
        error = answer.get("error")
        found.append(str(error.get("message", "")) if isinstance(error, dict) else str(error))
    return "; ".join(found)
