"""The messages tab: the story browser's message view — the messages
listed, the discarded among them faint, an asterisk for their number,
while `h` shows them, one read whole beside them, `e` correcting it
where it is read, space pinning it, and the story resumed from one: on
the last at once, on an earlier one after asking what resuming there
means (fork — the default — truncate, or cancel), on a discarded one
likewise (resume — the default — fork, or cancel)."""

from typing import Literal

from prompt_toolkit.application.current import get_app
from prompt_toolkit.formatted_text import StyleAndTextTuples

from otaku.formatting import printable
from otaku.terminal.api import Refused
from otaku.terminal.screens.base import (
    ansi_fragments,
    wrap_text,
)
from otaku.terminal.screens.dossier.base import DossierBase, made_by
from otaku.terminal.screens.state import StateBox
from otaku.terminal.tty.wrap import wrap_words

# What a pin does to the message it is on, dim under it in the preview —
# the page's sentence, copied (`web/static/js/screens/dossier.js`
# `_PIN_NOTE`): change one, change both.
_PIN_NOTE = (
    "Pinned: this message is sent as is and in its place, even after its scene is summarized."
)

# What picking a story or one of its turns settles to: open it as it is,
# continue in a copy from the turn, or move its head to the turn — a
# rewind on the chain, a resume on a discarded one (the turns it leaves
# stay as siblings).
_Landing = Literal["resume", "fork", "move"]

# The resume dialog's rows, in order: (action, label) — on an earlier
# message of the chain, and on a discarded one. The action is what the
# picker returns; "cancel" closes the dialog and stays in the browser.
_RESUME_OPTIONS: tuple[tuple[Literal["cancel"] | _Landing, str], ...] = (
    ("fork", "Fork — continue in a new story from here"),
    ("move", "Truncate — discard the messages after this one"),
    ("cancel", "Cancel"),
)
_DISCARDED_OPTIONS: tuple[tuple[Literal["cancel"] | _Landing, str], ...] = (
    ("move", "Resume — continue the story from this message"),
    ("fork", "Fork — continue in a new story from here"),
    ("cancel", "Cancel"),
)


