"""What a state holds, tested from the module's contract.

The schema is the state's one definition (`format/schema.json`): its
top-level objects are the sections, a frontend calling each by its
title, and a story switches every section on or off but the two
trackers, which are on while they list items (`StoryStateConfig`,
`tracked`); a reader lists a record by the schema's outline
(`outline`). A record makes three scopes of the sections followed: what
the supervisor is asked against (`scope_in`), each key as the record
holds it and empty where it holds nothing yet; what the play's context
is told (`scope_prompt`), an empty value left out; and the schema its
answer is held to (`scope_out`) — a key requested in full required, one
requesting the change optional but for a text the record holds empty,
required until it is given, a section required while a key of its is,
no other allowed, the stage asked whole while empty and else by who
left or joined, the trackers' keys made of the author's items, a
character's for each one on stage but "unknown". The update is read
leniently (`read_update`) and applied to the record (`apply_update`): a
change only where it says something, a full key always, the stage's
characters moved — who left and joined being the update's own — the day
counted by the model and corrected, a tracker's item the author no longer
lists left out, every character's, and any other key not requested kept. What
is stored of an update leaves its empty values out (`pruned`). The
author's edits are a merge patch on a state's overrides
(`merge_overrides`), laid on its record wherever it is read
(`apply_overrides`). A place opens on a capital as a record or an edit
is saved. What the play is told is also listed as facts (`facts_of`): the
scene's, the setting's then the world's items, and each character's, an
item's name lowercase at its start. The names a call chooses from are the story's own
and whoever is on stage but "unknown" (`cast`); the schema is shown a key
a line (`response_json`). The four examples beside the schema are what
the code makes of each other.
"""

import json
import re
from importlib.resources import files
from typing import Any

import pytest

from otaku.agents.supervisor.state import (
    QUESTION,
    StoryStateConfig,
    apply_overrides,
    apply_update,
    cast,
    facts_of,
    merge_overrides,
    on_stage,
    outline,
    pruned,
    read_update,
    response_json,
    scope_in,
    scope_out,
    scope_prompt,
    section_title,
    sections,
)

FORMAT = files("otaku.agents.supervisor") / "format"
SCHEMA = json.loads((FORMAT / "schema.json").read_text(encoding="utf-8"))
ALL = StoryStateConfig(sections=dict.fromkeys(sections(), True))
TRACKING = StoryStateConfig(
    sections=dict.fromkeys(sections(), True),
    world_trackers=["Days left"],
    character_trackers=["Health"],
)
ON_STAGE = {"stage": {"characters": ["Ilse", "Mara"]}}
SET = {"setting": {"place": "The crypt", "day": 2, "time": "night"}}


class TestSections:
    def test_every_section_but_the_trackers_is_switched_in_the_schemas_order(self) -> None:
        objects = [name for name, node in SCHEMA["properties"].items() if node["type"] == "object"]
        trackers = ("world", "characters")
        assert sections() == tuple(name for name in objects if name not in trackers)

    def test_a_frontend_calls_a_section_by_its_title(self) -> None:
        for name in sections():
            assert section_title(name) == SCHEMA["properties"][name]["title"]

    def test_what_is_tracked_a_switch_each_and_a_tracker_while_it_lists_items(self) -> None:
        config = StoryStateConfig(sections={"stage": False}, world_trackers=["Days left"])
        assert config.tracked == {
            "setting": False,
            "stage": False,
            "world": True,
            "characters": False,
            "conversation": False,
        }

    def test_a_tracker_listing_nothing_is_not_followed_whatever_a_flag_says(self) -> None:
        config = StoryStateConfig(sections={"world": True})
        assert config.tracked["world"] is False


class TestOutline:
    def test_a_section_by_its_keys_a_tracker_by_none_and_a_plain_key_as_none(self) -> None:
        listed = outline()
        assert list(listed) == list(SCHEMA["properties"])
        assert listed["setting"] == tuple(SCHEMA["properties"]["setting"]["properties"])
        assert listed["world"] == ()
        assert listed["characters"] == ()
        assert listed[QUESTION] is None


