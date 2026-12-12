"""A story's settings: one class per switch, and the set a story has.

What a story STORES is the store's (`store.story.StorySettingDB`: a
name, a switch, and the setting's own values by name). What a setting IS
is declared here, one class each: a tool's, which lets the model use it
and injects its prompt; a reminder's, which injects the user's own text
— the SHARED one, written once and switched on by each story that wants
it, and the STORY's own; the LAYOUT the story is read in, a value
rather than a switch; the SUPERVISOR, another: what it reads of the
story to track its state; and the ILLUSTRATOR: what it draws with.
Beside its switch a class declares the VALUES it takes (`Value`: a flag,
a text, a choice) — what a story that says nothing has of each, and
what a write of one is held to.
`StorySettings` is every setting of one story as it stands, built from
the rows the story holds, the prompts file and the store, and what the
switched-on ones inject. A story's settings are operated here too
(`list_settings`, `get_setting`, `update_setting`).

A new setting is a subclass and a row in `StorySettings`; a new value of
a setting, a line in its class's `values`.
"""

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, ClassVar, Self

from otaku.agents.supervisor.schema import section_title
from otaku.agents.supervisor.state import (
    StoryStateConfig,
    apply_overrides,
    facts_of,
    scope_prompt,
    sections,
)
from otaku.backend.app.core.services import App
from otaku.backend.app.models import services as domain_models
from otaku.backend.app.models.services import CompletionType, ModelFacts
from otaku.backend.app.providers.services import listed_model
from otaku.backend.errors import NO_SUCH_STORY, Invalid, NotFound
from otaku.backend.story.tools import (
    Tool,
    ToolNote,
    ToolQuestion,
    ToolSystemInfo,
    ToolWebSearch,
)
from otaku.context.injections import Injection, InjectionPosition
from otaku.context.syntax import OOC_FRAME
from otaku.context.tools import ToolSet
from otaku.prompts import Prompts
from otaku.prompts import load as load_prompts
from otaku.providers import DrawingAspect, Locality, ModelKind, templates
from otaku.settings.state import ModelRef, ModelRole
from otaku.store import Store
from otaku.store.schema import Message
from otaku.store.story import StoryMode, StorySettingDB
from otaku.templating import render

# The deepest a story may place what a setting injects — before which of
# the reader's messages, counted from the end: deep enough for a reminder
# (2 to 4 back is where one holds in practice), and no deeper — every
# message below an injection is re-read each turn.
_DEEPEST_POSITION = 8
# The closed lists a frontend offers. A reminder has the numbers alone —
# it exists because a model forgets its system message — a tool has
# "system" too.
_REMINDER_POSITIONS: tuple[InjectionPosition, ...] = tuple(
    InjectionPosition(depth) for depth in range(1, _DEEPEST_POSITION + 1)
)
_TOOL_POSITIONS: tuple[InjectionPosition, ...] = (InjectionPosition(), *_REMINDER_POSITIONS)
# How many replies back the supervisor's state may stand to be injected
# before the reader's newest line: the one that line answers, else the one
# before it, else the one before that, and no older.
_MAX_STATE_LOOK_BACK = 3
# What parts the author's items in a tracker's text: a comma, or a line
# break.
_ITEM_BREAK = re.compile(r"[,\n]")


# ---------- the layout ----------


class Layout(Enum):
    """How a story is laid out — read, and for one value written: the
    same turns four ways, the choice the story's. NOVEL is the canvas
    over the TEXT wire, the model continuing the text itself; CANVAS one
    continuous text over the chat wire; MANUSCRIPT the played lines as
    interjections among the prose; CHAT the turns as alternating blocks.
    Two facts derive from it, and the frontends read the facts: the
    mode it is written in (`mode`) and the wire (`completion_type`).
    `value` is the plain form the column and the wire hold, and
    `from_value` reads one back."""

    NOVEL = "novel"
    CANVAS = "canvas"
    MANUSCRIPT = "manuscript"
    CHAT = "chat"

    @classmethod
    def from_value(cls, value: object) -> Self | None:
        """One of the four names; else None."""
        return next((each for each in cls if each.value == value), None)

    @property
    def mode(self) -> "StoryMode":
        """STORY for the canvas, one text, and the novel, which is drawn
        as the canvas; CHAT for the manuscript and the chat."""
        return StoryMode.STORY if self in (Layout.CANVAS, Layout.NOVEL) else StoryMode.CHAT

    def completion_type(self, can_complete_text: bool) -> "CompletionType":
        """The wire alone: TEXT for the novel where the model in use can
        complete text (`ModelFacts.can_complete_text`), CHAT for every other
        case — a novel on a model that cannot is played as a canvas."""
        if self is Layout.NOVEL and can_complete_text:
            return CompletionType.TEXT
        return CompletionType.CHAT


