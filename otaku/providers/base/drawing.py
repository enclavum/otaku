"""The drawing half of a client, whatever the wire (`Drawing`): each
wire's half subclasses it, and a client names its own (`drawing_class`).
It says what a drawing model takes (`DrawingModelInfo`, asked by name —
the listing's rows say only that a model draws), draws a picture with
one, and gives back the memory the engine holds. What it is asked for a
picture — its prompts, a shape (`DrawingAspect`), a seed and the
pictures sent along (`DrawingReference`) — is one request
(`DrawingRequest`); what it reports while it draws, `DrawingProgress`;
and a drawing ends with the picture (`DrawingResult`), or stopped by its
asker (`DrawingStoppedError`). Every request a half sends is recorded
with the client's request sink, as a completion's is, its pictures
elided to their size; a picture's bytes are read from base64 (`decode`)
and its type from its first bytes (`sniff_media_type`).
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import enum
import math
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from otaku.providers.base.auth import ProviderAuth
from otaku.providers.errors import ProviderError
from otaku.providers.logging import RequestSink, Stats
from otaku.providers.transport.http import DRAWING_TIMEOUT, Cut, Http, StreamCut, ticking
from otaku.settings.providers import ProviderConfig

# Every side a multiple of this: the latents of the engines otaku drives
# take one (Flux 2's 16; Qwen's 8, read in 2x2 patches).
_SIZE_STEP = 16
# Each shape's width to its height, exact: a landscape's 16:9, the ratio
# the page sets a scene's picture in; a portrait's 3:4, upright.
_RATIOS = {"square": (1, 1), "landscape": (16, 9), "portrait": (3, 4)}
# A picture's type by its first bytes.
_SIGNATURES = ((b"\x89PNG", "image/png"), (b"\xff\xd8", "image/jpeg"), (b"RIFF", "image/webp"))
_PURPOSE = "drawing"  # what a drawing's request is recorded and filed under
_MEANWHILE_EVERY = 1.0  # how often a drawing waited on calls back meanwhile, in seconds


class Drawing:
    """The drawing half, built by the client from its section, its auth
    and its transport — the key in force riding every request — and the
    sink requests are recorded with. Each wire's half says what a model
    takes (`describe`), why one cannot draw as configured (`find_issue`)
    and draws (`draw`); recording a drawing's request and how it ended
    (`_recorded`), and sending one that answers with the picture
    (`_post_picture`), are the base's."""

    def __init__(
        self,
        config: ProviderConfig,
        auth: ProviderAuth,
        http: Http,
        *,
        request_sink: RequestSink | None = None,
    ) -> None:
        self._config = config
        self._auth = auth
        self._http = http
        self._request_sink = request_sink

    def describe(self, name: str) -> DrawingModelInfo:
        """What the drawing model `name` takes, asked of the service where
        it says. Raises the error family for a name it has none of, and
        where it cannot be asked."""
        raise NotImplementedError

    def find_issue(self, name: str) -> str:
        """Why the model `name` cannot draw as configured — read from the
        section and the key alone, nothing asked; "" where it may."""
        return ""

    def draw(
        self,
        name: str,
        request: DrawingRequest,
        *,
        cancelled: threading.Event,
        on_progress: Callable[[DrawingProgress], None],
    ) -> DrawingResult:
        """The picture `request` asks for, drawn by the model `name`,
        `on_progress` told as it goes where the wire tells it. Raises
        DrawingStoppedError once `cancelled` is set, the error family where
        it could not draw."""
        raise NotImplementedError

    def release(self) -> None:
        """Give back the memory the engine holds between pictures, where it
        can; nothing where it cannot. Raises the error family."""
        return None

    def _post_picture(
        self,
        url: str,
        body: dict[str, Any],
        *,
        logged: dict[str, Any],
        cancelled: threading.Event,
        find_picture: Callable[[object], tuple[bytes, str] | None],
        meanwhile: Callable[[], None] | None = None,
    ) -> tuple[bytes, str]:
        """The picture a POST of `body` to `url` answers with, as
        `find_picture` reads it from the answer, and its media type —
        recorded as `logged` (`_recorded`). Waited on while `cancelled` is
        watched, a stop cutting the request, and `meanwhile` called every
        second, what it raises passed over. Raises DrawingStoppedError, and
        the error family — an answer without a picture among it."""
        http = self._http.within(DRAWING_TIMEOUT, _PURPOSE)
        cut = Cut()
        called = time.monotonic()

        def watch() -> bool:
            nonlocal called
            if meanwhile is not None and time.monotonic() - called >= _MEANWHILE_EVERY:
                called = time.monotonic()
                meanwhile()
            return not cancelled.is_set()

        with self._recorded(logged) as drawn:
            try:
                answer = ticking(lambda: http.post(url, body, cut=cut), watch, cut)
            except StreamCut:
                raise DrawingStoppedError("The drawing was stopped.") from None
            picture = find_picture(answer)
            if picture is None:
                error = ProviderError(f"The answer from {self._config.name} holds no picture.")
                http.record(error)
                raise error
            drawn.note(*picture)
            return picture

    @contextlib.contextmanager
    def _recorded(self, logged: dict[str, Any]) -> Iterator[_Drawn]:
        """One drawing recorded with the request sink: its request as
        `logged`, its pictures elided, before it goes, and how it ended once
        it has — drawn, the picture the yielded note was told; stopped, or
        failed, with the provider's sentence."""
        name = self._config.name
        sink = self._request_sink
        request_id = sink.record_request(name, _PURPOSE, logged) if sink is not None else ""
        drawn = _Drawn()
        stats = Stats()
        status = "ok"
        start = time.monotonic()
        try:
            yield drawn
        except DrawingStoppedError:
            status = "cancelled"
            raise
        except Exception as e:
            # The provider's sentence where there is one; a bug's type name.
            status = f"failed: {e if isinstance(e, ProviderError) else type(e).__name__}"
            raise
        finally:
            stats.total_seconds = time.monotonic() - start
            if sink is not None and request_id:
                sink.record_response(
                    name, _PURPOSE, request_id, status=status, stats=stats, text=drawn.text
                )


