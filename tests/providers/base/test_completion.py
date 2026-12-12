"""What a completion is asked at: the thinking vocabulary — the ladder,
the switch, a budget — and the level that turns thinking off, in the
kind of word each model takes."""

import otaku.providers
from otaku.providers.base.completion import (
    ALL_EFFORT_LEVELS,
    EFFORT_LEVELS,
    SWITCH_LEVELS,
    budget_of,
    find_thinking_off_level,
    is_level,
)
from otaku.providers.base.models import ModelCapabilities


class TestVocabulary:
    def test_the_words_run_from_off_to_strongest(self) -> None:
        assert EFFORT_LEVELS == ("none", "minimal", "low", "medium", "high", "xhigh", "max")

    def test_all_efforts_is_the_whole_ladder(self) -> None:
        assert frozenset(EFFORT_LEVELS) == ALL_EFFORT_LEVELS

    def test_the_switch_has_two_positions(self) -> None:
        assert SWITCH_LEVELS == ("off", "on")

    def test_a_budget_is_digits_and_zero_is_one(self) -> None:
        assert budget_of("2000") == 2000
        assert budget_of("0") == 0
        assert budget_of("low") is None
        assert budget_of("-1") is None
        assert budget_of("1.5") is None
        assert budget_of("") is None

    def test_a_level_is_a_rung_a_position_or_a_budget(self) -> None:
        assert all(is_level(word) for word in (*EFFORT_LEVELS, *SWITCH_LEVELS, "0", "12"))
        assert not any(is_level(word) for word in ("bogus", "-1", "1.5", "", "unset"))

    def test_the_words_are_reachable_off_the_package(self) -> None:
        assert otaku.providers.EFFORT_LEVELS is EFFORT_LEVELS


class TestOffFor:
    """The word that switches a model of a shape off — what a model with
    nothing saved runs at — always one the model takes, or None where
    nothing reaches it or the provider could not say."""

    def test_a_graded_model_is_switched_off_by_its_none_rung(self) -> None:
        caps = ModelCapabilities(reasoning_efforts=frozenset({"none", "low", "high"}))
        assert find_thinking_off_level(caps) == "none"

    def test_a_graded_model_without_the_rung_takes_a_budget_of_zero_or_nothing(self) -> None:
        graded = frozenset({"low", "medium", "high"})
        assert (
            find_thinking_off_level(
                ModelCapabilities(reasoning_efforts=graded, reasoning_budget=True)
            )
            == "0"
        )
        assert (
            find_thinking_off_level(
                ModelCapabilities(reasoning_efforts=graded, reasoning_budget=False)
            )
            is None
        )
        # the switch does not count beside rungs: the menu offers the rungs alone
        assert (
            find_thinking_off_level(
                ModelCapabilities(reasoning_efforts=graded, reasoning_switch=True)
            )
            is None
        )

    def test_a_switched_model_is_switched_off(self) -> None:
        caps = ModelCapabilities(reasoning_efforts=frozenset(), reasoning_switch=True)
        assert find_thinking_off_level(caps) == "off"
        assert (
            find_thinking_off_level(ModelCapabilities(reasoning_switch=True, reasoning_budget=True))
            == "off"
        )

    def test_a_budget_alone_is_a_budget_of_zero(self) -> None:
        assert find_thinking_off_level(ModelCapabilities(reasoning_budget=True)) == "0"

    def test_a_model_nothing_reaches_runs_unset(self) -> None:
        assert (
            find_thinking_off_level(
                ModelCapabilities(reasoning_efforts=frozenset(), reasoning_switch=False)
            )
            is None
        )
        assert (
            find_thinking_off_level(
                ModelCapabilities(reasoning_switch=False, reasoning_budget=False)
            )
            is None
        )

    def test_a_model_the_provider_could_not_describe_runs_unset(self) -> None:
        # A knob sent blind is a 400 on an engine that refuses it.
        assert find_thinking_off_level(None) is None
        assert find_thinking_off_level(ModelCapabilities()) is None
