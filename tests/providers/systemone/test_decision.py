"""The decision half's pure parts: how a question is spelled on the
wire, how an answer is read back as a probability for every option — one
that states its pick and no distribution included — and what each engine
says of serving the endpoint."""

import pytest

from otaku.providers import (
    ALL_CLIENTS,
    DecisionQuestion,
    DecisionQuestionType,
    ProviderConfig,
    ProviderError,
    SystemOneDecision,
)
from otaku.providers.http import Http
from otaku.providers.systemone.decision import NO, YES, _read_answer, _wire_question

CONFIG = ProviderConfig(name="engine", url="http://127.0.0.1:9/v1")

ASLEEP = DecisionQuestion(DecisionQuestionType.YES_NO, "Is anyone asleep?")
PLACE = DecisionQuestion(
    DecisionQuestionType.CHOICE, "Where is the scene set?", ("kitchen", "forest", "ship")
)
TENSION = DecisionQuestion(
    DecisionQuestionType.SCORE, "How tense is the scene?", ("calm", "uneasy", "violent")
)


class TestQuestionTypes:
    def test_the_types_are_valued_as_the_wire_spells_them(self) -> None:
        assert {kind.name: kind.value for kind in DecisionQuestionType} == {
            "YES_NO": "noul",
            "CHOICE": "choice",
            "SCORE": "score",
        }


class TestWireQuestion:
    def test_a_yes_or_no_is_its_type_and_its_words(self) -> None:
        assert _wire_question(ASLEEP) == {"type": "noul", "instructions": "Is anyone asleep?"}

    def test_a_yes_or_no_says_more_of_either_answer_under_true_and_false(self) -> None:
        said = DecisionQuestion(
            DecisionQuestionType.YES_NO,
            "Is anyone asleep?",
            descriptions={YES: "eyes closed counts", NO: "dozing does not"},
        )
        assert _wire_question(said)["criteria"] == {
            "true": "eyes closed counts",
            "false": "dozing does not",
        }
        one = DecisionQuestion(
            DecisionQuestionType.YES_NO, "Is anyone asleep?", descriptions={NO: "dozing does not"}
        )
        assert _wire_question(one)["criteria"] == {"false": "dozing does not"}

    def test_a_choice_names_its_options_each_with_its_description_or_null(self) -> None:
        said = DecisionQuestion(
            DecisionQuestionType.CHOICE,
            "Where is the scene set?",
            ("kitchen", "forest", "ship"),
            {"ship": "anywhere aboard"},
        )
        wire = _wire_question(said)
        assert wire == {
            "type": "choice",
            "instructions": "Where is the scene set?",
            "criteria": {"kitchen": None, "forest": None, "ship": "anywhere aboard"},
        }
        criteria = wire["criteria"]
        assert isinstance(criteria, dict) and list(criteria) == ["kitchen", "forest", "ship"]

    def test_a_score_lists_its_levels_lowest_first_each_with_its_description(self) -> None:
        said = DecisionQuestion(
            DecisionQuestionType.SCORE,
            "How tense is the scene?",
            ("calm", "uneasy", "violent"),
            {"uneasy": "a threat nobody has made good on"},
        )
        assert _wire_question(said) == {
            "type": "score",
            "instructions": "How tense is the scene?",
            "criteria": ["calm", "uneasy: a threat nobody has made good on", "violent"],
        }


