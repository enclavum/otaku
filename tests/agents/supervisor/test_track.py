"""What a track holds, tested from the module's contract.

`read_answer` reads the model's answer leniently: each member where it
is of its type, at its "nothing changed" where it is not, names trimmed
and a second mention of one — in any case — left out; a text holding no
object, or one with none of the members, is no answer. `apply_answer`
makes the state of a record and an answer: the place where a new one is
named — its look with it — the time of day, the stage by who left and
who joined, each character's standing field by field, the task's
account; the scenes counted; what is of the turn alone the answer's
each time; a key it does not know kept. `record_text` is the record a
question is asked against: what stands until something changes it, the
standings of those present alone, nothing of a turn alone.
"""

import json

import pytest

from otaku.agents.supervisor.track import ANSWER_SCHEMA, apply_answer, read_answer, record_text

# An answer saying nothing changed: every member at its "nothing".
NOTHING = read_answer('{"task": ""}')


class TestReadAnswer:
    def test_every_member_is_there_at_nothing_changed_where_it_is_not_said(self) -> None:
        assert set(NOTHING) == set(ANSWER_SCHEMA["properties"])  # type: ignore[arg-type]
        assert NOTHING["scene"] == {
            "new_scene": False,
            "place_name": "",
            "place_look": "",
            "daytime": "",
            "characters_left": [],
            "characters_joined": [],
        }
        assert NOTHING["characters"] == {"state": []}
        assert NOTHING["picture"]["draw"] is None
        assert (NOTHING["task"], NOTHING["question"]) == ("", "")

    def test_a_member_of_the_wrong_type_reads_as_nothing_changed(self) -> None:
        answer = read_answer(
            json.dumps(
                {
                    "scene": {"new_scene": "yes", "place_name": 3, "characters_left": "Ilse"},
                    "conversation": [],
                    "lorebook_keys": "keys",
                    "picture": {"draw": "maybe"},
                    "question": None,
                }
            )
        )
        assert answer["scene"]["new_scene"] is False
        assert answer["scene"]["place_name"] == ""
        assert answer["scene"]["characters_left"] == []
        assert answer["conversation"]["addressed"] == []
        assert answer["lorebook_keys"] == []
        assert answer["picture"]["draw"] is None
        assert answer["question"] == ""

    def test_names_are_trimmed_and_said_once_in_any_case(self) -> None:
        answer = read_answer(
            json.dumps({"scene": {"characters_joined": [" Ilse ", "ilse", "", 4, "Мара"]}})
        )
        assert answer["scene"]["characters_joined"] == ["Ilse", "Мара"]

    def test_a_characters_standing_needs_a_name_and_keeps_its_fields(self) -> None:
        answer = read_answer(
            json.dumps(
                {
                    "characters": {
                        "state": [
                            {"name": "Ilse", "mood": " wary ", "extra": "dropped"},
                            {"mood": "nameless"},
                            {"name": "ILSE", "mood": "a second one"},
                        ]
                    }
                }
            )
        )
        assert answer["characters"]["state"] == [
            {"name": "Ilse", "position": "", "doing": "", "wearing": "", "mood": "wary"}
        ]

    def test_the_answer_may_ride_other_text(self) -> None:
        assert read_answer('Sure:\n{"question": "Who is Ilse?"}\n')["question"] == "Who is Ilse?"

    def test_a_text_with_no_answer_in_it_is_refused(self) -> None:
        for text in ("no json here", '{"weather": "rain"}', "[]"):
            with pytest.raises(ValueError):
                read_answer(text)