# ---------- the values a setting takes ----------


@dataclass(frozen=True)
class Value:
    """One value a setting takes beside its switch, declared by the
    setting's class: the name the story stores it under, what both
    frontends call it (`label`; a supervisor tracker's list of items, by
    its section's title), what it is one of where it is a choice, or the
    flags it holds (`choices`, as a frontend offers them), what a story
    that says nothing has (`default`, narrowed by each kind), and — a
    subclass — what the column's word reads as (`read`), what a write is
    held to (`write`) and how the column holds it (`stored`)."""

    name: str
    label: str = field(kw_only=True)
    choices: tuple[Any, ...] = field(default=(), kw_only=True)
    default: Any = field(default=None, kw_only=True)

    def read(self, word: object) -> Any:
        """The column's word as the value — what a story that says
        nothing has, for no word or one that makes no sense."""
        raise NotImplementedError

    def write(self, given: object, label: str, held: Any) -> Any:
        """`given` as the value, for the setting labelled `label`, written
        over `held`, the value as it stands — which a kind written in part
        keeps the rest of. Raises TypeError for a thing of the wrong shape
        — the caller's mistake — and Invalid for a value the setting does
        not take."""
        raise NotImplementedError

    def stored(self, value: Any) -> object:
        """The value as the column holds it: as it is, unless it has a
        plain form."""
        return value


@dataclass(frozen=True)
class Flag(Value):
    """On or off; `default` says which a story that says nothing has."""

    default: bool = field(default=False, kw_only=True)

    def read(self, word: object) -> bool:
        return word if isinstance(word, bool) else self.default

    def write(self, given: object, label: str, held: Any) -> bool:
        if not isinstance(given, bool):
            raise TypeError(f"{self.name} is not true or false")
        return given


@dataclass(frozen=True)
class Text(Value):
    """A text of the reader's own; empty for a story that says nothing."""

    default: str = field(default="", kw_only=True)

    def read(self, word: object) -> str:
        return word if isinstance(word, str) else self.default

    def write(self, given: object, label: str, held: Any) -> str:
        if not isinstance(given, str):
            raise TypeError(f"{self.name} is not a text")
        return given


@dataclass(frozen=True)
class Choice(Value):
    """One of a closed list, `choices` — an enum's members, or places —
    held by the column in its plain form (`.value`, read back by the
    type's `from_value`); `default` for a story that says nothing, or
    whose word is off the list. A write takes a choice or its plain
    form."""

    def read(self, word: object) -> Any:
        found = type(self.default).from_value(word)
        return found if found in self.choices else self.default

    def write(self, given: object, label: str, held: Any) -> Any:
        of_type = type(self.default)
        found = given if isinstance(given, of_type) else of_type.from_value(given)
        allowed = ", ".join(str(choice.value) for choice in self.choices)
        if found is None:
            raise TypeError(f"{self.name} is not one of {allowed}")
        if found not in self.choices:
            raise Invalid(f"{label} takes one of these values: {allowed}.")
        return found

    def stored(self, value: Any) -> object:
        return value.value


@dataclass(frozen=True)
class Flags(Value):
    """Flags held together, `choices` (each a `Flag`), the column holding
    them as one object by name, each read as its flag reads its word. A
    write names the flags it changes, the rest kept."""

    def read(self, word: object) -> dict[str, bool]:
        stored = word if isinstance(word, dict) else {}
        return {flag.name: flag.read(stored.get(flag.name)) for flag in self.choices}

    def write(self, given: object, label: str, held: Any) -> dict[str, bool]:
        if not isinstance(given, dict):
            raise TypeError(f"{self.name} is not an object")
        flags = {flag.name: flag for flag in self.choices}
        written: dict[str, bool] = {}
        for name, on in given.items():
            if name not in flags:
                raise KeyError(name)
            written[name] = flags[name].write(on, label, held[name])
        return {**held, **written}


def _position(default: InjectionPosition, allowed: tuple[InjectionPosition, ...]) -> Choice:
    """Where an injecting setting's text rides: one of the places a
    frontend offers for it, `default` until the story says otherwise."""
    return Choice("position", label="Depth", choices=allowed, default=default)


# ---------- the settings ----------


