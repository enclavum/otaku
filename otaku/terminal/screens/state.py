"""The story's state in a box, closed by Esc or Ctrl+K: opened by Ctrl+K
at the prompt (`prompt.keys.STATE_SCREEN`) on a screen of its own, at the
story's newest message — behind it the screen as it stood, drawn again,
dimmed, from the copy otaku keeps of it (`tty.shadow`), so it reads as a
box over the transcript, which the terminal gives back as it was — and
by `k` in the dossier's messages tab over the list, at the message under
its cursor (`StateBox`, floated by the dossier). Shift+↑/↓ step to the
message before or after, the box showing the state as it stood there.

In the box, that state as the page's full state shows it
(`web/static/js/play/state.js`): the scene — place, day, time, and the
date, which the page does not show — the world's trackers, and who is in
the scene with each one's trackers; a value the author edited says so,
one the last review changed is marked.
Every value is edited where it stands, and an edit taken back, each
written as a merge patch on the state's edits
(`api.stories.messages.state.overrides`)."""

import re
import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from prompt_toolkit.buffer import Buffer
from prompt_toolkit.document import Document
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.key_binding import KeyBindings, KeyBindingsBase, merge_key_bindings
from prompt_toolkit.keys import Keys
from prompt_toolkit.layout.containers import Float, FloatContainer, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.styles import Style

from otaku.terminal.api import Api, NotFound, Refused, StoryState
from otaku.terminal.screens.base import (
    base_style,
    bordered_box,
    run_screen,
    screen_application,
    wrap_text,
)
from otaku.terminal.tty.theme import theme

# What the box says over the state.
_TITLE = "Story state"
# The box's size, its border included — columns, then rows — and what it
# keeps clear of the screen's edges where the screen is smaller.
_WIDTH = 96
_HEIGHT = 30
_MARGIN = 2
# The rows the box's frame takes beside the text: the border and its blank
# row inside, top and bottom, the title with its blank row under it, and
# the help row with its blank row over it.
_FRAME_ROWS = 8
# The columns it takes: the border and its two-column padding, each side.
_FRAME_COLUMNS = 6
# A value's name column, and the indent a character's trackers stand at.
_KEY_WIDTH = 12
_TRACKER_INDENT = 4
# What a section says while it holds nothing, and what a value the author
# set says beside it — the page's words.
_NOTHING = "Nothing found"
_EDITED = "edited"
# The help row, by what the box is doing.
_HELP = "↑↓ move · ⇧↑↓ message · enter edit · esc close"
_HELP_EDITED = "↑↓ move · ⇧↑↓ message · enter edit · r revert · esc close"
_HELP_ABSENT = "⇧↑↓ message · esc close"
_HELP_EDITING = "enter save · esc cancel"


@dataclass(frozen=True)
class _Value:
    """One value of the state as the box draws it: where an edit of it
    goes in the state's edits (`path`), what its row calls it, its text,
    whether the author set it and whether the last review changed it."""

    path: tuple[str, ...]
    key: str
    text: str
    is_set: bool
    is_changed: bool
    indent: int = 0


@dataclass(frozen=True)
class _Character:
    """One character on the stage, a row of its own over its trackers."""

    name: str


@dataclass(frozen=True)
class _Head:
    """A section's head, and how many it holds where it counts them."""

    title: str
    count: int | None = None


@dataclass(frozen=True)
class _Nothing:
    """A section's line while it holds nothing."""


_Row = _Value | _Character | _Head | _Nothing


def show(backdrop: StyleAndTextTuples, api: Api, story_id: int | None) -> None:
    """The box over `backdrop` — the screen as it stood, row for row,
    dimmed — at the story's newest message, until Ctrl+K or Esc closes
    it."""
    box = StateBox(api, story_id)
    behind = Window(
        FormattedTextControl(backdrop, show_cursor=False),
        always_hide_cursor=True,
        # the terminal's own background, not the screens' panel: the text
        # reads as the screen it stands for
        style="dim bg:default",
    )
    content = FloatContainer(content=behind, floats=[Float(content=box.frame)])
    style = Style.from_dict({**base_style(), **box_style()})
    run_screen(screen_application(content, box.bindings, style))


