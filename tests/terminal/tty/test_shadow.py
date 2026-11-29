"""The shadow of the screen, tested from the module's contract: an
emulator fed every byte otaku writes keeps what the terminal shows, so
the screen it holds (`hold`, `held`) is the terminal's row for row — a
cursor restored where a terminal restores it, on the row it was saved
on, inside the scrolling region or not."""

import pytest

from otaku.terminal.tty import INDEX, RESTORE_CURSOR, SAVE_CURSOR, SCROLL_ABOVE, UP_ONE
from otaku.terminal.tty.shadow import _Shadow

ROWS, COLUMNS = 8, 30


@pytest.fixture
def shadow(monkeypatch: pytest.MonkeyPatch) -> _Shadow:
    """A shadow of an 8-row terminal, its cursor on the top row."""
    monkeypatch.setenv("COLUMNS", str(COLUMNS))
    monkeypatch.setenv("LINES", str(ROWS))
    return _Shadow(None)


class TestTheRestoredCursor:
    def test_it_stands_on_the_row_it_was_saved_on_below_the_region(self, shadow: _Shadow) -> None:
        feed(shadow, f"\x1b[{ROWS};1H{SAVE_CURSOR}{SCROLL_ABOVE.format(ROWS - 1)}")
        feed(shadow, f"{RESTORE_CURSOR}here")
        assert screen(shadow)[ROWS - 1] == "here"

    def test_the_status_rows_pin_on_a_full_screen_keeps_the_line_above(
        self, shadow: _Shadow
    ) -> None:
        # the screen full, the line just sent standing above the cursor
        feed(shadow, "\n".join(f"line {n}" for n in range(1, ROWS)) + "\n> my prompt\n")
        pin = f"{INDEX}{SAVE_CURSOR}{SCROLL_ABOVE.format(ROWS - 1)}{RESTORE_CURSOR}{UP_ONE}"
        feed(shadow, pin + "the reply\n")
        rows = screen(shadow)
        assert rows.index("the reply") == rows.index("> my prompt") + 1


def feed(shadow: _Shadow, text: str) -> None:
    shadow.feed(text.encode())


def screen(shadow: _Shadow) -> list[str]:
    """The screen the shadow holds now, a text per row, its blanks cut."""
    shadow.hold()
    text = "".join(part for _, part in shadow.held())
    return [line.rstrip() for line in text.split("\n")]