class StorySetting:
    """One switch of a story, declared by its class; an instance is how
    one story has it — from the row it stored, or off, its values as a
    story that says nothing has them, where it stored none. Every
    setting answers the same questions, so a frontend draws them alike:
    its switch, and the values its class declares (`values`), each as it
    stands (`value`)."""

    name: ClassVar[str] = ""  # what a story stores it under: a rename orphans stored settings
    label: ClassVar[str] = ""
    tool: ClassVar[type[Tool] | None] = None  # the tool it switches, if one
    # The values it takes beside its switch; none here.
    values: ClassVar[tuple[Value, ...]] = ()
    # What a write of its switch is refused with, where it has none of
    # its own; "" where it has one.
    switch_refusal: ClassVar[str] = ""

    # Its switch as it stands; the class's own value, a story's that says
    # nothing.
    enabled: bool = False

    def __init__(self, from_db: StorySettingDB | None = None) -> None:
        words = from_db.values if from_db is not None else {}
        self._held = {value.name: value.read(words.get(value.name)) for value in self.values}
        switched_on = from_db.enabled if from_db is not None else type(self).enabled
        self.enabled = self._enabled_of(self._held, switched_on)

    def value(self, name: str) -> Any:
        """The value it stores under `name`, as it stands. KeyError for
        one it does not take."""
        return self._held[name]

    def to_db(
        self, *, enabled: bool | None = None, values: Mapping[str, object] | None = None
    ) -> StorySettingDB:
        """The row to store: the switch as it will stand, and the values
        given, each as the column holds it — one not given is not in the
        row, and stays as the story has it. Raises Invalid for what the
        setting does not take — a switch it has not, a choice off its
        list — and, for a caller's mistake, KeyError for a value it does
        not declare and TypeError for one of the wrong shape. The shared
        reminder is `set_shared_reminder`'s."""
        if enabled is not None and self.switch_refusal:
            raise Invalid(self.switch_refusal.format(label=self.label))
        after = dict(self._held)
        row: dict[str, object] = {}
        for name, given in (values or {}).items():
            declared = next((value for value in self.values if value.name == name), None)
            if declared is None:
                raise KeyError(name)
            after[name] = declared.write(given, self.label, after[name])
            row[name] = declared.stored(after[name])
        switched_on = self.enabled if enabled is None else enabled
        return StorySettingDB(self.name, enabled=self._enabled_of(after, switched_on), values=row)

    def validate(self, app: App, values: Mapping[str, object]) -> Mapping[str, object]:
        """The values a write gives, held to what the app has where one
        names something of it — as given here."""
        return values

    def on_save(self, app: App, values: Mapping[str, object]) -> None:
        """What a write of `values`, landed, changes beside the story —
        nothing here."""
        return None

    def standing(self) -> str:
        """Where the setting stands, in words — the confirmation a write
        answers with, read off the setting once the write has landed."""
        return f"{self.label}: on." if self.enabled else f"{self.label}: off."

    def _enabled_of(self, values: Mapping[str, Any], switched_on: bool) -> bool:
        """Whether it is on, its values being `values` and its switch as
        stored or asked for (`switched_on`): the switch — a setting with
        none of its own says what its values come to."""
        return switched_on


class InjectingSetting(StorySetting):
    """A setting that injects a text: where it rides is the story's to
    say, within the closed list a frontend offers — its `position`,
    which every subclass declares among its `values` (`_position`); a
    stored position off the list reads as the default.
    `injection_label` names the TEXT it injects, where `label` names the
    switch: the thing placed on a depth ruler, listed by `/context` —
    lowercase, as the backend states a name; a frontend capitalises
    where its medium wants."""

    injection_label: ClassVar[str] = ""
    # The prompts.toml key of the PROMPT it injects, otaku's text edited
    # in place (`story.prompts.services`); None where the text is the
    # reader's own, a reminder's.
    prompt_name: ClassVar[str | None] = None

    @property
    def injection_position(self) -> InjectionPosition:
        """Where its text rides, as the story has it."""
        position: InjectionPosition = self.value("position")
        return position

    @property
    def injection(self) -> Injection | None:
        """What it sends; None while off, or with nothing to send. In chat
        the text is enclosed out of character — it rides a message of the
        reader's, where bare text would read as the reader's line, and
        every text otaku injects into the chat is out of character; the
        system message takes it bare."""
        body = self._injection_text().strip() if self.enabled else ""
        if not body:
            return None
        system = self.injection_position.depth is None
        text = body if system else render(OOC_FRAME, body=body)
        return Injection(self.name, text, self.injection_position)

    def standing(self) -> str:
        if not self.enabled:
            return f"{self.label}: off."
        depth = self.injection_position.depth
        if depth is None:
            return f"{self.label}: on, in the system message."
        # before which of the reader's messages, counted from the end
        if depth == 1:
            return f"{self.label}: on, before your latest message."
        if depth == 2:
            return f"{self.label}: on, before your previous message."
        suffix = "rd" if depth == 3 else "th"
        return f"{self.label}: on, before your {depth}{suffix}-last message."

    def _injection_text(self) -> str:
        """The text it injects, bare — the subclass's; `injection` frames it."""
        raise NotImplementedError