class TestOnStage:
    def test_who_is_on_the_stage_as_it_names_them_unknown_too(self) -> None:
        assert on_stage({"stage": {"characters": ["Ilse", " unknown ", ""]}}) == ["Ilse", "unknown"]

    def test_a_record_with_no_stage_has_nobody(self) -> None:
        assert on_stage({}) == []
        assert on_stage({"stage": "nobody"}) == []


class TestCast:
    def test_the_storys_names_then_whoever_is_on_stage_each_once(self) -> None:
        record = {"stage": {"characters": ["mara", "the guard"]}}
        assert cast(record, ["Ilse", "Mara"]) == ["Ilse", "Mara", "the guard"]

    def test_unknown_is_no_name_to_choose_from(self) -> None:
        record = {"stage": {"characters": ["Ilse", "Unknown"]}}
        assert cast(record, []) == ["Ilse"]

    def test_an_empty_stage_leaves_the_storys_names(self) -> None:
        assert cast({}, ["Ilse"]) == ["Ilse"]
        assert cast({"stage": "nobody"}, []) == []


class TestScopes:
    def test_a_first_call_is_asked_against_the_followed_sections_empty(self) -> None:
        shown = scope_in({}, ALL)
        assert set(shown) == {"setting", "stage"}
        assert shown["stage"] == {"characters": []}
        assert {key: shown["setting"][key] for key in ("place", "time")} == dict.fromkeys(
            ("place", "time"), ""
        )
        assert not shown["setting"].get("day")

    def test_the_record_is_shown_as_it_holds_it(self) -> None:
        assert scope_in(SET, ALL)["setting"] == SET["setting"]

    def test_what_the_model_alone_reports_is_never_shown_back(self) -> None:
        # whether a new day began, who left or joined: said once, of one turn
        record = {
            "setting": {"place": "The crypt", "new_day": True},
            "stage": {"characters": ["Ilse"], "left": ["Mara"], "joined": ["Ilse"]},
            "conversation": {"spoke": "Ilse"},
        }
        shown = scope_in(record, ALL)
        assert "new_day" not in shown["setting"]
        assert shown["stage"] == {"characters": ["Ilse"]}
        assert "conversation" not in shown

    def test_a_section_switched_off_is_neither_asked_against_nor_told(self) -> None:
        config = StoryStateConfig(sections={"stage": True})
        assert "setting" not in scope_in(SET, config)
        assert "setting" not in scope_prompt(SET, config)

    def test_a_tracker_rides_while_it_lists_items_one_key_each(self) -> None:
        record = {**ON_STAGE, "characters": {"Ilse": {"Health": "Bruised"}}}
        shown = scope_in(record, TRACKING)
        assert shown["world"] == {"Days left": ""}
        assert shown["characters"] == {
            "Ilse": {"Health": "Bruised"},
            "Mara": {"Health": ""},
        }
        assert "world" not in scope_in(record, ALL)

    def test_unknown_on_stage_is_never_tracked(self) -> None:
        record = {"stage": {"characters": ["Ilse", "unknown"]}}
        assert set(scope_in(record, TRACKING)["characters"]) == {"Ilse"}
        characters = scope_out(record, TRACKING)["properties"]["characters"]
        assert set(characters["properties"]) == {"Ilse"}

    def test_the_play_is_told_what_the_record_holds_of_the_setting_the_stage_and_trackers(
        self,
    ) -> None:
        record = {
            **SET,
            **ON_STAGE,
            "world": {"Days left": "Three"},
            "characters": {"Ilse": {"Health": "Bruised"}},
            "conversation": {"spoke": "Ilse", "next": "Mara"},
            QUESTION: "Who holds the key?",
        }
        told = scope_prompt(record, TRACKING)
        assert told == {
            # the place and the time of day, never the day
            "setting": {"place": "The crypt", "time": "night"},
            "stage": {"characters": ["Ilse", "Mara"]},
            "world": {"Days left": "Three"},
            "characters": {"Ilse": {"Health": "Bruised"}},
        }

    def test_the_play_is_told_nothing_of_an_empty_value(self) -> None:
        record = {"setting": {"place": "The crypt", "time": ""}, "stage": {"characters": []}}
        assert scope_prompt(record, ALL) == {"setting": {"place": "The crypt"}}
        assert scope_prompt({}, TRACKING) == {}


