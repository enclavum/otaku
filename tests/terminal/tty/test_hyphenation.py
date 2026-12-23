"""Where a word may be divided (`tty.hyphenation`), and the language it is
divided in.

The contract: `find_hyphens` gives the places in a word a hyphen may stand
at in its language, two letters at least left before it and three after;
none for a language with no dictionary, nor one that would respell the
word. `choose_language` takes the language the text tells; a text too
short to tell is read in the last one told, and before any was in the
system's. One text is told one way every time.
"""

import locale
from collections.abc import Iterator

import pytest

from otaku.terminal.tty import hyphenation
from otaku.terminal.tty.hyphenation import choose_language, detect_language, find_hyphens

TEXTS = {
    "de": "Der alte Leuchtturmwärter stieg langsam die Treppe hinab und lauschte dem Wind.",
    "en": "The old keeper went slowly down the stairs and listened to the wind outside.",
    "fr": "Le vieux gardien descendit lentement l'escalier et écouta le vent au dehors.",
}


@pytest.fixture(autouse=True)
def _nothing_told(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """No language told yet, and the system's asked again."""
    monkeypatch.setattr(hyphenation, "_LAST_TOLD", [])
    hyphenation._read_system_language.cache_clear()
    yield
    hyphenation._read_system_language.cache_clear()


class TestFindHyphens:
    def test_a_word_is_divided_by_its_languages_rules(self) -> None:
        assert divide("extraordinary", "en") == "ex-tra-or-di-nary"
        assert divide("Leuchtturmwärter", "de") == "Leucht-turm-wär-ter"

    def test_a_languages_country_picks_its_dictionary(self) -> None:
        assert divide("Leuchtturmwärter", "de_AT") == divide("Leuchtturmwärter", "de")

    def test_two_letters_stay_before_a_hyphen_and_three_after(self) -> None:
        # a-bove and re-al-ly, to the dictionary
        assert find_hyphens("above", "en") == ()
        for word in ("really", "remembering", "extraordinary"):
            assert all(2 <= at <= len(word) - 3 for at in find_hyphens(word, "en")), word

    def test_a_language_with_no_dictionary_divides_nothing(self) -> None:
        for language in ("ja", "xx", ""):
            assert find_hyphens("extraordinary", language) == (), language

    def test_a_division_that_would_respell_the_word_is_left_out(self) -> None:
        # könny-nyen, in Hungarian
        assert find_hyphens("könnyen", "hu") == ()


class TestChooseLanguage:
    def test_a_text_is_read_in_the_language_it_tells(self) -> None:
        for language, text in TEXTS.items():
            assert choose_language(text) == language

    def test_one_text_is_told_one_way_every_time(self) -> None:
        text = TEXTS["de"]
        assert {detect_language.__wrapped__(text) for _ in range(20)} == {"de"}

    def test_a_text_too_short_to_tell_is_read_in_the_last_one_told(self) -> None:
        choose_language(TEXTS["fr"])
        for text in ("Bonjour.", "", "1 2 3 4 5 6 7 8 9 10 11 12"):
            assert detect_language(text) is None, text
            assert choose_language(text) == "fr", text

    def test_before_any_was_told_the_systems_is_read(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # named as POSIX names one, and as Windows does
        for name in ("de_DE", "German_Germany"):
            monkeypatch.setattr(locale, "getlocale", lambda name=name: (name, "UTF-8"))
            hyphenation._read_system_language.cache_clear()
            assert divide("Leuchtturmwärter", choose_language("")) == "Leucht-turm-wär-ter", name

    def test_a_system_that_names_none_is_read_as_english(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(locale, "getlocale", lambda: (None, None))
        assert divide("extraordinary", choose_language("")) == "ex-tra-or-di-nary"


def divide(word: str, language: str) -> str:
    """`word` with a hyphen at every place it may be divided."""
    places = find_hyphens(word, language)
    return "-".join(
        word[start:end] for start, end in zip((0, *places), (*places, len(word)), strict=True)
    )
