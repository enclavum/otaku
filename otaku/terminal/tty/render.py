"""How a turn looks — decided once, used by the prompt's live coloring,
the played block, the resume echo, and the story browser alike. A
request has its commands picked out, and the pictures it carried noted
after them in dim brackets; a reply is typeset the way it streamed —
one or the other, never both: they are counterparts, not layers. The
reply goes through the very typesetter it arrived on, run to the end
in one pass, so a turn echoed on resume is the same text that was on
screen when it played. The vocabulary is the terminal's table
(`commands`, the language's rows among its own), so what counts
as a command is never guessed from a slash.

A reply's tool calls are drawn as what they are, never as their tags,
each a BLOCK of its own in the flow — a blank line before it, one after
it where prose goes on (`spaced`), a bar opening every row, the text
wrapped at the width and plain (`BlockStream`), streamed piece by piece
and echoed through the same object — a question or a note only while
the story shows its tool (`Story.shown_tools`, the caller's to pass),
otherwise left out, fences and all, as the wire leaves it out. A
question is the question alone (`QuestionStream`) — its answers are the
prompt's menu while the story stands on it (`Story.question`), and are
gone with the menu once answered; a note is dim, bar and all. Every
other call still prints as it streamed, fences and all, until its look
is decided.
"""

import io
import itertools
import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import TextIO

from prompt_toolkit.utils import get_cwidth

from otaku.formatting import printable
from otaku.terminal.api import JoinType, Message
from otaku.terminal.api import language as api_language
from otaku.terminal.commands import ALIASES, COMMANDS
from otaku.terminal.tty import DIM, user_block
from otaku.terminal.tty.cursor import terminal_width
from otaku.terminal.tty.guide import swap_guide
from otaku.terminal.tty.theme import theme
from otaku.terminal.tty.typography import Streamer, command_pieces, highlight_commands
from otaku.terminal.tty.wrap import WordWrap, wrap_words

# A command as a spec's token writes it: a slash and a word, nothing
# else — rules out the `…` the inliner rows ride behind.
_COMMAND_WORD = re.compile(r"^/[a-z]+$")
# Intensity back to normal, colors untouched: a reset inside the played
# block would knock its band out mid-row.
_NORMAL = "\x1b[22m"
# What opens each row of a block — a call's, the thinking's, and the
# answers the prompt offers under a question (`prompt.AnswerMenu`): the
# typesetter's blockquote bar (`typography`).
BAR = "│ "


class BlockStream:
    """A call's inside as the reader is shown it: plain — an aside or a
    question, not story, so none of the story's typesetting — behind a
    bar at the margin, `│ ` opening every row of it: the block is
    wrapped here at `width`, the terminal's own rule (a character's
    columns as the ledger's `RowTracker` counts them), so a long line
    never wraps past the bar as a quote's does. A note is `dim`, bar and
    all, and so is the thinking; a question stands at full weight. Drawn
    where the typesetter
    stands as its pieces arrive, streamed and echoed alike (the echo
    feeds it the whole call as one piece, at the same width, so the two
    cannot differ). `open` sends the blank line before it through the
    typesetter, which ends the line it had open and closes its spans,
    then dims past it — the escape would not survive the typesetter's
    sanitizing, so the control bytes are dropped here as it drops them.
    `feed` takes a piece; a word is placed once it is complete — on the
    row if it fits, else at the start of the next, cut across rows when
    wider than one — the whitespace that led the block dropped, a
    newline kept as a row of its own, runs of spaces made one, and what
    trails held back until a word follows or `close` ends the block. The
    block ends its line no more than prose does. Each call returns what
    it wrote, for the caller's count of what has been drawn."""

    def __init__(self, out: TextIO, width: int, *, dim: bool = False) -> None:
        self._out = out
        self._dim = dim
        self._room = max(1, width - _columns(BAR))  # a row's columns past the bar
        self._begun = False  # a word placed: the leading whitespace is over
        self._word = ""  # the word being built — a piece may end inside one
        self._breaks = 0  # newlines waiting to be drawn, once a word follows
        self._space = False  # a space waiting between words
        self._col = 0  # columns taken on the current row, past the bar

    def open(self, streamer: Streamer, before: str) -> str:
        lead = spaced(before)
        streamer.feed(lead)
        streamer.flush()
        return lead + self.begin()

    def begin(self) -> str:
        """The block's start where no typesetter is in the way: its style
        on, nothing before it."""
        style = DIM if self._dim else ""
        self._out.write(style)
        return style

    def feed(self, piece: str) -> str:
        written = "".join(self._take(ch) for ch in printable(piece))
        self._out.write(written)
        self._out.flush()
        return written

    def close(self) -> str:
        written = self._place_word() + (_NORMAL if self._dim else "")
        self._out.write(written)
        self._out.flush()
        return written

    def _take(self, ch: str) -> str:
        """One character of the block's text: a newline or a space ends
        the word being built and waits its turn; anything else builds."""
        if ch == "\n":
            placed = self._place_word()
            self._breaks += 1
            return placed
        if ch.isspace():
            placed = self._place_word()
            self._space = True
            return placed
        self._word += ch
        return ""

    def _place_word(self) -> str:
        """The word built so far, on the page — after the newlines or the
        space waiting before it; nothing for no word, and the whitespace
        keeps waiting."""
        word, self._word = self._word, ""
        if not word:
            return ""
        out = ""
        if not self._begun:
            self._begun = True
            out += BAR
        elif self._breaks:
            out += ("\n" + BAR) * self._breaks
            self._col = 0
        elif self._space:
            if self._col + 1 + _columns(word) > self._room:
                out += "\n" + BAR
                self._col = 0
            else:
                out += " "
                self._col += 1
        self._breaks, self._space = 0, False
        for ch in word:
            cw = _columns(ch)
            if self._col and self._col + cw > self._room:
                out += "\n" + BAR
                self._col = 0
            out += ch
            self._col += cw
        return out


