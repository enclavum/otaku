"""What a state holds (`store.states`): the update the supervisor
reported, and the record of the story's state it makes.

The state's one definition is `format/schema.json`: its sections — every
top-level object — and their keys, each key's scope (`in`, `out`,
`prompt`) and what an `out` one requests (`delta`, `full`), its own or
its section's. A record makes the three scopes (`scope_in`, `scope_out`,
`scope_prompt`), and an update applied to it the next record
(`apply_update`): the update reports changes against the record, never
the state over again. No section is named here but in special cases,
each in its own function: the stage (`_stage_schema`, `_staged`) and the
trackers, whose keys are the author's items (`_tracker_properties`). One
not named yet is "unknown": never tracked, never renamed.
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
# For a field we request (`out`, `prompt`), whether we REQUEST the delta
# against what stands or the full state: `delta` or `full`.
_REQUEST = "request"
_FULL = "full"
# What a frontend calls a section (`section_title`): JSON Schema's own
# keyword, never sent to an engine either.
_TITLE = "title"

# What a key holds before anything is said of it, by its type.
_EMPTY: Mapping[str, object] = {"string": "", "array": [], "boolean": False, "object": {}}

# ---------- the special cases' names ----------

# The stage: who is on it, and who left or joined, which move them.
_STAGE = "stage"
_ON_STAGE = "characters"
_LEFT = "left"
_JOINED = "joined"
# Who is on stage with no name yet, one or more: never tracked.
_UNKNOWN = "unknown"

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
    names = (_STORY_TRACKERS, _CHARACTER_TRACKERS, QUESTION, _STAGE)
    missing = [name for name in names if name not in properties]
    stage = properties.get(_STAGE, {}).get("properties", {})
    missing += [f"{_STAGE}.{key}" for key in (_ON_STAGE, _LEFT, _JOINED) if key not in stage]
    if missing:
        raise RuntimeError(f"format/schema.json lacks what the code names: {', '.join(missing)}")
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


def outline() -> dict[str, tuple[str, ...] | None]:
    """The schema's top-level keys in its order, what a reader lists a
    record by: a section with its own keys in theirs — none for a tracker,
    whose keys are the author's items — and None for a key that is no
    section."""
    return {
        name: tuple(node.get("properties", {})) if name in _SECTIONS else None
        for name, node in _PROPERTIES.items()
    }


def cast(record: Record, known: Sequence[str]) -> list[str]:
    """The names a call chooses from: those the story knows (`known`: its
    cards' characters and the player each was brought in for) and whoever
    is on the record's stage but "unknown", each once."""
    on_stage = _named(_texts(_mapping(record.get(_STAGE)).get(_ON_STAGE)))
    return _unique([*known, *on_stage])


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
    requesting the delta optional, no other allowed."""
    return _response_schema(_schemas(record, config, "out"))


def scope_prompt(record: Record, config: StoryStateConfig) -> Record:
    """The record's `prompt` keys, of the sections followed, each as the
    record holds it, an empty one left out: what the play's context is
    told."""
    return pruned(_filled(_schemas(record, config, "prompt"), record))


# ---------- the update ----------


def apply_update(record: Record, update: Record, config: StoryStateConfig) -> Record:
    """The record once `update` (`read_update`'s, requested of `record`)
    is applied: a `delta` key's value replacing what stands only where
    it says something, a `full` one's always, and the stage's characters
    moved (`_staged`). A key the update was not requested for is kept as
    it stood — a character off stage, a section switched off, a key this
    build does not know."""
    applied = _merged(record, update, _schemas(record, config, "out"))
    if _STAGE in update:
        applied[_STAGE] = _staged(_mapping(record.get(_STAGE)), _mapping(update.get(_STAGE)))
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


def pruned(values: Record) -> dict[str, Any]:
    """`values` without the empty ones — a text, a list or an object with
    nothing in it, an object left so once pruned among them: an update as
    the model said it, and what the play's context is told."""
    kept: dict[str, Any] = {}
    for name, value in values.items():
        held = pruned(value) if isinstance(value, Mapping) else value
        if not _is_empty(held):
            kept[name] = held
    return kept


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
        described = _descriptions(node)
        own = "".join(text for path, text in described if not path)
        inner = "; ".join(f"{path}: {text}" for path, text in described if path)
        notes = " — ".join(part for part in (own, inner) if part)
        value = json.dumps(_example(node), ensure_ascii=False, separators=(",", ":"))
        line = f"{json.dumps(name, ensure_ascii=False)}:{value}{comma}"
        lines.append(f"{line}  // {notes}" if notes else line)
    return "\n".join(["{", *lines, "}"])


# ---------- the special cases ----------


def _stage_schema(node: Schema, on_stage: Sequence[str]) -> Schema:
    """The stage as a call asks for it: on an empty one, who is in the
    scene, in full — a first call's, or one after everyone left; else who
    left or joined."""
    keys = dict(node["properties"])
    if not on_stage:
        whole = keys[_ON_STAGE]
        scope = [*whole.get(_SCOPE, ()), "out"]
        # The section's words are about changes, which a whole stage is not.
        rest = {key: value for key, value in node.items() if key != "description"}
        return {**rest, "properties": {_ON_STAGE: {**whole, _SCOPE: scope, _REQUEST: _FULL}}}
    return node


def _staged(stage: Record, said: Record) -> dict[str, Any]:
    """The stage once a response's says what moved on it: who is in the
    scene where it was asked whole; else who left taken off it and who
    joined added — each name once, in whatever case — and who left and
    joined as this response says, never kept from an earlier one."""
    left, joined = _texts(said.get(_LEFT)), _texts(said.get(_JOINED))
    gone = {name.casefold() for name in left}
    before = _texts(said[_ON_STAGE] if _ON_STAGE in said else stage.get(_ON_STAGE))
    staying = [name for name in before if name.casefold() not in gone]
    return {**stage, _ON_STAGE: _unique([*staying, *joined]), _LEFT: left, _JOINED: joined}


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
    on stage but "unknown"."""
    texts: dict[str, Schema] = {item: {"type": "string"} for item in items}
    if section == _STORY_TRACKERS or not texts:
        return texts
    return {name: {"type": "object", "properties": texts} for name in _named(on_stage)}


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
    return _scoped(_inherited(called), scope)


def _inherited(
    properties: Mapping[str, Schema],
    scope: Sequence[str] | None = None,
    request: str | None = None,
) -> dict[str, Schema]:
    """`properties` with every key's scope and request its own: one that
    sets none takes its object's, so no reader looks up."""
    resolved: dict[str, Schema] = {}
    for name, node in properties.items():
        held = dict(node)
        if scope is not None:
            held.setdefault(_SCOPE, scope)
        if request is not None:
            held.setdefault(_REQUEST, request)
        if held.get("type") == "object":
            held["properties"] = _inherited(
                held.get("properties", {}), held.get(_SCOPE), held.get(_REQUEST)
            )
        resolved[name] = held
    return resolved


def _scoped(properties: Mapping[str, Schema], scope: str) -> dict[str, Schema]:
    """Of `properties`, the keys whose scope holds `scope`, an object
    holding none of them left out."""
    kept: dict[str, Schema] = {}
    for name, node in properties.items():
        if node.get("type") == "object":
            inner = _scoped(node.get("properties", {}), scope)
            if inner:
                kept[name] = {**node, "properties": inner}
        elif scope in node.get(_SCOPE, ()):
            kept[name] = node
    return kept


def _response_schema(properties: Mapping[str, Schema]) -> dict[str, Any]:
    """`properties` as the object an engine is sent: otaku's own keywords
    left out, no other key allowed, and a key requested in full required
    while one requesting the delta is not — left out where nothing
    changed, so a quiet turn costs few tokens. An object requesting
    neither is required while a key of its is."""
    sent: dict[str, Any] = {}
    required: list[str] = []
    for name, node in properties.items():
        own = node.get(_REQUEST)
        plain = {key: value for key, value in node.items() if key not in (_SCOPE, _REQUEST, _TITLE)}
        needed = own == _FULL
        if node.get("type") == "object":
            inner = _response_schema(node["properties"])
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


def _descriptions(node: Schema, path: str = "") -> list[tuple[str, str]]:
    """What a key is for: its description and those of the keys inside it,
    each by its dotted path under `path` — "" for the key's own."""
    found = [(path, str(node["description"]))] if node.get("description") else []
    for name, inner in node.get("properties", {}).items():
        found += _descriptions(inner, f"{path}.{name}" if path else name)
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


def _merged(old: Record, new: Record, properties: Mapping[str, Schema]) -> dict[str, Any]:
    """`old` with `new` laid over it key by key, as each key requests: a
    `full` key's value always, a `delta` key's only where it says
    something. A key of `old` not among `properties` is kept."""
    merged = dict(old)
    for name, node in properties.items():
        value = new.get(name)
        if node.get("type") == "object":
            merged[name] = _merged(_mapping(old.get(name)), _mapping(value), node["properties"])
        elif node.get(_REQUEST) == _FULL or not _is_empty(value):
            merged[name] = value
    return merged


def _is_empty(value: object) -> bool:
    """Whether `value` says nothing: no value, or a text, a list or an
    object with nothing in it — `False` says something."""
    return value in ("", [], {}, None)


def _texts(value: object) -> list[str]:
    """`value` as a list of texts, each trimmed, the empty ones left out."""
    items = value if isinstance(value, list) else []
    return [text for item in items if isinstance(item, str) and (text := item.strip())]


def _named(names: Sequence[str]) -> list[str]:
    """`names` but "unknown", in whatever case."""
    return [name for name in names if name.casefold() != _UNKNOWN]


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
