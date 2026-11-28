"""The state's schema and how any schema is walked, tested from the
module's contract.

The file's top-level keys are `PROPERTIES`, its top-level objects the
sections (`SECTIONS`), each called by its title (`section_title`); a
reader lists a record by the schema's outline (`outline`). A key's scope
is its own or its section's (`inherit_scopes`), and the keys of one scope
are kept, an object holding none left out (`keys_in_scope`); an open map —
an object whose keys the model writes — is one value (`is_object_with_keys`).
A schema is sent to an engine with otaku's keywords left out, no other key
allowed and a key required where the caller's rule says so, an object
while a key of its is (`response_schema`), and shown to a model a key a
line, each empty of its type with what it is for (`response_json`).
Values are held to a schema (`conform`): each of its type, texts trimmed,
the caller's blanks read as nothing; merged by scope (`merge_by_scope`): a
key the record shows a change, laid on only where it says something, any
other replaced; patched (`merge_patch`, RFC 7396); and pruned of their
empty values (`prune`).
"""

import json
import re
from collections.abc import Sequence
from importlib.resources import files
from typing import Any

import pytest

from otaku.agents.supervisor.schema import (
    PROPERTIES,
    SECTIONS,
    Schema,
    as_integer,
    as_object,
    as_texts,
    conform,
    inherit_scopes,
    is_empty,
    is_object_with_keys,
    keys_in_scope,
    merge_by_scope,
    merge_patch,
    outline,
    prune,
    response_json,
    response_schema,
    section_title,
)

FORMAT = files("otaku.agents.supervisor") / "format"
SCHEMA = json.loads((FORMAT / "schema.json").read_text(encoding="utf-8"))

# A schema of every kind of key, its scopes set on its objects.
KINDS: dict[str, Schema] = {
    "scene": {
        "type": "object",
        "description": "the scene",
        "scope": ["in", "out"],
        "properties": {
            "place": {"type": "string", "description": "the place"},
            "lit": {"type": "boolean"},
            "count": {"type": "integer", "scope": ["out"]},
            "names": {"type": "array", "items": {"type": "string"}, "scope": ["out"]},
            "aliases": {
                "type": "object",
                "additionalProperties": {"type": "string"},
                "scope": ["out"],
            },
        },
    },
    "note": {"type": "string", "scope": ["out"], "title": "Note"},
}


class TestTheFile:
    def test_its_keys_are_the_schemas_top_level_properties_in_order(self) -> None:
        assert list(PROPERTIES) == list(SCHEMA["properties"])

    def test_its_sections_are_its_top_level_objects_in_order(self) -> None:
        objects = [name for name, node in SCHEMA["properties"].items() if node["type"] == "object"]
        assert list(SECTIONS) == objects

    def test_a_frontend_calls_a_section_by_its_title(self) -> None:
        for name in SECTIONS:
            assert section_title(name) == SCHEMA["properties"][name]["title"]

    def test_a_key_without_a_title_is_called_by_its_name(self) -> None:
        untitled = next(name for name, node in PROPERTIES.items() if "title" not in node)
        assert section_title(untitled) == untitled


class TestOutline:
    def test_a_section_by_its_keys_a_tracker_by_none_and_a_plain_key_as_none(self) -> None:
        listed = outline()
        assert list(listed) == list(SCHEMA["properties"])
        for name, node in SCHEMA["properties"].items():
            if node["type"] == "object":
                assert listed[name] == tuple(node.get("properties", {}))
            else:
                assert listed[name] is None
        assert listed["world"] == () and listed["characters"] == ()


