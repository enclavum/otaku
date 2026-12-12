"""A story's settings, one class each, tested from their contract.

Every setting answers the same questions — its switch, and the values
its class declares, each as it stands — so a frontend draws them alike.
A value is a flag, a text, a choice or flags held together, each named
and labelled: what a story that stored nothing has of each, what a
stored word off the list reads as (the default), and what a write of one
is held to — flags held together written in part, the rest kept. `to_db` is the row to store — the
switch as it will stand and the values given, each as the column holds
it — and refuses what the setting does not take (`Invalid`); a value it
does not declare is a caller's mistake (KeyError), and one of the wrong
shape too (TypeError). `injection` is what a switched-on setting sends:
a tool's prompt and a reminder alike enclosed out of character in chat
and bare in the system message, nothing while off or empty. The
emulation setting is off until a story switches it on, as every switch
is but the agents' — the extractor's, the supervisor's and the
warm-up's, on until the story says otherwise — and gated: it injects in story mode over the chat
wire alone. The layout is a value, not a switch. The supervisor's switch
is on until the story says otherwise; beside it, the model it asks (none
for the one that wrote the reply), the sections switched on and the
author's items for its two trackers, parted by commas or lines
(`config`); and it injects the state it tracked at most three replies
back, as much of it as rides the request, the author's edits laid on
(`injection`). The illustrator's shape, which a message's first picture
is drawn in, is wide until the story says otherwise, and a word off the
list reads as wide. A story's settings
as they stand (`StorySettings`) say whose calls a reader is shown
(`shown_tools`), which tools' calls go on the wire (`tool_set`), what
the switched-on ones send (`injections`) and what the supervisor reads.
A layout on the model in use decides the template a request is rendered
in (`wire_template`).
"""

from collections.abc import Sequence
from dataclasses import fields, replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from otaku.agents.supervisor.schema import section_title
from otaku.agents.supervisor.state import StoryStateConfig, sections
from otaku.backend.app.models.services import CompletionType, ModelFacts
from otaku.backend.errors import Refused
from otaku.backend.story.settings.services import (
    Choice,
    Flag,
    Flags,
    Layout,
    StorySetting,
    StorySettingEmulateTextCompletion,
    StorySettingExtractor,
    StorySettingIllustrator,
    StorySettingLayout,
    StorySettingNotes,
    StorySettingQuestions,
    StorySettingReminder,
    StorySettings,
    StorySettingSharedReminder,
    StorySettingSupervisor,
    StorySettingSystemInfo,
    StorySettingWarmUp,
    StorySettingWebSearch,
    Text,
    wire_template,
)
from otaku.context.injections import Injection, InjectionPosition
from otaku.prompts import Prompts
from otaku.providers import DrawingAspect
from otaku.providers.base.templates import PLAIN, TEXT_TEMPLATES, TextTemplate
from otaku.settings.state import ModelRef
from otaku.store.story import StorySettingDB

PROMPTS = replace(
    Prompts(),
    tool_questions_prompt="ASK HOW",
    tool_notes_prompt="NOTE HOW",
    emulate_text_completion_prompt="CONTINUE HOW",
)
FROM_THE_END = tuple(InjectionPosition(depth) for depth in range(1, 9))
SYSTEM = InjectionPosition()
EMULATION = "emulate_text_completion"
EMULATING = StorySettingDB(EMULATION, enabled=True)
FLAGS = Flags(
    "both",
    label="Both",
    choices=(Flag("a", label="A", default=True), Flag("b", label="B")),
)
# A chain the reader's lines at 1, 3, 5, 7 and 9, the newest answering
# the reply at 8, and a state's record that rides a request.
CHAIN = tuple(SimpleNamespace(id=at, role="user" if at % 2 else "assistant") for at in range(1, 10))
PLACED = {"setting": {"place": "the inn"}}


