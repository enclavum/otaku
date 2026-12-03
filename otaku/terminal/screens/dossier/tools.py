"""The Agents & Tools tab: the story's settings, one row each — a
checkbox and the name; Space checks and unchecks it — the agents first,
then the reminders, then the tools, with the setting's fields in the
panel beside: the notes' display, the supervisor's two lists of items
(the sections it follows named in its caption, its model the picker's
to set), a reminder's text, a setting's instructions (its prompt), the
web search key, and last where its text rides. Every change is written
at once, through the door."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from prompt_toolkit.formatted_text import StyleAndTextTuples

from otaku.terminal.api import (
    UNCHANGED,
    Api,
    InjectionPosition,
    ModelRole,
    Refused,
    StorySetting,
    StorySettingValue,
)
from otaku.terminal.api import app as api_app
from otaku.terminal.api import prompts as api_prompts
from otaku.terminal.screens.base import (
    wrap_text,
)
from otaku.terminal.screens.dossier.base import DossierBase

ToolFieldKind = Literal["display", "reminder", "text", "prompt", "key", "position"]

# The kinds that are a text to edit: a reminder or a list of items where
# it is read, a prompt over the whole panel, the web search key typed
# over its standing.
TEXT_KINDS: frozenset[ToolFieldKind] = frozenset({"reminder", "text", "prompt", "key"})

# The kinds a text is read and edited in place in the panel: the panel
# keeps one editor, at the text the cursor is on (`ToolsTab._tool_parts`).
_IN_PLACE: frozenset[ToolFieldKind] = frozenset({"reminder", "text", "key"})


@dataclass(frozen=True)
class _ToolField:
    """One field of a setting, as the panel walks them: the notes'
    display, a reminder's text, a list of items, a setting's instructions
    (its prompt), the web search key, where its text rides. `text` is the
    field as read, and `value` the name a list of items is written under;
    a reminder and a list edit in place, the key is typed in place over
    where it stands (never shown), the instructions open the prompt over
    the whole panel — the rest toggle or choose."""

    kind: ToolFieldKind
    label: str
    text: str
    value: str = ""


# What each story setting does, in the order the tab draws them. A
# caption is the frontend's own: the backend names the setting and says
# where it stands, and this says what switching it does — the page keeps
# the same table (`web/static/js/screens/tools.js`). A setting without a caption
# is not drawn: nothing here could say what it is for.
_ABOUT: dict[str, str] = {
    "extractor": (
        "Reads the story and creates two-level summaries — per scene and rollup. Finds "
        "story characters and writes their first-view journals per scene."
    ),
    "supervisor": (
        "Follows the story's state after each reply and tracks, by default, {sections}. "
        "In addition, you can track your own things:"
    ),
    "warm_up": (
        "Speeds up the model's next reply by refreshing its cache when it goes stale. "
        "Local models only.\n"
        "\n"
        "It runs:\n"
        "- after the extractor agent finishes;\n"
        "- after a reply, when the next request is going to replace older messages with more "
        "scene summaries."
    ),
    "story_reminder": "Injected into this story with every reply.",
    "shared_reminder": "Injected into the story with every reply, common across stories.",
    "questions": (
        "The narrator may ask you something directly and wait for an answer before going on."
    ),
    "web_search": "The narrator may look something up on the internet.",
    "system_info": "The narrator may ask for local system facts.",
    "notes": (
        "The narrator may keep a short note to itself between turns, never played into the story."
    ),
    "emulate_text_completion": (
        "Only in the story mode. The narrator is told to continue the text from where it "
        "ends, as a text completion would, instead of answering it."
    ),
}

# What an agent does, over its caption: the first line of its own
# docstring (`agents.extractor`, `agents.supervisor`, `agents.warmup`),
# "the agent" for its name, which the title above gives.
_INTRO: dict[str, str] = {
    "extractor": "The agent distils lore into memory.",
    "supervisor": "The agent tracks the story's state.",
    "warm_up": "The agent prefills the KV cache for the next user turn.",
}

# A caption's bold opening, where it has one: the words the caption
# starts with, drawn bold.
_LEAD: dict[str, str] = {"emulate_text_completion": "Only in the story mode."}

# The settings that open a group: the list draws a blank row before
# each, after the first row — the agents, then the reminders, then the
# tools, then the canvas's own.
_OPENS_GROUP = frozenset({"questions", "story_reminder", "emulate_text_completion"})


# The texts the panel edits beside a reminder's: lists of items parted by
# commas — the supervisor's two trackers — each with the example that
# stands in for it while it is empty.
_LISTS = {
    "world_trackers": "e.g. the weather, who holds the key",
    "character_trackers": "e.g. health, mood",
}

# The one setting whose text is not the story's: every story is sent the
# same reminder, read and written through its own operations.
SHARED_REMINDER = "shared_reminder"

# The one setting with a key under it: the web search key, every
# story's, read and written through its own operations.
_WEB_SEARCH = "web_search"

# A checkbox, as a row draws it.
_CHECKED, _UNCHECKED = "[x]", "[ ]"


class ToolsTab(DossierBase):
    """The settings, their panel, and its writes."""

    def _reload_settings(self) -> None:
        """The story's settings again — after every write, since the
        backend lays what was stored over the defaults — and with them
        the shared reminder's text and each injection setting's prompt,
        read once here rather than per redraw."""
        held = self.api.stories.settings.list(self.story_id)
        by_name = {setting.name: setting for setting in held}
        self.settings = [setting for name in _ABOUT if (setting := by_name.get(name)) is not None]
        self.shared_text = self.api.shared_reminder.get().text
        self.web_search = self.api.integrations.web_search.get()
        self.prompts = {
            setting.name: api_prompts.read_prompt(self.api, setting)
            for setting in self.settings
            if setting.prompt_name is not None
        }
        self.shown_tools = self.api.stories.get(self.story_id).shown_tools
        self.agent_models = _agent_models(self.api, by_name)

    def _tool_fields(self, setting: StorySetting) -> list[_ToolField]:
        """A setting's fields as the panel walks them: the notes' display,
        for the one with something to display; the supervisor's lists of
        items; the reminder's text, for the story's own and the shared one;
        the instructions of one that sends a prompt, a row that opens it;
        and last, for one that injects, where its text rides — each reading
        as the setting stands now, a value under the label the backend gives
        it. The panel's own fields read lowercase, as its instructions and
        key do; a list keeps its title as it comes."""
        rows: list[_ToolField] = []
        values = _values(setting)
        if "display_notes" in values:
            display = values["display_notes"]
            rows.append(_ToolField("display", display.label.lower(), _checkbox(display.value)))
        # the supervisor's lists of items — the sections it follows are
        # named in its caption, its model is the picker's to set (`s` there)
        rows += [
            _ToolField("text", held.label, held.value, held.name)
            for held in setting.values
            if held.name in _LISTS
        ]
        if setting.name == SHARED_REMINDER:
            rows.append(_ToolField("reminder", "shared text", self.shared_text))
        elif "reminder_text" in values:
            reminder = values["reminder_text"]
            rows.append(_ToolField("reminder", reminder.label.lower(), reminder.value))
        if setting.name in self.prompts:
            rows.append(_ToolField("prompt", "instructions", self.prompts[setting.name]))
        if setting.name == _WEB_SEARCH:
            rows.append(_ToolField("key", "web search key", self._key_text()))
        if "position" in values:
            position = values["position"]
            rows.append(_ToolField("position", position.label.lower(), position.value.text))
        return rows

    def _places(self) -> tuple[InjectionPosition, ...]:
        """The places the text of the setting under the cursor may ride,
        as its depth offers them; none where it rides nowhere."""
        position = _values(self.settings[self.cursor]).get("position")
        return position.choices if position is not None else ()

    def _key_text(self) -> str:
        """Where the web search key stands, as its field reads — never
        the key."""
        return "(key set)" if self.web_search.has_key else "(none)"

    def _tool_field(self) -> _ToolField | None:
        """The field the panel's cursor is on; None off the tab or with
        nothing to walk."""
        if self.tab != "tools" or not self.settings:
            return None
        rows = self._tool_fields(self.settings[self.cursor])
        return rows[min(self.field, len(rows) - 1)] if rows else None

    def _tool_rows(self) -> StyleAndTextTuples:
        """One row per setting: its checkbox and its name, a blank row
        before each group after the first (`_gaps`). The band stays on
        the list's row while the cursor is in the panel, dimmed so the
        panel reads as the place the cursor went."""
        out: StyleAndTextTuples = []
        if not self.settings:
            out.append(("class:muted", "  (no settings in this build)"))
            return out
        gaps = self._gaps()
        for row_i, setting in enumerate(self.settings):
            if row_i in gaps:
                out.append(("", "\n"))
            row = f"{_checkbox(setting.enabled)} {setting.label}"
            self._emit_row(out, row_i == self.cursor, row, dim=self.in_panel)
        return out

    def _gaps(self) -> frozenset[int]:
        """The rows of the tools list a blank row is drawn before: each
        setting that opens a group (`_OPENS_GROUP`), the first row aside."""
        return frozenset(i for i, s in enumerate(self.settings) if i and s.name in _OPENS_GROUP)

    def _tool_parts(self) -> tuple[list[_ToolField], list[_ToolField], _ToolField | None]:
        """The setting's fields around the text the panel's one editor
        stands at — the one under the cursor, else the first: a
        reminder's, a list of items, or the web search key's standing —
        those above it, those below, and the text itself; None for a
        setting with none, whose fields are all above. Any other text is
        read where it stands, among the fields."""
        fields = self._tool_fields(self.settings[self.cursor]) if self.settings else []
        texts = [f for f in fields if f.kind in _IN_PLACE]
        if not texts:
            return fields, [], None
        focused = self._tool_field() if self.in_panel else None
        text = focused if focused in texts else texts[0]
        at = fields.index(text)
        return fields[:at], fields[at + 1 :], text

    def _tool_focused(self, f: _ToolField) -> bool:
        return self.in_panel and self._tool_field() == f

    def _tool_lines(self, f: _ToolField) -> list[tuple[str, str]]:
        """One field as lines at the margin — a checkbox and its label,
        the depth and its place, a text's label, the instructions' name
        alone — banded while the panel's
        cursor is on it. The depth with its dropdown open is its label
        over the closed list of places, the one under the cursor banded:
        the list opens where the field is, and nothing else moves. No
        trailing newline: the three windows join their lines themselves,
        and a trailing one would render as a blank row between two."""
        style = "class:row.selected" if self._tool_focused(f) else "class:preview.body"
        if f.kind == "display":
            return [(style, f"{f.text} {f.label}")]
        if f.kind == "prompt":
            return [(style, f"[ {f.label} ]")]  # a row to press: its text is shown only to edit
        if f.kind == "text":
            return [(style, f"{f.label} (comma-separated):")]  # a list of items
        if f.kind != "position":
            return [(style, f"{f.label}:")]
        if not self.choosing:
            return [(style, f"{f.label}: {f.text}")]
        return [
            ("class:preview.body", f"{f.label}:"),
            *(
                (
                    "class:row.selected" if i == self.choice else "class:preview.body",
                    f"  {p.text}",
                )
                for i, p in enumerate(self._places())
            ),
        ]

    def _tool_above(self) -> StyleAndTextTuples:
        """What the panel opens with: the setting's caption, then every
        field above its text and the text's label, one blank line
        between."""
        if not self.settings:
            return [("class:preview.muted", "nothing to preview")]
        setting = self.settings[self.cursor]
        width = max(10, self._preview_inner_width())
        out: StyleAndTextTuples = []
        intro = _INTRO.get(setting.name)
        if intro is not None:
            # the agent's own line under the title's blank row, and a blank
            # line before the caption
            out += [*_caption(intro, "", width), ("class:preview.body", "\n\n")]
        out += _caption(
            _ABOUT[setting.name].replace("{sections}", _tracked(setting)),
            _LEAD.get(setting.name, ""),
            width,
        )
        above, _, text = self._tool_parts()
        for f in above:
            out += [("class:preview.body", "\n\n"), *_joined(self._tool_read(f))]
        if text is not None:
            out += [("class:preview.body", "\n\n"), *_joined(self._tool_lines(text))]
        elif model := self._model_line(setting):
            # no text, so nothing is drawn below: an agent's model ends this
            out += [("class:preview.body", "\n\n"), model]
        return out

    def _tool_text(self) -> StyleAndTextTuples:
        """The reminder's text as read, or the key's standing, where the
        editor opens over it."""
        _, _, text = self._tool_parts()
        if text is None:
            return []
        width = max(10, self._preview_inner_width())
        return _joined(_read_text(text, width))

    def _tool_below(self) -> StyleAndTextTuples:
        """The fields under the text — the depth, last — each after one
        blank line; and an agent's model, after everything else. Drawn
        only under a text (`_tool_has_text`)."""
        _, below, text = self._tool_parts()
        lines: list[tuple[str, str]] = []
        for f in below:
            lines.append(("class:preview.body", ""))
            lines += self._tool_read(f)
        model = self._model_line(self.settings[self.cursor]) if text is not None else None
        if model is not None:
            lines += [("class:preview.body", ""), model]
        return _joined(lines)

    def _model_line(self, setting: StorySetting) -> tuple[str, str] | None:
        """An agent's model, as the panel's last paragraph says it; None
        for a setting that is no agent."""
        if setting.name not in self.agent_models:
            return None
        model = self.agent_models[setting.name] or "uses the writing model"
        return ("class:preview.body", f"Model: {model}")

    def _tool_read(self, f: _ToolField) -> list[tuple[str, str]]:
        """A field among the others: a text other than the editor's is its
        label and its text, read where it stands; any other field, its
        line."""
        if f.kind not in _IN_PLACE:
            return self._tool_lines(f)
        width = max(10, self._preview_inner_width())
        return [*self._tool_lines(f), *_read_text(f, width)]

    def _tool_has_text(self) -> bool:
        return self.tab == "tools" and self._tool_parts()[2] is not None

    def _enter_panel(self) -> None:
        """Into the panel — Enter or Tab on the list: the cursor moves to
        the setting's fields, the list's row stays banded behind it, and
        only Esc brings it back."""
        if self.settings and self._tool_fields(self.settings[self.cursor]):
            self.in_panel = True
            self.field = 0

    def _toggle_checkbox(self) -> None:
        """Space: on the list, the setting's own switch; in the panel, the
        checkbox under the cursor, where there is one."""
        if not self.settings:
            return
        setting = self.settings[self.cursor]
        if not self.in_panel:
            self._switch(setting)
            return
        f = self._tool_field()
        if f is not None and f.kind == "display":
            self._toggle_display(setting)

    def _switch(self, setting: StorySetting) -> None:
        """A setting's checkbox turned over: its switch."""
        self._write_setting(setting, enabled=not setting.enabled)

    def _toggle_display(self, setting: StorySetting) -> None:
        """The notes' display switch, turned over."""
        shown = _values(setting)["display_notes"].value
        self._write_setting(setting, values={"display_notes": not shown})

    def _forget_key(self) -> None:
        """Delete on the web search key's field, outside the editor:
        forget the key — the file and the running app both, the
        models screen's Del. Bare, the field has nothing to forget."""
        f = self._tool_field()
        if f is None or f.kind != "key" or not self.web_search.has_key:
            return
        try:
            self.notice = self.api.integrations.web_search.update(api_key="").notice
        except Refused as e:
            self.notice = str(e)
            return
        self._reload_settings()

    def _move_field(self, delta: int) -> None:
        fields = self._tool_fields(self.settings[self.cursor]) if self.settings else []
        if fields:
            self.field = max(0, min(len(fields) - 1, self.field + delta))

    def _act_on_tool_field(self) -> None:
        """Enter on a field: a checkbox toggles, the depth opens its
        dropdown, a reminder edits in place, the instructions open the
        prompt over the panel."""
        f = self._tool_field()
        if f is None:
            return
        setting = self.settings[self.cursor]
        if f.kind == "display":
            self._toggle_display(setting)
        elif f.kind == "position":
            places = self._places()
            at = _values(setting)["position"].value
            self.choice = places.index(at) if at in places else 0
            self.choosing = True
        else:
            self._start_edit()

    def _choose_place(self, *, confirm: bool) -> None:
        """The dropdown closes: Enter writes the place under the cursor,
        Esc leaves the setting where it was."""
        self.choosing = False
        if not confirm:
            return
        setting = self.settings[self.cursor]
        self._write_setting(setting, values={"position": self._places()[self.choice]})

    def _write_setting(
        self,
        setting: StorySetting,
        *,
        enabled: bool | None = None,
        values: Mapping[str, object] | None = None,
    ) -> None:
        """One field of one setting through `api.stories.settings` — its
        switch, or a value by its name. Nothing it says is shown — the
        row shows where the setting now stands, once the tab has read
        the story again; a refusal is kept in `notice`, drawn nowhere."""
        try:
            self.api.stories.settings.update(
                self.story_id,
                setting.name,
                enabled=UNCHANGED if enabled is None else enabled,
                values=UNCHANGED if values is None else values,
            )
        except Refused as e:
            self.notice = str(e)
            return
        self._reload_settings()


