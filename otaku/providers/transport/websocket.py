"""A WebSocket client of the smallest kind a drawing engine needs to
follow its server's events: a connection opened over a socket (TLS for
`wss`, and for `https`, which is read as it), messages read as they come
— text and binary, fragments joined, pings answered — and a close. It
sends no message of its own; no extension, no subprotocol (RFC 6455)."""

import base64
import contextlib
import hashlib
import os
import socket
import ssl
import struct
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"  # RFC 6455's, for the handshake's answer
_MAX_HEADER = 64 * 1024
_MAX_MESSAGE = 64 * 1024 * 1024  # far above any event a server sends
_TEXT, _BINARY, _CLOSE, _PING, _PONG = 0x1, 0x2, 0x8, 0x9, 0xA


class WebSocketError(Exception):
    """The connection could not be opened, broke, or was closed."""


@dataclass(frozen=True)
class WebSocketMessage:
    """One message as it came: its bytes, and whether it is text (UTF-8)
    or binary."""

    data: bytes
    is_text: bool


class WebSocket:
    """One open connection: `receive` its messages, `close` it."""

    def __init__(self, url: str, *, headers: Mapping[str, str], timeout: float) -> None:
        """Open the connection to `url` (`ws`, `wss`, `http` or `https`)
        with `headers` beside the handshake's own, waiting `timeout`
        seconds at most. Raises WebSocketError."""
        parts = urlsplit(url)
        secure = parts.scheme in ("wss", "https")
        host = parts.hostname or ""
        port = parts.port or (443 if secure else 80)
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        try:
            raw = socket.create_connection((host, port), timeout=timeout)
            self._sock: socket.socket = (
                ssl.create_default_context().wrap_socket(raw, server_hostname=host)
                if secure
                else raw
            )
            lines = [
                f"GET {target} HTTP/1.1",
                f"Host: {parts.netloc}",
                "Upgrade: websocket",
                "Connection: Upgrade",
                f"Sec-WebSocket-Key: {key}",
                "Sec-WebSocket-Version: 13",
                *(f"{name}: {value}" for name, value in headers.items()),
            ]
            self._sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
            self._buffer = self._read_handshake(key)
        except OSError as e:
            raise WebSocketError(f"could not connect ({e})") from e
        self._fragments: list[bytes] = []
        self._fragment_is_text = False

    def receive(self, timeout: float) -> WebSocketMessage | None:
        """The next message, waiting `timeout` seconds at most; None where
        none came in time. Raises WebSocketError where the connection broke
        or was closed."""
        self._sock.settimeout(timeout)
        while True:
            frame = self._frame()
            if frame is None:
                try:
                    chunk = self._sock.recv(65536)
                except TimeoutError:
                    return None
                except OSError as e:
                    raise WebSocketError(f"the connection broke ({e})") from e
                if not chunk:
                    raise WebSocketError("the connection was closed")
                self._buffer += chunk
                continue
            final, opcode, payload = frame
            if opcode == _PING:
                self._send(_PONG, payload)
            elif opcode == _CLOSE:
                self._send(_CLOSE, payload[:2])
                raise WebSocketError("the connection was closed")
            elif opcode in (_TEXT, _BINARY, 0x0):
                if opcode != 0x0:
                    self._fragments = []
                    self._fragment_is_text = opcode == _TEXT
                self._fragments.append(payload)
                if sum(len(f) for f in self._fragments) > _MAX_MESSAGE:
                    raise WebSocketError("a message was too large")
                if final:
                    data = b"".join(self._fragments)
                    self._fragments = []
                    return WebSocketMessage(data, self._fragment_is_text)

    def close(self) -> None:
        """Close the connection, saying so where it still can."""
        with contextlib.suppress(OSError):
            self._send(_CLOSE, struct.pack("!H", 1000))
        with contextlib.suppress(OSError):
            self._sock.close()

    def _read_handshake(self, key: str) -> bytes:
        """Read the server's answer to the handshake and check it; what
        came after it, already frames. Raises WebSocketError."""
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = self._sock.recv(4096)
            if not chunk or len(data) > _MAX_HEADER:
                raise WebSocketError("the server did not answer the handshake")
            data += chunk
        head, _, rest = data.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        status = lines[0].split(" ", 2)
        if len(status) < 2 or status[1] != "101":
            raise WebSocketError(f"the server answered {' '.join(status[1:]) or 'nothing'}")
        fields = {
            name.strip().lower(): value.strip()
            for name, _, value in (line.partition(":") for line in lines[1:])
        }
        expected = base64.b64encode(hashlib.sha1(key.encode("ascii") + _GUID).digest())
        if fields.get("sec-websocket-accept", "").encode("ascii") != expected:
            raise WebSocketError("the server's handshake answer did not match")
        return rest

    def _frame(self) -> tuple[bool, int, bytes] | None:
        """The first whole frame in the buffer, taken out of it — whether it
        is a message's last, its opcode and its payload; None where the
        buffer holds no whole frame yet."""
        buffer = self._buffer
        if len(buffer) < 2:
            return None
        final = bool(buffer[0] & 0x80)
        opcode = buffer[0] & 0x0F
        masked = bool(buffer[1] & 0x80)
        length = buffer[1] & 0x7F
        at = 2
        if length == 126:
            if len(buffer) < at + 2:
                return None
            (length,) = struct.unpack("!H", buffer[at : at + 2])
            at += 2
        elif length == 127:
            if len(buffer) < at + 8:
                return None
            (length,) = struct.unpack("!Q", buffer[at : at + 8])
            at += 8
        if length > _MAX_MESSAGE:
            raise WebSocketError("a message was too large")
        mask = b""
        if masked:
            if len(buffer) < at + 4:
                return None
            mask = buffer[at : at + 4]
            at += 4
        if len(buffer) < at + length:
            return None
        payload = buffer[at : at + length]
        if masked:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self._buffer = buffer[at + length :]
        return final, opcode, payload

    def _send(self, opcode: int, payload: bytes) -> None:
        """Send one frame, masked as a client's must be. Control frames
        only: their payload is under 126 bytes."""
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self._sock.sendall(bytes([0x80 | opcode, 0x80 | len(payload)]) + mask + masked)