class TestScopeOut:
    def test_a_full_key_is_required_and_no_other_key_allowed(self) -> None:
        schema = scope_out({**SET, **ON_STAGE}, ALL)
        assert {"conversation", QUESTION} <= set(schema["required"])
        assert schema["additionalProperties"] is False
        conversation = schema["properties"]["conversation"]
        assert set(conversation["required"]) == set(conversation["properties"])
        assert conversation["additionalProperties"] is False

    def test_a_change_is_optional_where_the_record_holds_it(self) -> None:
        setting = scope_out({**SET, **ON_STAGE}, ALL)["properties"]["setting"]
        assert set(setting["required"]) == {"new_day"}

    def test_a_text_the_record_holds_empty_is_required_until_given(self) -> None:
        record = {"setting": {"place": "", "time": "night", "day": 1}, **ON_STAGE}
        setting = scope_out(record, ALL)["properties"]["setting"]
        assert set(setting["required"]) == {"place", "new_day"}

    def test_a_section_is_required_while_a_key_of_its_is(self) -> None:
        # the setting for its new day; the stage asked whole on an empty one
        assert {"setting", "stage"} <= set(scope_out({}, ALL)["required"])
        assert "stage" not in scope_out({**SET, **ON_STAGE}, ALL)["required"]
        assert "setting" in scope_out({**SET, **ON_STAGE}, ALL)["required"]

    def test_a_number_never_given_is_not_required(self) -> None:
        setting = scope_out({}, ALL)["properties"]["setting"]
        assert "day" in setting["properties"] and "day" not in setting["required"]

    def test_otakus_own_keywords_never_reach_the_engine(self) -> None:
        sent = json.dumps(scope_out(ON_STAGE, TRACKING))
        assert '"scope"' not in sent and '"request"' not in sent and '"title"' not in sent

    def test_an_empty_stage_is_asked_whole(self) -> None:
        stage = scope_out({}, ALL)["properties"]["stage"]
        assert set(stage["properties"]) == {"characters"}
        assert stage["required"] == ["characters"]

    def test_a_stage_with_characters_is_asked_who_left_or_joined(self) -> None:
        stage = scope_out(ON_STAGE, ALL)["properties"]["stage"]
        assert set(stage["properties"]) == {"left", "joined"}
        assert stage["required"] == []

    def test_the_trackers_keys_are_the_authors_items_required_until_given(self) -> None:
        record = {**ON_STAGE, "characters": {"Ilse": {"Health": "Bruised"}}}
        properties = scope_out(record, TRACKING)["properties"]
        world = properties["world"]
        assert set(world["properties"]) == {"Days left"} and world["required"] == ["Days left"]
        characters = properties["characters"]
        assert set(characters["properties"]) == {"Ilse", "Mara"}
        assert set(characters["properties"]["Ilse"]["properties"]) == {"Health"}
        assert characters["properties"]["Ilse"]["required"] == []
        assert characters["required"] == ["Mara"]
        assert "world" not in scope_out(ON_STAGE, ALL)["properties"]

    def test_a_character_tracker_has_nobody_to_ask_on_an_empty_stage(self) -> None:
        assert "characters" not in scope_out({}, TRACKING)["properties"]

    def test_a_section_switched_off_is_not_asked_but_the_question_always_is(self) -> None:
        properties = scope_out(ON_STAGE, StoryStateConfig())["properties"]
        assert set(properties) == {QUESTION}


