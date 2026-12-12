"""A scripted ComfyUI the real app draws by.

Scenario tests need a real drawing peer, not a real model: the unmodified
ComfyUI provider — its listing, its uploads, its WebSocket client and the
request log — talks to this server over HTTP and gets a picture at once.
It lists the workflows saved in it (`workflows`, by their path in its
workflows folder, the API format's Klein (`KLEIN`) as `klein.json` to
begin with) — held while `hold_listing` is set — and serves each as
saved. A queued prompt is drawn when it is let go (`hold`
keeps every prompt until `release`), its progress and a preview sent on
the WebSocket of the client that queued it — `pause` stopping it after
its first step and the preview, until `resume`; where the server serves
no WebSocket (`can_serve_websocket=False`), the client polls the history.
A prompt is refused, as ComfyUI refuses a workflow, while `refusal` holds
the node errors to answer. What it is sent is kept for assertions: every
POST's path and JSON in `posts`, every upload's name and bytes in
`uploads`, every prompt queued in `prompts`, every prompt stopped in
`interrupted`. The picture it draws is the fixture card's PNG
(`PICTURE`).
"""

import base64
import email.parser
import email.policy
import hashlib
import json
import queue
import struct
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote

_FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
PICTURE = (_FIXTURES / "seraphina.png").read_bytes()
# A Flux 2 Klein workflow in the API format: four reference pictures.
KLEIN: dict[str, Any] = json.loads((_FIXTURES / "comfyui" / "klein.json").read_text("utf-8"))
WORKFLOW = "klein.json"  # its path in the workflows folder, the drawing model's name
# A preview's bytes, as ComfyUI streams one while it draws.
PREVIEW = b"\xff\xd8preview\xff\xd9"
# What ComfyUI takes as optional of the classes the shipped workflows use
# — read from a ComfyUI's `/object_info` — every other input required.
OPTIONAL = {
    "CLIPLoader": ["device"],
    "ReferenceLatent": ["latent"],
    "TextEncodeQwenImageEditPlus": ["image1", "image2", "image3", "vae"],
}
STEPS = 2  # the steps every picture is drawn in
_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class DrawingServer:
    """The server, on a free localhost port from construction to `close`,
    at `url`."""

    def __init__(self, *, can_serve_websocket: bool = True) -> None:
        self.can_serve_websocket = can_serve_websocket
        self.workflows: dict[str, Any] = {WORKFLOW: KLEIN}
        self.hold_listing = threading.Event()  # set: the listing waits until cleared
        self.posts: list[tuple[str, Any]] = []
        self.uploads: list[tuple[str, bytes]] = []
        self.prompts: list[dict[str, Any]] = []
        self.interrupted: list[str] = []
        self.refusal: dict[str, Any] | None = None
        self.hold = threading.Event()  # set: prompts wait until `release`
        self.pause = threading.Event()  # set: a prompt stops midway until `resume`
        self._released = threading.Event()
        self._resumed = threading.Event()
        self._history: dict[str, dict[str, Any]] = {}
        self._sockets: dict[str, queue.Queue[tuple[int, bytes] | None]] = {}
        self._closed = threading.Event()
        self.queued = threading.Event()  # set once a prompt has been queued
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                pass  # quiet — test output belongs to the tests

            def do_GET(self) -> None:
                path, _, query = self.path.partition("?")
                if path == "/system_stats":
                    self._json({"system": {"os": "scripted"}})
                elif path == "/userdata" and "dir=workflows" in query:
                    while outer.hold_listing.is_set() and not outer._closed.is_set():
                        outer._closed.wait(0.02)
                    self._json(list(outer.workflows))
                elif path.startswith("/userdata/"):
                    saved = unquote(path.removeprefix("/userdata/")).removeprefix("workflows/")
                    if saved in outer.workflows:
                        self._json(outer.workflows[saved])
                    else:
                        self._json({"error": "Not found"}, status=404)
                elif path == "/object_info":
                    self._json({})
                elif path.startswith("/object_info/"):
                    name = path.removeprefix("/object_info/")
                    optional = {field: [] for field in OPTIONAL.get(name, [])}
                    self._json({name: {"input": {"required": {}, "optional": optional}}})
                elif path == "/ws" and outer.can_serve_websocket:
                    self._serve_socket(query.removeprefix("clientId="))
                elif path.startswith("/history/"):
                    prompt_id = path.removeprefix("/history/")
                    entry = outer._history.get(prompt_id)
                    self._json({prompt_id: entry} if entry is not None else {})
                elif path == "/view":
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(PICTURE)))
                    self.end_headers()
                    self.wfile.write(PICTURE)
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self) -> None:
                path = self.path.partition("?")[0]
                raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                if path == "/upload/image":
                    name, data = _image_of(self.headers.get("Content-Type", ""), raw)
                    outer.posts.append((path, None))
                    outer.uploads.append((name, data))
                    self._json({"name": name, "subfolder": "", "type": "input"})
                    return
                body = json.loads(raw or b"{}")
                outer.posts.append((path, body))
                if path == "/prompt":
                    if outer.refusal is not None:
                        self._json(outer.refusal, status=400)
                        return
                    prompt_id = uuid.uuid4().hex
                    outer.prompts.append(body)
                    outer.queued.set()
                    threading.Thread(
                        target=outer._draw, args=(prompt_id, body), daemon=True
                    ).start()
                    self._json({"prompt_id": prompt_id, "number": len(outer.prompts)})
                    return
                if path == "/interrupt":
                    outer.interrupted.append(str(body.get("prompt_id", "")))
                self._json({})

            def _json(self, payload: object, status: int = 200) -> None:
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _serve_socket(self, client_id: str) -> None:
                """The WebSocket handshake answered, then every frame queued
                for the client sent until it goes or the server closes."""
                key = self.headers.get("Sec-WebSocket-Key", "").encode("ascii")
                accept = base64.b64encode(hashlib.sha1(key + _GUID).digest()).decode()
                self.wfile.write(
                    "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                    f"Connection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode()
                )
                self.wfile.flush()
                frames: queue.Queue[tuple[int, bytes] | None] = queue.Queue()
                outer._sockets[client_id] = frames
                self.close_connection = True
                while not outer._closed.is_set():
                    try:
                        frame = frames.get(timeout=0.05)
                    except queue.Empty:
                        continue
                    if frame is None:
                        return
                    try:
                        self.wfile.write(_frame(*frame))
                        self.wfile.flush()
                    except (OSError, BrokenPipeError, ConnectionResetError):
                        return

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        serve = self._httpd.serve_forever
        threading.Thread(target=lambda: serve(poll_interval=0.01), daemon=True).start()

    def release(self) -> None:
        """Let every prompt held go on to be drawn."""
        self._released.set()

    def resume(self) -> None:
        """Let every prompt paused midway go on."""
        self._resumed.set()

    def close(self) -> None:
        self._closed.set()
        self._released.set()
        self._resumed.set()
        self._httpd.shutdown()
        self._httpd.server_close()

    def _draw(self, prompt_id: str, body: dict[str, Any]) -> None:
        """One prompt drawn: held while `hold` is set and nothing released
        it, its steps and a preview sent to its client, then the picture
        in the history under its SaveImage node — none where it was
        interrupted meanwhile."""
        if self.hold.is_set():
            while not self._released.wait(0.02):
                if prompt_id in self.interrupted or self._closed.is_set():
                    return
        if prompt_id in self.interrupted:
            return
        client = self._sockets.get(str(body.get("client_id", "")))
        for step in range(1, STEPS + 1):
            self._tell(client, {"type": "progress", "data": _progress(step, prompt_id)})
            if client is not None and step == 1:
                client.put((0x2, struct.pack(">II", 1, 1) + PREVIEW))
            if step == 1 and self.pause.is_set():
                while not self._resumed.wait(0.02):
                    if prompt_id in self.interrupted or self._closed.is_set():
                        return
        flow: dict[str, Any] = body.get("prompt", {})
        output = next(
            (node_id for node_id, node in flow.items() if node["class_type"] == "SaveImage"), "9"
        )
        image = {"filename": "otaku_00001_.png", "subfolder": "", "type": "output"}
        self._history[prompt_id] = {
            "status": {"status_str": "success"},
            "outputs": {output: {"images": [image]}},
        }
        self._tell(client, {"type": "executing", "data": {"node": None, "prompt_id": prompt_id}})

    @staticmethod
    def _tell(client: "queue.Queue[tuple[int, bytes] | None] | None", event: object) -> None:
        if client is not None:
            client.put((0x1, json.dumps(event).encode()))


