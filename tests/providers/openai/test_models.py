"""The OpenAI listing's class knowledge, and the kinds an entry is filed
under — the listing's word, completion where it says none, dictation
besides for a completion model that takes audio where the engine's
dictation runs one."""

import pytest

from otaku.providers import (
    ModelCapabilities,
    ModelInfo,
    ModelKind,
    ProviderConfig,
)
from otaku.providers.base.client import ProviderAuth
from otaku.providers.openai.models import OpenAIModels
from otaku.providers.transport.http import Http

CONFIG = ProviderConfig(name="engine", url="http://127.0.0.1:9/v1")


def _half(models_class: type[OpenAIModels] = OpenAIModels) -> OpenAIModels:
    return models_class(CONFIG, ProviderAuth(CONFIG, ""), Http("engine", {}))


class _Hearing(OpenAIModels):
    """An engine whose dictation runs a completion model that takes audio."""

    dictation_models_separated = False


BOTH = frozenset({ModelKind.COMPLETION, ModelKind.DICTATION})
BOTH_AND_DECISION = BOTH | {ModelKind.DECISION}
HEARS = ModelCapabilities(audio=True)


class TestTheBaseHalf:
    def test_a_listing_is_public_by_default(self) -> None:
        assert OpenAIModels.listing_keyed is False
        assert OpenAIModels.completion_query == ""

    def test_lists_no_dictation_models_apart_and_keeps_them_apart(self) -> None:
        assert OpenAIModels.dictation_query == ""
        assert OpenAIModels.dictation_models_separated is True

    def test_lists_no_decision_models_apart(self) -> None:
        assert OpenAIModels.decision_query == ""


class TestKinds:
    def test_a_row_that_states_none_is_a_completion_model(self) -> None:
        assert _half()._settle_kinds(ModelInfo("m")).kinds == {ModelKind.COMPLETION}

    def test_the_listings_word_stands(self) -> None:
        stated = ModelInfo("m", kinds=frozenset({ModelKind.DICTATION}))
        assert _half()._settle_kinds(stated).kinds == {ModelKind.DICTATION}

    def test_a_model_that_takes_audio_dictates_where_the_engines_dictation_runs_one(
        self,
    ) -> None:
        assert _half(_Hearing)._settle_kinds(ModelInfo("m", capabilities=HEARS)).kinds == BOTH

    def test_where_dictation_models_stand_apart_taking_audio_is_not_enough(self) -> None:
        settled = _half()._settle_kinds(ModelInfo("m", capabilities=HEARS))
        assert settled.kinds == {ModelKind.COMPLETION}

    @pytest.mark.parametrize("audio", [False, None])
    def test_a_model_that_does_not_or_may_not_take_audio_does_not_dictate(
        self, audio: bool | None
    ) -> None:
        row = ModelInfo("m", capabilities=ModelCapabilities(audio=audio))
        assert _half(_Hearing)._settle_kinds(row).kinds == {ModelKind.COMPLETION}

    def test_a_model_that_is_no_completion_model_does_not_dictate_for_taking_audio(self) -> None:
        # The engine's dictation is a chat with the model, and a model
        # that only decides has none.
        decides = frozenset({ModelKind.DECISION})
        row = ModelInfo("m", capabilities=HEARS, kinds=decides)
        assert _half(_Hearing)._settle_kinds(row).kinds == decides

    def test_a_completion_model_that_decides_too_dictates_as_any_other(self) -> None:
        row = ModelInfo("m", capabilities=HEARS, kinds=BOTH_AND_DECISION - {ModelKind.DICTATION})
        assert _half(_Hearing)._settle_kinds(row).kinds == BOTH_AND_DECISION
