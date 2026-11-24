"""Injections: text the context carries besides the story.

Never stored, never seen by the lore pass, shown by `/context` because
it is on the wire. This module owns what one IS and where it GOES, by
the position it asked for (`InjectionPosition`), whatever the story's
length: in the system
message, after the premise (`system_injections`), or placed itself
before one of the reader's messages or after the newest
(`inject_into_tail`) — a piece of
the request of its own, which the chat wire's merge then joins to its
neighbour. Who makes one is its owner's (a story's settings,
`backend.story.settings.services`; a card, `context.cards`, gathered by
`backend.story.request`; later a lorebook), and the assembler is handed
them built. WHEN they go in, and what they cost the budget, is the
assembler's.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Protocol, Self, TypeVar


@dataclass(frozen=True)
class InjectionPosition:
    """Where an injected text rides: before the reader's `depth`-th
    message from the end (1 the newest), after the newest at depth 0, or,
    with no depth, in the system message. `value` is the plain form a
    story's settings and the wire hold — "system" or the number — and
    `from_value` reads one back; `text` names it as every frontend does
    ("system", "last" for 0, "2nd last" for 1: the reader's newest
    message is the last; the page copies the rule in `tools.js
    placeName`)."""

    depth: int | None = None

    @property
    def value(self) -> str | int:
        return "system" if self.depth is None else self.depth

    @property
    def text(self) -> str:
        if self.depth is None:
            return "system"
        if self.depth == 0:
            return "last"
        nth = self.depth + 1
        return f"{nth}{'nd' if nth == 2 else 'rd' if nth == 3 else 'th'} last"

    @classmethod
    def from_value(cls, value: object) -> Self | None:
        """ "system" or an int from 0 (by type: True is not one); else None."""
        if value == "system":
            return cls()
        return cls(value) if type(value) is int and value >= 0 else None


@dataclass(frozen=True)
class Injection:
    """Text sent as it is; an empty one is not sent. At the system
    position it is a piece of the system message, after the premise. At
    a depth it is placed BEFORE that one of the reader's messages counted
    from the end — 1 the newest, 2 the one before — which the merge then
    heads with it, and at depth 0 AFTER the newest, which the merge ends
    with it; never past the recap."""

    # What made it — a setting's name, a card's, later a lorebook's — for
    # whoever reports it.
    owner: str
    text: str
    position: InjectionPosition


class _Row(Protocol):
    """What a placement counts a row by: whose it is."""

    @property
    def role(self) -> str: ...


_R = TypeVar("_R", bound=_Row)


def system_injections(injections: Iterable[Injection]) -> list[Injection]:
    """The injections that go in the system message, after the premise:
    those at the system position, in the order given; an empty one is
    not sent."""
    return [i for i in injections if i.position.depth is None and i.text]


def inject_into_tail(
    rows: Sequence[_R], injections: Iterable[Injection], wall: int
) -> list[_R | Injection]:
    """The rows — the transcript as the assembler holds it before its
    pieces are made: stored messages, and the summary's own pieces —
    with each numbered injection in its place, itself: before the
    reader's message its position names, counted from the end over the
    rows AS THEY STAND — a position counts the reader's rows, never a
    reply, a tool's row, a recap row or another injection — and at depth
    0 after the newest, so a turn's tool rows, after it, never move it.
    Never above `wall` (where the recap ends): a message the count does
    not reach puts it at the wall, and depth 0 with no reader's message
    below it goes at the end. Injections sharing a place keep the order
    given. Only a story with no rows at all sends one on its own."""
    by_place: dict[int, list[Injection]] = {}
    for injection in injections:
        if injection.position.depth is None or not injection.text:
            continue  # the system position is the system message's; an empty one is not sent
        wanted = injection.position.depth
        # the reader's rows below the wall, the newest first
        readers = [at for at in range(len(rows) - 1, wall - 1, -1) if rows[at].role == "user"]
        if wanted == 0:
            place = readers[0] + 1 if readers else len(rows)
        else:
            place = readers[wanted - 1] if len(readers) >= wanted else wall
        by_place.setdefault(place, []).append(injection)
    placed: list[_R | Injection] = []
    for at in range(len(rows) + 1):
        placed += by_place.get(at, ())
        placed += rows[at : at + 1]
    return placed
