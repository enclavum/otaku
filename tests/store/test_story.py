"""The `settings` column's text: one JSON object, a key per setting.
`StorySettingDB.from_json` reads every setting it holds — its switch,
and its values as JSON holds them — and a switch that is not `true` as
off; it knows no setting by name, nor what a value's word makes sense
as. A setting stored under a name it no longer has is read under its new
one. `StorySettingDB.to_json` puts settings into the text, their values
laid over the ones held, and keeps every key it does not know.
`StoryMode` is the mode a row was written in, as the `mode` column
records it.
"""

import json

from otaku.store.story import StoryMode, StorySettingDB

ASKING = StorySettingDB("questions", enabled=True)


class TestStoryMode:
    """`StoryMode` — what the `mode` column holds: the stored word reads
    back, anything else as CHAT, which is also a row's mode when nothing
    says otherwise (an imported row)."""

    def test_each_word_reads_back_as_itself(self) -> None:
        assert {each.value for each in StoryMode} == {"story", "chat"}
        for mode in StoryMode:
            assert StoryMode.from_value(mode.value) is mode

    def test_anything_else_reads_as_chat(self) -> None:
        for said in ("block", "inline", "none", "Story", "", None, 1):
            assert StoryMode.from_value(said) is StoryMode.CHAT, said


class TestSettingsColumn:
    def test_a_story_without_settings_has_none(self) -> None:
        assert StorySettingDB.from_json("") == ()

    def test_every_setting_is_read_with_the_values_it_holds(self) -> None:
        raw = json.dumps(
            {
                "questions": {"enabled": True, "position": "system"},
                "story_reminder": {"enabled": True, "position": 5, "reminder_text": "Grim."},
                "notes": {"display_notes": False},
            }
        )
        assert StorySettingDB.from_json(raw) == (
            StorySettingDB("questions", enabled=True, values={"position": "system"}),
            StorySettingDB(
                "story_reminder", enabled=True, values={"position": 5, "reminder_text": "Grim."}
            ),
            StorySettingDB("notes", values={"display_notes": False}),
        )

    def test_a_setting_it_never_heard_of_is_read_all_the_same(self) -> None:
        # Which settings exist is no business of the column's.
        assert StorySettingDB.from_json('{"story_mode": {"enabled": true}}') == (
            StorySettingDB("story_mode", enabled=True),
        )

    def test_a_switch_that_is_not_true_is_off(self) -> None:
        for said in ("yes", 1, None):
            raw = json.dumps({"questions": {"enabled": said}})
            assert StorySettingDB.from_json(raw) == (StorySettingDB("questions"),), said

    def test_a_setting_under_an_older_name_is_read_under_its_new_one(self) -> None:
        # The names an older build stored: what each was renamed to.
        raw = json.dumps(
            {
                "allow_questions": {"enabled": True, "position": 2},
                "allow_assistant_notes": {"enabled": True, "display_notes": False},
                "allow_system_info": {"enabled": True},
                "allow_web_search": {"enabled": True},
                "use_story_reminder": {"enabled": True, "reminder_text": "Grim."},
                "use_shared_reminder": {"enabled": True},
            }
        )
        found = {row.name: row for row in StorySettingDB.from_json(raw)}
        assert set(found) == {
            "questions",
            "notes",
            "system_info",
            "web_search",
            "story_reminder",
            "shared_reminder",
        }
        assert all(row.enabled for row in found.values())
        assert found["questions"].values == {"position": 2}
        assert found["story_reminder"].values == {"reminder_text": "Grim."}
        # the next write stores it under its new name, the old one gone
        written = json.loads(StorySettingDB.to_json([found["questions"]], raw))
        assert "questions" in written and "allow_questions" not in written

    def test_a_new_name_already_stored_wins_over_the_old_one(self) -> None:
        # the old row is left as a name no setting answers to
        raw = json.dumps({"allow_questions": {"enabled": True}, "questions": {"enabled": False}})
        found = {row.name: row for row in StorySettingDB.from_json(raw)}
        assert found["questions"] == StorySettingDB("questions")

    def test_text_that_is_not_an_object_of_objects_holds_no_settings(self) -> None:
        for raw in ("not json", "[1, 2]", '"text"', '{"questions": "on"}'):
            assert StorySettingDB.from_json(raw) == ()

    def test_a_written_setting_reads_back(self) -> None:
        setting = StorySettingDB(
            "story_reminder", enabled=True, values={"position": 4, "reminder_text": "Grim."}
        )
        assert StorySettingDB.from_json(StorySettingDB.to_json([setting], "")) == (setting,)
        layout = StorySettingDB("layout", enabled=True, values={"layout": "chat"})
        assert json.loads(StorySettingDB.to_json([layout], "")) == {
            "layout": {"enabled": True, "layout": "chat"}
        }

    def test_every_key_it_does_not_know_is_kept(self) -> None:
        # A JSON key bumps no schema version: an older build can meet a
        # newer one's settings, and must hand them back whole.
        raw = json.dumps({"story_mode": {"enabled": True}, "questions": {"tone": "dry"}})
        written = json.loads(StorySettingDB.to_json([ASKING], raw))
        assert written == {
            "story_mode": {"enabled": True},
            "questions": {"tone": "dry", "enabled": True},
        }

    def test_a_value_not_named_stays_as_it_is(self) -> None:
        raw = StorySettingDB.to_json(
            [StorySettingDB("story_reminder", values={"position": 3, "reminder_text": "Grim."})]
        )
        written = json.loads(
            StorySettingDB.to_json([StorySettingDB("story_reminder", values={"position": 1})], raw)
        )
        assert written == {
            "story_reminder": {"enabled": False, "position": 1, "reminder_text": "Grim."}
        }

    def test_the_text_never_depends_on_the_order_of_writes(self) -> None:
        reminding = StorySettingDB("story_reminder", values={"reminder_text": "Grim."})
        one = StorySettingDB.to_json([ASKING, reminding])
        other = StorySettingDB.to_json([reminding, ASKING])
        assert one == other
        assert list(json.loads(one)) == ["questions", "story_reminder"]

    def test_several_settings_are_written_at_once(self) -> None:
        reminding = StorySettingDB(
            "story_reminder", enabled=True, values={"position": 3, "reminder_text": "Grim."}
        )
        assert StorySettingDB.from_json(StorySettingDB.to_json([ASKING, reminding])) == (
            ASKING,
            reminding,
        )

    def test_over_garbage_it_starts_clean(self) -> None:
        written = json.loads(StorySettingDB.to_json([ASKING], "not json"))
        assert written == {"questions": {"enabled": True}}
