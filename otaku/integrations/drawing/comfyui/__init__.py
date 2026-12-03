"""ComfyUI as a drawing engine: a picture drawn by a workflow in
ComfyUI's API format — one otaku ships, by its name (`workflows/`), or
the reader's own file — the same code reading both
(`comfyui.workflow`). Its subsection of integrations.toml,
`[drawing.comfyui]`, holds the url, a key where ComfyUI sits behind one,
the workflow, and the model's file where it is to replace the
workflow's own. While the url is the one the subsection was founded
with, ComfyUI is looked for on both ports it listens on locally — its
own and its desktop app's — before every call; a url the reader wrote
is asked as written.

One picture is: the references uploaded (`/upload/image`), the workflow
filled and the reference branches not used pruned, the prompt queued
(`/prompt`, previews asked for this prompt alone), its progress and
previews followed on the websocket — the history polled where the
websocket cannot be opened — and the picture fetched (`/history`,
`/view`). A stop interrupts it (`/interrupt`) or takes it off the queue
(`/queue`); the memory ComfyUI holds is given back on its own call
(`/free`). Every POST is written to the integrations log, its body as sent —
an upload's picture by its name, type and size; what ComfyUI is only
asked to read (the history polled, a probe, a class's inputs, the
picture fetched) is not."""

import contextlib
import hashlib
import json
import mimetypes
import threading
import time
import uuid
from collections.abc import Callable
from importlib.resources import files
from pathlib import Path
from typing import Any

import httpx

from otaku.integrations.base import (
    IntegrationError,
    IntegrationSink,
    RequestRecorder,
)
from otaku.integrations.drawing.base import (
    DrawingEngine,
    DrawingFacts,
    DrawingProgress,
    DrawingReference,
    DrawingRequest,
    DrawingResult,
    DrawingStoppedError,
)
from otaku.integrations.drawing.comfyui.workflow import (
    Slots,
    Workflow,
    WorkflowError,
    area_of,
    fill,
    find_slots,
    prune,
)
from otaku.integrations.drawing.websocket import WebSocket, WebSocketError, WebSocketMessage
from otaku.settings.integrations import IntegrationConfig

SHIPPED_WORKFLOWS = ("klein", "qwen-fp8", "qwen-gguf")  # by name
_TIMEOUT = 30.0  # the longest one HTTP call is waited on
_IDLE = 15 * 60.0  # the longest a drawing may go without a word: a big model loads for minutes
_TICK = 0.5  # how often a wait looks at the stop
_PREVIEW_EVENT = 1  # a binary message's event: a preview picture
_PREVIEW_METHOD = "auto"  # asked of every prompt: ComfyUI's own default is none
# Where ComfyUI is looked for on this machine while its subsection keeps the
# default url: the port of the source checkout and the portable build,
# then the desktop app's.
_LOCAL_URLS = ("http://127.0.0.1:8188", "http://127.0.0.1:8000")
_PROBE_TIMEOUT = 2.0  # a local server answers at once or is not there


