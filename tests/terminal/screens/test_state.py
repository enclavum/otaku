"""The state box's pure parts (Ctrl+K): the state laid out as rows the
page's full state lays out — the scene's values, the date beside them,
which the page does not show, the world's trackers, who is in the scene
each with their trackers, an empty section saying so — each value knowing
where an edit of it goes (`path`), whether the author set it, and whether
the last review changed it against the state before; the day drawn as the
days passed and one; an edit written as a merge patch holding that one
value (`_laid`) — `null` taking it back — the day typed by its first
number written as the days passed before it, every other value as typed
(`_typed_value`)."""

from datetime import UTC, datetime
from typing import Any

from otaku.terminal.api import StoryState
from otaku.terminal.screens.state import (
    _Character,
    _Head,
    _laid,
    _Nothing,
    _rows,
    _typed_value,
    _Value,
)

SCENE = {"place": "The crypt", "date": "1888-03-12", "time": "night", "days_passed": 2}


class TestRows:
    def test_the_scene_then_the_world_then_who_is_in_the_scene(self) -> None:
        rows = _rows(state({"setting": SCENE}), None)
        heads = [row for row in rows if isinstance(row, _Head)]
        assert len(heads) == 3
        scene = rows[1 : rows.index(heads[1])]
        assert [row.path for row in scene if isinstance(row, _Value)] == [
            ("setting", "place"),
            ("setting", "days_passed"),
            ("setting", "date"),
            ("setting", "time"),
        ]

    def test_an_empty_section_says_so(self) -> None:
        rows = _rows(state({}), None)
        assert sum(isinstance(row, _Nothing) for row in rows) == 2  # the world, the scene's cast
        assert [row.text for row in rows if isinstance(row, _Value)] == ["", "", "", ""]

    def test_the_world_and_who_is_in_the_scene_are_counted(self) -> None:
        record = {
            "world": {"Days left": "Three", "Weather": "Rain"},
            "characters": {"Ilse": {}, "Mara": {}, "the guard": {}},
        }
        _, world, cast = [row for row in _rows(state(record), None) if isinstance(row, _Head)]
        assert (world.count, cast.count) == (2, 3)

    def test_each_character_is_a_row_over_their_own_trackers(self) -> None:
        record = {"characters": {"Ilse": {"Health": "Bruised", "Mood": "Wary"}, "Mara": {}}}
        rows = _rows(state(record), None)
        at = next(i for i, row in enumerate(rows) if row == _Character("Ilse"))
        ilse = rows[at + 1 : at + 3]
        assert [row.path for row in ilse if isinstance(row, _Value)] == [
            ("characters", "Ilse", "Health"),
            ("characters", "Ilse", "Mood"),
        ]
        assert all(row.indent > 0 for row in ilse if isinstance(row, _Value))
        # one with no items is in the scene all the same
        assert rows[at + 3] == _Character("Mara")

    def test_a_stage_list_left_by_an_older_record_puts_nobody_in_the_scene(self) -> None:
        rows = _rows(state({"stage": {"characters": ["Ilse"]}}), None)
        assert not any(isinstance(row, _Character) for row in rows)

    def test_a_world_tracker_is_a_value_by_its_item(self) -> None:
        rows = _rows(state({"world": {"Days left": "Three"}}), None)
        (tracker,) = [row for row in rows if isinstance(row, _Value) and row.path[0] != "setting"]
        assert (tracker.path, tracker.key, tracker.text) == (
            ("world", "Days left"),
            "Days left",
            "Three",
        )

    def test_a_value_the_author_set_says_so(self) -> None:
        edits = {"setting": {"place": "The stair"}, "world": {"Days left": "Two"}}
        record = {
            "setting": {**SCENE, "place": "The stair"},
            "world": {"Days left": "Two"},
        }
        rows = values(_rows(state(record, overrides=edits), None))
        assert rows[("setting", "place")].is_set and rows[("world", "Days left")].is_set
        assert not rows[("setting", "time")].is_set

    def test_a_value_the_last_review_changed_is_marked_against_the_state_before(self) -> None:
        before = state({"setting": SCENE, "world": {"Days left": "Three"}})
        now = state(
            {
                "setting": {**SCENE, "time": "dawn"},
                "world": {"Days left": "Three", "Weather": "Rain"},
            }
        )
        rows = values(_rows(now, before))
        assert rows[("setting", "time")].is_changed
        assert not rows[("setting", "place")].is_changed
        assert not rows[("world", "Days left")].is_changed
        assert rows[("world", "Weather")].is_changed  # nothing stood there before
        # with no state before, nothing is marked
        assert not any(row.is_changed for row in values(_rows(now, None)).values())

    def test_the_day_is_the_days_passed_and_one(self) -> None:
        rows = values(_rows(state({"setting": {"days_passed": 11}}), None))
        assert "12" in rows[("setting", "days_passed")].text
        start = values(_rows(state({"setting": {"days_passed": 0}}), None))
        assert "1" in start[("setting", "days_passed")].text

    def test_the_date_is_shown_as_the_record_holds_it(self) -> None:
        rows = values(_rows(state({"setting": {"date": "early summer"}}), None))
        assert rows[("setting", "date")].text == "early summer"


class TestLaid:
    def test_a_value_at_its_path_and_nothing_else(self) -> None:
        assert _laid(("setting", "place"), "The stair") == {"setting": {"place": "The stair"}}
        assert _laid(("characters", "Ilse", "Health"), "Cut") == {
            "characters": {"Ilse": {"Health": "Cut"}}
        }

    def test_none_takes_the_edit_back(self) -> None:
        assert _laid(("world", "Days left"), None) == {"world": {"Days left": None}}


class TestTypedValue:
    def test_the_day_typed_is_written_as_the_days_passed_before_it(self) -> None:
        assert _typed_value(("setting", "days_passed"), "Day 4") == 3
        assert _typed_value(("setting", "days_passed"), "12") == 11

    def test_day_one_or_less_is_no_day_passed(self) -> None:
        assert _typed_value(("setting", "days_passed"), "Day 1") == 0
        assert _typed_value(("setting", "days_passed"), "0") == 0

    def test_a_day_typed_with_several_numbers_is_its_first_as_the_page_writes_it(self) -> None:
        # both frontends write the same patch for what the author typed
        assert _typed_value(("setting", "days_passed"), "Day 4 of 10") == 3

    def test_a_day_typed_without_a_number_is_written_as_typed(self) -> None:
        assert _typed_value(("setting", "days_passed"), "the next one") == "the next one"

    def test_a_date_is_written_as_typed(self) -> None:
        assert _typed_value(("setting", "date"), "12 March 1888") == "12 March 1888"

    def test_every_other_value_is_written_as_typed(self) -> None:
        assert _typed_value(("setting", "time"), "4 bells") == "4 bells"
        assert _typed_value(("world", "Days left"), "2") == "2"


def state(record: dict[str, Any], *, overrides: dict[str, Any] | None = None) -> StoryState:
    """A state at message 4 as the interface answers it."""
    return StoryState(
        message_id=4,
        update=None,
        record=record,
        overrides=overrides or {},
        portraits={},
        updated_at=datetime(2026, 11, 23, tzinfo=UTC),
    )


def values(rows: list[Any]) -> dict[tuple[str, ...], _Value]:
    """The value rows by their paths."""
    return {row.path: row for row in rows if isinstance(row, _Value)}