class QuestionStream(BlockStream):
    """A question call's inside as the reader is shown it: the QUESTION
    alone, as a block — its answers are the prompt's menu while the
    story stands on it, not text in the flow, so what stays in the
    scrollback is what a past question shows. The question is the lines
    before the first option, as the tool reads it, and that is decided
    line by line as the call streams: a line whose first token is an
    option's head (`1.`, `a)`) is held until its end tells
    (`language.is_option`), and once a line is an option, it and
    everything after it is dropped; every other line streams word by
    word."""

    def __init__(self, out: TextIO, width: int) -> None:
        super().__init__(out, width)
        self._line = ""  # the line so far, while it may still turn out an option
        self._decided = False  # this line is the question's: its characters pass as they come
        self._options = False  # the options have begun: nothing after is the question

    def feed(self, piece: str) -> str:
        written = "".join(self._filter(ch) for ch in printable(piece))
        self._out.write(written)
        self._out.flush()
        return written

    def close(self) -> str:
        held = ""
        if not self._options and not self._decided and not api_language.is_option(self._line):
            held = self._pass(self._line)  # a last line without its newline, the question's
        self._line = ""
        self._out.write(held)
        return held + super().close()

    def _filter(self, ch: str) -> str:
        if self._options:
            return ""
        if ch == "\n":
            out = ""
            if not self._decided:
                if api_language.is_option(self._line):
                    self._options = True
                    return ""
                out = self._pass(self._line)
            self._line, self._decided = "", False
            return out + self._pass("\n")
        if self._decided:
            return self._pass(ch)
        self._line += ch
        # At the first token's end, the line tells: an option's head keeps
        # it held to its newline; anything else is the question's, and flows.
        if (
            ch.isspace()
            and self._line.strip()
            and not api_language.is_option(self._line.strip() + " x")
        ):
            self._decided = True
            return self._pass(self._line)
        return ""

    def _pass(self, text: str) -> str:
        return "".join(self._take(ch) for ch in text)


