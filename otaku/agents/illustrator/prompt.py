"""What the illustrator's prompt job returns: the structured prompt of a
moment's picture (`IllustratorStructuredPrompt`) — the caption, the
picture in words, its shape and who is in frame — its schema as its
file holds it (`format/schema.json`, `STRUCTURED_PROMPT_SCHEMA`), an
answer beside it for a reader (`format/example.jsonc`, each key with
its description); the schema an engine is sent
(`build_response_schema`) — as a model is shown it is every story
completion's (`agents.schema.generate_schema_example`); and the model's
JSON parsed (`parse_structured_prompt`), leniently where nothing is lost
by it."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.resources import files
from typing import Any

from otaku.integrations import DrawingAspect


def _load() -> Mapping[str, Any]:
    """The structured prompt's schema, read from its file. Raises
    ValueError where its shapes are not `DrawingAspect`'s, in its order: a
    drawing is asked for in one of them."""
    folder = files(__name__.rpartition(".")[0]) / "format"
    schema: Mapping[str, Any] = json.loads((folder / "schema.json").read_text(encoding="utf-8"))
    aspects = schema["properties"]["aspect"]["enum"]
    if aspects != [aspect.value for aspect in DrawingAspect]:
        raise ValueError(f"the structured prompt's shapes {aspects} are not the drawings'")
    return schema


# The structured prompt's schema as its file holds it: what the one a
# prompt job sends is made of (`build_response_schema`), never sent as is.
STRUCTURED_PROMPT_SCHEMA = _load()


@dataclass(frozen=True)
class IllustratorStructuredPrompt:
    """What to draw of a moment: the picture's title (`caption`), the
    picture itself in words (`prompt`), its shape, and the names of
    everyone in frame (`characters`)."""

    caption: str
    prompt: str
    aspect: DrawingAspect
    characters: tuple[str, ...]

    def to_json(self) -> dict[str, Any]:
        """The structured prompt as an illustration keeps it."""
        return {
            "caption": self.caption,
            "prompt": self.prompt,
            "aspect": self.aspect.value,
            "characters": list(self.characters),
        }


def build_response_schema(properties: Mapping[str, Any]) -> dict[str, Any]:
    """`properties` as the object an engine is sent: every key required and
    no other allowed, so the engine holds the model to a whole answer."""
    return {
        "type": "object",
        "properties": dict(properties),
        "required": list(properties),
        "additionalProperties": False,
    }


def parse_structured_prompt(raw: str) -> IllustratorStructuredPrompt:
    """`raw`, what the model returned, parsed: a JSON object, a fence
    around it taken off; a shape off its list read as square, an empty
    name left out. Raises ValueError where it is no JSON object, or gives
    no prompt."""
    text = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        found = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"the response is not JSON ({e.msg})") from e
    if not isinstance(found, dict):
        raise ValueError("the response is not a JSON object")
    prompt = _text(found.get("prompt"))
    if not prompt:
        raise ValueError("the response gives no prompt")
    characters = found.get("characters")
    return IllustratorStructuredPrompt(
        caption=_text(found.get("caption")),
        prompt=prompt,
        aspect=DrawingAspect.__members__.get(
            _text(found.get("aspect")).upper(), DrawingAspect.SQUARE
        ),
        characters=tuple(
            name for name in map(_text, characters if isinstance(characters, list) else []) if name
        ),
    )


def _text(value: object) -> str:
    """A value as text, trimmed; "" for anything that is no text."""
    return value.strip() if isinstance(value, str) else ""
