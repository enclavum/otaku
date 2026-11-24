"""The status row's pure parts, tested from the module's contract: its
left holds what the reply says and the extractor's line alone, with no
label; its right names the background agents at work, each after a dot,
while the reply says nothing there; the page served is a green dot and
a link; an agent's dot pulses from the theme's rest shade to its green
and back once a second, as the clock stands at the paint."""

from collections.abc import Mapping

import pytest

from otaku.terminal.api import AgentState, AgentStatus
from otaku.terminal.tty import statusline
from otaku.terminal.tty.statusline import StatusLine, _dotted, _render
from otaku.terminal.tty.theme import DARK

IDLE = AgentStatus(state=AgentState.IDLE, message="")
WIDTH = 100


@pytest.fixture(autouse=True)
def dark(monkeypatch: pytest.MonkeyPatch) -> None:
    """The row painted in the dark theme, whatever the session settled."""
    monkeypatch.setattr(statusline, "theme", lambda: DARK)


class TestTheLeft:
    def test_the_extractors_line_alone_with_no_label(self) -> None:
        agents = {
            "extractor": running("reading scene 3 of 5"),
            "supervisor": running("tracking the story state"),
        }
        line = row(agents)._line(WIDTH, "")
        assert line.startswith(" reading scene 3 of 5")
        assert "tracking" not in line and "background task" not in line

    def test_its_line_held_or_failed_stays_when_it_is_not_at_work(self) -> None:
        agents = {"extractor": AgentStatus(state=AgentState.ERROR, message="the pass failed")}
        assert row(agents)._line(WIDTH, "").startswith(" the pass failed")

    def test_what_the_reply_says_comes_first(self) -> None:
        assert _render("reading", "", 0, "replying") == " replying · reading"
        assert _render("", "", 0, "replying") == " replying"
        assert _render("", "", 0, "") == ""


class TestTheRight:
    def test_an_agent_at_work_is_named_after_its_dot(self) -> None:
        line = row({"supervisor": running("tracking")})._line(WIDTH, "")
        assert "● supervisor" in line

    def test_each_agent_at_work_after_its_own(self) -> None:
        agents = {"extractor": running("reading"), "warm-up": running("")}
        assert "● extractor  ● warm-up" in row(agents)._line(WIDTH, "")

    def test_what_the_reply_is_doing_takes_the_cell(self) -> None:
        status = row({"supervisor": running("tracking")})
        status.set_note("thinking")
        line = status._line(WIDTH, "")
        assert "thinking" in line and "supervisor" not in line


class TestPieces:
    def test_each_agents_dot_is_a_piece_of_its_own(self) -> None:
        assert _dotted(" ● supervisor  ● extractor") == [
            ("text", " "),
            ("pulse", "●"),
            ("text", " supervisor  "),
            ("pulse", "●"),
            ("text", " extractor"),
        ]
        assert _dotted("") == []

    def test_the_served_dot_is_green_and_an_agents_dot_pulses(self) -> None:
        status = row({"supervisor": running("tracking")}, served_at="http://localhost:9600")
        pieces = status._pieces(status._line(WIDTH, ""))
        assert ("pulse", "●") in pieces and ("dot", "●") in pieces
        assert statusline._paints()["dot"][1] == DARK.ok.fg


class TestThePulse:
    @pytest.mark.parametrize(
        ("second", "shade"),
        [(0.0, DARK.pulse), (0.5, DARK.ok), (1.0, DARK.pulse)],
    )
    def test_from_the_rest_shade_to_green_and_back_each_second(
        self, monkeypatch: pytest.MonkeyPatch, second: float, shade: object
    ) -> None:
        monkeypatch.setattr(statusline.time, "monotonic", lambda: 1000 + second)
        assert statusline._paints()["pulse"][1] == shade.fg  # type: ignore[attr-defined]

    def test_between_them_a_shade_of_both(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(statusline.time, "monotonic", lambda: 1000.25)
        shade = statusline._paints()["pulse"][1]
        assert shade not in (DARK.pulse.fg, DARK.ok.fg)


def running(message: str) -> AgentStatus:
    return AgentStatus(state=AgentState.RUNNING, message=message)


def row(agents: Mapping[str, AgentStatus], *, served_at: str = "") -> StatusLine:
    """A status row over `agents` — the extractor idle where not given —
    no page served unless `served_at`, the context size known."""
    return StatusLine(
        agents=lambda: {"extractor": IDLE, **agents},
        fill=lambda: "12% of 64K",
        served_at=lambda: served_at,
        last_note=lambda: "",
        waiting_to_wrap=lambda: False,
    )
