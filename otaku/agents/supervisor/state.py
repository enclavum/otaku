"""What a state holds (`store.states`): the update the supervisor
reported, and the record of the story's state it makes.

The state's one definition is `format/schema.json`, its two examples
beside it: the sections and their keys, each key's scope and what an
`out` one requests (`_SCOPE`, `_REQUEST`). Every top-level object is a
section; any other key is requested always. A record makes the three
scopes (`scope_in`, `scope_out`, `scope_prompt`), and an update applied
to it the next record (`apply_update`). Nothing here names a section
but in special cases, each in its own function: the stage a call asks
for is made from who is on it (`_stage_schema`) — the whole of it on an
empty stage, else who left, joined or turned out to have a name, which
move its characters (`_staged`), a rename carrying the character's
tracked items (`_renamed`) — and the trackers' keys are made each call
from the author's items (`_tracker_properties`). The update
reports CHANGES against the record, never the state over again — a
model judges a change well, and copies a list without ever shortening
it.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from importlib.resources import files
from typing import Any

from otaku.formatting import parse_json_object

# A record — the story's state at a message as JSON — or a part of one: a
# section, a character's items, an update (the part the supervisor reports).
Record = Mapping[str, Any]
# The schema of a record or of a part of one, with otaku's own keywords where
# the file gives them; an object's holds its keys' schemas (`properties`).
Schema = Mapping[str, Any]

# The schema's two keywords of otaku's own, never sent to an engine, each a
# key's own or its section's. A key's SCOPE:
# - `in`: included in the current state for the supervisor run (`scope_in`);
# - `out`: requested in the supervisor's output (`scope_out`);
# - `prompt`: the output is additionally included in the play context
#   (`scope_prompt`).
_SCOPE = "scope"
# For a field we request (`out`, `prompt`), whether we REQUEST the change or
# the full state: `change` or `full`.
_REQUEST = "request"
_FULL = "full"
# What a frontend calls a section (`section_title`): JSON Schema's own
# keyword, never sent to an engine either.
_TITLE = "title"

# What a key holds before anything is said of it, by its type.
_EMPTY: Mapping[str, object] = {"string": "", "array": [], "boolean": False, "object": {}}

# ---------- the special cases' names ----------

# The stage: who is on it, and who left, joined or turned out to have a
# name, which move them.
_STAGE = "stage"
_ON_STAGE = "characters"
_LEFT = "left"
_JOINED = "joined"
_RENAMED = "renamed"

# The tracker sections: on while the author lists items for them, their
# keys made each call — the story's an item each, the characters' one
# per character on stage, each holding the items.
_STORY_TRACKERS = "story_trackers"
_CHARACTER_TRACKERS = "character_trackers"

# The question to the author, which a run hands back beside the state.
QUESTION = "question"


def _load() -> Mapping[str, Schema]:
    """The schema's top-level keys, checked to hold every name the code
    gives: a section renamed fails at import, never on a call."""
    folder = files(__name__.rpartition(".")[0]) / "format"
    properties: Mapping[str, Schema] = json.loads(
        (folder / "schema.json").read_text(encoding="utf-8")
    )["properties"]
    stage = properties.get(_STAGE, {}).get("properties", {})
    named = [
        *(
            name
            for name in (_STORY_TRACKERS, _CHARACTER_TRACKERS, QUESTION, _STAGE)
            if name not in properties
        ),
        *(f"{_STAGE}.{key}" for key in (_ON_STAGE, _LEFT, _JOINED, _RENAMED) if key not in stage),
    ]
    if named:
        raise RuntimeError(f"format/schema.json lacks what the code names: {', '.join(named)}")
    return properties


_PROPERTIES = _load()

# Every section, in the schema's order.
_SECTIONS: tuple[str, ...] = tuple(
    name for name, node in _PROPERTIES.items() if node.get("type") == "object"
)


@dataclass(frozen=True)
class StoryStateConfig:
    """What a story has the supervisor track: every section it switches on
    or off (`sections()`' names), and whether it is on, and the author's
    items for the two trackers, each on while it lists any."""

    sections: Mapping[str, bool] = field(default_factory=dict)
    story_trackers: list[str] = field(default_factory=list)
    character_trackers: list[str] = field(default_factory=list)

    @property
    def tracked(self) -> dict[str, bool]:
        """Each section by name, and whether it is followed: switched on,
        or, for a tracker, listing any item."""
        items = _tracker_items(self)
        return {
            section: bool(items[section]) if section in items else self.sections.get(section, False)
            for section in _SECTIONS
        }


def section_title(section: str) -> str:
    """What a frontend calls `section`: its title in the schema, else its
    name."""
    return str(_PROPERTIES[section].get(_TITLE, section))


def sections() -> tuple[str, ...]:
    """The sections a story switches on or off, in the schema's order:
    every one but the two trackers, which are on while they list items."""
    trackers = (_STORY_TRACKERS, _CHARACTER_TRACKERS)
    return tuple(section for section in _SECTIONS if section not in trackers)


def cast(record: Record, known: Sequence[str]) -> list[str]:
    """The names a call chooses from: those the story knows (`known`: its
    cards' characters and the player each was brought in for) and whoever
    is on the record's stage, each once."""
    return _unique([*known, *_texts(_mapping(record.get(_STAGE)).get(_ON_STAGE))])


# ---------- the scopes a record makes ----------


def scope_in(record: Record, config: StoryStateConfig) -> Record:
    """The record's `in` keys, of the sections followed, each as the
    record holds it — empty where it holds nothing yet: what the
    supervisor is asked against."""
    return _filled(_schemas(record, config, "in"), record)


def scope_out(record: Record, config: StoryStateConfig) -> Schema:
    """The `out` keys the record makes, of the sections followed — a
    character tracker's from who is on its stage — as the JSON schema the
    supervisor's output is held to: a key requested in full required, one
    requesting the change optional, no other allowed."""
    return _response_schema(_schemas(record, config, "out"))


def scope_prompt(record: Record, config: StoryStateConfig) -> Record:
    """The record's `prompt` keys, of the sections followed, each as the
    record holds it: what the play's context is told."""
    return _filled(_schemas(record, config, "prompt"), record)


# ---------- the update ----------


def apply_update(record: Record, update: Record, config: StoryStateConfig) -> Record:
    """The record once `update` (`read_update`'s, requested of `record`)
    is applied: a `change` key's value replacing what stands only where
    it says something, a `full` one's always, and the stage's characters
    moved (`_staged`). A key the update was not requested for is kept as
    it stood — a character off stage, a section switched off, a key this
    build does not know."""
    applied = _merged(record, update, _schemas(record, config, "out"), None)
    if _STAGE in update:
        stage = _staged(_mapping(record.get(_STAGE)), _mapping(update.get(_STAGE)))
        applied[_STAGE] = stage
        if stage[_RENAMED] and _CHARACTER_TRACKERS in applied:
            applied[_CHARACTER_TRACKERS] = _renamed(
                _mapping(applied[_CHARACTER_TRACKERS]), stage[_RENAMED]
            )
    return applied


def read_update(text: str, schema: Schema) -> Record:
    """The update `text` holds, shaped by `schema` (`scope_out`'s) and read
    leniently: each key taken where it is of its type, and empty where it
    is not. Raises ValueError for a text holding no object, or one holding
    none of the keys requested: an answer to another question is not
    "nothing changed"."""
    data = parse_json_object(text)
    if not set(data) & set(schema["properties"]):
        raise ValueError("the reply holds none of the keys requested")
    return _filled(schema["properties"], data)


def response_json(schema: Schema) -> str:
    """`schema` (`scope_out`'s) as the supervisor is shown it: a top-level
    key a line, unindented and its value whole on it — a model answers in
    the layout it is shown, and every space it writes costs a token — each
    empty of its type, and beside it what the key and the keys inside it
    are for."""
    properties: Mapping[str, Schema] = schema["properties"]
    lines: list[str] = []
    for at, (name, node) in enumerate(properties.items()):
        comma = "," if at < len(properties) - 1 else ""
        notes = _notes(node)
        value = json.dumps(_example(node), ensure_ascii=False, separators=(",", ":"))
        line = f"{json.dumps(name, ensure_ascii=False)}:{value}{comma}"
        lines.append(f"{line}  // {notes}" if notes else line)
    return "\n".join(["{", *lines, "}"])


# ---------- the special cases ----------


def _stage_schema(node: Schema, on_stage: Sequence[str]) -> Schema:
    """The stage as a call asks for it: on an empty one, who is in the
    scene, in full — a first call's, or one after everyone left; else who
    left, joined or turned out to have a name, the renames' keys one per
    character on stage."""
    keys = dict(node["properties"])
    if not on_stage:
        whole = keys[_ON_STAGE]
        scope = [*whole.get(_SCOPE, ()), "out"]
        # The section's words are about changes, which a whole stage is not.
        rest = {key: value for key, value in node.items() if key != "description"}
        return {**rest, "properties": {_ON_STAGE: {**whole, _SCOPE: scope, _REQUEST: _FULL}}}
    renames = {name: {"type": "string"} for name in on_stage}
    return {**node, "properties": {**keys, _RENAMED: {**keys[_RENAMED], "properties": renames}}}


def _staged(stage: Record, said: Record) -> dict[str, Any]:
    """The stage once a response's says what moved on it: who is in the
    scene where it was asked whole; else who left taken off it, a renamed
    character under their name, who joined added — each name once, in
    whatever case — and who left, joined and was renamed as this response
    says, never kept from an earlier one."""
    left, joined = _texts(said.get(_LEFT)), _texts(said.get(_JOINED))
    renamed = {
        label: name.strip()
        for label, name in _mapping(said.get(_RENAMED)).items()
        if isinstance(name, str) and name.strip()
    }
    names = {label.casefold(): name for label, name in renamed.items()}
    gone = {name.casefold() for name in left}
    before = _texts(said[_ON_STAGE] if _ON_STAGE in said else stage.get(_ON_STAGE))
    staying = [names.get(name.casefold(), name) for name in before if name.casefold() not in gone]
    return {
        **stage,
        _ON_STAGE: _unique([*staying, *joined]),
        _LEFT: left,
        _JOINED: joined,
        _RENAMED: renamed,
    }


def _renamed(trackers: Record, renamed: Mapping[str, str]) -> dict[str, Any]:
    """The character trackers with each renamed character's items under
    their name, laid over any the name already held."""
    names = {label.casefold(): name for label, name in renamed.items()}
    moved: dict[str, Any] = {}
    for character, items in trackers.items():
        name = names.get(character.casefold(), character)
        moved[name] = {**_mapping(moved.get(name)), **_mapping(items)}
    return moved


def _tracker_items(config: StoryStateConfig) -> dict[str, list[str]]:
    """The author's items by tracker section."""
    return {
        _STORY_TRACKERS: config.story_trackers,
        _CHARACTER_TRACKERS: config.character_trackers,
    }


def _tracker_properties(
    section: str, items: Sequence[str], on_stage: Sequence[str]
) -> dict[str, Schema]:
    """The keys a tracker section has this call: a text per item for the
    story's, and for the characters' one object of those per character
    on stage."""
    texts: dict[str, Schema] = {item: {"type": "string"} for item in items}
    if section == _STORY_TRACKERS or not texts:
        return texts
    return {name: {"type": "object", "properties": texts} for name in on_stage}


# ---------- the schema ----------


def _schemas(record: Record, config: StoryStateConfig, scope: str) -> dict[str, Schema]:
    """The keys of `scope` a call on `record` has, each with its schema:
    of the sections followed — the stage's and a tracker's keys made, and
    the tracker left out while it has none — and every key no section
    holds."""
    on_stage = _texts(_mapping(record.get(_STAGE)).get(_ON_STAGE))
    items = _tracker_items(config)
    called: dict[str, Schema] = {}
    for name, node in _PROPERTIES.items():
        if name in items:
            made = _tracker_properties(name, items[name], on_stage)
            if made:
                called[name] = {**node, "properties": made}
        elif name == _STAGE and config.sections.get(name, False):
            called[name] = _stage_schema(node, on_stage)
        elif name not in _SECTIONS or config.sections.get(name, False):
            called[name] = node
    return _scoped(called, scope)


def _scoped(
    properties: Mapping[str, Schema], scope: str, inherited: Sequence[str] = ()
) -> dict[str, Schema]:
    """Of `properties`, the keys whose scope holds `scope` — each its own
    scope, or its section's — an object holding none of them left out."""
    kept: dict[str, Schema] = {}
    for name, node in properties.items():
        own = node.get(_SCOPE, inherited)
        if node.get("type") == "object":
            inner = _scoped(node.get("properties", {}), scope, own)
            if inner:
                kept[name] = {**node, "properties": inner}
        elif scope in own:
            kept[name] = node
    return kept


def _response_schema(
    properties: Mapping[str, Schema], request: str | None = None
) -> dict[str, Any]:
    """`properties` as the object an engine is sent: otaku's own keywords
    left out, no other key allowed, and a key requested in full required
    while one requesting the change is not — left out where nothing
    changed, so a quiet turn costs few tokens. An object requesting
    neither is required while a key of its is."""
    sent: dict[str, Any] = {}
    required: list[str] = []
    for name, node in properties.items():
        own = node.get(_REQUEST, request)
        plain = {key: value for key, value in node.items() if key not in (_SCOPE, _REQUEST, _TITLE)}
        needed = own == _FULL
        if node.get("type") == "object":
            inner = _response_schema(node["properties"], own)
            plain.update(inner)
            needed = needed or (own is None and bool(inner["required"]))
        sent[name] = plain
        if needed:
            required.append(name)
    return {
        "type": "object",
        "properties": sent,
        "required": required,
        "additionalProperties": False,
    }


def _example(node: Schema) -> object:
    """What a key holds before anything is said of it, as the model is
    shown it: empty of its type, a text with choices as its choices, an
    object as its keys."""
    if node.get("type") == "object":
        return {name: _example(inner) for name, inner in node["properties"].items()}
    if "enum" in node:
        return " | ".join(node["enum"])
    return _EMPTY.get(node.get("type", ""), "")


def _notes(node: Schema) -> str:
    """What a key is for, as its line's comment: its description, then
    each key's inside it by its dotted name."""
    inner = [
        f"{path}: {description}"
        for path, description in _descriptions(node.get("properties", {}), "")
    ]
    own = str(node.get("description", ""))
    return " — ".join(part for part in (own, "; ".join(inner)) if part)


def _descriptions(properties: Mapping[str, Schema], prefix: str) -> list[tuple[str, str]]:
    """The descriptions of `properties` and of the keys inside them, each
    by its dotted name under `prefix`."""
    found: list[tuple[str, str]] = []
    for name, node in properties.items():
        if node.get("description"):
            found.append((f"{prefix}{name}", str(node["description"])))
        found += _descriptions(node.get("properties", {}), f"{prefix}{name}.")
    return found


# ---------- values ----------


def _filled(properties: Mapping[str, Schema], values: Record) -> dict[str, Any]:
    """`values` shaped by `properties`: each key's value where it is of the
    key's type, and one of its choices where it has some — texts trimmed,
    a list's empty texts left out — and the type's empty one where it is
    not."""
    filled: dict[str, Any] = {}
    for name, node in properties.items():
        value = values.get(name)
        kind = node.get("type")
        if kind == "object":
            filled[name] = _filled(node["properties"], _mapping(value))
        elif kind == "array":
            filled[name] = _texts(value)
        elif kind == "boolean":
            filled[name] = value if isinstance(value, bool) else False
        else:
            text = value.strip() if isinstance(value, str) else ""
            filled[name] = text if text in node.get("enum", (text,)) else ""
    return filled


def _merged(
    old: Record,
    new: Record,
    properties: Mapping[str, Schema],
    request: str | None,
) -> dict[str, Any]:
    """`old` with `new` laid over it key by key, as each key requests —
    its own request, or its section's: a `full` key's value always, a
    `change` key's only where it says something. A key of `old` not among
    `properties` is kept."""
    merged = dict(old)
    for name, node in properties.items():
        own = node.get(_REQUEST, request)
        value = new.get(name)
        if node.get("type") == "object":
            merged[name] = _merged(
                _mapping(old.get(name)), _mapping(value), node["properties"], own
            )
        elif own == "full" or value not in ("", [], None):
            merged[name] = value
    return merged


def _texts(value: object) -> list[str]:
    """`value` as a list of texts, each trimmed, the empty ones left out."""
    items = value if isinstance(value, list) else []
    return [text for item in items if isinstance(item, str) and (text := item.strip())]


def _unique(names: Sequence[str]) -> list[str]:
    """`names` with a second mention of one — in whatever case — left out."""
    seen: set[str] = set()
    kept: list[str] = []
    for name in names:
        if name.casefold() not in seen:
            seen.add(name.casefold())
            kept.append(name)
    return kept


def _mapping(value: object) -> Record:
    """`value` where it is a JSON object; an empty one for anything else."""
    return value if isinstance(value, dict) else {}
