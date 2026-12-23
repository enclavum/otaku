"""Where a row of the story's text breaks, and of the line being typed
(`prompt.wrap`), as the reader set it (`/set wrap`, `set_mode`): at
the terminal's last column, mid-word, as a terminal left to itself cuts;
between words; or inside a word too, with a hyphen where its language
allows one (`hyphenation`). One rule for all of it (`WordWrap`), so a line
keeps its rows from the typing to the last echo of it."""

import re
from typing import TextIO

from prompt_toolkit.utils import get_cwidth

from otaku.terminal.api.settings import WrapMode
from otaku.terminal.tty import ERASE_TO_END, GOTO_COLUMN, RESET
from otaku.terminal.tty.hyphenation import choose_language, find_hyphens

_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# An escape whole, or one character.
_PIECE = re.compile(rf"{_ESCAPE.pattern}|.", re.DOTALL)
# The spaces that hold two words together: no row breaks at one.
_NO_BREAK_SPACES = "\u00a0\u2007\u202f"
_TAB_STOP = 8
# The letters of an arriving text its language is told by, the last ones.
_TELLING = 1000

# What may be divided: letters, joined by nothing but apostrophes and
# dashes, inside any punctuation — never an address, a number, a markup.
_LETTERS = r"[^\W\d_]+"
_DASHES = "[-\u2010\u2013\u2014]+"
_DIVISIBLE = re.compile(rf"\W*{_LETTERS}(?:(?:['\u2019]|{_DASHES}){_LETTERS})*\W*")
_RUN = re.compile(_LETTERS)
# A dash between letters: a row may break after it, no hyphen added.
_DASH = re.compile(rf"(?<=[^\W\d_]){_DASHES}(?=[^\W\d_])")

# The mode in force (`set_mode`); empty until a session has started.
_CURRENT_MODE: list[WrapMode] = []


def set_mode(mode: WrapMode) -> None:
    """Settle how rows break from here on: at the launch, and as `/set
    wrap` changes it. What is on screen stays as it was drawn."""
    _CURRENT_MODE[:] = [mode]


def is_wrapping() -> bool:
    """Whether rows are broken here at all, or left to the terminal."""
    return _get_mode() is not WrapMode.OFF