def message(
    text: str,
    role: str,
    *,
    segments: Sequence[Mapping[str, object]] | None = None,
    pictures: int = 0,
    shown: frozenset[str] = frozenset(),
    width: int | None = None,
    label: str = "",
    story: bool = False,
) -> str:
    """One body styled for display: highlighted (user) or typeset
    (assistant) — and, for a turn that carried pictures, the dim
    bracketed note on the same line after the words, the stats line's
    family. A reply's questions are drawn as the question alone
    (`QuestionStream`) and its notes dim (`BlockStream`), each while
    `shown` holds its tool (`shown_tools`), else left out — blocks behind the bar,
    wrapped at `width`, the terminal's unless the caller draws into a
    narrower place. In story mode's one text (`story`) a call of a tool
    this build does not know is left out too. A stored turn is drawn
    from its `segments`, its body as the backend split it
    (`Message.segments`) — a chapter's, its heading; None draws `text`:
    a reply's as prose alone (a cut of a body, which no split matches),
    a line not stored yet as the language reads it. Takes no settings
    besides that — the user's colors reached the theme at launch, so a
    caller only has to say WHAT it is drawing. The text between the
    blocks is in one piece, its rows the caller's to break (`wrap`).
    The one renderer for showing AND measuring, so the ledger can never
    disagree with an echo."""
    if role == "user":
        # the commands picked out; a word with the model dim to the line's end
        tokens = command_tokens()
        styled = "".join(
            f"{DIM}{highlight_commands(run, tokens)}{_NORMAL}"
            if ooc
            else highlight_commands(run, tokens)
            for run, ooc in _line_runs(text, segments)
        )
        if pictures:
            marker = f"{DIM}{pictures_note(pictures)}{_NORMAL}"
            styled = f"{styled} {marker}" if styled else marker
        return styled
    out = io.StringIO()
    streamer = Streamer(out)
    if role == "tool":
        # A tool turn — a tool's result: a dim block behind the bar, as
        # a note is drawn, but the tool's `label` ALONE — the result is
        # the model's to read, not the story's, and a terminal has no
        # hover to keep it in. Streamed the same way (`chat.stream`), so
        # the two cannot differ.
        result = BlockStream(out, width or terminal_width(), dim=True)
        result.open(streamer, "")
        result.feed(label or "Tool call")
        result.close()
        streamer.flush()
        return out.getvalue()
    fed = ""
    after_call = False  # a call's block was drawn last: prose going on is set apart
    for segment in segments if segments is not None else ({"kind": "prose", "text": text},):
        piece = str(segment["text"])
        if segment["kind"] == "prose":
            piece = swap_guide(piece)  # the terminal's guide where its marker stands
            if after_call:
                if not piece.strip():
                    continue  # the model's own newlines after a block: the blank line is drawn once
                piece = spaced(fed) + piece.lstrip("\n")
                after_call = False
            streamer.feed(piece)
        elif segment["tag"] == "question":
            if "question" not in shown:
                after_call = True  # left out — and the hole it would leave with it
                continue
            block: BlockStream = QuestionStream(out, width or terminal_width())
            piece = block.open(streamer, fed) + block.feed(piece) + block.close()
            after_call = True
        elif segment["tag"] == "note":
            if "note" not in shown:
                after_call = True  # left out — and the hole it would leave with it
                continue
            block = BlockStream(out, width or terminal_width(), dim=True)
            piece = block.open(streamer, fed) + block.feed(piece) + block.close()
            after_call = True
        elif segment.get("actor") == "system":
            # a call otaku runs — the search's query — is the model's,
            # not the story's: nothing drawn, and no hole where it stood;
            # its result follows as a turn of its own
            after_call = True
            continue
        elif story:
            after_call = True  # story mode's text draws no call but a question
            continue
        else:
            # the calls with no look yet print as they streamed, in the
            # language's canonical form (`context.tools`), which the
            # terminal may not import — `chat.stream` spells it the same
            piece = f"```otk-{segment['tag']}\n{piece}\n```"
            streamer.feed(piece)
        fed += piece
    streamer.flush()
    return out.getvalue()


def block(text: str, width: int) -> str:
    """`text` whole as a block behind the bar, as `BlockStream` draws it
    at `width` — for a caller that holds the text and draws the rows
    itself: the prompt's answers under a question."""
    out = io.StringIO()
    stream = BlockStream(out, width)
    stream.begin()
    stream.feed(text)
    stream.close()
    return out.getvalue()


def question_block(text: str, width: int) -> str:
    """A question call's inside as `QuestionStream` draws it at `width`:
    the question alone behind the bar — for a caller drawing it again
    where it is not streaming (an undo that left the story on it)."""
    out = io.StringIO()
    stream = QuestionStream(out, width)
    stream.begin()
    stream.feed(text)
    stream.close()
    return out.getvalue()


def spaced(before: str) -> str:
    """The newlines that set a call's block apart from what was drawn
    before it: what is missing for one blank line, however many the
    model left — none for a block that opens the reply. What FOLLOWS a
    block gets the blank line drawn once, its own leading newlines
    dropped: they were drawn already, so they can be counted."""
    if not before.strip():
        return ""
    trailing = len(before) - len(before.rstrip("\n"))
    return "\n" * max(0, 2 - trailing)