class StateBox:
    """The state as it stood at one of `messages` — those Shift+↑/↓ step
    through, each with the number it is read by, the story's chain where
    none are given — `at` the one it stands at, the newest where none is:
    its rows, the cursor on them, and the one value being edited. `frame`
    draws it and `bindings` are its keys; Esc and Ctrl+K close it,
    through `on_close` where its screen goes on under it, and each step
    is told to `on_move`, by the message's place in `messages`."""

    def __init__(
        self,
        api: Api,
        story_id: int | None,
        *,
        messages: Sequence[tuple[int, str]] | None = None,
        at: int | None = None,
        on_close: Callable[[], None] | None = None,
        on_move: Callable[[int], None] | None = None,
    ) -> None:
        size = shutil.get_terminal_size()
        width = min(_WIDTH, size.columns - 2 * _MARGIN)
        height = min(_HEIGHT, size.lines - _MARGIN)
        self.api = api
        self.story_id = story_id
        self.width = max(20, width - _FRAME_COLUMNS)
        self.height = max(3, height - _FRAME_ROWS)  # the rows the body is drawn in
        self.messages = list(messages) if messages is not None else self._chain()
        last = len(self.messages) - 1
        self.at = last if at is None else min(max(0, at), last)
        self.on_close = on_close
        self.on_move = on_move
        self.state: StoryState | None = None
        self.absent = ""  # why there is no state, as the backend says it
        self.items: list[_Row] = []
        self.cursor = 0  # among the rows a cursor stops on
        self.top = 0  # the first drawn line of the body
        self.editing = False
        self.notice = ""  # what the last write said, or why it was refused
        self.buffer = Buffer(multiline=False)
        self.bindings = self._keys()
        self.frame = bordered_box(
            FormattedTextControl(self.text),
            width=width,
            height=height,
            style="class:dialog.body",
            border_style="class:dialog.border",
        )
        self._read()

    # ---------- reading ----------

    def _chain(self) -> list[tuple[int, str]]:
        """The story's messages along its chain, each by its number."""
        if self.story_id is None:
            return []
        listed = self.api.stories.messages.list(self.story_id)
        return [(message.id, str(number)) for number, message in enumerate(listed, 1)]

    def _read(self) -> None:
        """The state as it stood at the message the box stands at, and the
        one before it along the chain, what its changes are told against,
        laid out as rows."""
        self.state, self.items, self.absent = None, [], ""
        if self.story_id is None:
            return
        try:
            if self.messages:
                state = self.api.stories.messages.state.get(
                    self.story_id, self.messages[self.at][0]
                )
            else:
                state = self.api.stories.state.get(self.story_id)
        except NotFound as e:
            self.absent = str(e)
            return
        self.state = state
        self.items = _rows(state, self._previous(state))
        self.cursor = min(self.cursor, max(0, len(self._stops()) - 1))

    def _previous(self, state: StoryState) -> StoryState | None:
        assert self.story_id is not None
        ids = [message.id for message in self.api.stories.messages.list(self.story_id)]
        at = ids.index(state.message_id) if state.message_id in ids else -1
        if at <= 0:
            return None
        try:
            before = self.api.stories.messages.state.get(self.story_id, ids[at - 1])
        except NotFound:
            return None
        return before if before.message_id != state.message_id else None

    def _step(self, by: int) -> None:
        """The box moved `by` messages, the cursor kept where it can be."""
        at = min(max(0, self.at + by), len(self.messages) - 1)
        if at != self.at:
            self.at, self.notice = at, ""
            self._read()
            if self.on_move is not None:
                self.on_move(at)

    def _stops(self) -> list[int]:
        """The rows the cursor stops on: the values."""
        return [i for i, row in enumerate(self.items) if isinstance(row, _Value)]

    def _current(self) -> _Row | None:
        stops = self._stops()
        return self.items[stops[self.cursor]] if stops else None

    # ---------- writing ----------

    def _write(self, patch: Mapping[str, Any]) -> None:
        """The state's edits patched, the box read again."""
        assert self.story_id is not None and self.state is not None
        try:
            changed = self.api.stories.messages.state.overrides.update(
                self.story_id, self.state.message_id, patch=patch
            )
        except Refused as e:
            self.notice = str(e)
            return
        self.notice = changed.notice
        self._read()

    def _start_edit(self) -> None:
        row = self._current()
        if not isinstance(row, _Value):
            return
        self.editing, self.notice = True, ""
        self.buffer.document = Document(row.text, len(row.text))

    def _finish_edit(self, *, save: bool) -> None:
        """The editor closed, what changed in it kept as the author's."""
        row = self._current()
        self.editing = False
        typed = self.buffer.text.strip()
        self.buffer.reset()
        if not save or not isinstance(row, _Value) or typed == row.text:
            return
        self._write(_laid(row.path, _typed_value(row.path, typed)))

    def _revert(self) -> None:
        """The edit of the value under the cursor taken back: `null` at its
        place in a merge patch, the value as the review made it again."""
        row = self._current()
        if isinstance(row, _Value) and row.is_set:
            self._write(_laid(row.path, None))

    # ---------- drawing ----------

    def text(self) -> StyleAndTextTuples:
        """The box's text: its title, the state's rows scrolled to keep the
        cursor in sight — or why there is none — and its help row."""
        title = f"{_TITLE} · message {self.messages[self.at][1]}" if self.messages else _TITLE
        out: StyleAndTextTuples = [("class:dialog.title", title + "\n\n")]
        if self.state is None:
            absent = wrap_text(self.absent, self.width)
            for sentence in absent:
                out += [("class:dialog.muted", sentence), ("", "\n")]
            out += [("", "\n" * (self.height - len(absent) + 1))]
            out.append(("class:dialog.muted", _HELP_ABSENT[: self.width]))
            return out
        body, at = self._body()
        first, last = at
        if first < self.top:
            self.top = first
        elif last >= self.top + self.height:
            self.top = last - self.height + 1
        shown = body[self.top : self.top + self.height]
        for line in shown:
            out += [*line, ("", "\n")]
        # the help row stands a blank row under the body
        out += [("", "\n" * (self.height - len(shown) + 1))]
        out.append(("class:dialog.muted", self._help()[: self.width]))
        return out

    def _help(self) -> str:
        """The help row: what the last write said until the cursor moves,
        else the keys — revert among them on an edited value."""
        if self.editing:
            return _HELP_EDITING
        row = self._current()
        return self.notice or (_HELP_EDITED if isinstance(row, _Value) and row.is_set else _HELP)

    def _body(self) -> tuple[list[StyleAndTextTuples], tuple[int, int]]:
        """Every line of the state, and the first and last line the
        cursor's row takes."""
        lines: list[StyleAndTextTuples] = []
        at = (0, 0)
        stops = self._stops()
        chosen = stops[self.cursor] if stops else -1
        for i, row in enumerate(self.items):
            drawn = self._row_lines(row, is_chosen=i == chosen)
            # a section's blank line parts it from the one before: none
            # before the first, which the title's blank line already parts
            if not lines and drawn and not drawn[0]:
                drawn = drawn[1:]
            first = len(lines)
            lines += drawn
            if i == chosen:
                at = (first, len(lines) - 1)
        return lines, at

    def _row_lines(self, row: _Row, *, is_chosen: bool) -> list[StyleAndTextTuples]:
        if isinstance(row, _Head):
            count = "" if row.count is None else str(row.count)
            gap = max(1, self.width - len(row.title) - len(count))
            return [[], [("class:state.head", row.title + " " * gap + count)]]
        if isinstance(row, _Nothing):
            return [[("class:state.none", "  " + _NOTHING)]]
        pointer = "> " if is_chosen else "  "
        if isinstance(row, _Character):
            style = "class:row.selected" if is_chosen else "class:state.name"
            return [[("class:dialog.body", pointer), (style, row.name)]]
        return self._value_lines(row, pointer, is_chosen=is_chosen)

    def _value_lines(
        self, row: _Value, pointer: str, *, is_chosen: bool
    ) -> list[StyleAndTextTuples]:
        """A value: the pointer, the changed mark, its name, then its text
        wrapped under itself — or the editor, while it is open — and "set
        by you" after it where the author set it."""
        mark = ("class:state.mark", "* ") if row.is_changed else ("", "  ")
        head: StyleAndTextTuples = [
            ("class:dialog.body", pointer + " " * row.indent),
            mark,
            ("class:dialog.muted", row.key[: _KEY_WIDTH - 1].ljust(_KEY_WIDTH)),
        ]
        room = max(8, self.width - len(pointer) - row.indent - 2 - _KEY_WIDTH)
        if is_chosen and self.editing:
            return [[*head, *self._editor(room)]]
        style = "class:row.selected" if is_chosen else "class:dialog.body"
        texts = wrap_text(row.text, room) or [""]
        indent = " " * (len(pointer) + row.indent + 2 + _KEY_WIDTH)
        lines: list[StyleAndTextTuples] = [[*head, (style, texts[0])]]
        lines += [[("", indent), (style, text)] for text in texts[1:]]
        if row.is_set:
            tail = f"  {_EDITED}"
            if len(texts[-1]) + len(tail) <= room:
                lines[-1].append(("class:state.by", tail))
            else:
                lines.append([("", indent), ("class:state.by", _EDITED)])
        return lines

    def _editor(self, room: int) -> StyleAndTextTuples:
        """The value being typed, the character under the cursor as the
        caret, scrolled to keep it in sight."""
        text = self.buffer.text
        pos = min(self.buffer.cursor_position, len(text))
        start = max(0, pos - room + 1)
        shown = text[start : start + room]
        at = pos - start
        caret = shown[at] if at < len(shown) else " "
        return [
            ("class:row.selected", shown[:at]),
            ("class:field.cursor", caret),
            ("class:row.selected", shown[at + 1 :]),
        ]

    # ---------- keys ----------

    def _keys(self) -> KeyBindingsBase:
        idle = Condition(lambda: not self.editing)
        editing = Condition(lambda: self.editing)
        keys = KeyBindings()

        @keys.add("escape", eager=True, filter=idle)
        @keys.add("c-k", filter=idle)
        def _close(event: Any) -> None:
            if self.on_close is not None:
                self.on_close()
            else:
                event.app.exit()

        @keys.add("s-up", filter=idle)
        def _earlier(event: Any) -> None:
            self._step(-1)

        @keys.add("s-down", filter=idle)
        def _later(event: Any) -> None:
            self._step(1)

        @keys.add("up", filter=idle)
        def _up(event: Any) -> None:
            self.cursor, self.notice = max(0, self.cursor - 1), ""

        @keys.add("down", filter=idle)
        def _down(event: Any) -> None:
            self.cursor, self.notice = min(max(0, len(self._stops()) - 1), self.cursor + 1), ""

        @keys.add("enter", filter=idle)
        def _edit(event: Any) -> None:
            self._start_edit()

        @keys.add("r", filter=idle)
        def _revert(event: Any) -> None:
            self._revert()

        @keys.add("enter", filter=editing)
        def _save(event: Any) -> None:
            self._finish_edit(save=True)

        @keys.add("escape", eager=True, filter=editing)
        def _cancel(event: Any) -> None:
            self._finish_edit(save=False)

        return merge_key_bindings([keys, _editing_keys(self.buffer, editing)])


