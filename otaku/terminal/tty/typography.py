"""Streaming typesetter for the story's text.

Consumes text chunks as they arrive from the model and emits ANSI-styled
output. Handles inline markup (`*…*`, `**…**`, `` `…` ``), spoken lines, and block markup
detected at the start of a line: ATX headers, unordered/ordered lists,
blockquotes, horizontal rules, and fenced code blocks (rendered dim, the
info string as a language label).

Dialogue is colored, in both conventions writers use. Paired quotes —
"…", "…", «…», „…" — open and close a spoken span. A line opening with a
dash — em, en, or the ASCII hyphen typed for one — is spoken until a dash
that FOLLOWS sentence punctuation
hands over to the attribution ("— Yes, — he said. — Come in."), which
hands back on the next such dash. A dash after an ordinary word is a
parenthetical and changes nothing. Being forward-only, the typesetter must
decide at the opening mark, so a quoted word inside narration is colored
too — there is no way to look ahead and reconsider.

The typesetter is forward-only (no repaint). Block markers are the only thing
buffered, and only until the line's type is known — a plain prose line
resolves on its first character, so normal text still streams character by
character. Code-block bodies buffer one line at a time (needed to detect
the closing fence). State survives chunk boundaries; `flush()` closes any
open span or unterminated fence so the terminal is never left styled. Where
its rows break is `wrap`'s, below it: the one thing that takes letters back,
those of a word that reaches the row's end.
"""

import re
import shutil
import sys
from typing import Any, TextIO, cast

from otaku.formatting import printable
from otaku.terminal.tty import BOLD, DIM, ITALIC, RESET
from otaku.terminal.tty.theme import theme
from otaku.terminal.tty.wrap import WrappedOut

_MORE: Any = object()  # verdict: keep buffering, block type not yet known

_RE_HEADER = re.compile(r"^ {0,3}(#{1,6}) ")
_RE_ULIST = re.compile(r"^(\s*)[*+] ")
_RE_OLIST = re.compile(r"^(\s*)(\d{1,9})[.)] ")
_RE_QUOTE = re.compile(r"^(\s*)>")
_RE_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_RE_HR = re.compile(r"^ {0,3}([-*_])[ \t]*(?:\1[ \t]*){2,}$")

# Dialogue. The ASCII hyphen counts as a dash, and so a `- ` line is
# speech, not a markdown list: models type it for the dash convention
# constantly, and a bullet would rewrite the spoken line's own mark —
# the wrong render for a list only restyles, this one rewrote. Lists
# keep `*` and `+`.
_DASHES = "—–-"  # noqa: RUF001 — en dash is deliberate
# Opening quote → the marks that may close it. `“` both opens (English) and
# closes („…“), resolved by whether a span is already open; the straight
# quote closes itself, so it toggles. `„` accepts either curly mark, because
# the strict `„…“` pairing is often typed as `„…”`.
_QUOTE_CLOSERS = {
    "«": "»",
    "\u201c": "\u201d",
    "\u201e": "\u201c\u201d",
    '"': '"',
}
# A dash hands over to (or back from) the attribution only after sentence
# punctuation — anywhere else it is a parenthetical inside the current voice.
_HANDOVER_AFTER = ",.!?…:;"

_DEFAULT_FG = "\x1b[39m"

# A TOML profile's working parts (`highlight_toml`): a `key =` opening a
# line, and a `{{macro}}` wherever it stands.
_TOML_KEY = re.compile(r"^(\s*)([A-Za-z0-9_-]+)(\s*=)")
_TOML_MACRO = re.compile(r"\{\{[^{}]+\}\}")


