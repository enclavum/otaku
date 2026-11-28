"""The state's schema (`format/schema.json`) and how any schema is walked:
the file's keys (`PROPERTIES`), its sections (`SECTIONS`), what a frontend
calls one (`section_title`) and the outline a reader lists a record by;
a key's scope inherited and filtered (`inherit_scopes`,
`keys_in_scope`); a schema as an engine is sent it (`response_schema`)
and as a model is shown it (`response_json`); and values held to a
schema — conformed, merged, patched and pruned. Which keys a call has,
and what a reply must hold, is the state's (`state`): nothing here names
a section.
"""

import json
from collections.abc import Callable, Collection, Mapping, Sequence
from importlib.resources import files
from typing import Any

# A record — the story's state at a message as JSON — or a part of one: a
# section, a character's items, an update (the part the supervisor reports).
Record = Mapping[str, Any]
# The schema of a record or of a part of one, with otaku's own keywords where
# the file gives them; an object's holds its keys' schemas (`properties`).
Schema = Mapping[str, Any]

# The schema's keyword of otaku's own, never sent to an engine, a key's own
# or its section's. A key's SCOPE:
# - `in`: included in the current state for the supervisor run;
# - `out`: requested in the supervisor's output;
# - `prompt`: the output is additionally included in the play context.
SCOPE = "scope"
# What a frontend calls a section (`section_title`): JSON Schema's own
# keyword, never sent to an engine either.
_TITLE = "title"

# What a key holds before anything is said of it, by its type — as the
# model is shown it (`_empty_value`); a number not said reads as no value.
_EMPTY: Mapping[str, object] = {
    "string": "",
    "array": [],
    "boolean": False,
    "object": {},
    "integer": 0,
}


def _load() -> Mapping[str, Schema]:
    """The schema's top-level keys, read from the file."""
    folder = files(__name__.rpartition(".")[0]) / "format"
    properties: Mapping[str, Schema] = json.loads(
        (folder / "schema.json").read_text(encoding="utf-8")
    )["properties"]
    return properties


PROPERTIES = _load()

# Every section, in the schema's order.
SECTIONS: tuple[str, ...] = tuple(
    name for name, node in PROPERTIES.items() if node.get("type") == "object"
)


def section_title(section: str) -> str:
    """What a frontend calls `section`: its title in the schema, else its
    name."""
    return str(PROPERTIES[section].get(_TITLE, section))


def outline() -> dict[str, tuple[str, ...] | None]:
    """The schema's top-level keys in its order, what a reader lists a
    record by: a section with its own keys in theirs — none for a tracker,
    whose keys are the author's items — and None for a key that is no
    section."""
    return {
        name: tuple(node.get("properties", {})) if name in SECTIONS else None
        for name, node in PROPERTIES.items()
    }


def inherit_scopes(
    properties: Mapping[str, Schema], scope: Sequence[str] | None = None
) -> dict[str, Schema]:
    """`properties` with every key's scope its own: one that sets none
    takes its object's, so no reader looks up."""
    resolved: dict[str, Schema] = {}
    for name, node in properties.items():
        held = dict(node)
        if scope is not None:
            held.setdefault(SCOPE, scope)
        if is_object_with_keys(held):
            held["properties"] = inherit_scopes(held.get("properties", {}), held.get(SCOPE))
        resolved[name] = held
    return resolved


def keys_in_scope(properties: Mapping[str, Schema], scope: str) -> dict[str, Schema]:
    """Of `properties`, the keys whose scope holds `scope`, an object
    holding none of them left out."""
    kept: dict[str, Schema] = {}
    for name, node in properties.items():
        if is_object_with_keys(node):
            inner = keys_in_scope(node.get("properties", {}), scope)
            if inner:
                kept[name] = {**node, "properties": inner}
        elif scope in node.get(SCOPE, ()):
            kept[name] = node
    return kept


def is_object_with_keys(node: Schema) -> bool:
    """Whether `node` is an object the schema lists the keys of — never an
    open map (`additionalProperties` a schema), whose keys the model writes
    and which is read as one value."""
    return node.get("type") == "object" and not isinstance(
        node.get("additionalProperties"), Mapping
    )


