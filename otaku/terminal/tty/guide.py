"""The guide a reply carries as a marker — a paragraph that is `[[guide]]`
and nothing else — told in the terminal's own words: where its models,
its stories and its commands are, its keys read off the commands' table
(`commands.SHORTCUTS`), so a key moved moves here too. The page swaps
the same marker for its own (`web/static/js/play/guide.js`): what each
says is its medium's, the backend passing the marker on as typed."""

import re

from otaku.terminal.commands import SHORTCUTS

# The marker: a paragraph that is it alone.
_MARKER = re.compile(r"^\[\[guide\]\]$", re.MULTILINE)


def swap_guide(text: str) -> str:
    """`text` with the guide in place of its marker's paragraph."""
    return _MARKER.sub(lambda _: _guide(), text)


def _guide() -> str:
    """The guide, its keys as the commands' table binds them."""
    model = SHORTCUTS["/model"].caption
    lore = SHORTCUTS["/lore"].caption
    return (
        f"First, set up your local backends or cloud API keys in the model picker ({model}), "
        "then choose your writing model there.\n"
        "\n"
        "After that, you can start a new story from scratch with the /new command and, if you "
        "prefer playing with character cards, import them with the /card command. You can add "
        "your world info to the system message in the story premise "
        f"({lore}, then the Premise tab). Don't forget to check /help for the commands you can "
        "use while playing."
    )
