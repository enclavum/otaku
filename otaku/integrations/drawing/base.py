"""Drawing, whatever the engine: an engine that draws (`DrawingEngine`),
bound to its subsection of the drawing section; what it can take
(`DrawingFacts`); what it is asked for a picture — its positive and
negative prompts, a shape (`DrawingAspect`), a seed and the pictures sent
along (`DrawingReference`) — as one request (`DrawingRequest`); what it
reports while it draws (`DrawingProgress`); and how a drawing ends: with
the picture (`DrawingResult`), or stopped by its asker
(`DrawingStoppedError`). No engine is named here: each is a module of its
own in this package."""

from __future__ import annotations

import enum
import math
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import ClassVar

from otaku.integrations.base import IntegrationError, IntegrationSink
from otaku.settings.integrations import IntegrationConfig

_SIZE_STEP = 64  # every engine's latent takes a multiple of this
_LONG_SIDE_RATIO = 4 / 3  # a portrait's height to its width, a landscape's width to its height


class DrawingEngine:
    """One engine, declared by its class — its `id` (its subsection's
    name, and the word a story chooses it by), its `label`, its fixed
    `endpoint` and the values its subsection is founded with
    (`defaults`) — and bound, as an instance, to its subsection: the
    `url` in force, the `api_key` and the `values` — and to the log its
    requests are written to (`integration_sink`), under its integration
    and its own `id`. What it takes (`facts`), a picture for a request
    (`draw`), and the memory it holds given back (`release`)."""

    id: ClassVar[str] = ""
    label: ClassVar[str] = ""
    endpoint: ClassVar[str] = ""
    defaults: ClassVar[Mapping[str, str]] = {}
    integration: ClassVar[str] = "drawing"  # the integration it is asked through, by its id

    def __init__(
        self, config: IntegrationConfig, *, integration_sink: IntegrationSink | None = None
    ) -> None:
        self.url = config.url or self.endpoint
        self.api_key = config.api_key
        self.values = config.values
        self._integration_sink = integration_sink

    @classmethod
    def default_section(cls) -> IntegrationConfig:
        """The engine's subsection as founded: its endpoint, no key, its
        default values."""
        return IntegrationConfig(name=cls.id, url=cls.endpoint, values=dict(cls.defaults))

    def value(self, name: str) -> str:
        """The subsection's value `name` as written, else its default,
        else ""."""
        return self.values.get(name, self.defaults.get(name, "")).strip()

    def facts(self) -> DrawingFacts:
        """What the engine takes as bound — read from its settings and
        files, never from the service."""
        raise NotImplementedError

    def draw(
        self,
        request: DrawingRequest,
        *,
        cancelled: threading.Event,
        on_progress: Callable[[DrawingProgress], None],
    ) -> DrawingResult:
        """The picture `request` asks for, `on_progress` told as it goes.
        Raises DrawingStoppedError once `cancelled` is set, the engine
        told to stop where it can be; IntegrationError where it could not
        draw."""
        raise NotImplementedError

    def release(self) -> None:
        """Give back the memory the engine holds between pictures, where it
        can; nothing where it cannot. Raises IntegrationError."""
        return None


@dataclass(frozen=True)
class DrawingFacts:
    """What an engine takes, as bound: how many reference pictures
    (`references`, 0 for none), and whether it takes a negative prompt,
    a size and a seed — what it lacks is warned about, never refused —
    and why it cannot draw at all (`problem`, "" where it can)."""

    references: int
    can_take_negative_prompt: bool
    can_set_size: bool
    can_set_seed: bool
    problem: str = ""


class DrawingAspect(enum.Enum):
    """The shape of a picture; `value` is the word a prompt answer and a
    frontend hold."""

    SQUARE = "square"
    PORTRAIT = "portrait"
    LANDSCAPE = "landscape"

    def size(self, area: int) -> tuple[int, int]:
        """The width and height of this shape at about `area` pixels, each
        a multiple of 64 — the long side four thirds of the short."""
        if self is DrawingAspect.SQUARE:
            side = _round_to_step(math.sqrt(area))
            return side, side
        short = _round_to_step(math.sqrt(area / _LONG_SIDE_RATIO))
        long = _round_to_step(math.sqrt(area * _LONG_SIDE_RATIO))
        return (short, long) if self is DrawingAspect.PORTRAIT else (long, short)


@dataclass(frozen=True)
class DrawingReference:
    """One picture sent along with a request: its bytes and its media
    type."""

    data: bytes
    media_type: str


@dataclass(frozen=True)
class DrawingRequest:
    """A picture as asked: the positive prompt, the negative prompt (""
    for none), its shape, the seed, and the pictures sent along, the most
    needed first — an engine that takes fewer sends the first it can."""

    positive_prompt: str
    negative_prompt: str = ""
    aspect: DrawingAspect = DrawingAspect.SQUARE
    seed: int = 0
    references: tuple[DrawingReference, ...] = ()


@dataclass(frozen=True)
class DrawingProgress:
    """How far a drawing is: the step and the steps in all, 0 of 0 where
    the engine has not said, and the picture so far where the engine
    sends one (JPEG or PNG bytes)."""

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


class DrawingStoppedError(IntegrationError):
    """The drawing was stopped by its asker before it ended."""


def _round_to_step(length: float) -> int:
    """`length` to the nearest multiple of 64, at least 64."""
    return max(_SIZE_STEP, round(length / _SIZE_STEP) * _SIZE_STEP)
