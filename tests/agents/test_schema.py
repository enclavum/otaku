"""How an agent's answer schema is walked and shown to the model, tested
from the module's contract.

A schema node is an object with keys of its own where the schema lists
them — never an open map, whose keys the model writes (`has_keys`). The
answer's shape is shown as an example (`generate_schema_example`): a
top-level key a line, unindented, its value whole on it, each empty of
its type — an object as its keys, an open map empty, a choice as its
choices, "a | b" — and beside it what the key and the keys inside it are
for.
"""

import json
import re
from typing import Any

import pytest

from otaku.agents.schema import generate_schema_example, has_keys

# An answer's schema of every kind of key.
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "scene": {
            "type": "object",
            "description": "the scene",
            "properties": {
                "place": {"type": "string", "description": "the place"},
                "lit": {"type": "boolean"},
                "count": {"type": "integer"},
                "names": {"type": "array", "items": {"type": "string"}},
                "aliases": {"type": "object", "additionalProperties": {"type": "string"}},
            },
        },
        "shape": {
            "type": "string",
            "enum": ["square", "portrait", "landscape"],
            "description": "the picture's shape",
        },
        "note": {"type": "string"},
    },
}


class TestHasKeys:
    @pytest.mark.parametrize(
        ("node", "expected"),
        [
            ({"type": "object", "properties": {"a": {"type": "string"}}}, True),
            ({"type": "object", "properties": {}}, True),
            ({"type": "object", "additionalProperties": {"type": "string"}}, False),
            ({"type": "object", "additionalProperties": False, "properties": {}}, True),
            ({"type": "string"}, False),
            ({"type": "array", "items": {"type": "string"}}, False),
        ],
    )
    def test_an_object_whose_keys_the_schema_lists_never_an_open_map(
        self, node: dict[str, Any], expected: bool
    ) -> None:
        assert has_keys(node) is expected


class TestGenerateSchemaExample:
    def test_a_top_level_key_a_line_unindented(self) -> None:
        lines = generate_schema_example(SCHEMA).splitlines()
        assert (lines[0], lines[-1]) == ("{", "}")
        keyed = [line for line in lines if line.startswith('"')]
        assert [line.split('"')[1] for line in keyed] == ["scene", "shape", "note"]
        assert not any(line[:1].isspace() for line in lines)

    def test_it_reads_as_the_json_of_an_empty_answer(self) -> None:
        data = json.loads(_uncommented(generate_schema_example(SCHEMA)))
        assert list(data) == ["scene", "shape", "note"]

    def test_each_key_is_empty_of_its_type_an_open_map_empty(self) -> None:
        data = json.loads(_uncommented(generate_schema_example(SCHEMA)))
        assert data["scene"] == {"place": "", "lit": False, "count": 0, "names": [], "aliases": {}}
        assert data["note"] == ""

    def test_a_choice_shows_its_choices_in_order(self) -> None:
        data = json.loads(_uncommented(generate_schema_example(SCHEMA)))
        assert data["shape"] == "square | portrait | landscape"

    def test_beside_each_key_what_it_and_the_keys_inside_it_are_for(self) -> None:
        line = _line(generate_schema_example(SCHEMA), "scene")
        assert "the scene" in line and "place: the place" in line

    def test_a_key_described_by_nothing_has_no_comment(self) -> None:
        assert "//" not in _line(generate_schema_example(SCHEMA), "note")

    def test_what_the_engine_is_held_to_beside_the_keys_changes_nothing_shown(self) -> None:
        closed = {**SCHEMA, "required": list(SCHEMA["properties"]), "additionalProperties": False}
        assert generate_schema_example(closed) == generate_schema_example(SCHEMA)


def _line(shown: str, key: str) -> str:
    """The example's line of the top-level `key`."""
    return next(line for line in shown.splitlines() if line.startswith(f'"{key}"'))


def _uncommented(text: str) -> str:
    """JSON with a `//` comment after its values: the comments left out."""
    return re.sub(r"\s*//[^\n]*", "", text)
