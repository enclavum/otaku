"""Drawing, whatever the engine: an engine that draws (`DrawingEngine`),
bound to its subsection of the drawing section, and the presets it
offers, each a way it draws — what one is and what it can take
(`DrawingPresetInfo`); what it is asked for a picture — its positive and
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

# Every side a multiple of this: the latents of the engines otaku drives
# take one (Flux 2's 16; Qwen's 8, read in 2x2 patches).
_SIZE_STEP = 16
# Each shape's width to its height, exact: a landscape's 16:9, the ratio
# the page sets a scene's picture in; a portrait's 3:4, upright.
_RATIOS = {"square": (1, 1), "landscape": (16, 9), "portrait": (3, 4)}


class DrawingEngine:
    """One engine, declared by its class — its `id` (its subsection's
    name, and the first part of its presets'), its `label`, its fixed
    `endpoint` and the values its subsection is founded with
    (`defaults`) — and bound, as an instance, to its subsection: the
    `url` in force, the `api_key` and the `values` — and to the log its
    requests are written to (`integration_sink`), under its integration
    and its own `id`. The presets it offers, each a way it draws as it
    understands one (`presets`); what a preset is and takes
    (`describe`), a picture drawn by one (`draw`), and the memory it
    holds given back (`release`)."""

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

    def presets(self) -> tuple[str, ...]:
        """Its presets by its own names for them (`klein`), in the order a
        frontend offers them — read from its settings and files, never
        from the service."""
        raise NotImplementedError

    def describe(self, preset: str) -> DrawingPresetInfo:
        """What its preset named `preset` is and takes as bound — read
        from its settings and files, never from the service. Raises
        IntegrationError for a name none of its presets has."""
        raise NotImplementedError

    def draw(
        self,
        preset: str,
        request: DrawingRequest,
        *,
        cancelled: threading.Event,
        on_progress: Callable[[DrawingProgress], None],
    ) -> DrawingResult:
        """The picture `request` asks for, drawn by its preset named
        `preset`, `on_progress` told as it goes. Raises
        DrawingStoppedError once `cancelled` is set, the engine told to
        stop where it can be; IntegrationError for a name none of its
        presets has, and where it could not draw."""
        raise NotImplementedError

    def release(self) -> None:
        """Give back the memory the engine holds between pictures, where it
        can; nothing where it cannot. Raises IntegrationError."""
        return None


@dataclass(frozen=True)
class DrawingPresetInfo:
    """A preset as bound: what to call it (`label`), the engine it draws
    on by its id and what to call that (`engine`, `engine_label`); what
    it takes — how many reference pictures (`references`, 0 for none),
    and whether a negative prompt, a size and a seed, what it lacks
    warned about, never refused — and why it cannot draw at all
    (`issue`, "" where it can)."""

    label: str
    engine: str
    engine_label: str
    references: int
    can_take_negative_prompt: bool
    can_set_size: bool
    can_set_seed: bool
    issue: str = ""


class DrawingAspect(enum.Enum):
    """The shape of a picture; `value` is the word a prompt answer and a
    frontend hold."""

    SQUARE = "square"
    PORTRAIT = "portrait"
    LANDSCAPE = "landscape"

    def size(self, area: int) -> tuple[int, int]:
        """The width and height of this shape nearest `area` pixels, in its
        exact ratio, each side a multiple of 16 — at a megapixel, a
        landscape 1280x720, a portrait 864x1152, a square 1024x1024."""
        width, height = _RATIOS[self.value]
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