def _editing_keys(buffer: Buffer, editing: Condition) -> KeyBindings:
    """The one-line editor's keys, live while a value is open."""
    keys = KeyBindings()

    @keys.add("backspace", filter=editing)
    def _erase(event: Any) -> None:
        buffer.delete_before_cursor(1)

    @keys.add("delete", filter=editing)
    def _erase_ahead(event: Any) -> None:
        buffer.delete(1)

    @keys.add("left", filter=editing)
    def _left(event: Any) -> None:
        buffer.cursor_position = max(0, buffer.cursor_position - 1)

    @keys.add("right", filter=editing)
    def _right(event: Any) -> None:
        buffer.cursor_position = min(len(buffer.text), buffer.cursor_position + 1)

    @keys.add("home", filter=editing)
    @keys.add("c-a", filter=editing)
    def _home(event: Any) -> None:
        buffer.cursor_position = 0

    @keys.add("end", filter=editing)
    @keys.add("c-e", filter=editing)
    def _end(event: Any) -> None:
        buffer.cursor_position = len(buffer.text)

    @keys.add("c-u", filter=editing)
    def _wipe(event: Any) -> None:
        buffer.reset()

    @keys.add(Keys.BracketedPaste, filter=editing)
    def _paste(event: Any) -> None:
        buffer.insert_text(" ".join(event.data.split()))

    @keys.add(Keys.Any, filter=editing)
    def _typed(event: Any) -> None:
        if event.data and event.data.isprintable():
            buffer.insert_text(event.data)

    return keys


