"""The model half of an OpenAI client (`OpenAIModels`): the listing as
the OpenAI /models reads it, a catalog's entries decoded beyond the
protocol (`_decode`), and a catalog's dictation, decision and drawing
models, which it lists apart (`dictation_query`, `decision_query`,
`drawing_query`), filed beside them. The cache, the one-model read,
loading and the kinds settled are every listing's
(`base.models.ProviderModels`); engines override `_list`, `_decode`,
and the base's hooks. A row whose listing names no kind is a completion
model, and one that takes audio takes dictation too where the engine's
dictation runs one (`_settle_kinds`). A catalog sets `listing_keyed`,
`completion_query` and the queries of its other kinds instead of a
listing of its own, and its key is verified before a keyed listing.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, ClassVar

from otaku.providers.base.models import Listing, ModelInfo, ModelKind, ProviderModels
from otaku.providers.errors import UnauthorizedError
from otaku.providers.transport.http import Http, positive_int


class OpenAIModels(ProviderModels):
    # ---------- class knowledge ----------

    # The listing needs a key the account accepts: a catalog may be
    # public, so a listing alone proves nothing.
    listing_keyed: ClassVar[bool] = False
    # What /models wants appended for the completion models' details
    # (NanoGPT's).
    completion_query: ClassVar[str] = ""
    # Where a catalog lists its dictation models apart from its
    # completion ones — a path and its query after the url, "" for none:
    # rows of that kind alone.
    dictation_query: ClassVar[str] = ""
    # The same for its decision models, and its drawing models.
    decision_query: ClassVar[str] = ""
    drawing_query: ClassVar[str] = ""
    # Whether the engine's dictation models stand apart from its
    # completion ones. Where they do not — llama.cpp and Ollama turn a
    # recording into a chat with a completion model that takes audio —
    # every model that does takes dictation too (`_settle_kinds`).
    dictation_models_separated: ClassVar[bool] = True

    def _settle_kinds(self, model: ModelInfo) -> ModelInfo:
        """`model` with the kinds it is used as: the listing's word,
        completion where none was said, and dictation besides for a
        completion model that takes audio where the engine's dictation
        runs one."""
        kinds = model.kinds or frozenset({ModelKind.COMPLETION})
        caps = model.capabilities
        can_take_audio = caps is not None and caps.audio is True
        if not self.dictation_models_separated and ModelKind.COMPLETION in kinds and can_take_audio:
            kinds |= {ModelKind.DICTATION}
        return model if kinds == model.kinds else replace(model, kinds=kinds)

    # ---------- the hooks: each reads the engine and nothing else ----------

    def _list(self, http: Http) -> Listing:
        """The engine's listing, asked through the listing's view. The
        base reads the OpenAI /models: the model's own size as a
        catalog's `context_length` or llama.cpp's trained length in
        `meta`, the served window as the vLLM extension `max_model_len`
        (omlx and SGLang emit it too) or llama.cpp's slot in `meta` —
        what a request gets, from a server the generic provider cannot
        otherwise ask; `_decode` for what else an entry carries."""
        config = self._config
        if self.listing_keyed:
            if not self._auth.api_key:
                raise UnauthorizedError(f"No api key for {config.name}.")
            self._auth.verify_key(http)
        data = http.get(f"{config.url}/models{self.completion_query}")
        raw = data.get("data") if isinstance(data, dict) else None
        models = []
        for listed in raw if isinstance(raw, list) else []:
            if not isinstance(listed, dict) or not isinstance(listed.get("id"), str):
                continue
            meta = listed.get("meta")
            meta = meta if isinstance(meta, dict) else {}
            model = ModelInfo(
                str(listed["id"]),
                context_length=positive_int(listed.get("context_length"))
                or positive_int(meta.get("n_ctx_train")),
                context_loaded=positive_int(listed.get("max_model_len"))
                or positive_int(meta.get("n_ctx")),
            )
            models.append(self._decode(listed, model))
        if self.dictation_query:
            models = self._append_models_of(ModelKind.DICTATION, self.dictation_query, models, http)
        if self.decision_query:
            models = self._append_models_of(
                ModelKind.DECISION, self.decision_query, models, http, with_context=True
            )
        if self.drawing_query:
            models = self._append_models_of(ModelKind.DRAWING, self.drawing_query, models, http)
        return sorted(models, key=lambda model: model.name)

    def _append_models_of(
        self,
        kind: ModelKind,
        query: str,
        models: Listing,
        http: Http,
        *,
        with_context: bool = False,
    ) -> Listing:
        """`models` with the catalog's models of `kind` filed beside
        them, as `query` lists them — one it names that is listed
        already is of that kind too, a new one of that kind alone, with
        the max context its entry states where `with_context` asks for
        it. Asked quietly: a list that did not answer costs those rows
        this time, never the others."""
        data = http.get(f"{self._config.url}{query}", quiet=True)
        raw = data.get("data") if isinstance(data, dict) else None
        contexts = {
            str(entry["id"]): positive_int(entry.get("context_length")) if with_context else None
            for entry in (raw if isinstance(raw, list) else [])
            if isinstance(entry, dict) and isinstance(entry.get("id"), str)
        }
        filed = [
            replace(model, kinds=(model.kinds or frozenset({ModelKind.COMPLETION})) | {kind})
            if model.name in contexts
            else model
            for model in models
        ]
        listed = {model.name for model in models}
        return filed + [
            ModelInfo(name, context_length=contexts[name], kinds=frozenset({kind}))
            for name in sorted(contexts.keys() - listed)
        ]

    def _decode(self, listed: dict[str, Any], model: ModelInfo) -> ModelInfo:
        """`model` with what its /models entry states beyond the protocol
        (`_list`): a catalog's capabilities, served size, output limit.
        The base reads nothing more."""
        return model
