"""The line being typed, its rows broken as the sent line's are
(`prompt.wrap`).

The prompt cuts what it draws at the last column, so the contract is what
that cut makes: rows equal to the ones the line takes once sent
(`tty.wrap`), after whatever the prompt draws before it on its first row.
The caret stands on the letter it stands on in the line, wherever that
letter was moved to, and a column on screen leads back to its letter. In
`off` the line is drawn as typed.
"""

import random

import pytest
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.layout.processors import Transformation, TransformationInput

from otaku.settings.config import WrapMode
from otaku.terminal.prompt.wrap import WordWrapped
from otaku.terminal.tty import hyphenation, wrap
from otaku.terminal.tty.wrap import set_mode, wrap_words

MARKER = "> "


@pytest.fixture(autouse=True)
def _own_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """The mode, and the language of a line too short to tell its own, for
    one test alone."""
    monkeypatch.setattr(wrap, "_CURRENT_MODE", [])
    monkeypatch.setattr(hyphenation, "_LAST_TOLD", ["en"])


class TestRows:
    def test_off_draws_the_line_as_typed(self) -> None:
        set_mode(WrapMode.OFF)
        typed: StyleAndTextTuples = [("bold", "The lantern "), ("", "guttered")]
        assert draw(typed, 12).fragments == typed

    def test_a_word_the_row_has_no_room_for_opens_the_next(self) -> None:
        set_mode(WrapMode.WORDS)
        assert read_rows("The lantern guttered", 14) == ["> The lantern", "guttered"]

    def test_a_divided_words_hyphen_is_drawn_and_not_typed(self) -> None:
        set_mode(WrapMode.HYPHENS)
        assert read_rows("How extraordinary", 14) == ["> How extraor-", "dinary"]
        drawn = draw([("", "How extraordinary")], 14)
        assert [drawn.source_to_display(at) for at in (10, 11)] == [10, 12]

    def test_a_line_under_the_first_has_no_marker_before_it(self) -> None:
        set_mode(WrapMode.WORDS)
        drawn = read_text(draw([("", "The lantern guttered")], 11, lineno=1))
        assert cut(drawn, 11) == ["The lantern", "guttered"]

    def test_the_first_word_moves_on_only_from_the_storys_text(self) -> None:
        # story mode's prompt stands in the text's own last row
        set_mode(WrapMode.WORDS)
        tail = "She said "
        assert read_rows("lantern", 12, prefix=tail, can_break=True) == ["She said", "lantern"]
        assert read_rows("lantern", 12, prefix=tail) == ["She said lan", "tern"]

    def test_a_word_moved_keeps_its_style(self) -> None:
        set_mode(WrapMode.WORDS)
        drawn = draw([("", "The lantern "), ("bold", "guttered")], 14)
        bold = "".join(text for style, text, *_ in drawn.fragments if style == "bold")
        assert bold == "guttered"


class TestCaret:
    def test_it_stands_on_its_letter_and_a_letter_leads_back_to_it(self) -> None:
        for mode, text, width in make_lines():
            set_mode(mode)
            drawn = draw([("", text)], width)
            shown = read_text(drawn)
            for at, ch in enumerate(text):
                if ch != " ":
                    place = drawn.source_to_display(at)
                    assert shown[place] == ch, (mode, text, width, at)
                    assert drawn.display_to_source(place) == at, (mode, text, width, at)

    def test_it_never_goes_back_as_the_line_goes_on(self) -> None:
        for mode, text, width in make_lines():
            set_mode(mode)
            drawn = draw([("", text)], width)
            places = [drawn.source_to_display(at) for at in range(len(text) + 1)]
            assert places == sorted(places), (mode, text, width)
            assert places[-1] <= len(read_text(drawn)), (mode, text, width)


class TestAnyLine:
    def test_the_line_typed_takes_the_rows_it_takes_once_sent(self) -> None:
        for mode, text, width in make_lines():
            set_mode(mode)
            sent = MARKER + wrap_words(text, width, len(MARKER))
            expected = [row for line in sent.split("\n") for row in cut(line, width)]
            assert read_rows(text, width) == expected, (mode, text, width)


def draw(
    typed: StyleAndTextTuples,
    width: int,
    *,
    prefix: str = MARKER,
    can_break: bool = False,
    lineno: int = 0,
) -> Transformation:
    """The line as the prompt draws it after `prefix`."""
    text = "".join(fragment[1] for fragment in typed)
    drawn_as_typed = TransformationInput(
        None,  # type: ignore[arg-type]  # the control, which a line's rows never ask
        Document("\n" * lineno + text),
        lineno,
        lambda at: at,
        typed,
        width,
        1,
    )
    processor = WordWrapped(lambda: prefix, can_break=lambda: can_break)
    return processor.apply_transformation(drawn_as_typed)


def read_rows(text: str, width: int, *, prefix: str = MARKER, can_break: bool = False) -> list[str]:
    """The prompt's rows on screen, `prefix` opening the first."""
    drawn = draw([("", text)], width, prefix=prefix, can_break=can_break)
    return cut(prefix + read_text(drawn), width)


def read_text(drawn: Transformation) -> str:
    return "".join(fragment[1] for fragment in drawn.fragments)


def cut(line: str, width: int) -> list[str]:
    """`line` as the prompt cuts it, at every last column."""
    return [line[at : at + width].rstrip(" ") for at in range(0, max(1, len(line)), width)]


def make_lines() -> list[tuple[WrapMode, str, int]]:
    """Random lines, the same each run, each in a mode and at a width."""
    picks = random.Random(7)
    words = (
        "a",
        "the",
        "lantern",
        "half-lit",
        "“Going,”",
        "extraordinary",
        "x" * 25,
        "remembering",
    )
    return [
        (
            picks.choice((WrapMode.WORDS, WrapMode.HYPHENS)),
            " ".join(picks.choices(words, k=picks.randint(1, 9))),
            picks.choice((13, 20, 31)),
        )
        for _ in range(300)
    ]