class TestReadUpdate:
    def test_a_key_of_its_type_is_taken_and_one_of_another_reads_empty(self) -> None:
        schema = scope_out({**SET, **ON_STAGE}, ALL)
        update = read_update(
            json.dumps(
                {
                    "setting": {"place": 3, "time": " dusk ", "new_day": "yes", "day": "4"},
                    "stage": {"left": "Mara", "joined": ["Tomas", "", 7]},
                    "conversation": {"spoke": ["Mara"], "next": "Ilse"},
                    QUESTION: None,
                }
            ),
            schema,
        )
        assert update["setting"]["time"] == "dusk"
        assert update["setting"]["place"] == ""
        assert update["setting"]["new_day"] is False
        assert update["setting"].get("day") is None
        assert update["stage"] == {"left": [], "joined": ["Tomas"]}
        assert update["conversation"]["spoke"] == ""
        assert update["conversation"]["next"] == "Ilse"
        assert update[QUESTION] == ""

    def test_a_day_counted_as_a_whole_float_is_its_number(self) -> None:
        schema = scope_out(SET, ALL)
        update = read_update(json.dumps({"setting": {"day": 3.0, "new_day": True}}), schema)
        assert update["setting"]["day"] == 3

    def test_the_time_of_day_is_the_models_words(self) -> None:
        schema = scope_out(SET, ALL)
        text = json.dumps({"setting": {"time": "late afternoon, the third bell"}})
        assert read_update(text, schema)["setting"]["time"] == "late afternoon, the third bell"

    def test_a_key_not_requested_is_not_read(self) -> None:
        schema = scope_out(ON_STAGE, StoryStateConfig(sections={"stage": True}))
        update = read_update(json.dumps({"stage": {}, "weather": "rain", QUESTION: ""}), schema)
        assert "weather" not in update and "setting" not in update

    @pytest.mark.parametrize("text", ["", "not json", "[1, 2]", '"setting"', '{"weather": "rain"}'])
    def test_a_text_holding_none_of_the_keys_is_no_update(self, text: str) -> None:
        with pytest.raises(ValueError):
            read_update(text, scope_out(ON_STAGE, ALL))


