"""What a state holds, tested from the module's contract.

A story switches every section on or off but the two trackers, which are
on while they list items (`sections`, `StoryStateConfig.tracked`). Who
is in the scene is the characters section's keys (`in_scene`), and the
names a call chooses from are the story's own and theirs (`cast`). A
record makes three scopes of the sections followed: what the supervisor
is asked against (`scope_in`) — each key as the record holds it, a text
held empty shown as "[requested]" but the date, the items the author no
longer lists shown once, and everyone in the scene under the characters
section; what the play is told (`scope_prompt`) — an empty value left out
but everyone in the scene; and the schema the answer is held to
(`scope_out`) — a "[requested]" text required, who joined an empty
stage, and a date the days rolled past without the code moving it, the
stage asking who left, joined or was renamed, the trackers'
keys the author's items, a character's for each one in the scene. The
update is read leniently, "[requested]" written back read as nothing
(`read_update`), and applied (`apply_update`): a key the record shows a
change, any other the update's own; who left taken out of the characters
section with their items, a renamed one's entry carried to the name, who
joined added with none — a name reported both leaving and joining, one
leaving who was not there, or joining as the name a rename gives,
moving no one; the conversation naming only someone in the scene, before
the update or after it; the days passed and the date moved on by the days
rolled over, a date given standing as written; a tracker's item no longer
listed left out, a character staying; any other key kept. A place opens
on a capital as a record or an edit is saved. The author's edits are a
merge patch on a state's overrides (`merge_overrides`), laid on its record
wherever it is read (`apply_overrides`). What the play is told is listed
as facts (`facts_of`). The four examples beside the schema are what the
code makes of each other.
"""

import json
import re
from importlib.resources import files
from typing import Any

import pytest

from otaku.agents.schema import generate_schema_example
from otaku.agents.supervisor.state import (
    QUESTION,
    StateFacts,
    StoryStateConfig,
    apply_overrides,
    apply_update,
    cast,
    facts_of,
    in_scene,
    merge_overrides,
    read_update,
    scope_in,
    scope_out,
    scope_prompt,
    sections,
)

FORMAT = files("otaku.agents.supervisor") / "format"
SCHEMA = json.loads((FORMAT / "schema.json").read_text(encoding="utf-8"))
REQUESTED = "[requested]"
ALL = StoryStateConfig(sections=dict.fromkeys(sections(), True))
TRACKING = StoryStateConfig(
    sections=dict.fromkeys(sections(), True),
    world_trackers=["Days left"],
    character_trackers=["Health"],
)
SCENE = {"characters": {"Ilse": {}, "Mara": {}}}
SET = {"setting": {"place": "The crypt", "time": "night", "days_passed": 2}}


class TestSections:
    def test_every_section_but_the_trackers_is_switched_in_the_schemas_order(self) -> None:
        objects = [name for name, node in SCHEMA["properties"].items() if node["type"] == "object"]
        assert sections() == tuple(name for name in objects if name not in ("world", "characters"))

    def test_what_is_tracked_a_switch_each_and_a_tracker_while_it_lists_items(self) -> None:
        config = StoryStateConfig(sections={"stage": False}, world_trackers=["Days left"])
        assert config.tracked == {
            "setting": False,
            "world": True,
            "characters": False,
            "stage": False,
            "conversation": False,
        }

    def test_a_tracker_listing_nothing_is_not_followed_whatever_a_flag_says(self) -> None:
        assert StoryStateConfig(sections={"world": True}).tracked["world"] is False


class TestInScene:
    def test_who_is_in_the_scene_is_the_characters_sections_keys(self) -> None:
        record = {"characters": {"Ilse": {"Health": "Bruised"}, "the hooded stranger": {}}}
        assert in_scene(record) == ["Ilse", "the hooded stranger"]

    def test_a_record_with_no_characters_has_nobody(self) -> None:
        assert in_scene({}) == []
        assert in_scene({"characters": "nobody"}) == []

    def test_a_stage_list_left_by_an_older_record_names_nobody(self) -> None:
        assert in_scene({"stage": {"characters": ["Ilse"]}}) == []


class TestCast:
    def test_the_storys_names_then_whoever_is_in_the_scene_each_once(self) -> None:
        record = {"characters": {"mara": {}, "the hooded stranger": {}}}
        assert cast(record, ["Ilse", "Mara"]) == ["Ilse", "Mara", "the hooded stranger"]

    def test_an_empty_scene_leaves_the_storys_names(self) -> None:
        assert cast({}, ["Ilse"]) == ["Ilse"] and cast({}, []) == []


