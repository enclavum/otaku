"""The import side of a story file.

The document's contract is the round-trip: `parse_story(render_story(x))`
returns `x` exactly — titles, system, story-so-far, cast with aliases and
descriptions, scenes with spans, summaries and journals, and messages
with their kind, pin, speaker, and verbatim template and bodies — a
template exported in the single braces of before read as the double
ones. A file without
the export marker parses as None; a declared format above the reader's
raises, while any older or absent one is read.

A story file is read by the format its name and its contents agree on
(`read_story_file`): the document, a SillyTavern chat, or plain text; a
file no format claims is unknown, and one a format claims but whose
reader finds no story is refused as that format, never read as another.
"""

import json

import pytest

from otaku.backend.formats.stories import (
    EXPORT_FORMAT_VERSION,
    ExportedCharacter,
    ExportedJournal,
    ExportedMessage,
    ExportedScene,
    ExportedStory,
)
from otaku.backend.formats.stories.exports import render_story
from otaku.backend.formats.stories.imports import (
    NewerFormatError,
    UnknownFormatError,
    UnreadableFileError,
    parse_story,
    read_story_file,
)

FULL = ExportedStory(
    title="Болотная часовня",
    system="Ты — рассказчик.",
    cast=(
        ExportedCharacter(
            "Кассиан",
            ("Кас",),
            "усталый наёмник",
            # Deliberately structure-shaped content: the profile block must
            # survive lines that look like the document's own headings and
            # roster bullets.
            profile='name = "Кассиан"\n\ndescription = """\n### Глава\n- **точка** списка\n"""',
        ),
        ExportedCharacter("Элоиза"),
    ),
    scenes=(
        ExportedScene(
            title="Часовня",
            span=(1, 3),
            summary="Кассиан входит и встречает Элоизу.",
            history="Кассиан пришёл в часовню.\nТам ждала Элоиза.",
            journals=(
                ExportedJournal(
                    "Кассиан", entry="Я вошёл.", state="у алтаря", history="Всё, что я видел."
                ),
                ExportedJournal("Элоиза", entry="Он пришёл.", state="в тени"),
            ),
        ),
        # The newest scene's history doubles as the document's story-so-far
        # preface; the round-trip proves the fold never overwrites it.
        ExportedScene(span=(4, 4), summary="Разговор продолжается.", history="Кассиан в часовне."),
    ),
    messages=(
        ExportedMessage(role="user", body="Я вхожу в часовню.", speaker="Кассиан"),
        ExportedMessage(role="assistant", body="Дверь скрипит.\n\nВнутри темно.", pinned=True),
        ExportedMessage(
            role="user",
            body="Кто здесь?",
            template="((OOC: The user writes as Кассиан.))\n{{body}}",
        ),
        ExportedMessage(role="assistant", body="Хороший план.", kind="ooc", pinned=True),
        ExportedMessage(role="user", body="Тишина висела в воздухе.", kind="narration"),
        ExportedMessage(
            role="user",
            body="/chapter The Night",
            kind="chapter",
            template='((OOC: Chapter "{{body}}" starts here.))',
        ),
    ),
)


class TestRoundTrip:
    def test_a_full_story_survives_exactly(self) -> None:
        assert parse_story(render(FULL)) == FULL

    def test_a_body_led_by_a_heading_survives(self) -> None:
        x = ExportedStory(
            messages=(ExportedMessage(role="user", body="### Chapter One\nThe hall was dark."),)
        )
        assert parse_story(render(x)) == x

    def test_a_body_with_a_section_heading_keeps_later_messages(self) -> None:
        x = ExportedStory(
            messages=(
                ExportedMessage(role="user", body="## Recap\nSo far so good."),
                ExportedMessage(role="assistant", body="A later reply."),
            )
        )
        assert parse_story(render(x)) == x

    def test_an_unbalanced_fence_swallows_nothing(self) -> None:
        x = ExportedStory(
            messages=(
                ExportedMessage(role="user", body="An unbalanced fence:\n```\ncode here"),
                ExportedMessage(role="assistant", body="The next reply."),
            )
        )
        assert parse_story(render(x)) == x

    def test_an_escape_shaped_line_survives(self) -> None:
        x = ExportedStory(
            messages=(ExportedMessage(role="user", body="\\### literally backslashed"),)
        )
        assert parse_story(render(x)) == x

    def test_a_summary_and_a_system_with_headings_survive(self) -> None:
        x = ExportedStory(
            system="## House rules\nNo dragons.",
            scenes=(
                ExportedScene(
                    title="One",
                    span=(1, 1),
                    summary="## Twist\nIt happened.",
                    history="### So far\nA guest arrived.",
                ),
            ),
            messages=(ExportedMessage(role="user", body="Hi."),),
        )
        assert parse_story(render(x)) == x

    def test_a_bare_story_survives(self) -> None:
        bare = ExportedStory(
            messages=(
                ExportedMessage(role="user", body="Hi."),
                ExportedMessage(role="assistant", body="Hello."),
            )
        )
        assert parse_story(render(bare)) == bare

    def test_multiline_framing_survives_verbatim(self) -> None:
        template = "((OOC: line one.\n\nline two.))\n{{body}}"
        export = ExportedStory(
            messages=(ExportedMessage(role="user", body="Go.", template=template),)
        )
        parsed = parse_story(render(export))
        assert parsed is not None
        assert parsed.messages[0].template == template

    def test_body_edges_strip_but_interior_blank_lines_stay(self) -> None:
        export = ExportedStory(messages=(ExportedMessage(role="assistant", body="One.\n\nTwo."),))
        parsed = parse_story(render(export))
        assert parsed is not None
        assert parsed.messages[0].body == "One.\n\nTwo."