@dataclass(frozen=True)
class DrawingModelInfo:
    """What a drawing model takes, as its half says it: the engine's own
    name for it, what to call it and what the service calls it beside
    ("" where it says no more); how many reference pictures (0 for none),
    and whether a negative prompt, a size and a seed — what it lacks
    warned about, never refused — and why it cannot draw ("" where it
    can)."""

    name: str
    label: str
    references: int
    can_take_negative_prompt: bool
    can_set_size: bool
    can_set_seed: bool
    title: str = ""
    issue: str = ""


class DrawingAspect(enum.Enum):
    """The shape of a picture; `value` is the word a stored request, a
    story's setting and a frontend hold."""

    SQUARE = "square"
    PORTRAIT = "portrait"
    LANDSCAPE = "landscape"

    @classmethod
    def from_value(cls, value: object) -> DrawingAspect | None:
        """The shape a word names; None for any other."""
        return next((each for each in cls if each.value == value), None)

    @property
    def ratio(self) -> tuple[int, int]:
        """Its width to its height, exact: a landscape's (16, 9)."""
        return _RATIOS[self.value]

    def size(self, area: int) -> tuple[int, int]:
        """The width and height of this shape nearest `area` pixels, in its
        exact ratio, each side a multiple of 16 — at a megapixel, a
        landscape 1280x720, a portrait 864x1152, a square 1024x1024."""
        width, height = self.ratio
        # the smallest size of the ratio whose sides are both multiples
        unit = math.lcm(
            _SIZE_STEP // math.gcd(_SIZE_STEP, width), _SIZE_STEP // math.gcd(_SIZE_STEP, height)
        )
        times = max(1, round(math.sqrt(area / (width * height)) / unit))
        return width * unit * times, height * unit * times


@dataclass(frozen=True)
class DrawingReference:
    """One picture sent along with a request: its bytes and its media
    type."""

    data: bytes
    media_type: str

    @property
    def data_uri(self) -> str:
        """The picture as a data URI."""
        return f"data:{self.media_type};base64," + base64.b64encode(self.data).decode("ascii")

    @property
    def elided_data_uri(self) -> str:
        """The data URI as the request log keeps a picture: its bytes a
        note of their size (`logging.RequestLog.elide_pictures`, the
        twin)."""
        encoded = len(base64.b64encode(self.data))
        return f"data:{self.media_type};base64,<{encoded:,} chars elided>"


@dataclass(frozen=True)
class DrawingRequest:
    """A picture as asked: the positive prompt, the negative prompt (""
    for none), its shape, the seed, and the pictures sent along, the most
    needed first — a model that takes fewer is sent the first it can."""

    positive_prompt: str
    negative_prompt: str = ""
    aspect: DrawingAspect = DrawingAspect.SQUARE
    seed: int = 0
    references: tuple[DrawingReference, ...] = ()


@dataclass(frozen=True)
class DrawingProgress:
    """How far a drawing is: the step and the steps in all, 0 of 0 where
    the engine has not said, and the picture so far where it sends one
    (JPEG or PNG bytes)."""

    step: int
    total: int
    preview: bytes | None = None


@dataclass(frozen=True)
class DrawingResult:
    """A picture as drawn: its bytes and media type, and how many of the
    request's references the engine was sent."""

    data: bytes
    media_type: str
    references: int


class DrawingStoppedError(ProviderError):
    """The drawing was stopped by its asker before it ended."""


class _Drawn:
    """What a recorded drawing came to, as the request log keeps it: the
    picture's type and size, told once it is drawn."""

    def __init__(self) -> None:
        self.text = ""

    def note(self, data: bytes, media_type: str) -> None:
        """The picture drawn."""
        self.text = f"{media_type}, {len(data):,} bytes"


def decode(value: object) -> bytes | None:
    """A picture's bytes from its base64, a data URI's included; None for
    anything else."""
    if not isinstance(value, str) or not value:
        return None
    _, _, encoded = value.rpartition(",")  # a data URI's head, where it has one
    try:
        return base64.b64decode(encoded, validate=True) or None
    except (binascii.Error, ValueError):
        return None


def sniff_media_type(data: bytes) -> str:
    """A picture's media type by its first bytes; PNG where they say
    none."""
    return next((kind for start, kind in _SIGNATURES if data.startswith(start)), "image/png")
