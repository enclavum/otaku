"""What a state holds (`store.states`): the update the supervisor
reported, and the record of the story's state it makes.

The state's one definition is `format/schema.json`: its sections — every
top-level object — and their keys, each key's scope (`in`, `out`,
`prompt`) and what an `out` one requests (`delta`, `full`), its own or
its section's. A record makes the three scopes (`scope_in`, `scope_out`,
`scope_prompt`), and an update applied to it the next record
(`apply_update`): the update reports changes against the record, never
the state over again. No section is named here but in special cases,
each in its own function: the stage (`_stage_schema`, `_staged`), the
trackers, whose keys are the author's items (`_tracker_properties`) and
which a record holds only while listed (`_drop_unlisted`), the day, counted by
the model and corrected here (`_counted_day`), and what the play is told
listed as facts (`facts_of`). One
not named yet is "unknown": never tracked, never renamed. The author's
edits of a state are laid on its record wherever it is read
(`apply_overrides`); the record stays as the review made it.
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

# What a key holds before anything is said of it, by its type — as the
# model is shown it (`_example`); a number not said reads as no value.
_EMPTY: Mapping[str, object] = {
    "string": "",
    "array": [],
    "boolean": False,
    "object": {},
    "integer": 0,
}

# ---------- the special cases' names ----------

# The stage: who is on it, and who left or joined, which move them.
_STAGE = "stage"
_ON_STAGE = "characters"
_LEFT = "left"
_JOINED = "joined"
# Who is on stage with no name yet, one or more: never tracked.
_UNKNOWN = "unknown"

# The setting: its place, opening on a capital as it is saved, and its
# day — the count of the story's days, and whether a new one has begun,
# which moves it.
_SETTING = "setting"
_PLACE = "place"
_DAY = "day"
_NEW_DAY = "new_day"

# The tracker sections: on while the author lists items for them, their
# keys made each call — the world's an item each, the characters' one
# per character on stage, each holding the items.
_WORLD = "world"
_CHARACTERS = "characters"

# The question to the author, which a run hands back beside the state.
QUESTION = "question"


def _load() -> Mapping[str, Schema]:
    """The schema's top-level keys, checked to hold every name the code
    gives: a section renamed fails at import, never on a call."""
    folder = files(__name__.rpartition(".")[0]) / "format"
    properties: Mapping[str, Schema] = json.loads(
        (folder / "schema.json").read_text(encoding="utf-8")
    )["properties"]
    names = (_WORLD, _CHARACTERS, QUESTION, _STAGE, _SETTING)
    missing = [name for name in names if name not in properties]
    inside = {
        _STAGE: (_ON_STAGE, _LEFT, _JOINED),
        _SETTING: (_PLACE, _DAY, _NEW_DAY),
    }
    for section, keys in inside.items():
        held = properties.get(section, {}).get("properties", {})
        missing += [f"{section}.{key}" for key in keys if key not in held]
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
    world_trackers: list[str] = field(default_factory=list)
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
    trackers = (_WORLD, _CHARACTERS)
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


def on_stage(record: Record) -> list[str]:
    """Who is on the record's stage, as it names them, "unknown" too."""
    return _texts(_mapping(record.get(_STAGE)).get(_ON_STAGE))


