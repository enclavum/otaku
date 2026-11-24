"""The dossier's States tab, its pure edges: records and updates laid out
as one table (`state_table`), a line per row the schema's outline puts
where it stands — a section's line, a line per key under it, a tracker's
keys in the order first seen left to right and a character's dotted, a
blank line after it, a key that is no section one line — each cell its
column's, empty where the column lacks the line and a key the schema
does not hold left out; the table cut a column's lines each, a row on the
same line in every column (`aligned`); a value as a line shows it
(`_shown`): a list sorted, an object's entries, a boolean as JSON."""

from otaku.terminal.screens.dossier.states import _shown, aligned, state_table

OUTLINE = {
    "setting": ("place", "day"),
    "world": (),
    "characters": (),
    "question": None,
}
BEFORE = {"setting": {"place": "The crypt", "day": 2}, "question": ""}
UPDATE = {"setting": {"place": "The stair"}, "world": {"Days left": "Two"}}
AFTER = {
    "setting": {"place": "The stair", "day": 2},
    "world": {"Days left": "Two", "Weather": "Rain"},
    "characters": {"Ilse": {"Health": "Cut"}},
    "question": "Who holds the key?",
    "weather": "rain",
}


class TestStateTable:
    def test_every_row_has_a_cell_for_every_column(self) -> None:
        rows = state_table([BEFORE, UPDATE, AFTER], OUTLINE)
        assert rows and all(len(cells) == 3 for _, cells in rows)

    def test_a_section_then_its_keys_then_a_blank_and_a_plain_key_on_one_line(self) -> None:
        rows = state_table([AFTER], OUTLINE)
        kinds = [kind for kind, _ in rows]
        assert kinds == [
            "section",
            "key",
            "key",
            "blank",
            "section",
            "key",
            "key",
            "blank",
            "section",
            "key",
            "blank",
            "section",
            "blank",
        ]
        assert "Who holds the key?" in rows[-2][1][0]

    def test_a_cell_is_empty_where_its_column_lacks_the_line(self) -> None:
        rows = state_table([BEFORE, UPDATE, AFTER], OUTLINE)
        day = next(cells for kind, cells in rows if kind == "key" and "2" in cells[2])
        assert (bool(day[0]), bool(day[1]), bool(day[2])) == (True, False, True)

    def test_a_column_with_nothing_is_empty_throughout(self) -> None:
        rows = state_table([None, AFTER], OUTLINE)
        assert all(cells[0] == "" for _, cells in rows)

    def test_a_trackers_keys_are_its_items_first_seen_left_to_right_a_characters_dotted(
        self,
    ) -> None:
        later = {"world": {"Weather": "Dry", "Moon": "Full"}}
        rows = state_table([UPDATE, later], OUTLINE)
        start = next(i for i, (_, cells) in enumerate(rows) if "world" in cells[0])
        items = [cells for _, cells in rows[start + 1 : start + 4]]
        assert "Days left" in items[0][0] and items[0][1] == ""
        assert "Weather" in items[1][1] and "Moon" in items[2][1]
        (ilse,) = [cells[0] for kind, cells in state_table([AFTER], OUTLINE) if "Ilse" in cells[0]]
        assert "Ilse.Health" in ilse and "Cut" in ilse

    def test_a_key_the_schema_does_not_hold_is_not_shown(self) -> None:
        rows = state_table([AFTER], OUTLINE)
        assert not any(cells[0].endswith(" rain") for _, cells in rows)


class TestAligned:
    def test_a_row_stands_on_the_same_line_in_every_column(self) -> None:
        rows = state_table([BEFORE, UPDATE, AFTER], OUTLINE)
        columns = aligned(rows, 40)
        assert len(columns) == 3
        assert all(len(column) == len(rows) for column in columns)
        assert all([kind for kind, _ in column] == [kind for kind, _ in rows] for column in columns)

    def test_every_cell_is_cut_to_the_width(self) -> None:
        rows = state_table([AFTER], OUTLINE)
        (column,) = aligned(rows, 8)
        assert all(len(line) <= 8 for _, line in column)


class TestShown:
    def test_a_list_sorted_and_joined(self) -> None:
        assert _shown(["Mara", "Ilse"]) == "Ilse, Mara"

    def test_an_objects_entries(self) -> None:
        assert _shown({"question": "Who?", "answer": "Ilse"}) == "question=Who?, answer=Ilse"

    def test_a_boolean_as_json_writes_it_and_nothing_for_none(self) -> None:
        assert (_shown(True), _shown(False), _shown(None), _shown(3)) == ("true", "false", "", "3")
