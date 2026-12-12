"""The states tab: the supervisor seen at work, reply by reply. The
story's messages on top, a few rows of them, ↑/↓ stepping from reply to
reply; below, side by side, the record a review at the reply started
from — the newest state before it — the update the review reported, and
the record it made, a line each where the state schema puts it
(`state_table`, `aligned`): a section a line of its own, each key under
it a `- key = value` line cut to the column, a list's items sorted and
joined, a character's tracker dotted, a blank line after each section,
an empty line where a column lacks the key, and nothing of a key the
schema does not hold. PageUp and PageDown page through the messages, a
list's height at a time. `g` on a reply asks for a review there
(`api.stories.review`), reading the whole story or its last messages,
and, set to go on, one at every reply after it in turn, the cursor and
the columns following; what the dialog was set to is kept while otaku
runs. The dialog closes as the run starts, the help row saying what it
does in the backend's words, or why it stopped."""

import contextlib
import functools
import locale
import re
import sys
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from prompt_toolkit.formatted_text import StyleAndTextTuples

from otaku.formatting import truncate
from otaku.terminal.api import AgentContextMode, NotFound, Refused, StoryState
from otaku.terminal.screens.base import term_cols
from otaku.terminal.screens.dossier.base import DossierBase

# How many message rows the tab lists above its columns.
LIST_ROWS = 5
# The columns' titles, left to right; the margin before the first, and
# what stands between two: a rule, a space before it and the margin after.
TITLES = ("Previous record", "Update", "New record")
LEFT_MARGIN = 2
RULE_WIDTH = 1 + 1 + LEFT_MARGIN

# The supervisor's dialog: its title, what it asks, its rows — the
# method, each mode under its name, the checkbox, the buttons — OK, the
# default, first — and the gap between them, its width fitting what it
# asks inside its border and padding.
_TRIGGER_TITLE = "Generate state"
_TRIGGER_ASK = "Trigger the supervisor to refresh the state."
_TRIGGER_METHOD = "Method:"
_TRIGGER_MODES = {AgentContextMode.FULL: "Full", AgentContextMode.SHORT: "Short"}
_TRIGGER_CONTINUOUS = "Regenerate continuously"
_METHOD_ROW, _CONTINUOUS_ROW, _BUTTONS_ROW = range(3)
_RADIO, _UNRADIO = "(•)", "( )"
_CHECKED, _UNCHECKED = "[x]", "[ ]"  # as the Tools tab's checkboxes
_TRIGGER_BUTTONS = ("OK", "Cancel")
_TRIGGER_GAP = "    "
_TRIGGER_TEXT_WIDTH = len(_TRIGGER_ASK)
TRIGGER_WIDTH = _TRIGGER_TEXT_WIDTH + 6
# How often a running review is read again.
_READ_SECONDS = 0.3

# What a row of the table is: a section's own line, a key under it, or
# the blank line after a section.
RowKind = Literal["section", "key", "blank"]