class TestValues:
    """The three kinds of value: what the column's word reads as, what a
    write is held to, and how the column holds it."""

    def test_a_flag_reads_a_boolean_or_its_default(self) -> None:
        shown = Flag("shown", label="Shown", default=True)
        assert (shown.read(False), shown.read(None), shown.read("no")) == (False, True, True)
        assert Flag("hidden", label="Hidden").read(None) is False

    def test_a_flag_takes_a_boolean_alone(self) -> None:
        assert Flag("shown", label="Shown").write(True, "Shown", False) is True
        with pytest.raises(TypeError):
            Flag("shown", label="Shown").write("yes", "Shown", False)

    def test_a_text_reads_a_string_or_nothing(self) -> None:
        text = Text("t", label="T")
        assert (text.read("Rain."), text.read(3), text.read(None)) == ("Rain.", "", "")
        with pytest.raises(TypeError):
            text.write(3, "T", "")

    def test_a_choice_reads_its_plain_form_and_the_default_off_its_list(self) -> None:
        place = Choice(
            "position", label="Depth", choices=FROM_THE_END, default=InjectionPosition(2)
        )
        assert place.read(4) == InjectionPosition(4)
        assert place.read("system") == InjectionPosition(2)  # off this list
        assert place.read("end") == InjectionPosition(2)  # not a place at all
        assert place.stored(InjectionPosition(4)) == 4

    def test_a_choice_takes_a_choice_or_its_plain_form_and_refuses_one_off_its_list(
        self,
    ) -> None:
        place = Choice(
            "position", label="Depth", choices=FROM_THE_END, default=InjectionPosition(2)
        )
        held = InjectionPosition(2)
        assert place.write(3, "Reminder", held) == InjectionPosition(3)
        assert place.write(InjectionPosition(3), "Reminder", held) == InjectionPosition(3)
        with pytest.raises(Refused):
            place.write(InjectionPosition(9), "Reminder", held)
        with pytest.raises(Refused):
            place.write("system", "Reminder", held)
        with pytest.raises(TypeError):
            place.write("end", "Reminder", held)

    def test_flags_held_together_read_each_as_its_flag_reads_its_word(self) -> None:
        assert FLAGS.read(None) == {"a": True, "b": False}
        assert FLAGS.read({"a": False, "b": "yes", "c": True}) == {"a": False, "b": False}
        assert FLAGS.read("a") == {"a": True, "b": False}

    def test_flags_held_together_are_written_in_part_the_rest_kept(self) -> None:
        held = {"a": False, "b": False}
        assert FLAGS.write({"b": True}, "Both", held) == {"a": False, "b": True}
        assert FLAGS.stored({"a": False, "b": True}) == {"a": False, "b": True}

    def test_flags_held_together_refuse_a_flag_they_hold_not_and_a_non_boolean(self) -> None:
        held = {"a": True, "b": False}
        with pytest.raises(KeyError):
            FLAGS.write({"c": True}, "Both", held)
        with pytest.raises(TypeError):
            FLAGS.write({"a": "yes"}, "Both", held)
        with pytest.raises(TypeError):
            FLAGS.write(["a"], "Both", held)


