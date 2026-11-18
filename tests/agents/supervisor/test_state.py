"""What a state holds, tested from the module's contract.

The schema is the state's one definition (`format/schema.json`): its
top-level objects are the sections, a frontend calling each by its
title, and a story switches every section on or off but the two
trackers, which are on while they list items (`StoryStateConfig`,
`tracked`). A record makes three scopes of the sections followed: what
the supervisor is asked against (`scope_in`) and what the play's
context is told (`scope_prompt`), each key as the record holds it and
empty where it holds nothing yet; and the schema its answer is held to
(`scope_out`) — a key requested in full required, one requesting the
change optional, no other allowed, the stage asked whole while empty and
else by who left, joined or turned out to have a name, the trackers'
keys made of the author's items. The update is read leniently
(`read_update`) and applied to the record (`apply_update`): a change
only where it says something, a full key always, the stage's characters
moved, a rename carrying the character's tracked items, and a key not
requested kept. The names a call chooses from are the story's own and
whoever is on stage (`cast`); the schema is shown a key a line
(`response_json`).
"""

import json
from importlib.resources import files
from typing import Any

import pytest

from otaku.agents.supervisor.state import (
    QUESTION,
    StoryStateConfig,
    apply_update,
    cast,
    read_update,
    response_json,
    scope_in,
    scope_out,
    scope_prompt,
    section_title,
    sections,
)

FORMAT = json.loads((files("otaku.agents.supervisor") / "format" / "schema.json").read_text())
ALL = StoryStateConfig(sections=dict.fromkeys(sections(), True))
TRACKING = StoryStateConfig(
    sections=dict.fromkeys(sections(), True),
    story_trackers=["Days left"],
    character_trackers=["Health"],
)
ON_STAGE = {"stage": {"characters": ["Ilse", "Mara"]}}


class TestSections:
    def test_every_section_but_the_trackers_is_switched_in_the_schemas_order(self) -> None:
        objects = [name for name, node in FORMAT["properties"].items() if node["type"] == "object"]
        trackers = ("story_trackers", "character_trackers")
        assert sections() == tuple(name for name in objects if name not in trackers)

    def test_a_frontend_calls_a_section_by_its_title(self) -> None:
        for name in sections():
            assert section_title(name) == FORMAT["properties"][name]["title"]

    def test_what_is_tracked_a_switch_each_and_a_tracker_while_it_lists_items(self) -> None:
        config = StoryStateConfig(sections={"stage": False}, story_trackers=["Days left"])
        assert config.tracked == {
            "setting": False,
            "stage": False,
            "story_trackers": True,
            "character_trackers": False,
            "conversation": False,
            "illustrator": False,
        }


class TestCast:
    def test_the_storys_names_then_whoever_is_on_stage_each_once(self) -> None:
        record = {"stage": {"characters": ["Mara", "the guard"]}}
        assert cast(record, ["Ilse", "Mara"]) == ["Ilse", "Mara", "the guard"]

    def test_an_empty_stage_leaves_the_storys_names(self) -> None:
        assert cast({}, ["Ilse"]) == ["Ilse"]
        assert cast({"stage": "nobody"}, []) == []


class TestScopes:
    def test_a_first_call_is_asked_against_the_followed_sections_empty(self) -> None:
        assert scope_in({}, ALL) == {
            "setting": {"place": "", "look": "", "time": ""},
            "stage": {"characters": []},
        }

    def test_the_record_is_shown_as_it_holds_it(self) -> None:
        record = {"setting": {"place": "The crypt", "look": "Wet stone", "time": "Night"}}
        assert scope_in(record, ALL)["setting"] == record["setting"]

    def test_a_section_switched_off_is_neither_asked_against_nor_told(self) -> None:
        config = StoryStateConfig(sections={"stage": True})
        assert "setting" not in scope_in({}, config)
        assert "setting" not in scope_prompt({}, config)

    def test_a_tracker_rides_while_it_lists_items_one_key_each(self) -> None:
        record = {**ON_STAGE, "character_trackers": {"Ilse": {"Health": "Bruised"}}}
        shown = scope_in(record, TRACKING)
        assert shown["story_trackers"] == {"Days left": ""}
        assert shown["character_trackers"] == {
            "Ilse": {"Health": "Bruised"},
            "Mara": {"Health": ""},
        }

    def test_the_play_is_told_the_setting_the_stage_and_the_trackers_alone(self) -> None:
        told = scope_prompt(ON_STAGE, TRACKING)
        assert set(told) == {"setting", "stage", "story_trackers", "character_trackers"}
        assert told["stage"] == {"characters": ["Ilse", "Mara"]}