def cast(record: Record, known: Sequence[str]) -> list[str]:
    """The names a call chooses from: those the story knows (`known`: its
    cards' characters and the player each was brought in for) and whoever
    is on the record's stage but "unknown", each once."""
    return _unique([*known, *_named(on_stage(record))])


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
    requesting the delta optional — but a text the record holds empty,
    required until it is given (`_response_schema`) — no other allowed."""
    return _response_schema(_schemas(record, config, "out"), record)


def scope_prompt(record: Record, config: StoryStateConfig) -> Record:
    """The record's `prompt` keys, of the sections followed, each as the
    record holds it, an empty one left out: what the play's context is
    told."""
    return pruned(_filled(_schemas(record, config, "prompt"), record))


def facts_of(told: Record) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """What the play is told of a state (`scope_prompt`'s) as facts, for
    a framing to list: the scene's — the setting's, then the world's
    items — and each character's items by character, an item's name as a
    sentence reads it, its first letter lowercase; a character with none
    left out."""
    scene = {**_mapping(told.get(_SETTING)), **_mapping(told.get(_WORLD))}
    characters = {
        name: {item[:1].lower() + item[1:]: value for item, value in _mapping(items).items()}
        for name, items in _mapping(told.get(_CHARACTERS)).items()
    }
    return scene, {name: items for name, items in characters.items() if items}


# ---------- the update ----------


def apply_update(record: Record, update: Record, config: StoryStateConfig) -> Record:
    """The record once `update` (`read_update`'s, requested of `record`)
    is applied: a `delta` key's value replacing what stands only where
    it says something, a `full` one's always, the stage's characters
    moved (`_staged`) and the day counted (`_counted_day`). A tracker's
    item the author no longer lists leaves it (`_drop_unlisted`); any other key
    the update was not requested for is kept as it stood — a character
    off stage, a section switched off, a key this build does not know."""
    applied = _normalize_fields(_merged(record, update, _schemas(record, config, "out")))
    if _STAGE in update:
        applied[_STAGE] = _staged(_mapping(record.get(_STAGE)), _mapping(update.get(_STAGE)))
    if _SETTING in update:
        before = _mapping(record.get(_SETTING)).get(_DAY)
        day = _counted_day(before, _mapping(update.get(_SETTING)))
        applied[_SETTING] = {**_mapping(applied.get(_SETTING)), _DAY: day}
    return _drop_unlisted(applied, config)


def apply_overrides(record: Record, overrides: Record) -> dict[str, Any]:
    """`record` with the author's `overrides` laid on (`_merge_patch`),
    what every reader of a state reads."""
    return _merge_patch(record, overrides)


def merge_overrides(overrides: Record, patch: Record | None) -> dict[str, Any]:
    """The author's `overrides` once `patch` is merged in (`_merge_patch`),
    `null` taking one edit back — each field in its one form
    (`_normalize_fields`). No patch at all takes every edit back."""
    return _normalize_fields(_merge_patch(overrides, patch)) if patch is not None else {}


def _normalize_fields(values: dict[str, Any]) -> dict[str, Any]:
    """`values` — a record, or the author's edits of one — with each field
    in the one form every reader shows it in, made so as it is saved, the
    rest as written: the setting's place opening on a capital letter."""
    setting = values.get(_SETTING)
    place = setting.get(_PLACE) if isinstance(setting, Mapping) else None
    if not isinstance(setting, Mapping) or not isinstance(place, str) or not place[:1].islower():
        return values
    return {**values, _SETTING: {**setting, _PLACE: place[:1].upper() + place[1:]}}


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


def _counted_day(before: object, said: Record) -> int:
    """The story's day once a response's setting says what moved on it —
    the model's count corrected: a first state's as counted, 1 where it
    counts none; then never back, on by at least one where a new day has
    begun — further where the count goes further, a skip in time — and
    where it stood otherwise, whatever the count."""
    previous, counted = _whole(before), _whole(said.get(_DAY))
    counted = counted if counted is not None and counted >= 1 else None
    if previous is None or previous < 1:
        return counted or 1
    if said.get(_NEW_DAY) is not True:
        return previous
    return max(previous + 1, counted or 0)


def _staged(stage: Record, said: Record) -> dict[str, Any]:
    """The stage once a response's says what moved on it: who is in the
    scene where it was asked whole; else who left taken off it and who
    joined added — each name once, in whatever case — and who left and
    joined as this response says, never kept from an earlier one."""
    left, joined = _texts(said.get(_LEFT)), _texts(said.get(_JOINED))
    before = _texts(said[_ON_STAGE] if _ON_STAGE in said else stage.get(_ON_STAGE))
    return {**stage, _ON_STAGE: _moved(before, left, joined), _LEFT: left, _JOINED: joined}


def _moved(on_stage: Sequence[str], left: Sequence[str], joined: Sequence[str]) -> list[str]:
    """Who is on stage once `left` are taken off it and `joined` added —
    each name once, in whatever case."""
    gone = {name.casefold() for name in left}
    return _unique([*(name for name in on_stage if name.casefold() not in gone), *joined])


def _tracker_items(config: StoryStateConfig) -> dict[str, list[str]]:
    """The author's items by tracker section."""
    return {
        _WORLD: config.world_trackers,
        _CHARACTERS: config.character_trackers,
    }


def _drop_unlisted(record: Record, config: StoryStateConfig) -> dict[str, Any]:
    """`record` holding the tracker items the author lists now, and no
    other: one no longer listed leaves it — every character's, on stage
    or off — and a tracker left with none, its section. The states made
    before keep theirs."""
    kept = dict(record)
    items = _tracker_items(config)
    world = _mapping(kept.get(_WORLD))
    listed: dict[str, dict[str, Any]] = {
        _WORLD: {name: value for name, value in world.items() if name in items[_WORLD]},
        _CHARACTERS: {},
    }
    for character, held in _mapping(kept.get(_CHARACTERS)).items():
        own = {name: value for name, value in _mapping(held).items() if name in items[_CHARACTERS]}
        if own:
            listed[_CHARACTERS][character] = own
    for section, values in listed.items():
        if values:
            kept[section] = values
        else:
            kept.pop(section, None)
    return kept


def _tracker_properties(
    section: str, items: Sequence[str], on_stage: Sequence[str]
) -> dict[str, Schema]:
    """The keys a tracker section has this call: a text per item for the
    world's, and for the characters' one object of those per character
    on stage but "unknown"."""
    texts: dict[str, Schema] = {item: {"type": "string"} for item in items}
    if section == _WORLD or not texts:
        return texts
    return {name: {"type": "object", "properties": texts} for name in _named(on_stage)}


# ---------- the schema ----------


def _schemas(record: Record, config: StoryStateConfig, scope: str) -> dict[str, Schema]:
    """The keys of `scope` a call on `record` has, each with its schema:
    of the sections followed — the stage's and a tracker's keys made, and
    the tracker left out while it has none — and every key no section
    holds."""
    present = on_stage(record)
    items = _tracker_items(config)
    called: dict[str, Schema] = {}
    for name, node in _PROPERTIES.items():
        if name in items:
            made = _tracker_properties(name, items[name], present)
            if made:
                called[name] = {**node, "properties": made}
        elif name == _STAGE and config.sections.get(name, False):
            called[name] = _stage_schema(node, present)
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


def _response_schema(properties: Mapping[str, Schema], record: Record) -> dict[str, Any]:
    """`properties` as the object an engine is sent: otaku's own keywords
    left out, no other key allowed, and a key requested in full required
    while one requesting the delta is not — left out where nothing
    changed, so a quiet turn costs few tokens — but a text `record` holds
    empty: a value never given has not "changed", so a model would leave
    it out for good; required, it gives it a first time, and is asked for
    its changes after. An object is required while a key of its is,
    whatever it requests itself."""
    sent: dict[str, Any] = {}
    required: list[str] = []
    for name, node in properties.items():
        plain = {key: value for key, value in node.items() if key not in (_SCOPE, _REQUEST, _TITLE)}
        value = record.get(name)
        needed = node.get(_REQUEST) == _FULL or (node.get("type") == "string" and _is_empty(value))
        if node.get("type") == "object":
            inner = _response_schema(node["properties"], _mapping(value))
            plain.update(inner)
            needed = needed or bool(inner["required"])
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
    shown it: empty of its type, an object as its keys."""
    if node.get("type") == "object":
        return {name: _example(inner) for name, inner in node["properties"].items()}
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
    key's type — texts trimmed, a list's empty texts left out — and the
    type's empty one where it is not, no value for a number."""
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
        elif kind == "integer":
            filled[name] = _whole(value)
        else:
            filled[name] = value.strip() if isinstance(value, str) else ""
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


def _merge_patch(target: Record, patch: Record) -> dict[str, Any]:
    """`target` once `patch` (a JSON Merge Patch, RFC 7396) is laid on: an
    object's keys merged one by one, a value — a list whole — replacing
    what stood, `null` taking a key out; an object left empty dropped."""
    merged = dict(target)
    for name, value in patch.items():
        if value is None:
            merged.pop(name, None)
        elif isinstance(value, Mapping):
            inner = _merge_patch(_mapping(merged.get(name)), value)
            if inner:
                merged[name] = inner
            else:
                merged.pop(name, None)
        else:
            merged[name] = value
    return merged


def _whole(value: object) -> int | None:
    """`value` as a whole number — an integer, or a float with nothing after
    its point — else None; never a boolean."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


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
