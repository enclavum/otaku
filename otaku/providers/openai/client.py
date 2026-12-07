"""The client of an OpenAI server (`OpenAIClient`): a provider's client
(`base.client.ProviderClient`) that owns, beside the listing, the
OpenAI halves — `completion` and `dictation` — and System One's
`decision`, the one that is not this protocol's, each built from the
class the engine names; the halves are unrelated, read only what they
are handed, and the client is the one that knows them all — and adds to
the provider's capabilities what its completion half can do. A local
engine's url names its server, and the surfaces hang off it: the native
ones at the root, the OpenAI one at /v1 — whatever was typed.
"""

from dataclasses import replace
from typing import ClassVar

from otaku.providers.base.client import ClassProperty, ProviderCapabilities, ProviderClient
from otaku.providers.base.completion import PicturesRide
from otaku.providers.base.models import Locality, ModelKind
from otaku.providers.logging import ErrorSink, RequestSink
from otaku.providers.openai.completion import OpenAICompletion
from otaku.providers.openai.dictation import OpenAIDictation
from otaku.providers.openai.models import OpenAIModels
from otaku.providers.systemone.decision import SystemOneDecision
from otaku.settings.providers import ProviderConfig


class OpenAIClient(ProviderClient):
    # ---------- class knowledge: the halves, as the engine implements them ----------

    models_class = OpenAIModels
    completion_class: ClassVar[type[OpenAICompletion]] = OpenAICompletion
    dictation_class: ClassVar[type[OpenAIDictation]] = OpenAIDictation
    # System One's half, where the engine serves it; None, and it decides nothing.
    decision_class: ClassVar[type[SystemOneDecision] | None] = None

    def __init__(
        self,
        config: ProviderConfig,
        *,
        request_sink: RequestSink | None = None,
        error_sink: ErrorSink | None = None,
        smooth: bool = False,
    ) -> None:
        if self.locality is Locality.LOCAL and config.url:
            # A url typed without /v1 lists — Ollama's and LM Studio's
            # roots answer — and then fails every turn with a 404.
            root = config.url.rstrip("/").removesuffix("/v1")
            config = replace(config, url=f"{root}/v1")
        super().__init__(config, request_sink=request_sink, error_sink=error_sink)
        self.completion = self.completion_class(
            config, self._http, request_sink=request_sink, smooth=smooth, models=self.models
        )
        self.dictation = self.dictation_class(config, self._http)
        self.decision: SystemOneDecision | None = None
        if self.decision_class is not None:
            self.decision = self.decision_class(config, self._http, request_sink=request_sink)

    @ClassProperty
    def supported_model_kinds(cls) -> frozenset[ModelKind]:
        """The base's, and a completion model, a dictation model — every
        OpenAI engine has the two halves — and a decision model where the
        engine names a decision half."""
        kinds = {ModelKind.COMPLETION, ModelKind.DICTATION}
        if cls.decision_class is not None:
            kinds.add(ModelKind.DECISION)
        return super().supported_model_kinds | kinds

    def supported_params_of(self, model: str) -> frozenset[str]:
        """The app's parameters that reach `model`: the wire's set, and
        within it the route's own where a catalog states one — what a
        menu offers for the model in use, and what the wire sends."""
        return self.completion.honoured(model)

    def pictures_ride(self, model: str) -> PicturesRide:
        """Where `model`'s pictures ride in a request: nowhere unless its
        row says it can see, else as this engine's wire has it
        (`completion.pictures_ride`). Off the cache, as `locality_of` —
        a turn asks after `models.ready`, which refreshes it."""
        found = self.models.cached(model)
        if found is None or found.capabilities is None or found.capabilities.vision is not True:
            return PicturesRide.NONE
        return self.completion.pictures_ride

    @property
    def capabilities(self) -> ProviderCapabilities:
        """What this provider can do, composed on every read: one fact is
        live — a llama.cpp client cannot manage models until a listing
        has told it whether it fronts a router."""
        return ProviderCapabilities(
            tokenizer=self.completion.can_count_tokens,
            prompt_cache=self.completion.can_mark_cache,
            model_management=self.models.can_manage,
            supported_params=self.completion.supported_params,
            bounds=self.completion.bounds,
        )