class TestScopeIn:
    def test_a_first_call_is_asked_for_every_text_but_the_date(self) -> None:
        shown = scope_in({}, ALL)
        assert shown["setting"] == {"place": REQUESTED, "date": "", "time": REQUESTED}

    def test_a_first_call_shows_no_stage_and_no_characters(self) -> None:
        shown = scope_in({}, TRACKING)
        assert "stage" not in shown and "characters" not in shown
        assert shown["world"] == {"Days left": REQUESTED}

    def test_the_record_is_shown_as_it_holds_it(self) -> None:
        record = {"setting": {"place": "The crypt", "date": "1888-03-12", "time": "night"}}
        assert scope_in(record, ALL)["setting"] == record["setting"]

    def test_an_empty_date_is_never_requested(self) -> None:
        assert scope_in(SET, ALL)["setting"]["date"] == ""

    def test_what_the_record_alone_holds_or_the_model_alone_reports_is_never_shown(self) -> None:
        record = {
            "setting": {"place": "The crypt", "days_passed": 4, "days_rolled_over": 1},
            "stage": {"left": ["Tomas"], "joined": ["Ilse"], "renamed": {"x": "Ilse"}},
            "conversation": {"spoke": "Ilse"},
            QUESTION: "Who holds the key?",
            **SCENE,
        }
        shown = scope_in(record, ALL)
        assert set(shown["setting"]) == {"place", "date", "time"}
        assert "stage" not in shown and "conversation" not in shown and QUESTION not in shown

    def test_everyone_in_the_scene_is_listed_once_under_the_characters(self) -> None:
        shown = scope_in({**SET, **SCENE}, ALL)
        assert shown["characters"] == {"Ilse": {}, "Mara": {}}
        assert "stage" not in shown

    def test_a_characters_empty_item_is_requested_a_held_one_shown(self) -> None:
        record = {"characters": {"Ilse": {"Health": "Bruised"}, "Mara": {}}}
        assert scope_in(record, TRACKING)["characters"] == {
            "Ilse": {"Health": "Bruised"},
            "Mara": {"Health": REQUESTED},
        }

    def test_a_world_item_held_is_shown_an_empty_one_requested(self) -> None:
        record = {"world": {"Days left": "Three"}}
        assert scope_in(record, TRACKING)["world"] == {"Days left": "Three"}
        assert scope_in({}, TRACKING)["world"] == {"Days left": REQUESTED}

    def test_an_item_no_longer_listed_is_shown_after_the_listed_ones(self) -> None:
        record = {
            "world": {"Days left": "Three", "Moon": "Full"},
            "characters": {"Ilse": {"Health": "Bruised", "Mood": "Wary"}},
        }
        shown = scope_in(record, TRACKING)
        assert list(shown["world"].items()) == [("Days left", "Three"), ("Moon", "Full")]
        assert list(shown["characters"]["Ilse"]) == ["Health", "Mood"]

    def test_a_reworded_item_shows_the_old_beside_the_new_requested(self) -> None:
        reworded = StoryStateConfig(
            sections=dict.fromkeys(sections(), True), character_trackers=["Mood toward Ilse"]
        )
        record = {"characters": {"Mara": {"Mood": "Wary"}}}
        assert scope_in(record, reworded)["characters"] == {
            "Mara": {"Mood toward Ilse": REQUESTED, "Mood": "Wary"}
        }

    def test_an_unlisted_item_holding_nothing_is_not_shown(self) -> None:
        record = {"world": {"Moon": " "}}
        assert "Moon" not in scope_in(record, TRACKING)["world"]

    def test_a_section_switched_off_is_not_shown(self) -> None:
        assert "setting" not in scope_in(SET, StoryStateConfig(sections={"stage": True}))

    def test_the_sections_keep_the_schemas_order(self) -> None:
        record = {**SET, "world": {"Days left": "Three"}, **SCENE}
        order = [name for name in SCHEMA["properties"] if name in scope_in(record, TRACKING)]
        assert list(scope_in(record, TRACKING)) == order