class StatesTab(DossierBase):
    """The story's state, reply by reply, and the supervisor asked at one.
    The body's three windows are the assembled `Dossier`'s; their text is
    this tab's."""

    def _state_rows_text(self) -> StyleAndTextTuples:
        """The chain's messages as the messages tab lists them, the cursor
        on a reply."""
        out: StyleAndTextTuples = []
        if not self.state_rows:
            out.append(("class:muted", "  (no messages yet)"))
            return out
        avail = self._message_row_room()
        for row_i, orig in enumerate(self.state_rows):
            self._emit_row(out, row_i == self.cursor, self._message_row(orig, avail))
        return out

    def _step_reply(self, step: int) -> None:
        """↑/↓: the cursor on the next reply that way, where there is one."""
        replies = self._replies()
        if self.cursor in replies:
            at = replies.index(self.cursor) + step
        else:
            at = 0 if step > 0 else len(replies) - 1
        if replies and 0 <= at < len(replies):
            self.cursor = replies[at]
        self.notice = ""

    def _page_reply(self, step: int) -> None:
        """PageUp/PageDown: the cursor a list's height that way, on the
        nearest reply there — or the farthest one short of it."""
        target = self.cursor + step * LIST_ROWS
        ahead = [at for at in self._replies() if (at - self.cursor) * step > 0]
        if not ahead:
            return
        beyond = [at for at in ahead if (at - target) * step >= 0]
        if step > 0:
            self.cursor = min(beyond) if beyond else max(ahead)
        else:
            self.cursor = max(beyond) if beyond else min(ahead)
        self.notice = ""

    def _edge_reply(self, *, last: bool) -> None:
        """Home/End: the first reply, or the last."""
        replies = self._replies()
        if replies:
            self.cursor = replies[-1 if last else 0]

    def _restore_tab(self) -> None:
        super()._restore_tab()
        if self.tab == "states" and self.cursor not in self._replies():
            self._edge_reply(last=True)

    def _state_title(self, column: int) -> StyleAndTextTuples:
        """A column's title — a record's with, faint beside it, when its
        state was made, in the reader's own way of writing a date."""
        out: StyleAndTextTuples = [("class:preview.title", TITLES[column])]
        previous, here = self._states_shown()
        state = {0: previous, 2: here}.get(column)
        if state is not None:
            out.append(("class:preview.muted", f" ({_local_time(state.updated_at)})"))
        return out

    def _state_column(self, column: int) -> StyleAndTextTuples:
        """One column's lines, as tall as the others."""
        out: StyleAndTextTuples = []
        for kind, line in self._state_lines()[column]:
            style = "class:preview.title" if kind == "section" else "class:preview.body"
            out.append((style, line + "\n"))
        return out

    def _state_lines(self) -> tuple[list[tuple[RowKind, str]], ...]:
        """The three columns under the reply at the cursor, wrapped to the
        width each gets and aligned row by row."""
        previous, here = self._states_shown()
        columns = (
            previous.record if previous is not None else None,
            here.update if here is not None else None,
            here.record if here is not None else None,
        )
        return aligned(state_table(columns, self._outline), self._state_column_width())

    @functools.cached_property
    def _outline(self) -> Mapping[str, tuple[str, ...] | None]:
        """The state schema the columns are laid out by
        (`api.state_schema`), read once: it is the same for every
        state."""
        return self.api.state_schema.get().outline

    def _states_shown(self) -> tuple[StoryState | None, StoryState | None]:
        """The states the columns show: the newest before the reply at the
        cursor, and the reply's own — None for none, and both off a reply."""
        if not self.state_rows or self.cursor >= len(self.state_rows):
            return None, None
        message = self.msgs[self.state_rows[self.cursor]]
        if message.role != "assistant":
            return None, None
        return self._previous_state(self.cursor), self._state_at(message.id)

    def _state_column_width(self) -> int:
        """Each column's width: a third of the screen's, the margin and the
        rules off — the tab has no preview beside it."""
        return max(8, (term_cols() - LEFT_MARGIN - 2 * RULE_WIDTH) // 3)

    def _previous_state(self, row: int) -> StoryState | None:
        """The newest state on the chain before the reply at `row`: what a
        review there starts from."""
        for orig in reversed(self.state_rows[:row]):
            message = self.msgs[orig]
            if message.role == "assistant" and (found := self._state_at(message.id)):
                return found
        return None

    def _state_at(self, message_id: int) -> StoryState | None:
        """The state at a reply, read once and kept (`states`); None for a
        reply with none — the read answers the one before it then."""
        if message_id not in self.states:
            try:
                found = self.api.stories.messages.state.get(self.story_id, message_id)
            except NotFound:
                found = None
            self.states[message_id] = found if found and found.message_id == message_id else None
        return self.states[message_id]

    def _replies(self) -> list[int]:
        """The rows the cursor stops on: the replies'."""
        return [at for at, i in enumerate(self.state_rows) if self.msgs[i].role == "assistant"]

    # ---------- the supervisor's dialog ----------

    def _request_trigger(self) -> None:
        """g: the supervisor's dialog over the reply under the cursor, on
        its buttons — nothing on any other row."""
        if not self.state_rows or self.cursor not in self._replies():
            return
        self.confirming_trigger = True
        self.trigger_row = _BUTTONS_ROW
        self.trigger_option = list(_TRIGGER_MODES).index(_CHOSEN.mode)
        self.trigger_choice = 0
        self.trigger_sentence = ""

    def _trigger_text(self) -> StyleAndTextTuples:
        """The dialog as it stands: what it asks, the method and the
        checkbox, its buttons on the right under them — the row it is on
        highlighted."""
        out: StyleAndTextTuples = [
            ("class:dialog.title", f"{_TRIGGER_TITLE}\n"),
            ("class:dialog.body", "\n"),
        ]
        out += [("class:dialog.body", f"{_TRIGGER_ASK}\n\n{_TRIGGER_METHOD} ")]
        for i, (mode, name) in enumerate(_TRIGGER_MODES.items()):
            radio = _RADIO if mode is _CHOSEN.mode else _UNRADIO
            style = self._trigger_style(_METHOD_ROW, i == self.trigger_option)
            out += [("class:dialog.body", "   " if i else " "), (style, f"{radio} {name}")]
        box = _CHECKED if _CHOSEN.continuous else _UNCHECKED
        out += [
            ("class:dialog.body", "\n\n"),
            (self._trigger_style(_CONTINUOUS_ROW, True), f"{box} {_TRIGGER_CONTINUOUS}"),
            ("class:dialog.body", "\n\n"),
        ]
        buttons: StyleAndTextTuples = []
        for i, label in enumerate(_TRIGGER_BUTTONS):
            style = self._trigger_style(_BUTTONS_ROW, i == self.trigger_choice)
            buttons += [("class:dialog.body", _TRIGGER_GAP)] if i else []
            buttons.append((style, label))
        taken = sum(len(fragment[1]) for fragment in buttons)
        out += [("class:dialog.body", " " * (_TRIGGER_TEXT_WIDTH - taken)), *buttons]
        return out

    def _trigger_style(self, row: int, focused: bool) -> str:
        """A control's style: highlighted where it is the one its row is on,
        on the row the dialog is on."""
        return "class:row.selected" if focused and row == self.trigger_row else "class:dialog.body"

    def _trigger_rows(self) -> int:
        """The dialog's height: its text's rows, its border and padding."""
        return sum(fragment[1].count("\n") for fragment in self._trigger_text()) + 1 + 4

    def _move_trigger_row(self, step: int) -> None:
        """↑/↓ in the dialog: the row above or below, the method's and the
        buttons' the ends."""
        self.trigger_row = min(max(self.trigger_row + step, _METHOD_ROW), _BUTTONS_ROW)

    def _pick_in_trigger_row(self) -> None:
        """←/→ in the dialog: the other method on the method's row, the
        other button on theirs — neither chosen yet."""
        if self.trigger_row == _METHOD_ROW:
            self.trigger_option = 1 - self.trigger_option
        elif self.trigger_row == _BUTTONS_ROW:
            self.trigger_choice = 1 - self.trigger_choice

    def _toggle_in_trigger_row(self) -> None:
        """Space in the dialog: the method the row is on chosen, or the
        checkbox turned over."""
        if self.trigger_row == _METHOD_ROW:
            _CHOSEN.mode = list(_TRIGGER_MODES)[self.trigger_option]
        elif self.trigger_row == _CONTINUOUS_ROW:
            _CHOSEN.continuous = not _CHOSEN.continuous

    def _do_trigger(self) -> None:
        """Enter in the dialog: it closes; OK runs a review at the reply
        under the cursor — and, set to go on, one at each reply after it —
        or says why it cannot run."""
        self.confirming_trigger = False
        if self.trigger_choice != 0 or not self.state_rows:
            return
        self.trigger_stopped = False
        if self._review_at(self.cursor):
            threading.Thread(target=self._watch_reviews, args=(self.cursor,), daemon=True).start()

    def _review_at(self, row: int) -> bool:
        """A review started at the reply on `row`, reading the story as the
        dialog is set to — whether it started; the sentence the backend's
        either way."""
        message_id = self.msgs[self.state_rows[row]].id
        try:
            started = self.api.stories.review.create(
                self.story_id, message_id=message_id, mode=_CHOSEN.mode
            )
        except Refused as e:
            self.trigger_sentence = str(e)
            self.supervisor_running = False
            return False
        self.trigger_sentence = started.notice
        self.supervisor_running = True
        self.application.invalidate()
        return True

    def _give_up_trigger(self) -> None:
        """Esc while a review runs: it is given up, and with it the run, the
        backend's sentence on the help row until it has stopped."""
        self.trigger_stopped = True
        # A review that ended meanwhile is the watch's to close.
        with contextlib.suppress(Refused):
            self.trigger_sentence = self.api.stories.review.delete(self.story_id).notice

    def _watch_reviews(self, row: int) -> None:
        """On a thread of its own: each review, from the reply on `row` on,
        watched until it ends (`_watch_review`), the cursor moved onto its
        reply once its state is made, the columns reading it afresh. Set to
        go on, the next reply's review follows, the cursor staying on the
        state just made meanwhile, until the last reply's. A failed one
        stops the run, its sentence left on the help row; any other end
        brings the help back."""
        while True:
            message_id = self.msgs[self.state_rows[row]].id
            status, report = self._watch_review()
            if status == "failed":
                self.trigger_sentence = report
                break
            self.states.pop(message_id, None)
            self.cursor = row
            after = [reply for reply in self._replies() if reply > row]
            if status != "done" or self.trigger_stopped or not _CHOSEN.continuous or not after:
                self.trigger_sentence = ""
                break
            row = after[0]
            if not self._review_at(row):
                break
            self.application.invalidate()
        self.supervisor_running = False
        self.application.invalidate()

    def _watch_review(self) -> tuple[str, str]:
        """The running review read again until it ends: how it ended, and
        its report."""
        while True:
            time.sleep(_READ_SECONDS)
            try:
                review = self.api.stories.review.get(self.story_id)
            except Refused as e:
                return "failed", str(e)
            if review.status != "running":
                return review.status, review.report or ""


@dataclass
class _Chosen:
    """What the dialog was last set to, kept while otaku runs: how a
    review reads the story, and whether it goes on to the last reply."""

    mode: AgentContextMode = AgentContextMode.FULL
    continuous: bool = False


_CHOSEN = _Chosen()


def state_table(
    columns: Sequence[Mapping[str, Any] | None],
    schema: Mapping[str, tuple[str, ...] | None],
) -> list[tuple[RowKind, tuple[str, ...]]]:
    """`columns` — records or updates, None for a column with nothing — as
    one table, a row a line, each cell a column's, every line where the
    schema's outline puts it: a section's line, then a `- key = value`
    line for each of its keys — a tracker's in the order first seen left
    to right, a character's dotted — and a blank row after it; a key that
    is no section one line, `key: value`. A cell is empty where its column
    lacks the line; a key the schema does not hold is not shown."""
    rows: list[tuple[RowKind, tuple[str, ...]]] = []
    blank = tuple("" for _ in columns)
    for name, keys in schema.items():
        held = [column.get(name) if column is not None else None for column in columns]
        has = [column is not None and name in column for column in columns]
        if keys is None:
            cells = tuple(
                f"{_spaced(name)}: {_shown(value)}" if there else ""
                for value, there in zip(held, has, strict=True)
            )
            rows += [("section", cells), ("blank", blank)]
            continue
        rows.append(("section", tuple(f"{_spaced(name)}:" if there else "" for there in has)))
        values = [dict(value) if isinstance(value, Mapping) else {} for value in held]
        # a tracker's keys are the author's items, a character's dotted, and
        # read as written; the schema's own read with spaces
        is_tracker = not keys
        if is_tracker:
            values = [dict(_flat(value, "")) for value in values]
            keys = tuple(_first_seen(value.keys() for value in values))
        for key in keys:
            label = key if is_tracker else _spaced(key)
            rows.append(
                (
                    "key",
                    tuple(
                        f"- {label} = {_shown(value[key])}" if key in value else ""
                        for value in values
                    ),
                )
            )
        rows.append(("blank", blank))
    return rows


def _spaced(name: str) -> str:
    """A schema's name as the table reads it: `days_passed` as "days passed"."""
    return name.replace("_", " ")


def aligned(
    rows: Sequence[tuple[RowKind, tuple[str, ...]]], width: int
) -> tuple[list[tuple[RowKind, str]], ...]:
    """The table's rows a column's lines each, every cell one line cut to
    `width` — so a row stands on the same line in every column."""
    count = len(rows[0][1]) if rows else 3
    columns: tuple[list[tuple[RowKind, str]], ...] = tuple([] for _ in range(count))
    for kind, cells in rows:
        for column, cell in zip(columns, cells, strict=True):
            column.append((kind, truncate(cell, width)))
    return columns


def _flat(value: Mapping[str, Any], prefix: str) -> Iterator[tuple[str, Any]]:
    for key, held in value.items():
        if isinstance(held, Mapping) and held:
            yield from _flat(held, f"{prefix}{key}.")
        else:
            yield f"{prefix}{key}", held


def _shown(value: object) -> str:
    """A value as a line shows it: a list's items sorted and joined, an
    object's entries joined as `key=value`, a boolean as JSON writes it,
    nothing for none."""
    if isinstance(value, list):
        return ", ".join(sorted(_shown(each) for each in value))
    if isinstance(value, Mapping):
        return ", ".join(f"{key}={_shown(each)}" for key, each in value.items())
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    return str(value)


def _first_seen(groups: Iterator[Any]) -> list[str]:
    """Every name in `groups`, each once, in the order first seen."""
    return list(dict.fromkeys(name for group in groups for name in group))


def _local_time(t: datetime) -> str:
    """`t` on this machine's clock, its date and its hour and minute as the
    reader's locale writes them (`_local_formats`)."""
    date, clock = _local_formats()
    local = t.astimezone()
    return f"{local.strftime(date)} {local.strftime(clock)}"


@functools.cache
def _local_formats() -> tuple[str, str]:
    """The date's and the time's formats of the reader's locale
    (`LC_TIME`), the seconds left out — read once, the process's own
    locale put back after: every field kept is a number, written alike
    in any. ISO's where the platform cannot say."""
    if sys.platform == "win32":  # it has no `nl_langinfo` to ask
        date, clock = "%Y-%m-%d", "%H:%M:%S"
    else:
        held = locale.setlocale(locale.LC_TIME)
        try:
            locale.setlocale(locale.LC_TIME, "")
            date, clock = locale.nl_langinfo(locale.D_FMT), locale.nl_langinfo(locale.T_FMT)
        except locale.Error:
            date, clock = "%Y-%m-%d", "%H:%M:%S"
        finally:
            locale.setlocale(locale.LC_TIME, held)
    clock = clock.replace("%T", "%H:%M:%S").replace("%r", "%I:%M:%S %p")
    # the seconds, with the mark before them and the unit after (秒)
    return date, re.sub(r"[:.]?%S[^%\s]*", "", clock)