class TestParseExport:
    def test_text_without_the_marker_is_not_an_export(self) -> None:
        assert parse_story("# A story\n\nJust some prose.") is None

    def test_the_title_comes_from_the_heading(self) -> None:
        parsed = parse_story(render(FULL))
        assert parsed is not None
        assert parsed.title == "Болотная часовня"


class TestFormatVersion:
    """The reader's law: every older format parses, a newer declared one
    is refused, and a block with no version line is read best-effort."""

    def test_an_older_format_parses(self) -> None:
        older = _with_version(render(FULL), "format-version: 1")
        assert parse_story(older) == FULL

    def test_a_newer_format_is_refused(self) -> None:
        newer = _with_version(render(FULL), f"format-version: {EXPORT_FORMAT_VERSION + 1}")
        with pytest.raises(NewerFormatError):
            parse_story(newer)

    def test_no_version_line_is_read_best_effort(self) -> None:
        assert parse_story(_with_version(render(FULL), "")) == FULL

    def test_an_old_documents_story_so_far_folds_onto_the_newest_scene(self) -> None:
        # Before format 3, the arc lived only in the `### Story so far`
        # block; the parser IS the upward migration, so it lands as the
        # newest scene's own history.
        doc = (
            "<!-- otaku export\nformat-version: 2\n-->\n\n## Story\n\n"
            "### Story so far\n\nA guest arrived.\n\n## Scenes\n\n"
            "### 1 · One\n- **Messages:** 1\n\nIt happened.\n\n"
            "## Messages\n\n### 1 · user\nHi.\n"
        )
        parsed = parse_story(doc)
        assert parsed is not None
        assert parsed.scenes[-1].history == "A guest arrived."


class TestReadStoryFile:
    def test_the_document_reads_back_whole(self) -> None:
        assert read_story_file(render(FULL), "chapel.md") == (FULL, "document")

    def test_a_sillytavern_chat_reads_as_one(self) -> None:
        lines = (
            {"user_name": "You", "character_name": "Elara"},
            {"name": "You", "is_user": True, "mes": "Hello."},
        )
        story, kind = read_story_file("\n".join(map(json.dumps, lines)), "elara.jsonl")
        assert (kind, [message.body for message in story.messages]) == ("sillytavern", ["Hello."])

    def test_plain_text_reads_as_one(self) -> None:
        story, kind = read_story_file("The rain came down.", "rain.txt")
        assert (kind, [message.body for message in story.messages]) == (
            "plaintext",
            ["The rain came down."],
        )

    def test_a_name_is_matched_whatever_its_case(self) -> None:
        assert read_story_file("The rain came down.", "RAIN.TXT")[1] == "plaintext"

    def test_a_file_whose_name_and_contents_agree_on_no_format_is_unknown(self) -> None:
        for text, name in (
            ("# Just notes", "notes.md"),  # no export marker
            ("plain words", "chat.jsonl"),  # no object
            (render(FULL), "chapel.docx"),  # no format's name
        ):
            with pytest.raises(UnknownFormatError):
                read_story_file(text, name)

    def test_a_file_its_format_cannot_read_is_refused_as_that_format(self) -> None:
        for text, name, kind in (
            ('{"hello": 1}', "x.jsonl", "sillytavern"),
            ("  \n ", "empty.txt", "plaintext"),
        ):
            with pytest.raises(UnreadableFileError) as refused:
                read_story_file(text, name)
            assert refused.value.kind == kind

    def test_a_document_a_newer_otaku_wrote_is_refused(self) -> None:
        newer = _with_version(render(FULL), f"format-version: {EXPORT_FORMAT_VERSION + 1}")
        with pytest.raises(NewerFormatError):
            read_story_file(newer, "chapel.md")


