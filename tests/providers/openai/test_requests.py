"""How a request is written: the two streaming bodies, pictures on their
own messages, the prompt-cache marks, and the field that holds an answer
to a JSON schema."""

import base64
from dataclasses import dataclass
from typing import Any

from otaku.providers import Image
from otaku.providers.openai.requests import (
    chat_completion_body,
    response_format,
    text_completion_body,
)


@dataclass(frozen=True)
class _Turn:
    role: str
    body: str
    images: tuple[Image, ...] = ()
    volatile: bool = False


def _turns(*pairs: tuple[str, str]) -> list[_Turn]:
    return [_Turn(role, body) for role, body in pairs]


def _messages(body: dict[str, object]) -> list[Any]:
    messages = body["messages"]
    assert isinstance(messages, list)
    return messages


def _label(held: dict[str, object]) -> object:
    """The name a `response_format` labels its schema with."""
    named = held["json_schema"]
    assert isinstance(named, dict)
    return named["name"]


class TestChatBody:
    def test_the_shape_of_a_streaming_chat_request(self) -> None:
        turns = _turns(("system", "s"), ("user", "u"))
        assert chat_completion_body("m", turns, {"temperature": 0.7}) == {
            "model": "m",
            "messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}],
            "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": 0.7,
        }

    def test_the_messages_stay_plain_strings_without_marks_or_images(self) -> None:
        body = chat_completion_body("m", _turns(("user", "u"), ("assistant", "a")), {})
        assert all(isinstance(m["content"], str) for m in _messages(body))