class TestApplyAnswer:
    def test_a_first_record_is_scene_one_with_what_the_answer_says(self) -> None:
        state = apply_answer({}, answer(place_name="the crypt", joined=["Ilse"], daytime="dusk"))
        assert (state["scene"], state["place_name"], state["daytime"]) == (1, "the crypt", "dusk")
        assert state["present"] == ["Ilse"]

    def test_what_the_answer_does_not_change_stands(self) -> None:
        before = apply_answer(
            {}, answer(place_name="the crypt", place_look="damp", joined=["Ilse"], task="keys")
        )
        after = apply_answer(before, NOTHING)
        for key in ("scene", "place_name", "place_look", "daytime", "present", "task"):
            assert after[key] == before[key], key

    def test_a_new_place_takes_its_look_with_it_and_the_look_may_change_alone(self) -> None:
        before = apply_answer({}, answer(place_name="the crypt", place_look="damp"))
        moved = apply_answer(before, answer(place_name="the stair"))
        assert (moved["place_name"], moved["place_look"]) == ("the stair", "")
        looked = apply_answer(before, answer(place_look="flooded"))
        assert (looked["place_name"], looked["place_look"]) == ("the crypt", "flooded")

    def test_the_stage_is_who_stood_less_who_left_plus_who_joined(self) -> None:
        before = apply_answer({}, answer(joined=["Ilse", "Мара", "Wren"]))
        after = apply_answer(before, answer(left=["ilse"], joined=["Bran", "WREN"]))
        assert after["present"] == ["Мара", "Wren", "Bran"]

    def test_a_standing_changes_field_by_field(self) -> None:
        before = apply_answer({}, answer(standing=[{"name": "Ilse", "mood": "wary", "doing": "x"}]))
        after = apply_answer(before, answer(standing=[{"name": "ilse", "mood": "calm"}]))
        (ilse,) = after["characters"]
        assert (ilse["mood"], ilse["doing"]) == ("calm", "x")

    def test_a_new_scene_is_counted(self) -> None:
        state = apply_answer({}, NOTHING)
        assert state["scene"] == 1
        assert apply_answer(state, NOTHING)["scene"] == 1
        assert apply_answer(state, answer(new_scene=True))["scene"] == 2

    def test_what_is_of_the_turn_alone_is_the_answers_each_time(self) -> None:
        asked = read_answer(
            json.dumps(
                {
                    "conversation": {"last_speaker": "Ilse", "speaks_next": ["Мара"]},
                    "lorebook_keys": ["keys"],
                    "question": "Who holds the key?",
                }
            )
        )
        before = apply_answer({}, asked)
        assert before["question"] == "Who holds the key?"
        after = apply_answer(before, NOTHING)
        assert after["conversation"]["last_speaker"] == ""
        assert (after["lorebook_keys"], after["question"]) == ([], "")

    def test_a_key_it_does_not_know_is_kept(self) -> None:
        assert apply_answer({"weather": "rain"}, NOTHING)["weather"] == "rain"


class TestRecordText:
    def test_a_story_with_no_track_has_an_empty_record(self) -> None:
        assert json.loads(record_text({})) == {
            "place_name": "",
            "place_look": "",
            "daytime": "",
            "present": [],
            "characters": [],
            "task": "",
        }

    def test_the_record_is_what_stands_and_the_standings_of_those_present(self) -> None:
        state = apply_answer(
            {},
            answer(
                place_name="the crypt",
                joined=["Ilse", "Мара"],
                standing=[{"name": "Ilse", "mood": "wary"}, {"name": "Мара", "mood": "calm"}],
            ),
        )
        state = apply_answer(state, answer(left=["Мара"]))
        record = json.loads(record_text(state))
        assert record["present"] == ["Ilse"]
        assert [row["name"] for row in record["characters"]] == ["Ilse"]
        # what is of a turn alone is never fed back
        assert "question" not in record and "conversation" not in record

    def test_the_record_keeps_any_alphabet(self) -> None:
        assert "Мара" in record_text({"present": ["Мара"]})


def answer(
    *,
    place_name: str = "",
    place_look: str = "",
    daytime: str = "",
    left: list[str] | None = None,
    joined: list[str] | None = None,
    new_scene: bool = False,
    standing: list[dict[str, str]] | None = None,
    task: str = "",
) -> dict[str, object]:
    """An answer as `read_answer` gives it, saying only what is named."""
    return read_answer(
        json.dumps(
            {
                "scene": {
                    "new_scene": new_scene,
                    "place_name": place_name,
                    "place_look": place_look,
                    "daytime": daytime,
                    "characters_left": left or [],
                    "characters_joined": joined or [],
                },
                "characters": {"state": standing or []},
                "task": task,
            }
        )
    )