class TestAsItStands:
    def test_a_story_that_stored_nothing_has_the_setting_off_at_its_default(self) -> None:
        assert not questions().enabled
        assert questions().injection_position == InjectionPosition(5)
        assert reminder().injection_position == InjectionPosition(2)
        assert reminder().reminder_text == ""
        assert notes().display_notes is True

    def test_the_emulation_starts_off_at_the_system_message_as_every_switch_starts_off(
        self,
    ) -> None:
        assert not emulation().enabled
        assert emulation().injection_position == SYSTEM
        assert emulation(EMULATING).enabled
        for setting in (questions(), notes(), reminder(), shared("Stay grim.")):
            assert not setting.enabled, setting.name

    def test_the_agents_switches_start_on_until_the_story_says_otherwise(self) -> None:
        for cls in (StorySettingExtractor, StorySettingWarmUp, StorySettingSupervisor):
            assert cls().enabled, cls.__name__
            assert not cls(db(cls.name, enabled=False)).enabled, cls.__name__

    def test_what_the_story_stored_stands(self) -> None:
        found = questions(db("questions", enabled=True, position=4))
        assert (found.enabled, found.injection_position) == (True, InjectionPosition(4))
        assert reminder(db("story_reminder", reminder_text="Rain.")).reminder_text == "Rain."
        assert notes(db("notes", display_notes=False)).display_notes is False
        assert emulation(db(EMULATION, position=3)).injection_position == InjectionPosition(3)

    def test_a_position_the_setting_may_not_take_reads_as_its_default(self) -> None:
        assert questions(db("questions", position=9)).injection_position == InjectionPosition(5)
        assert reminder(db("story_reminder", position="system")).injection_position == (
            InjectionPosition(2)
        )
        assert emulation(db(EMULATION, position=9)).injection_position == SYSTEM

    def test_each_setting_declares_the_values_it_takes(self) -> None:
        assert names(StorySettingQuestions) == ("position",)
        assert names(StorySettingNotes) == ("display_notes", "position")
        assert names(StorySettingReminder) == ("reminder_text", "position")
        assert names(StorySettingSharedReminder) == ("position",)
        assert names(StorySettingEmulateTextCompletion) == ("position",)
        assert names(StorySettingLayout) == ("layout",)
        assert names(StorySettingSupervisor) == (
            "model",
            "world_trackers",
            "character_trackers",
            "sections",
        )
        assert names(StorySettingExtractor) == names(StorySettingWarmUp) == ()

    def test_every_value_says_what_both_frontends_call_it(self) -> None:
        for cls in every_setting(StorySetting):
            for value in cls.values:
                assert value.label, (cls.__name__, value.name)
                if isinstance(value, Flags):
                    assert all(flag.label for flag in value.choices), cls.__name__

    def test_the_positions_are_a_closed_list(self) -> None:
        for cls in (StorySettingQuestions, StorySettingNotes, StorySettingEmulateTextCompletion):
            assert choices(cls, "position") == (SYSTEM, *FROM_THE_END), cls.__name__
        for cls in (StorySettingReminder, StorySettingSharedReminder):
            assert choices(cls, "position") == FROM_THE_END, cls.__name__

    def test_a_value_it_does_not_declare_is_not_there(self) -> None:
        with pytest.raises(KeyError):
            questions().value("reminder_text")

    def test_a_tool_setting_takes_its_name_label_and_prompt_from_its_tool(self) -> None:
        for cls in (
            StorySettingQuestions,
            StorySettingNotes,
            StorySettingSystemInfo,
            StorySettingWebSearch,
        ):
            tool = cls.tool
            assert tool is not None
            assert cls.name == tool.name, cls.__name__
            assert cls.injection_label == tool.label.lower(), cls.__name__
            assert cls.prompt_name == tool.prompt_name, cls.__name__
        assert (StorySettingQuestions.name, StorySettingNotes.name) == ("questions", "notes")
        assert StorySettingReminder.tool is None
        assert StorySettingEmulateTextCompletion.tool is None

    def test_every_setting_has_a_name_and_a_label(self) -> None:
        for cls in every_setting(StorySetting):
            if cls.__name__.startswith("StorySetting"):
                assert cls.name and cls.label, cls.__name__

    def test_a_setting_that_sends_a_prompt_names_one_the_prompts_hold(self) -> None:
        held = {field.name for field in fields(Prompts)}
        for cls in every_setting(StorySetting):
            name = getattr(cls, "prompt_name", None)
            concrete = cls.__name__.startswith("StorySetting")
            if concrete and (cls.tool is not None or cls is StorySettingEmulateTextCompletion):
                assert name in held, cls.__name__
        # the reader's own text, and a value, send no prompt of the file's
        for cls in (StorySettingReminder, StorySettingSharedReminder, StorySettingLayout):
            assert getattr(cls, "prompt_name", None) is None, cls.__name__

    def test_the_emulation_reads_its_prompt_off_the_prompts(self) -> None:
        # the key is a Prompts field, so an edit in prompts.toml reaches it
        assert StorySettingEmulateTextCompletion.prompt_name == "emulate_text_completion_prompt"
        assert emulation().prompt == "CONTINUE HOW"


