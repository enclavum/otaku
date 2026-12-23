"""Keyboard-layout folding, and the block a sent line is drawn as.

`latin_key`'s contract: it returns the Latin character on the same physical
key — a Cyrillic (ЙЦУКЕН) letter maps to its QWERTY twin, anything else
comes back lowercased and otherwise untouched. It works per character, so
a whole typed word folds too.

`user_block`'s: the line behind its marker, its rows broken as the prompt
broke them (`tty.wrap`), each on the band to the terminal's last column —
painted there by an erase, but on a full row, where the erase would take
the row's last letter.
"""

import re

import pytest

from otaku.settings.config import WrapMode
from otaku.terminal.tty import ERASE_TO_END, RESET, cursor, latin_key, user_block, wrap
from otaku.terminal.tty.wrap import set_mode


class TestLatinKey:
    def test_maps_a_cyrillic_letter_to_its_physical_twin(self) -> None:
        assert latin_key("н") == "y"
        assert latin_key("т") == "n"
        assert latin_key("у") == "e"
        assert latin_key("д") == "l"
        assert latin_key("г") == "u"

    def test_lowercases_before_mapping(self) -> None:
        assert latin_key("Н") == "y"
        assert latin_key("E") == "e"

    def test_leaves_latin_untouched(self) -> None:
        assert latin_key("y") == "y"
        assert latin_key("e") == "e"

    def test_leaves_digits_and_punctuation_untouched(self) -> None:
        assert latin_key("3") == "3"
        assert latin_key("/") == "/"

    def test_folds_a_whole_typed_word(self) -> None:
        assert latin_key("нуы") == "yes"
        assert latin_key("тщ") == "no"

    def test_empty_stays_empty(self) -> None:
        assert latin_key("") == ""


class TestUserBlock:
    @pytest.fixture(autouse=True)
    def _narrow(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A terminal of 13 columns, and a wrap mode for one test alone."""
        monkeypatch.setattr(cursor, "terminal_width", lambda: 13)
        monkeypatch.setattr(wrap, "_CURRENT_MODE", [])

    def test_its_rows_are_broken_as_the_prompt_broke_them(self) -> None:
        assert read_block("The lantern guttered") == ["> The lantern guttered"]
        set_mode(WrapMode.WORDS)
        assert read_block("The lantern guttered") == ["> The lantern", "guttered"]
        assert read_block("One.\n\nTwo.") == ["> One.", "> ", "> Two."]

    def test_every_row_is_on_the_band_to_its_end(self) -> None:
        set_mode(WrapMode.WORDS)
        rows = user_block("The old lantern guttered").split("\n")
        band = rows[0].partition("> ")[0]
        assert band and all(row.startswith(band) and row.endswith(RESET) for row in rows)
        assert all(ERASE_TO_END in row for row in rows)

    def test_a_full_row_is_not_erased_past_its_last_letter(self) -> None:
        for mode in (WrapMode.OFF, WrapMode.WORDS):
            set_mode(mode)
            assert ERASE_TO_END not in user_block("The lantern")  # 13 with its marker
            assert ERASE_TO_END in user_block("The lanter")


def read_block(text: str) -> list[str]:
    """The block's rows as printed, no escape in them."""
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", user_block(text)).split("\n")
