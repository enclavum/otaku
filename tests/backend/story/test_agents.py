"""The warm-up's rule, its pure parts, tested from their contract: where
the next request first differs from what its engine last read
(`AgentOrchestrator._warm_up_divergence`) — the first turn they do not
share, by its role, its text and its pictures, and the start where the
engine read another story, model or level, or something else since —
and whether the next request leaves room for a line as long as the
reader's longest lately (`AgentOrchestrator._warm_up_has_room`)."""

from types import SimpleNamespace
from typing import Any, cast

from otaku.backend.app.models.services import LastPlayRequest
from otaku.backend.story.agents.orchestrator import AgentOrchestrator
from otaku.context.prompt import AssembledPrompt, JoinType, WirePicture, WireTurn
from otaku.store.schema import Message

# The rule's two parts, as the orchestrator holds them.
divergence = AgentOrchestrator._warm_up_divergence
has_room = AgentOrchestrator._warm_up_has_room

TURNS = (
    WireTurn("system", "The premise."),
    WireTurn("user", "I push the door."),
    WireTurn("assistant", "It creaks."),
    WireTurn("user", "I go down."),
)
READING = (3, "test-model", "high")
PICTURE = WirePicture(b"png", "image/png")


class TestDivergence:
    def test_the_first_turn_not_shared_by_its_text(self) -> None:
        later = (*TURNS[:2], WireTurn("assistant", "It groans."), TURNS[3])
        assert divergence(last(TURNS), READING, later) == 2

    def test_a_turn_differs_by_its_role_or_its_pictures(self) -> None:
        swapped = (TURNS[0], WireTurn("assistant", "I push the door."), *TURNS[2:])
        assert divergence(last(TURNS), READING, swapped) == 1
        pictured = (
            TURNS[0],
            WireTurn("user", "I push the door.", (PICTURE,)),
            *TURNS[2:],
        )
        assert divergence(last(TURNS), READING, pictured) == 1

    def test_whether_it_is_volatile_or_how_it_joins_is_no_difference(self) -> None:
        moved = (
            *TURNS[:3],
            WireTurn("user", "I go down.", volatile=True, join_type=JoinType.INLINE),
        )
        assert divergence(last(TURNS), READING, moved) == len(TURNS)

    def test_a_request_the_engine_holds_whole_differs_at_its_end(self) -> None:
        # what the engine read goes on past it — an undo's request — or
        # stops short of it — the next turn's, the reply and a line beside
        assert divergence(last(TURNS), READING, TURNS[:2]) == 2
        longer = (*TURNS, WireTurn("assistant", "Dark."))
        assert divergence(last(TURNS), READING, longer) == len(TURNS)

    def test_another_story_model_or_level_differs_from_the_start(self) -> None:
        for reading in ((4, "test-model", "high"), (3, "other", "high"), (3, "test-model", None)):
            assert divergence(last(TURNS), reading, TURNS) == 0, reading

    def test_nothing_known_differs_from_the_start(self) -> None:
        assert divergence(None, READING, TURNS) == 0
        assert divergence(LastPlayRequest(3, "test-model", "high", None), READING, TURNS) == 0


class TestHasRoom:
    def test_room_for_a_line_as_long_as_the_readers_longest_lately(self) -> None:
        rows = [Message(role="user", body="word " * 40), Message(role="assistant", body="x" * 4000)]
        assert has_room(prompt(limit=1000, total=500), rows)
        assert not has_room(prompt(limit=1000, total=995), rows)

    def test_the_replies_are_no_line_of_the_readers(self) -> None:
        rows = [Message(role="assistant", body="x" * 4000)]
        assert has_room(prompt(limit=1000, total=999), rows)


def last(turns: tuple[WireTurn, ...]) -> LastPlayRequest:
    """What the engine read: story 3's request on test-model, at high."""
    return LastPlayRequest(3, "test-model", "high", turns)


def prompt(*, limit: int, total: int) -> AssembledPrompt:
    """A request as `_warm_up_has_room` weighs it: its limit and its size."""
    stand_in: Any = SimpleNamespace(limit=limit, total_tokens=total)
    return cast(AssembledPrompt, stand_in)