class MessagesTab(DossierBase):
    """The messages, and the landings from them."""

    def _turn_rows(self) -> StyleAndTextTuples:
        out: StyleAndTextTuples = []
        if not self.turn_filtered:
            # nothing played, or nothing but discarded messages kept hidden
            caption = "  (no matches)" if self.query.strip() else "  (no messages yet)"
            out.append(("class:muted", caption))
            return out
        avail = self._message_row_room()
        for row_i, orig in enumerate(self.turn_filtered):
            row = self._message_row(orig, avail)
            self._emit_row(out, row_i == self.cursor, row, dim=self.msgs[orig].discarded)
        return out

    def _turn_preview(self, width: int) -> StyleAndTextTuples:
        if not self.turn_filtered:
            return [("class:preview.muted", "nothing to preview")]
        m = self.msgs[self.turn_filtered[self.cursor]]
        out: StyleAndTextTuples = []
        if m.body or m.attachments:
            # Whatever `render` makes of it, its rows broken as the
            # transcript's are, parsed into fragments. Editing swaps this
            # window out, so the buffer stays raw text.
            # a tool's turn as its result, plain, as the list row reads it
            room = max(10, self._preview_inner_width())
            body = (
                printable(m.body)
                if m.role == "tool"
                else self._render(
                    m.body,
                    m.role,
                    segments=m.segments,
                    pictures=len(m.attachments),
                    shown=self.shown_tools,
                    width=room,
                )
            )
            body = wrap_words(body, room)
            if not body.endswith("\n"):
                body += "\n"
            out.extend(ansi_fragments(body, "class:preview.body"))
        if m.pinned:
            out.append(("class:preview.body", "\n"))
            for line in wrap_text(_PIN_NOTE, width):
                out.append(("class:preview.muted", line + "\n"))
        # The template snapshot shown DIM after a blank line — the
        # template layer (its `{body}` placeholder and all) that the turn
        # was played with, which the body alone does not show. It is not
        # what the model reads; `/context` shows that.
        if m.template:
            if m.body:
                out.append(("class:preview.body", "\n"))
            for line in wrap_text(m.template, width):
                out.append(("class:preview.muted", line + "\n"))
        # The model that generated THIS turn — user turns have none
        # (messages.model is NULL there) and show nothing.
        if m.role == "assistant":
            out += made_by(m.provider, m.model, width)
        return out

    def _open_state_box(self) -> None:
        """The state box over the list (`k`), at the message under the
        cursor, stepping through the messages the list shows, by their
        numbers — the list's cursor following it."""
        if not self.turn_filtered:
            return
        messages = [(self.msgs[i].id, str(self.numbers[i] or "*")) for i in self.turn_filtered]
        self.state_box = StateBox(
            self.api,
            self.story_id,
            messages=messages,
            at=self.cursor,
            on_close=self._close_state_box,
            on_move=self._follow_state_box,
        )

    def _follow_state_box(self, at: int) -> None:
        self.cursor = at

    def _close_state_box(self) -> None:
        self.state_box = None

    def _toggle_pin(self) -> None:
        """Space: the message under the cursor pinned, or unpinned — sent
        whole even where its scene is summarized — the backend's sentence
        the notice, a refusal's included."""
        if not self.turn_filtered:
            return
        orig = self.turn_filtered[self.cursor]
        m = self.msgs[orig]
        try:
            changed = self.api.stories.messages.update(self.story_id, m.id, pinned=not m.pinned)
        except Refused as e:
            self.notice = str(e)
            return
        self.msgs[orig] = changed.value
        self.notice = changed.notice

    def _toggle_discarded(self) -> None:
        """h: the discarded messages shown among the chain's, or hidden —
        the cursor kept on its message, or on the nearest shown above it."""
        at = self.turn_filtered[self.cursor] if self.turn_filtered else 0
        self.discarded_shown = not self.discarded_shown
        self._refilter()
        self.cursor = max((i for i, orig in enumerate(self.turn_filtered) if orig <= at), default=0)

    # ---------- the supervisor at a message ----------

    def _resume_options(self) -> tuple[tuple[Literal["cancel"] | _Landing, str], ...]:
        """The resume dialog's rows for the message under the cursor."""
        if self.turn_filtered and self.msgs[self.turn_filtered[self.cursor]].discarded:
            return _DISCARDED_OPTIONS
        return _RESUME_OPTIONS

    def _resume_text(self) -> StyleAndTextTuples:
        number = self.numbers[self.turn_filtered[self.cursor]] if self.turn_filtered else 0
        played = sum(n is not None for n in self.numbers)
        title = (
            f"Resume at message {number} of {played}"
            if number is not None
            else "Resume at a discarded message"
        )
        out: StyleAndTextTuples = [
            ("class:dialog.title", f"{title}\n"),
            ("class:dialog.body", "\n"),
        ]
        for i, (_, label) in enumerate(self._resume_options()):
            selected = i == self.resume_choice
            style = "class:row.selected" if selected else "class:dialog.body"
            out.append((style, f"{' > ' if selected else '   '}{label}\n"))
        out.append(("class:dialog.body", "\n"))
        out.append(("class:dialog.muted", "↑/↓ choose · enter confirm · esc cancel"))
        return out

    def _do_resume(self) -> None:
        action = self._resume_options()[self.resume_choice][0]
        self.confirming_resume = False
        if action == "cancel" or not self.turn_filtered:
            return
        self._land(action)

    def _land(self, action: _Landing) -> None:
        """Execute the settled pick (the screens' one ownership rule) and
        leave with the landing line for the caller to print."""
        upto = self.msgs[self.turn_filtered[self.cursor]]
        self._land_on(self.story_id, upto.id, action)

    def _land_on(self, story_id: int, upto_id: int | None, action: _Landing) -> None:
        """The landing itself: a story and a pick, the pick absent where
        there is nothing to pick — the list level resumes a story with
        nothing played without opening it. What the landing settled is
        kept for the caller to play: the story, a copy, or the story
        rewound or resumed on a discarded turn, and the line that says
        so."""
        try:
            if action == "resume":
                landed = self.api.stories.get(story_id)
                self.result = landed.id, landed.landed_line()
            else:
                assert upto_id is not None  # a copy and a head move cut AT a turn
                if action == "fork":
                    cut = self.api.stories.forks.create(story_id, at=upto_id)
                else:
                    cut = self.api.stories.update(
                        story_id, head=upto_id, expected_head=self._head()
                    )
                self.result = cut.value.id, cut.notice
        except Refused as e:
            self.notice = str(e)
            return
        get_app().exit()
