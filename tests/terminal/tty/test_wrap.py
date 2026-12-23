"""Where a row of text breaks (`tty.wrap`), read off the screen a terminal
makes of what is printed — an emulated one, `read_screen`.

The contract: `off` leaves every row to the terminal, which cuts at its
last column. `words` moves a word the row has no room for to the next one,
the space before it dropped where the row has no room for that either;
`hyphens` divides the word where its language allows it, a hyphen closing
the row, and moves it whole where it allows none. A word with nowhere to
move — a row's first, one longer than a row — is the terminal's to cut.
Nothing of the text is lost, and each row carries the style it goes on in.

Text still arriving (`WordWrap.feed`) is printed letter by letter, never a
word held back: one that reaches the row's end is taken back from where it
breaks. In `words` its rows end as the whole text's (`wrap_words`),
however it was cut into pieces; in `hyphens` a word is divided by the
letters it has by then. The ledger's simulation of the cursor
(`RowTracker`) follows both.
"""

import random
import re

import pyte
import pytest

from otaku.settings.config import WrapMode
from otaku.terminal.tty import DIM, RESET, hyphenation, wrap
from otaku.terminal.tty.cursor import RowTracker
from otaku.terminal.tty.wrap import WordWrap, is_wrapping, set_mode, wrap_words

_ESCAPE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
GERMAN = "Der alte Leuchtturmwärter stieg langsam die Treppe hinab und lauschte dem Wind."


@pytest.fixture(autouse=True)
def _own_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """No mode set yet, and a text too short to tell its language read as
    English: neither is left to the tests after."""
    monkeypatch.setattr(wrap, "_CURRENT_MODE", [])
    monkeypatch.setattr(hyphenation, "_LAST_TOLD", ["en"])


class TestOff:
    def test_nothing_is_broken_until_a_mode_is_set(self) -> None:
        assert not is_wrapping()
        assert wrap_words("The lantern guttered", 12) == "The lantern guttered"

    def test_off_prints_the_text_as_it_came(self) -> None:
        set_mode(WrapMode.OFF)
        text = f"The {DIM}lantern{RESET} guttered\tand  \n went out"
        assert not is_wrapping()
        assert wrap_words(text, 12) == text
        assert arrive(text, 12, chunk=3) == text


class TestWords:
    @pytest.fixture(autouse=True)
    def _words(self, _own_state: None) -> None:
        set_mode(WrapMode.WORDS)

    def test_a_word_the_row_has_no_room_for_opens_the_next(self) -> None:
        assert is_wrapping()
        assert read_rows("The lantern guttered", 12) == ["The lantern", "guttered"]

    def test_a_word_ending_on_the_last_column_stays(self) -> None:
        assert read_rows("The lantern guttered", 11) == ["The lantern", "guttered"]
        assert read_rows("The lantern", 11) == ["The lantern"]

    def test_no_row_opens_with_the_space_the_last_had_no_room_for(self) -> None:
        for gap in (" ", "  ", "     "):
            assert read_rows(f"The lantern{gap}guttered", 11) == ["The lantern", "guttered"]

    def test_the_texts_own_breaks_and_indents_stay(self) -> None:
        assert read_rows("One.\n\n  Two.\n", 12) == ["One.", "", "  Two."]

    def test_a_word_longer_than_a_row_is_cut(self) -> None:
        assert read_rows("x" * 25, 10) == ["x" * 10, "x" * 10, "x" * 5]

    def test_a_row_breaks_between_wide_characters(self) -> None:
        assert read_rows("雨が降る", 5) == ["雨が", "降る"]

    def test_a_no_break_space_holds_its_words_together(self) -> None:
        assert read_rows("Room no.\u00a014 is", 10) == ["Room", "no.\u00a014 is"]

    def test_text_goes_on_from_the_column_it_is_given(self) -> None:
        # the first word moves on only where a space stands before it
        assert read_rows("lantern", 10, column=5) == ["#####lante", "rn"]
        assert read_rows("lantern", 10, column=5, can_break=True) == ["#####", "lantern"]
        assert read_rows(" lantern", 10, column=5) == ["#####", "lantern"]
        # after a full row the text is on the next one: no space opens it
        assert read_rows(" lantern", 10, column=10) == ["#" * 10, "lantern"]

    def test_every_row_says_the_style_it_goes_on_in(self) -> None:
        text = f"{DIM}The lantern guttered{RESET} out"
        for printed in (wrap_words(text, 12), arrive(text, 12, chunk=1)):
            assert printed.split("\n")[-1].startswith(DIM)
            assert printed.split("\n")[-1].endswith(f"{RESET} out")


class TestHyphens:
    @pytest.fixture(autouse=True)
    def _hyphens(self, _own_state: None) -> None:
        set_mode(WrapMode.HYPHENS)

    def test_a_word_is_divided_at_the_last_place_the_row_has_room_for(self) -> None:
        # Leucht-turm-wär-ter, the hyphen counted
        assert read_rows(GERMAN, 20)[:2] == ["Der alte Leuchtturm-", "wärter stieg langsam"]
        assert read_rows(GERMAN, 19)[:2] == ["Der alte Leucht-", "turmwärter stieg"]

    def test_a_word_no_place_of_which_fits_moves_whole(self) -> None:
        hyphenation._LAST_TOLD[:] = ["de"]
        assert read_rows("Der alte Leuchtturm", 16) == ["Der alte Leucht-", "turm"]
        assert read_rows("Der alte Leuchtturm", 15) == ["Der alte", "Leuchtturm"]

    def test_a_row_may_break_after_a_words_own_dash_with_none_added(self) -> None:
        assert read_rows("It was half-lit", 13) == ["It was half-", "lit"]

    def test_what_is_no_word_is_never_divided(self) -> None:
        for text in ("example.com/extraordinary", "extraordinary_2", "1234567890123456789012345"):
            assert read_rows(f"See it: {text}", len(text)) == ["See it:", text]

    def test_punctuation_stays_on_its_word(self) -> None:
        assert read_rows("How “extraordinary,” they said", 12) == [
            "How “extra-",
            "ordinary,”",
            "they said",
        ]