class Streamer:
    """Block-and-inline markdown state machine. Feed text via `feed()`; call
    `flush()` once the stream ends to close any open span or fence. With a
    `width` the text is laid out in rows of it as it streams, from `column`
    of the first; without one it goes out in one piece, its caller's to
    lay out (`wrap.wrap_words`)."""

    def __init__(
        self, out: TextIO | None = None, *, width: int | None = None, column: int = 0
    ) -> None:
        self._out = out if out is not None else sys.stdout
        self._wrapped = WrappedOut(self._out, width, column) if width is not None else None
        if self._wrapped is not None:
            self._out = cast(TextIO, self._wrapped)
        # The dialogue look is the theme's, and the theme is the launch's:
        # the user's [terminal] settings reached it there, so nothing has to be
        # handed down through every caller to get here.
        colors = theme()
        self._speech_color = colors.dialogue.fg
        self._speech_bold = colors.dialogue_bold
        # inline span state
        self._bold = False
        self._italic = False
        self._code = False
        self._header = False  # whole line is a header → bold
        self._pending_star = False
        self._escape = False
        # dialogue state
        self._speech = False
        self._quote_close = ""  # the mark that will close the open quote
        self._quote_outer = False  # was speech already on when it opened?
        self._dash_line = False  # this line opened with a dialogue dash
        self._col0 = True  # nothing of this line's content written yet
        self._last_sig = ""  # last non-space character written
        # line/block state
        self._at_bol = True  # at the start of a line, classifying the block
        self._pending = ""  # buffered leading chars while classifying
        self._eat_space = False  # swallow one leading space (after `>`)
        # fenced-code state
        self._in_fence = False
        self._fence_char = "`"
        self._fence_len = 3
        self._fence_lang = ""
        self._code_line = ""

    def feed(self, text: str) -> None:
        # The one display chokepoint sanitizes: a control byte in model
        # output could steer the terminal and desync the screen ledger.
        for ch in printable(text):
            self._consume(ch)
        self._out.flush()

    def place(self, column: int) -> None:
        """The text goes on from `column` of its row: the cursor was moved
        there."""
        if self._wrapped is not None:
            self._wrapped.place(column)

    def hold(self) -> None:
        """What is fed from here to the next `flush` is at hand whole: its
        rows are laid out then, every word known to its end."""
        if self._wrapped is not None:
            self._wrapped.hold()

    def aside(self, text: str, style: str) -> None:
        """Write `text` beside the typesetting, in `style` — a command word,
        a word with the model: none of it is story, so none of the
        streamer's state reads it, and a quote open around it stays open.
        What is held back resolves first as the text it was (a line's
        opening, a lone `*`), and the span's own style is restored after."""
        if self._at_bol:
            pending, self._pending = self._pending, ""
            self._at_bol = False
            self._flush_text(pending)
        if self._pending_star:
            self._pending_star = False
            self._write("*")
        self._out.write(f"{RESET}{style}{text}")
        if text.strip():
            self._col0 = False
        self._restyle()
        self._out.flush()

    def flush(self) -> None:
        if self._in_fence:
            if self._code_line:
                self._render_code_line(self._code_line)
                self._out.write("\n")
            self._in_fence = False
            self._code_line = ""
        elif self._at_bol and self._pending:
            pending, self._pending = self._pending, ""
            self._flush_text(pending)
            self._at_bol = False
        styled = self._bold or self._italic or self._code or self._header or self._speech
        if self._pending_star:
            self._pending_star = False
            if self._italic:
                self._italic = False
            else:
                self._out.write("*")
        if styled:
            self._out.write(RESET)
        self._bold = self._italic = self._code = self._header = False
        if self._wrapped is not None:
            self._wrapped.release()
        self._out.flush()

    # ---------- top-level dispatch ----------

    def _consume(self, ch: str) -> None:
        if self._in_fence:
            self._fence_consume(ch)
            return
        if self._at_bol:
            self._bol_consume(ch)
            return
        if ch == "\n":
            self._end_line()
            return
        if self._eat_space:
            self._eat_space = False
            if ch == " ":
                return
        self._inline(ch)

    # ---------- beginning of line: detect the block type ----------

    def _bol_consume(self, ch: str) -> None:
        if ch == "\n":
            # Line ended while still classifying: resolve fence / rule / text.
            pending, self._pending = self._pending, ""
            fence = _RE_FENCE.match(pending)
            if fence:
                self._enter_fence(fence.group(1), fence.group(2))
                return
            if _RE_HR.match(pending):
                self._render_hr()
                return
            self._flush_text(pending)
            self._end_line()
            return
        self._pending += ch
        verdict = self._classify(self._pending)
        if verdict is _MORE:
            return
        self._start_block(verdict)

    def _classify(self, line: str) -> Any:
        if _RE_HEADER.match(line):
            return ("header",)
        m = _RE_OLIST.match(line)
        if m:
            return ("olist", m.group(1), m.group(2))
        m = _RE_ULIST.match(line)
        if m:
            return ("ulist", m.group(1))
        m = _RE_QUOTE.match(line)
        if m:
            return ("quote", m.group(1))
        # Fence openers need the whole line (for the info string) — buffer on.
        if re.match(r"^\s*(`{3,}|~{3,})", line):
            return _MORE
        stripped = line.lstrip(" ")
        if stripped == "":
            return _MORE  # only indentation so far
        first = stripped[0]
        if first == "#":  # header candidate: `#`… awaiting the required space
            run = len(stripped) - len(stripped.lstrip("#"))
            return _MORE if stripped[run:] == "" and run <= 6 else ("text",)
        if first in "`~":  # 1-2 fence chars could still grow into a fence
            run = len(stripped) - len(stripped.lstrip(first))
            return _MORE if run <= 2 and stripped[run:] == "" else ("text",)
        if first in "-+*_":  # bare marker: list / rule / emphasis undecided
            if len(stripped) == 1:
                return _MORE
            if first in "-*_" and all(c == first for c in stripped):
                return _MORE  # possible horizontal rule
            return ("text",)
        if first.isdigit():  # ordered-list marker still forming
            if re.fullmatch(r"\s*\d+[.)]?", line):
                return _MORE
            return ("text",)
        return ("text",)

    def _start_block(self, verdict: Any) -> None:
        kind = verdict[0]
        self._at_bol = False
        marker, self._pending = self._pending, ""
        if kind == "text":
            self._flush_text(marker)
        elif kind == "header":
            self._header = True
            self._restyle()
        elif kind == "ulist":
            self._out.write(f"{verdict[1]}{DIM}•{RESET} ")
        elif kind == "olist":
            self._out.write(f"{verdict[1]}{DIM}{verdict[2]}.{RESET} ")
        elif kind == "quote":
            self._out.write(f"{verdict[1]}{DIM}│{RESET} ")
            self._eat_space = True  # drop the space after `>`

    def _flush_text(self, text: str) -> None:
        """Stream buffered leading text through the inline state machine."""
        for ch in text:
            self._inline(ch)

    # ---------- fenced code blocks ----------

    def _enter_fence(self, fence: str, info: str) -> None:
        self._in_fence = True
        self._fence_char = fence[0]
        self._fence_len = len(fence)
        tokens = info.strip().split()
        self._fence_lang = tokens[0] if tokens else ""
        self._code_line = ""
        if self._fence_lang:
            self._out.write(f"{DIM}{self._fence_lang}{RESET}\n")

    def _fence_consume(self, ch: str) -> None:
        if ch != "\n":
            self._code_line += ch
            return
        line, self._code_line = self._code_line, ""
        if self._is_close_fence(line):
            self._in_fence = False
            self._at_bol = True
            return
        self._render_code_line(line)
        self._out.write("\n")

    def _is_close_fence(self, line: str) -> bool:
        stripped = line.strip()
        return (
            bool(stripped)
            and all(c == self._fence_char for c in stripped)
            and len(stripped) >= self._fence_len
        )

    def _render_code_line(self, line: str) -> None:
        self._out.write(f"{DIM}{line}{RESET}")

    # ---------- horizontal rule ----------

    def _render_hr(self) -> None:
        try:
            width = shutil.get_terminal_size((80, 24)).columns
        except OSError:
            width = 80
        self._out.write(f"{DIM}{'─' * min(width, 80)}{RESET}\n")
        self._at_bol = True

    # ---------- inline emphasis / code (within a line) ----------

    def _inline(self, ch: str) -> None:
        if self._escape:
            self._escape = False
            self._out.write(ch)
            return
        if self._code:
            if ch == "`":
                self._code = False
                self._restyle()
            else:
                self._out.write(ch)
            return
        if self._pending_star:
            self._pending_star = False
            if ch == "*":
                self._bold = not self._bold
                self._restyle()
                return
            self._italic = not self._italic
            self._restyle()
            self._inline(ch)  # reprocess ch under the new state
            return
        if ch == "\\":
            self._escape = True
            return
        if ch == "*":
            self._pending_star = True
            return
        if ch == "`":
            self._code = True
            self._restyle()
            return
        if self._dialogue(ch):
            return
        self._write(ch)

    def _dialogue(self, ch: str) -> bool:
        """Open or close a spoken span on `ch`. True when it was handled.

        A closing mark stays inside the span and an opening one joins it, so
        the marks themselves carry the color — including the dash that hands
        speech back, which reads as part of the line it introduces."""
        if self._quote_close:
            if ch in self._quote_close:
                self._write(ch)  # the closing mark belongs to the speech
                self._quote_close = ""
                # Back to whatever the quote interrupted, which is NOT
                # always narration: inside a dash-opened line, one speaker
                # quoting another is speech within speech, and forcing it
                # off here would invert the rest of the line — the words
                # after the citation would go plain and the attribution
                # would light up instead.
                self._speech = self._quote_outer
                self._restyle()
                return True
            return False
        if ch in _QUOTE_CLOSERS:
            self._quote_outer = self._speech
            self._speech = True
            self._quote_close = _QUOTE_CLOSERS[ch]
            self._restyle()
            self._write(ch)
            return True
        if ch not in _DASHES:
            return False
        if self._col0:  # a line opening with a dash is spoken
            self._dash_line = True
            self._speech = True
            self._restyle()
            self._write(ch)
            return True
        if self._dash_line and self._last_sig in _HANDOVER_AFTER:
            self._speech = not self._speech
            self._restyle()
            self._write(ch)
            return True
        return False

    def _write(self, ch: str) -> None:
        """Emit one character of content, remembering what a dialogue dash
        needs to know: whether the line has begun, and what preceded it."""
        self._out.write(ch)
        if not ch.isspace():
            self._col0 = False
            self._last_sig = ch

    def _restyle(self) -> None:
        """Emit RESET then the currently-active style escapes — cheaper than
        toggling attributes off, which terminals do inconsistently."""
        self._out.write(RESET)
        if self._speech:
            self._out.write(self._speech_color)
        # Weight only when asked for: the color carries the separation
        # on its own, and bold on a palette slot often means "the bright
        # variant" rather than a heavier font, which shifts the hue.
        if self._bold or self._header or (self._speech and self._speech_bold):
            self._out.write(BOLD)
        if self._italic:
            self._out.write(ITALIC)
        if self._code:
            self._out.write(DIM)

    def _end_line(self) -> None:
        """Close the current line: resolve a dangling `*`, reset open spans,
        and emit the newline — inline spans do not cross lines, so the
        terminal can never get stuck styled on a mid-span break."""
        styled = self._bold or self._italic or self._code or self._header or self._speech
        if self._pending_star:
            self._pending_star = False
            if self._italic:
                self._italic = False
            else:
                self._out.write("*")
        if styled:
            self._out.write(RESET)
        self._bold = self._italic = self._code = self._header = False
        self._speech = self._dash_line = False
        self._quote_close = ""
        self._quote_outer = False
        self._col0 = True
        self._last_sig = ""
        self._escape = self._eat_space = False
        self._out.write("\n")
        self._at_bol = True
        self._pending = ""


