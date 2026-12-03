"""How an agent's answer schema is walked and shown to the model: the
answer's shape as an example (`generate_schema_example`) — a key a line,
each with a placeholder of its type and what it is for — which a prompt
carries as `response_json`, and whether a schema node is an object with
keys of its own (`has_keys`). The schemas themselves are each agent's:
the supervisor's state (`agents.supervisor.schema`), the illustrator's
structured prompt (`agents.illustrator.prompt`)."""

import json
from collections.abc import Mapping
from typing import Any

# What a key of each type shows in a schema's example before anything is
# filled in (`_empty_value`).
_EMPTY_VALUES: Mapping[str, object] = {
    "string": "",
    "array": [],
    "boolean": False,
    "object": {},
    "integer": 0,
}


def generate_schema_example(schema: Mapping[str, Any]) -> str:
    """`schema`, an answer's, as the model is shown it in its prompt: a
    top-level key a line, unindented and its value whole on it — a model
    answers in the layout it is shown, and every space it writes costs a
    token — each empty of its type, a choice as its choices, and beside
    it what the key and the keys inside it are for."""
    properties: Mapping[str, Mapping[str, Any]] = schema["properties"]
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


def has_keys(node: Mapping[str, Any]) -> bool:
    """Whether `node` is an object the schema lists the keys of — never an
    open map (`additionalProperties` a schema), whose keys the model writes
    and which is read as one value."""
    return node.get("type") == "object" and not isinstance(
        node.get("additionalProperties"), Mapping
    )


def _empty_value(node: Mapping[str, Any]) -> object:
    """What a key holds before anything is said of it, as the model is
    shown it: empty of its type, an object as its keys — an open map
    empty — and a choice as its choices, "a | b"."""
    if "enum" in node:
        return " | ".join(str(choice) for choice in node["enum"])
    if has_keys(node):
        return {name: _empty_value(inner) for name, inner in node["properties"].items()}
    return _EMPTY_VALUES.get(node.get("type", ""), "")


def _descriptions(node: Mapping[str, Any], path: str = "") -> list[tuple[str, str]]:
    """What a key is for: its description and those of the keys inside it,
    each by its dotted path under `path` — "" for the key's own."""
    found = [(path, str(node["description"]))] if node.get("description") else []
    for name, inner in node.get("properties", {}).items():
        found += _descriptions(inner, f"{path}.{name}" if path else name)
    return found