def texts_of(prompt: dict[str, Any]) -> list[str]:
    """The texts a queued prompt's text encoders were given."""
    return [
        value
        for node in prompt["prompt"].values()
        for name in ("text", "prompt")
        if isinstance(value := node["inputs"].get(name), str)
    ]


def inputs_of(prompt: dict[str, Any], class_type: str) -> list[dict[str, Any]]:
    """The inputs of every node of `class_type` in a queued prompt."""
    return [
        node["inputs"] for node in prompt["prompt"].values() if node["class_type"] == class_type
    ]


def _progress(step: int, prompt_id: str) -> dict[str, Any]:
    return {"value": step, "max": STEPS, "prompt_id": prompt_id}


def _frame(opcode: int, payload: bytes) -> bytes:
    """One unmasked frame, as a server sends it."""
    head = bytes([0x80 | opcode])
    if len(payload) < 126:
        return head + bytes([len(payload)]) + payload
    if len(payload) < 1 << 16:
        return head + bytes([126]) + struct.pack(">H", len(payload)) + payload
    return head + bytes([127]) + struct.pack(">Q", len(payload)) + payload


def _image_of(content_type: str, raw: bytes) -> tuple[str, bytes]:
    """The uploaded picture of a multipart form: its file name and bytes."""
    head = f"Content-Type: {content_type}\r\n\r\n".encode()
    form = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(head + raw)
    for part in form.iter_parts():
        if part.get_filename():
            data = part.get_payload(decode=True)
            return str(part.get_filename()), data if isinstance(data, bytes) else b""
    return "", b""