class ToolSetting(InjectingSetting):
    """A tool's switch: while on, the model may use the tool, and its
    prompt rides where the story put it — enclosed out of character in
    chat, bare in the system message. The name it is stored under, what
    it injects as named and the prompt's key are its tool's (`Tool.name`,
    `Tool.label`, `Tool.prompt_name`); the prompt's text is read off the
    prompts as they stand."""

    tool: ClassVar[type[Tool]] = Tool  # narrowed: a tool's switch always has one
    prompt_name: ClassVar[str] = ""  # narrowed: a tool's switch always sends one
    # Five of the reader's messages back: just before the newest, a small
    # model took a tool's instruction for the task and wrote the call
    # alone, or nothing.
    values: ClassVar[tuple[Value, ...]] = (_position(InjectionPosition(5), _TOOL_POSITIONS),)

    prompt: str

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        cls.name = cls.tool.name
        cls.injection_label = cls.tool.label.lower()
        cls.prompt_name = cls.tool.prompt_name

    def __init__(self, from_db: StorySettingDB | None, prompts: Prompts) -> None:
        super().__init__(from_db)
        self.prompt = getattr(prompts, self.prompt_name)

    def _injection_text(self) -> str:
        return self.prompt


class StorySettingQuestions(ToolSetting):
    label = "Allow questions"
    tool = ToolQuestion


class StorySettingNotes(ToolSetting):
    """The notes tool's switch, and a second one: whether the reader sees
    the notes the model writes. What the model gets is the same either way."""

    label = "Allow assistant notes"
    tool = ToolNote
    values = (Flag("display_notes", label="Display notes", default=True), *ToolSetting.values)

    @property
    def display_notes(self) -> bool:
        """Whether the reader is shown the notes."""
        shown: bool = self.value("display_notes")
        return shown


class StorySettingSystemInfo(ToolSetting):
    """The system info tool's switch: the model may ask the time, the
    sky and which model it is — otaku runs it."""

    label = "Allow system info"
    tool = ToolSystemInfo


class StorySettingWebSearch(ToolSetting):
    """The web search tool's switch: the model may look something up —
    otaku runs it, through the engine the web search key chose."""

    label = "Allow web search"
    tool = ToolWebSearch


class StorySettingReminder(InjectingSetting):
    """The story's own reminder: the row's, enclosed out of character —
    it rides a message of the reader's, where bare text would read as
    the reader's line, and a reminder is meta by nature."""

    name = "story_reminder"
    label = "Set story reminder"
    injection_label = "story reminder"
    # Deeper than a tool's prompt — before the reader's previous message: a
    # reminder is to be kept in mind, not obeyed at once.
    values = (
        Text("reminder_text", label="Reminder text"),
        _position(InjectionPosition(2), _REMINDER_POSITIONS),
    )

    @property
    def reminder_text(self) -> str:
        """The reminder, as the story has it."""
        text: str = self.value("reminder_text")
        return text

    def _injection_text(self) -> str:
        return self.reminder_text


class StorySettingSharedReminder(InjectingSetting):
    """The reminder stories share: a story switches it on or off and has
    no say in its words, kept once in the store's `settings` and enclosed
    out of character as the story's own is."""

    name = "shared_reminder"
    label = "Use shared reminder"
    injection_label = "shared reminder"
    values = (_position(InjectionPosition(2), _REMINDER_POSITIONS),)

    shared_reminder_text: str  # not the story's own: no value of this setting's

    def __init__(self, from_db: StorySettingDB | None, shared_reminder_text: str) -> None:
        super().__init__(from_db)
        self.shared_reminder_text = shared_reminder_text

    def _injection_text(self) -> str:
        return self.shared_reminder_text


class StorySettingEmulateTextCompletion(InjectingSetting):
    """The canvas over the chat wire told to behave as a text completion:
    the prompt (prompts.toml's `emulate_text_completion_prompt`) that
    makes an instruct model continue the one text where it ends rather
    than answer it. Off until a story switches it on, as every switch
    is, and gated by the layout and the wire: it injects where the story
    is one text over the chat wire — the canvas, and a novel on a model
    that cannot complete text, played as the canvas — the novel's model
    on the text wire continuing by nature; off that, the switch stands
    and sends nothing."""

    name = "emulate_text_completion"
    label = "Emulate text completion"
    injection_label = "text completion emulation"
    prompt_name: ClassVar[str] = "emulate_text_completion_prompt"
    # The system message: a standing instruction, not a reminder.
    values = (_position(InjectionPosition(), _TOOL_POSITIONS),)

    prompt: str

    def __init__(
        self,
        from_db: StorySettingDB | None,
        prompts: Prompts,
        *,
        layout: Layout,
        completion_type: CompletionType,
    ) -> None:
        super().__init__(from_db)
        self.prompt = getattr(prompts, self.prompt_name)
        self._applies = layout.mode is StoryMode.STORY and completion_type is CompletionType.CHAT

    @property
    def injection(self) -> Injection | None:
        return super().injection if self._applies else None

    def _injection_text(self) -> str:
        return self.prompt


