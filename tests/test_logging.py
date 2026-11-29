"""The logs' pure parts, tested from their contract.

`logs_dir` is where a home folder keeps its logs. The request log keeps
what the model was told, a picture elided to a note of its size
(`RequestLog.elide_pictures`, the body otherwise untouched, the request
itself never changed), and reads a parts-form message back as one line,
a picture marked by its type and how much rode (`RequestLog.parts_text`).
What touches the files — writing, pruning, reading back — is the
scenarios'.
"""

from pathlib import Path

from otaku.logging import RequestLog, logs_dir


class TestLogsDir:
    def test_a_home_folder_keeps_its_logs_in_logs(self) -> None:
        assert logs_dir(Path("/home/otaku")) == Path("/home/otaku/logs")


class TestElidePictures:
    """A request's pictures are logged as their size, never their bytes."""

    def test_a_data_url_becomes_a_note_of_its_size(self) -> None:
        body = {
            "model": "m",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "look"},
                        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
                    ],
                },
            ],
        }
        elided = RequestLog.elide_pictures(body)
        parts = elided["messages"][0]["content"]  # type: ignore[index]
        assert parts[0] == {"type": "text", "text": "look"}
        assert parts[1] == {
            "type": "image_url",
            "image_url": {"url": "data:image/png;base64,<4 chars elided>"},
        }
        assert elided["model"] == "m"

    def test_plain_messages_and_a_body_without_any_come_back_as_they_are(self) -> None:
        plain = {"messages": [{"role": "user", "content": "look"}]}
        assert RequestLog.elide_pictures(plain) == plain
        assert RequestLog.elide_pictures({"prompt": "Once"}) == {"prompt": "Once"}

    def test_the_request_itself_is_not_changed(self) -> None:
        body = {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,BB"}}
                    ],
                }
            ]
        }
        RequestLog.elide_pictures(body)
        assert body["messages"][0]["content"][0]["image_url"]["url"] == "data:image/jpeg;base64,BB"  # type: ignore[index]


class TestPartsText:
    """A parts-form message reads as one line, a picture marked by its
    type and size — so a reader of the log sees that one rode the turn."""

    def test_a_picture_is_marked_beside_the_words(self) -> None:
        parts = [
            {"type": "text", "text": "What is this?"},
            {
                "type": "image_url",
                "image_url": {"url": "data:image/jpeg;base64,<312,044 chars elided>"},
            },
        ]
        assert RequestLog.parts_text(parts) == "What is this? [picture image/jpeg, 312,044 chars]"

    def test_a_line_written_before_eliding_is_sized_from_its_data(self) -> None:
        parts = [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]
        assert RequestLog.parts_text(parts) == "[picture image/png, 4 chars]"

    def test_text_parts_alone_read_as_before(self) -> None:
        parts = [{"type": "text", "text": "s", "cache_control": {"type": "ephemeral"}}]
        assert RequestLog.parts_text(parts) == "s"