class TestArriving:
    """`feed`: text on its way, a few letters at a time."""

    def test_every_letter_shows_the_moment_it_arrives(self) -> None:
        for mode in (WrapMode.WORDS, WrapMode.HYPHENS):
            set_mode(mode)
            laid_out = WordWrap(14)
            printed = ""
            for end, ch in enumerate(GERMAN, 1):
                printed += laid_out.feed(ch)
                shown = re.sub(r"[\s-]", "", "".join(read_screen(printed, 14)))
                assert shown == GERMAN[:end].replace(" ", ""), GERMAN[:end]

    def test_its_rows_end_as_the_whole_texts_however_it_is_cut(self) -> None:
        set_mode(WrapMode.WORDS)
        text = f"The {DIM}lantern guttered{RESET} and\tdied, 雨が降る.\n\n  “Going?” " + "x" * 30
        for width in (9, 12, 20):
            for chunk in (1, 2, 5, 13):
                assert read_screen(arrive(text, width, chunk=chunk), width) == read_rows(
                    text, width
                )

    def test_a_full_row_keeps_its_last_letter_as_the_next_word_moves(self) -> None:
        set_mode(WrapMode.WORDS)
        assert read_screen(arrive("The lantern guttered", 11, chunk=1), 11) == [
            "The lantern",
            "guttered",
        ]

    def test_a_word_is_divided_by_the_letters_it_has_at_the_edge(self) -> None:
        # "Leuchtturmwä" by then: too few letters after "turm" to divide there
        set_mode(WrapMode.HYPHENS)
        hyphenation._LAST_TOLD[:] = ["de"]
        assert read_rows(GERMAN, 20)[0] == "Der alte Leuchtturm-"
        shown = read_screen(arrive(GERMAN, 20, chunk=1), 20)
        assert shown[:2] == ["Der alte Leucht-", "turmwärter stieg"]

    def test_a_place_begins_the_text_anew_from_its_column(self) -> None:
        set_mode(WrapMode.WORDS)
        laid_out = WordWrap(10)
        laid_out.feed("The lan")
        laid_out.place(5)
        assert laid_out.feed(" lantern").endswith("\nlantern")


class TestAnyText:
    """What holds for every text: random ones, the same each run."""

    WORDS = (
        "a",
        "the",
        "lantern",
        "“Going,”",
        "extraordinary",
        f"{DIM}dimmed{RESET}",
        "remembering",
    )

    def test_no_word_is_cut_and_none_is_lost(self) -> None:
        for mode in (WrapMode.WORDS, WrapMode.HYPHENS):
            set_mode(mode)
            for text, width, chunk in self.make_texts():
                for printed in (wrap_words(text, width), arrive(text, width, chunk=chunk)):
                    read = "\n".join(read_screen(printed, width))
                    if mode is WrapMode.HYPHENS:
                        read = read.replace("-\n", "")
                    assert read.split() == _ESCAPE.sub("", text).split(), (mode, text, width)

    def test_the_cursor_is_where_the_simulation_says(self) -> None:
        for mode in WrapMode:
            set_mode(mode)
            for text, width, chunk in self.make_texts():
                for printed in (wrap_words(text, width), arrive(text, width, chunk=chunk)):
                    tracker = RowTracker(width)
                    tracker.feed(printed)
                    cursor = emulate(printed, width).cursor
                    at = (tracker.rows, tracker.column)
                    assert at == (cursor.y, cursor.x), (mode, text, width)

    def make_texts(self) -> list[tuple[str, int, int]]:
        """Texts, each with a width no word of it is wider than and the
        size of the pieces it arrives in."""
        picks = random.Random(11)
        return [
            (
                "".join(
                    picks.choice(self.WORDS) + picks.choice((" ", " ", " ", "  ", "\n", "\n\n"))
                    for _ in range(picks.randint(1, 9))
                ),
                picks.choice((14, 20, 31)),
                picks.randint(1, 5),
            )
            for _ in range(150)
        ]


def read_rows(text: str, width: int, *, column: int = 0, can_break: bool = False) -> list[str]:
    """The rows `text` takes, whole, begun at `column` of the first, past
    as many `#`."""
    return read_screen("#" * column + wrap_words(text, width, column, can_break=can_break), width)


def arrive(text: str, width: int, *, chunk: int) -> str:
    """What is printed for `text` arriving `chunk` characters at a time, an
    escape whole, as the typesetter writes one."""
    laid_out = WordWrap(width)
    pieces = re.findall(rf"{_ESCAPE.pattern}|.", text, re.S)
    return "".join(
        laid_out.feed("".join(pieces[at : at + chunk])) for at in range(0, len(pieces), chunk)
    )


def read_screen(printed: str, width: int) -> list[str]:
    """The rows a terminal `width` columns wide shows, down to the last
    written one."""
    shown = [row.rstrip(" ") for row in emulate(printed, width).display]
    while shown and not shown[-1]:
        shown.pop()
    return shown


def emulate(printed: str, width: int) -> pyte.Screen:
    terminal = pyte.Screen(width, 40)
    terminal.set_mode(pyte.modes.LNM)  # a newline returns to the first column, as a tty's does
    pyte.Stream(terminal).feed(printed)
    return terminal