class TestScopes:
    def test_a_key_without_a_scope_takes_its_objects(self) -> None:
        scene = inherit_scopes(KINDS)["scene"]["properties"]
        assert scene["place"]["scope"] == ["in", "out"]
        assert scene["lit"]["scope"] == ["in", "out"]

    def test_a_key_with_a_scope_keeps_its_own(self) -> None:
        scene = inherit_scopes(KINDS)["scene"]["properties"]
        assert scene["count"]["scope"] == ["out"]

    def test_inheriting_leaves_the_schema_given_unchanged(self) -> None:
        inherit_scopes(KINDS)
        assert "scope" not in KINDS["scene"]["properties"]["place"]

    def test_the_keys_of_a_scope_are_kept_an_object_holding_none_left_out(self) -> None:
        resolved = inherit_scopes(KINDS)
        shown = keys_in_scope(resolved, "in")
        assert set(shown) == {"scene"}
        assert set(shown["scene"]["properties"]) == {"place", "lit"}
        asked = keys_in_scope(resolved, "out")
        assert set(asked) == {"scene", "note"}
        assert set(asked["scene"]["properties"]) == {"place", "lit", "count", "names", "aliases"}

    def test_a_key_of_no_scope_is_in_none(self) -> None:
        bare = {"x": {"type": "string", "scope": []}}
        assert keys_in_scope(bare, "in") == {} and keys_in_scope(bare, "out") == {}

    def test_an_open_map_is_kept_or_left_out_whole_as_one_value(self) -> None:
        asked = keys_in_scope(inherit_scopes(KINDS), "out")["scene"]["properties"]
        assert asked["aliases"]["additionalProperties"] == {"type": "string"}
        assert "properties" not in asked["aliases"]


class TestIsObjectWithKeys:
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
        self, node: Schema, expected: bool
    ) -> None:
        assert is_object_with_keys(node) is expected


class TestResponseSchema:
    def test_no_other_key_allowed_at_any_depth(self) -> None:
        sent = response_schema(_asked(), {}, _nothing_required)
        assert sent["type"] == "object" and sent["additionalProperties"] is False
        assert sent["properties"]["scene"]["additionalProperties"] is False

    def test_otakus_own_keywords_never_reach_the_engine(self) -> None:
        text = json.dumps(response_schema(_asked(), {}, _nothing_required))
        assert '"scope"' not in text and '"title"' not in text

    def test_a_key_is_required_where_the_rule_says_so(self) -> None:
        def place_alone(path: Sequence[str], node: Schema, value: object) -> bool:
            return tuple(path) == ("scene", "place")

        sent = response_schema(_asked(), {}, place_alone)
        assert sent["properties"]["scene"]["required"] == ["place"]
        assert sent["required"] == ["scene"]  # an object while a key of its is

    def test_nothing_required_where_the_rule_says_nothing(self) -> None:
        sent = response_schema(_asked(), {}, _nothing_required)
        assert sent["required"] == [] and sent["properties"]["scene"]["required"] == []

    def test_the_rule_is_asked_each_keys_path_schema_and_what_the_record_holds(self) -> None:
        asked: list[tuple[tuple[str, ...], object]] = []

        def noting(path: Sequence[str], node: Schema, value: object) -> bool:
            asked.append((tuple(path), value))
            return False

        response_schema(_asked(), {"scene": {"place": "The crypt"}, "note": "x"}, noting)
        assert (("scene", "place"), "The crypt") in asked
        assert (("note",), "x") in asked
        assert (("scene", "lit"), None) in asked

    def test_an_open_map_is_sent_as_one_value_with_its_values_schema(self) -> None:
        aliases = response_schema(_asked(), {}, _nothing_required)["properties"]["scene"][
            "properties"
        ]["aliases"]
        assert aliases == {"type": "object", "additionalProperties": {"type": "string"}}