def box_style() -> dict[str, str]:
    """The box's own entries beside the screens' shared ones — merged by
    every screen it is drawn on."""
    colors = theme()
    raised = f"bg:{colors.raised.style}"
    return {
        "state.head": f"bold fg:{colors.title.style} {raised}",
        "state.name": f"bold fg:{colors.ink.style} {raised}",
        "state.mark": f"bold fg:{colors.title.style} {raised}",
        "state.by": f"dim fg:{colors.muted.style} {raised}",
        "state.none": f"italic dim fg:{colors.muted.style} {raised}",
        "row.selected": f"bold fg:{colors.ink.style} bg:{colors.selection.style}",
        "field.cursor": "reverse",
    }


# ---------- the state as rows ----------


def _rows(state: StoryState, previous: StoryState | None) -> list[_Row]:
    """The state laid out as the page's full state lays it out: the scene,
    the world's trackers, and who is in the scene with their trackers —
    every section drawn, an empty one saying so."""
    record, overrides = state.record, state.overrides
    before = previous.record if previous is not None else None

    def value(
        path: tuple[str, ...], key: str, *, indent: int = 0, shown: str | None = None
    ) -> _Value:
        now = _text(_at(record, path))
        was = None if before is None else _text(_at(before, path))
        return _Value(
            path=path,
            key=key,
            text=now if shown is None else shown,
            is_set=_at(overrides, path) is not None,
            is_changed=was is not None and was != now,
            indent=indent,
        )

    setting = _mapping(record.get("setting"))
    rows: list[_Row] = [
        _Head("Scene"),
        value(("setting", "place"), "place"),
        value(("setting", "days_passed"), "day", shown=_day_text(setting.get("days_passed"))),
        value(("setting", "date"), "date"),
        value(("setting", "time"), "time", shown=_capitalized(_text(setting.get("time")))),
    ]
    world = _mapping(record.get("world"))
    rows.append(_Head("World", len(world)))
    rows += [value(("world", name), name) for name in world] or [_Nothing()]
    # who is in the scene: the characters section's keys, as the backend
    # reads them (`agents.supervisor.state.in_scene`)
    trackers = _mapping(record.get("characters"))
    names = [name for name in trackers if isinstance(name, str)]
    rows.append(_Head("In the scene", len(names)))
    for name in names:
        rows.append(_Character(name))
        rows += [
            value(("characters", name, key), key, indent=_TRACKER_INDENT)
            for key in _mapping(trackers.get(name))
        ]
    if not names:
        rows.append(_Nothing())
    return rows


