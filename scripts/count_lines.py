#!/usr/bin/env python3
"""Lines per language under otaku/, and the code lines among them (`make lines`).

Counts the files there git tracks or would track (untracked but not ignored).
Python is read by its tokenizer, so a comment or a string standing alone as
a statement — a docstring, a block of text used as a comment — counts as
comment, and a string inside an expression as code. Elsewhere a comment is a
line that opens with the language's comment mark. Standard library only, and
runs on any python3 from 3.9, the tokenizer reading newer syntax.
"""

from __future__ import annotations

import io
import subprocess
import tokenize
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_FOLDER = "otaku"

# Language, its files, its line comment and its block comment.
_LANGUAGES: tuple[tuple[str, tuple[str, ...], str, tuple[str, str] | None], ...] = (
    ("Python", ("*.py",), "#", None),
    ("JavaScript", ("*.js", "*.mjs"), "//", ("/*", "*/")),
    ("CSS", ("*.css",), "", ("/*", "*/")),
    ("HTML", ("*.html",), "", ("<!--", "-->")),
    ("Prompts", ("*.hbs", "*.txt"), "", None),
)

_PYTHON_LAYOUT = {
    tokenize.COMMENT,
    tokenize.NL,
    tokenize.NEWLINE,
    tokenize.INDENT,
    tokenize.DEDENT,
    tokenize.ENCODING,
    tokenize.ENDMARKER,
}
_STATEMENT_START = {tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT}


class _Count:
    """Files and lines, the lines split into blank, comment and code."""

    def __init__(self) -> None:
        self.files = 0
        self.blank = 0
        self.comment = 0
        self.code = 0

    @property
    def lines(self) -> int:
        return self.blank + self.comment + self.code

    def add(self, other: _Count) -> None:
        self.files += other.files
        self.blank += other.blank
        self.comment += other.comment
        self.code += other.code


def main() -> None:
    paths = _tracked_paths()
    rows: list[tuple[str, _Count]] = []
    total = _Count()
    for name, patterns, line_mark, block_marks in _LANGUAGES:
        language = _Count()
        for path in paths:
            if not any(path.match(pattern) for pattern in patterns):
                continue
            text = (_ROOT / path).read_text(encoding="utf-8", errors="replace")
            count = (
                _count_python(text) if name == "Python" else _count(text, line_mark, block_marks)
            )
            language.add(count)
        if language.files:
            rows.append((name, language))
            total.add(language)
    rows.append(("Total", total))
    _print_table(rows)


def _tracked_paths() -> list[Path]:
    command = ["git", "-C", str(_ROOT), "ls-files", "-z", "--cached", "--others"]
    listing = subprocess.run(
        [*command, "--exclude-standard", "--", _FOLDER],
        capture_output=True,
        check=True,
    ).stdout.decode()
    names = sorted({name for name in listing.split("\0") if name})
    return [Path(name) for name in names if (_ROOT / name).is_file()]


def _count_python(text: str) -> _Count:
    lines = text.splitlines()
    try:
        code_rows = _python_code_rows(text)
    except (tokenize.TokenError, SyntaxError):
        return _count(text, "#", None)
    count = _Count()
    count.files = 1
    for row, line in enumerate(lines, start=1):
        if row in code_rows:
            count.code += 1
        elif line.strip():
            count.comment += 1
        else:
            count.blank += 1
    return count


def _python_code_rows(text: str) -> set[int]:
    """The rows holding a token of code: neither a comment nor a lone string."""
    tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    rows: set[int] = set()
    at_start = True
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.type in _PYTHON_LAYOUT:
            at_start = at_start or token.type in _STATEMENT_START
            index += 1
            continue
        if at_start and token.type == tokenize.STRING:
            end = index
            while tokens[end].type == tokenize.STRING:
                end += 1
            after = end
            while tokens[after].type == tokenize.COMMENT:
                after += 1
            if tokens[after].type in (tokenize.NEWLINE, tokenize.ENDMARKER):
                index = end  # a string standing alone: a docstring or a comment
                continue
        rows.update(range(token.start[0], token.end[0] + 1))
        at_start = False
        index += 1
    return rows


def _count(text: str, line_mark: str, block_marks: tuple[str, str] | None) -> _Count:
    count = _Count()
    count.files = 1
    in_block = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            count.blank += 1
            continue
        if not in_block and block_marks and stripped.startswith(block_marks[0]):
            stripped = stripped[len(block_marks[0]) :]
            in_block = True
        if in_block:
            if block_marks and block_marks[1] in stripped:
                in_block = False
                rest = stripped.split(block_marks[1], 1)[1].strip()
                if rest and not (line_mark and rest.startswith(line_mark)):
                    count.code += 1
                    continue
            count.comment += 1
        elif line_mark and stripped.startswith(line_mark):
            count.comment += 1
        else:
            count.code += 1
    return count


def _print_table(rows: list[tuple[str, _Count]]) -> None:
    header = ("Language", "Files", "Total", "Code")
    width = max(len(name) for name, _ in rows) + 2
    line = f"{header[0]:<{width}}" + "".join(f"{title:>10}" for title in header[1:])
    print(line)
    print("-" * len(line))
    for name, count in rows:
        if name == "Total":
            print("-" * len(line))
        numbers = (count.files, count.lines, count.code)
        print(f"{name:<{width}}" + "".join(f"{number:>10,}" for number in numbers))


if __name__ == "__main__":
    main()