class TestToDb:
    def test_nothing_given_is_the_switch_as_it_stands_and_no_value(self) -> None:
        assert questions().to_db() == StorySettingDB("questions")
        assert questions(db("questions", enabled=True)).to_db() == StorySettingDB(
            "questions", enabled=True
        )

    def test_what_is_given_is_held_in_its_plain_form(self) -> None:
        row = questions(db("questions", position=2)).to_db(enabled=True)
        assert row == StorySettingDB("questions", enabled=True)
        row = reminder().to_db(enabled=True, values={"position": 4, "reminder_text": "Rain."})
        assert row == db("story_reminder", enabled=True, position=4, reminder_text="Rain.")
        row = notes().to_db(values={"display_notes": False})
        assert row == db("notes", display_notes=False)
        row = emulation().to_db(enabled=False, values={"position": InjectionPosition(1)})
        assert row == db(EMULATION, position=1)

    def test_a_position_outside_the_list_is_refused(self) -> None:
        # Off the list: past the deepest place, or the system message for
        # a reminder.
        with pytest.raises(Refused):
            questions().to_db(values={"position": InjectionPosition(9)})
        with pytest.raises(Refused):
            reminder().to_db(values={"position": SYSTEM})
        with pytest.raises(Refused):
            emulation().to_db(values={"position": 9})

    def test_a_value_the_setting_does_not_declare_is_a_callers_mistake(self) -> None:
        for setting, value in (
            (questions(), "reminder_text"),
            (shared("Stay grim."), "reminder_text"),
            (emulation(), "reminder_text"),
            (questions(), "display_notes"),
            (reminder(), "display_notes"),
            (questions(), "layout"),
        ):
            with pytest.raises(KeyError):
                setting.to_db(values={value: "x"})

    def test_a_value_of_the_wrong_shape_is_a_callers_mistake(self) -> None:
        with pytest.raises(TypeError):
            notes().to_db(values={"display_notes": "no"})
        with pytest.raises(TypeError):
            reminder().to_db(values={"reminder_text": 3})


class TestLayoutSetting:
    def test_a_story_that_stored_nothing_is_read_in_the_manuscript(self) -> None:
        found = layout()
        assert (found.enabled, found.layout) == (True, Layout.MANUSCRIPT)

    def test_what_the_story_stored_stands_and_is_always_in_force(self) -> None:
        found = layout(db("layout", enabled=False, layout="chat"))
        assert (found.enabled, found.layout) == (True, Layout.CHAT)
        # a row that names no layout, or none of the four, reads as the default
        assert layout(db("layout")).layout is Layout.MANUSCRIPT
        assert layout(db("layout", layout="scroll")).layout is Layout.MANUSCRIPT

    def test_the_row_to_store_carries_the_layout_given(self) -> None:
        assert layout().to_db() == StorySettingDB("layout", enabled=True)
        assert layout(db("layout", layout="chat")).to_db(values={"layout": Layout.NOVEL}) == db(
            "layout", enabled=True, layout="novel"
        )

    def test_it_has_no_switch_and_takes_no_other_value(self) -> None:
        for enabled in (True, False):
            with pytest.raises(Refused):
                layout().to_db(enabled=enabled)
        with pytest.raises(KeyError):
            layout().to_db(values={"position": 1})
        with pytest.raises(TypeError):
            layout().to_db(values={"layout": "scroll"})

    def test_its_standing_is_a_caption(self) -> None:
        assert layout(db("layout", layout="canvas")).standing() == "Layout: canvas"

    def test_a_layout_derives_its_mode_and_its_wire(self) -> None:
        assert [each.mode.value for each in Layout] == ["story", "story", "chat", "chat"]
        assert Layout.NOVEL.completion_type(True) is CompletionType.TEXT
        assert Layout.NOVEL.completion_type(False) is CompletionType.CHAT
        for each in (Layout.CANVAS, Layout.MANUSCRIPT, Layout.CHAT):
            assert each.completion_type(True) is CompletionType.CHAT, each


class TestLayoutNames:
    def test_each_name_reads_back_as_itself(self) -> None:
        assert [each.value for each in Layout] == ["novel", "canvas", "manuscript", "chat"]
        for each in Layout:
            assert Layout.from_value(each.value) is each

    def test_anything_else_is_none(self) -> None:
        for said in ("Canvas", "", "story", 1, None, True, ["canvas"]):
            assert Layout.from_value(said) is None, said


