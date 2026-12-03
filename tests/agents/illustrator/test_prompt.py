"""What the illustrator's prompt job returns, tested from the module's
contract.

The structured prompt's schema is its file, held whole
(`STRUCTURED_PROMPT_SCHEMA`), its shapes the drawings' (`DrawingAspect`),
in their order; an answer beside it (`format/example.jsonc`) shows the
shape to a reader, each key with its description. An engine is sent the
schema closed — every key required, no other allowed — so it holds the
model to a whole answer (`build_response_schema`). The model's JSON is
parsed leniently where nothing is lost by it (`parse_structured_prompt`):
a fence around it taken off, a shape off its list read as square, an
empty name left out; no JSON object, or no prompt, refused. An
illustration keeps a structured prompt as its JSON (`to_json`).
"""

import json
import re
from importlib.resources import files

import pytest

from otaku.agents.illustrator.prompt import (
    STRUCTURED_PROMPT_SCHEMA,
    IllustratorStructuredPrompt,
    build_response_schema,
    parse_structured_prompt,
)
from otaku.integrations import DrawingAspect
from otaku.providers.openai.requests import response_format

FORMAT = files("otaku.agents.illustrator") / "format"
SCHEMA = json.loads((FORMAT / "schema.json").read_text(encoding="utf-8"))
EXAMPLE = (FORMAT / "example.jsonc").read_text(encoding="utf-8")


class TestTheFile:
    def test_it_is_held_whole(self) -> None:
        assert STRUCTURED_PROMPT_SCHEMA == SCHEMA

    def test_its_shapes_are_the_drawings_in_their_order(self) -> None:
        shapes = SCHEMA["properties"]["aspect"]["enum"]
        assert shapes == [aspect.value for aspect in DrawingAspect]

    def test_every_key_says_what_it_is_for(self) -> None:
        for name, node in SCHEMA["properties"].items():
            assert node.get("description"), name


class TestTheExample:
    def test_it_holds_the_schemas_keys_in_their_order(self) -> None:
        assert list(json.loads(_uncommented(EXAMPLE))) == list(SCHEMA["properties"])

    def test_each_key_is_commented_with_its_description(self) -> None:
        for name, node in SCHEMA["properties"].items():
            line = next(line for line in EXAMPLE.splitlines() if line.startswith(f'  "{name}"'))
            assert line.split("// ", 1)[1] == node["description"], name

    def test_it_reads_as_a_structured_prompt_and_back(self) -> None:
        answer = json.loads(_uncommented(EXAMPLE))
        structured = parse_structured_prompt(json.dumps(answer))
        assert structured.to_json() == answer


class TestBuildResponseSchema:
    def test_every_key_is_required_and_no_other_allowed(self) -> None:
        sent = build_response_schema(SCHEMA["properties"])
        assert sent["type"] == "object"
        assert sent["required"] == list(SCHEMA["properties"])
        assert sent["additionalProperties"] is False

    def test_the_keys_are_sent_as_the_file_has_them(self) -> None:
        assert build_response_schema(SCHEMA["properties"])["properties"] == SCHEMA["properties"]

    def test_the_files_own_keywords_are_not_sent(self) -> None:
        sent = build_response_schema(SCHEMA["properties"])
        assert "$schema" not in sent and "$comment" not in sent

    def test_the_engine_holds_the_model_to_it_strictly(self) -> None:
        sent = response_format("illustrator", build_response_schema(SCHEMA["properties"]))
        assert sent["json_schema"]["strict"] is True  # type: ignore[index]


class TestParseStructuredPrompt:
    def test_a_whole_answer_is_read_as_it_came(self) -> None:
        structured = parse_structured_prompt(_answer())
        assert structured == IllustratorStructuredPrompt(
            caption="The stairs",
            prompt="Mara on the stairs.",
            aspect=DrawingAspect.PORTRAIT,
            characters=("Mara", "Tomas"),
        )

    def test_its_texts_are_trimmed(self) -> None:
        structured = parse_structured_prompt(
            _answer(caption="  The stairs ", prompt=" Mara. ", characters=[" Mara "])
        )
        assert (structured.caption, structured.prompt) == ("The stairs", "Mara.")
        assert structured.characters == ("Mara",)

    @pytest.mark.parametrize("around", ["```json\nIT\n```", "```\nIT\n```", "\n  IT  \n"])
    def test_a_fence_around_it_is_taken_off(self, around: str) -> None:
        raw = around.replace("IT", _answer())
        assert parse_structured_prompt(raw).prompt == "Mara on the stairs."

    @pytest.mark.parametrize("shape", ["", "wide", None, 3])
    def test_a_shape_off_its_list_is_read_as_square(self, shape: object) -> None:
        assert parse_structured_prompt(_answer(aspect=shape)).aspect is DrawingAspect.SQUARE

    def test_a_shape_is_read_whatever_its_case(self) -> None:
        assert parse_structured_prompt(_answer(aspect="Landscape")).aspect is (
            DrawingAspect.LANDSCAPE
        )

    def test_an_empty_name_is_left_out(self) -> None:
        structured = parse_structured_prompt(_answer(characters=["Mara", "", "  ", 4, None]))
        assert structured.characters == ("Mara",)

    @pytest.mark.parametrize("characters", [None, "Mara", {"name": "Mara"}])
    def test_characters_that_are_no_list_are_nobody(self, characters: object) -> None:
        assert parse_structured_prompt(_answer(characters=characters)).characters == ()

    def test_a_missing_caption_is_empty(self) -> None:
        answer = json.loads(_answer())
        del answer["caption"]
        assert parse_structured_prompt(json.dumps(answer)).caption == ""

    @pytest.mark.parametrize("raw", ["", "not json", "{", "[1, 2]", '"text"', "null"])
    def test_what_is_no_json_object_is_refused(self, raw: str) -> None:
        with pytest.raises(ValueError):
            parse_structured_prompt(raw)

    @pytest.mark.parametrize("prompt", ["", "   ", None, 5])
    def test_an_answer_without_a_prompt_is_refused(self, prompt: object) -> None:
        with pytest.raises(ValueError):
            parse_structured_prompt(_answer(prompt=prompt))


class TestToJson:
    def test_an_illustration_keeps_every_key_the_schema_has(self) -> None:
        kept = parse_structured_prompt(_answer()).to_json()
        assert list(kept) == list(SCHEMA["properties"])

    def test_its_shape_is_kept_as_its_word(self) -> None:
        assert parse_structured_prompt(_answer()).to_json()["aspect"] == "portrait"

    def test_what_it_keeps_reads_back_as_the_same(self) -> None:
        structured = parse_structured_prompt(_answer())
        assert parse_structured_prompt(json.dumps(structured.to_json())) == structured


def _answer(**overrides: object) -> str:
    """A model's whole answer as JSON, `overrides` laid over it."""
    answer: dict[str, object] = {
        "caption": "The stairs",
        "prompt": "Mara on the stairs.",
        "aspect": "portrait",
        "characters": ["Mara", "Tomas"],
    }
    return json.dumps({**answer, **overrides})


def _uncommented(text: str) -> str:
    """JSON with a `//` comment after its values: the comments left out."""
    return re.sub(r"\s*//[^\n]*", "", text)