class TestScopeOut:
    def test_nothing_is_required_once_every_text_is_given(self) -> None:
        record = {
            "setting": {"place": "The crypt", "time": "night"},
            "world": {"Days left": "Three"},
            "characters": {"Ilse": {"Health": "Bruised"}},
        }
        assert scope_out(record, TRACKING)["required"] == []

    def test_a_requested_text_is_required_its_section_with_it(self) -> None:
        schema = scope_out({"setting": {"place": "", "time": "night"}, **SCENE}, ALL)
        assert schema["properties"]["setting"]["required"] == ["place"]
        assert "setting" in schema["required"]

    def test_a_date_is_not_required_where_none_is_held(self) -> None:
        setting = scope_out({}, ALL)["properties"]["setting"]
        assert "date" in setting["properties"] and "date" not in setting["required"]

    def test_a_date_the_days_rolled_past_without_moving_it_is_required(self) -> None:
        record = {"setting": {"date": "the third day of Frostmoon", "days_rolled_over": 1}}
        setting = scope_out({**record, **SCENE}, ALL)["properties"]["setting"]
        assert "date" in setting["required"]

    @pytest.mark.parametrize(
        "setting",
        [
            {"date": "1888-03-12", "days_rolled_over": 1},  # the code moved it
            {"date": "the third day of Frostmoon", "days_rolled_over": 0},
            {"date": "", "days_rolled_over": 2},
        ],
    )
    def test_a_date_moved_or_with_no_day_rolled_over_is_not_required(
        self, setting: dict[str, Any]
    ) -> None:
        schema = scope_out({"setting": setting, **SCENE}, ALL)["properties"]["setting"]
        assert "date" not in schema["required"]

    def test_the_days_rolled_over_are_asked_for_never_required(self) -> None:
        setting = scope_out({**SET, **SCENE}, ALL)["properties"]["setting"]
        assert "days_rolled_over" in setting["properties"]
        assert "days_rolled_over" not in setting["required"]

    def test_the_days_passed_are_never_asked_for(self) -> None:
        assert "days_passed" not in scope_out({}, ALL)["properties"]["setting"]["properties"]

    def test_a_stage_with_characters_asks_who_left_joined_or_was_renamed(self) -> None:
        stage = scope_out({**SET, **SCENE}, ALL)["properties"]["stage"]
        assert set(stage["properties"]) == {"left", "joined", "renamed"}
        assert stage["required"] == []

    def test_the_renames_are_an_open_map_of_names(self) -> None:
        renamed = scope_out(SCENE, ALL)["properties"]["stage"]["properties"]["renamed"]
        assert renamed["additionalProperties"] == {"type": "string"}
        assert "properties" not in renamed

    def test_an_empty_stage_asks_who_joined_alone_required(self) -> None:
        schema = scope_out({}, ALL)
        stage = schema["properties"]["stage"]
        assert set(stage["properties"]) == {"joined"} and stage["required"] == ["joined"]
        assert "stage" in schema["required"]

    def test_the_trackers_keys_are_the_authors_items_a_character_each(self) -> None:
        record = {"characters": {"Ilse": {"Health": "Bruised"}, "Mara": {}}}
        properties = scope_out(record, TRACKING)["properties"]
        assert set(properties["world"]["properties"]) == {"Days left"}
        characters = properties["characters"]
        assert set(characters["properties"]) == {"Ilse", "Mara"}
        assert set(characters["properties"]["Ilse"]["properties"]) == {"Health"}
        assert characters["properties"]["Ilse"]["required"] == []
        assert characters["properties"]["Mara"]["required"] == ["Health"]
        assert characters["required"] == ["Mara"]

    def test_no_character_items_listed_asks_nothing_of_the_characters(self) -> None:
        assert "characters" not in scope_out(SCENE, ALL)["properties"]

    def test_a_character_tracker_has_nobody_to_ask_in_an_empty_scene(self) -> None:
        assert "characters" not in scope_out({}, TRACKING)["properties"]

    def test_an_item_no_longer_listed_is_never_asked_for(self) -> None:
        record = {"world": {"Moon": "Full"}, "characters": {"Ilse": {"Mood": "Wary"}}}
        properties = scope_out(record, TRACKING)["properties"]
        assert set(properties["world"]["properties"]) == {"Days left"}
        assert set(properties["characters"]["properties"]["Ilse"]["properties"]) == {"Health"}

    def test_a_section_switched_off_is_not_asked_but_the_question_always_is(self) -> None:
        assert set(scope_out(SCENE, StoryStateConfig())["properties"]) == {QUESTION}

    def test_the_conversation_and_the_question_are_asked_never_required(self) -> None:
        schema = scope_out({**SET, **SCENE}, ALL)
        assert {"conversation", QUESTION} <= set(schema["properties"])
        assert schema["required"] == []

    def test_otakus_own_keywords_never_reach_the_engine(self) -> None:
        text = json.dumps(scope_out(SCENE, TRACKING))
        assert '"scope"' not in text and '"title"' not in text

    def test_the_reply_is_shown_with_the_renames_empty(self) -> None:
        shown = generate_schema_example(scope_out(SCENE, ALL))
        line = next(line for line in shown.splitlines() if line.startswith('"stage"'))
        assert '"renamed":{}' in line


class TestReadUpdate:
    def test_a_key_of_its_type_is_taken_and_one_of_another_reads_empty(self) -> None:
        schema = scope_out({**SET, **SCENE}, ALL)
        update = read_update(
            json.dumps(
                {
                    "setting": {"place": 3, "time": " dusk ", "days_rolled_over": "2"},
                    "stage": {"left": "Mara", "joined": ["Tomas", "", 7], "renamed": ["x"]},
                    "conversation": {"spoke": ["Mara"], "next": "Ilse"},
                    QUESTION: None,
                }
            ),
            schema,
        )
        assert update["setting"]["time"] == "dusk"
        assert update["setting"]["place"] == ""
        assert update["setting"]["days_rolled_over"] is None
        assert update["stage"] == {"left": [], "joined": ["Tomas"], "renamed": {}}
        assert update["conversation"]["spoke"] == "" and update["conversation"]["next"] == "Ilse"
        assert update[QUESTION] == ""

    def test_a_requested_text_written_back_reads_as_nothing(self) -> None:
        schema = scope_out({}, TRACKING)
        text = json.dumps(
            {"setting": {"place": "[requested]"}, "world": {"Days left": " [requested] "}}
        )
        update = read_update(text, schema)
        assert update["setting"]["place"] == "" and update["world"]["Days left"] == ""

    def test_the_renames_are_read_as_names_by_label(self) -> None:
        schema = scope_out(SCENE, ALL)
        text = json.dumps({"stage": {"renamed": {"the hooded stranger": " Bren ", "x": 3}}})
        assert read_update(text, schema)["stage"]["renamed"] == {"the hooded stranger": "Bren"}

    def test_the_days_rolled_over_read_as_a_whole_number(self) -> None:
        schema = scope_out(SET, ALL)
        update = read_update(json.dumps({"setting": {"days_rolled_over": 3.0}}), schema)
        assert update["setting"]["days_rolled_over"] == 3

    def test_a_key_not_requested_is_not_read(self) -> None:
        schema = scope_out(SCENE, StoryStateConfig(sections={"stage": True}))
        update = read_update(json.dumps({"stage": {}, "weather": "rain", QUESTION: ""}), schema)
        assert "weather" not in update and "setting" not in update

    @pytest.mark.parametrize("text", ["", "not json", "[1, 2]", '"setting"', '{"weather": "rain"}'])
    def test_a_text_holding_none_of_the_keys_is_no_update(self, text: str) -> None:
        with pytest.raises(ValueError):
            read_update(text, scope_out(SCENE, ALL))


