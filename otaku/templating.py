"""Templates: a subset of Handlebars, the syntax every prompt otaku sends
is written in (`prompts`) and a played turn's framing keeps
(`context.syntax`).

- `{{name}}` is the value named, as it is — never escaped; `{{{name}}}`
  the same, for a template written for an engine that escapes the double.
  `{{name.key}}` reads a mapping's key, key after key; a key missing, or
  one past a value that is no mapping, reads as no value.
- `{{#if name}}…{{else}}…{{/if}}` keeps its first part where the value is
  true, its `{{else}}` part otherwise; `{{#unless name}}` the reverse; an
  `{{else if other}}` chains another test into the `{{else}}` part, the
  chain closed once by the block that opened it. A text is true where it
  holds more than whitespace, a list where it holds anything.
- A test may compare and choose: `{{#if mood == "calm"}}` holds where the
  value's text is that text — two names compare their values' — and
  `{{#if a || b}}` where either does, `==` taken before `||`. A text in a
  test is quoted, in double quotes or single.
- `{{#each name}}…{{else}}…{{/each}}` repeats its part for every item of a
  list, or every entry of a mapping in its order — its names read from
  the item first, a mapping's keys, `{{this}}` the item itself, then from
  the template's own values — and keeps its `{{else}}` part where there is
  none. Inside it `{{@key}}` is an entry's key, and `{{@first}}` and
  `{{@last}}` hold on the first item and the last, for a test to read;
  outside one they are no value.
- `{{> name}}` includes the partial named: `include` puts its text in
  place, to be read with the template's own values — one level, a
  partial's own partials left as written. One not included renders as
  nothing, and alone on its line takes the line with it.
- `{{*name}}` is a split mark: where the caller puts what `name` stands
  for that is no text — `split` cuts the rendered template there, and
  `render` renders it as nothing. Alone on its line it takes the line
  with it; inside a block it stays or goes with the block's part.
- `{{! … }}` and `{{!-- … --}}` are comments, left out.
- `~` inside a tag's braces — `{{~name}}`, `{{name~}}` — takes the
  whitespace on that side of the tag out, newlines included.
- A block's tag — an opening, an `{{else}}`, a closing, a comment — alone
  on its line takes the line with it, so a block may stand on lines of
  its own.
- A line of whole blocks and nothing else — `{{#if scenario}}Scenario:
  {{scenario}}{{/if}}` alone on its line — that renders nothing takes the
  line with it, its line end included, so a value missing leaves no empty
  line. A template whose blocks span their lines is not touched by it.
- A template's last line is read as ending as every other line does, and
  that line end is left out of what it renders: a template's text ends
  where its last line does, whichever lines render.
- Everything else is text: a single brace, a `}}` that closes nothing, a
  `{{` behind a backslash (the backslash left out).

One pass: a value is never read for tags, so a card's `{{char}}` reaches
the model as written. A name given no value renders as nothing. `check`
says what is wrong with a malformed template — a tag never closed, a
block never closed or closing none, a block otaku does not know — and
`render` never raises: a malformed template renders as its own text, so
a stored or imported one never breaks a request; `split` renders it cut
at its split marks. `names` are the names a template reads, a dotted
one by its first, and its split marks' names; `partials` the partials
it includes, and `split_marks` its split marks; `prefill` substitutes
the names given, and `include` the partials given, each leaving every
other tag as written — a `Template` still, where `render`'s is text.
`migrate` reads a played turn's framing recorded in the single braces of
before as this syntax.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

__all__ = [
    "SplitMark",
    "Template",
    "TemplateError",
    "check",
    "include",
    "migrate",
    "names",
    "partials",
    "prefill",
    "render",
    "split",
    "split_marks",
]

# A text in this syntax, still to be rendered.
Template = str

# The blocks a template may open, and the name a tag may read.
_BLOCKS = ("if", "unless", "each")
_NAME = re.compile(r"[A-Za-z_][\w-]*(?:\.[A-Za-z_][\w-]*)*")
# The name a partial's tag includes it by, and a split mark's: no dots.
_PLAIN_NAME = re.compile(r"[A-Za-z_][\w-]*")
# What an `{{#each}}` tells its part of the item it is at, each a name
# of its own (`{{@key}}`), never one of the template's values.
_EACH_NAMES = ("@key", "@first", "@last")
# One part of a test: a quoted text, `==`, `||`, or a name.
_TEST_PART = re.compile(
    r"\s*(\"[^\"]*\"|'[^']*'|==|\|\||@key|@first|@last|[A-Za-z_][\w-]*(?:\.[A-Za-z_][\w-]*)*)"
)
# A long comment's close: it may hold `}}` itself.
_LONG_COMMENT_END = re.compile(r"--~?\}\}")


class TemplateError(ValueError):
    """A template that is not well formed: what is wrong with it."""


@dataclass(frozen=True)
class SplitMark:
    """A split mark (`{{*name}}`) as `split` gives it, by its name."""

    name: str


def check(template: Template) -> str | None:
    """What is wrong with `template` — None where it is well formed."""
    try:
        _parse(template)
    except TemplateError as e:
        return str(e)
    return None


def render(template: Template, **values: object) -> str:
    """`template` with its tags filled from `values`: a text as it is, a
    list for `{{#each}}`, and a name given none rendering as nothing. A
    malformed template is its own text. Never raises."""
    try:
        nodes, line_end_added = _parse(template)
    except TemplateError:
        return template
    text = "".join(part for part in _render(nodes, [values]) if isinstance(part, str))
    return text.removesuffix("\n") if line_end_added else text


def split(template: Template, **values: object) -> list[str | SplitMark]:
    """`template` rendered as `render` renders it, cut at its split marks:
    its texts and its split marks in turn, a text first and last — ""
    where nothing stands. A malformed template is its own text. Never
    raises."""
    try:
        nodes, line_end_added = _parse(template)
    except TemplateError:
        return [template]
    out: list[str | SplitMark] = []
    text: list[str] = []
    for part in _render(nodes, [values]):
        if isinstance(part, SplitMark):
            out += ["".join(text), part]
            text = []
        else:
            text.append(part)
    last = "".join(text)
    return [*out, last.removesuffix("\n") if line_end_added else last]


def names(template: Template) -> frozenset[str]:
    """The names `template` reads from its values — those it fills, tests
    and repeats over, not those an `{{#each}}` reads from its items — and
    those its split marks stand for. None for a malformed template, which is
    text."""
    try:
        nodes, _ = _parse(template)
    except TemplateError:
        return frozenset()
    found: set[str] = set()
    _collect(nodes, found)
    return frozenset(found)


def _collect(nodes: Sequence[_Node], found: set[str]) -> None:
    """The names `nodes` read from the template's own values, and their
    split marks', into `found`: an `{{#each}}`'s part reads its item's, so
    only its list."""
    for node in nodes:
        if isinstance(node, _Var):
            if node.name not in _EACH_NAMES:
                found.add(_root(node.name))
        elif isinstance(node, SplitMark):
            found.add(node.name)
        elif isinstance(node, _Line):
            _collect(node.body, found)
        elif isinstance(node, _Block):
            if node.test is not None:
                found |= node.test.names
                _collect(node.body, found)
            else:
                found.add(_root(node.name))
            _collect(node.otherwise, found)


def _root(name: str) -> str:
    """The value a dotted name is read from: its first part."""
    return name.split(".", 1)[0]


def partials(template: Template) -> frozenset[str]:
    """The partials `template` includes, by name — none for a malformed
    template, which is text."""
    return _tagged(template, "partial")


def split_marks(template: Template) -> frozenset[str]:
    """The split marks `template` holds, by name — none for a malformed
    template, which is text."""
    return _tagged(template, "split mark")


def _tagged(template: Template, kind: str) -> frozenset[str]:
    """The names `template`'s tags of `kind` hold — none for a malformed
    template."""
    try:
        _parse(template)
        tokens = _scan(template)
    except TemplateError:
        return frozenset()
    return frozenset(t.name for t in tokens if isinstance(t, _Tag) and t.kind == kind)


def prefill(template: Template, **values: str) -> Template:
    """`template` with the plain tags of the names in `values` substituted
    and every other tag left as written, to be rendered later — a value
    decided once, as a roll's dice. A malformed template is returned as
    it is."""
    return _substituted(template, "var", values)


def include(template: Template, partials: Mapping[str, Template]) -> Template:
    """`template` with the tag of each partial in `partials` replaced by
    the partial's text as written — its tags read later with the
    template's own values — and every other tag left as written: a
    partial's own partials too, for one level. A malformed template is
    returned as it is."""
    return _substituted(template, "partial", partials)


def _substituted(template: Template, kind: str, texts: Mapping[str, str]) -> Template:
    """`template` with each tag of `kind` naming one of `texts` replaced by
    that text, its `~` honoured, every other tag as written."""
    try:
        _parse(template)
        tokens = _scan(template)
    except TemplateError:
        return template
    out: list[str] = []
    strip_next = False
    for token in tokens:
        if isinstance(token, _Text):
            text = token.raw.lstrip() if strip_next else token.raw
            out.append(text)
            strip_next = False
            continue
        if token.kind == kind and token.name in texts:
            if token.strip_before and out:
                out[-1] = out[-1].rstrip()
            out.append(texts[token.name])
            strip_next = token.strip_after
            continue
        out.append(token.raw)
        strip_next = False
    return "".join(out)


# ---------- migration ----------


def migrate(template: Template) -> Template:
    """A played turn's framing as recorded before 0.11.0, in this syntax:
    its `{name}` and `{body}` — the only names a recorded framing holds, a
    roll's dice frozen in — moved to the double braces. One holding a
    double brace is current, and returned as it is."""
    if "{{" in template:
        return template
    return re.sub(r"\{(name|body)\}", r"{{\1}}", template)


# ---------- reading a template ----------


@dataclass
class _Text:
    """Text between tags: as written (`raw`), and as it renders (`text`) —
    the backslash of an escaped `{{` out, and what a standalone tag or a
    `~` takes."""

    raw: str
    text: str


@dataclass
class _Tag:
    """One tag: its kind — var, open, else, else if, close, partial, split
    mark, comment — the block it opens or closes, the name it reads, the
    partial it includes or the split mark's, its `~` on either side, and as
    written."""

    kind: str
    block: str
    name: str
    strip_before: bool
    strip_after: bool
    raw: str
    test: _Test | None = None  # an `{{#if}}`'s, an `{{#unless}}`'s, an `{{else if}}`'s


@dataclass(frozen=True)
class _Operand:
    """One side of a test: a name, read from the values, or a quoted text."""

    name: str = ""
    text: str | None = None


@dataclass(frozen=True)
class _Test:
    """What an `{{#if}}` tests: its alternatives, joined by `||` — each one
    operand that must hold, or two `==` compares."""

    alternatives: tuple[tuple[_Operand, _Operand | None], ...]

    @property
    def names(self) -> frozenset[str]:
        """The names the test reads."""
        sides = [side for pair in self.alternatives for side in pair if side is not None]
        return frozenset(
            _root(side.name) for side in sides if side.text is None and side.name not in _EACH_NAMES
        )


@dataclass
class _Var:
    name: str


@dataclass
class _Block:
    """A block: what it is, the list it repeats over or what it tests,
    its part, and its `{{else}}` part."""

    block: str
    name: str
    test: _Test | None = None
    body: list[_Node] = field(default_factory=list)
    otherwise: list[_Node] = field(default_factory=list)


@dataclass
class _Line:
    """A line of whole blocks and nothing else: its blocks, and the
    indentation before them and the line end after — what the line takes
    with it where the blocks render nothing."""

    before: str
    after: str
    body: list[_Node] = field(default_factory=list)


@dataclass
class _Span:
    """A line of whole blocks as the tokens hold it: its first opening tag
    and its last closing one, where it cuts the text before it and the
    text after, and what it cuts there."""

    first: int
    last: int
    before_cut: int
    after_cut: int
    before: str = ""
    after: str = ""


_Node = str | SplitMark | _Var | _Block | _Line


def _parse(template: str) -> tuple[list[_Node], bool]:
    """The template as a tree, its standalone lines, its lines of whole
    blocks and `~` applied, its last line ended as every other is; and
    whether that line end, added, ends what it renders — for `render` and
    `split` to take off — rather than taken by a standalone tag or a `~`.
    Raises TemplateError where it is not well formed."""
    is_ended = template.endswith("\n")
    tokens = _scan(template if is_ended else template + "\n")
    lines = _block_lines(tokens)
    _strip_standalone(tokens, lines)
    _strip_marked(tokens)
    last = len(tokens) - 1
    final = tokens[last]
    line_end_added = not is_ended and (
        any(span.last + 1 == last for span in lines)
        or (isinstance(final, _Text) and final.text.endswith("\n"))
    )
    starts = {span.first: span for span in lines}
    ends = {span.last for span in lines}
    root: list[_Node] = []
    # the blocks and lines open, innermost last: each with the part it is
    # filling, and the block whose closing ends it — an `{{else if}}`'s,
    # its chain's; "" for a line
    stack: list[tuple[_Block | _Line, list[_Node], str]] = []
    for at, token in enumerate(tokens):
        if at in starts:
            line = _Line(starts[at].before, starts[at].after)
            (stack[-1][1] if stack else root).append(line)
            stack.append((line, line.body, ""))
        into = stack[-1][1] if stack else root
        if isinstance(token, _Text):
            if token.text:
                into.append(token.text)
        elif token.kind == "var":
            into.append(_Var(token.name))
        elif token.kind == "split mark":
            into.append(SplitMark(token.name))
        elif token.kind == "open":
            block = _Block(token.block, token.name, token.test)
            into.append(block)
            stack.append((block, block.body, token.block))
        elif token.kind in ("else", "else if"):
            top = stack[-1][0] if stack else None
            if not isinstance(top, _Block) or stack[-1][1] is top.otherwise:
                raise TemplateError(
                    "an {{" + token.kind + "}} is outside any block, or follows its {{else}}"
                )
            closed_by = stack[-1][2]
            if token.kind == "else":
                stack[-1] = (top, top.otherwise, closed_by)
            else:
                chained = _Block("if", "", token.test)
                top.otherwise.append(chained)
                stack[-1] = (chained, chained.body, closed_by)
        elif token.kind == "close":
            if not stack or stack[-1][2] != token.block:
                raise TemplateError("{{/" + token.block + "}} closes no {{#" + token.block + "}}")
            stack.pop()
        if at in ends:
            stack.pop()
    if stack:
        raise TemplateError("{{#" + stack[-1][2] + "}} is never closed")
    return root, line_end_added


def _scan(template: str) -> list[_Text | _Tag]:
    """The template as its texts and its tags, in order. Raises
    TemplateError for a tag never closed or one otaku does not know."""
    tokens: list[_Text | _Tag] = []
    raw: list[str] = []  # the text since the last tag, as written
    text: list[str] = []  # …and as it renders
    at = 0
    while (start := template.find("{{", at)) >= 0:
        if start > 0 and template[start - 1] == "\\":
            raw.append(template[at : start + 2])
            text.append(template[at : start - 1] + "{{")
            at = start + 2
            continue
        end = _tag_end(template, start)
        raw.append(template[at:start])
        text.append(template[at:start])
        tokens.append(_Text("".join(raw), "".join(text)))
        raw, text = [], []
        tokens.append(_read_tag(template[start:end]))
        at = end
    raw.append(template[at:])
    text.append(template[at:])
    tokens.append(_Text("".join(raw), "".join(text)))
    return tokens


def _tag_end(template: str, start: int) -> int:
    """Where the tag opening at `start` ends, past its closing braces."""
    opening = template[start : start + 6]
    if opening.startswith(("{{!--", "{{~!--")):
        found = _LONG_COMMENT_END.search(template, start + 5)
        if found is None:
            raise TemplateError("a {{!-- comment is never closed")
        return found.end()
    close = "}}}" if template.startswith("{{{", start) else "}}"
    end = template.find(close, start + len(close))
    if end < 0:
        raise TemplateError(f"a tag is never closed: {template[start : start + 20]!r}")
    return end + len(close)


def _read_tag(raw: str) -> _Tag:
    """One tag as written, braces included."""
    triple = raw.startswith("{{{")
    inner = raw[3:-3] if triple else raw[2:-2]
    strip_before, strip_after = inner.startswith("~"), inner.endswith("~")
    inner = inner.removeprefix("~").removesuffix("~").strip()
    if inner.startswith("!"):
        return _Tag("comment", "", "", strip_before, strip_after, raw)
    if inner.startswith("#"):
        block, _, rest = inner[1:].partition(" ")
        rest = rest.strip()
        if block not in _BLOCKS:
            raise TemplateError("{{#" + block + "}} is no block otaku knows")
        if block != "each":
            test = _read_test(f"#{block}", rest)
            return _Tag("open", block, "", strip_before, strip_after, raw, test)
        if not _NAME.fullmatch(rest):
            raise TemplateError("{{#each}} names nothing to read")
        return _Tag("open", block, rest, strip_before, strip_after, raw)
    if inner.startswith("/"):
        block = inner[1:].strip()
        if block not in _BLOCKS:
            raise TemplateError("{{/" + block + "}} is no block otaku knows")
        return _Tag("close", block, "", strip_before, strip_after, raw)
    if inner == "else":
        return _Tag("else", "", "", strip_before, strip_after, raw)
    if inner == "else if" or inner.startswith("else if "):
        test = _read_test("else if", inner.removeprefix("else if").strip())
        return _Tag("else if", "", "", strip_before, strip_after, raw, test)
    if inner.startswith(">"):
        name = inner[1:].strip()
        if not _PLAIN_NAME.fullmatch(name):
            raise TemplateError(f"{raw} names no partial")
        return _Tag("partial", "", name, strip_before, strip_after, raw)
    if inner.startswith("*"):
        name = inner[1:].strip()
        if not _PLAIN_NAME.fullmatch(name):
            raise TemplateError(f"{raw} names no split mark")
        return _Tag("split mark", "", name, strip_before, strip_after, raw)
    if inner == "this" or inner in _EACH_NAMES or _NAME.fullmatch(inner):
        return _Tag("var", "", inner, strip_before, strip_after, raw)
    raise TemplateError(f"{raw} is no tag otaku knows")


def _read_test(tag: str, source: str) -> _Test:
    """The test `source` of the tag `tag` (`#if`, `#unless`, `else if`):
    operands — names and quoted texts — compared by `==`, alternatives
    joined by `||`. Raises TemplateError for one otaku cannot read."""
    parts: list[str] = []
    at = 0
    while at < len(source):
        found = _TEST_PART.match(source, at)
        if found is None:
            raise TemplateError("{{" + tag + " " + source + "}} is no test otaku knows")
        parts.append(found.group(1))
        at = found.end()
        while at < len(source) and source[at].isspace():
            at += 1
    if not parts:
        raise TemplateError("{{" + tag + "}} names nothing to read")
    alternatives: list[tuple[_Operand, _Operand | None]] = []
    groups: list[list[str]] = [[]]
    for part in parts:
        if part == "||":
            groups.append([])
        else:
            groups[-1].append(part)
    for group in groups:
        if len(group) == 1 and group[0] != "==":
            alternatives.append((_operand(group[0]), None))
        elif len(group) == 3 and group[1] == "==" and "==" not in (group[0], group[2]):
            alternatives.append((_operand(group[0]), _operand(group[2])))
        else:
            raise TemplateError("{{" + tag + " " + source + "}} is no test otaku knows")
    return _Test(tuple(alternatives))


def _operand(part: str) -> _Operand:
    """A test's part as an operand: a quoted text without its quotes, or a
    name."""
    if part[0] in "\"'":
        return _Operand(text=part[1:-1])
    return _Operand(name=part)


def _block_lines(tokens: list[_Text | _Tag]) -> list[_Span]:
    """The lines made of whole blocks and nothing else — each block opened
    and closed on the line, nothing but spaces around and between them —
    judged from the layout as written, every line ended (`_parse`)."""
    spans: list[_Span] = []
    last = len(tokens) - 1
    at = 1  # the texts and the tags alternate, a text first and last
    while at < last:
        before = tokens[at - 1]
        assert isinstance(before, _Text)
        line_start = before.text.rfind("\n") + 1
        starts_line = not before.text[line_start:].strip() and (line_start > 0 or at == 1)
        end = _blocks_to_line_end(tokens, at) if starts_line else None
        if end is None:
            at += 2
            continue
        after = tokens[end + 1]
        assert isinstance(after, _Text)
        spans.append(_Span(at, end, line_start, after.text.find("\n") + 1))
        at = end + 2
    return spans


def _blocks_to_line_end(tokens: list[_Text | _Tag], at: int) -> int | None:
    """Where the run of whole blocks opening at `at` ends — its last
    closing tag — where nothing but spaces follows it on its line; None
    where the line holds anything else, a block reaches past the line, or
    a `~` decides its whitespace itself."""
    last = len(tokens) - 1
    while True:
        opening = tokens[at]
        if not isinstance(opening, _Tag) or opening.kind != "open":
            return None
        depth, close = 0, at
        while True:
            token = tokens[close]
            if isinstance(token, _Text):
                if "\n" in token.text:
                    return None
            elif token.strip_before or token.strip_after:
                return None
            elif token.kind == "open":
                depth += 1
            elif token.kind == "close":
                depth -= 1
                if depth == 0:
                    break
            close += 1
            if close >= last:
                return None  # never closed, which the parse refuses
        after = tokens[close + 1]
        assert isinstance(after, _Text)
        line_end = after.text.find("\n")
        if (after.text if line_end < 0 else after.text[:line_end]).strip():
            return None
        if line_end >= 0:
            return close
        at = close + 2


def _strip_standalone(tokens: list[_Text | _Tag], lines: list[_Span]) -> None:
    """A block's tag alone on its line takes the line with it: the
    whitespace before it, and the line's end after; a line of whole blocks
    has its indentation and its line end cut out and kept on it (`lines`),
    to put back where it renders something. Decided over the text as
    written, so two such lines in a row both go."""
    texts = [token.text if isinstance(token, _Text) else None for token in tokens]
    cut_head: dict[int, int] = {}  # a text's start, moved past a line's end
    cut_tail: dict[int, int] = {}  # a text's end, moved back to a line's start
    last = len(tokens) - 1
    for at, token in enumerate(tokens):
        if not isinstance(token, _Tag) or token.kind == "var":
            continue
        before, after = texts[at - 1] if at else None, texts[at + 1] if at < last else None
        if before is None or after is None:
            continue
        line_start = before.rfind("\n") + 1
        if before[line_start:].strip() or (line_start == 0 and at - 1 != 0):
            continue
        line_end = after.find("\n")
        if (after if line_end < 0 else after[:line_end]).strip():
            continue
        if line_end < 0:
            continue
        cut_tail[at - 1] = line_start
        cut_head[at + 1] = len(after) if line_end < 0 else line_end + 1
    for span in lines:
        before_cut = cut_tail.get(span.first - 1, span.before_cut)
        cut_tail[span.first - 1] = min(before_cut, span.before_cut)
        cut_head[span.last + 1] = max(cut_head.get(span.last + 1, 0), span.after_cut)
    for span in lines:
        before, after = texts[span.first - 1], texts[span.last + 1]
        assert before is not None and after is not None
        span.before = before[max(cut_head.get(span.first - 1, 0), span.before_cut) :]
        span.after = after[: min(cut_tail.get(span.last + 1, len(after)), span.after_cut)]
    for at, text in enumerate(texts):
        if text is None or (at not in cut_head and at not in cut_tail):
            continue
        token = tokens[at]
        assert isinstance(token, _Text)
        start, end = cut_head.get(at, 0), cut_tail.get(at, len(text))
        token.text = text[start:end] if start < end else ""


def _strip_marked(tokens: list[_Text | _Tag]) -> None:
    """A tag's `~` takes the whitespace on its side out, newlines
    included."""
    for at, token in enumerate(tokens):
        if not isinstance(token, _Tag):
            continue
        before = tokens[at - 1] if at else None
        after = tokens[at + 1] if at + 1 < len(tokens) else None
        if token.strip_before and isinstance(before, _Text):
            before.text = before.text.rstrip()
        if token.strip_after and isinstance(after, _Text):
            after.text = after.text.lstrip()


# ---------- rendering ----------


def _render(nodes: Sequence[_Node], scopes: list[Mapping[str, object]]) -> list[str | SplitMark]:
    """The nodes as texts and the split marks among them, each name read from
    the innermost scope that has it."""
    out: list[str | SplitMark] = []
    for node in nodes:
        if isinstance(node, str | SplitMark):
            out.append(node)
        elif isinstance(node, _Var):
            out.append(_as_text(_lookup(node.name, scopes)))
        elif isinstance(node, _Line):
            inner = _render(node.body, scopes)
            if any(isinstance(part, SplitMark) or part.strip() for part in inner):
                out += [node.before, *inner, node.after]
        elif node.block == "each":
            entries = _entries(_lookup(node.name, scopes))
            if not entries:
                out += _render(node.otherwise, scopes)
            for at, (key, item) in enumerate(entries):
                told: dict[str, object] = {"@first": at == 0, "@last": at == len(entries) - 1}
                if key is not None:
                    told["@key"] = key
                own = dict(item) if isinstance(item, Mapping) else {}
                out += _render(node.body, [{**own, "this": item, **told}, *scopes])
        else:
            holds = node.test is not None and _holds(node.test, scopes)
            kept = node.body if holds is (node.block == "if") else node.otherwise
            out += _render(kept, scopes)
    return out


def _holds(test: _Test, scopes: list[Mapping[str, object]]) -> bool:
    """Whether one of the test's alternatives holds: its one operand true,
    or its two the same text."""
    for left, right in test.alternatives:
        if right is None:
            if _is_true(_value(left, scopes)):
                return True
        elif _as_text(_value(left, scopes)) == _as_text(_value(right, scopes)):
            return True
    return False


def _value(operand: _Operand, scopes: list[Mapping[str, object]]) -> object:
    return operand.text if operand.text is not None else _lookup(operand.name, scopes)


def _lookup(name: str, scopes: list[Mapping[str, object]]) -> object:
    """The value `name` reads: its first part from the innermost scope that
    has it, then each further part a key of the mapping before it — None
    where one is missing, or the value before it is no mapping."""
    first, *keys = name.split(".")
    value = next((scope[first] for scope in scopes if first in scope), None)
    for key in keys:
        if not isinstance(value, Mapping) or key not in value:
            return None
        value = value[key]
    return value


def _as_text(value: object) -> str:
    """What a filled tag shows: a text as it is, a number as written, and
    nothing for anything else — no value, a list, a mapping."""
    if isinstance(value, str):
        return value
    if isinstance(value, int | float) and not isinstance(value, bool):
        return str(value)
    return ""


def _entries(value: object) -> list[tuple[str | None, object]]:
    """A value as what an `{{#each}}` repeats over: a mapping's entries in
    its order, each with its key, or a list's items, with none; nothing
    for a text or anything else."""
    if isinstance(value, Mapping):
        return [(str(key), item) for key, item in value.items()]
    if isinstance(value, Sequence) and not isinstance(value, str):
        return [(None, item) for item in value]
    return []


def _is_true(value: object) -> bool:
    """Whether a value holds: a text with more than whitespace, a list or
    a mapping with anything in it, a number not zero."""
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, Sequence | Mapping):
        return bool(value)
    return bool(value)