class TestSupervisorSetting:
    def test_a_story_that_stored_nothing_has_it_on_asking_the_replys_model_every_section_on(
        self,
    ) -> None:
        found = supervisor()
        assert (found.enabled, found.model) == (True, None)
        assert found.config == StoryStateConfig(sections=dict.fromkeys(sections(), True))

    def test_its_switch_is_its_own(self) -> None:
        assert not supervisor(db("supervisor", enabled=False)).enabled
        assert supervisor(db("supervisor", enabled=True)).enabled
        assert supervisor().to_db(enabled=False) == db("supervisor", enabled=False)

    def test_its_model_is_a_spec_and_none_for_the_one_that_wrote_the_reply(self) -> None:
        assert supervisor(db("supervisor", model="omlx/judge")).model == ModelRef("omlx", "judge")
        assert supervisor(db("supervisor", model="")).model is None

    def test_its_config_holds_the_sections_and_each_trackers_items(self) -> None:
        stored = db(
            "supervisor",
            sections={"stage": False, "unknown": False},
            world_trackers="Mood\n\n  Mood\n Weather ",
        )
        config = supervisor(stored).config
        assert config.sections == {section: section != "stage" for section in sections()}
        assert (config.world_trackers, config.character_trackers) == (["Mood", "Weather"], [])

    def test_its_items_are_parted_by_commas_or_lines(self) -> None:
        stored = db("supervisor", character_trackers="Health, Mood\nWearing,, Health ,")
        assert supervisor(stored).config.character_trackers == ["Health", "Mood", "Wearing"]

    def test_its_values_are_written_as_values_beside_its_switch(self) -> None:
        values = {"model": "generic/judge", "world_trackers": "Keys."}
        row = supervisor().to_db(values=values)
        assert row == db("supervisor", enabled=True, model="generic/judge", world_trackers="Keys.")
        with pytest.raises(TypeError):
            supervisor().to_db(values={"model": 3})

    def test_a_section_written_keeps_the_others_as_they_stood(self) -> None:
        held = supervisor(db("supervisor", sections={"stage": False}))
        row = held.to_db(values={"sections": {"conversation": False}})
        assert row.values["sections"] == {
            section: section not in ("stage", "conversation") for section in sections()
        }
        with pytest.raises(KeyError):
            held.to_db(values={"sections": {"weather": True}})
        with pytest.raises(KeyError):
            held.to_db(values={"sections": {"world": True}})  # on while it lists items

    def test_the_lists_and_the_flags_are_named_by_their_sections_titles(self) -> None:
        labels = {value.name: value.label for value in StorySettingSupervisor.values}
        assert labels["world_trackers"] == section_title("world")
        assert labels["character_trackers"] == section_title("characters")
        flags = next(value for value in StorySettingSupervisor.values if isinstance(value, Flags))
        assert [(flag.name, flag.label) for flag in flags.choices] == [
            (section, section_title(section)) for section in sections()
        ]


class TestIllustratorSetting:
    def test_a_story_that_stored_nothing_draws_wide(self) -> None:
        assert StorySettingIllustrator(None).aspect is DrawingAspect.LANDSCAPE

    def test_its_shape_is_the_one_stored(self) -> None:
        for aspect in DrawingAspect:
            stored = db("illustrator", enabled=True, aspect=aspect.value)
            assert StorySettingIllustrator(stored).aspect is aspect

    def test_a_word_off_the_list_reads_as_wide(self) -> None:
        stored = db("illustrator", enabled=True, aspect="round")
        assert StorySettingIllustrator(stored).aspect is DrawingAspect.LANDSCAPE

    def test_a_shape_written_is_stored_as_its_word(self) -> None:
        row = StorySettingIllustrator(None).to_db(values={"aspect": DrawingAspect.PORTRAIT})
        assert row.values == {"aspect": "portrait"}