class TestImages:
    def test_pictures_ride_their_own_message_as_parts_after_its_text(self) -> None:
        png = Image(data=b"\x89PNG", media_type="image/png")
        turns = [_Turn("user", "first", (png,)), _Turn("assistant", "seen"), _Turn("user", "look")]
        messages = _messages(chat_completion_body("m", turns, {}))
        encoded = base64.b64encode(b"\x89PNG").decode("ascii")
        assert messages[0] == {
            "role": "user",
            "content": [
                {"type": "text", "text": "first"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{encoded}"}},
            ],
        }
        # The rows without pictures stay plain strings, later ones included.
        assert messages[1] == {"role": "assistant", "content": "seen"}
        assert messages[2] == {"role": "user", "content": "look"}

    def test_an_empty_text_gets_no_empty_part(self) -> None:
        # The catalogs refuse an empty text part.
        jpeg = Image(data=b"\xff\xd8", media_type="image/jpeg")
        messages = _messages(chat_completion_body("m", [_Turn("user", "", (jpeg,))], {}))
        assert [p["type"] for p in messages[0]["content"]] == ["image_url"]


class TestCacheMarks:
    def test_the_system_row_and_the_last_row_are_marked_the_middle_stays_plain(self) -> None:
        turns = _turns(("system", "s"), ("user", "u1"), ("assistant", "a1"), ("user", "u2"))
        messages = _messages(chat_completion_body("m", turns, {}, cache_ttl="5m"))
        assert messages[0]["content"] == [
            {"type": "text", "text": "s", "cache_control": {"type": "ephemeral"}}
        ]
        assert messages[1]["content"] == "u1" and messages[2]["content"] == "a1"
        assert messages[3]["content"] == [
            {"type": "text", "text": "u2", "cache_control": {"type": "ephemeral"}}
        ]

    def test_the_trailing_mark_sits_above_the_first_volatile_row(self) -> None:
        # A volatile row reads differently next request: a mark on it, or
        # after it, would cache a prefix no later request can match.
        turns = [_Turn("system", "s"), _Turn("user", "u1"), _Turn("assistant", "a1")]
        turns += [_Turn("user", "u2", volatile=True), _Turn("assistant", "a2", volatile=True)]
        messages = _messages(chat_completion_body("m", turns, {}, cache_ttl="5m"))
        assert messages[2]["content"] == [
            {"type": "text", "text": "a1", "cache_control": {"type": "ephemeral"}}
        ]
        assert [m["content"] for m in messages[3:]] == ["u2", "a2"]

    def test_with_every_row_volatile_the_system_row_alone_is_marked(self) -> None:
        turns = [_Turn("system", "s"), _Turn("user", "u", volatile=True)]
        messages = _messages(chat_completion_body("m", turns, {}, cache_ttl="5m"))
        assert "cache_control" in messages[0]["content"][0]
        assert messages[1]["content"] == "u"
        alone = [_Turn("user", "u", volatile=True)]
        assert _messages(chat_completion_body("m", alone, {}, cache_ttl="5m")) == [
            {"role": "user", "content": "u"}
        ]

    def test_an_hour_is_spelled_five_minutes_is_the_default_and_is_not(self) -> None:
        messages = _messages(chat_completion_body("m", _turns(("user", "u")), {}, cache_ttl="1h"))
        assert messages[0]["content"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}

    def test_no_ttl_marks_nothing(self) -> None:
        turns = _turns(("system", "s"), ("user", "u"))
        assert _messages(chat_completion_body("m", turns, {}, cache_ttl=None)) == [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
        ]

    def test_a_marked_row_with_pictures_is_marked_on_its_last_part(self) -> None:
        # So the pictures sit inside the cached prefix, not after it.
        png = Image(data=b"\x89PNG", media_type="image/png")
        turns = [_Turn("user", "look", (png,))]
        messages = _messages(chat_completion_body("m", turns, {}, cache_ttl="5m"))
        parts = messages[0]["content"]
        assert [p["type"] for p in parts] == ["text", "image_url"]
        assert "cache_control" not in parts[0]
        assert parts[1]["cache_control"] == {"type": "ephemeral"}


class TestTextBody:
    def test_the_shape_of_a_streaming_text_request(self) -> None:
        assert text_completion_body("m", "Once upon", {"stop": ["\n"]}) == {
            "model": "m",
            "prompt": "Once upon",
            "stream": True,
            "stream_options": {"include_usage": True},
            "stop": ["\n"],
        }


class TestResponseFormat:
    def test_the_answer_is_held_to_the_schema_under_its_name(self) -> None:
        schema = {
            "type": "object",
            "properties": {"moved": {"type": "boolean"}},
            "required": ["moved"],
        }
        assert response_format("track", schema) == {
            "type": "json_schema",
            "json_schema": {"name": "track", "strict": True, "schema": schema},
        }

    def test_strict_only_where_every_key_is_required_at_every_depth(self) -> None:
        closed = {
            "type": "object",
            "properties": {
                "stage": _object(left=_array(_object(name={"type": "string"}))),
                "place": {"type": "string"},
            },
            "required": ["stage", "place"],
        }
        assert _strict(response_format("state", closed))
        top = {**closed, "required": ["stage"]}
        assert not _strict(response_format("state", top))
        inner = {
            **closed,
            "properties": {
                **closed["properties"],
                "stage": {
                    "type": "object",
                    "properties": {"left": {"type": "string"}, "joined": {"type": "string"}},
                    "required": ["left"],
                },
            },
        }
        assert not _strict(response_format("state", inner))
        in_items = {
            **closed,
            "properties": {
                **closed["properties"],
                "stage": _object(
                    left=_array({"type": "object", "properties": {"name": {"type": "string"}}})
                ),
            },
        }
        assert not _strict(response_format("state", in_items))

    def test_a_name_keeps_its_letters_digits_underscores_and_hyphens(self) -> None:
        assert _label(response_format("Track-2_b", {})) == "Track-2_b"

    def test_anything_else_in_a_name_is_respelled(self) -> None:
        assert _label(response_format("lore pass: scene 2", {})) == "lore_pass__scene_2"

    def test_an_empty_name_is_answer(self) -> None:
        assert _label(response_format("", {})) == "answer"


def _strict(fmt: dict[str, object]) -> bool:
    return bool(fmt["json_schema"]["strict"])  # type: ignore[index]


def _object(**properties: object) -> dict[str, object]:
    """An object schema requiring every key it has."""
    return {"type": "object", "properties": properties, "required": list(properties)}


def _array(items: dict[str, object]) -> dict[str, object]:
    return {"type": "array", "items": items}