def _columns(text: str) -> int:
    """The columns `text` fills, as the ledger counts them (`cursor`)."""
    return sum(max(0, get_cwidth(ch)) for ch in text)


def pictures_note(count: int) -> str:
    """The note's plain text — `[ 1 picture ]` — for a caller that
    measures a row before styling it; "" for none."""
    if not count:
        return ""
    return f"[ {count} picture{'s' if count != 1 else ''} ]"


def turn(item: Message, *, shown: frozenset[str] = frozenset()) -> str:
    """One turn exactly as the echoes print it: a user turn as the grey
    block, a model turn as it streamed, the calls of the tools `shown` — the
    trailing newline normalized away, the caller joining and terminating
    lines. The breaks at an inline row's edges are its joins in the
    canvas, and a block stands alone: nothing of them is drawn."""
    if item.role == "user":
        return user_block(
            message(
                item.body.strip(), "user", segments=item.segments, pictures=len(item.attachments)
            )
        )
    return wrap_words(_draw_reply(item, shown=shown), terminal_width())


def _draw_reply(item: Message, *, shown: frozenset[str], story: bool = False) -> str:
    """A model's or a tool's turn, its rows not broken yet."""
    drawn = message(
        item.body.strip(),
        item.role,
        segments=_trimmed(item.segments),
        shown=shown,
        label=item.tool_label or "",
        story=story,
    )
    return "\n".join(drawn.splitlines())


def _trimmed(segments: Sequence[Mapping[str, object]]) -> list[Mapping[str, object]]:
    """A body's segments with the whitespace at its two edges dropped, as
    the stripped body would split: the edge prose trimmed, and gone where
    nothing is left of it."""
    out = list(segments)
    while out and out[0]["kind"] == "prose":
        text = str(out[0]["text"]).lstrip()
        if text:
            out[0] = {**out[0], "text": text}
            break
        out.pop(0)
    while out and out[-1]["kind"] == "prose":
        text = str(out[-1]["text"]).rstrip()
        if text:
            out[-1] = {**out[-1], "text": text}
            break
        out.pop()
    return out


def last_turns(
    messages: Sequence[Message],
    count: int,
    *,
    shown: frozenset[str] = frozenset(),
    is_story_mode: bool = False,
    posed: bool = False,
) -> str:
    """The last `count` turns, echoed the way they played: one blank line
    between turns, bodies verbatim, the calls of the tools `shown` —
    or, in story mode (`is_story_mode`), as the one text they are
    (`flow`), the question the newest turn asked drawn where the story
    stands on it (`posed`)."""
    if is_story_mode:
        return flow(messages[-count:], shown=shown, posed=posed)
    out: list[str] = []
    for item in messages[-count:]:
        out.append("")
        out.append(turn(item, shown=shown))
    return "\n".join(out).lstrip("\n")


def reply_start_index(items: Sequence[Message], end: int) -> int:
    """Where in `items` the reply ending at `items[end - 1]` begins — the
    whole of what /undo and /regen take: the turn its `reply_start_id`
    names, found among `items` (the turn itself where `items` starts
    after it)."""
    first = items[end - 1].reply_start_id
    return next((at for at in range(end - 1, -1, -1) if items[at].id == first), end - 1)


def flow(
    items: Sequence[Message],
    *,
    shown: frozenset[str] = frozenset(),
    posed: bool = False,
    column: int | None = None,
) -> str:
    """The turns as ONE text — the canvas's echo in this medium: a user
    row as prose, no block, typeset as the text is; every row joined to
    the text before it as its `join_type` says — a paragraph after
    one blank line, an inline row after one space; no tool's block drawn
    (`flow_offsets`). With a `column` it goes on inline from there, in the
    row of the text on screen, the join's space its first. No trailing
    newline, like `turn`."""
    return flow_offsets(items, shown=shown, posed=posed, column=column)[0]