def highlight_commands(text: str, commands: tuple[str, ...]) -> str:
    """`text` with every command in `commands` picked out — what a REQUEST
    looks like once it is sent, in the grey played block and in the picker.

    The counterpart to the streamer, not a layer on it: a reply is typeset,
    a request is highlighted, and no row gets both. Only the slash word is
    coloured, never what follows it, so a name or an argument reads as the
    prose it is.

    `commands` is the whole vocabulary — the caller passes it, because what
    counts as a command belongs to the chat layer, not to the terminal.
    Nothing else lights up: prose keeps its slashes, and a line that only
    looks like a command reads as the prose it is."""
    escape = theme().command.fg
    # Default FOREGROUND, not a full reset: the grey played block paints a
    # background band per line, and a reset would knock it out mid-line.
    return "".join(
        f"{escape}{piece}{_DEFAULT_FG}" if command else piece
        for piece, command in command_pieces(text, commands)
    )


def command_pieces(text: str, commands: tuple[str, ...]) -> list[tuple[str, bool]]:
    """`text` cut at its commands, in order and whole: (piece, whether it
    is one of `commands`) — what `highlight_commands` colours, and what
    story mode's line is typeset around (`render.typeset_line`)."""
    if not commands:
        return [(text, False)] if text else []
    # A command opens a line or follows whitespace and does not run on into
    # a longer word — the same boundaries the parser reads one by, so
    # `and/or`, `https://x.co` and `/mention` stay prose. Longest first, so
    # `/me` cannot claim the opening of `/merge`.
    alternatives = "|".join(
        re.escape(command) for command in sorted(commands, key=len, reverse=True)
    )
    pattern = re.compile(rf"(?m)(?:^|(?<=\s))(?:{alternatives})(?!\w)")
    pieces: list[tuple[str, bool]] = []
    at = 0
    for found in pattern.finditer(text):
        if found.start() > at:
            pieces.append((text[at : found.start()], False))
        pieces.append((found.group(0), True))
        at = found.end()
    if at < len(text):
        pieces.append((text[at:], False))
    return pieces


def highlight_toml(text: str) -> str:
    """A TOML profile with its working parts picked out, key-agnostic:
    whatever opens a line as `key =` colors as a key, and a `{{macro}}`
    colors wherever it stands — both in the command color, the shade
    syntax wears everywhere else. A line inside a `'''` block is value
    text, so a `key =` shape there stays prose; the block state is read
    off the lines themselves — exactly right for the profiles
    `CharacterProfile.to_toml` writes, and close enough for a hand edit."""
    escape = theme().command.fg
    out: list[str] = []
    in_block = False
    for line in text.split("\n"):
        styled = line
        if not in_block:
            key = _TOML_KEY.match(line)
            if key:
                head = f"{key.group(1)}{escape}{key.group(2)}{_DEFAULT_FG}"
                styled = head + line[key.end(2) :]
        if line.count("'''") % 2 == 1:
            in_block = not in_block
        styled = _TOML_MACRO.sub(lambda hit: f"{escape}{hit.group(0)}{_DEFAULT_FG}", styled)
        out.append(styled)
    return "\n".join(out)