class TestSupervisorInjection:
    """The state the supervisor tracked, as a request carries it: before
    the reader's newest line, at depth 1 — the state of the reply that
    line answers, else of one up to three replies back — as much of it as
    rides the request, the author's edits laid on."""

    def test_the_state_of_the_reply_the_newest_line_answers_rides_before_that_line(
        self,
    ) -> None:
        store = StatesAt({8: PLACED})
        found = supervisor().injection(store, "At {{state.setting.place}}.", CHAIN)
        assert found == Injection(StorySettingSupervisor.label, "At the inn.", InjectionPosition(1))

    def test_an_older_replys_state_rides_before_the_newest_line_too_up_to_three_back(
        self,
    ) -> None:
        assert supervisor().injection(StatesAt({6: PLACED}), "x", CHAIN) == Injection(
            StorySettingSupervisor.label, "x", InjectionPosition(1)
        )
        assert supervisor().injection(StatesAt({4: PLACED}), "x", CHAIN) is not None
        assert supervisor().injection(StatesAt({2: PLACED}), "x", CHAIN) is None

    def test_the_authors_edits_are_laid_on_what_rides(self) -> None:
        store = StatesAt({8: PLACED}, overrides={8: {"setting": {"place": "the mill"}}})
        found = supervisor().injection(store, "At {{state.setting.place}}.", CHAIN)
        assert found is not None and found.text == "At the mill."

    def test_what_it_follows_is_read_by_the_framing(self) -> None:
        stored = db("supervisor", enabled=True, sections={"stage": False})
        template = "{{#if tracked.stage}}stage{{else}}no stage{{/if}}"
        found = supervisor(stored).injection(StatesAt({8: PLACED}), template, CHAIN)
        assert found is not None and found.text == "no stage"

    def test_nothing_rides_where_no_section_the_request_carries_is_followed(self) -> None:
        quiet = {"setting": False, "stage": False}
        unsaid = supervisor(db("supervisor", enabled=True, sections=quiet))
        assert unsaid.injection(StatesAt({8: PLACED}), "x", CHAIN) is None
        listing = db("supervisor", enabled=True, sections=quiet, world_trackers="Keys.")
        tracked = StatesAt({8: {"world": {"Keys.": "Lost"}}})
        assert supervisor(listing).injection(tracked, "x", CHAIN) is not None

    def test_the_framing_lists_the_settings_the_worlds_and_each_characters_facts(self) -> None:
        listing = db("supervisor", enabled=True, world_trackers="Keys", character_trackers="Health")
        record = {
            "setting": {"place": "The inn", "time": "night", "days_passed": 3},
            "world": {"Keys": "Lost"},
            "characters": {"Ilse": {"Health": "Bruised"}, "the guard": {}},
        }
        template = (
            "{{#each scene_facts}}{{@key}}={{this}};{{/each}}|"
            "{{#each world_facts}}{{@key}}={{this}};{{/each}}|"
            "{{#each character_facts}}{{@key}}:{{#each this}}{{@key}}={{this}}{{/each}};{{/each}}"
        )
        found = supervisor(listing).injection(StatesAt({8: record}), template, CHAIN)
        assert found is not None
        assert found.text == "place=The inn;time=night;|keys=Lost;|Ilse:health=Bruised;the guard:;"

    def test_everyone_in_the_scene_rides_with_no_character_items_listed(self) -> None:
        record = {"setting": {"place": "The inn"}, "characters": {"Ilse": {}, "Mara": {}}}
        template = "{{#each character_facts}}{{@key}};{{/each}}"
        found = supervisor().injection(StatesAt({8: record}), template, CHAIN)
        assert found is not None and found.text == "Ilse;Mara;"

    def test_no_one_rides_as_present_where_the_stage_is_not_followed(self) -> None:
        stored = db("supervisor", enabled=True, sections={"stage": False})
        record = {"setting": {"place": "The inn"}, "characters": {"Ilse": {}}}
        template = "{{#each character_facts}}{{@key}};{{/each}}"
        found = supervisor(stored).injection(StatesAt({8: record}), template, CHAIN)
        assert found is not None and found.text == ""

    def test_nothing_while_it_is_off(self) -> None:
        off = supervisor(db("supervisor", enabled=False))
        assert off.injection(StatesAt({8: PLACED}), "x", CHAIN) is None


