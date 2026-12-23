"""Where a word may be divided: `find_hyphens`, over the dictionaries of
`pyphen`, and which of them a text is divided by (`choose_language`): its
own language's, told by `langdetect`."""

import functools
import locale

import langdetect  # type: ignore[import-untyped]
import pyphen  # type: ignore[import-untyped]

# The letters a hyphen leaves at least on either side of it.
_BEFORE, _AFTER = 2, 3
# The words a text holds at least for its language to be told: under it the
# detection guesses, and is sure of its guess.
_ENOUGH_WORDS = 10
# The dictionary of a language that goes by another name, or has several.
_DICTIONARIES = {"de": "de_DE", "en": "en_US", "no": "nb_NO"}

# The language last told, for a text too short to tell its own; empty
# until one is.
_LAST_TOLD: list[str] = []


@functools.lru_cache(maxsize=4096)
def find_hyphens(letters: str, language: str) -> tuple[int, ...]:
    """The places in `letters`, a word without its punctuation, a hyphen may
    stand at: the number of letters before each. None in a language with
    no dictionary."""
    name = _find_dictionary(language)
    if name is None:
        return ()
    found = pyphen.Pyphen(lang=name, left=_BEFORE, right=_AFTER).positions(letters)
    # one whose division respells the word carries how; left out
    return tuple(int(place) for place in found if place.data is None)


def choose_language(text: str) -> str:
    """The language `text` is divided in: the one it tells, else the last
    one told, else the system's."""
    told = detect_language(text)
    if told is not None:
        _LAST_TOLD[:] = [told]
    return _LAST_TOLD[0] if _LAST_TOLD else _read_system_language()


@functools.lru_cache(maxsize=64)
def detect_language(text: str) -> str | None:
    """The language `text` is written in, by its code; None for too few
    words to tell."""
    if len(text.split()) < _ENOUGH_WORDS:
        return None
    # it samples the text at random: seeded, one text is told one way
    langdetect.DetectorFactory.seed = 0
    try:
        return str(langdetect.detect(text))
    except langdetect.LangDetectException:  # no letters in it
        return None


@functools.cache
def _find_dictionary(language: str) -> str | None:
    """The dictionary a language's code names — "de", "de_AT" — or None."""
    code = language.strip().lower()
    found: str | None = pyphen.language_fallback(_DICTIONARIES.get(code, code))
    return found


@functools.cache
def _read_system_language() -> str:
    """The system's language, named as Windows names one ("German_Germany")
    or as the rest do; English where it says none."""
    name = locale.getlocale()[0] or "en"
    code = locale.normalize(name.split("_")[0]).split("_")[0]
    return name if _find_dictionary(name) is not None else code
