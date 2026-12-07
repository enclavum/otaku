"""The client: who the engine is, the url rule for a local one, what it
can do composed as one object, and the kinds of model it serves —
completion and dictation always, decision where it names a decision
half, drawing where it names a drawing half."""

import pytest

from otaku.providers import KeySource, Locality, ModelKind, ProviderCapabilities, ProviderConfig
from otaku.providers.base.drawing import Drawing
from otaku.providers.openai.client import OpenAIClient
from otaku.providers.openai.completion import PROTOCOL_PARAMS
from otaku.providers.systemone.decision import SystemOneDecision


class _Engine(OpenAIClient):
    id = "engine"
    label = "Engine"
    locality = Locality.LOCAL


class _Catalog(OpenAIClient):
    id = "catalog"
    label = "Catalog"
    locality = Locality.REMOTE
    env_key = "OTAKU_TEST_CATALOG_KEY"


class _Somewhere(OpenAIClient):
    id = "somewhere"
    label = "Somewhere"


class _Deciding(_Engine):
    decision_class = SystemOneDecision


class _Drawing(_Engine):
    drawing_class = Drawing


class TestIdentity:
    def test_the_base_cannot_say_where_it_runs_and_reads_no_variable(self) -> None:
        assert _Somewhere.locality is Locality.UNKNOWN
        assert _Somewhere.env_key == ""

    def test_the_default_section_names_the_engine_and_no_url(self) -> None:
        assert _Engine.autoconfigure() == ProviderConfig(name="engine", url="")

    def test_where_a_sections_key_would_come_from(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Answered off the section alone, saved or not: the section's key
        # first, the variable when it has none, nothing when neither.
        bare = _Catalog.autoconfigure()
        typed = ProviderConfig(name="catalog", url="", api_key="typed")
        monkeypatch.setenv(_Catalog.env_key, "from-env")
        assert _Catalog.key_source(bare) is KeySource.ENV
        assert _Catalog.key_source(typed) is KeySource.CONFIG
        monkeypatch.delenv(_Catalog.env_key)
        assert _Catalog.key_source(bare) is None
        assert _Catalog.key_source(typed) is KeySource.CONFIG

    def test_the_locality_words_are_the_wires(self) -> None:
        assert {member.value for member in Locality} == {"local", "remote", "unknown"}


class TestTheUrlRule:
    def test_a_local_engines_url_names_its_server_and_the_protocol_is_at_v1(self) -> None:
        for typed in ("http://h:1", "http://h:1/", "http://h:1/v1", "http://h:1/v1/"):
            assert _Engine(ProviderConfig(name="engine", url=typed)).config.url == "http://h:1/v1"

    def test_a_catalogs_url_and_an_unknown_one_stay_as_typed(self) -> None:
        assert (
            _Catalog(ProviderConfig(name="catalog", url="http://h:1/api")).config.url
            == "http://h:1/api"
        )
        assert (
            _Somewhere(ProviderConfig(name="somewhere", url="http://h:1")).config.url
            == "http://h:1"
        )

    def test_an_empty_url_stays_empty(self) -> None:
        assert _Engine(ProviderConfig(name="engine", url="")).config.url == ""


class TestCapabilities:
    def test_the_base_composes_what_its_halves_say(self) -> None:
        client = _Engine(ProviderConfig(name="engine", url="http://h:1/v1"))
        assert client.capabilities == ProviderCapabilities(
            tokenizer=False,
            prompt_cache=False,
            model_management=False,
            supported_params=PROTOCOL_PARAMS,
            bounds={},
        )

    def test_the_object_is_a_value_composed_on_each_read(self) -> None:
        client = _Engine(ProviderConfig(name="engine", url="http://h:1/v1"))
        assert client.capabilities == client.capabilities
        assert client.capabilities is not client.capabilities

    def test_the_base_has_no_account(self) -> None:
        assert _Engine(ProviderConfig(name="engine", url="http://h:1/v1")).balance() is None


class TestSupportedModelKinds:
    def test_completion_and_dictation_always(self) -> None:
        assert _Engine.supported_model_kinds == {ModelKind.COMPLETION, ModelKind.DICTATION}

    def test_decision_where_it_names_a_decision_half(self) -> None:
        assert ModelKind.DECISION in _Deciding.supported_model_kinds
        assert ModelKind.DRAWING not in _Deciding.supported_model_kinds

    def test_drawing_beside_where_it_names_a_drawing_half(self) -> None:
        assert _Drawing.supported_model_kinds == {
            ModelKind.COMPLETION,
            ModelKind.DICTATION,
            ModelKind.DRAWING,
        }
