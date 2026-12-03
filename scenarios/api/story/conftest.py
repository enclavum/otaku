"""The story scenarios' fixtures: the agents' timings shortened for the
stories that are not about them; and a failed scenario's report carrying
the agents log of every home folder it made."""

from collections.abc import Generator
from pathlib import Path

import pytest

from otaku.backend.story.agents import orchestrator as story_agents


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """A failed scenario's report with the agents log of each home folder
    under its temporary folder: on a machine slower than this one, the order
    the agents ran in is what explains a wait that ran out."""
    report = yield
    root = getattr(item, "funcargs", {}).get("tmp_path")
    if report.when == "call" and report.failed and isinstance(root, Path):
        for log in sorted(root.rglob("logs/agents-*.log")):
            text = log.read_text(encoding="utf-8", errors="replace")
            report.sections.append((f"agents log {log.relative_to(root)}", text))
    return report


@pytest.fixture
def quick_reviews(monkeypatch: pytest.MonkeyPatch) -> None:
    """A turn's review released a moment after the turn rather than after
    its delay, which `test_agents.TestAgentTimers` holds."""
    monkeypatch.setattr(story_agents, "_SUPERVISOR_DELAY", 0.05)


@pytest.fixture
def shallow_warm_ups(monkeypatch: pytest.MonkeyPatch) -> None:
    """A warm-up where the next request differs more than one turn from
    its end, rather than twenty, which `test_agents.TestWarmUpOnAChange`
    holds: a story a scenario plays is short."""
    monkeypatch.setattr(story_agents, "_WARM_UP_DEPTH", 1)