def _at(values: Mapping[str, Any], path: Sequence[str]) -> object:
    """The value at `path`, None where any step of it is missing."""
    found: object = values
    for step in path:
        if not isinstance(found, Mapping):
            return None
        found = found.get(step)
    return found


def _laid(path: Sequence[str], value: object) -> dict[str, Any]:
    """`value` at `path`, as a merge patch holding nothing else."""
    head, *rest = path
    return {head: _laid(rest, value) if rest else value}


def _typed_value(path: Sequence[str], typed: str) -> object:
    """What a typed value is written as: the day, by its first number where
    it holds one, as the days passed before it; every other value as typed
    — as the page writes it (`valueOf`)."""
    if tuple(path) != ("setting", "days_passed"):
        return typed
    number = re.search(r"\d+", typed)
    return max(int(number.group()) - 1, 0) if number else typed


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, int | float) and not isinstance(value, bool):
        return str(value)
    return ""


def _day_text(passed: object) -> str:
    """The story's day as the days passed since it began count it — as the
    page draws it (`dayText`)."""
    return (
        f"Day {passed + 1}"
        if isinstance(passed, int) and not isinstance(passed, bool) and passed >= 0
        else _text(passed)
    )


def _capitalized(words: str) -> str:
    return words[:1].upper() + words[1:]