class StorySettingLayout(StorySetting):
    """The layout the story is read in, and written — a value, not a
    switch: a story is always laid out one way, MANUSCRIPT until it says
    otherwise (`Layout`), and each frontend draws its look in its
    own medium (the page's `shell.js`, the terminal's flow for the
    canvas). Off the Tools tabs: no caption there names it."""

    name = "layout"
    label = "Layout"
    default_layout: ClassVar[Layout] = Layout.MANUSCRIPT
    values = (Choice("layout", label="Layout", choices=tuple(Layout), default=default_layout),)
    switch_refusal = "{label} has no switch: a story is always read in one."

    @property
    def layout(self) -> Layout:
        """The layout, as the story has it."""
        layout: Layout = self.value("layout")
        return layout

    def standing(self) -> str:
        # a caption, not a sentence: the switches' confirmations end in a
        # full stop, this one does not
        return f"{self.label}: {self.layout.value}"

    def _enabled_of(self, values: Mapping[str, Any], switched_on: bool) -> bool:
        return True  # always in force: there is no reading in no layout


class StorySettingExtractor(StorySetting):
    """Whether the extractor agent keeps the story's lore as it is played,
    on until the story says otherwise: an automatic pass needs it on, as
    it needs `[lore_extraction].enabled`; a forced one runs whatever it
    says (`backend.story.agents`)."""

    name = "extractor"
    label = "Extractor agent"
    enabled = True


class StorySettingWarmUp(StorySetting):
    """Whether the warm-up agent prefills the KV cache for the story's next
    turn, on until the story says otherwise: off, nothing warms it up
    (`backend.story.agents`)."""

    name = "warm_up"
    label = "Warm-up agent"
    enabled = True


class StorySettingSupervisor(StorySetting):
    """Whether the supervisor tracks the story's state after each reply,
    on until the story says otherwise; the model it asks, the story's own
    (`model`, a spec, "" for the one that wrote the reply), which has it
    read the story's last messages (`backend.story.agents`); the author's
    items for the two trackers, parted by commas or lines (`world_trackers`,
    `character_trackers`, "" for none); and a flag for every other
    section of the state it may follow, all in one value (`sections`,
    `agents.supervisor.state.sections`), every one on until the story
    says otherwise — the lists and the flags named by their sections'
    titles (`section_title`)."""

    name = "supervisor"
    label = "Supervisor agent"
    enabled = True
    values = (
        Text("model", label="Model"),
        Text("world_trackers", label=section_title("world")),
        Text("character_trackers", label=section_title("characters")),
        Flags(
            "sections",
            label="Sections",
            choices=tuple(
                Flag(section, label=section_title(section), default=True) for section in sections()
            ),
        ),
    )

    @property
    def model(self) -> ModelRef | None:
        """The model the story has the supervisor ask; None for the one
        that wrote the reply."""
        return ModelRef.parse(self.value("model"))

    @property
    def config(self) -> StoryStateConfig:
        """What of the story's state the supervisor follows: every section
        it switches on or off, and whether it is on, and the author's
        items for the two trackers."""
        return StoryStateConfig(
            sections=self.value("sections"),
            world_trackers=self._items(self.value("world_trackers")),
            character_trackers=self._items(self.value("character_trackers")),
        )

    def injection(self, store: Store, template: str, chain: Sequence[Message]) -> Injection | None:
        """The state the supervisor tracked, as a request over `chain`
        carries it: before the reader's newest line, at depth 1 — the state
        of the reply that line answers where it has one, else of the reply
        before, up to `_MAX_STATE_LOOK_BACK` replies; none where none of
        them has one. Only
        while the story has a supervisor, and only what of the record rides
        the request (`scope_prompt`) — as it is (`state`), and listed as
        the scene's facts, the world's and each character's (`facts_of`): none where
        nothing does, and an empty `template` sends nothing."""
        if not self.enabled:
            return None
        config = self.config
        lines = [at for at, row in enumerate(chain) if row.role == "user"]
        for at in reversed(lines[-_MAX_STATE_LOOK_BACK:]):
            state = store.states.get(chain[at - 1].id) if at else None
            if state is not None:
                told = scope_prompt(apply_overrides(state.record, state.overrides), config)
                if not told:
                    return None
                facts = facts_of(told)
                text = render(
                    template,
                    state=told,
                    tracked=config.tracked,
                    scene_facts=facts.scene,
                    world_facts=facts.world,
                    character_facts=facts.characters,
                )
                return Injection(self.label, text, InjectionPosition(1))
        return None

    def validate(self, app: App, values: Mapping[str, object]) -> Mapping[str, object]:
        """A model written as its provider lists it (`_validate_model`).
        Raises Invalid as the check does."""
        return _validate_model(app, values, name="model")

    @staticmethod
    def _items(text: str) -> list[str]:
        """The author's items in a tracker's text, parted by commas or line
        breaks: each trimmed, an empty one and a second mention of one left
        out."""
        items = (item.strip() for item in _ITEM_BREAK.split(text))
        return list(dict.fromkeys(item for item in items if item))