class TestApplyUpdate:
    def test_a_change_replaces_only_where_it_says_something(self) -> None:
        update = _read({"setting": {"place": "", "time": "dawn"}}, SET)
        applied = apply_update(SET, update, ALL)
        assert applied["setting"]["place"] == "The crypt"
        assert applied["setting"]["time"] == "dawn"

    def test_the_conversation_and_the_question_are_the_updates_own(self) -> None:
        record = {**SCENE, "conversation": {"spoke": "Mara"}, QUESTION: "Who?"}
        applied = apply_update(record, _read({}, record), ALL)
        assert applied["conversation"]["spoke"] == "" and applied[QUESTION] == ""

    def test_what_was_not_requested_is_kept_as_it_stood(self) -> None:
        record: dict[str, Any] = {**SET, **SCENE, "weather": "rain"}
        config = StoryStateConfig(sections={"stage": True})
        applied = apply_update(record, _read({}, record, config), config)
        assert applied["setting"] == SET["setting"] and applied["weather"] == "rain"

    def test_a_place_opens_on_a_capital_as_the_record_is_made(self) -> None:
        update = _read({"setting": {"place": "the old Mill"}}, SET)
        assert apply_update(SET, update, ALL)["setting"]["place"] == "The old Mill"

    @pytest.mark.parametrize("place", ["двор", '"the inn"', "東京", "The stair"])
    def test_only_a_lowercase_first_letter_is_made_a_capital(self, place: str) -> None:
        made = apply_update(SET, _read({"setting": {"place": place}}, SET), ALL)["setting"]["place"]
        assert made == (place[:1].upper() + place[1:] if place[:1].islower() else place)

    def test_the_update_keeps_the_place_as_the_model_wrote_it(self) -> None:
        update = _read({"setting": {"place": "the old Mill"}}, SET)
        apply_update(SET, update, ALL)
        assert update["setting"]["place"] == "the old Mill"