class ComfyUI(DrawingEngine):
    """ComfyUI, bound to its subsection: its url, its key, the workflow
    (`workflow`: a shipped one's name or a file's path) and the model
    file replacing the workflow's (`model`, "" for its own)."""

    id = "comfyui"
    label = "ComfyUI"
    endpoint = _LOCAL_URLS[0]
    defaults = {"workflow": "klein", "model": ""}  # noqa: RUF012 — read, never written

    def __init__(
        self, config: IntegrationConfig, *, integration_sink: IntegrationSink | None = None
    ) -> None:
        super().__init__(config, integration_sink=integration_sink)
        self._at = self.url  # where the call in hand asks: `_server`'s answer
        self._optional: dict[str, frozenset[str]] = {}  # a class's optional inputs, as asked
        self._workflow: Workflow = {}
        self._slots: Slots | None = None
        self._problem = ""
        try:
            self._workflow = read_workflow(self.value("workflow"))
            self._slots = find_slots(self._workflow)
        except WorkflowError as e:
            self._problem = f"the workflow {self.value('workflow')!r} cannot be used: {e}"

    def facts(self) -> DrawingFacts:
        slots = self._slots
        if slots is None:
            return DrawingFacts(0, False, False, False, problem=self._problem)
        return DrawingFacts(
            references=len(slots.references),
            can_take_negative_prompt=slots.negative_prompt is not None,
            can_set_size=bool(slots.sizes),
            can_set_seed=slots.seed is not None,
        )

    def draw(
        self,
        request: DrawingRequest,
        *,
        cancelled: threading.Event,
        on_progress: Callable[[DrawingProgress], None],
    ) -> DrawingResult:
        slots = self._slots
        if slots is None:
            raise IntegrationError(self._problem)
        self._at = self._server()
        sent = request.references[: len(slots.references)]
        client_id = uuid.uuid4().hex
        socket = self._open_socket(client_id)
        prompt_id = ""
        try:
            names = tuple(self._upload(reference) for reference in sent)
            _stop_if(cancelled)
            area = area_of(self._workflow, slots)
            flow = fill(
                self._workflow,
                slots,
                positive_prompt=request.positive_prompt,
                negative_prompt=request.negative_prompt,
                seed=request.seed,
                size=request.aspect.size(area) if area else None,
                model=self.value("model"),
                references=names,
            )
            unused = slots.references[len(names) :]
            if unused:
                flow = self._prune(flow, slots, unused)
            prompt_id = self._queue(flow, client_id)
            if socket is not None:
                self._follow(socket, prompt_id, cancelled, on_progress)
            else:
                self._poll(prompt_id, cancelled)
            data, media_type = self._picture(prompt_id, slots.output)
        except DrawingStoppedError:
            if prompt_id:
                self._stop(prompt_id)
            raise
        finally:
            if socket is not None:
                socket.close()
        return DrawingResult(data, media_type, references=len(sent))

    def release(self) -> None:
        self._at = self._server()
        reply = self._post("/free", body={"unload_models": True, "free_memory": True})
        if not reply.is_success:
            raise IntegrationError(f"ComfyUI answered {reply.status_code}")

    def _server(self) -> str:
        """The url ComfyUI is asked at: the subsection's own; while it keeps
        the default, the first local port a ComfyUI answers on — the
        desktop app listens on another than the rest — looked for anew at
        every call, so one restarted on the other is found. Raises
        IntegrationError where none answers."""
        if self.url != self.endpoint:
            return self.url
        for url in _LOCAL_URLS:
            if _is_comfyui(url, self._headers()):
                return url
        raise IntegrationError(
            f"ComfyUI answers at neither {' nor '.join(_LOCAL_URLS)}: start it, "
            "or set its url in integrations.toml's [drawing.comfyui]"
        )

    # ---------- one picture ----------

    def _open_socket(self, client_id: str) -> WebSocket | None:
        """The websocket ComfyUI reports this client's prompts on; None
        where it cannot be opened — the history is polled then."""
        try:
            return WebSocket(
                f"{self._at}/ws?clientId={client_id}", headers=self._headers(), timeout=_TIMEOUT
            )
        except WebSocketError:
            return None

    def _upload(self, reference: DrawingReference) -> str:
        """The reference uploaded to ComfyUI's input folder, named by its
        bytes — the same picture is one file — and the name ComfyUI keeps
        it under."""
        extension = mimetypes.guess_extension(reference.media_type) or ".png"
        name = f"otaku-{hashlib.sha256(reference.data).hexdigest()[:24]}{extension}"
        reply = self._post(
            "/upload/image",
            form={"overwrite": "true", "type": "input"},
            files={"image": (name, reference.data, reference.media_type)},
        )
        answer = _json_of(reply, "upload a picture")
        stored = answer.get("name") if isinstance(answer, dict) else None
        if not isinstance(answer, dict) or not isinstance(stored, str):
            raise IntegrationError("ComfyUI did not say where it kept a picture")
        subfolder = answer.get("subfolder")
        return f"{subfolder}/{stored}" if isinstance(subfolder, str) and subfolder else stored

    def _prune(self, flow: Workflow, slots: Slots, unused: tuple[str, ...]) -> Workflow:
        try:
            return prune(flow, slots, unused, self._is_optional)
        except WorkflowError as e:
            raise IntegrationError(f"the workflow cannot draw this picture: {e}") from e

    def _is_optional(self, class_type: str, name: str) -> bool:
        """Whether a node of `class_type` takes the input `name` as
        optional — asked of ComfyUI once per class."""
        if class_type not in self._optional:
            answer = self._get(f"/object_info/{class_type}")
            info = answer.get(class_type) if isinstance(answer, dict) else None
            inputs = info.get("input") if isinstance(info, dict) else None
            optional = inputs.get("optional") if isinstance(inputs, dict) else None
            self._optional[class_type] = frozenset(optional or ())
        return name in self._optional[class_type]

    def _queue(self, flow: Workflow, client_id: str) -> str:
        """Queue the prompt; its id. Raises IntegrationError with what
        ComfyUI found wrong where it refused it."""
        body: dict[str, object] = {
            "prompt": flow,
            "client_id": client_id,
            "extra_data": {"preview_method": _PREVIEW_METHOD},
        }
        reply = self._post("/prompt", body=body)
        try:
            answer = reply.json()
        except ValueError:
            answer = None
        if reply.status_code == 400 and isinstance(answer, dict):
            raise IntegrationError(f"ComfyUI refused the workflow: {_refusal(answer)}")
        answer = _json_of(reply, "queue the workflow")
        prompt_id = answer.get("prompt_id") if isinstance(answer, dict) else None
        if not isinstance(prompt_id, str):
            raise IntegrationError("ComfyUI did not queue the workflow")
        return prompt_id

    def _follow(
        self,
        socket: WebSocket,
        prompt_id: str,
        cancelled: threading.Event,
        on_progress: Callable[[DrawingProgress], None],
    ) -> None:
        """Follow the prompt on the websocket until it ends, telling
        `on_progress` each step and each preview. Raises DrawingStoppedError,
        IntegrationError."""
        step, total = 0, 0
        heard = time.monotonic()
        while True:
            _stop_if(cancelled)
            try:
                message = socket.receive(_TICK)
            except WebSocketError as e:
                raise IntegrationError(f"ComfyUI's connection broke ({e})") from e
            if message is None:
                if time.monotonic() - heard > _IDLE:
                    raise IntegrationError("ComfyUI stopped answering")
                continue
            heard = time.monotonic()
            if not message.is_text:
                preview = _preview_of(message)
                if preview is not None:
                    on_progress(DrawingProgress(step, total, preview))
                continue
            event = _event_of(message)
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
                raise IntegrationError(_failure(data))
            elif kind == "execution_interrupted":
                _stop_if(cancelled)
                raise IntegrationError("ComfyUI interrupted the drawing")

    def _poll(self, prompt_id: str, cancelled: threading.Event) -> None:
        """Wait for the prompt in ComfyUI's history, where the websocket
        could not be opened: no progress, no preview. Raises
        DrawingStoppedError, IntegrationError."""
        started = time.monotonic()
        while time.monotonic() - started < _IDLE:
            _stop_if(cancelled)
            entry = self._history(prompt_id)
            if entry is not None:
                status = entry.get("status")
                if isinstance(status, dict) and status.get("status_str") == "error":
                    raise IntegrationError("ComfyUI failed to draw the picture")
                return
            cancelled.wait(1.0)
        raise IntegrationError("ComfyUI stopped answering")

    def _picture(self, prompt_id: str, output: str) -> tuple[bytes, str]:
        """The picture the prompt saved — its output node's first, else
        any node's — and its media type."""
        entry = self._history(prompt_id)
        outputs = entry.get("outputs") if entry is not None else None
        if not isinstance(outputs, dict):
            raise IntegrationError("ComfyUI answered without a picture")
        ordered = [outputs.get(output), *(v for k, v in outputs.items() if k != output)]
        for node in ordered:
            images = node.get("images") if isinstance(node, dict) else None
            for image in images if isinstance(images, list) else ():
                if isinstance(image, dict) and isinstance(image.get("filename"), str):
                    data = self._get_bytes(
                        "/view",
                        {
                            "filename": image["filename"],
                            "subfolder": str(image.get("subfolder", "")),
                            "type": str(image.get("type", "output")),
                        },
                    )
                    media_type = mimetypes.guess_type(image["filename"])[0] or "image/png"
                    return data, media_type
        raise IntegrationError("ComfyUI answered without a picture")

    def _history(self, prompt_id: str) -> dict[str, Any] | None:
        """The prompt's entry in ComfyUI's history; None until it has one."""
        answer = self._get(f"/history/{prompt_id}")
        entry = answer.get(prompt_id) if isinstance(answer, dict) else None
        return entry if isinstance(entry, dict) else None

    def _stop(self, prompt_id: str) -> None:
        """Interrupt the prompt where it runs and take it off the queue
        where it waits — best-effort: the stop stands whatever ComfyUI
        answers."""
        stops: tuple[tuple[str, dict[str, object]], ...] = (
            ("/interrupt", {"prompt_id": prompt_id}),
            ("/queue", {"delete": [prompt_id]}),
        )
        for path, body in stops:
            with contextlib.suppress(IntegrationError):
                self._post(path, body=body)

    # ---------- HTTP ----------

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def _get(self, path: str) -> object:
        try:
            reply = httpx.get(f"{self._at}{path}", headers=self._headers(), timeout=_TIMEOUT)
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise IntegrationError(f"could not reach ComfyUI at {self._at} ({e})") from e
        return _json_of(reply, "answer")

    def _get_bytes(self, path: str, params: dict[str, str]) -> bytes:
        try:
            reply = httpx.get(
                f"{self._at}{path}", params=params, headers=self._headers(), timeout=_TIMEOUT
            )
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise IntegrationError(f"could not reach ComfyUI at {self._at} ({e})") from e
        if not reply.is_success or not reply.content:
            raise IntegrationError(f"ComfyUI answered {reply.status_code} for the picture")
        return reply.content

    def _post(
        self,
        path: str,
        *,
        body: dict[str, object] | None = None,
        form: dict[str, str] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
    ) -> httpx.Response:
        """POST to ComfyUI — a JSON `body`, or a `form` with `files`, each
        its name, bytes and type — the request and the response recorded
        to the integrations log under drawing and ComfyUI, a file by its
        name, type and size; the response, whatever its status. Raises
        IntegrationError where ComfyUI cannot be reached."""
        url = f"{self._at}{path}"
        request: dict[str, object] = {"method": "POST", "url": url}
        if body is not None:
            request["json"] = body
        if form:
            request["form"] = form
        if files:
            request["files"] = {
                field: {"name": name, "media_type": media_type, "size": len(data)}
                for field, (name, data, media_type) in files.items()
            }
        try:
            with RequestRecorder(
                self.integration,
                request,
                drawing_engine=self.id,
                integration_sink=self._integration_sink,
            ) as recorder:
                reply = httpx.post(
                    url,
                    json=body,
                    data=form,
                    files=files,
                    headers=self._headers(),
                    timeout=_TIMEOUT,
                )
                recorder.record_response(
                    reply.status_code, reply.headers.get("content-type", ""), reply.content
                )
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise IntegrationError(f"could not reach ComfyUI at {self._at} ({e})") from e
        return reply