class TestInjection:
    def test_nothing_while_off(self) -> None:
        assert questions().injection is None
        assert reminder(db("story_reminder", reminder_text="Rain.")).injection is None
        assert emulation().injection is None

    def test_a_tool_in_chat_is_enclosed_out_of_character(self) -> None:
        found = questions(db("questions", enabled=True)).injection
        assert found is not None
        assert (found.owner, found.text, found.position) == (
            "questions",
            "((OOC: ASK HOW))",
            InjectionPosition(5),
        )

    def test_a_tool_in_the_system_message_is_bare(self) -> None:
        found = notes(db("notes", enabled=True, position="system"))
        assert found.injection is not None
        assert (found.injection.text, found.injection.position) == ("NOTE HOW", SYSTEM)

    def test_the_story_reminder_is_enclosed_out_of_character(self) -> None:
        stored = db("story_reminder", enabled=True, position=4, reminder_text="[Style: terse]\n")
        found = reminder(stored).injection
        assert found is not None
        assert (found.text, found.position) == ("((OOC: [Style: terse]))", InjectionPosition(4))

    def test_the_shared_reminder_sends_the_text_stories_share(self) -> None:
        found = shared("Stay grim.\n", db("shared_reminder", enabled=True)).injection
        assert found is not None
        assert (found.owner, found.text, found.position) == (
            "shared_reminder",
            "((OOC: Stay grim.))",
            InjectionPosition(2),
        )

    def test_a_reminder_with_nothing_to_say_is_not_sent(self) -> None:
        assert reminder(db("story_reminder", enabled=True)).injection is None
        assert shared("  ", db("shared_reminder", enabled=True)).injection is None

    def test_the_emulation_sends_its_prompt_in_story_mode_over_the_chat_wire(self) -> None:
        found = emulation(EMULATING).injection
        assert found is not None
        # bare at its default place, the system message
        assert (found.owner, found.text, found.position) == (EMULATION, "CONTINUE HOW", SYSTEM)
        # enclosed out of character at a depth, as every text in the chat is
        deeper = emulation(db(EMULATION, enabled=True, position=2))
        assert deeper.injection is not None
        assert deeper.injection.text == "((OOC: CONTINUE HOW))"

    def test_the_emulation_is_gated_by_the_layout(self) -> None:
        # the novel's model continues by nature; no chat-mode layout is one text
        assert (
            emulation(EMULATING, layout=Layout.NOVEL, completion_type=CompletionType.TEXT).injection
            is None
        )
        assert emulation(EMULATING, layout=Layout.MANUSCRIPT).injection is None
        assert emulation(EMULATING, layout=Layout.CHAT).injection is None
        # gated, the switch still stands
        assert emulation(EMULATING, layout=Layout.CHAT).enabled
        # a novel on a model that cannot complete text is played as a canvas
        assert emulation(EMULATING, layout=Layout.NOVEL).injection is not None

    def test_a_switched_on_setting_says_where_its_text_rides(self) -> None:
        assert questions().standing() == "Allow questions: off."
        assert questions(db("questions", enabled=True, position="system")).standing() == (
            "Allow questions: on, in the system message."
        )
        assert reminder(db("story_reminder", enabled=True, position=1)).standing() == (
            "Set story reminder: on, before your latest message."
        )


class TestStorySettings:
    """`StorySettings` — one story's settings as they stand."""

    def test_reads_the_switches_as_the_story_stored_them(self) -> None:
        for questions_on, notes_on, display, shown in (
            (True, False, True, {"question"}),
            (False, True, True, {"note"}),
            (False, True, False, set()),
            (False, False, True, set()),
            (True, True, True, {"question", "note"}),
        ):
            rows = (
                db("questions", enabled=questions_on),
                db("notes", enabled=notes_on, display_notes=display),
            )
            assert story_settings(rows).shown_tools == shown, (questions_on, notes_on, display)

    def test_a_story_that_stored_nothing_shows_nothing_and_sends_nothing(self) -> None:
        held = story_settings(())
        assert held.shown_tools == frozenset()
        assert held.tool_set.on == frozenset()
        assert held.injections == ()
        assert held.layout is Layout.MANUSCRIPT
        assert held.extractor.enabled and held.warm_up.enabled and held.supervisor.enabled
        assert held.supervisor.model is None

    def test_the_tools_switched_on_go_on_the_wire_by_their_tags(self) -> None:
        rows = (db("questions", enabled=True), db("system_info", enabled=True))
        assert story_settings(rows).tool_set.on == frozenset({"question", "system-info"})

    def test_what_the_switched_on_ones_send_is_in_the_order_they_are_sent(self) -> None:
        rows = (
            db("questions", enabled=True),
            db("story_reminder", enabled=True, reminder_text="Rain."),
            db("notes", enabled=True),
        )
        owners = [each.owner for each in story_settings(rows).injections]
        assert owners == ["story_reminder", "notes", "questions"]

    def test_a_row_this_build_does_not_know_is_passed_over(self) -> None:
        held = story_settings((db("plan", enabled=True),))
        assert held.get("plan") is None
        as_stored = [(each.name, each.enabled) for each in held]
        assert as_stored == [(each.name, each.enabled) for each in story_settings(())]

    def test_the_supervisor_reads_what_the_story_set(self) -> None:
        row = db("supervisor", enabled=True, model="omlx/judge", character_trackers="Keys.")
        held = story_settings((row,))
        assert held.supervisor.model == ModelRef("omlx", "judge")
        assert held.supervisor.config.character_trackers == ["Keys."]
        assert not story_settings((db("supervisor", enabled=False),)).supervisor.enabled