class TestTheScene:
    def test_a_first_review_brings_in_everyone_who_joined_with_no_items(self) -> None:
        applied = apply_update({}, _read({"stage": {"joined": ["Ilse", "the guard"]}}, {}), ALL)
        assert applied["characters"] == {"Ilse": {}, "the guard": {}}

    def test_who_joined_comes_in_with_no_items_and_is_requested_next(self) -> None:
        record = {"characters": {"Ilse": {"Health": "Bruised"}}}
        applied = apply_update(
            record, _read({"stage": {"joined": ["Tomas"]}}, record, TRACKING), TRACKING
        )
        assert applied["characters"] == {"Ilse": {"Health": "Bruised"}, "Tomas": {}}
        assert scope_in(applied, TRACKING)["characters"]["Tomas"] == {"Health": REQUESTED}

    def test_who_left_is_taken_out_with_their_items_in_whatever_case(self) -> None:
        record = {"characters": {"Ilse": {"Health": "Bruised"}, "Mara": {"Health": "Unhurt"}}}
        applied = apply_update(
            record, _read({"stage": {"left": ["ilse"]}}, record, TRACKING), TRACKING
        )
        assert applied["characters"] == {"Mara": {"Health": "Unhurt"}}

    def test_one_who_joined_already_there_is_there_once(self) -> None:
        record = {"characters": {"Mara": {"Health": "Unhurt"}}}
        applied = apply_update(
            record,
            _read({"stage": {"joined": ["mara", "Tomas", "TOMAS"]}}, record, TRACKING),
            TRACKING,
        )
        assert applied["characters"] == {"Mara": {"Health": "Unhurt"}, "Tomas": {}}

    def test_a_rename_carries_the_entry_and_its_items_to_the_name_in_place(self) -> None:
        record = {"characters": {"Mira": {}, "the hooded stranger": {"Health": "Tense"}, "Ash": {}}}
        update = _read({"stage": {"renamed": {"The Hooded Stranger": "Bren"}}}, record, TRACKING)
        applied = apply_update(record, update, TRACKING)
        assert list(applied["characters"].items()) == [
            ("Mira", {}),
            ("Bren", {"Health": "Tense"}),
            ("Ash", {}),
        ]
        assert applied["stage"]["renamed"] == {"The Hooded Stranger": "Bren"}

    def test_a_rename_onto_one_there_lays_the_entry_over_theirs(self) -> None:
        record = {"characters": {"Bren": {"Health": "Fine"}, "the stranger": {"Health": "Tense"}}}
        update = _read({"stage": {"renamed": {"the stranger": "bren"}}}, record, TRACKING)
        applied = apply_update(record, update, TRACKING)
        assert applied["characters"] == {"Bren": {"Health": "Tense"}}

    def test_a_rename_of_no_one_there_or_to_the_name_they_have_is_none(self) -> None:
        record = {"characters": {"Mira": {}}}
        update = _read({"stage": {"renamed": {"the cook": "Ash", "Mira": "mira"}}}, record)
        applied = apply_update(record, update, ALL)
        assert applied["characters"] == {"Mira": {}}
        assert applied["stage"]["renamed"] == {}

    def test_who_left_joined_and_was_renamed_are_the_updates_own(self) -> None:
        record = {
            "characters": {"Mara": {}},
            "stage": {"left": ["Ilse"], "joined": ["Mara"], "renamed": {"x": "Mara"}},
        }
        applied = apply_update(record, _read({}, record), ALL)
        assert applied["stage"] == {"left": [], "joined": [], "renamed": {}}

    def test_a_character_stays_in_the_scene_when_their_items_are_dropped(self) -> None:
        record = {"characters": {"Ilse": {"Mood": "Wary"}, "Mara": {}}}
        applied = apply_update(record, _read({}, record, ALL), ALL)
        assert applied["characters"] == {"Ilse": {}, "Mara": {}}

    def test_the_scene_does_not_move_where_the_stage_is_not_followed(self) -> None:
        config = StoryStateConfig(sections={"setting": True})
        record = {**SET, **SCENE}
        update = _read(
            {"setting": {"time": "dawn"}, "stage": {"joined": ["Tomas"]}}, record, config
        )
        assert "stage" not in update
        assert apply_update(record, update, config)["characters"] == SCENE["characters"]

    def test_everyone_leaving_empties_the_scene(self) -> None:
        record = {"characters": {"Ilse": {}}}
        applied = apply_update(record, _read({"stage": {"left": ["Ilse"]}}, record), ALL)
        assert in_scene(applied) == []
        assert scope_out(applied, ALL)["properties"]["stage"]["required"] == ["joined"]

    def test_a_name_reported_both_leaving_and_joining_moves_no_one(self) -> None:
        record = {"characters": {"Ilse": {"Health": "Bruised"}, "Mara": {}}}
        said = {"stage": {"left": ["Ilse", "Tomas"], "joined": ["ilse", "TOMAS"]}}
        applied = apply_update(record, _read(said, record, TRACKING), TRACKING)
        assert applied["characters"] == {"Ilse": {"Health": "Bruised"}, "Mara": {}}
        assert applied["stage"]["left"] == [] and applied["stage"]["joined"] == []

    def test_the_stage_keeps_only_the_moves_made(self) -> None:
        record = {"characters": {"Mara": {}}}
        said = {"stage": {"left": ["Tomas"], "joined": ["Mara", "Ilse"]}}
        applied = apply_update(record, _read(said, record), ALL)
        assert applied["stage"]["left"] == [] and applied["stage"]["joined"] == ["Ilse"]

    def test_joining_as_the_name_a_rename_gives_comes_in_once(self) -> None:
        record = {"characters": {"the stranger": {"Health": "Tense"}}}
        said = {"stage": {"renamed": {"the stranger": "Bren"}, "joined": ["Bren"]}}
        applied = apply_update(record, _read(said, record, TRACKING), TRACKING)
        assert applied["characters"] == {"Bren": {"Health": "Tense"}}
        assert applied["stage"]["joined"] == []


class TestTheConversation:
    def test_it_names_only_someone_in_the_scene_before_or_after_the_update(self) -> None:
        record = {"characters": {"Ilse": {}, "Mara": {}}}
        said = {
            "stage": {"left": ["Mara"], "joined": ["Tomas"]},
            "conversation": {
                "spoke": "mara",
                "addressed": "Tomas",
                "next": "everyone",
                "intervene": "the guard",
            },
        }
        applied = apply_update(record, _read(said, record), ALL)
        assert applied["conversation"] == {
            "spoke": "mara",
            "addressed": "Tomas",
            "next": "",
            "intervene": "",
        }

    def test_it_names_anyone_where_the_stage_is_not_followed(self) -> None:
        # no scene to hold the names to: the conversation stands as said
        config = StoryStateConfig(sections={"conversation": True})
        said = {"conversation": {"spoke": "the guard", "addressed": "Ilse"}}
        applied = apply_update(SCENE, _read(said, SCENE, config), config)
        assert applied["conversation"]["spoke"] == "the guard"
        assert applied["conversation"]["addressed"] == "Ilse"


