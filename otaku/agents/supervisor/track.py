"""What a track holds (`store.tracks`): the model's answer, and the
story's state the answer makes.

The answer is one JSON object, held to `ANSWER_SCHEMA` where the model
can be and read leniently where it cannot (`read_answer`). It reports
CHANGES against a record, the state at the newest track on the story's
chain (`record_text`), never the state over again — a model judges a
change well, and copies a list without ever shortening it — and
`apply_answer` makes the state of the two. A call covers every message
since the record, however many: a reply the reader was faster than is
caught up by the next call.
"""

import json
from collections.abc import Mapping
from typing import Any

from otaku.formatting import parse_json_object

# The answer's members — every one always there, so an absent one is
# never read as "no change" — and what the answer is held to.
_MEMBERS = (
    "scene",
    "conversation",
    "characters",
    "lorebook_keys",
    "picture",
    "task",
    "question",
)

_TEXT: Mapping[str, object] = {"type": "string"}

_TEXTS: Mapping[str, object] = {"type": "array", "items": _TEXT}


def _object(properties: Mapping[str, object]) -> Mapping[str, object]:
    """A JSON schema object holding exactly `properties`, every one."""
    return {
        "type": "object",
        "properties": dict(properties),
        "required": list(properties),
        "additionalProperties": False,
    }


_CHARACTER_FIELDS = ("position", "doing", "wearing", "mood")

ANSWER_SCHEMA = _object(
    {
        "scene": _object(
            {
                "new_scene": {"type": "boolean"},
                "place_name": _TEXT,
                "place_look": _TEXT,
                "daytime": _TEXT,
                "characters_left": _TEXTS,
                "characters_joined": _TEXTS,
            }
        ),
        "conversation": _object(
            {
                "last_speaker": _TEXT,
                "addressed": _TEXTS,
                "speaks_next": _TEXTS,
                "may_interrupt": _TEXTS,
            }
        ),
        "characters": _object(
            {
                "state": {
                    "type": "array",
                    "items": _object({"name": _TEXT, **dict.fromkeys(_CHARACTER_FIELDS, _TEXT)}),
                }
            }
        ),
        "lorebook_keys": _TEXTS,
        "picture": _object(
            {
                "draw": {"type": ["boolean", "null"]},
                "aspect": _TEXT,
                "rating": _TEXT,
                "moment": _TEXT,
            }
        ),
        "task": _TEXT,
        "question": _TEXT,
    }
)


def record_text(state: Mapping[str, Any]) -> str:
    """The record a question is asked against: what of `state` stands
    until something changes it — the place and its look, the time of
    day, who is there and how each of them stands, what the author's
    task has come to — as the JSON the model reads. What is of a turn
    alone is never fed back. An empty one for a story with no track yet."""
    present = _names(state.get("present"))
    here = {name.casefold() for name in present}
    record = {
        "place_name": _text(state.get("place_name")),
        "place_look": _text(state.get("place_look")),
        "daytime": _text(state.get("daytime")),
        "present": present,
        "characters": [
            row for row in _characters(state.get("characters")) if row["name"].casefold() in here
        ],
        "task": _text(state.get("task")),
    }
    return json.dumps(record, ensure_ascii=False)


