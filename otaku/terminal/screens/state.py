"""The story's state in a box on a screen of its own, opened by Ctrl+K at
the prompt (`prompt.keys.STATE_SCREEN`) and closed by it or Esc. Behind
it the screen as it stood is drawn again, dimmed, from the copy otaku
keeps of it (`tty.shadow`), so it reads as a box over the
transcript, which the terminal gives back as it was. In the box, for
now, the newest state's record as YAML, its lines wrapped, cut where the
box ends."""

import shutil
from typing import Any

from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout.containers import Float, FloatContainer, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.styles import Style

from otaku.terminal.api import Api, NotFound
from otaku.terminal.screens.base import (
    base_style,
    bordered_box,
    run_screen,
    screen_application,
    yaml_lines,
)

# What the box says over the state.
_TITLE = "Story state"
# The box's size, its border included — columns, then rows — and what it
# keeps clear of the screen's edges where the screen is smaller.
_WIDTH = 96
_HEIGHT = 24
_MARGIN = 2
# The rows the box's frame takes beside the text: the border and its blank
# row inside, top and bottom, and the title with its blank row under it.
_FRAME_ROWS = 6
# The columns it takes: the border and its two-column padding, each side.
_FRAME_COLUMNS = 6


def show(backdrop: StyleAndTextTuples, api: Api, story_id: int | None) -> None:
    """The box over `backdrop` — the screen as it stood, row for row,
    dimmed — holding the story's newest state, until Ctrl+K or Esc
    closes it."""
    keys = KeyBindings()

    @keys.add("escape", eager=True)
    @keys.add("c-k")
    def _close(event: Any) -> None:
        event.app.exit()

    size = shutil.get_terminal_size()
    width = min(_WIDTH, size.columns - 2 * _MARGIN)
    height = min(_HEIGHT, size.lines - _MARGIN)
    behind = Window(
        FormattedTextControl(backdrop, show_cursor=False),
        always_hide_cursor=True,
        # the terminal's own background, not the screens' panel: the text
        # reads as the screen it stands for
        style="dim bg:default",
    )
    lines, style = _body(api, story_id, width - _FRAME_COLUMNS, height - _FRAME_ROWS)
    box = bordered_box(
        FormattedTextControl([("class:dialog.title", _TITLE + "\n\n"), (style, "\n".join(lines))]),
        width=width,
        height=height,
        style="class:dialog.body",
        border_style="class:dialog.border",
    )
    content = FloatContainer(content=behind, floats=[Float(content=box)])
    run_screen(screen_application(content, keys, Style.from_dict(base_style())))


def _body(api: Api, story_id: int | None, width: int, rows: int) -> tuple[list[str], str]:
    """The box's text and its style: the newest state's record as YAML,
    wrapped to `width` and cut to `rows`, the last kept row an ellipsis
    where any is cut — or, faint, why there is none, as the backend says
    it."""
    if story_id is None:
        return [], "class:dialog.body"
    try:
        lines = yaml_lines(api.stories.state.get(story_id).record, width)
    except NotFound as e:
        return [str(e)], "class:dialog.muted"
    return (lines if len(lines) <= rows else [*lines[: max(0, rows - 1)], "…"]), "class:dialog.body"