class TestTrackerItems:
    def test_an_item_changes_where_it_says_something(self) -> None:
        record = {
            "world": {"Days left": "Three"},
            "characters": {"Ilse": {"Health": "Bruised"}, "Mara": {"Health": "Unhurt"}},
        }
        update = _read(
            {
                "world": {"Days left": ""},
                "characters": {"Ilse": {"Health": ""}, "Mara": {"Health": "Cut"}},
            },
            record,
            TRACKING,
        )
        applied = apply_update(record, update, TRACKING)
        assert applied["world"] == {"Days left": "Three"}
        assert applied["characters"] == {"Ilse": {"Health": "Bruised"}, "Mara": {"Health": "Cut"}}

    def test_an_item_the_author_no_longer_lists_leaves_the_record(self) -> None:
        record = {
            "world": {"Days left": "Three", "Moon": "Full"},
            "characters": {"Ilse": {"Health": "Bruised", "Mood": "Wary"}},
        }
        applied = apply_update(
            record, _read({"world": {"Days left": "Two"}}, record, TRACKING), TRACKING
        )
        assert applied["world"] == {"Days left": "Two"}
        assert applied["characters"] == {"Ilse": {"Health": "Bruised"}}

    def test_a_world_tracker_left_with_nothing_leaves_the_record(self) -> None:
        record = {**SCENE, "world": {"Days left": "Three"}}
        applied = apply_update(record, _read({}, record), ALL)
        assert "world" not in applied

    def test_a_reworded_item_starts_from_the_value_the_model_carries(self) -> None:
        reworded = StoryStateConfig(
            sections=dict.fromkeys(sections(), True), character_trackers=["Mood toward Ilse"]
        )
        record = {"characters": {"Mara": {"Mood": "Wary"}}}
        update = _read({"characters": {"Mara": {"Mood toward Ilse": "Wary"}}}, record, reworded)
        assert apply_update(record, update, reworded)["characters"] == {
            "Mara": {"Mood toward Ilse": "Wary"}
        }


class TestTheDays:
    def test_the_story_starts_at_no_days_passed(self) -> None:
        assert apply_update({}, _read({}, {}), ALL)["setting"]["days_passed"] == 0

    @pytest.mark.parametrize(("rolled", "passed"), [(0, 2), (1, 3), (7, 9)])
    def test_the_days_passed_move_on_by_the_days_rolled_over(
        self, rolled: int, passed: int
    ) -> None:
        update = _read({"setting": {"days_rolled_over": rolled}}, SET)
        assert apply_update(SET, update, ALL)["setting"]["days_passed"] == passed

    @pytest.mark.parametrize("rolled", [None, -3, "two"])
    def test_none_or_a_count_below_nothing_moves_nothing(self, rolled: object) -> None:
        update = _read({"setting": {"days_rolled_over": rolled}}, SET)
        assert apply_update(SET, update, ALL)["setting"]["days_passed"] == 2

    def test_a_count_held_below_nothing_restarts_at_nothing(self) -> None:
        record = {"setting": {"days_passed": -4}}
        update = _read({"setting": {"days_rolled_over": 1}}, record)
        assert apply_update(record, update, ALL)["setting"]["days_passed"] == 1

    def test_the_days_are_left_alone_where_the_setting_is_not_followed(self) -> None:
        config = StoryStateConfig(sections={"stage": True})
        record = {**SET, **SCENE}
        applied = apply_update(record, _read({}, record, config), config)
        assert applied["setting"]["days_passed"] == 2


class TestTheDate:
    @pytest.mark.parametrize(
        ("held", "rolled", "moved"),
        [
            ("1888-03-12", 7, "1888-03-19"),
            ("1888/03/12", 1, "1888/03/13"),
            ("1888.03.12", 1, "1888.03.13"),
            ("12.11.1888", 20, "02.12.1888"),
            ("5.3.1888", 1, "6.3.1888"),
            ("12 March 1888", 1, "13 March 1888"),
            ("5 March 1888", 1, "6 March 1888"),
            ("31 Mar 1888", 1, "1 Apr 1888"),
            ("March 31, 1888", 1, "April 1, 1888"),
            ("March 05, 1888", 1, "March 06, 1888"),
            ("Mar 5, 1888", 30, "Apr 4, 1888"),
            ("March 31 1888", 1, "April 1 1888"),
            ("Monday, 12 March 1888", 1, "Tuesday, 13 March 1888"),
            ("Saturday, March 31, 1888", 1, "Sunday, April 1, 1888"),
            ("Monday 12 March 1888", 2, "Wednesday 14 March 1888"),
            ("1888-02-28", 1, "1888-02-29"),
            ("1888-12-31", 1, "1889-01-01"),
        ],
    )
    def test_a_date_read_moves_on_by_the_days_written_as_it_was(
        self, held: str, rolled: int, moved: str
    ) -> None:
        assert _dated(held, rolled) == moved

    @pytest.mark.parametrize(
        "held",
        [
            "early summer",
            "June 1888",
            "03/04/1888",  # a day and a month that could swap
            "12 march 1888",  # not written as it would be written back
            "1888-02-30",  # no such day
            "the third day of Frostmoon",
        ],
    )
    def test_a_date_not_read_stays_as_written(self, held: str) -> None:
        assert _dated(held, 3) == held

    def test_a_date_moved_past_the_calendars_end_stays(self) -> None:
        assert _dated("9999-12-31", 1) == "9999-12-31"

    def test_no_day_rolled_over_leaves_the_date(self) -> None:
        assert _dated("1888-03-12", 0) == "1888-03-12"

    def test_a_date_given_stands_as_written_already_the_new_days(self) -> None:
        record = {"setting": {"date": "1888-03-12"}}
        update = _read({"setting": {"date": "the 20th of March", "days_rolled_over": 1}}, record)
        assert apply_update(record, update, ALL)["setting"]["date"] == "the 20th of March"

    def test_no_date_held_and_none_given_is_none(self) -> None:
        update = _read({"setting": {"days_rolled_over": 1}}, {})
        assert apply_update({}, update, ALL)["setting"]["date"] == ""

    def test_the_date_is_left_alone_where_the_setting_is_not_followed(self) -> None:
        config = StoryStateConfig(sections={"stage": True})
        record = {"setting": {"date": "1888-03-12"}, **SCENE}
        assert apply_update(record, _read({}, record, config), config)["setting"]["date"] == (
            "1888-03-12"
        )


