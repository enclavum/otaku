"""Character cards as context material: a card's `CharacterProfile`,
normalized, and its TOML — a library card's, or a story character's copy,
which adds the persona it binds — written and read back in ONE place
(`to_toml`, `from_toml`), the name always the row's own; macro binding;
the wire block
composed back out of a story character's profile, and what a card
injects besides its block (`card_injections`). FILE decoding (PNG
chunks, JSON) lives with the other wild formats, in
`backend.formats.cards`; this module never touches bytes.
`{{char}}`/`{{user}}` macros stay unbound until `bind` applies the names
only the import knows. Everything here is pure, over strings.
"""

import json
import re
import tomllib
from dataclasses import dataclass, fields
from typing import Any, Self

from otaku.context.injections import Injection
from otaku.store.story import InjectionPosition

# The macro spellings the corpus actually uses: `{{char}}`/`{{user}}` in
# any case, and the TavernAI-era `<BOT>`/`<USER>`.
_CHAR_MACRO = re.compile(r"\{\{\s*char\s*\}\}|<BOT>", re.IGNORECASE)
_USER_MACRO = re.compile(r"\{\{\s*user\s*\}\}|<USER>", re.IGNORECASE)
# SillyTavern's stand-in, in a card's system prompt, for the prompt the
# card's replaces: here a card's joins the story's instead, so it stands
# for nothing.
_ORIGINAL_MACRO = re.compile(r"\{\{\s*original\s*\}\}", re.IGNORECASE)
# The reminder's key as a copy of 0.7.0 and before holds it — read as
# `reminder`, and answering "" where a template still names it: the
# reminder rides on its own now.
_RETIRED_REMINDER = "depth_note"
# The card template's `{field}` holes (`card_to_wire`).
_PLACEHOLDER = re.compile(r"\{(\w+)\}")
# What a card block fills that is not the card's own text: its name, the
# player's, and the reminder's depth, a number always set.
_NOT_FIELDS = ("name", "user", "reminder_depth", _RETIRED_REMINDER)
# A character past U+FFFF as 0.7.0 and 0.8.0 wrote it in a basic string: a
# JSON surrogate pair, which TOML refuses — re-paired as it is read.
_SURROGATE_PAIR = re.compile(r"(?<!\\)\\u(d[89ab][0-9a-f]{2})\\u(d[c-f][0-9a-f]{2})", re.I)

# Who made what a card brings into a story — its character, its row,
# its greeting — as `provider` records it (`schema`): the card, no model.
CARD_PROVIDER = "card"


@dataclass(frozen=True)
class CharacterProfile:
    """Who a character is, as a card says it: its name and the card's
    fields, normalized — what a library card and a story character's copy
    each keep as TOML (their `profile` columns) — and, in a story's copy,
    who `{{user}}` binds to there. `name` is the only required field;
    text fields keep their macros."""

    name: str
    # The persona a story brought the card in with; "" in the library, which
    # binds nobody: a story's, not the card's to say.
    user: str = ""
    description: str = ""
    personality: str = ""
    scenario: str = ""
    greeting: str = ""  # first_mes: the character's opening line
    alternate_greetings: tuple[str, ...] = ()
    examples: tuple[str, ...] = ()  # mes_example, split on <START>
    # A standing behavioural rule, sent on its own before the reader's
    # `reminder_depth`-th message from the end (1 the newest).
    reminder: str = ""
    reminder_depth: int = 2
    system_prompt: str = ""  # joined to the story's system message
    # Stored for later, sent nowhere.
    post_history_instructions: str = ""
    creator_notes: str = ""
    file_name: str = ""  # the source file's name, reference only

    @classmethod
    def from_toml(cls, toml_text: str, *, name: str) -> Self:
        """The profile a TOML text holds — a library card's or a story
        character's copy alike — under `name`, its row's: every key of the
        profile's vocabulary but the name read back, a list as a tuple,
        `depth_note` as the reminder 0.7.0 and before wrote, a character
        past U+FFFF those versions escaped as a surrogate pair read as the
        character (`read_toml`); anything else (the `name` line a copy before
        0.8.0 carries, a key a later feature added) left out. Raises
        `tomllib.TOMLDecodeError` for a text that is no TOML."""
        data = read_toml(toml_text) if toml_text else {}
        values: dict[str, Any] = {}
        for field in fields(cls):
            value = data.get(field.name)
            if field.name == "reminder" and value is None:
                value = data.get(_RETIRED_REMINDER)
            if field.name == "name" or value is None:
                continue
            if isinstance(value, str):
                values[field.name] = value
            elif isinstance(value, list):
                values[field.name] = tuple(str(item) for item in value)
            elif isinstance(value, int) and not isinstance(value, bool):
                values[field.name] = value
        return cls(name=name, **values)

    def to_toml(self) -> str:
        """The profile as user-readable TOML, "the fields the prompt was
        built from": every non-empty field but the name, which its row
        keeps, macros intact, so a later feature can re-compose or re-bind
        — a story's `user` first where it binds one. One blank line between
        fields, so it reads in the lore view. Round-trips through
        `from_toml` field for field. Edge-clean: no trailing newline, so it
        is exactly what a document round-trip (which trims body edges)
        gives back."""
        lines = _field_pairs(self)
        if self.user:
            lines = [_toml_pair("user", self.user), *lines]
        return "\n\n".join(lines)


def bind(text: str, *, char: str, user: str) -> str:
    """The name macros resolved — `{{char}}`/`<BOT>` to the character,
    `{{user}}`/`<USER>` to the player, case-insensitively — and
    `{{original}}` to nothing. Anything else in braces is left as
    written."""
    named = _CHAR_MACRO.sub(char.replace("\\", r"\\"), _ORIGINAL_MACRO.sub("", text))
    return _USER_MACRO.sub(user.replace("\\", r"\\"), named)


