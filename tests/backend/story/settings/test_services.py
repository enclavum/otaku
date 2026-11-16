"""A story's settings, one class each, tested from their contract.

Every setting answers the same questions — its switch, and the values
its class declares, each as it stands — so a frontend draws them alike.
A value is a flag, a text or a choice: what a story that stored nothing
has of each, what a stored word off the list reads as (the default),
and what a write of one is held to. `to_db` is the row to store — the
switch as it will stand and the values given, each as the column holds
it — and refuses what the setting does not take (`Invalid`); a value it
does not declare is a caller's mistake (KeyError), and one of the wrong
shape too (TypeError). `injection` is what a switched-on setting sends:
a tool's prompt and a reminder alike enclosed out of character in chat
and bare in the system message, nothing while off or empty. The
emulation setting is off until a story switches it on, as every switch
is, and gated: it injects in story mode over the chat wire alone. The
layout and the supervisor are values, not switches. A story's settings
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

from otaku.agents.supervisor.job import SupervisorMode
from otaku.backend.app.models.services import CompletionType, ModelFacts
from otaku.backend.errors import Refused
from otaku.backend.story.settings.services import (
    Choice,
    Flag,
    Layout,
    StorySetting,
    StorySettingEmulateTextCompletion,
    StorySettingLayout,
    StorySettingNotes,
    StorySettingQuestions,
    StorySettingReminder,
    StorySettings,
    StorySettingSharedReminder,
    StorySettingSupervisor,
    StorySettingSystemInfo,
    StorySettingWebSearch,
    Text,
    wire_template,
)
from otaku.context.injections import InjectionPosition
from otaku.prompts import Prompts
from otaku.providers.openai.templates import PLAIN, TEXT_TEMPLATES, TextTemplate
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


class TestValues:
    """The three kinds of value: what the column's word reads as, what a
    write is held to, and how the column holds it."""

    def test_a_flag_reads_a_boolean_or_its_default(self) -> None:
        shown = Flag("shown", on_by_default=True)
        assert (shown.read(False), shown.read(None), shown.read("no")) == (False, True, True)
        assert Flag("hidden").read(None) is False

    def test_a_flag_takes_a_boolean_alone(self) -> None:
        assert Flag("shown").write(True, "Shown") is True
        with pytest.raises(TypeError):
            Flag("shown").write("yes", "Shown")

    def test_a_text_reads_a_string_or_nothing(self) -> None:
        assert (Text("t").read("Rain."), Text("t").read(3), Text("t").read(None)) == (
            "Rain.",
            "",
            "",
        )
        with pytest.raises(TypeError):
            Text("t").write(3, "T")

    def test_a_choice_reads_its_plain_form_and_the_default_off_its_list(self) -> None:
        place = Choice("position", choices=FROM_THE_END, default=InjectionPosition(2))
        assert place.read(4) == InjectionPosition(4)
        assert place.read("system") == InjectionPosition(2)  # off this list
        assert place.read("end") == InjectionPosition(2)  # not a place at all
        assert place.stored(InjectionPosition(4)) == 4

    def test_a_choice_takes_a_choice_or_its_plain_form_and_refuses_one_off_its_list(
        self,
    ) -> None:
        place = Choice("position", choices=FROM_THE_END, default=InjectionPosition(2))
        assert place.write(3, "Reminder") == InjectionPosition(3)
        assert place.write(InjectionPosition(3), "Reminder") == InjectionPosition(3)
        with pytest.raises(Refused):
            place.write(InjectionPosition(9), "Reminder")
        with pytest.raises(Refused):
            place.write("system", "Reminder")
        with pytest.raises(TypeError):
            place.write("end", "Reminder")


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
        assert names(StorySettingSupervisor) == ("mode", "task")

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
    def test_a_story_that_stored_nothing_has_it_off_with_no_task(self) -> None:
        found = supervisor()
        assert (found.enabled, found.supervisor_mode, found.task) == (False, SupervisorMode.OFF, "")

    def test_it_is_on_while_it_reads_something(self) -> None:
        found = supervisor(db("supervisor", mode="full", task="Track the weather."))
        assert (found.enabled, found.supervisor_mode, found.task) == (
            True,
            SupervisorMode.FULL,
            "Track the weather.",
        )
        # the stored switch says nothing: the mode is what decides
        assert not supervisor(db("supervisor", enabled=True)).enabled

    def test_its_mode_and_task_are_written_as_values_and_it_has_no_switch(self) -> None:
        row = supervisor().to_db(values={"mode": SupervisorMode.FULL, "task": "Who holds the key."})
        assert row == db("supervisor", enabled=True, mode="full", task="Who holds the key.")
        with pytest.raises(Refused):
            supervisor().to_db(enabled=True)
        with pytest.raises(TypeError):
            supervisor().to_db(values={"mode": "sometimes"})

    def test_its_standing_is_a_caption(self) -> None:
        assert supervisor(db("supervisor", mode="full")).standing() == "Supervisor: full"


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
        assert (held.layout, held.supervisor_mode) == (Layout.MANUSCRIPT, SupervisorMode.OFF)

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
        assert all(not each.enabled for each in held if each.name != "layout")

    def test_the_supervisor_reads_what_the_story_set(self) -> None:
        held = story_settings((db("supervisor", mode="full", task="Keys."),))
        assert held.supervisor_mode is SupervisorMode.FULL
        assert held.supervisor.task == "Keys."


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
