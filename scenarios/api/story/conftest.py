"""The story scenarios' fixtures: the agents' timings shortened for the
stories that are not about them."""

import pytest

from otaku.backend.story import agents as story_agents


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