class TestApplyUpdate:
    def test_a_change_replaces_only_where_it_says_something(self) -> None:
        update = {"setting": {"place": "", "time": "dawn", "new_day": False}}
        applied = apply_update(SET, update, ALL)
        assert applied["setting"]["place"] == "The crypt"
        assert applied["setting"]["time"] == "dawn"

    def test_a_full_key_replaces_what_stood_always(self) -> None:
        record = {**ON_STAGE, "conversation": {"spoke": "Mara", "addressed": "Ilse"}}
        update = {"conversation": {"spoke": "", "addressed": "", "next": "", "intervene": ""}}
        assert apply_update(record, update, ALL)["conversation"]["spoke"] == ""

    def test_the_stage_moves_by_who_left_and_who_joined(self) -> None:
        update = {"stage": {"left": ["ilse"], "joined": ["Tomas", "mara"]}}
        stage = apply_update(ON_STAGE, update, ALL)["stage"]
        assert stage["characters"] == ["Mara", "Tomas"]
        assert (stage["left"], stage["joined"]) == (["ilse"], ["Tomas", "mara"])

    def test_who_left_and_joined_are_the_updates_own_never_an_earlier_ones(self) -> None:
        record = {"stage": {"characters": ["Mara", "Tomas"], "left": ["Ilse"], "joined": ["Tomas"]}}
        stage = apply_update(record, {"stage": {"left": [], "joined": []}}, ALL)["stage"]
        assert stage == {"characters": ["Mara", "Tomas"], "left": [], "joined": []}

    def test_an_empty_stage_takes_who_is_on_it_whole(self) -> None:
        update = {"stage": {"characters": ["Ilse", "unknown"]}}
        assert apply_update({}, update, ALL)["stage"]["characters"] == ["Ilse", "unknown"]

    def test_unknown_leaves_and_one_named_at_last_joins_by_name(self) -> None:
        record = {"stage": {"characters": ["Ilse", "unknown"]}}
        update = {"stage": {"left": ["Unknown"], "joined": ["Tomas"]}}
        assert apply_update(record, update, ALL)["stage"]["characters"] == ["Ilse", "Tomas"]

    def test_a_tracker_item_changes_where_it_says_something(self) -> None:
        record = {
            **ON_STAGE,
            "world": {"Days left": "Three"},
            "characters": {"Ilse": {"Health": "Bruised"}, "Mara": {"Health": "Unhurt"}},
        }
        update = {
            "world": {"Days left": ""},
            "characters": {"Ilse": {"Health": ""}, "Mara": {"Health": "Cut"}},
        }
        applied = apply_update(record, update, TRACKING)
        assert applied["world"] == {"Days left": "Three"}
        assert applied["characters"] == {
            "Ilse": {"Health": "Bruised"},
            "Mara": {"Health": "Cut"},
        }

    def test_a_character_off_stage_keeps_what_was_tracked_of_them(self) -> None:
        record = {
            "stage": {"characters": ["Mara"]},
            "characters": {"Ilse": {"Health": "Bruised"}},
        }
        update = {"characters": {"Mara": {"Health": "Cut"}}}
        applied = apply_update(record, update, TRACKING)
        assert applied["characters"] == {
            "Ilse": {"Health": "Bruised"},
            "Mara": {"Health": "Cut"},
        }

    def test_an_item_the_author_no_longer_lists_leaves_the_record(self) -> None:
        record = {
            **ON_STAGE,
            "world": {"Days left": "Three", "Moon": "Full"},
            "characters": {
                "Ilse": {"Health": "Bruised", "Mood": "Wary"},
                "Tomas": {"Health": "Cut", "Mood": "Calm"},  # off stage
            },
        }
        update = {"world": {"Days left": "Two"}, "characters": {}}
        applied = apply_update(record, update, TRACKING)
        assert applied["world"] == {"Days left": "Two"}
        assert applied["characters"] == {
            "Ilse": {"Health": "Bruised"},
            "Tomas": {"Health": "Cut"},
        }

    def test_a_tracker_listing_nothing_leaves_no_items_in_the_record(self) -> None:
        record = {
            **ON_STAGE,
            "world": {"Days left": "Three"},
            "characters": {"Ilse": {"Health": "Bruised"}},
        }
        applied = apply_update(record, {"stage": {"left": [], "joined": []}}, ALL)
        assert not applied.get("world") and not applied.get("characters")

    def test_a_place_opens_on_a_capital_as_the_record_is_made(self) -> None:
        update = {"setting": {"place": "the old Mill", "new_day": False}}
        assert apply_update(SET, update, ALL)["setting"]["place"] == "The old Mill"

    @pytest.mark.parametrize(
        "place", ["\u0434\u0432\u043e\u0440", '"the inn"', "\u6771\u4eac", "The stair"]
    )
    def test_only_a_lowercase_first_letter_is_made_a_capital(self, place: str) -> None:
        update = {"setting": {"place": place, "new_day": False}}
        made = apply_update(SET, update, ALL)["setting"]["place"]
        assert made == (place[:1].upper() + place[1:] if place[:1].islower() else place)

    def test_the_update_keeps_the_place_as_the_model_wrote_it(self) -> None:
        update = {"setting": {"place": "the old Mill", "new_day": False}}
        apply_update(SET, update, ALL)
        assert update["setting"]["place"] == "the old Mill"

    def test_what_was_not_requested_is_kept_as_it_stood(self) -> None:
        record: dict[str, Any] = {**SET, **ON_STAGE, "weather": "rain"}
        config = StoryStateConfig(sections={"stage": True})
        applied = apply_update(record, {"stage": {"left": ["Ilse"], "joined": []}}, config)
        assert applied["setting"] == SET["setting"]
        assert applied["weather"] == "rain"


