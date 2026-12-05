"""What every agent's completion about the story builds its request
from, tested from the module's contract.

The story's rows are composed as a request composes them
(`compose_messages`): a tool's call and result left out — the story, not
how a tool was asked — a card's row too, its character in the cast, and
a /draw line, which no model reads.
A prompt is its template cut at its split marks (`split_prompt`): each
text between them injected as the reader's and filed as the agent's, the
messages a mark names placed there as turns of their own — the first
after the prompt's text opening a paragraph — and nothing where a text
is empty.
"""

from otaku.agents.completion import compose_messages, split_prompt
from otaku.context.prompt import JoinType, PromptPiece, PromptPieceMetadata, Provenance
from otaku.store.schema import Message


class TestComposeMessages:
    def test_each_row_is_its_role_and_text_filed_by_its_id(self) -> None:
        pieces = compose_messages(
            [
                Message(id=1, role="user", body="I knock."),
                Message(id=2, role="assistant", body="A door."),
            ]
        )
        assert [(p.role, p.text, p.metadata.message_id) for p in pieces] == [
            ("user", "I knock.", 1),
            ("assistant", "A door.", 2),
        ]
        assert all(p.metadata.provenance is Provenance.MESSAGE for p in pieces)

    def test_a_tools_row_a_cards_row_and_a_draw_line_are_left_out(self) -> None:
        pieces = compose_messages(
            [
                Message(id=1, role="user", kind="card", body="/card mara.json"),
                Message(id=2, role="user", body="I knock."),
                Message(id=3, role="tool", kind="tool", body="the result"),
                Message(id=4, role="assistant", body="A door."),
                Message(id=5, role="user", kind="draw", body="/draw the door"),
            ]
        )
        assert [p.metadata.message_id for p in pieces] == [2, 4]

    def test_a_tools_call_in_a_reply_is_left_out(self) -> None:
        body = "A door.\n\n```otk-question\nWho knocks?\n```"
        [piece] = compose_messages([Message(id=4, role="assistant", body=body)])
        assert "otk-question" not in piece.text and piece.text.startswith("A door.")


class TestSplitPrompt:
    def test_a_template_without_a_mark_is_one_turn_injected_as_the_agents(self) -> None:
        [piece] = split_prompt("Draw {{what}}.", {"what": "the stairs"}, owner="illustrator")
        assert (piece.role, piece.text) == ("user", "Draw the stairs.")
        assert piece.metadata.provenance is Provenance.INJECTION
        assert piece.metadata.injection_owner == "illustrator"

    def test_the_messages_go_at_their_mark_as_turns_of_their_own(self) -> None:
        lines = [_piece("user", "I knock.", 1), _piece("assistant", "A door.", 2)]
        pieces = split_prompt(
            "The story:))\n\n{{*last_messages}}\n\n((Draw it.",
            {},
            owner="illustrator",
            last_messages=lines,
        )
        assert [(p.role, p.text) for p in pieces] == [
            ("user", "The story:))"),
            ("user", "I knock."),
            ("assistant", "A door."),
            ("user", "((Draw it."),
        ]
        assert [p.metadata.message_id for p in pieces[1:3]] == [1, 2]

    def test_each_mark_places_the_messages_it_names(self) -> None:
        pieces = split_prompt(
            "Before:{{*preceding}}Since:{{*new}}",
            {},
            owner="supervisor",
            preceding=[_piece("user", "old", 1)],
            new=[_piece("assistant", "new", 2)],
        )
        assert [p.text for p in pieces] == ["Before:", "old", "Since:", "new"]

    def test_an_empty_text_is_left_out(self) -> None:
        pieces = split_prompt(
            "{{*last_messages}}  \n",
            {},
            owner="illustrator",
            last_messages=[_piece("user", "x", 1)],
        )
        assert [p.text for p in pieces] == ["x"]

    def test_a_mark_naming_no_messages_places_nothing(self) -> None:
        pieces = split_prompt("A{{*nothing}}B", {}, owner="illustrator")
        assert [p.text for p in pieces] == ["A", "B"]

    def test_the_first_message_after_the_prompts_text_opens_a_paragraph(self) -> None:
        lines = [
            _piece("user", "I knock.", 1, JoinType.INLINE),
            _piece("assistant", "and wait.", 2, JoinType.INLINE),
        ]
        pieces = split_prompt("Read:{{*m}}", {}, owner="supervisor", m=lines)
        assert [p.join_type for p in pieces[1:]] == [JoinType.PARAGRAPH, JoinType.INLINE]

    def test_a_message_with_no_text_before_it_keeps_its_seam(self) -> None:
        lines = [_piece("user", "I knock.", 1, JoinType.INLINE)]
        [piece] = split_prompt("{{*m}}", {}, owner="supervisor", m=lines)
        assert piece.join_type is JoinType.INLINE


def _piece(
    role: str, text: str, message_id: int, join: JoinType = JoinType.PARAGRAPH
) -> PromptPiece:
    """A story message's piece."""
    return PromptPiece(
        role=role,
        text=text,
        join_type=join,
        metadata=PromptPieceMetadata(Provenance.MESSAGE, message_id=message_id),
    )