def _checkbox(on: bool) -> str:
    return _CHECKED if on else _UNCHECKED


def _values(setting: StorySetting) -> dict[str, StorySettingValue]:
    """A setting's values by the name each is stored under."""
    return {held.name: held for held in setting.values}


def _agent_models(api: Api, by_name: Mapping[str, StorySetting]) -> dict[str, str]:
    """The model each agent asks of its own, as "provider/name", by its
    setting's name — the extractor the one pinned for extraction, the
    supervisor the story's — "" where it asks the writing model, as the
    warm-up always does; as the page's Agents tab says it
    (`web/static/js/screens/tools.js`, `drawFacts`)."""
    writing, pinned = api_app.specs(api)
    supervisor = by_name.get("supervisor")
    held = _values(supervisor).get("model") if supervisor is not None else None
    story_model = held.value if held is not None and isinstance(held.value, str) else ""
    owned = {"extractor": pinned.get(ModelRole.EXTRACTION, ""), "supervisor": story_model}
    return {
        "extractor": owned["extractor"] if owned["extractor"] != writing else "",
        "supervisor": owned["supervisor"] if owned["supervisor"] != writing else "",
        "warm_up": "",
    }


def _read_text(f: _ToolField, width: int) -> list[tuple[str, str]]:
    """A text field's text as read, wrapped to `width` — or, empty, what
    stands in for it: a list's example, faint, else "(nothing yet)"."""
    example = _LISTS.get(f.value) if f.kind == "text" and not f.text else None
    if example is not None:
        return [("class:preview.muted", line) for line in wrap_text(example, width)]
    return [("class:preview.body", line) for line in wrap_text(f.text or "(nothing yet)", width)]