def read_answer(text: str) -> dict[str, Any]:
    """The answer as `ANSWER_SCHEMA` shapes it, read leniently: the JSON object
    `text` holds, each member taken where it is of its type and at its
    "nothing changed" where it is not. Raises ValueError for a text
    holding no object, or an object with none of the members: an answer
    to another question is not "nothing changed"."""
    data = parse_json_object(text)
    if not set(data) & set(_MEMBERS):
        raise ValueError("the reply holds none of the answer's members")
    scene = _mapping(data.get("scene"))
    conversation = _mapping(data.get("conversation"))
    picture = _mapping(data.get("picture"))
    draw = picture.get("draw")
    return {
        "scene": {
            "new_scene": scene.get("new_scene") is True,
            "place_name": _text(scene.get("place_name")),
            "place_look": _text(scene.get("place_look")),
            "daytime": _text(scene.get("daytime")),
            "characters_left": _names(scene.get("characters_left")),
            "characters_joined": _names(scene.get("characters_joined")),
        },
        "conversation": {
            "last_speaker": _text(conversation.get("last_speaker")),
            "addressed": _names(conversation.get("addressed")),
            "speaks_next": _names(conversation.get("speaks_next")),
            "may_interrupt": _names(conversation.get("may_interrupt")),
        },
        "characters": {"state": _characters(_mapping(data.get("characters")).get("state"))},
        "lorebook_keys": _names(data.get("lorebook_keys")),
        "picture": {
            "draw": draw if isinstance(draw, bool) else None,
            "aspect": _text(picture.get("aspect")),
            "rating": _text(picture.get("rating")),
            "moment": _text(picture.get("moment")),
        },
        "task": _text(data.get("task")),
        "question": _text(data.get("question")),
    }


def apply_answer(state: Mapping[str, Any], answer: Mapping[str, Any]) -> dict[str, Any]:
    """The story's state once `answer` (`read_answer`'s) is applied to
    `state`, the one it was asked against. What stands is changed only
    where the answer says so: the place where it names a new one — its
    look with it, or the look alone where the place stays — the time of
    day where it names one, the stage by who left and who joined, a
    character's standing field by field where it reports one, the task's
    account where it has a new one. The scenes are counted, the first
    with the first record. What is of the turn alone — who spoke and who
    may speak next, the lorebook keys, the picture, the question to the
    author — is the answer's each time. A key of `state` this build does
    not know is kept."""
    scene = answer["scene"]
    gone = {name.casefold() for name in scene["characters_left"]}
    stage = [name for name in _names(state.get("present")) if name.casefold() not in gone]
    present = _names([*stage, *scene["characters_joined"]])
    moved = bool(scene["place_name"])
    standing = {row["name"].casefold(): row for row in _characters(state.get("characters"))}
    for row in answer["characters"]["state"]:
        held = standing.get(row["name"].casefold(), {"name": row["name"]})
        standing[row["name"].casefold()] = {
            **held,
            **{field: value for field, value in row.items() if value},
        }
    counted = state.get("scene")
    scenes = counted if isinstance(counted, int) and not isinstance(counted, bool) else 0
    return {
        **state,
        "scene": scenes + 1 if scene["new_scene"] or not scenes else scenes,
        "place_name": scene["place_name"] or _text(state.get("place_name")),
        "place_look": scene["place_look"] or ("" if moved else _text(state.get("place_look"))),
        "daytime": scene["daytime"] or _text(state.get("daytime")),
        "present": present,
        "characters": list(standing.values()),
        "task": answer["task"] or _text(state.get("task")),
        "conversation": answer["conversation"],
        "lorebook_keys": answer["lorebook_keys"],
        "picture": answer["picture"],
        "question": answer["question"],
    }


def _text(value: object) -> str:
    """`value` as a text, trimmed; "" for anything else."""
    return value.strip() if isinstance(value, str) else ""


def _names(value: object) -> list[str]:
    """`value` as a list of names: its texts, trimmed, the empty ones
    and a second mention of one — in whatever case — left out."""
    names: list[str] = []
    seen: set[str] = set()
    for item in value if isinstance(value, list) else []:
        name = _text(item)
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            names.append(name)
    return names


def _mapping(value: object) -> Mapping[str, Any]:
    """`value` where it is a JSON object; an empty one for anything else."""
    return value if isinstance(value, dict) else {}


def _characters(value: object) -> list[dict[str, str]]:
    """`value` as characters' standings: each a name and its fields, as
    texts, trimmed — one without a name, and a second of one name in
    whatever case, left out."""
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in value if isinstance(value, list) else []:
        row = _mapping(item)
        name = _text(row.get("name"))
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            rows.append({"name": name, **{key: _text(row.get(key)) for key in _CHARACTER_FIELDS}})
    return rows