class TestResponseJson:
    def test_a_top_level_key_a_line_unindented(self) -> None:
        shown = response_json(response_schema(_asked(), {}, _nothing_required))
        lines = shown.splitlines()
        assert (lines[0], lines[-1]) == ("{", "}")
        keyed = [line for line in lines if line.startswith('"')]
        assert [line.split('"')[1] for line in keyed] == ["scene", "note"]
        assert not any(line[:1].isspace() for line in lines)

    def test_each_key_is_empty_of_its_type_an_open_map_empty(self) -> None:
        shown = response_json(response_schema(_asked(), {}, _nothing_required))
        data = json.loads(_uncommented(shown))
        assert data["scene"] == {
            "place": "",
            "lit": False,
            "count": 0,
            "names": [],
            "aliases": {},
        }
        assert data["note"] == ""

    def test_beside_each_key_what_it_and_the_keys_inside_it_are_for(self) -> None:
        shown = response_json(response_schema(_asked(), {}, _nothing_required))
        line = next(line for line in shown.splitlines() if line.startswith('"scene"'))
        assert "the scene" in line and "place: the place" in line

    def test_a_key_described_by_nothing_has_no_comment(self) -> None:
        shown = response_json(response_schema(_asked(), {}, _nothing_required))
        line = next(line for line in shown.splitlines() if line.startswith('"note"'))
        assert "//" not in line


class TestConform:
    def test_a_key_of_its_type_is_taken_one_of_another_reads_empty(self) -> None:
        conformed = conform(
            _asked(),
            {
                "scene": {
                    "place": 3,
                    "lit": "yes",
                    "count": "4",
                    "names": "Mara",
                    "aliases": ["x"],
                },
                "note": None,
            },
        )
        assert conformed == {
            "scene": {"place": "", "lit": False, "count": None, "names": [], "aliases": {}},
            "note": "",
        }

    def test_texts_are_trimmed_and_a_lists_empty_texts_left_out(self) -> None:
        conformed = conform(
            _asked(), {"scene": {"place": " The crypt ", "names": [" Ilse ", "", 7, "Mara"]}}
        )
        assert conformed["scene"]["place"] == "The crypt"
        assert conformed["scene"]["names"] == ["Ilse", "Mara"]

    def test_a_whole_float_is_its_number_a_boolean_never_one(self) -> None:
        assert conform(_asked(), {"scene": {"count": 3.0}})["scene"]["count"] == 3
        assert conform(_asked(), {"scene": {"count": True}})["scene"]["count"] is None
        assert conform(_asked(), {"scene": {"count": 2.5}})["scene"]["count"] is None

    def test_a_boolean_is_taken_as_it_is(self) -> None:
        assert conform(_asked(), {"scene": {"lit": True}})["scene"]["lit"] is True

    def test_an_open_map_keeps_its_texts_trimmed_its_empty_and_others_left_out(self) -> None:
        conformed = conform(
            _asked(), {"scene": {"aliases": {"a": " Bren ", "b": "", "c": 3, "d": "Ash"}}}
        )
        assert conformed["scene"]["aliases"] == {"a": "Bren", "d": "Ash"}

    def test_a_blank_given_reads_as_nothing(self) -> None:
        conformed = conform(_asked(), {"scene": {"place": " [blank] "}, "note": "x"}, ("[blank]",))
        assert conformed["scene"]["place"] == "" and conformed["note"] == "x"

    def test_every_key_of_the_schema_is_given_a_value_none_other(self) -> None:
        conformed = conform(_asked(), {"weather": "rain"})
        assert set(conformed) == {"scene", "note"}
        assert set(conformed["scene"]) == {"place", "lit", "count", "names", "aliases"}


class TestMergeByScope:
    def test_a_key_the_record_shows_changes_only_where_it_says_something(self) -> None:
        old = {"scene": {"place": "The crypt", "lit": True}}
        new = {"scene": {"place": "", "lit": False}}
        merged = merge_by_scope(old, new, _asked())
        assert merged["scene"]["place"] == "The crypt"
        assert merged["scene"]["lit"] is False  # False says something

    def test_a_key_only_asked_for_is_the_updates_own_replacing_what_stood(self) -> None:
        old = {"scene": {"names": ["Ilse"], "count": 2}, "note": "kept?"}
        new = {"scene": {"names": [], "count": None}, "note": ""}
        merged = merge_by_scope(old, new, _asked())
        assert merged["scene"]["names"] == [] and merged["scene"]["count"] is None
        assert merged["note"] == ""

    def test_a_key_not_among_the_properties_is_kept(self) -> None:
        old = {"weather": "rain", "scene": {"mood": "grim"}}
        merged = merge_by_scope(old, {"scene": {}}, _asked())
        assert merged["weather"] == "rain" and merged["scene"]["mood"] == "grim"

    def test_the_record_given_is_not_changed(self) -> None:
        old = {"scene": {"place": "The crypt"}}
        merge_by_scope(old, {"scene": {"place": "The stair"}}, _asked())
        assert old == {"scene": {"place": "The crypt"}}