def _tracked(setting: StorySetting) -> str:
    """The flags a setting holds together that are on — the sections the
    supervisor follows — as its caption names them where it says
    `{sections}`, and the page's too (`web/static/js/screens/tools.js`)."""
    on = [
        flag.label[:1].lower() + flag.label[1:]
        for held in setting.values
        if isinstance(held.value, dict)
        for flag in held.choices
        if held.value.get(flag.name)
    ]
    if len(on) < 2:
        return "".join(on)
    return f"{', '.join(on[:-1])} and {on[-1]}"


def _caption(text: str, lead: str, width: int) -> StyleAndTextTuples:
    """A setting's caption wrapped to `width`, a newline between its
    lines and none after (as `_joined` lays lines), the `lead` it opens
    with — where it has one — in bold, across the lines it wraps to."""
    out: StyleAndTextTuples = []
    remaining = len(lead)
    lines = wrap_text(text, width)
    for i, line in enumerate(lines):
        head, tail = line[:remaining], line[remaining:]
        remaining = max(0, remaining - len(line) - 1)  # the space the wrap took
        if head:
            out.append(("class:preview.body bold", head))
        if tail or not head:
            out.append(("class:preview.body", tail))
        if i < len(lines) - 1:
            out.append(("class:preview.body", "\n"))
    return out


def _joined(lines: list[tuple[str, str]]) -> StyleAndTextTuples:
    """Styled lines as one text, a newline BETWEEN them and none after:
    a window sized to its content counts a trailing newline as a row."""
    out: StyleAndTextTuples = []
    for i, (style, text) in enumerate(lines):
        out.append((style, text if i == len(lines) - 1 else text + "\n"))
    return out
