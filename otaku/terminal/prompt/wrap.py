"""The line being typed, its rows broken as the sent line's are
(`tty.wrap`, by `/set wrap`). prompt_toolkit cuts at the last column and
has no setting for it, so the line it draws is filled out instead: blanks
to the end of each row a word moves on from — a hyphen before them where
the word is divided — the next row then opening with what moved
(`WordWrapped`). The line itself holds none of it."""

from bisect import bisect_right
from collections.abc import Callable

from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.layout.processors import Processor, Transformation, TransformationInput
from prompt_toolkit.layout.utils import explode_text_fragments
from prompt_toolkit.utils import get_cwidth

from otaku.terminal.tty.cursor import RowTracker
from otaku.terminal.tty.wrap import is_wrapping, wrap_words

# A control character is drawn as two columns (`^I`): one of that width
# stands in for it where the rows are worked out — for a tab, a space.
_AS_DRAWN = {**dict.fromkeys(range(32), "\uff3e"), 0x7F: "\uff3e", ord("\t"): "\u3000"}


class WordWrapped(Processor):
    """The buffer's line with its rows filled out. `prefix` is the prompt's
    text on the line's first row; `can_break` says that text is the
    story's, a space at its end, so the first word may move on to the next
    row — a marker's stays with it."""

    def __init__(self, prefix: Callable[[], str], *, can_break: Callable[[], bool]) -> None:
        self._prefix = prefix
        self._can_break = can_break

    def apply_transformation(self, ti: TransformationInput) -> Transformation:
        if not is_wrapping():
            return Transformation(ti.fragments)
        row = RowTracker(ti.width)
        if ti.lineno == 0:
            row.feed(self._prefix())
        fragments = explode_text_fragments(ti.fragments)
        text = "".join(fragment[1] for fragment in fragments).translate(_AS_DRAWN)
        rows = wrap_words(
            text, row.width, row.column, can_break=ti.lineno == 0 and self._can_break()
        )
        drawn: StyleAndTextTuples = []
        # where each character of the line is drawn, and the caret after them
        places: list[int] = []
        room = 0  # the blanks filling the row the next word moves on from
        for ch in rows:
            at = len(places)
            if ch == "\n":
                room = row.width - row.column
                row.reset()
                continue
            if ch == "-" and text[at].isalpha():
                # the hyphen a word is divided with, none of the line's own
                drawn.append((fragments[at][0], ch))
                row.feed(ch)
                continue
            used = 0
            while text[at] != ch:
                # a space the row had no room for: where the next word opens
                places.append(len(drawn) + min(room, used))
                used += get_cwidth(text[at])
                at += 1
            drawn += [("", " ")] * room
            room = 0
            drawn.append(fragments[at])
            places.append(len(drawn) - 1)
            row.feed(ch)
        places += [len(drawn)] * (len(text) + 1 - len(places))
        return Transformation(
            drawn,
            source_to_display=lambda at: places[min(at, len(text))],
            display_to_source=lambda at: max(0, bisect_right(places, at) - 1),
        )