class StorySettingIllustrator(StorySetting):
    """Whether the illustrator draws the story when the reader asks, on
    until the story says otherwise; the prompt generator model
    (`prompt_model`, a spec, "" for the one that wrote the reply) — the story's own has it
    read the story's last messages, as the supervisor's does; what it draws
    with (`drawing_model`, a provider's drawing model as a spec, "" for the
    one kept for every story that names none, the illustration role's — which a
    choice here becomes too); the shape a picture is drawn in where its
    message has none yet (`aspect`, wide until the story says otherwise);
    the prompt part common to every picture in the story (`prompt_addon`)
    and what every picture is drawn without (`negative_prompt`)."""

    name = "illustrator"
    label = "Illustrator agent"
    enabled = True
    values = (
        Text("prompt_model", label="Model"),
        Text("drawing_model", label="Drawing model"),
        Choice(
            "aspect",
            label="Shape",
            choices=tuple(DrawingAspect),
            default=DrawingAspect.LANDSCAPE,
        ),
        Text("prompt_addon", label="Prompt add-on"),
        Text("negative_prompt", label="Negative prompt"),
    )

    @property
    def prompt_model(self) -> ModelRef | None:
        """The prompt generator model; None for the one that wrote the
        reply."""
        return ModelRef.parse(self.value("prompt_model"))

    @property
    def drawing_model(self) -> str:
        """The spec of what the story's pictures are drawn with; "" for the
        one kept for every story that names none."""
        return str(self.value("drawing_model")).strip()

    @property
    def aspect(self) -> DrawingAspect:
        """The shape a picture is drawn in where its message has none yet."""
        found = self.value("aspect")
        return found if isinstance(found, DrawingAspect) else DrawingAspect.LANDSCAPE

    @property
    def prompt_addon(self) -> str:
        """The prompt part common to every picture in the story."""
        return str(self.value("prompt_addon")).strip()

    @property
    def negative_prompt(self) -> str:
        """What every picture is drawn without, where its engine takes a
        negative prompt."""
        return str(self.value("negative_prompt")).strip()

    def validate(self, app: App, values: Mapping[str, object]) -> Mapping[str, object]:
        """A prompt model and a drawing model, each written as its provider
        lists it — the one as an agent's model is (`_validate_model`), the
        other a drawing model of a provider configured
        (`_validate_drawing_model`). Raises Invalid as the checks do."""
        return _validate_model(app, _validate_drawing_model(app, values), name="prompt_model")

    def on_save(self, app: App, values: Mapping[str, object]) -> None:
        """A drawing model chosen becomes the one kept for every story that
        names none, the illustration role's: the last chosen — best-effort, never
        failing the write it rides."""
        chosen = values.get("drawing_model")
        if isinstance(chosen, str) and chosen:
            models = {**app._state_config().models, ModelRole.ILLUSTRATION: chosen}
            app._update_state_config(models=models, best_effort=True)