def read_workflow(name: str) -> Workflow:
    """The workflow `name` stands for: a shipped one by its name, else a
    file's path, `~` taken as home. Raises WorkflowError."""
    if name in SHIPPED_WORKFLOWS:
        text = (files(__name__) / "workflows" / f"{name}.json").read_text(encoding="utf-8")
    else:
        path = Path(name).expanduser()
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError as e:
            raise WorkflowError("there is no such file") from e
        except (OSError, UnicodeDecodeError) as e:
            raise WorkflowError(f"it could not be read ({e})") from e
    try:
        workflow = json.loads(text)
    except ValueError as e:
        raise WorkflowError(f"it is not JSON ({e})") from e
    if not isinstance(workflow, dict):
        raise WorkflowError("it is not a ComfyUI workflow in the API format")
    return {str(node_id): node for node_id, node in workflow.items()}


def _is_comfyui(url: str, headers: dict[str, str]) -> bool:
    """Whether a ComfyUI answers at `url`: its system report, read as
    ComfyUI writes it."""
    try:
        reply = httpx.get(f"{url}/system_stats", headers=headers, timeout=_PROBE_TIMEOUT)
        report = reply.json() if reply.is_success else None
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        return False
    return isinstance(report, dict) and isinstance(report.get("system"), dict)


