"""The client of a provider, whatever it serves, tested from the module's
contract.

A class property is read off the class itself, or off any instance
alike, a subclass's own built on its base's through `super`
(`ClassProperty`). The kinds of model a provider can serve are read off
the halves its class names, no client built: a drawing model where it
names a drawing half, none otherwise (`supported_model_kinds`). A client
always has its listing and has its drawing half where its class names
one; what it can do holds nothing of a completion's; it has no account.
"""

from otaku.providers import ModelKind, ProviderCapabilities, ProviderConfig
from otaku.providers.base.client import ClassProperty, ProviderClient
from otaku.providers.base.drawing import Drawing, DrawingModelInfo
from otaku.providers.base.models import ProviderModels

CONFIG = ProviderConfig(name="engine", url="http://127.0.0.1:9")


class _Base:
    @ClassProperty
    def word(cls) -> str:
        return f"base of {cls.__name__}"


class _Sub(_Base):
    @ClassProperty
    def word(cls) -> str:
        return f"{super().word} — sub"


class _Half(Drawing):
    def describe(self, name: str) -> DrawingModelInfo:
        return DrawingModelInfo(name, name, 0, False, False, False)


class _Bare(ProviderClient):
    id = "bare"
    label = "Bare"


class _Drawer(ProviderClient):
    id = "drawer"
    label = "Drawer"
    drawing_class = _Half


class TestClassProperty:
    def test_is_read_off_the_class_and_an_instance_alike(self) -> None:
        assert _Base.word == "base of _Base"
        assert _Base().word == "base of _Base"

    def test_a_subclasss_own_is_built_on_its_bases(self) -> None:
        assert _Sub.word == "base of _Sub — sub"
        assert _Sub().word == "base of _Sub — sub"


class TestSupportedModelKinds:
    def test_a_provider_naming_no_half_serves_no_kind(self) -> None:
        assert _Bare.supported_model_kinds == frozenset()

    def test_a_drawing_half_serves_drawing_models(self) -> None:
        assert _Drawer.supported_model_kinds == {ModelKind.DRAWING}

    def test_a_client_reads_its_classs(self) -> None:
        assert _Drawer(CONFIG).supported_model_kinds == {ModelKind.DRAWING}


class TestHalves:
    def test_every_client_has_its_listing(self) -> None:
        assert isinstance(_Bare(CONFIG).models, ProviderModels)

    def test_the_drawing_half_is_built_where_the_class_names_one(self) -> None:
        assert _Bare(CONFIG).drawing is None
        assert isinstance(_Drawer(CONFIG).drawing, _Half)


class TestCapabilities:
    def test_holds_nothing_of_a_completions(self) -> None:
        assert _Drawer(CONFIG).capabilities == ProviderCapabilities(
            tokenizer=False,
            prompt_cache=False,
            model_management=False,
            supported_params=frozenset(),
            bounds={},
        )

    def test_has_no_account(self) -> None:
        assert _Drawer(CONFIG).balance() is None
