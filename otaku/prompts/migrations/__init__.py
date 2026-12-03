"""prompts.toml's migrations: the keys a release renamed, then the
refreshes — a template replaced with the current built-in ONLY where the
file still holds a superseded shipped text, byte-exact as the stub wrote
it: an edited template never matches and is never touched, which is the
right precedence by definition. Each superseded text is a file here,
named as its template's (`prompts.file_of`) with the version it shipped
in appended — `framing_card-0.7.0.txt` — and frozen from that release's
tag (the DB steps' convention) when a change to its template lands; the
refreshes are built from this folder, every one straight to the current
text, so their order is free. Last, every template still written in the
single braces of before 0.11.0 has its names moved to the double ones
(`rewrite_names`) — an edited one included, and a shipped one whose text
changed in nothing else, so it needs no frozen file. Convergent like the
settings' own migrations (`settings.migrations`), and run by the launch
beside them.
"""

import re
import tomllib
from collections.abc import Mapping
from importlib.resources import files
from pathlib import Path
from types import MappingProxyType

from otaku.formatting import toml_string
from otaku.prompts import DEFAULTS, PLACEHOLDERS, file_of, read_template, with_prompt
from otaku.settings.migrations.surgery import Migration, update_settings_file

# Keys a release renamed, old → new, applied before the refreshes, whose
# keys are the new names. 0.4.0: the two rollups say WHOSE history each
# is — the story-so-far over scene summaries, a character's own over
# their journal. 0.11.0: the notes' prompt is named as its tool is.
# 0.12.0: the supervisor's prompt of the last messages is named as its
# way of reading is.
_RENAMED = (
    ("story_so_far_prompt", "scene_history_prompt"),
    ("history_prompt", "journal_history_prompt"),
    ("tool_assistant_notes_prompt", "tool_notes_prompt"),
    ("supervisor_tail_prompt", "supervisor_short_prompt"),
)


def _superseded() -> dict[tuple[str, str], str]:
    """This folder's texts read whole: each by its template's key and the
    version it shipped in. A file named for no current template fails the
    import."""
    keys = {file_of(key): key for key in DEFAULTS}
    found = {}
    for entry in files(__name__).iterdir():
        stem = entry.name.removesuffix(".txt")
        if stem != entry.name:
            name, _, version = stem.rpartition("-")
            found[(keys[name], version)] = read_template(entry)
    return found


# Every superseded shipped text, by its key and the version it shipped in.
PAST: Mapping[tuple[str, str], str] = MappingProxyType(_superseded())
# A name in the single braces of before 0.11.0, none of a double brace's.
_OLD_NAME = re.compile(r"(?<!\{)\{(\w+)\}(?!\})")


def migrate(prompts_path: Path, backups_dir: Path) -> bool:
    """prompts.toml brought up to date in one committed edit — the keys
    renamed, every superseded text it still holds refreshed to the current
    built-in, then every template still in single braces moved to the
    double. Returns whether the file changed."""
    changes = [rename_template(old, new) for old, new in _RENAMED]
    changes += [
        refresh_template(key, stale, DEFAULTS[key]) for (key, _), stale in sorted(PAST.items())
    ]
    changes += [rewrite_names(key) for key in DEFAULTS]
    return update_settings_file(prompts_path, backups_dir, changes)


def rename_template(old: str, new: str) -> Migration:
    """Renames a template's KEY, leaving whatever value it holds — edited
    or shipped — untouched. Line-wise, tracking the `'''` literals
    `toml_string` writes, so a template BODY that happens to spell
    `old = ` at the head of a line is never renamed."""

    def apply(text: str) -> str:
        out = []
        inside = False  # …a triple-quoted value, where keys cannot begin
        for line in text.split("\n"):
            if not inside and line.startswith(f"{old} = "):
                line = f"{new} = " + line[len(f"{old} = ") :]
            if line.count("'''") % 2 == 1:
                inside = not inside
            out.append(line)
        return "\n".join(out)

    return apply


def refresh_template(key: str, stale: str, current: str) -> Migration:
    """`key`'s shipped `stale` text carried to `current`. Matching the WHOLE
    stub-written block — `key = \'\'\'…\'\'\'` — is what makes it safe with
    no parsing: a value the user reworded, however slightly, is a different
    block."""

    def apply(text: str) -> str:
        return text.replace(f"{key} = {toml_string(stale)}", f"{key} = {toml_string(current)}")

    return apply


def rewrite_names(key: str) -> Migration:
    """`key`'s template, as a file written before 0.11.0 holds it, in the
    double braces: each name the key reads moved from `{name}` to
    `{{name}}`, every other brace left as the text it was — a card's
    template every name, the card's fields being its own. A card's line
    naming one name but its character's was left out where that came up
    empty, so it is kept by an `{{#if}}` of its own now; a line naming
    several is moved as it is. A template holding a double brace is
    current already, and left as it stands."""

    def apply(text: str) -> str:
        try:
            value = tomllib.loads(text).get(key)
        except tomllib.TOMLDecodeError:
            return text
        if not isinstance(value, str) or "{{" in value:
            return text
        known = PLACEHOLDERS[key]
        rewritten = _card_rewritten(value) if known is None else _rewritten(value, known)
        if rewritten == value:
            return text
        after = with_prompt(text, key, rewritten)
        # Kept only where the file reads back with the key at its new value:
        # TOML of a hand's the line-wise edit misread is left as it was.
        try:
            kept = tomllib.loads(after).get(key) == rewritten
        except tomllib.TOMLDecodeError:
            kept = False
        return after if kept else text

    return apply


def _rewritten(value: str, known: frozenset[str]) -> str:
    """`value` with the names in `known` moved to the double braces."""
    return _OLD_NAME.sub(
        lambda found: "{{" + found.group(1) + "}}" if found.group(1) in known else found.group(0),
        value,
    )


def _card_rewritten(value: str) -> str:
    """A card's template in the double braces, each line naming one name
    but `name` inside an `{{#if}}` on it, the whole line one block — a
    line that renders nothing goes with its line end."""
    out: list[str] = []
    for line in value.split("\n"):
        named = set(_OLD_NAME.findall(line))
        moved = _OLD_NAME.sub(r"{{\1}}", line)
        if len(named) != 1 or "name" in named:
            out.append(moved)
            continue
        (field,) = named
        out.append("{{#if " + field + "}}" + moved + "{{/if}}")
    return "\n".join(out)