class TestWireTemplate:
    """The template the turn and its preview render a story's request in:
    the model's own, where the layout goes over the text wire; none where
    it goes as the chat."""

    def test_the_novel_on_a_model_that_completes_text_is_rendered_in_its_template(self) -> None:
        assert wire_template(facts(PLAIN), Layout.NOVEL) is PLAIN

    def test_every_other_layout_goes_as_the_chat(self) -> None:
        for each in (Layout.CANVAS, Layout.MANUSCRIPT, Layout.CHAT):
            assert wire_template(facts(PLAIN), each) is None, each

    def test_the_novel_on_a_model_that_cannot_complete_text_goes_as_the_chat(self) -> None:
        assert wire_template(facts(TEXT_TEMPLATES["gemma4"]), Layout.NOVEL) is None
        assert wire_template(facts(PLAIN, text_completion=False), Layout.NOVEL) is None


def db(name: str, *, enabled: bool = False, **values: object) -> StorySettingDB:
    """A row as the column stores it: the values in their plain forms."""
    return StorySettingDB(name, enabled=enabled, values=values)


def names(cls: type[StorySetting]) -> tuple[str, ...]:
    return tuple(value.name for value in cls.values)


def choices(cls: type[StorySetting], name: str) -> tuple[object, ...]:
    return next(value.choices for value in cls.values if value.name == name)


def questions(from_db: StorySettingDB | None = None) -> StorySettingQuestions:
    return StorySettingQuestions(from_db, PROMPTS)


def notes(from_db: StorySettingDB | None = None) -> StorySettingNotes:
    return StorySettingNotes(from_db, PROMPTS)


def reminder(from_db: StorySettingDB | None = None) -> StorySettingReminder:
    return StorySettingReminder(from_db)


def shared(text: str, from_db: StorySettingDB | None = None) -> StorySettingSharedReminder:
    return StorySettingSharedReminder(from_db, text)


def layout(from_db: StorySettingDB | None = None) -> StorySettingLayout:
    return StorySettingLayout(from_db)


def supervisor(from_db: StorySettingDB | None = None) -> StorySettingSupervisor:
    return StorySettingSupervisor(from_db)


def emulation(
    from_db: StorySettingDB | None = None,
    *,
    layout: Layout = Layout.CANVAS,
    completion_type: CompletionType = CompletionType.CHAT,
) -> StorySettingEmulateTextCompletion:
    """The emulation setting as one story has it — on the canvas over
    the chat wire unless the test says otherwise."""
    return StorySettingEmulateTextCompletion(
        from_db, PROMPTS, layout=layout, completion_type=completion_type
    )


def every_setting(base: type[StorySetting]) -> list[type[StorySetting]]:
    """Every class below `base`, however deep."""
    found: list[type[StorySetting]] = []
    for sub in base.__subclasses__():
        found += [sub, *every_setting(sub)]
    return found


def story_settings(rows: Sequence[StorySettingDB]) -> StorySettings:
    """One story's settings as they stand over `rows`, the prompts the
    built-in ones (no file where the path points) and the store a
    stand-in holding no shared reminder."""
    store = SimpleNamespace(settings=SimpleNamespace(get_shared_reminder=lambda: ""))
    return StorySettings(rows, store, Path("/nonexistent/prompts.toml"), can_complete_text=False)  # type: ignore[arg-type]


def facts(template: TextTemplate | None, *, text_completion: bool = True) -> ModelFacts:
    """The model in use as far as the wire is concerned."""
    return ModelFacts(
        model=None,
        client=None,
        row=None,
        vision=False,
        text_completion=text_completion,
        text_template=template,
        on_cloud=False,
    )


class StatesAt:
    """A stand-in store holding a state's record at each message id
    given, and the author's edits of it where given."""

    def __init__(
        self,
        records: dict[int, dict[str, object]],
        overrides: dict[int, dict[str, object]] | None = None,
    ) -> None:
        edits = overrides or {}
        self.states = SimpleNamespace(
            get=lambda message_id: (
                SimpleNamespace(record=records[message_id], overrides=edits.get(message_id, {}))
                if message_id in records
                else None
            )
        )