class StorySettings:
    """Every setting of one story as it stands — the rows it stored laid
    over the defaults, a row this build does not know passed over — and
    what the switched-on ones inject. Reads the prompts file and the
    shared reminder itself, so a caller hands over only what it holds:
    `can_complete_text`, the model's, which with the layout decides the
    wire the emulation setting is gated on."""

    def __init__(
        self,
        from_db: Sequence[StorySettingDB],
        store: Store,
        prompts_file: Path,
        *,
        can_complete_text: bool,
    ) -> None:
        prompts, _ = load_prompts(prompts_file)  # its warnings are the launch's to show
        by_name = {row.name: row for row in from_db}
        layout = StorySettingLayout(by_name.get(StorySettingLayout.name))
        # In the order they are sent where they share a place: the shared
        # reminder, the story's, then the tools, then the emulation. A
        # frontend draws them in its own order (its caption table), never
        # this one.
        settings: list[StorySetting] = [
            StorySettingSharedReminder(
                by_name.get(StorySettingSharedReminder.name),
                store.settings.get_shared_reminder(),
            ),
            StorySettingReminder(by_name.get(StorySettingReminder.name)),
            StorySettingNotes(by_name.get(StorySettingNotes.name), prompts),
            StorySettingQuestions(by_name.get(StorySettingQuestions.name), prompts),
            StorySettingSystemInfo(by_name.get(StorySettingSystemInfo.name), prompts),
            StorySettingWebSearch(by_name.get(StorySettingWebSearch.name), prompts),
            StorySettingEmulateTextCompletion(
                by_name.get(StorySettingEmulateTextCompletion.name),
                prompts,
                layout=layout.layout,
                completion_type=layout.layout.completion_type(can_complete_text),
            ),
            layout,
            StorySettingExtractor(by_name.get(StorySettingExtractor.name)),
            StorySettingSupervisor(by_name.get(StorySettingSupervisor.name)),
            StorySettingWarmUp(by_name.get(StorySettingWarmUp.name)),
            StorySettingIllustrator(by_name.get(StorySettingIllustrator.name)),
        ]
        self._by_name = {setting.name: setting for setting in settings}

    def __iter__(self) -> Iterator[StorySetting]:
        return iter(self._by_name.values())

    def get(self, name: str) -> StorySetting | None:
        """The setting stored under `name`; None when this build has none."""
        return self._by_name.get(name)

    @property
    def layout(self) -> Layout:
        """The layout the story is read in — the setting's, the default
        until the story says otherwise (`StorySettingLayout`)."""
        setting = self._by_name[StorySettingLayout.name]
        assert isinstance(setting, StorySettingLayout)  # every story has one
        return setting.layout

    @property
    def extractor(self) -> StorySettingExtractor:
        """Whether the story's lore is extracted as it is played — the
        setting's (`StorySettingExtractor`)."""
        setting = self._by_name[StorySettingExtractor.name]
        assert isinstance(setting, StorySettingExtractor)  # every story has one
        return setting

    @property
    def warm_up(self) -> StorySettingWarmUp:
        """Whether the story's next turn is warmed up — the setting's
        (`StorySettingWarmUp`)."""
        setting = self._by_name[StorySettingWarmUp.name]
        assert isinstance(setting, StorySettingWarmUp)  # every story has one
        return setting

    @property
    def supervisor(self) -> StorySettingSupervisor:
        """What the supervisor reads of the story, and what of its state it
        follows — the setting's (`StorySettingSupervisor`)."""
        setting = self._by_name[StorySettingSupervisor.name]
        assert isinstance(setting, StorySettingSupervisor)  # every story has one
        return setting

    @property
    def illustrator(self) -> StorySettingIllustrator:
        """What the illustrator draws with, and asks — the setting's
        (`StorySettingIllustrator`)."""
        setting = self._by_name[StorySettingIllustrator.name]
        assert isinstance(setting, StorySettingIllustrator)  # every story has one
        return setting

    @property
    def tool_set(self) -> ToolSet:
        """The story's tools that are on — how their calls go on the wire:
        such a call is sent as written, and every other leaves (a tool
        switched off, or one this build no longer has)."""
        tools = [setting for setting in self if isinstance(setting, ToolSetting)]
        return ToolSet(on=frozenset(setting.tool.tag for setting in tools if setting.enabled))

    @property
    def shown_tools(self) -> frozenset[str]:
        """The tools whose calls a reader is shown, by their tags
        (`Tool.tag`): a question while its tool is on —
        off, a tool does not exist for the model, and the reader sees what
        the model reads — and the notes while theirs is on with its
        display switch."""
        shown: set[str] = set()
        for setting in self:
            tool = setting.tool
            if tool is None or not setting.enabled:
                continue
            displayed = isinstance(setting, StorySettingNotes) and setting.display_notes
            if isinstance(setting, StorySettingQuestions) or displayed:
                shown.add(tool.tag)
        return frozenset(shown)

    @property
    def injections(self) -> tuple[Injection, ...]:
        """What the switched-on settings send, in the order above."""
        return tuple(
            injection
            for setting in self
            if isinstance(setting, InjectingSetting)
            and (injection := setting.injection) is not None
        )


