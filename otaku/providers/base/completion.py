"""What a completion is asked with and what it yields, whatever the
wire: a message as a request needs it (`WireMessage`), a picture on one
(`WireImage`, `Image` the concrete one); a reply as it streams (`Reply`)
— `Reasoning` and `Text` deltas, then one `Stats` (`Chunk`) — and where
a turn's pictures ride in a request (`PicturesRide`).

And the thinking level a completion is asked at, otaku's vocabulary for
it. A level has one of three shapes, and a model takes one shape of word
(`ModelCapabilities`): a rung of the ladder (`EFFORT_LEVELS`), a
position of the switch (`SWITCH_LEVELS`), or a budget in tokens — digits,
0 = off (`budget_of`); the level that turns a model's thinking off, in
the kind of word it takes, is `find_thinking_off_level`'s to find. How a
level goes out on a request is the wire's
(`openai.completion.build_reasoning_fields`).
"""

import enum
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Protocol

from otaku.providers.base.models import ModelCapabilities
from otaku.providers.logging import Stats

# The ladder, the wire's own words: "none" and then weakest to
# strongest. "none" asks the engine not to reason; no level at all
# (None) sends nothing and leaves the engine its default.
EFFORT_LEVELS: tuple[str, ...] = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
ALL_EFFORT_LEVELS: frozenset[str] = frozenset(EFFORT_LEVELS)  # a model that honours every rung
# The switch, for a model whose thinking has two positions and no
# grades: "off" is spelled as "none" on every knob, "on" as the flag
# alone — nothing on the knobs that name a rung.
SWITCH_LEVELS: tuple[str, ...] = ("off", "on")


class WireImage(Protocol):
    """What a chat request needs of a picture on a message: its bytes
    and their media type. `Image` is the concrete one; the assembler's
    own picture satisfies it structurally, the way its wire turn
    satisfies `WireMessage`."""

    @property
    def data(self) -> bytes: ...
    @property
    def media_type(self) -> str: ...


class WireMessage(Protocol):
    """What a chat request needs of a message: a role, its wire text,
    the pictures riding on it (none, for most), and whether it is
    `volatile` — reads differently from one request to the next, so
    no prompt-cache mark may sit on it or after it. `context`'s
    `WireTurn` satisfies it structurally."""

    @property
    def role(self) -> str: ...
    @property
    def body(self) -> str: ...
    @property
    def images(self) -> Sequence[WireImage]: ...
    @property
    def volatile(self) -> bool: ...


@dataclass(frozen=True)
class Image:
    """A picture for a vision model, as bytes and their media type
    ("image/png", "image/jpeg"). Always sent inline as base64: the
    local engines take nothing else, and one form serves all."""

    data: bytes
    media_type: str


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class Reasoning:
    text: str


Chunk = Text | Reasoning | Stats


class Reply(Iterator[Chunk]):
    """A reply as it streams: the chunks, and `stats`, filled as they
    come, for what the stream came to so far — a reader that stops
    reading (a cancel) still holds the wait it spent and any count the
    wire stated by then, to file. Closing it closes the stream."""

    def __init__(self, chunks: Iterator[Chunk], stats: Stats) -> None:
        self._chunks = chunks
        self.stats = stats

    def __iter__(self) -> Iterator[Chunk]:
        return self

    def __next__(self) -> Chunk:
        return next(self._chunks)

    def close(self) -> None:
        closer = getattr(self._chunks, "close", None)
        if closer is not None:
            closer()


class PicturesRide(enum.Enum):
    """Where a turn's pictures ride in a request: nowhere (the model
    cannot see), each on the message it was sent on, or gathered with
    every other picture in the request onto the latest prompt — an
    engine's quirk (`OpenAICompletion.pictures_ride`), which the
    assembler works around by sending such an engine the latest turn's alone."""

    NONE = "none"
    EACH = "each"
    LATEST = "latest"


def find_thinking_off_level(caps: ModelCapabilities | None) -> str | None:
    """The level that turns a model's thinking off, in the kind of word
    the model takes — what a model with no saved level is set to: "none"
    where its rungs include it, "off" where it has a switch and no rungs,
    a budget of 0 where only a budget reaches it; None where nothing turns
    its thinking off, or the provider could not say — a knob sent blind
    is a 400 on Ollama and on a hosted model without reasoning — and then
    nothing is sent. The same precedence as the menu's
    (`api.providers.models.settings.get`), so the word is always one the
    model takes."""
    if caps is None:
        return None
    if caps.reasoning_efforts:
        word = "none" if "none" in caps.reasoning_efforts else None
    elif caps.reasoning_switch:
        word = "off"
    else:
        word = None
    if word is None and caps.reasoning_budget:
        word = "0"
    return word


def budget_of(thinking_level: str) -> int | None:
    """The budget a level names — digits, 0 = off — or None for a word."""
    return int(thinking_level) if thinking_level.isdecimal() else None


def is_level(word: str) -> bool:
    """Whether `word` is spelled in the vocabulary: a rung, a switch
    position, or a budget."""
    return word in EFFORT_LEVELS or word in SWITCH_LEVELS or budget_of(word) is not None