def card_injections(toml_text: str, *, char: str) -> tuple[Injection, Injection]:
    """What a card asks of the request besides its own row, read from a
    story character's profile: its system prompt, joined to the story's
    system message, and its reminder, sent before the reader's
    `reminder_depth`-th message from the end, a depth below 1 read as 1 —
    each bound to `char`, the character's name, and the profile's `user`,
    and trimmed; empty (so not sent) where the card has none. Raises
    `tomllib.TOMLDecodeError` for a text that is no TOML."""
    card = CharacterProfile.from_toml(toml_text, name=char)
    user = card.user
    return (
        Injection(
            f"{char}'s system prompt",
            bind(card.system_prompt, char=char, user=user).strip(),
            InjectionPosition(),
        ),
        Injection(
            f"{char}'s reminder",
            bind(card.reminder, char=char, user=user).strip(),
            InjectionPosition(max(1, card.reminder_depth)),
        ),
    )


def card_to_wire(toml_text: str, template: str, template_empty: str, *, char: str) -> str:
    """What a card row sends: the template's `{field}` placeholders
    filled from the story character's profile, `{name}` with `char` — its
    name — and every text bound to it and to the profile's `user` on the
    way — at WIRE time, so a correction to the profile reaches every
    future request. One pass, so braces inside
    card text are never re-read as placeholders; a template line whose
    placeholders ALL came up empty is dropped — a card without a
    scenario ships no dangling `Scenario:` label. Where the template
    names the card's fields and none of them came up, the block is
    `template_empty` instead: its name, and no label introducing
    nothing."""
    data = read_toml(toml_text)
    user = str(data.get("user", ""))
    # Every card field answers, empty when the profile omitted it — an
    # absent scenario must drop its template line, not survive as a
    # literal `{scenario}`. Only names outside the card's vocabulary are
    # left as written, a key of the text's own among them.
    values: dict[str, str] = {field.name: "" for field in fields(CharacterProfile)}
    values["user"] = user
    for key, value in data.items():
        if key not in values:
            continue
        if isinstance(value, str):
            values[key] = bind(value, char=char, user=user)
        elif isinstance(value, list):
            joined = "\n\n".join(str(item) for item in value)
            values[key] = bind(joined, char=char, user=user)
        elif isinstance(value, int) and not isinstance(value, bool):
            values[key] = str(value)
    values["name"] = char
    values[_RETIRED_REMINDER] = ""

    def fill(text: str) -> str:
        return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), text)

    out = []
    # the card's own fields the template names, and whether one came up
    fielded = shown = False
    for line in template.split("\n"):
        holes = _PLACEHOLDER.findall(line)
        known = [name for name in holes if name in values]
        own = [name for name in known if name not in _NOT_FIELDS]
        fielded = fielded or bool(own)
        if known and all(not values[name].strip() for name in known):
            continue
        shown = shown or any(values[name].strip() for name in own)
        out.append(fill(line))
    return fill(template_empty) if fielded and not shown else "\n".join(out)


def read_toml(toml_text: str) -> dict[str, Any]:
    """A profile's TOML as `tomllib` reads it, but a character past U+FFFF
    that 0.7.0 and 0.8.0 escaped as a surrogate pair — which TOML refuses —
    read as the character, so the profiles those versions wrote read
    again. Raises `tomllib.TOMLDecodeError` for a text that is no TOML."""
    return tomllib.loads(_SURROGATE_PAIR.sub(_paired, toml_text))


def _paired(found: re.Match[str]) -> str:
    """The character a surrogate pair's two halves stand for."""
    high, low = int(found.group(1), 16), int(found.group(2), 16)
    return chr(0x10000 + (high - 0xD800) * 0x400 + (low - 0xDC00))


def _field_pairs(profile: CharacterProfile) -> list[str]:
    """Every non-empty field but the two names as a TOML row, in the
    profile's order, macros intact — a number where it is not its
    default."""
    lines = []
    for field in fields(CharacterProfile):
        if field.name in ("name", "user"):
            continue
        value = getattr(profile, field.name)
        if isinstance(value, str) and value:
            lines.append(_toml_pair(field.name, value))
        elif isinstance(value, tuple) and value:
            items = ", ".join(_toml_basic(item) for item in value)
            lines.append(f"{field.name} = [{items}]")
        elif isinstance(value, int) and value != field.default:
            lines.append(f"{field.name} = {value}")
    return lines


def _toml_pair(key: str, value: str) -> str:
    """One `key = value` row, round-trip exact: a clean single line as a
    literal string, multi-line as a triple-single literal (the leading
    newline trims), anything a literal cannot hold as a basic string
    (`_toml_basic`)."""
    if "\n" not in value and "'" not in value and not _has_control(value):
        return f"{key} = '{value}'"
    if "'''" not in value and not _has_control(value.replace("\n", "")):
        return f"{key} = '''\n{value}'''"
    return f"{key} = {_toml_basic(value)}"


def _toml_basic(text: str) -> str:
    """`text` as a TOML basic string, escaped the JSON way — a valid one —
    but every character written as it is, never as the surrogate pair
    TOML refuses, and DEL escaped: a control character to TOML, not to
    JSON."""
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")


def _has_control(text: str) -> bool:
    """Whether `text` holds a control character a TOML literal cannot: one
    below space but a newline or a tab, or DEL."""
    return any((ord(ch) < 32 and ch not in "\n\t") or ch == "\x7f" for ch in text)
