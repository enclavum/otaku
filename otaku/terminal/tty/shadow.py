"""A shadow of what the terminal shows, kept in memory by an
emulator (pyte) fed every byte otaku writes (`record`), so a screen of
otaku's own can paint it behind what it draws (`screens.state`): the
terminal cannot be asked what it shows. `hold` keeps the screen as it
stands, `held` gives it back as the fragments prompt_toolkit draws.

Writes to the alternate screen — the screens of otaku's own — are left
out: the terminal gives the main one back when they close. A resize the
terminal answers by reflowing its text leaves the shadow off until the
next redraw."""

import re
import shutil
import sys
import threading
from typing import Any, BinaryIO, TextIO, cast

import pyte
from prompt_toolkit.formatted_text import StyleAndTextTuples

from otaku.terminal.tty.cursor import cursor_row

# Entering (h) and leaving (l) the alternate screen, in its three spellings.
_ALTERNATE = re.compile(rb"\x1b\[\?(?:1049|1047|47)([hl])")

# pyte's names for the sixteen colours, as prompt_toolkit spells them.
_COLORS = {
    "black": "ansiblack",
    "red": "ansired",
    "green": "ansigreen",
    "brown": "ansiyellow",
    "blue": "ansiblue",
    "magenta": "ansimagenta",
    "cyan": "ansicyan",
    "white": "ansigray",
    "brightblack": "ansibrightblack",
    "brightred": "ansibrightred",
    "brightgreen": "ansibrightgreen",
    "brightbrown": "ansibrightyellow",
    "brightblue": "ansibrightblue",
    "brightmagenta": "ansibrightmagenta",
    "brightcyan": "ansibrightcyan",
    "brightwhite": "ansiwhite",
}


class _Screen(pyte.Screen):
    """pyte's screen, but for the cursor's restore (DECRC): a terminal puts
    it back on the row it was saved on, pyte inside the scrolling region —
    a row up from the bottom row the status row saves it on (`statusline.open`)."""

    def restore_cursor(self) -> None:
        row = self.savepoints[-1].cursor.y if self.savepoints else None
        super().restore_cursor()
        if row is not None and pyte.modes.DECOM not in self.mode:
            self.cursor.y = row


class _Shadow:
    """The emulated screen, fed under a lock: the agents' repaints write
    from threads of their own. Its cursor starts on `row` (1-based) where
    the terminal said where its own stands, else on the top row."""

    def __init__(self, row: int | None) -> None:
        size = shutil.get_terminal_size()
        self._screen = _Screen(size.columns, size.lines)
        # The terminal's driver turns every line feed written into a return
        # and a line feed (ONLCR); the shadow reads the bytes before it does.
        self._screen.set_mode(pyte.modes.LNM)
        if row is not None:
            self._screen.cursor_position(row, 1)
        self._stream = pyte.ByteStream(self._screen)
        self._is_alternate = False
        self._lock = threading.Lock()
        self._held: StyleAndTextTuples = []

    def feed(self, data: bytes) -> None:
        """`data` as the terminal reads it, the alternate screen's left out;
        the shadow sized to the terminal first."""
        with self._lock:
            size = shutil.get_terminal_size()
            if (size.columns, size.lines) != (self._screen.columns, self._screen.lines):
                self._screen.resize(size.lines, size.columns)
            at = 0
            for switch in _ALTERNATE.finditer(data):
                if not self._is_alternate:
                    self._stream.feed(data[at : switch.start()])
                self._is_alternate = switch.group(1) == b"h"
                at = switch.end()
            if not self._is_alternate:
                self._stream.feed(data[at:])

    def hold(self) -> None:
        """Keep the screen as it stands now."""
        with self._lock:
            screen = self._screen
            rows: StyleAndTextTuples = []
            for y in range(screen.lines):
                line = screen.buffer[y]
                rows += [(_style(line[x]), line[x].data) for x in range(screen.columns)]
                if y < screen.lines - 1:
                    rows.append(("", "\n"))
            self._held = rows

    def held(self) -> StyleAndTextTuples:
        return self._held


class _RecordedBytes:
    """The terminal's byte stream, every write handed to the shadow too."""

    def __init__(self, stream: BinaryIO, shadow: _Shadow) -> None:
        self._stream = stream
        self._shadow = shadow

    def write(self, data: bytes) -> int:
        self._shadow.feed(bytes(data))
        return self._stream.write(data)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


class _Recorded:
    """The terminal's text stream, every write handed to the shadow too —
    and its byte stream (`buffer`), which prompt_toolkit writes to."""

    def __init__(self, stream: TextIO, shadow: _Shadow) -> None:
        self._stream = stream
        self._shadow = shadow
        self.buffer = _RecordedBytes(stream.buffer, shadow)

    def write(self, text: str) -> int:
        self._shadow.feed(text.encode("utf-8", "replace"))
        return self._stream.write(text)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


_shadow: _Shadow | None = None


def record() -> None:
    """Keep the shadow from now on: `sys.stdout`, and `sys.__stdout__` the
    status row and the caret write to, hand every write to it too. A
    no-op off a terminal."""
    global _shadow
    if _shadow is not None or not sys.stdout.isatty():
        return
    _shadow = _Shadow(cursor_row())
    recorded = cast(TextIO, _Recorded(sys.stdout, _shadow))
    sys.stdout = recorded
    # typing calls it final; the status row and the caret read it at
    # every write, so it is swapped all the same
    vars(sys)["__stdout__"] = recorded


def hold() -> None:
    """Keep the screen as it stands now, for `held`."""
    if _shadow is not None:
        _shadow.hold()


def held() -> StyleAndTextTuples:
    """The screen as `hold` kept it; none where nothing was recorded."""
    return _shadow.held() if _shadow is not None else []


def _style(char: Any) -> str:
    """A cell's colours and marks as prompt_toolkit spells them."""
    parts = []
    for prefix, color in (("fg:", char.fg), ("bg:", char.bg)):
        if color in _COLORS:
            parts.append(prefix + _COLORS[color])
        elif isinstance(color, str) and re.fullmatch(r"[0-9a-fA-F]{6}", color):
            parts.append(f"{prefix}#{color}")
    marks = ("bold", "italics", "underscore", "strikethrough", "reverse")
    words = ("bold", "italic", "underline", "strike", "reverse")
    parts += [word for mark, word in zip(marks, words, strict=True) if getattr(char, mark)]
    return " ".join(parts)
