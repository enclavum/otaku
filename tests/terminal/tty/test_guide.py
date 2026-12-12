"""The terminal's guide, tested from the module's contract.

A paragraph of a reply that is `[[guide]]` and nothing else is swapped
for the terminal's guide, its keys read off the commands' table
(`commands.SHORTCUTS`); a marker anywhere else — inside a sentence, or
with more on its line — and every other paragraph are left as they are.
"""

from otaku.terminal.commands import SHORTCUTS
from otaku.terminal.tty.guide import swap_guide


class TestSwap:
    def test_the_markers_paragraph_is_the_guide_the_rest_kept(self) -> None:
        swapped = swap_guide("[[guide]]\n\nLet your story begin.")
        guide, rest = swapped.rsplit("\n\n", 1)
        assert "[[guide]]" not in swapped
        assert guide.strip()
        assert rest == "Let your story begin."

    def test_its_keys_are_the_commands_tables(self) -> None:
        swapped = swap_guide("[[guide]]")
        assert SHORTCUTS["/model"].caption in swapped
        assert SHORTCUTS["/lore"].caption in swapped

    def test_a_marker_that_is_not_its_paragraph_alone_is_left_as_typed(self) -> None:
        for text in ("See [[guide]] here.", "[[guide]] and more", "no marker at all"):
            assert swap_guide(text) == text