class WordWrap:
    """Text laid out in rows of `width`: each call returns what to print for
    the text it is given, `lay_out` for text at hand, its words whole,
    `feed` for text still arriving, a letter at a time — the word that
    reaches the row's end is then taken back from where it breaks, and goes
    on in the next row, in the one write.

    A row breaks at a space, dropped where the row has no room for it, or
    on either side of a wide character (Chinese, Japanese, Korean, an
    emoji), and the style in force is said again on the next, so a row
    carries its own. A word with nowhere to move — a row's first, one
    longer than a row — is the terminal's to cut.

    The text begins at `column` of its row, `width` being a full one: the
    terminal has moved on from it, or is about to, so no newline is
    written there. `can_break` says a space stands before that column, so
    the first word may move to the next row; else it stays with what
    stands before it (the prompt's marker)."""

    def __init__(self, width: int, column: int = 0, *, can_break: bool = False) -> None:
        self._mode = _get_mode()
        self._text = ""  # what the language is told by: the text at hand, or the last to arrive
        self._language: str | None = None  # told once a word is to be divided, and as text arrives
        self._width = max(1, width)
        self._style = ""  # the escapes in force where the printed text ends
        self.place(column, can_break=can_break)

    def place(self, column: int, *, can_break: bool = False) -> None:
        """The text goes on from `column`: the cursor was moved there."""
        self._column = column if column < self._width else 0
        self._continued = column >= self._width  # on from a full row: no space opens this one
        self._bare = self._column == 0  # nothing but spaces stands on the row
        self._can_break = can_break and not self._bare  # the next word may move to the next row
        self._word = ""  # the word under way as printed, the escapes inside it with it

    def feed(self, text: str) -> str:
        if self._mode is WrapMode.OFF:
            return text
        self._text = (self._text + _strip(text))[-_TELLING:]
        self._language = None
        return "".join(self._take(piece) for piece in _PIECE.findall(text))

    def lay_out(self, text: str) -> str:
        if self._mode is WrapMode.OFF:
            return text
        self._text = _strip(text)
        self._language = None
        out = []
        self._word = word = ""
        for piece in _PIECE.findall(text):
            if _is_word_end(piece):
                out += [self._put_word(word), self._take(piece)]
                word = ""
            else:
                word += piece
        return "".join([*out, self._put_word(word)])

    # ---------- a piece at a time ----------

    def _take(self, piece: str) -> str:
        if len(piece) > 1:
            self._style = _restyle(self._style, piece)
            self._word += piece if self._word else ""
            return piece
        if not _is_word_end(piece):
            return self._take_letter(piece)
        self._word = ""
        if piece == "\n":
            self.place(0)
            return piece
        if _is_space(piece):
            return self._take_space(piece)
        return self._take_wide(piece)

    def _take_letter(self, ch: str) -> str:
        if not _count_columns(ch):  # it joins the letter before it
            self._word += ch if self._word else ""
            return ch
        if not self._word:
            self._word_column, self._word_style = self._column, self._style
            self._word_can_move, self._can_break = self._can_break, False
        self._word += ch
        self._continued = self._bare = False
        if self._column < self._width or not self._word_can_move:
            self._advance(1)
            return ch
        self._word_can_move = False
        head, hyphen, rest = self._split(self._word, self._word_column)
        style = _restyle(self._word_style, head)
        taken_back = ""
        at = self._word_column + _count_columns(_strip(head))
        if self._column > at:
            taken_back = f"{GOTO_COLUMN.format(at + 1)}{ERASE_TO_END}{RESET}{style}"
        self._column = _count_columns(_strip(rest))
        return f"{taken_back}{hyphen}\n{style}{rest}"

    def _take_space(self, ch: str) -> str:
        if self._continued:
            return ""
        if ch == "\t":
            ch = " " * (_TAB_STOP - self._column % _TAB_STOP)
        self._can_break = not self._bare
        room = self._width - self._column
        while _count_columns(ch) > room:
            ch = ch[:-1]
        self._column += _count_columns(ch)
        return ch

    def _take_wide(self, ch: str) -> str:
        width = _count_columns(ch)
        out = ""
        if self._column + width > self._width:
            out = f"\n{self._style}"
            self._column = 0
        self._column += width
        self._continued = self._bare = False
        self._can_break = True
        return out + ch

    # ---------- a word at a time ----------

    def _put_word(self, word: str) -> str:
        """`word`, whole, the escapes around it with it: on the row, on the
        next, or on both."""
        width = _count_columns(_strip(word))
        if width:
            can_move, self._can_break = self._can_break, False
            self._continued = self._bare = False
            if can_move and self._column + width > self._width:
                head, hyphen, rest = self._split(word, self._column)
                style = _restyle(self._style, head)
                word = f"{head}{hyphen}\n{style}{rest}"
                self._column = 0
                width = _count_columns(_strip(rest))
            self._advance(width)
        self._style = _restyle(self._style, word)
        return word

    def _split(self, word: str, column: int) -> tuple[str, str, str]:
        """What of `word`, begun at `column`, stays on the row, the hyphen
        after it, and what goes to the next: all of it, unless it may be
        divided."""
        at, hyphen = 0, ""
        if self._mode is WrapMode.HYPHENS:
            at, hyphen = self._find_division(_strip(word), self._width - column)
        # `at` counts the characters: the escapes among them are passed over
        characters = [piece for piece in _PIECE.finditer(word) if len(piece.group()) == 1]
        cut = characters[at - 1].end() if at else 0
        return word[:cut], hyphen, word[cut:]

    def _find_division(self, word: str, room: int) -> tuple[int, str]:
        """The last place `word` may be divided at with its head, and the
        hyphen it takes, in `room` columns; 0 for none."""
        if not _DIVISIBLE.fullmatch(word):
            return 0, ""
        if self._language is None:
            self._language = choose_language(self._text)
        places = [(dash.end(), "") for dash in _DASH.finditer(word)]
        for run in _RUN.finditer(word):
            hyphens = find_hyphens(run.group(), self._language)
            places += [(run.start() + at, "-") for at in hyphens]
        fitting = [
            (at, hyphen) for at, hyphen in places if _count_columns(word[:at]) + len(hyphen) <= room
        ]
        return max(fitting, default=(0, ""))

    def _advance(self, width: int) -> None:
        """The cursor moved `width` letters on, past a full row by the
        terminal's own wrap."""
        self._column += width
        if self._column > self._width:
            self._column = (self._column - 1) % self._width + 1


class WrappedOut:
    """The file-like a typesetter prints through where its text is laid out
    as it streams: as it arrives, or whole, what comes between `hold` and
    `release`."""

    def __init__(self, out: TextIO, width: int, column: int = 0) -> None:
        self._out = out
        self._wrap = WordWrap(width, column)
        self._held: str | None = None

    def write(self, text: str) -> int:
        if self._held is not None:
            self._held += text
        elif placed := self._wrap.feed(text):
            self._out.write(placed)
        return len(text)

    def flush(self) -> None:
        self._out.flush()

    def place(self, column: int) -> None:
        self._wrap.place(column)

    def hold(self) -> None:
        self._held = ""

    def release(self) -> None:
        held, self._held = self._held, None
        if held:
            self._out.write(self._wrap.lay_out(held))


def wrap_words(text: str, width: int, column: int = 0, *, can_break: bool = False) -> str:
    """`text` alone, laid out (`WordWrap.lay_out`)."""
    return WordWrap(width, column, can_break=can_break).lay_out(text)


def _get_mode() -> WrapMode:
    return _CURRENT_MODE[0] if _CURRENT_MODE else WrapMode.OFF


def _is_space(ch: str) -> bool:
    return ch.isspace() and ch not in _NO_BREAK_SPACES


def _is_word_end(piece: str) -> bool:
    """Whether a row may break at `piece` — a space, a newline, a wide
    character — so no word runs through it."""
    return len(piece) == 1 and (_is_space(piece) or get_cwidth(piece) > 1)


def _restyle(style: str, text: str) -> str:
    """The escapes in force after `text`, `style` those before it."""
    for escape in _ESCAPE.findall(text):
        style = "" if escape == RESET else style + escape
    return style


def _strip(text: str) -> str:
    return _ESCAPE.sub("", text)


def _count_columns(text: str) -> int:
    return sum(max(0, get_cwidth(ch)) for ch in text)