def _validate_model(app: App, values: Mapping[str, object], *, name: str) -> Mapping[str, object]:
    """An agent's model, the value `name`, written as its provider lists
    it, held to what a pin is (`listed_model`): a chat model of a provider
    configured — the writing model none, the agent asking it anyway, as
    extraction's pin is (`settings.state.save`). Raises Invalid for a spec
    half written, and as the check does."""
    given = values.get(name)
    if not isinstance(given, str) or not given.strip():
        return values
    model = ModelRef.parse(given.strip())
    if model is None:
        raise Invalid(f"{given.strip()} is not a model: name it as provider/model.")
    checked = listed_model(app, model.provider, model.name, ModelKind.COMPLETION)
    writing = app._model(ModelRole.WRITING)
    is_writing = writing is not None and writing.spec == checked.spec
    return {**values, name: "" if is_writing else checked.spec}


def _validate_drawing_model(app: App, values: Mapping[str, object]) -> Mapping[str, object]:
    """A story's drawing model, written as its provider lists it, held to
    what the illustration role's pin is (`listed_model`): a drawing model of a
    provider configured; "" for the one kept for every story that names
    none. Raises Invalid for a spec half written, and as the check does."""
    given = values.get("drawing_model")
    if not isinstance(given, str) or not given.strip():
        return values
    model = ModelRef.parse(given.strip())
    if model is None:
        raise Invalid(f"{given.strip()} is not a model: name it as provider/model.")
    checked = listed_model(app, model.provider, model.name, ModelKind.DRAWING)
    return {**values, "drawing_model": checked.spec}


# ---------- a layout on the model in use ----------


def wire_template(facts: ModelFacts, layout: Layout) -> templates.TextTemplate | None:
    """The template a story read in `layout` is rendered in on the model
    in use — over the text wire, its one text; None over the chat wire.
    The one choice, so the turn and its preview send alike."""
    is_text = layout.completion_type(facts.can_complete_text) is CompletionType.TEXT
    return facts.text_template if is_text else None


def can_attach(facts: ModelFacts, layout: Layout) -> bool:
    """Whether a picture may ride the next request of a story read in
    `layout` on the model in use (`app.models.services.can_attach`)."""
    wire = layout.completion_type(facts.can_complete_text)
    return domain_models.can_attach(vision=facts.vision, completion_type=wire)


def is_on_cloud(app: App, story_id: int, facts: ModelFacts) -> bool:
    """Whether what is typed in a story leaves this machine: a role's model
    is on a hosted catalog (`ModelFacts.on_cloud`), or the story's
    supervisor, while on, asks a model of its own there. Off the cache,
    nothing asked of an engine."""
    if facts.on_cloud:
        return True
    supervisor = settings_of(app, story_id).supervisor
    model = supervisor.model
    if not supervisor.enabled or model is None:
        return False
    client = app._client(model)
    return client is not None and client.locality_of(model.name) is Locality.REMOTE


# ---------- a story's settings, operated ----------


def settings_of(app: App, story_id: int) -> StorySettings:
    """A story's settings as they stand, read off the store, on the model
    in use."""
    return StorySettings(
        app._store.stories.get_settings(story_id),
        app._store,
        app._paths.prompts_file,
        can_complete_text=app._model_facts().can_complete_text,
    )


def list_settings(app: App, story_id: int) -> StorySettings:
    """A story's settings as they stand. Raises NotFound for a story
    that is not there."""
    if not app._store.stories.exists(story_id):
        raise NotFound(NO_SUCH_STORY)
    return settings_of(app, story_id)


def get_setting(app: App, story_id: int, name: str) -> StorySetting:
    """One setting of a story as it stands. Raises NotFound for a story
    or a setting that is not there."""
    held = list_settings(app, story_id)
    found = held.get(name)
    if found is None:
        known = ", ".join(each.name for each in held)
        raise NotFound(f"Unknown setting {name!r}. Settings: {known}.")
    return found


def update_setting(
    app: App,
    story_id: int,
    name: str,
    *,
    enabled: bool | None = None,
    values: Mapping[str, object] | None = None,
) -> str:
    """Change one setting of a story — its switch, any of its values by
    name, each an option or a plain value as a frontend holds it; what
    is not given stays. Answers the setting's own confirmation
    (`StorySetting.standing`). Raises NotFound for a story or a setting
    that is not there, and what a write is held to (`StorySetting.validate`,
    `to_db`): Invalid for what the setting does not take, NotFound for
    what it names that the app has not, KeyError for a value it does not
    declare, TypeError for one of the wrong shape."""
    # Imported here, not above: the orchestrator reads the settings.
    from otaku.backend.story.agents.orchestrator import AgentOrchestrator

    found = get_setting(app, story_id, name)
    validated = found.validate(app, values or {})
    app._store.stories.set_setting(story_id, found.to_db(enabled=enabled, values=validated))
    found.on_save(app, validated)
    AgentOrchestrator(app).on_request_changed(f"the {name} setting changed", story_id=story_id)
    return get_setting(app, story_id, name).standing()