class TestMessageHeaders:
    """The header's trailing fields — a bare speaker, a JSON-quoted
    template, or both, in that order; anything unparseable degrades to
    absent rather than corrupting the message."""

    def parse_one(self, header: str) -> ExportedMessage:
        doc = f"<!-- otaku export\n-->\n\n## Messages\n\n### {header}\nBody.\n"
        parsed = parse_story(doc)
        assert parsed is not None and len(parsed.messages) == 1
        return parsed.messages[0]

    def test_a_bare_header(self) -> None:
        message = self.parse_one("1 · user")
        assert (message.speaker, message.template) == (None, None)

    def test_a_speaker_alone(self) -> None:
        message = self.parse_one("1 · user · Рин")
        assert (message.speaker, message.template) == ("Рин", None)

    def test_a_framing_alone(self) -> None:
        message = self.parse_one('1 · user · "((OOC: x))\\n{{body}}"')
        assert message.speaker is None
        assert message.template == "((OOC: x))\n{{body}}"

    def test_a_framing_exported_before_reads_in_the_double_braces(self) -> None:
        message = self.parse_one('1 · user · "((OOC: As {name}.))\\n{body} {mood}"')
        assert message.template == "((OOC: As {{name}}.))\n{{body}} {mood}"

    def test_a_speaker_and_a_template(self) -> None:
        message = self.parse_one('1 · user (ooc) · Рин · "((OOC: y))"')
        assert message.kind == "ooc"
        assert message.speaker == "Рин"
        assert message.template == "((OOC: y))"

    def test_a_chapters_row(self) -> None:
        message = self.parse_one('1 · user (chapter) · "((OOC: Chapter \\"{{body}}\\"))"')
        assert (message.kind, message.template) == ("chapter", '((OOC: Chapter "{{body}}"))')

    def test_a_pin_stands_after_the_kind_or_alone(self) -> None:
        for kind in ("ooc", "narration", "card", "chapter"):
            message = self.parse_one(f"1 · user ({kind}, pinned)")
            assert (message.kind, message.pinned) == (kind, True), kind
            assert not self.parse_one(f"1 · user ({kind})").pinned, kind
        message = self.parse_one("1 · assistant (pinned)")
        assert (message.role, message.kind, message.pinned) == ("assistant", "dialogue", True)
        assert not self.parse_one("1 · assistant").pinned

    def test_a_pin_keeps_the_speaker_and_the_template(self) -> None:
        message = self.parse_one('1 · user (ooc, pinned) · Рин · "((OOC: y))"')
        assert (message.pinned, message.speaker, message.template) == (True, "Рин", "((OOC: y))")
        message = self.parse_one("1 · user (pinned) · Рин")
        assert (message.pinned, message.speaker, message.template) == (True, "Рин", None)
        message = self.parse_one('1 · user (pinned) · "((OOC: z))"')
        assert (message.pinned, message.speaker, message.template) == (True, None, "((OOC: z))")

    def test_a_mark_the_export_never_writes_is_no_header(self) -> None:
        # The pin follows the kind, as the export writes it; any other
        # spelling leaves the message out rather than guessing at it.
        for header in ("1 · user (pinned, ooc)", "1 · user (ooc pinned)", "1 · user (starred)"):
            doc = f"<!-- otaku export\n-->\n\n## Messages\n\n### {header}\nBody.\n"
            parsed = parse_story(doc)
            assert parsed is not None and len(parsed.messages) == 0, header

    def test_an_unterminated_framing_degrades_to_absent(self) -> None:
        message = self.parse_one('1 · user · Рин · "unterminated')
        assert message.speaker == "Рин"
        assert message.template is None
        assert message.body == "Body."

    def test_a_non_string_after_the_quote_degrades_to_absent(self) -> None:
        assert self.parse_one('1 · user · "123"').template == "123"
        assert self.parse_one("1 · user · [1]").speaker == "[1]"


def render(export: ExportedStory) -> str:
    return render_story(
        export, otaku_version="0.2.0", model="omlx/test", exported="2026-07-29 12:00"
    )


def _with_version(document: str, line: str) -> str:
    """The document with its format-version line replaced by `line` —
    dropped entirely when `line` is empty."""
    current = f"format-version: {EXPORT_FORMAT_VERSION}\n"
    return document.replace(current, f"{line}\n" if line else "")
