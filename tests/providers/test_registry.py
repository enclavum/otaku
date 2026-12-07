"""The registry: one client per configured section, the engine chosen by
the section's name, and the names no engine serves set aside; what each
engine serves, read off its class."""

from urllib.parse import urlsplit

import pytest

from otaku.providers import ALL_CLIENTS, ModelKind, ProviderConfig, Registry, autoconfigure
from otaku.providers.clients.generic import GenericClient
from otaku.providers.clients.ollama import OllamaClient

OLLAMA = ProviderConfig(name="ollama", url="http://localhost:11434/v1")
GENERIC = ProviderConfig(name="generic", url="http://localhost:8080/v1")
MINE = ProviderConfig(name="mine", url="http://localhost:9/v1")


class TestTheRoster:
    def test_the_ten_engines_in_the_panels_order(self) -> None:
        assert list(ALL_CLIENTS) == [
            "llamacpp",
            "koboldcpp",
            "ollama",
            "omlx",
            "lmstudio",
            "comfyui",
            "sdwebui",
            "generic",
            "openrouter",
            "nanogpt",
        ]

    def test_every_client_answers_to_its_own_id(self) -> None:
        assert all(cls.id == name for name, cls in ALL_CLIENTS.items())

    def test_what_each_engine_serves(self) -> None:
        writes = {ModelKind.COMPLETION, ModelKind.DICTATION}
        decides = {*writes, ModelKind.DECISION}
        assert {name: cls.supported_model_kinds for name, cls in ALL_CLIENTS.items()} == {
            "llamacpp": decides,
            "koboldcpp": writes,
            "ollama": decides,
            "omlx": decides,
            "lmstudio": writes,
            "comfyui": {ModelKind.DRAWING},
            "sdwebui": {ModelKind.DRAWING},
            "generic": {*writes, ModelKind.DRAWING},
            "openrouter": {*decides, ModelKind.DRAWING},
            "nanogpt": decides,
        }


class TestAutoconfigure:
    LOCAL = ("llamacpp", "koboldcpp", "ollama", "omlx", "lmstudio", "comfyui", "sdwebui")

    def test_the_local_engines_always_and_a_catalog_by_its_variable_alone(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for cls in ALL_CLIENTS.values():
            if cls.env_key:
                monkeypatch.delenv(cls.env_key, raising=False)
        assert list(autoconfigure()) == list(self.LOCAL)
        monkeypatch.setenv("OPENROUTER_API_KEY", "from-env")
        founded = autoconfigure()
        assert list(founded) == [*self.LOCAL, "openrouter"]  # the panel's order
        # the fixed endpoint, and no key: the variable is never written
        assert founded["openrouter"].url.startswith("https://openrouter.ai/")
        assert founded["openrouter"].api_key == ""
        # a local engine's variable changes nothing: its section is always there;
        # the generic provider is never founded, key or no key
        monkeypatch.setenv("OLLAMA_API_KEY", "from-env")
        monkeypatch.setenv("GENERIC_API_KEY", "from-env")
        assert list(autoconfigure()) == [*self.LOCAL, "openrouter"]

    def test_a_local_engine_is_founded_on_the_host_the_variable_names(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """otaku apart from its engines — in a container — names the machine
        they run on (`OTAKU_LOCAL_ENGINES_HOST`) in every local section it
        founds; with no variable, `localhost`."""
        monkeypatch.delenv("OLLAMA_HOST", raising=False)
        monkeypatch.delenv("OTAKU_LOCAL_ENGINES_HOST", raising=False)
        founded = autoconfigure()
        assert {urlsplit(founded[name].url).hostname for name in self.LOCAL} == {"localhost"}
        monkeypatch.setenv("OTAKU_LOCAL_ENGINES_HOST", "host.docker.internal")
        founded = autoconfigure()
        for name in self.LOCAL:
            assert urlsplit(founded[name].url).hostname == "host.docker.internal", name

    def test_an_ollama_host_on_another_machine_stays_there(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OTAKU_LOCAL_ENGINES_HOST", "host.docker.internal")
        monkeypatch.setenv("OLLAMA_HOST", "box:11435")
        assert autoconfigure()["ollama"].url == "http://box:11435/v1"


class TestSections:
    def test_a_section_is_served_by_the_engine_its_name_is(self) -> None:
        registry = Registry({"ollama": OLLAMA, "generic": GENERIC})
        assert isinstance(registry.get("ollama"), OllamaClient)
        assert isinstance(registry.get("generic"), GenericClient)

    def test_the_ids_come_sorted(self) -> None:
        assert Registry({"ollama": OLLAMA, "generic": GENERIC}).list() == ["generic", "ollama"]

    def test_a_section_under_any_other_name_is_set_aside(self) -> None:
        registry = Registry({"ollama": OLLAMA, "mine": MINE, "zbox": MINE})
        assert registry.ignored == ("mine", "zbox")
        assert registry.list() == ["ollama"]
        assert registry.get("mine") is None

    def test_an_unconfigured_engine_has_no_client(self) -> None:
        assert Registry({}).get("ollama") is None

    def test_a_client_is_built_once(self) -> None:
        registry = Registry({"generic": GENERIC})
        assert registry.get("generic") is registry.get("generic")


class TestUpdate:
    def test_a_new_configuration_rebuilds_the_client(self) -> None:
        registry = Registry({"generic": GENERIC})
        before = registry.get("generic")
        moved = ProviderConfig(name="generic", url="http://localhost:9090/v1")
        registry.update(moved)
        after = registry.get("generic")
        assert after is not before
        assert after is not None and after.config.url == moved.url
        assert registry.configs["generic"] == moved

    def test_a_section_may_be_founded_by_an_update(self) -> None:
        registry = Registry({})
        registry.update(OLLAMA)
        assert registry.list() == ["ollama"]
        assert isinstance(registry.get("ollama"), OllamaClient)

    def test_a_name_no_engine_answers_to_is_refused(self) -> None:
        with pytest.raises(ValueError):
            Registry({}).update(MINE)


class TestMap:
    def test_runs_over_every_configured_provider_in_order(self) -> None:
        registry = Registry({"ollama": OLLAMA, "generic": GENERIC})
        assert registry.map(str.upper) == ["OLLAMA", "GENERIC"]

    def test_runs_over_the_ids_given_in_their_order(self) -> None:
        registry = Registry({"ollama": OLLAMA, "generic": GENERIC})
        assert registry.map(str.upper, ["generic"]) == ["GENERIC"]

    def test_nothing_asked_is_nothing_answered(self) -> None:
        assert Registry({}).map(str.upper) == []