def flow_offsets(
    items: Sequence[Message],
    *,
    shown: frozenset[str] = frozenset(),
    posed: bool = False,
    column: int | None = None,
) -> tuple[str, list[int]]:
    """`flow`'s text, and where each turn's own text begins in it — a
    paragraph join's blank counted with the turn BEFORE it — so the
    ledger can place echoed turns for erasing (`Chat.restore_tail`). No
    tool's block is drawn in story mode's text — a note, a tool's turn,
    a call — but the question the story stands on: answered, its answer
    is the text's. The row after a tool's turn left out joins from it as
    its join says: on, in story mode, the paragraph the call interrupted."""
    out = ""
    starts: list[int] = []
    for index, item in enumerate(items):
        if item.role == "tool":
            # the result is the model's to read: nothing drawn, its place
            # in the text kept for the turn after it to join from
            starts.append(len(out))
            continue
        # the spaces at a row's edges decide nothing: the join draws its own
        body = replace(item, body=item.body.strip(" \t"))
        # a past question is no part of the one text — its answer stands
        # there as the reader's line; the one the story stands on is drawn
        newest = posed and index == len(items) - 1
        seen = shown & {"question"} if newest else frozenset()
        piece = (
            _draw_prose(line_text(item).strip(" \t"))
            if item.role == "user"
            else _draw_reply(body, shown=seen, story=True)
        )
        if not out:
            starts.append(0)
            out = piece
        elif item.join_type is JoinType.PARAGRAPH:
            out = out.rstrip("\n") + "\n\n"
            starts.append(len(out))
            out += piece.lstrip("\n")
        else:
            # the space is the turn's, so an erase of it takes the join too
            starts.append(len(out))
            out += " " + piece
    if column is not None:
        out = " " + out  # the first turn's, as any inline join's is
        starts = [start + 1 if start else 0 for start in starts]
    # The rows broken over the whole, a turn going on in the row the one
    # before it ended in, and each start moved to where it then stands.
    wrap = WordWrap(terminal_width(), column or 0)
    text = ""
    moved = []
    for start, end in itertools.pairwise([*starts, len(out)]):
        moved.append(len(text))
        text += wrap.lay_out(out[start:end])
    return text, moved


def prose(text: str) -> str:
    """The reader's line as story mode's one text draws it
    (`typeset_line`), alone on its rows."""
    return wrap_words(_draw_prose(text), terminal_width())


def _draw_prose(text: str) -> str:
    out = io.StringIO()
    streamer = Streamer(out)
    typeset_line(streamer, text)
    streamer.flush()
    return out.getvalue()


def line_text(item: Message) -> str:
    """A stored reader's line as it reads: its segments joined — its body
    as typed, or a chapter's heading."""
    return "".join(str(segment["text"]) for segment in item.segments)


def _line_runs(
    text: str, segments: Sequence[Mapping[str, object]] | None
) -> list[tuple[str, bool]]:
    """A reader's line as its runs of story and of words with the model:
    a stored one's as the backend split it, its edges trimmed as `text`
    is; a line not stored yet's as the language reads it."""
    if segments is None:
        return api_language.spans(text)
    runs = [(str(segment["text"]), segment["kind"] == "ooc") for segment in segments]
    if runs:
        runs[0] = (runs[0][0].lstrip(), runs[0][1])
        runs[-1] = (runs[-1][0].rstrip(), runs[-1][1])
    return [run for run in runs if run[0]]


def typeset_line(streamer: Streamer, text: str) -> None:
    """The reader's line into story mode's one text: its story typeset as
    a reply's prose is, through `streamer` — the reply's own, live, so a
    quote it opens and the reply closes reads as one — its commands
    picked out as chat mode picks them out, and its words with the model
    dim (`language.spans`), both beside the typesetting (`Streamer.aside`):
    neither is story. The breaks at its edges are the streamer's, the
    joins they draw collapsing as ever."""
    core = text.strip("\n")
    lead = text[: text.index(core)] if core else text
    streamer.feed(lead)
    tokens = command_tokens()
    command = theme().command.fg
    for run, ooc in api_language.spans(core):
        if ooc:
            streamer.aside(run, DIM)
            continue
        for piece, is_command in command_pieces(run, tokens):
            if is_command:
                streamer.aside(piece, command)
            else:
                streamer.feed(piece)
    if core:
        streamer.feed(text[len(lead) + len(core) :])


def command_tokens() -> tuple[str, ...]:
    """Every slash word the app answers to, in table order — the commands
    typed at a line's start and the inliners typed inside one. What
    display reads to tell a command from prose: `/me` is one, `and/or`
    is not, so a highlighter never has to guess from the slash alone. A
    hidden alias is one too: typed, it runs its command."""
    found = [word for spec in COMMANDS for word in spec.token.split()] + list(ALIASES)
    return tuple(dict.fromkeys(word for word in found if _COMMAND_WORD.match(word)))