class TestTheSceneWhereTheStageIsNotFollowed:
    """No review moves the scene where the story does not follow the stage:
    no one is listed as present for being in it."""

    OFF = StoryStateConfig(sections={"setting": True})
    TRACKED_OFF = StoryStateConfig(sections={"setting": True}, character_trackers=["Health"])

    def test_the_supervisor_is_shown_no_one_with_no_items_tracked(self) -> None:
        assert "characters" not in scope_in({**SET, **SCENE}, self.OFF)

    def test_the_play_is_told_of_no_one_with_no_items_tracked(self) -> None:
        assert "characters" not in scope_prompt({**SET, **SCENE}, self.OFF)

    def test_a_character_with_items_still_rides_one_without_does_not(self) -> None:
        record = {"characters": {"Ilse": {"Health": "Bruised"}, "Mara": {}}}
        assert scope_prompt(record, self.TRACKED_OFF) == {
            "characters": {"Ilse": {"Health": "Bruised"}}
        }
        assert scope_prompt(record, TRACKING)["characters"] == {
            "Ilse": {"Health": "Bruised"},
            "Mara": {},
        }


class TestScopePrompt:
    def test_the_play_is_told_what_the_record_holds_but_the_days(self) -> None:
        record = {
            "setting": {
                "place": "The crypt",
                "date": "1888-03-12",
                "time": "night",
                "days_passed": 4,
                "days_rolled_over": 1,
            },
            "world": {"Days left": "Three"},
            "characters": {"Ilse": {"Health": "Bruised"}},
            "stage": {"left": ["Tomas"], "joined": [], "renamed": {}},
            "conversation": {"spoke": "Ilse"},
            QUESTION: "Who holds the key?",
        }
        assert scope_prompt(record, TRACKING) == {
            "setting": {"place": "The crypt", "date": "1888-03-12", "time": "night"},
            "world": {"Days left": "Three"},
            "characters": {"Ilse": {"Health": "Bruised"}},
        }

    def test_an_empty_value_is_left_out_but_everyone_in_the_scene(self) -> None:
        record = {
            "setting": {"place": "The crypt", "time": ""},
            "characters": {"Ilse": {}, "Mara": {"Health": ""}},
        }
        assert scope_prompt(record, TRACKING) == {
            "setting": {"place": "The crypt"},
            "characters": {"Ilse": {}, "Mara": {}},
        }

    def test_everyone_in_the_scene_is_told_with_no_character_trackers(self) -> None:
        assert scope_prompt(SCENE, ALL) == {"characters": {"Ilse": {}, "Mara": {}}}

    def test_nothing_held_is_nothing_told(self) -> None:
        assert scope_prompt({}, TRACKING) == {}


class TestFactsOf:
    def test_the_scene_is_the_settings_facts(self) -> None:
        facts = facts_of({"setting": {"place": "The crypt", "time": "night"}})
        assert list(facts.scene.items()) == [("place", "The crypt"), ("time", "night")]

    def test_the_worlds_items_read_lowercase_at_their_start(self) -> None:
        facts = facts_of({"world": {"Weather": "Rain", "Who is lying": "Mara"}})
        assert facts.world == {"weather": "Rain", "who is lying": "Mara"}

    def test_everyone_in_the_scene_with_their_items_none_where_they_have_none(self) -> None:
        facts = facts_of(
            {"characters": {"Ilse": {"Health": "Bruised", "Trust in Mara": "Low"}, "Bren": {}}}
        )
        assert facts.characters == {
            "Ilse": {"health": "Bruised", "trust in Mara": "Low"},
            "Bren": {},
        }

    def test_nothing_told_is_no_facts(self) -> None:
        assert facts_of({}) == StateFacts(scene={}, world={}, characters={})

    def test_the_facts_are_what_a_framing_reads_by_name(self) -> None:
        facts = facts_of(scope_prompt({**SET, **SCENE}, ALL))
        assert facts.scene == {"place": "The crypt", "time": "night"}
        assert facts.characters == {"Ilse": {}, "Mara": {}}


