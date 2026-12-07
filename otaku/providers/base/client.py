"""The client of a provider, whatever it serves (`ProviderClient`): who
the provider is — class knowledge: its id, the panel's caption, where
its server runs, the key's environment variable — plus its section; the
key it is asked with (`auth`) and the one transport built on it; and the
halves it owns, each built from the class the engine names — the base
owns `models`, the listing every provider has, and `drawing` where the
engine names a drawing half (None where it draws nothing), and a
subclass adds the halves of what else it serves. From the halves' facts
the client composes `ProviderCapabilities`: what the provider can do, as
one object for the rest of the app. The account's balance, which only a
catalog has, is the client's own.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar, Generic, TypeVar

from otaku.formatting import Money
from otaku.providers.base.auth import KeySource, ProviderAuth
from otaku.providers.base.drawing import Drawing
from otaku.providers.base.models import Locality, ModelKind, ProviderModels
from otaku.providers.logging import ErrorSink, RequestSink
from otaku.providers.transport.http import ASK_TIMEOUT, Http
from otaku.settings.providers import ProviderConfig

# A parameter's bounds as an engine holds them: (low, high), None for
# no bound on that side. The app's own table (`backend.app.core.services.PARAMETERS`)
# is the catalogs' — the protocol's 0 to 2 on temperature and the
# penalties; an engine that takes more, or less, says so on its
# completion half (`OpenAICompletion.bounds`).
Bounds = tuple[float | None, float | None]

_T = TypeVar("_T")


class ClassProperty(Generic[_T]):
    """A property of the class itself: the decorated function, handed the
    class, read off the class or any instance alike."""

    def __init__(self, read: Callable[[Any], _T]) -> None:
        self._read = read

    def __get__(self, instance: object, owner: type) -> _T:
        return self._read(owner)


@dataclass(frozen=True)
class ProviderCapabilities:
    """What a provider can do, as one object for the rest of the app —
    the mirror of `ModelCapabilities`. Composed by the client from the
    halves' own facts, each kept where the wire it describes is read;
    nothing is decided here. A provider that serves no completions can
    neither count, nor mark a cache, nor take a parameter."""

    tokenizer: bool  # the engine lends its own: the counts answer
    prompt_cache: bool  # breakpoints are honoured
    model_management: bool  # `load` and `unload` work
    supported_params: frozenset[str]  # the app's parameters the wire reads
    bounds: dict[str, Bounds]  # the engine's own bounds, where they differ from the app's table


class ProviderClient:
    # ---------- class knowledge: who the provider is ----------

    id: ClassVar[str]  # the engine's, wherever one is named: the registry, a section, a report
    label: ClassVar[str]  # how the provider panel captions it
    locality: ClassVar[Locality] = Locality.UNKNOWN
    # The environment variable a missing key is read from; "" reads none.
    env_key: ClassVar[str] = ""
    # The parts every provider has, as the engine implements them.
    auth_class: ClassVar[type[ProviderAuth]] = ProviderAuth
    models_class: ClassVar[type[ProviderModels]] = ProviderModels
    # The drawing half, where the engine draws; None, and it draws nothing.
    drawing_class: ClassVar[type[Drawing] | None] = None

    def __init__(
        self,
        config: ProviderConfig,
        *,
        request_sink: RequestSink | None = None,
        error_sink: ErrorSink | None = None,
    ) -> None:
        """The client of the provider `config` describes, its halves
        recording their requests with `request_sink` and its transport
        filing failures with `error_sink`."""
        self.config = config
        self.auth = self.auth_class(config, self.env_key)
        self._http = Http(config.name, self.auth.headers, error_sink)
        self.models = self.models_class(config, self.auth, self._http)
        self.drawing: Drawing | None = None
        if self.drawing_class is not None:
            self.drawing = self.drawing_class(
                config, self.auth, self._http, request_sink=request_sink
            )

    def locality_of(self, model: str) -> Locality:
        """Where `model` is served, as far as the client can tell: the
        row's own where a listing stated one — Ollama's rows served by
        ollama.com — and the client's otherwise. Off the cache, never
        over the wire: a reader asking where a request would go must
        not send one to find out."""
        found = self.models.cached(model)
        if found is not None and found.locality is not None:
            return found.locality
        return self.locality

    @property
    def capabilities(self) -> ProviderCapabilities:
        """What this provider can do, composed on every read: whether it
        loads and unloads its models; nothing of a completion's — a
        client that serves completions says what its own half can."""
        return ProviderCapabilities(
            tokenizer=False,
            prompt_cache=False,
            model_management=self.models.can_manage,
            supported_params=frozenset(),
            bounds={},
        )

    @ClassProperty
    def supported_model_kinds(cls) -> frozenset[ModelKind]:
        """The kinds of model the provider can serve, read off the halves
        its class names — no client built, nothing asked: a drawing model
        where it names a drawing half. A subclass adds the kinds its own
        halves serve."""
        return frozenset({ModelKind.DRAWING}) if cls.drawing_class is not None else frozenset()

    @classmethod
    def autoconfigure(cls) -> ProviderConfig:
        """The engine's default provider section: what the panel shows
        before an engine is configured, and what first run writes for
        the local engines. No key: the environment variable's is read
        at request time, never written into a section."""
        return ProviderConfig(name=cls.id, url="")

    @classmethod
    def key_source(cls, config: ProviderConfig) -> KeySource | None:
        """Where the key `config` would be asked with comes from — its
        section's, the engine's environment variable, or none — saved or
        not, and no client built: what a panel captions the field with,
        the value never shown."""
        return cls.auth_class(config, cls.env_key).key_source

    def balance(self, timeout: float = ASK_TIMEOUT) -> Money | None:
        """The account balance as the provider reports it — None where
        there is no account or it will not say. Money, not a rendered
        string: what a reader sees is the frontends' to decide."""
        return None