class TestTheDay:
    @pytest.mark.parametrize(
        ("counted", "day"),
        [(None, 1), (0, 1), (-2, 1), (1, 1), (4, 4)],
    )
    def test_a_first_states_day_is_as_counted_one_where_it_counts_none(
        self, counted: int | None, day: int
    ) -> None:
        update = {"setting": {"day": counted, "new_day": False}}
        assert apply_update({}, update, ALL)["setting"]["day"] == day

    @pytest.mark.parametrize("counted", [None, 1, 3, 7])
    def test_no_new_day_keeps_the_day_whatever_the_count(self, counted: int | None) -> None:
        update = {"setting": {"day": counted, "new_day": False}}
        assert apply_update(SET, update, ALL)["setting"]["day"] == 2

    @pytest.mark.parametrize(("counted", "day"), [(None, 3), (1, 3), (2, 3), (3, 3), (6, 6)])
    def test_a_new_day_moves_it_on_by_one_at_least_further_where_the_count_does(
        self, counted: int | None, day: int
    ) -> None:
        update = {"setting": {"day": counted, "new_day": True}}
        assert apply_update(SET, update, ALL)["setting"]["day"] == day

    def test_a_day_is_left_alone_where_the_setting_is_not_followed(self) -> None:
        config = StoryStateConfig(sections={"stage": True})
        applied = apply_update({**SET, **ON_STAGE}, {"stage": {"left": [], "joined": []}}, config)
        assert applied["setting"]["day"] == 2


class TestPruned:
    def test_the_empty_values_are_left_out_an_object_emptied_so_too(self) -> None:
        update = {
            "setting": {"place": "", "time": "dusk", "new_day": False, "day": None},
            "stage": {"left": [], "joined": []},
            "conversation": {"spoke": "", "next": ""},
            QUESTION: "",
        }
        assert pruned(update) == {"setting": {"time": "dusk", "new_day": False}}

    def test_false_and_a_number_say_something(self) -> None:
        assert pruned({"a": False, "b": 0, "c": {"d": {}}}) == {"a": False, "b": 0}


class TestOverrides:
    def test_an_edit_is_laid_on_the_record_key_by_key(self) -> None:
        record = {**SET, **ON_STAGE}
        read = apply_overrides(record, {"setting": {"place": "The stair"}})
        assert read["setting"] == {**SET["setting"], "place": "The stair"}
        assert read["stage"] == ON_STAGE["stage"]
        assert record["setting"]["place"] == "The crypt"  # the record as the review made it

    def test_a_list_is_laid_on_whole(self) -> None:
        read = apply_overrides(ON_STAGE, {"stage": {"characters": ["Mara"]}})
        assert read["stage"]["characters"] == ["Mara"]

    def test_no_edits_leave_the_record_as_it_stands(self) -> None:
        assert apply_overrides(SET, {}) == SET

    def test_a_patch_merges_into_the_edits_the_rest_kept(self) -> None:
        held = {"setting": {"place": "The stair"}, "world": {"Days left": "Two"}}
        merged = merge_overrides(held, {"setting": {"time": "dawn"}})
        assert merged == {
            "setting": {"place": "The stair", "time": "dawn"},
            "world": {"Days left": "Two"},
        }

    def test_an_edited_place_opens_on_a_capital(self) -> None:
        merged = merge_overrides({}, {"setting": {"place": "the stair"}})
        assert merged == {"setting": {"place": "The stair"}}

    def test_null_takes_one_edit_back_an_emptied_object_with_it(self) -> None:
        held = {"setting": {"place": "The stair"}, "world": {"Days left": "Two"}}
        assert merge_overrides(held, {"setting": {"place": None}}) == {
            "world": {"Days left": "Two"}
        }
        assert merge_overrides(held, {"world": None}) == {"setting": {"place": "The stair"}}

    def test_null_for_an_edit_never_made_changes_nothing(self) -> None:
        held = {"setting": {"place": "The stair"}}
        assert merge_overrides(held, {"setting": {"time": None}, "stage": None}) == held

    def test_no_patch_takes_every_edit_back(self) -> None:
        assert merge_overrides({"setting": {"place": "The stair"}}, None) == {}

    def test_a_value_replaces_an_object_and_an_object_a_value(self) -> None:
        assert merge_overrides({"a": {"b": "c"}}, {"a": "d"}) == {"a": "d"}
        assert merge_overrides({"a": "d"}, {"a": {"b": "c"}}) == {"a": {"b": "c"}}

    def test_the_edits_given_are_not_changed(self) -> None:
        held = {"setting": {"place": "The stair"}}
        merge_overrides(held, {"setting": {"place": None, "time": "dawn"}})
        assert held == {"setting": {"place": "The stair"}}