class TestOverrides:
    def test_an_edit_is_laid_on_the_record_key_by_key(self) -> None:
        record = {**SET, **SCENE}
        read = apply_overrides(record, {"setting": {"place": "The stair"}})
        assert read["setting"] == {**SET["setting"], "place": "The stair"}
        assert read["characters"] == SCENE["characters"]
        assert record["setting"]["place"] == "The crypt"  # the record as the review made it

    def test_a_characters_item_edited_is_laid_on_theirs(self) -> None:
        record = {"characters": {"Ilse": {"Health": "Bruised"}, "Mara": {}}}
        read = apply_overrides(record, {"characters": {"Ilse": {"Health": "Healed"}}})
        assert read["characters"] == {"Ilse": {"Health": "Healed"}, "Mara": {}}

    def test_no_edits_leave_the_record_as_it_stands(self) -> None:
        assert apply_overrides(SET, {}) == SET

    def test_a_patch_merges_into_the_edits_the_rest_kept(self) -> None:
        held = {"setting": {"place": "The stair"}, "world": {"Days left": "Two"}}
        assert merge_overrides(held, {"setting": {"time": "dawn"}}) == {
            "setting": {"place": "The stair", "time": "dawn"},
            "world": {"Days left": "Two"},
        }

    def test_an_edited_place_opens_on_a_capital(self) -> None:
        assert merge_overrides({}, {"setting": {"place": "the stair"}}) == {
            "setting": {"place": "The stair"}
        }

    def test_an_edited_date_is_kept_as_typed(self) -> None:
        assert merge_overrides({}, {"setting": {"date": "early summer"}}) == {
            "setting": {"date": "early summer"}
        }

    def test_null_takes_one_edit_back_an_emptied_object_with_it(self) -> None:
        held = {"setting": {"place": "The stair"}, "world": {"Days left": "Two"}}
        assert merge_overrides(held, {"setting": {"place": None}}) == {
            "world": {"Days left": "Two"}
        }

    def test_no_patch_takes_every_edit_back(self) -> None:
        assert merge_overrides({"setting": {"place": "The stair"}}, None) == {}

    def test_the_edits_given_are_not_changed(self) -> None:
        held = {"setting": {"place": "The stair"}}
        merge_overrides(held, {"setting": {"place": None, "time": "dawn"}})
        assert held == {"setting": {"place": "The stair"}}


class TestTheExamples:
    """The four examples beside the schema: the state a review is shown,
    a response to it, and what the code makes of them."""

    CONFIG = StoryStateConfig(
        sections=dict.fromkeys(sections(), True),
        world_trackers=["Who is lying", "Days until the ritual"],
        character_trackers=["Health", "Trust", "Wearing"],
    )

    def test_the_state_shown_is_the_records_in_scope(self) -> None:
        assert scope_in(_record(), self.CONFIG) == _example("in")

    def test_the_full_record_is_the_response_applied_to_the_record(self) -> None:
        record = _record()
        update = read_update(json.dumps(_example("out")), scope_out(record, self.CONFIG))
        assert apply_update(record, update, self.CONFIG) == _example("full")

    def test_what_the_play_is_told_is_the_full_records_prompt_scope(self) -> None:
        assert scope_prompt(_example("full"), self.CONFIG) == _example("prompt")

    def test_the_response_is_one_the_schema_takes(self) -> None:
        schema = scope_out(_record(), self.CONFIG)
        response = _example("out")
        assert set(response) <= set(schema["properties"])
        assert set(schema["required"]) <= set(response)


def _read(said: dict[str, Any], record: dict[str, Any], config: StoryStateConfig = ALL) -> Any:
    """`said` as a reply the review of `record` gets back, read as a run
    reads it."""
    return read_update(json.dumps({QUESTION: "", **said}), scope_out(record, config))


def _dated(held: str, rolled: int) -> str:
    """The date `held` once a review says `rolled` days rolled over."""
    record = {"setting": {"date": held}}
    update = _read({"setting": {"days_rolled_over": rolled}}, record)
    return str(apply_update(record, update, ALL)["setting"]["date"])


def _record() -> dict[str, Any]:
    """The record `example_in.jsonc` shows: what it holds, a text shown as
    "[requested]" held empty."""

    def held(value: Any) -> Any:
        if isinstance(value, dict):
            return {name: held(inner) for name, inner in value.items()}
        return "" if value == REQUESTED else value

    return held(_example("in"))  # type: ignore[no-any-return]


def _example(name: str) -> dict[str, Any]:
    """`example_<name>.jsonc` beside the schema, its comments left out."""
    text = (FORMAT / f"example_{name}.jsonc").read_text(encoding="utf-8")
    return json.loads(_uncommented(text))  # type: ignore[no-any-return]


def _uncommented(text: str) -> str:
    """JSON with a `//` comment after its values: the comments left out —
    none of the examples' texts holds two slashes."""
    return re.sub(r"\s*//[^\n]*", "", text)