def response_schema(
    properties: Mapping[str, Schema],
    record: Record,
    is_required: Callable[[tuple[str, ...], Schema, object], bool],
    path: tuple[str, ...] = (),
) -> dict[str, Any]:
    """`properties` as the object an engine is sent: otaku's own keywords
    left out, no other key allowed, and a key `is_required` says the reply
    must hold — asked of its path, its schema and what `record` holds of it
    — required, the rest left out where nothing changed, so a quiet turn
    costs few tokens. An object is required while a key of its is."""
    sent: dict[str, Any] = {}
    required: list[str] = []
    for name, node in properties.items():
        plain = {key: value for key, value in node.items() if key not in (SCOPE, _TITLE)}
        value = record.get(name)
        needed = is_required((*path, name), node, value)
        if is_object_with_keys(node):
            inner = response_schema(
                node["properties"], as_object(value), is_required, (*path, name)
            )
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
        value = json.dumps(_empty_value(node), ensure_ascii=False, separators=(",", ":"))
        line = f"{json.dumps(name, ensure_ascii=False)}:{value}{comma}"
        lines.append(f"{line}  // {notes}" if notes else line)
    return "\n".join(["{", *lines, "}"])


def conform(
    properties: Mapping[str, Schema], values: Record, blanks: Collection[str] = ()
) -> dict[str, Any]:
    """`values` shaped by `properties`: each key's value where it is of the
    key's type — texts trimmed, a list's empty texts left out, a text among
    `blanks` read as nothing — and the type's empty one where it is not, no
    value for a number."""
    filled: dict[str, Any] = {}
    for name, node in properties.items():
        value = values.get(name)
        kind = node.get("type")
        if is_object_with_keys(node):
            filled[name] = conform(node["properties"], as_object(value), blanks)
        elif kind == "object":
            filled[name] = {
                key: text.strip()
                for key, text in as_object(value).items()
                if isinstance(text, str) and text.strip()
            }
        elif kind == "array":
            filled[name] = as_texts(value)
        elif kind == "boolean":
            filled[name] = value if isinstance(value, bool) else False
        elif kind == "integer":
            filled[name] = as_integer(value)
        else:
            text = value.strip() if isinstance(value, str) else ""
            filled[name] = "" if text in blanks else text
    return filled


def merge_by_scope(old: Record, new: Record, properties: Mapping[str, Schema]) -> dict[str, Any]:
    """`old` with `new` laid over it key by key: a key the record shows
    (`in`) is a change, its value laid on only where it says something;
    any other is the update's own, its value always. A key of `old` not
    among `properties` is kept."""
    laid = dict(old)
    for name, node in properties.items():
        value = new.get(name)
        if is_object_with_keys(node):
            laid[name] = merge_by_scope(
                as_object(old.get(name)), as_object(value), node["properties"]
            )
        elif "in" not in node.get(SCOPE, ()) or not is_empty(value):
            laid[name] = value
    return laid


def merge_patch(target: Record, patch: Record) -> dict[str, Any]:
    """`target` once `patch` (a JSON Merge Patch, RFC 7396) is laid on: an
    object's keys merged one by one, a value — a list whole — replacing
    what stood, `null` taking a key out; an object left empty dropped."""
    laid = dict(target)
    for name, value in patch.items():
        if value is None:
            laid.pop(name, None)
        elif isinstance(value, Mapping):
            inner = merge_patch(as_object(laid.get(name)), value)
            if inner:
                laid[name] = inner
            else:
                laid.pop(name, None)
        else:
            laid[name] = value
    return laid


def prune(values: Record) -> dict[str, Any]:
    """`values` without the empty ones — a text, a list or an object with
    nothing in it, an object left so once pruned among them: an update as
    the model said it, and what the play's context is told."""
    kept: dict[str, Any] = {}
    for name, value in values.items():
        held = prune(value) if isinstance(value, Mapping) else value
        if not is_empty(held):
            kept[name] = held
    return kept


def as_integer(value: object) -> int | None:
    """`value` as a whole number — an integer, or a float with nothing after
    its point — else None; never a boolean."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def is_empty(value: object) -> bool:
    """Whether `value` says nothing: no value, or a text, a list or an
    object with nothing in it — `False` says something."""
    return value in ("", [], {}, None)


def as_texts(value: object) -> list[str]:
    """`value` as a list of texts, each trimmed, the empty ones left out."""
    items = value if isinstance(value, list) else []
    return [text for item in items if isinstance(item, str) and (text := item.strip())]


def as_object(value: object) -> Record:
    """`value` where it is a JSON object; an empty one for anything else."""
    return value if isinstance(value, dict) else {}


def _empty_value(node: Schema) -> object:
    """What a key holds before anything is said of it, as the model is
    shown it: empty of its type, an object as its keys — an open map
    empty."""
    if is_object_with_keys(node):
        return {name: _empty_value(inner) for name, inner in node["properties"].items()}
    return _EMPTY.get(node.get("type", ""), "")


def _descriptions(node: Schema, path: str = "") -> list[tuple[str, str]]:
    """What a key is for: its description and those of the keys inside it,
    each by its dotted path under `path` — "" for the key's own."""
    found = [(path, str(node["description"]))] if node.get("description") else []
    for name, inner in node.get("properties", {}).items():
        found += _descriptions(inner, f"{path}.{name}" if path else name)
    return found