class TestMergePatch:
    def test_an_objects_keys_are_merged_one_by_one(self) -> None:
        assert merge_patch({"a": {"b": 1, "c": 2}}, {"a": {"c": 3, "d": 4}}) == {
            "a": {"b": 1, "c": 3, "d": 4}
        }

    def test_null_takes_a_key_out_an_object_left_empty_with_it(self) -> None:
        assert merge_patch({"a": {"b": 1}, "e": 5}, {"a": {"b": None}}) == {"e": 5}
        assert merge_patch({"a": 1}, {"a": None}) == {}

    def test_null_for_a_key_never_held_changes_nothing(self) -> None:
        assert merge_patch({"a": 1}, {"b": None, "c": {"d": None}}) == {"a": 1}

    def test_a_list_replaces_whole(self) -> None:
        assert merge_patch({"a": [1, 2]}, {"a": [3]}) == {"a": [3]}

    def test_a_value_replaces_an_object_and_an_object_a_value(self) -> None:
        assert merge_patch({"a": {"b": 1}}, {"a": 2}) == {"a": 2}
        assert merge_patch({"a": 2}, {"a": {"b": 1}}) == {"a": {"b": 1}}

    def test_neither_input_is_changed(self) -> None:
        target, patch = {"a": {"b": 1}}, {"a": {"b": None, "c": 2}}
        merge_patch(target, patch)
        assert target == {"a": {"b": 1}} and patch == {"a": {"b": None, "c": 2}}


class TestPrune:
    def test_the_empty_values_are_left_out_an_object_emptied_so_too(self) -> None:
        values = {
            "setting": {"place": "", "time": "dusk", "count": None},
            "stage": {"left": [], "joined": [], "renamed": {}},
            "question": "",
        }
        assert prune(values) == {"setting": {"time": "dusk"}}

    def test_false_and_a_number_say_something(self) -> None:
        assert prune({"a": False, "b": 0, "c": {"d": {}}}) == {"a": False, "b": 0}


class TestValues:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [(3, 3), (3.0, 3), (-2, -2), (2.5, None), (True, None), ("3", None), (None, None)],
    )
    def test_a_whole_number(self, value: object, expected: int | None) -> None:
        assert as_integer(value) == expected

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("", True),
            ([], True),
            ({}, True),
            (None, True),
            (False, False),
            (0, False),
            (" ", False),
        ],
    )
    def test_whether_a_value_says_nothing(self, value: object, expected: bool) -> None:
        assert is_empty(value) is expected

    def test_texts_trimmed_the_empty_and_others_left_out(self) -> None:
        assert as_texts([" a ", "", "  ", 3, "b"]) == ["a", "b"]
        assert as_texts("a") == [] and as_texts(None) == []

    def test_an_object_or_an_empty_one(self) -> None:
        assert as_object({"a": 1}) == {"a": 1}
        assert as_object([1]) == {} and as_object("a") == {} and as_object(None) == {}


def _asked() -> dict[str, Any]:
    """`KINDS` as a call asks for it: each key's scope its own, the `out`
    keys alone."""
    return keys_in_scope(inherit_scopes(KINDS), "out")


def _nothing_required(path: Sequence[str], node: Schema, value: object) -> bool:
    return False


def _uncommented(text: str) -> str:
    """JSON with a `//` comment after its values: the comments left out."""
    return re.sub(r"\s*//[^\n]*", "", text)