def _stop_if(cancelled: threading.Event) -> None:
    if cancelled.is_set():
        raise DrawingStoppedError("the drawing was stopped")


def _json_of(reply: httpx.Response, what: str) -> object:
    """The JSON of a successful reply. Raises IntegrationError naming
    `what` ComfyUI was asked to do."""
    if reply.status_code == 401:
        raise IntegrationError("the key is not valid")
    if not reply.is_success:
        raise IntegrationError(f"ComfyUI answered {reply.status_code} when asked to {what}")
    try:
        return reply.json()
    except ValueError as e:
        raise IntegrationError("ComfyUI's answer was not JSON") from e


def _event_of(message: WebSocketMessage) -> tuple[str, dict[str, Any]] | None:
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


def _preview_of(message: WebSocketMessage) -> bytes | None:
    """A binary message's picture where it is a preview: after its event
    and its format, four bytes each."""
    if len(message.data) <= 8 or int.from_bytes(message.data[:4], "big") != _PREVIEW_EVENT:
        return None
    return message.data[8:]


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


def _failure(data: dict[str, Any]) -> str:
    """What failed in a drawing, as ComfyUI reported it: the node's class
    and its first line."""
    message = str(data.get("exception_message", "")).strip().splitlines()
    node = data.get("node_type") or data.get("node_id") or "a node"
    return f"ComfyUI failed in {node}: {message[0] if message else 'no reason given'}"