class TestFactsOf:
    def test_the_scene_is_the_settings_then_the_worlds_items(self) -> None:
        told = {"setting": {"place": "The crypt", "time": "night"}, "world": {"Days left": "Three"}}
        scene, _ = facts_of(told)
        assert list(scene.items()) == [
            ("place", "The crypt"),
            ("time", "night"),
            ("Days left", "Three"),
        ]

    def test_a_characters_item_reads_lowercase_at_its_start(self) -> None:
        told = {"characters": {"Ilse": {"Health": "Bruised", "Trust in Mara": "Low"}}}
        _, characters = facts_of(told)
        assert characters == {"Ilse": {"health": "Bruised", "trust in Mara": "Low"}}

    def test_a_character_with_no_items_is_left_out(self) -> None:
        _, characters = facts_of({"characters": {"Ilse": {}, "Mara": {"Health": "Unhurt"}}})
        assert list(characters) == ["Mara"]

    def test_nothing_told_is_no_facts(self) -> None:
        assert facts_of({}) == ({}, {})


class TestResponseJson:
    def test_a_top_level_key_a_line_unindented(self) -> None:
        schema = scope_out(ON_STAGE, TRACKING)
        shown = response_json(schema)
        lines = shown.splitlines()
        assert (lines[0], lines[-1]) == ("{", "}")
        keyed = [line for line in lines if line.startswith('"')]
        assert [line.split('"')[1] for line in keyed] == list(schema["properties"])
        assert not any(line[:1].isspace() for line in lines)

    def test_each_key_is_empty_of_its_type_and_the_whole_reads_as_json(self) -> None:
        shown = response_json(scope_out({}, ALL))
        data = json.loads(_uncommented(shown))
        assert data["setting"] == {"place": "", "new_day": False, "day": 0, "time": ""}
        assert data["stage"] == {"characters": []}
        assert data[QUESTION] == ""

    def test_beside_each_key_what_it_and_the_keys_inside_it_are_for(self) -> None:
        shown = response_json(scope_out({}, ALL))
        line = next(line for line in shown.splitlines() if line.startswith('"setting"'))
        described = SCHEMA["properties"]["setting"]
        assert described["description"] in line
        assert f"place: {described['properties']['place']['description']}" in line


class TestTheExamples:
    """The four examples beside the schema: a record, a response to it,
    and what the code makes of them."""

    CONFIG = StoryStateConfig(
        sections=dict.fromkeys(sections(), True),
        world_trackers=["Who is lying", "Days until the ritual"],
        character_trackers=["Health", "Trust", "Wearing"],
    )

    def test_the_full_record_is_the_response_applied_to_the_record(self) -> None:
        record, response = _example("in"), _example("out")
        assert apply_update(record, response, self.CONFIG) == _example("full")

    def test_what_the_play_is_told_is_the_full_records_prompt_scope(self) -> None:
        assert scope_prompt(_example("full"), self.CONFIG) == _example("prompt")

    def test_the_response_is_one_the_schema_takes(self) -> None:
        schema = scope_out(_example("in"), self.CONFIG)
        response = _example("out")
        assert set(response) <= set(schema["properties"])
        assert set(schema["required"]) <= set(response)


def _example(name: str) -> dict[str, Any]:
    """`example_<name>.jsonc` beside the schema, its comments left out."""
    text = (FORMAT / f"example_{name}.jsonc").read_text(encoding="utf-8")
    return json.loads(_uncommented(text))  # type: ignore[no-any-return]


def _uncommented(text: str) -> str:
    """JSON with a `//` comment after its values: the comments left out —
    none of the examples' texts holds two slashes."""
    return re.sub(r"\s*//[^\n]*", "", text)