class TestReadAnswer:
    def test_a_yes_or_nos_one_number_is_the_yes(self) -> None:
        answer = _read_answer(ASLEEP, {"type": "noul", "noul": 0.75})
        assert answer is not None and answer.probabilities == {YES: 0.75, NO: 0.25}

    @pytest.mark.parametrize("stated", [None, "0.75", True, 1.5, -0.1, float("nan")])
    def test_a_yes_or_no_without_a_probability_is_no_answer(self, stated: object) -> None:
        assert _read_answer(ASLEEP, {"type": "noul", "noul": stated}) is None

    def test_a_choices_probabilities_are_read_by_option_in_the_questions_order(self) -> None:
        raw = {"choice": "ship", "probabilities": {"ship": 0.5, "kitchen": 0.25, "forest": 0.25}}
        answer = _read_answer(PLACE, raw)
        assert answer is not None
        assert list(answer.probabilities.items()) == [
            ("kitchen", 0.25),
            ("forest", 0.25),
            ("ship", 0.5),
        ]

    def test_a_scores_probabilities_are_read_by_the_levels_place(self) -> None:
        raw = {"score": 0.5, "probabilities": {"0": 0.5, "1": 0.5, "2": 0}}
        answer = _read_answer(TENSION, raw)
        assert answer is not None
        assert answer.probabilities == {"calm": 0.5, "uneasy": 0.5, "violent": 0.0}

    @pytest.mark.parametrize(
        "stated",
        [
            {"kitchen": 0.5, "forest": 0.5},  # an option without its number
            {"kitchen": 0.5, "forest": 0.5, "ship": "none"},
            {"kitchen": 0.5, "forest": 0.5, "ship": 2},
            ["kitchen", "forest", "ship"],
        ],
    )
    def test_a_distribution_that_misses_an_option_is_no_answer(self, stated: object) -> None:
        assert _read_answer(PLACE, {"choice": "kitchen", "probabilities": stated}) is None

    @pytest.mark.parametrize("raw", [None, "kitchen", 0.5, ["kitchen"]])
    def test_what_is_no_object_is_no_answer(self, raw: object) -> None:
        for question in (ASLEEP, PLACE, TENSION):
            assert _read_answer(question, raw) is None


class TestAPickWithoutItsDistribution:
    def test_a_choices_option_takes_it_all(self) -> None:
        answer = _read_answer(PLACE, {"type": "choice", "choice": "forest"})
        assert answer is not None
        assert answer.probabilities == {"kitchen": 0.0, "forest": 1.0, "ship": 0.0}

    def test_a_choice_that_is_none_of_the_options_is_no_answer(self) -> None:
        assert _read_answer(PLACE, {"type": "choice", "choice": "attic"}) is None
        assert _read_answer(PLACE, {"type": "choice"}) is None

    def test_a_scores_level_takes_it_all(self) -> None:
        answer = _read_answer(TENSION, {"type": "score", "score": 2})
        assert answer is not None
        assert answer.probabilities == {"calm": 0.0, "uneasy": 0.0, "violent": 1.0}

    def test_a_score_between_two_levels_is_shared_between_them(self) -> None:
        answer = _read_answer(TENSION, {"type": "score", "score": 1.25})
        assert answer is not None
        assert answer.probabilities == {"calm": 0.0, "uneasy": 0.75, "violent": 0.25}

    @pytest.mark.parametrize("stated", [None, "1", True, -0.5, 2.5, float("inf")])
    def test_a_score_off_the_scale_is_no_answer(self, stated: object) -> None:
        assert _read_answer(TENSION, {"type": "score", "score": stated}) is None


class TestTheBaseHalf:
    def test_serves_no_decision_models_and_says_so_unasked(self) -> None:
        # Refused before anything is sent: the port is dead, and a
        # request would be another failure.
        assert SystemOneDecision.can_decide is False
        half = SystemOneDecision(CONFIG, Http("engine", {}))
        with pytest.raises(ProviderError) as refused:
            half.decide("m", "A state.", {"asleep": ASLEEP})
        assert type(refused.value) is ProviderError

    def test_a_request_needs_a_question(self) -> None:
        half = _Deciding(CONFIG, Http("engine", {}))
        with pytest.raises(ValueError):
            half.decide("m", "A state.", {})


class TestHalves:
    @pytest.mark.parametrize(
        ("client", "can_decide"),
        [
            ("llamacpp", True),
            ("ollama", True),
            ("omlx", True),
            ("openrouter", True),
            ("nanogpt", True),
            ("koboldcpp", False),
            ("lmstudio", False),
            ("generic", False),
        ],
    )
    def test_each_client_builds_a_half_that_knows_whether_its_engine_decides(
        self, client: str, can_decide: bool
    ) -> None:
        half = ALL_CLIENTS[client].decision_class
        assert issubclass(half, SystemOneDecision) and half.can_decide is can_decide


class _Deciding(SystemOneDecision):
    """An engine that serves the endpoint."""

    can_decide = True