class TestScopeOut:
    def test_a_full_key_is_required_a_change_optional_and_no_other_allowed(self) -> None:
        schema = scope_out(ON_STAGE, ALL)
        required = set(schema.get("required", []))
        assert {"conversation", "illustrator", QUESTION} <= required
        assert "setting" not in required
        assert schema.get("additionalProperties") is False
        assert not schema["properties"]["setting"].get("required")

    def test_an_empty_stage_is_asked_whole(self) -> None:
        stage = scope_out({}, ALL)["properties"]["stage"]
        assert set(stage["properties"]) == {"characters"}
        assert stage.get("required") == ["characters"]

    def test_a_stage_with_characters_is_asked_who_left_joined_or_has_a_name(self) -> None:
        stage = scope_out(ON_STAGE, ALL)["properties"]["stage"]
        assert set(stage["properties"]) == {"left", "joined", "renamed"}
        assert set(stage["properties"]["renamed"]["properties"]) == {"Ilse", "Mara"}

    def test_the_trackers_keys_are_the_authors_items(self) -> None:
        properties = scope_out(ON_STAGE, TRACKING)["properties"]
        assert set(properties["story_trackers"]["properties"]) == {"Days left"}
        characters = properties["character_trackers"]["properties"]
        assert set(characters) == {"Ilse", "Mara"}
        assert set(characters["Ilse"]["properties"]) == {"Health"}
        assert "story_trackers" not in scope_out(ON_STAGE, ALL)["properties"]

    def test_a_section_switched_off_is_not_asked_but_the_question_always_is(self) -> None:
        properties = scope_out(ON_STAGE, StoryStateConfig())["properties"]
        assert set(properties) == {QUESTION}


class TestReadUpdate:
    def test_a_key_of_its_type_is_taken_and_one_of_another_reads_empty(self) -> None:
        schema = scope_out(ON_STAGE, ALL)
        update = read_update(
            json.dumps(
                {
                    "setting": {"place": 3, "look": "Dark"},
                    "conversation": {"spoke": "Mara", "next": ["Ilse"]},
                    "illustrator": {"draw": "yes", "rating": "general"},
                    QUESTION: None,
                }
            ),
            schema,
        )
        assert update["setting"]["look"] == "Dark"
        assert update["setting"].get("place", "") == ""
        assert update["conversation"]["spoke"] == []
        assert update["conversation"]["next"] == ["Ilse"]
        assert update["illustrator"]["rating"] == "general"
        assert update.get(QUESTION, "") == ""

    def test_a_value_off_its_list_reads_empty(self) -> None:
        schema = scope_out(ON_STAGE, ALL)
        text = json.dumps({"illustrator": {"rating": "atmospheric"}, QUESTION: ""})
        assert read_update(text, schema)["illustrator"]["rating"] == ""

    @pytest.mark.parametrize("text", ["", "not json", "[1, 2]", '"setting"', '{"weather": "rain"}'])
    def test_a_text_holding_none_of_the_keys_is_no_update(self, text: str) -> None:
        with pytest.raises(ValueError):
            read_update(text, scope_out(ON_STAGE, ALL))


class TestApplyUpdate:
    def test_a_change_replaces_only_where_it_says_something(self) -> None:
        record = {"setting": {"place": "The crypt", "look": "Wet stone", "time": "Night"}}
        update = {"setting": {"place": "", "time": "Dawn"}}
        applied = apply_update(record, update, ALL)
        assert applied["setting"] == {"place": "The crypt", "look": "Wet stone", "time": "Dawn"}

    def test_a_full_key_replaces_what_stood_always(self) -> None:
        record = {**ON_STAGE, "conversation": {"spoke": ["Mara"], "addressed": ["Ilse"]}}
        update = {"conversation": {"spoke": [], "addressed": [], "next": [], "intervene": []}}
        assert apply_update(record, update, ALL)["conversation"]["spoke"] == []

    def test_the_stage_moves_by_who_left_and_who_joined(self) -> None:
        update = {"stage": {"left": ["Ilse"], "joined": ["Tomas"]}}
        assert apply_update(ON_STAGE, update, ALL)["stage"]["characters"] == ["Mara", "Tomas"]

    def test_an_empty_stage_takes_who_is_on_it_whole(self) -> None:
        update = {"stage": {"characters": ["Ilse", "the guard"]}}
        assert apply_update({}, update, ALL)["stage"]["characters"] == ["Ilse", "the guard"]

    def test_a_rename_carries_the_characters_tracked_items(self) -> None:
        record = {
            "stage": {"characters": ["the guard"]},
            "character_trackers": {"the guard": {"Health": "Cut"}},
        }
        update = {"stage": {"renamed": {"the guard": "Tomas"}}}
        applied = apply_update(record, update, TRACKING)
        assert applied["stage"]["characters"] == ["Tomas"]
        assert applied["character_trackers"] == {"Tomas": {"Health": "Cut"}}

    def test_what_was_not_requested_is_kept_as_it_stood(self) -> None:
        record: dict[str, Any] = {
            **ON_STAGE,
            "illustrator": {"draw": True, "moment": "A stair"},
            "weather": "rain",
        }
        config = StoryStateConfig(sections={"stage": True})
        applied = apply_update(record, {"stage": {"left": ["Ilse"]}}, config)
        assert applied["illustrator"] == record["illustrator"]
        assert applied["weather"] == "rain"


class TestResponseJson:
    def test_a_top_level_key_a_line_unindented(self) -> None:
        schema = scope_out(ON_STAGE, TRACKING)
        shown = response_json(schema)
        keyed = [line for line in shown.splitlines() if line.startswith('"')]
        assert [line.split('"')[1] for line in keyed] == list(schema["properties"])
        assert not any(line[:1].isspace() for line in shown.splitlines())
