"""The completion half's class knowledge and its pure values: what the
base promises of an engine's wire before an engine says otherwise — and
how a thinking level is spelled on each knob an engine reads, and a
catalog's effort words read into the vocabulary."""

import pytest

from otaku.providers import ProviderConfig, Stats
from otaku.providers.openai.completion import (
    BUDGET_KNOB,
    BUDGET_MAX_TOKENS_KNOB,
    BUDGET_TOKENS_KNOB,
    EFFORT_KNOB,
    EFFORT_TEMPLATE_KNOB,
    PROTOCOL_PARAMS,
    SAMPLER_PARAMS,
    SWITCH_TEMPLATE_KNOB,
    OpenAICompletion,
    build_reasoning_fields,
    from_wire,
)
from otaku.providers.transport.http import Http

CONFIG = ProviderConfig(name="engine", url="http://127.0.0.1:9/v1")
EVERY_KNOB = frozenset(
    {
        BUDGET_KNOB,
        BUDGET_MAX_TOKENS_KNOB,
        BUDGET_TOKENS_KNOB,
        EFFORT_KNOB,
        EFFORT_TEMPLATE_KNOB,
        SWITCH_TEMPLATE_KNOB,
    }
)


class TestParameters:
    def test_the_protocols_own_are_the_seven_every_endpoint_reads(self) -> None:
        assert (
            frozenset(
                {
                    "temperature",
                    "top_p",
                    "max_tokens",
                    "presence_penalty",
                    "frequency_penalty",
                    "seed",
                    "stop",
                }
            )
            == PROTOCOL_PARAMS
        )

    def test_the_samplers_are_the_three_beyond_it(self) -> None:
        assert frozenset({"top_k", "min_p", "repetition_penalty"}) == SAMPLER_PARAMS
        assert not PROTOCOL_PARAMS & SAMPLER_PARAMS

    def test_the_base_reads_the_protocols_own(self) -> None:
        assert OpenAICompletion.supported_params == PROTOCOL_PARAMS


class TestClassKnowledge:
    def test_the_base_sends_the_effort_by_name_on_chat_and_nothing_on_text(self) -> None:
        assert OpenAICompletion.chat_reasoning_knobs == frozenset({EFFORT_KNOB})
        assert OpenAICompletion.text_reasoning_knobs == frozenset()

    def test_the_base_counts_nothing_and_marks_no_cache(self) -> None:
        assert OpenAICompletion.can_count_tokens is False
        assert OpenAICompletion.can_mark_cache is False
        half = OpenAICompletion(CONFIG, Http("engine", {}), request_sink=None, smooth=False)
        assert half.count_chat_tokens("m", []) is None
        assert half.count_text_tokens("m", "raw") is None


class TestStats:
    def test_nothing_is_known_until_the_stream_says(self) -> None:
        stats = Stats()
        assert (stats.prompt_tokens, stats.completion_tokens, stats.cached_tokens) == (None,) * 3
        assert stats.first_token_seconds is None
        assert stats.total_seconds == 0.0


class TestFields:
    def test_no_level_sends_nothing(self) -> None:
        assert build_reasoning_fields(None, EVERY_KNOB) == {}

    def test_no_knob_sends_nothing(self) -> None:
        assert build_reasoning_fields("high", frozenset()) == {}

    def test_a_word_outside_the_vocabulary_cannot_travel(self) -> None:
        for word in ("bogus", "-1", "1.5", "unset"):
            with pytest.raises(ValueError):
                build_reasoning_fields(word, frozenset({EFFORT_KNOB}))

    def test_the_effort_knob_carries_the_rung(self) -> None:
        assert build_reasoning_fields("high", frozenset({EFFORT_KNOB})) == {
            "reasoning_effort": "high"
        }
        assert build_reasoning_fields("none", frozenset({EFFORT_KNOB})) == {
            "reasoning_effort": "none"
        }

    def test_the_flag_knob_is_the_templates_switch(self) -> None:
        assert build_reasoning_fields("none", frozenset({SWITCH_TEMPLATE_KNOB})) == {
            "chat_template_kwargs": {"enable_thinking": False}
        }
        assert build_reasoning_fields("low", frozenset({SWITCH_TEMPLATE_KNOB})) == {
            "chat_template_kwargs": {"enable_thinking": True}
        }

    def test_the_template_knob_carries_the_rung_beside_the_flag_none_included(self) -> None:
        # A template that reads no flag turns off on the word, so none
        # travels on the variable too.
        both = frozenset({SWITCH_TEMPLATE_KNOB, EFFORT_TEMPLATE_KNOB})
        assert build_reasoning_fields("high", both) == {
            "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "high"}
        }
        assert build_reasoning_fields("none", both) == {
            "chat_template_kwargs": {"enable_thinking": False, "reasoning_effort": "none"}
        }
        assert build_reasoning_fields("none", frozenset({EFFORT_TEMPLATE_KNOB})) == {
            "chat_template_kwargs": {"reasoning_effort": "none"}
        }

    def test_the_budget_knobs_carry_zero_for_none_and_nothing_for_a_rung(self) -> None:
        # The engine's own sampler stops a thought where no template
        # reads a flag; a rung leaves the budget the engine's default.
        assert build_reasoning_fields("none", frozenset({BUDGET_TOKENS_KNOB})) == {
            "thinking_budget_tokens": 0
        }
        assert build_reasoning_fields("none", frozenset({BUDGET_KNOB})) == {"thinking_budget": 0}
        assert build_reasoning_fields("low", frozenset({BUDGET_TOKENS_KNOB, BUDGET_KNOB})) == {}

    def test_off_is_spelled_as_none_on_every_knob(self) -> None:
        assert build_reasoning_fields("off", EVERY_KNOB) == build_reasoning_fields(
            "none", EVERY_KNOB
        )
        assert build_reasoning_fields("off", EVERY_KNOB) == {
            "reasoning_effort": "none",
            "chat_template_kwargs": {"enable_thinking": False, "reasoning_effort": "none"},
            "thinking_budget_tokens": 0,
            "thinking_budget": 0,
        }

    def test_on_is_the_flag_alone_and_no_rung(self) -> None:
        assert build_reasoning_fields("on", EVERY_KNOB) == {
            "chat_template_kwargs": {"enable_thinking": True}
        }
        assert build_reasoning_fields("on", frozenset({EFFORT_KNOB})) == {}

    def test_a_budget_is_the_number_with_the_flag_on(self) -> None:
        assert build_reasoning_fields("2000", EVERY_KNOB) == {
            "chat_template_kwargs": {"enable_thinking": True},
            "thinking_budget_tokens": 2000,
            "thinking_budget": 2000,
            "reasoning": {"max_tokens": 2000},
        }
        assert build_reasoning_fields("2000", frozenset({EFFORT_KNOB})) == {}

    def test_a_budget_of_zero_is_off(self) -> None:
        assert build_reasoning_fields("0", EVERY_KNOB) == build_reasoning_fields("off", EVERY_KNOB)

    def test_a_knob_unsent_for_off_leaves_off_to_the_others_and_still_carries_a_budget(
        self,
    ) -> None:
        knobs = frozenset({SWITCH_TEMPLATE_KNOB, EFFORT_TEMPLATE_KNOB, BUDGET_KNOB})
        unsent = frozenset({BUDGET_KNOB})
        for off in ("off", "none", "0"):
            assert build_reasoning_fields(off, knobs, unsent_for_off=unsent) == {
                "chat_template_kwargs": {"enable_thinking": False, "reasoning_effort": "none"},
            }
        assert build_reasoning_fields("2000", knobs, unsent_for_off=unsent) == {
            "chat_template_kwargs": {"enable_thinking": True},
            "thinking_budget": 2000,
        }

    def test_every_knob_at_once_nests_the_template_ones(self) -> None:
        assert build_reasoning_fields(
            "medium", frozenset({EFFORT_KNOB, SWITCH_TEMPLATE_KNOB, EFFORT_TEMPLATE_KNOB})
        ) == {
            "reasoning_effort": "medium",
            "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "medium"},
        }


class TestFromWire:
    def test_keeps_the_words_we_spell_and_drops_the_rest(self) -> None:
        assert from_wire(["low", "bogus", 3, None, "max", "low"]) == frozenset({"low", "max"})

    def test_nothing_named_is_the_empty_set(self) -> None:
        assert from_wire([]) == frozenset()
